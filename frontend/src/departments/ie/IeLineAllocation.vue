<template>
	<IeWorkspaceShell v-slot="{ capability }" title="Line Allocation" section="line_allocation">
		<header class="ie-header">
			<div class="ie-header__lead">
				<InlinePageNavigation />
				<div>
					<p class="ie-header__eyebrow">IE · Daily Floor Roster</p>
					<h1>Line Allocation</h1>
					<p class="ie-header__sub">
						Assign Operators, Helpers &amp; Checkers to Sewing Lines for today or backdated days — transfer mid-day with one click.
					</p>
				</div>
			</div>
			<div v-if="capability?.can_write || capability?.can_create" class="ie-header__actions">
				<button type="button" class="ie-btn" :disabled="saving" @click="copyConfirmOpen = true">
					<i class="pi pi-copy"></i> Copy Previous Day
				</button>
				<button type="button" class="ie-btn ie-btn--primary" :disabled="saving || !dirty" @click="saveBoard">
					<i class="pi pi-check"></i> {{ saving ? 'Saving...' : (dirty ? 'Save Allocation' : 'Saved') }}
				</button>
			</div>
		</header>

		<!-- Controls Bar (Using standard DateField & Supplier LinkField) -->
		<div class="ie-toolbar">
			<div class="ie-field" style="min-width:170px;">
				<DateField
					:model-value="selectedDate"
					label="Date"
					@update:model-value="onDateChange"
				/>
			</div>
			<div class="ie-field" style="min-width:230px;">
				<LinkField
					:model-value="selectedSupplier"
					doctype="Supplier"
					label="Sewing Unit"
					placeholder="Search Sewing Unit..."
					:filters="{ is_company_location: 1 }"
					:show-open-button="false"
					@update:model-value="onSupplierChange"
				/>
			</div>
			<div style="margin-left:auto;display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
				<span class="ie-badge">HR Branch: <strong>{{ board.hr_branch || 'All' }}</strong></span>
				<span class="ie-badge">Dept: <strong>{{ board.hr_department || 'All' }}</strong></span>
				<span class="ie-badge ie-badge--accent">Allocated: <strong>{{ allocatedUniqueCount }} / {{ employees.length }}</strong></span>
				<span v-if="transfers.length" class="ie-badge ie-badge--info">{{ transfers.length }} Mid-Day Move(s)</span>
				<span v-if="zeroRateCount" class="ie-badge ie-badge--danger">{{ zeroRateCount }} Zero Shift-Rate</span>
			</div>
		</div>

		<div v-if="board.hr_error" class="ie-alert ie-alert--warn">
			HRMS sync notice: {{ board.hr_error }}
		</div>
		<div v-if="errorMsg" class="ie-alert ie-alert--danger">{{ errorMsg }}</div>

		<div v-if="loading" class="ie-empty">Loading Sewing employees &amp; line assignments...</div>
		<div v-else class="ie-alloc-grid">
			<!-- Left Unallocated Pool -->
			<aside class="ie-panel ie-pool">
				<div class="ie-panel__head">
					<h2>Unallocated ({{ unallocatedEmployees.length }})</h2>
				</div>
				<div class="ie-panel__body" style="display:flex;flex-direction:column;gap:10px;">
					<input
						v-model="searchQuery"
						class="ie-input"
						placeholder="Search name, ID, contractor..."
					/>
					<div class="ie-role-chips">
						<button
							v-for="r in ['All', 'OPERATOR', 'HELPER', 'CHECKER']"
							:key="r"
							type="button"
							class="ie-chip"
							:class="{ 'ie-chip--active': roleFilter === r }"
							@click="roleFilter = r"
						>
							{{ r === 'All' ? 'All' : r.charAt(0) + r.slice(1).toLowerCase() }}
						</button>
					</div>
					<div class="ie-bulk-row">
						<div style="flex:1;min-width:0;">
							<IeSearchSelect
								v-model="bulkTargetLine"
								:options="workstationOptions"
								placeholder="Target line..."
								compact
							/>
						</div>
						<button
							type="button"
							class="ie-btn ie-btn--primary ie-btn--sm"
							:disabled="!selectedPoolIds.length || !bulkTargetLine"
							@click="assignSelected"
						>
							Assign ({{ selectedPoolIds.length }})
						</button>
					</div>

					<div class="ie-pool-list">
						<div v-if="!filteredPool.length" class="ie-empty" style="padding:22px 10px;">
							{{ unallocatedEmployees.length ? 'No match for filter.' : 'All active Sewing workers assigned.' }}
						</div>
						<label
							v-for="emp in filteredPool"
							:key="emp.name"
							class="ie-emp-row"
						>
							<input v-model="selectedPoolIds" type="checkbox" :value="emp.name" />
							<div class="ie-emp-row__info">
								<div class="ie-emp-row__name">
									<strong>{{ emp.employee_name }}</strong>
									<span v-if="Number(emp.sd_shift_rate) <= 0" class="ie-badge ie-badge--danger">₹0 Rate</span>
								</div>
								<div class="ie-emp-row__meta">
									{{ emp.name }} · {{ emp.designation || 'Worker' }} · {{ emp.manpower_agent || 'Direct' }}
								</div>
							</div>
							<button
								type="button"
								class="ie-btn ie-btn--soft ie-btn--sm"
								@click.prevent="quickAssign(emp, bulkTargetLine)"
							>
								+ Add
							</button>
						</label>
					</div>
				</div>
			</aside>

			<!-- Right Line Boards -->
			<div class="ie-lines-area">
				<div class="ie-lines-grid">
					<section v-for="ws in board.workstations" :key="ws.name" class="ie-panel ie-line-card">
						<div class="ie-panel__head">
							<div>
								<h2>{{ ws.name }}</h2>
								<div style="font-size:11.5px;color:var(--erp-text-muted);">
									Supervisor: {{ ws.supervisor || 'Not set' }} · {{ ws.standard_shift_hours || 8 }}h shift
								</div>
							</div>
							<span class="ie-badge ie-badge--accent">
								{{ currentMembersOfLine(ws.name).length }} active
							</span>
						</div>

						<div class="ie-panel__body ie-line-body">
							<div v-if="!currentMembersOfLine(ws.name).length" class="ie-empty" style="padding:20px 8px;">
								No workers assigned to {{ ws.name }} yet.
							</div>

							<template v-for="grp in groupByRole(currentMembersOfLine(ws.name))" :key="grp.role">
								<div class="ie-role-heading">
									<span>{{ grp.label }} ({{ grp.rows.length }})</span>
								</div>
								<div
									v-for="member in grp.rows"
									:key="member.employee"
									class="ie-assigned-row"
								>
									<div class="ie-emp-row__info">
										<div class="ie-emp-row__name">
											<strong>{{ member.employee_name }}</strong>
											<span class="ie-badge">{{ member.manpower_agent || 'Direct' }}</span>
											<span v-if="member.movedInAt" class="ie-badge ie-badge--info">
												Moved in {{ member.movedInAt }}
											</span>
											<span v-if="isZeroRate(member.employee)" class="ie-badge ie-badge--danger">
												₹0 Rate
											</span>
										</div>
										<div class="ie-emp-row__meta">
											{{ member.employee }} · {{ member.designation }}
										</div>
									</div>
									<div style="display:flex;gap:5px;">
										<button
											type="button"
											class="ie-btn ie-btn--sm"
											title="Move to another line mid-day"
											@click="openMoveModal(member, ws.name)"
										>
											⇄ Move
										</button>
										<button
											type="button"
											class="ie-btn ie-btn--sm ie-btn--danger"
											title="Remove from board"
											@click="removeEmployee(member.employee)"
										>
											×
										</button>
									</div>
								</div>
							</template>
						</div>
					</section>
				</div>

				<!-- Transfer Log -->
				<section v-if="transfers.length" class="ie-panel">
					<div class="ie-panel__head">
						<h3>Mid-Day Line Transfer Log ({{ transfers.length }})</h3>
						<span style="font-size:12px;color:var(--erp-text-muted);">
							HR hours &amp; wages are automatically split across lines using these transfer times.
						</span>
					</div>
					<div class="ie-table-scroll">
						<table class="ie-table">
							<thead>
								<tr>
									<th>Employee</th>
									<th>Role</th>
									<th>From Line</th>
									<th>To Line</th>
									<th>Transfer Time</th>
									<th></th>
								</tr>
							</thead>
							<tbody>
								<tr v-for="(tr, idx) in transfers" :key="idx">
									<td><strong>{{ tr.employee_name }}</strong> <small>({{ tr.employee }})</small></td>
									<td>{{ tr.designation }}</td>
									<td>{{ tr.fromLine }}</td>
									<td><strong>{{ tr.toLine }}</strong></td>
									<td><span class="ie-badge ie-badge--info">{{ tr.from_time }}</span></td>
									<td style="text-align:right;">
										<button type="button" class="ie-btn ie-btn--sm ie-btn--danger" @click="undoTransfer(tr)">
											Undo
										</button>
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</section>
			</div>
		</div>

		<!-- Clean 1-Click Move Modal using IeSearchSelect & standard TimeField -->
		<div v-if="moveModal.open" class="ie-modal-backdrop" @click.self="moveModal.open = false">
			<div class="ie-modal">
				<div class="ie-modal__head">
					<h3>Move {{ moveModal.employee_name }} to Another Line</h3>
					<button type="button" class="ie-btn ie-btn--sm" @click="moveModal.open = false">Close</button>
				</div>
				<div class="ie-modal__body">
					<div v-if="moveModal.error" class="ie-alert ie-alert--danger">{{ moveModal.error }}</div>
					<p style="margin:0;font-size:13px;color:var(--erp-text-muted);">
						Currently on <strong>{{ moveModal.currentLine }}</strong>. Pick destination line and transfer time — employee moves immediately.
					</p>
					<IeSearchSelect
						v-model="moveModal.targetLine"
						:options="moveTargetOptions"
						label="Move To Sewing Line"
						placeholder="Select destination line..."
					/>
					<TimeField
						v-model="moveModal.fromTime"
						label="Transfer Time"
					/>
				</div>
				<div class="ie-modal__foot">
					<button type="button" class="ie-btn" @click="moveModal.open = false">Cancel</button>
					<button type="button" class="ie-btn ie-btn--primary" :disabled="!moveModal.targetLine || !moveModal.fromTime" @click="confirmMove">
						Confirm Move
					</button>
				</div>
			</div>
		</div>

		<!-- Copy Previous Day Confirmation Modal -->
		<div v-if="copyConfirmOpen" class="ie-modal-backdrop" @click.self="copyConfirmOpen = false">
			<div class="ie-modal">
				<div class="ie-modal__head">
					<h3>Copy Previous Day Allocation?</h3>
					<button type="button" class="ie-btn ie-btn--sm" @click="copyConfirmOpen = false">Close</button>
				</div>
				<div class="ie-modal__body">
					<p style="margin:0;font-size:13.5px;color:var(--erp-text-secondary);line-height:1.5;">
						This will copy the previous day's Sewing Line assignments for <strong>{{ selectedSupplier }}</strong> onto <strong>{{ fmtDate(selectedDate) }}</strong>.
					</p>
					<div v-if="allocatedUniqueCount > 0" class="ie-alert ie-alert--warn">
						<span>
							<strong>Warning:</strong> {{ allocatedUniqueCount }} worker(s)<span v-if="transfers.length"> and {{ transfers.length }} mid-day transfer(s)</span> are already allocated on {{ fmtDate(selectedDate) }}. Continuing will overwrite them.
						</span>
					</div>
				</div>
				<div class="ie-modal__foot">
					<button type="button" class="ie-btn" :disabled="saving" @click="copyConfirmOpen = false">Cancel</button>
					<button type="button" class="ie-btn ie-btn--primary" :disabled="saving" @click="confirmCopyYesterday">
						<i class="pi pi-copy"></i> {{ saving ? 'Copying...' : 'Confirm Copy' }}
					</button>
				</div>
			</div>
		</div>

	</IeWorkspaceShell>
</template>

<script setup>
import { useToast } from "primevue/usetoast"
import { computed, onMounted, ref } from "vue"

import {
	copyPreviousDayAllocation,
	getIeReferenceOptions,
	getLineAllocationBoard,
	saveLineAllocationBoard,
} from "../../api/ie.js"
import DateField from "../../components/common/DateField.vue"
import LinkField from "../../components/common/LinkField.vue"
import TimeField from "../../components/common/TimeField.vue"
import InlinePageNavigation from "../../components/navigation/InlinePageNavigation.vue"
import { useActionConfirmation } from "../../utils/useActionConfirmation.js"
import { todayLocalIso } from "./ieHelpers.js"
import IeSearchSelect from "./IeSearchSelect.vue"
import IeWorkspaceShell from "./IeWorkspaceShell.vue"

const primeToast = useToast()
const confirmAction = useActionConfirmation()

const selectedDate = ref(todayLocalIso())
const suppliers = ref([])
const selectedSupplier = ref("")
const board = ref({ workstations: [], employees: [], allocations: [], hr_branch: "", hr_department: "" })
const segments = ref([])
const loading = ref(true)
const saving = ref(false)
const dirty = ref(false)
const copyConfirmOpen = ref(false)
const errorMsg = ref("")
let boardLoadSeq = 0

const searchQuery = ref("")
const roleFilter = ref("All")
const selectedPoolIds = ref([])
const bulkTargetLine = ref("")

const moveModal = ref({
	open: false,
	employee: "",
	employee_name: "",
	designation: "",
	manpower_agent: "",
	currentLine: "",
	targetLine: "",
	fromTime: "14:00:00",
	error: "",
})

const workstationOptions = computed(() => (board.value.workstations || []).map((w) => w.name))
const moveTargetOptions = computed(() =>
	(board.value.workstations || []).filter((w) => w.name !== moveModal.value.currentLine).map((w) => w.name)
)

const employees = computed(() => board.value.employees || [])
const empHasRateMap = computed(() => {
	const m = {}
	for (const e of employees.value) {
		m[e.name] = e.has_shift_rate !== undefined ? Boolean(e.has_shift_rate) : Number(e.sd_shift_rate || 0) > 0
	}
	return m
})

function isZeroRate(empId) {
	return empId in empHasRateMap.value && !empHasRateMap.value[empId]
}

const allocatedEmpSet = computed(() => new Set(segments.value.map((s) => s.employee)))
const allocatedUniqueCount = computed(() => allocatedEmpSet.value.size)
const zeroRateCount = computed(() => employees.value.filter((e) => !empHasRateMap.value[e.name]).length)

const unallocatedEmployees = computed(() =>
	employees.value.filter((e) => !allocatedEmpSet.value.has(e.name))
)

const filteredPool = computed(() => {
	const q = searchQuery.value.trim().toLowerCase()
	return unallocatedEmployees.value.filter((e) => {
		if (roleFilter.value !== "All" && !(e.designation || "").toUpperCase().includes(roleFilter.value)) return false
		if (!q) return true
		return `${e.employee_name} ${e.name} ${e.manpower_agent || ""} ${e.designation || ""}`.toLowerCase().includes(q)
	})
})

function sortedEmployeeSegments(empId) {
	return segments.value
		.filter((s) => s.employee === empId)
		.sort((a, b) => {
			if (!a.from_time && b.from_time) return -1
			if (a.from_time && !b.from_time) return 1
			return String(a.from_time || "").localeCompare(String(b.from_time || ""))
		})
}

function currentMembersOfLine(wsName) {
	const members = []
	for (const empId of allocatedEmpSet.value) {
		const segs = sortedEmployeeSegments(empId)
		const latest = segs[segs.length - 1]
		if (latest && latest.work_station === wsName) {
			members.push({
				...latest,
				movedInAt: segs.length > 1 ? String(latest.from_time).slice(0, 5) : "",
			})
		}
	}
	return members
}

const transfers = computed(() => {
	const list = []
	for (const empId of allocatedEmpSet.value) {
		const segs = sortedEmployeeSegments(empId)
		for (let i = 1; i < segs.length; i++) {
			list.push({
				employee: empId,
				employee_name: segs[i].employee_name,
				designation: segs[i].designation,
				fromLine: segs[i - 1].work_station,
				toLine: segs[i].work_station,
				from_time: String(segs[i].from_time || "").slice(0, 5),
			})
		}
	}
	return list.sort((a, b) => String(a.from_time).localeCompare(String(b.from_time)))
})

function groupByRole(rows) {
	const order = [
		{ role: "OPERATOR", label: "Operators" },
		{ role: "HELPER", label: "Helpers" },
		{ role: "CHECKER", label: "Checkers" },
		{ role: "OTHER", label: "Other" },
	]
	const buckets = { OPERATOR: [], HELPER: [], CHECKER: [], OTHER: [] }
	for (const r of rows) {
		const d = (r.designation || "").toUpperCase()
		if (d.includes("HELPER")) buckets.HELPER.push(r)
		else if (d.includes("CHECKER")) buckets.CHECKER.push(r)
		else if (d.includes("OPERATOR")) buckets.OPERATOR.push(r)
		else buckets.OTHER.push(r)
	}
	return order.filter((g) => buckets[g.role].length).map((g) => ({ ...g, rows: buckets[g.role] }))
}

function fmtDate(v) {
	if (!v) return "-"
	const m = String(v).match(/^(\d{4})-(\d{2})-(\d{2})/)
	return m ? `${m[3]}-${m[2]}-${m[1]}` : String(v)
}

function showToast(msg, severity = "success") {
	primeToast.add({ severity, summary: msg, life: 2600 })
}

function confirmDiscardIfDirty(onProceed) {
	if (!dirty.value) {
		onProceed()
		return
	}
	confirmAction({
		header: "Discard Unsaved Allocation Changes?",
		message: "You have unsaved line assignment changes. Switching Date or Sewing Unit will discard them.",
		acceptLabel: "Discard Changes",
		rejectLabel: "Stay Here",
		acceptSeverity: "danger",
		accept: onProceed,
	})
}

function onDateChange(val) {
	if (val === selectedDate.value) return
	confirmDiscardIfDirty(() => {
		selectedDate.value = val
		loadBoard()
	})
}

function onSupplierChange(val) {
	if (val === selectedSupplier.value) return
	confirmDiscardIfDirty(() => {
		selectedSupplier.value = val
		loadBoard()
	})
}

function quickAssign(emp, line) {
	if (!line) return
	segments.value.push({
		employee: emp.name,
		employee_name: emp.employee_name,
		designation: emp.designation || "OPERATOR",
		manpower_agent: emp.manpower_agent || "Direct",
		work_station: line,
		from_time: "",
	})
	selectedPoolIds.value = selectedPoolIds.value.filter((id) => id !== emp.name)
	dirty.value = true
}

function assignSelected() {
	if (!bulkTargetLine.value) return
	const idSet = new Set(selectedPoolIds.value)
	for (const emp of employees.value) {
		if (idSet.has(emp.name) && !allocatedEmpSet.value.has(emp.name)) {
			segments.value.push({
				employee: emp.name,
				employee_name: emp.employee_name,
				designation: emp.designation || "OPERATOR",
				manpower_agent: emp.manpower_agent || "Direct",
				work_station: bulkTargetLine.value,
				from_time: "",
			})
		}
	}
	selectedPoolIds.value = []
	dirty.value = true
}

function removeEmployee(empId) {
	segments.value = segments.value.filter((s) => s.employee !== empId)
	dirty.value = true
}

function openMoveModal(member, currentLine) {
	const others = (board.value.workstations || []).filter((w) => w.name !== currentLine)
	moveModal.value = {
		open: true,
		employee: member.employee,
		employee_name: member.employee_name,
		designation: member.designation,
		manpower_agent: member.manpower_agent,
		currentLine,
		targetLine: others[0]?.name || "",
		fromTime: "14:00:00",
		error: "",
	}
}

function confirmMove() {
	const m = moveModal.value
	const hhmm = String(m.fromTime || "").slice(0, 5)
	m.error = ""
	if (!m.targetLine || !hhmm) return
	const existingSegs = sortedEmployeeSegments(m.employee)
	const lastTimed = [...existingSegs].reverse().find((s) => Boolean(s.from_time))
	if (lastTimed) {
		const prevTime = String(lastTimed.from_time).slice(0, 5)
		if (hhmm <= prevTime) {
			m.error = `Transfer time (${hhmm}) must be after previous transfer time (${prevTime}).`
			return
		}
	}
	segments.value.push({
		employee: m.employee,
		employee_name: m.employee_name,
		designation: m.designation,
		manpower_agent: m.manpower_agent,
		work_station: m.targetLine,
		from_time: hhmm,
	})
	moveModal.value.open = false
	dirty.value = true
	showToast(`${m.employee_name} moved to ${m.targetLine} at ${hhmm}`)
}

function undoTransfer(tr) {
	segments.value = segments.value.filter(
		(s) => !(s.employee === tr.employee && s.work_station === tr.toLine && String(s.from_time || "").slice(0, 5) === tr.from_time)
	)
	dirty.value = true
}

async function loadBoard() {
	if (!selectedDate.value) return
	const seq = ++boardLoadSeq
	loading.value = true
	errorMsg.value = ""
	try {
		const res = await getLineAllocationBoard(selectedDate.value, selectedSupplier.value)
		if (seq !== boardLoadSeq) return
		board.value = res || { workstations: [], employees: [], allocations: [] }
		if (!selectedSupplier.value && res?.supplier) selectedSupplier.value = res.supplier
		segments.value = (res?.allocations || []).map((a) => ({ ...a }))
		bulkTargetLine.value = res?.workstations?.[0]?.name || ""
		selectedPoolIds.value = []
		dirty.value = false
	} catch (e) {
		if (seq === boardLoadSeq) errorMsg.value = e?.message || "Failed to load Line Allocation board"
	} finally {
		if (seq === boardLoadSeq) loading.value = false
	}
}

async function saveBoard() {
	saving.value = true
	errorMsg.value = ""
	try {
		const res = await saveLineAllocationBoard({
			allocation_date: selectedDate.value,
			supplier: selectedSupplier.value,
			hr_branch: board.value.hr_branch,
			hr_department: board.value.hr_department,
			allocations: segments.value,
		})
		board.value = res
		segments.value = (res?.allocations || []).map((a) => ({ ...a }))
		dirty.value = false
		showToast(`Saved allocation for ${fmtDate(selectedDate.value)}`)
	} catch (e) {
		errorMsg.value = e?.message || "Save failed"
	} finally {
		saving.value = false
	}
}

async function confirmCopyYesterday() {
	copyConfirmOpen.value = false
	saving.value = true
	errorMsg.value = ""
	try {
		const res = await copyPreviousDayAllocation(selectedDate.value, selectedSupplier.value)
		board.value = res
		segments.value = (res?.allocations || []).map((a) => ({ ...a }))
		dirty.value = false
		showToast("Copied previous day's line assignments")
	} catch (e) {
		errorMsg.value = e?.message || "Unable to copy previous day"
	} finally {
		saving.value = false
	}
}

onMounted(async () => {
	try {
		const refs = await getIeReferenceOptions()
		suppliers.value = refs?.suppliers || []
		selectedSupplier.value = refs?.workstations?.[0]?.warehouse || suppliers.value[0] || ""
		await loadBoard()
	} catch (e) {
		loading.value = false
		errorMsg.value = e?.message || "Failed to initialize Line Allocation."
	}
})
</script>

<style scoped>
.ie-alloc-grid {
	display: grid;
	grid-template-columns: 320px minmax(0, 1fr);
	gap: 14px;
	align-items: start;
}

.ie-role-chips {
	display: flex;
	gap: 5px;
	flex-wrap: wrap;
}

.ie-chip {
	padding: 4px 10px;
	border-radius: 999px;
	border: 1px solid var(--erp-border);
	background: var(--erp-surface-soft);
	color: var(--erp-text-muted);
	font-size: 11.5px;
	font-weight: 600;
	cursor: pointer;
}

.ie-chip--active {
	background: var(--erp-accent-soft);
	border-color: var(--erp-accent-border);
	color: var(--erp-accent-ink);
}

.ie-bulk-row {
	display: flex;
	gap: 6px;
	align-items: center;
}

.ie-pool-list {
	display: flex;
	flex-direction: column;
	gap: 6px;
	max-height: 58vh;
	overflow: auto;
}

.ie-emp-row,
.ie-assigned-row {
	display: flex;
	align-items: center;
	gap: 8px;
	padding: 8px 10px;
	border: 1px solid var(--erp-border-subtle);
	border-radius: 8px;
	background: var(--erp-surface-soft);
}

.ie-emp-row:hover,
.ie-assigned-row:hover {
	border-color: var(--erp-accent-border);
}

.ie-emp-row__info {
	flex: 1;
	min-width: 0;
}

.ie-emp-row__name {
	display: flex;
	align-items: center;
	gap: 5px;
	flex-wrap: wrap;
	font-size: 13px;
	color: var(--erp-text);
}

.ie-emp-row__meta {
	font-size: 11.5px;
	color: var(--erp-text-muted);
	margin-top: 2px;
}

.ie-lines-area {
	display: flex;
	flex-direction: column;
	gap: 14px;
	min-width: 0;
}

.ie-lines-grid {
	display: grid;
	grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
	gap: 14px;
}

.ie-line-body {
	display: flex;
	flex-direction: column;
	gap: 7px;
}

.ie-role-heading {
	font-size: 11px;
	font-weight: 700;
	letter-spacing: 0.06em;
	text-transform: uppercase;
	color: var(--erp-text-muted);
	margin-top: 6px;
}

@media (max-width: 960px) {
	.ie-alloc-grid { grid-template-columns: 1fr; }
}
</style>

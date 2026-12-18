<template>
	<IeWorkspaceShell v-slot="{ capability }" title="NPT Entry" section="npt">
		<header class="ie-header">
			<div class="ie-header__lead">
				<InlinePageNavigation />
				<div>
					<p class="ie-header__eyebrow">IE · Non-Productive Time</p>
					<h1>NPT Entry</h1>
					<p class="ie-header__sub">
						Log line &amp; machine stoppages in seconds — Responsible Dept, Mechanic Response SLA, Lost Minutes, Lost Pieces &amp; Lost Value calculate automatically.
					</p>
				</div>
			</div>
			<div class="ie-header__actions">
				<span class="ie-badge ie-badge--accent">{{ filteredLogs.length }} incident(s)</span>
				<span class="ie-badge ie-badge--danger">Lost Value: ₹{{ totalLostValue.toLocaleString('en-IN', { maximumFractionDigits: 0 }) }}</span>
			</div>
		</header>

		<!-- Quick Entry Panel (Standard DateField, TimeField, LinkField) -->
		<div class="ie-panel">
			<div class="ie-panel__head">
				<h2>{{ form.name ? `Edit ${form.name}` : 'Log New Downtime Incident' }}</h2>
				<div style="display:flex;gap:8px;align-items:center;">
					<span class="ie-badge ie-badge--warn">
						Est. Loss: {{ liveCalc.lostMins }} mins · {{ liveCalc.lostPcs.toFixed(1) }} pcs · ₹{{ liveCalc.lostVal.toFixed(0) }}
					</span>
					<button v-if="form.name" type="button" class="ie-btn ie-btn--sm" @click="resetForm">New</button>
					<button
						v-if="form.name ? capability?.can_write : capability?.can_create"
						type="button"
						class="ie-btn ie-btn--primary ie-btn--sm"
						:disabled="saving"
						@click="saveLog"
					>
						<i class="pi pi-check"></i> {{ saving ? 'Saving...' : 'Save NPT Log' }}
					</button>
				</div>
			</div>
			<div class="ie-panel__body">
				<div v-if="errorMsg" class="ie-alert ie-alert--danger" style="margin-bottom:10px;">{{ errorMsg }}</div>
				<div class="ie-npt-grid">
					<DateField v-model="form.npt_date" label="Date *" />
					<LinkField
						v-model="form.work_station"
						doctype="YRP Work Station"
						label="Sewing Line *"
						placeholder="Search Sewing Line..."
						:filters="{ process_name: 'Stitching', disabled: 0 }"
						:show-open-button="false"
						@update:model-value="onWsChange"
					/>
					<LinkField
						v-model="form.lot"
						doctype="SD YRP Lot"
						label="Lot"
						placeholder="Search Lot..."
						:filters="{ item: ['is', 'set'] }"
						:show-open-button="false"
						show-clear
						@update:model-value="onLotChange"
					/>
					<LinkField
						v-model="form.issue"
						doctype="SD YRP NPT Issue"
						label="NPT Issue *"
						placeholder="Search NPT Issue..."
						:filters="{ active: 1 }"
						:show-open-button="false"
						@update:model-value="onIssueChange"
					/>
					<div class="ie-field">
						<label>Responsible Dept</label>
						<input v-model="form.responsible_department" class="ie-input" readonly />
					</div>
					<div class="ie-field">
						<label>Operators Affected *</label>
						<input v-model.number="form.operators_affected" type="number" min="1" class="ie-input" />
					</div>
					<TimeField v-model="form.breakdown_time" label="Breakdown Time *" />
					<TimeField v-model="form.attend_time" label="Mechanic Attend Time" />
					<TimeField v-model="form.solved_time" label="Solved Time *" />
					<LinkField
						v-model="form.machine_no"
						doctype="SD YRP Sewing Machine"
						label="Machine No"
						placeholder="Search Machine No..."
						:filters="{ active: 1 }"
						:show-open-button="false"
						show-clear
						@update:model-value="onMachineChange"
					/>
					<LinkField
						v-model="form.machine_type"
						doctype="SD YRP Sewing Machine Type"
						label="Machine Type"
						placeholder="Search Machine Type..."
						:filters="{ active: 1 }"
						:show-open-button="false"
						show-clear
					/>
					<div class="ie-field">
						<label>Remarks</label>
						<input v-model="form.remarks" class="ie-input" placeholder="Short root cause note" />
					</div>
				</div>
			</div>
		</div>

		<!-- Incident History Table -->
		<div class="ie-panel">
			<div class="ie-panel__head">
				<h2>Recent NPT Incidents</h2>
				<div style="display:flex;gap:8px;align-items:center;">
					<div style="width:170px;">
						<IeSearchSelect v-model="filterLine" :options="lineFilterOptions" placeholder="All Lines" show-clear compact />
					</div>
					<div style="width:165px;">
						<IeSearchSelect v-model="filterDept" :options="uniqueDepts" placeholder="All Depts" show-clear compact />
					</div>
				</div>
			</div>
			<div class="ie-table-scroll">
				<table class="ie-table">
					<thead>
						<tr>
							<th>Date</th>
							<th>Line</th>
							<th>Lot</th>
							<th>Issue</th>
							<th>Dept</th>
							<th>Machine</th>
							<th>Time (Brk → Sol)</th>
							<th class="num">Ops</th>
							<th class="num">Resp (m)</th>
							<th class="num">Repair (m)</th>
							<th class="num">Lost Mins</th>
							<th class="num">Lost Pcs</th>
							<th class="num">Lost ₹</th>
							<th></th>
						</tr>
					</thead>
					<tbody>
						<tr v-if="!filteredLogs.length">
							<td colspan="14" class="ie-empty">No NPT logs found for current filter.</td>
						</tr>
						<tr v-for="l in filteredLogs" :key="l.name">
							<td style="white-space:nowrap;">{{ fmtDate(l.npt_date) }}</td>
							<td><strong>{{ l.work_station }}</strong></td>
							<td>{{ l.lot || '-' }}</td>
							<td>{{ l.issue }}</td>
							<td><span class="ie-badge">{{ l.responsible_department }}</span></td>
							<td>{{ l.machine_no || '-' }}</td>
							<td>{{ l.breakdown_time }} → {{ l.solved_time }}</td>
							<td class="num">{{ l.operators_affected }}</td>
							<td class="num">{{ Number(l.response_minutes || 0).toFixed(0) }}</td>
							<td class="num">{{ Number(l.repair_minutes || 0).toFixed(0) }}</td>
							<td class="num"><strong>{{ Number(l.lost_minutes || 0).toFixed(0) }}</strong></td>
							<td class="num">{{ Number(l.lost_pieces || 0).toFixed(1) }}</td>
							<td class="num" style="color:var(--erp-danger);font-weight:600;">₹{{ Number(l.lost_value || 0).toFixed(0) }}</td>
							<td style="white-space:nowrap;">
								<button v-if="capability?.can_write" type="button" class="ie-btn ie-btn--sm" @click="editLog(l)">Edit</button>
								<button
									v-if="capability?.can_delete"
									type="button"
									class="ie-btn ie-btn--sm ie-btn--danger"
									:disabled="deletingName === l.name"
									@click="removeLog(l.name)"
								>
									×
								</button>
							</td>
						</tr>
					</tbody>
				</table>
			</div>
		</div>
	</IeWorkspaceShell>
</template>

<script setup>
import { useToast } from "primevue/usetoast"
import { computed, onMounted, ref } from "vue"

import { deleteNptLog, getIeReferenceOptions, listNptLogs, saveNptLog } from "../../api/ie.js"
import DateField from "../../components/common/DateField.vue"
import LinkField from "../../components/common/LinkField.vue"
import TimeField from "../../components/common/TimeField.vue"
import InlinePageNavigation from "../../components/navigation/InlinePageNavigation.vue"
import { formatDisplayDate } from "../../utils/dateFormat.js"
import { useActionConfirmation } from "../../utils/useActionConfirmation.js"
import { todayLocalIso } from "./ieHelpers.js"
import IeSearchSelect from "./IeSearchSelect.vue"
import IeWorkspaceShell from "./IeWorkspaceShell.vue"

const primeToast = useToast()
const confirmAction = useActionConfirmation()

const refs = ref({ workstations: [], work_orders: [], lot_items: [], npt_issues: [], operation_bulletins: [], machines: [], machine_types: [] })
const logs = ref([])
const filterLine = ref("")
const filterDept = ref("")
const saving = ref(false)
const deletingName = ref("")
const errorMsg = ref("")

const todayStr = todayLocalIso()

function blankForm() {
	return {
		name: "",
		npt_date: todayStr,
		supplier: refs.value.workstations?.[0]?.warehouse || "",
		work_station: refs.value.workstations?.[0]?.name || "",
		work_order: "",
		lot: "",
		item: "",
		issue: "",
		responsible_department: "",
		machine_no: "",
		machine_type: "",
		operation_name: "",
		operators_affected: 1,
		breakdown_time: "10:15:00",
		attend_time: "10:20:00",
		solved_time: "10:40:00",
		sam: 3.5,
		plan_eff_percent: 65,
		budget_cost: 9.0,
		remarks: "",
	}
}

const form = ref(blankForm())

function timeToMin(str) {
	if (!str) return null
	const parts = String(str).split(":").map(Number)
	if (parts.length < 2 || Number.isNaN(parts[0])) return null
	return parts[0] * 60 + parts[1]
}

const liveCalc = computed(() => {
	const s = timeToMin(form.value.breakdown_time)
	const e = timeToMin(form.value.solved_time)
	let dur = 0
	if (s !== null && e !== null) {
		dur = e - s
		if (dur < 0) dur += 1440
	}
	const lostMins = dur * Math.max(Number(form.value.operators_affected || 1), 1)
	const sam = Number(form.value.sam || 0)
	const eff = Number(form.value.plan_eff_percent || 65) / 100
	const lostPcs = sam > 0 ? (lostMins / sam) * eff : 0
	const lostVal = lostPcs * Number(form.value.budget_cost || 0)
	return { dur, lostMins, lostPcs, lostVal }
})

const lineFilterOptions = computed(() => (refs.value.workstations || []).map((w) => w.name))
const uniqueDepts = computed(() => [...new Set(logs.value.map((l) => l.responsible_department).filter(Boolean))].sort())
const filteredLogs = computed(() =>
	logs.value.filter((l) => {
		if (filterLine.value && l.work_station !== filterLine.value) return false
		if (filterDept.value && l.responsible_department !== filterDept.value) return false
		return true
	})
)
const totalLostValue = computed(() => filteredLogs.value.reduce((s, l) => s + Number(l.lost_value || 0), 0))

function fmtDate(v) {
	return formatDisplayDate(v, "-")
}

function showToast(msg, severity = "success") {
	primeToast.add({ severity, summary: msg, life: 2600 })
}

function onWsChange() {
	const ws = (refs.value.workstations || []).find((w) => w.name === form.value.work_station)
	if (ws) {
		form.value.supplier = ws.warehouse || ""
		form.value.plan_eff_percent = Number(ws.default_plan_eff_percent || 65)
	}
	if (form.value.lot) onLotChange()
}

function onLotChange() {
	const lotName = form.value.lot || ""
	form.value.work_order = ""
	form.value.item = ""
	if (!lotName) {
		form.value.sam = 0
		form.value.budget_cost = 0
		return
	}
	const lotRow = (refs.value.lot_items || []).find((l) => l.name === lotName)
	const wos = refs.value.work_orders || []
	const wo =
		(form.value.supplier && wos.find((w) => w.lot === lotName && w.supplier === form.value.supplier)) ||
		wos.find((w) => w.lot === lotName) ||
		null
	form.value.item = lotRow?.item || wo?.item || ""
	form.value.work_order = wo?.name || ""
	if (!form.value.supplier && wo?.supplier) form.value.supplier = wo.supplier
	const ob = (refs.value.operation_bulletins || []).find((o) => o.item === form.value.item && o.is_active)
	if (ob) {
		form.value.sam = Number(ob.total_sam || wo?.sewing_sam || 0)
		form.value.budget_cost = Number(ob.total_budget_cost || 0)
	} else {
		form.value.sam = Number(wo?.sewing_sam || 0)
		form.value.budget_cost = 0
	}
}

function onIssueChange() {
	const iss = (refs.value.npt_issues || []).find((i) => i.name === form.value.issue)
	form.value.responsible_department = iss ? iss.responsible_department || "" : ""
}

function onMachineChange() {
	const m = (refs.value.machines || []).find((x) => x.name === form.value.machine_no || x.machine_no === form.value.machine_no)
	if (m) {
		if (m.machine_type) form.value.machine_type = m.machine_type
		if (!form.value.work_station && m.work_station) {
			form.value.work_station = m.work_station
			onWsChange()
		}
	}
}

function resetForm() {
	errorMsg.value = ""
	form.value = blankForm()
}

function editLog(l) {
	form.value = {
		...l,
		breakdown_time: l.breakdown_time && l.breakdown_time.length === 5 ? `${l.breakdown_time}:00` : l.breakdown_time,
		attend_time: l.attend_time && l.attend_time.length === 5 ? `${l.attend_time}:00` : l.attend_time,
		solved_time: l.solved_time && l.solved_time.length === 5 ? `${l.solved_time}:00` : l.solved_time,
	}
	window.scrollTo({ top: 0, behavior: "smooth" })
}

async function saveLog() {
	errorMsg.value = ""
	if (!form.value.work_station || !form.value.issue || !form.value.breakdown_time || !form.value.solved_time) {
		errorMsg.value = "Line, Issue, Breakdown Time, and Solved Time are mandatory."
		return
	}
	saving.value = true
	try {
		const saved = await saveNptLog(form.value)
		await loadLogs()
		resetForm()
		showToast(`Logged ${saved.name} (${saved.lost_minutes} lost mins)`)
	} catch (e) {
		errorMsg.value = e?.message || "Save failed"
	} finally {
		saving.value = false
	}
}

function removeLog(name) {
	if (!name || deletingName.value) return
	confirmAction({
		header: "Delete NPT Incident?",
		message: `Permanently delete NPT log ${name}?`,
		acceptLabel: "Delete Log",
		rejectLabel: "Keep Log",
		acceptSeverity: "danger",
		accept: async () => {
			deletingName.value = name
			errorMsg.value = ""
			try {
				await deleteNptLog(name)
				if (form.value.name === name) resetForm()
				await loadLogs()
				showToast(`Deleted ${name}`)
			} catch (e) {
				errorMsg.value = e?.message || "Failed to delete NPT log"
			} finally {
				deletingName.value = ""
			}
		},
	})
}

async function loadLogs() {
	logs.value = (await listNptLogs()) || []
}

onMounted(async () => {
	try {
		const [r] = await Promise.all([getIeReferenceOptions(), loadLogs()])
		refs.value = r || { workstations: [], work_orders: [], npt_issues: [], operation_bulletins: [] }
		form.value = blankForm()
	} catch (e) {
		errorMsg.value = e?.message || "Failed to load NPT Entry data."
	}
})
</script>

<style scoped>
.ie-npt-grid {
	display: grid;
	grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
	gap: 12px;
	align-items: end;
}
</style>

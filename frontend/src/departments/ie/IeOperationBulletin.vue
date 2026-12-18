<template>
	<IeWorkspaceShell v-slot="{ capability }" title="OB Detail" section="ob">
		<header class="ie-header">
			<div class="ie-header__lead">
				<InlinePageNavigation />
				<div>
					<p class="ie-header__eyebrow">IE · Operation Bulletin</p>
					<h1>OB Detail</h1>
					<p class="ie-header__sub">
						Define style operations using the Sewing Operation link master — SAM, Plan/Hr, Takt Time &amp; Budget Cost (Planned SAM × CPM) compute automatically.
					</p>
				</div>
			</div>
			<div v-if="capability?.can_create" class="ie-header__actions">
				<button type="button" class="ie-btn ie-btn--soft" @click="openNewOpModal">
					<i class="pi pi-bookmark"></i> + New Operation Master
				</button>
				<button type="button" class="ie-btn ie-btn--primary" @click="startNewOb">
					<i class="pi pi-plus"></i> New OB Detail
				</button>
			</div>
		</header>

		<div class="ie-ob-layout">
			<!-- Left OB List -->
			<aside class="ie-panel ie-ob-list">
				<div class="ie-panel__head">
					<h2>OB Details ({{ bulletins.length }})</h2>
				</div>
				<div v-if="loadingList" class="ie-empty">Loading OB Details...</div>
				<div v-else-if="!bulletins.length" class="ie-empty">No OB Details yet. Click "New OB Detail".</div>
				<div v-else class="ie-ob-items">
					<button
						v-for="ob in bulletins"
						:key="ob.name"
						type="button"
						class="ie-ob-item"
						:class="{ 'ie-ob-item--active': form.name === ob.name }"
						@click="selectOb(ob.name)"
					>
						<div class="ie-ob-item__top">
							<strong>{{ ob.style_name }}</strong>
							<span v-if="ob.is_active" class="ie-badge ie-badge--success">Active</span>
						</div>
						<div class="ie-ob-item__meta">
							<span>{{ ob.item }}</span>
							<span>SAM {{ Number(ob.total_sam || 0).toFixed(2) }}m</span>
							<span>₹{{ Number(ob.total_budget_cost || 0).toFixed(2) }}</span>
						</div>
					</button>
				</div>
			</aside>

			<!-- Right OB Editor -->
			<div class="ie-ob-editor">
				<!-- Live Computed KPI Strip -->
				<div class="ie-kpi-grid">
					<div class="ie-kpi ie-kpi--accent">
						<div class="ie-kpi__label">Total SAM</div>
						<div class="ie-kpi__value">{{ computedSummary.totalSam.toFixed(2) }} min</div>
						<div class="ie-kpi__sub">Mach {{ computedSummary.machineSam.toFixed(2) }} · Man {{ computedSummary.manualSam.toFixed(2) }}</div>
					</div>
					<div class="ie-kpi">
						<div class="ie-kpi__label">Total Manpower</div>
						<div class="ie-kpi__value">{{ computedSummary.totalManpower.toFixed(1) }}</div>
						<div class="ie-kpi__sub">{{ computedSummary.ops.toFixed(1) }} Ops · {{ computedSummary.helpers.toFixed(1) }} Helpers</div>
					</div>
					<div class="ie-kpi ie-kpi--success">
						<div class="ie-kpi__label">Target / Shift ({{ form.plan_efficiency_percent }}%)</div>
						<div class="ie-kpi__value">{{ Math.round(computedSummary.shiftTarget) }} pcs</div>
						<div class="ie-kpi__sub">{{ computedSummary.hourlyTarget.toFixed(1) }} pcs/hr · Takt {{ computedSummary.taktSec.toFixed(1) }}s</div>
					</div>
					<div class="ie-kpi">
						<div class="ie-kpi__label">Budget Cost / Pc</div>
						<div class="ie-kpi__value">₹{{ computedSummary.budgetCost.toFixed(2) }}</div>
						<div class="ie-kpi__sub">Plan SAM {{ computedSummary.plannedSam.toFixed(2) }}m × ₹{{ Number(form.target_cpm || 0).toFixed(2) }}</div>
					</div>
				</div>

				<!-- Header Form (No IPD — IE picks Style/Item via LinkField; backend syncs IPD silently) -->
				<div class="ie-panel">
					<div class="ie-panel__head">
						<h2>{{ form.name ? `Edit ${form.name}` : 'New OB Detail' }}</h2>
						<div style="display:flex;gap:8px;align-items:center;">
							<label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;font-weight:600;cursor:pointer;">
								<input v-model="form.is_active" type="checkbox" :true-value="1" :false-value="0" />
								Active OB for Item
							</label>
							<button
								v-if="form.name && capability?.can_delete"
								type="button"
								class="ie-btn ie-btn--danger ie-btn--sm"
								:disabled="deleting"
								@click="removeOb"
							>
								{{ deleting ? 'Deleting...' : 'Delete' }}
							</button>
							<button
								v-if="form.name ? capability?.can_write : capability?.can_create"
								type="button"
								class="ie-btn ie-btn--primary ie-btn--sm"
								:disabled="saving"
								@click="saveOb"
							>
								<i class="pi pi-check"></i> {{ saving ? 'Saving...' : 'Save OB Detail' }}
							</button>
						</div>
					</div>
					<div class="ie-panel__body">
						<div v-if="errorMsg" class="ie-alert ie-alert--danger" style="margin-bottom:12px;">{{ errorMsg }}</div>
						<div class="ie-ob-form-grid">
							<div class="ie-field">
								<label>Style / OB Title *</label>
								<input v-model="form.style_name" class="ie-input" placeholder="e.g. MB EL 22 — Elastic Trunk" />
							</div>
							<div class="ie-field">
								<LinkField
									v-model="form.item"
									doctype="Item"
									label="Item *"
									placeholder="Search Product Item..."
									:filters="{ item_group: 'Products', disabled: 0 }"
									:show-open-button="false"
									show-clear
									@update:model-value="onItemChange"
								/>
							</div>
							<div class="ie-field">
								<label>Style Category</label>
								<input v-model="form.style_category" class="ie-input" placeholder="Trunk / Brief / Vest / Tee" />
							</div>
							<div class="ie-field">
								<label>Working Mins / Shift</label>
								<input v-model.number="form.working_minutes_per_shift" type="number" step="30" min="1" class="ie-input" />
							</div>
							<div class="ie-field">
								<label>Plan Efficiency (%)</label>
								<input v-model.number="form.plan_efficiency_percent" type="number" step="1" min="1" max="150" class="ie-input" />
							</div>
							<div class="ie-field">
								<label>Target CPM (₹/min)</label>
								<input v-model.number="form.target_cpm" type="number" step="0.1" min="0" class="ie-input" />
							</div>
						</div>

						<!-- Machine Breakdown Chips -->
						<div v-if="Object.keys(computedSummary.machineMap).length" class="ie-machine-strip">
							<span class="ie-machine-strip__label">Machine / Manual Summary:</span>
							<span
								v-for="(info, mtype) in computedSummary.machineMap"
								:key="mtype"
								class="ie-badge"
								:class="isManualMachine(mtype) ? 'ie-badge--warn' : ''"
							>
								{{ mtype }}: <strong>{{ info.count }}</strong> ({{ info.sam.toFixed(2) }}m)
							</span>
						</div>
					</div>
				</div>

				<!-- Operations Table using standard LinkField & searchable Machine Select -->
				<div class="ie-panel">
					<div class="ie-panel__head">
						<h2>Operations Breakdown ({{ form.operations.length }})</h2>
						<div style="display:flex;gap:8px;align-items:center;">
							<span style="font-size:12px;color:var(--erp-text-muted);">
								Set Machine = <strong>MANUAL</strong> for helper/manual ops
							</span>
							<button type="button" class="ie-btn ie-btn--soft ie-btn--sm" @click="addRow">
								<i class="pi pi-plus"></i> Add Row
							</button>
						</div>
					</div>
					<div class="ie-table-scroll">
						<table class="ie-table">
							<thead>
								<tr>
									<th style="width:40px;">#</th>
									<th style="min-width:250px;">Operation</th>
									<th style="min-width:145px;">Machine / Manual</th>
									<th class="num" style="width:76px;">Cycle (s)</th>
									<th class="num" style="width:72px;">SAM</th>
									<th class="num" style="width:76px;">Plan SAM</th>
									<th class="num" style="width:78px;">Plan/Hr</th>
									<th class="num" style="width:78px;">Manpower</th>
									<th class="num" style="width:78px;">Budget</th>
									<th style="width:64px;text-align:center;">Last Op</th>
									<th style="width:40px;"></th>
								</tr>
							</thead>
							<tbody>
								<tr v-for="(row, idx) in form.operations" :key="row._uid">
									<td>{{ idx + 1 }}</td>
									<td>
										<LinkField
											v-model="row.operation_name"
											doctype="SD YRP Sewing Operation"
											placeholder="Search Operation..."
											:show-open-button="false"
											cell-editor
											@update:model-value="onOperationPick(row)"
										/>
									</td>
									<td>
										<LinkField
											v-model="row.machine_type"
											doctype="SD YRP Sewing Machine Type"
											placeholder="Search Machine..."
											:filters="{ active: 1 }"
											:show-open-button="false"
											cell-editor
										/>
									</td>
									<td class="num">
										<input
											v-model.number="row.cycle_time_seconds"
											type="number"
											step="1"
											min="0"
											class="ie-cell-input ie-cell-input--num"
											@input="row.sam = Number(((row.cycle_time_seconds || 0) / 60).toFixed(4))"
										/>
									</td>
									<td class="num"><strong>{{ Number(row.sam || 0).toFixed(3) }}</strong></td>
									<td class="num">{{ calcPlannedSam(row).toFixed(3) }}</td>
									<td class="num">{{ calcPlanTargetHr(row).toFixed(1) }}</td>
									<td class="num">
										<input
											v-model.number="row.operators_required"
											type="number"
											step="0.5"
											min="0"
											class="ie-cell-input ie-cell-input--num"
										/>
									</td>
									<td class="num"><strong>₹{{ calcRowBudget(row).toFixed(2) }}</strong></td>
									<td style="text-align:center;">
										<input
											v-model="row.is_last_operation"
											type="checkbox"
											:true-value="1"
											:false-value="0"
											:disabled="hasLastOp && !row.is_last_operation"
											:title="hasLastOp && !row.is_last_operation ? 'Unselect the current Last Operation first' : 'Marks Line Output operation'"
										/>
									</td>
									<td>
										<button type="button" class="ie-btn ie-btn--sm ie-btn--danger" @click="form.operations.splice(idx, 1)">×</button>
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</div>
		</div>

		<!-- Quick-Create Sewing Operation Master Dialog (PrimeVue Dialog) -->
		<Dialog
			v-model:visible="newOpModal.open"
			modal
			:draggable="false"
			header="New Sewing Operation Master"
			:style="{ width: 'min(480px, 95vw)' }"
		>
			<div style="display:flex;flex-direction:column;gap:12px;">
				<div v-if="newOpModal.error" class="ie-alert ie-alert--danger">{{ newOpModal.error }}</div>
				<div class="ie-field">
					<label>Operation Name *</label>
					<input v-model="newOpModal.operation_name" class="ie-input" placeholder="e.g. POUCH PANEL ATTACH" />
				</div>
				<LinkField
					v-model="newOpModal.default_machine_type"
					doctype="SD YRP Sewing Machine Type"
					label="Default Machine / Manual Type"
					placeholder="Search Machine Type..."
					:filters="{ active: 1 }"
					:show-open-button="false"
				/>
				<div class="ie-field">
					<label>Default Cycle Time (seconds)</label>
					<input v-model.number="newOpModal.default_cycle_time_seconds" type="number" step="1" min="1" class="ie-input" />
				</div>
			</div>
			<template #footer>
				<button type="button" class="ie-btn" @click="newOpModal.open = false">Cancel</button>
				<button type="button" class="ie-btn ie-btn--primary" :disabled="!newOpModal.operation_name.trim()" @click="saveNewOpMaster">
					Create Operation
				</button>
			</template>
		</Dialog>

	</IeWorkspaceShell>
</template>

<script setup>
import Dialog from "primevue/dialog"
import { useToast } from "primevue/usetoast"
import { computed, onMounted, ref } from "vue"

import {
	createSewingOperation,
	deleteOperationBulletin,
	getIeReferenceOptions,
	getOperationBulletin,
	listOperationBulletins,
	saveOperationBulletin,
} from "../../api/ie.js"
import LinkField from "../../components/common/LinkField.vue"
import InlinePageNavigation from "../../components/navigation/InlinePageNavigation.vue"
import { useActionConfirmation } from "../../utils/useActionConfirmation.js"
import IeWorkspaceShell from "./IeWorkspaceShell.vue"

const primeToast = useToast()
const confirmAction = useActionConfirmation()

const bulletins = ref([])
const refs = ref({ items: [], operations: [], machine_types: [] })
const loadingList = ref(true)
const saving = ref(false)
const deleting = ref(false)
const errorMsg = ref("")
let selectSeq = 0

let rowUidSeq = 0
const nextRowUid = () => `ob-${++rowUidSeq}`

const newOpModal = ref({
	open: false,
	operation_name: "",
	default_machine_type: "4TH O/L",
	default_cycle_time_seconds: 30,
	error: "",
})

function isManualMachine(mtype) {
	const key = String(mtype || "").trim()
	if (!key) return false
	if (key.toUpperCase().startsWith("MANUAL")) return true
	const found = (refs.value.machine_types || []).find((m) => m.name === key || m.machine_type === key)
	return Boolean(found?.is_manual)
}

function blankForm() {
	return {
		name: "",
		style_name: "",
		item: "",
		style_category: "",
		is_active: 1,
		working_minutes_per_shift: 480,
		plan_efficiency_percent: 65,
		target_cpm: 1.9,
		operations: [
			{
				_uid: nextRowUid(),
				operation_name: "",
				machine_type: "4TH O/L",
				cycle_time_seconds: 30,
				sam: 0.5,
				operators_required: 1,
				is_last_operation: 0,
			},
		],
	}
}

const form = ref(blankForm())
const hasLastOp = computed(() => (form.value.operations || []).some((r) => Boolean(r.is_last_operation)))

function calcPlannedSam(row) {
	const sam = Number(row.sam ?? 0)
	const eff = Number(form.value.plan_efficiency_percent ?? 65) / 100
	return sam > 0 && eff > 0 ? sam / eff : 0
}

function calcPlanTargetHr(row) {
	const ps = calcPlannedSam(row)
	return ps > 0 ? 60 / ps : 0
}

function calcRowBudget(row) {
	return calcPlannedSam(row) * Number(form.value.target_cpm ?? 1.9)
}

const computedSummary = computed(() => {
	let totalSam = 0
	let machineSam = 0
	let manualSam = 0
	let ops = 0
	let helpers = 0
	let plannedSam = 0
	let budgetCost = 0
	const machineMap = {}

	for (const r of form.value.operations || []) {
		const sam = Number(r.sam ?? 0)
		const isMan = isManualMachine(r.machine_type)
		const mp = Number(r.operators_required ?? 0)
		totalSam += sam
		if (isMan) {
			manualSam += sam
			helpers += mp
		} else {
			machineSam += sam
			ops += mp
		}
		plannedSam += calcPlannedSam(r)
		budgetCost += calcRowBudget(r)
		const mt = (r.machine_type || (isMan ? "MANUAL" : "GENERAL")).trim()
		if (!machineMap[mt]) machineMap[mt] = { count: 0, sam: 0 }
		machineMap[mt].count += mp
		machineMap[mt].sam += sam
	}
	const totalManpower = ops + helpers
	const workMins = Number(form.value.working_minutes_per_shift ?? 480)
	const planEff = Number(form.value.plan_efficiency_percent ?? 65) / 100
	const shiftTarget = totalSam > 0 && totalManpower > 0 ? (totalManpower * workMins * planEff) / totalSam : 0
	const hourlyTarget = workMins > 0 ? shiftTarget / (workMins / 60) : 0
	const taktSec = shiftTarget > 0 ? (workMins * 60) / shiftTarget : 0
	return { totalSam, machineSam, manualSam, plannedSam, ops, helpers, totalManpower, shiftTarget, hourlyTarget, taktSec, budgetCost, machineMap }
})

function showToast(msg, severity = "success") {
	primeToast.add({ severity, summary: msg, life: 2600 })
}

function onItemChange() {
	if (!form.value.style_name && form.value.item) form.value.style_name = form.value.item
}

function onOperationPick(row) {
	const match = (refs.value.operations || []).find(
		(o) => o.operation_name.toLowerCase() === String(row.operation_name || "").trim().toLowerCase()
	)
	if (match) {
		row.operation_name = match.operation_name
		if (match.default_machine_type) row.machine_type = match.default_machine_type
		if (Number(match.default_cycle_time_seconds) > 0) {
			row.cycle_time_seconds = Number(match.default_cycle_time_seconds)
			row.sam = Number((row.cycle_time_seconds / 60).toFixed(4))
		}
	}
}

function openNewOpModal() {
	newOpModal.value = { open: true, operation_name: "", default_machine_type: "4TH O/L", default_cycle_time_seconds: 30, error: "" }
}

async function saveNewOpMaster() {
	newOpModal.value.error = ""
	try {
		const created = await createSewingOperation({
			operation_name: newOpModal.value.operation_name.trim(),
			default_machine_type: newOpModal.value.default_machine_type,
			default_cycle_time_seconds: newOpModal.value.default_cycle_time_seconds,
		})
		const r = await getIeReferenceOptions()
		refs.value = r || refs.value
		newOpModal.value.open = false
		showToast(`Operation "${created.operation_name}" added to master`)
	} catch (e) {
		newOpModal.value.error = e?.message || "Unable to create operation"
	}
}

function startNewOb() {
	errorMsg.value = ""
	form.value = blankForm()
}

function addRow() {
	form.value.operations.push({
		_uid: nextRowUid(),
		operation_name: "",
		machine_type: "4TH O/L",
		cycle_time_seconds: 24,
		sam: 0.4,
		operators_required: 1,
		is_last_operation: 0,
	})
}

async function selectOb(name) {
	const seq = ++selectSeq
	errorMsg.value = ""
	try {
		const doc = await getOperationBulletin(name)
		if (seq !== selectSeq) return
		form.value = {
			name: doc.name,
			style_name: doc.style_name || "",
			item: doc.item || "",
			style_category: doc.style_category || "",
			is_active: doc.is_active ? 1 : 0,
			working_minutes_per_shift: Number(doc.working_minutes_per_shift ?? 480),
			plan_efficiency_percent: Number(doc.plan_efficiency_percent ?? 65),
			target_cpm: Number(doc.target_cpm ?? 1.9),
			operations: (doc.operations || []).map((o) => ({
				_uid: o.name || nextRowUid(),
				seq_no: o.seq_no,
				operation_name: o.operation_name,
				machine_type: o.machine_type || (o.operation_type === "Manual" ? "MANUAL" : "4TH O/L"),
				cycle_time_seconds: Number(o.cycle_time_seconds ?? 0),
				sam: Number(o.sam ?? 0),
				operators_required: Number(o.operators_required ?? o.helpers_required ?? 1),
				is_last_operation: o.is_last_operation ? 1 : 0,
				remarks: o.remarks || "",
			})),
		}
	} catch (e) {
		if (seq === selectSeq) errorMsg.value = e?.message || "Unable to load Operation Bulletin"
	}
}

async function saveOb() {
	errorMsg.value = ""
	if (!form.value.style_name || !form.value.item) {
		errorMsg.value = "Style Title and Item are mandatory."
		return
	}
	saving.value = true
	try {
		const saved = await saveOperationBulletin(form.value)
		const [r] = await Promise.all([getIeReferenceOptions(), loadList()])
		refs.value = r || refs.value
		await selectOb(saved.name)
		showToast(`Saved ${saved.name} · SAM ${Number(saved.total_sam).toFixed(2)}m · Budget ₹${Number(saved.total_budget_cost).toFixed(2)}`)
	} catch (e) {
		errorMsg.value = e?.message || "Failed to save Operation Bulletin"
	} finally {
		saving.value = false
	}
}

function removeOb() {
	const targetName = form.value.name
	if (!targetName || deleting.value) return
	confirmAction({
		header: "Delete OB Detail?",
		message: `Permanently delete Operation Bulletin ${targetName} (${form.value.style_name || form.value.item})?`,
		acceptLabel: "Delete OB",
		rejectLabel: "Keep OB",
		acceptSeverity: "danger",
		accept: async () => {
			deleting.value = true
			errorMsg.value = ""
			try {
				await deleteOperationBulletin(targetName)
				showToast(`Deleted ${targetName}`)
				await loadList()
				if (bulletins.value.length) await selectOb(bulletins.value[0].name)
				else startNewOb()
			} catch (e) {
				errorMsg.value = e?.message || "Delete failed"
			} finally {
				deleting.value = false
			}
		},
	})
}

async function loadList() {
	loadingList.value = true
	try {
		bulletins.value = (await listOperationBulletins()) || []
	} finally {
		loadingList.value = false
	}
}

onMounted(async () => {
	try {
		const [r] = await Promise.all([getIeReferenceOptions(), loadList()])
		refs.value = r || { items: [], operations: [] }
		if (bulletins.value.length) {
			await selectOb(bulletins.value[0].name)
		}
	} catch (e) {
		errorMsg.value = e?.message || "Failed to load Operation Bulletins."
	}
})
</script>

<style scoped>
.ie-ob-layout {
	display: grid;
	grid-template-columns: 280px minmax(0, 1fr);
	gap: 14px;
	align-items: start;
}

.ie-ob-items {
	display: flex;
	flex-direction: column;
	max-height: 70vh;
	overflow: auto;
}

.ie-ob-item {
	text-align: left;
	padding: 11px 14px;
	border: 0;
	border-bottom: 1px solid var(--erp-border-subtle);
	background: transparent;
	cursor: pointer;
	display: flex;
	flex-direction: column;
	gap: 4px;
	font-family: inherit;
}

.ie-ob-item:hover { background: var(--erp-surface-muted); }
.ie-ob-item--active {
	background: var(--erp-accent-soft);
	box-shadow: inset 3px 0 0 var(--erp-accent);
}

.ie-ob-item__top {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 6px;
	font-size: 13px;
	color: var(--erp-text);
}

.ie-ob-item__meta {
	display: flex;
	gap: 10px;
	font-size: 11.5px;
	color: var(--erp-text-muted);
}

.ie-ob-editor {
	display: flex;
	flex-direction: column;
	gap: 14px;
	min-width: 0;
}

.ie-ob-form-grid {
	display: grid;
	grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
	gap: 10px;
	align-items: end;
}

.ie-machine-strip {
	margin-top: 12px;
	padding-top: 10px;
	border-top: 1px dashed var(--erp-border);
	display: flex;
	align-items: center;
	gap: 8px;
	flex-wrap: wrap;
}

.ie-machine-strip__label {
	font-size: 11.5px;
	font-weight: 600;
	color: var(--erp-text-muted);
}

@media (max-width: 960px) {
	.ie-ob-layout { grid-template-columns: 1fr; }
}
</style>

<template>
	<IeWorkspaceShell v-slot="{ capabilities, capability }" title="IE Hourly Entry" section="hourly">
		<header class="ie-header">
			<div class="ie-header__lead">
				<InlinePageNavigation />
				<div>
					<p class="ie-header__eyebrow">IE · Operator &amp; Checker Performance</p>
					<h1>IE Hourly Entry</h1>
					<p class="ie-header__sub">
						Select a Lot and Sewing Line to auto-load Operation Bulletin steps &amp; line operators. Supports dynamic hours (4h, 8h, 12h, 15h+).
					</p>
				</div>
			</div>
			<div class="ie-header__actions">
				<button
					type="button"
					class="ie-btn"
					:class="{ 'ie-btn--primary': activeTab === 'operator' }"
					@click="activeTab = 'operator'"
				>
					Operator Hourly Detail
				</button>
				<button
					type="button"
					class="ie-btn"
					:class="{ 'ie-btn--primary': activeTab === 'checker' }"
					@click="activeTab = 'checker'"
				>
					Checker &amp; AQL Detail
				</button>
			</div>
		</header>

		<!-- ==================== OPERATOR HOURLY TAB ==================== -->
		<template v-if="activeTab === 'operator'">
			<div class="ie-toolbar">
				<div class="ie-field" style="min-width:250px;">
					<IeSearchSelect
						v-model="selectedHourlyName"
						:options="hourlyEntryOptions"
						label="Saved Details"
						placeholder="+ New Operator Hourly Detail"
						show-clear
						@change="onSelectHourly"
					/>
				</div>
				<div class="ie-field" style="min-width:165px;">
					<DateField
						v-model="opForm.entry_date"
						label="Date"
					/>
				</div>
				<div class="ie-field" style="min-width:185px;">
					<LinkField
						v-model="opForm.work_station"
						doctype="YRP Work Station"
						label="Sewing Line"
						placeholder="Search Sewing Line..."
						:filters="{ process_name: 'Stitching', disabled: 0 }"
						:show-open-button="false"
						@update:model-value="onWsChange"
					/>
				</div>
				<div class="ie-field" style="min-width:210px;">
					<LinkField
						v-model="opForm.lot"
						doctype="SD YRP Lot"
						label="Lot"
						placeholder="Search Lot..."
						:filters="{ item: ['is', 'set'] }"
						:show-open-button="false"
						show-clear
						@update:model-value="onLotSelected"
					/>
				</div>
				<button type="button" class="ie-btn ie-btn--soft" @click="prefillFromOb">
					<i class="pi pi-bolt"></i> Load OB Ops
				</button>
				<div class="ie-hour-stepper">
					<button
						type="button"
						class="ie-btn"
						:disabled="opForm.max_hours <= 1"
						:title="`Remove hour column H${opForm.max_hours}`"
						@click="removeHourColumn"
					>
						<i class="pi pi-minus"></i> H{{ opForm.max_hours }}
					</button>
					<button
						type="button"
						class="ie-btn"
						:disabled="opForm.max_hours >= 24"
						:title="`Add hour column H${opForm.max_hours + 1}`"
						@click="addHourColumn"
					>
						<i class="pi pi-plus"></i> H{{ opForm.max_hours + 1 }}
					</button>
				</div>
				<button
					v-if="opForm.name ? capability?.can_write : capability?.can_create"
					type="button"
					class="ie-btn ie-btn--primary"
					:disabled="saving"
					@click="saveOpEntry"
				>
					<i class="pi pi-check"></i> {{ saving ? 'Saving...' : 'Save Detail' }}
				</button>
			</div>

			<!-- Live KPI Strip -->
			<div class="ie-kpi-grid">
				<div class="ie-kpi ie-kpi--accent">
					<div class="ie-kpi__label">Line Output (Last Op)</div>
					<div class="ie-kpi__value">{{ Math.round(opLiveSummary.lineOutput) }} pcs</div>
					<div class="ie-kpi__sub">{{ opForm.item || 'Select Lot' }} · {{ opForm.lot || '-' }}</div>
				</div>
				<div class="ie-kpi ie-kpi--success">
					<div class="ie-kpi__label">Line Efficiency</div>
					<div class="ie-kpi__value">{{ opLiveSummary.lineEff.toFixed(1) }}%</div>
					<div class="ie-kpi__sub">Earned {{ opLiveSummary.earned.toFixed(0) }}m / Avail {{ opLiveSummary.avail.toFixed(0) }}m</div>
				</div>
				<div class="ie-kpi">
					<div class="ie-kpi__label">Active Hours Grid</div>
					<div class="ie-kpi__value">H1 – H{{ opForm.max_hours }}</div>
					<div class="ie-kpi__sub">Dynamic — add up to 15h, 16h+ anytime</div>
				</div>
				<div class="ie-kpi">
					<div class="ie-kpi__label">Operators / Helpers</div>
					<div class="ie-kpi__value">{{ opForm.entries.length }} / {{ opForm.helpers.length }}</div>
					<div class="ie-kpi__sub">Supervisor: {{ opForm.supervisor || '-' }}</div>
				</div>
			</div>

			<div v-if="hrWarning" class="ie-alert ie-alert--warn">{{ hrWarning }}</div>
			<div v-if="errorMsg" class="ie-alert ie-alert--danger">{{ errorMsg }}</div>

			<!-- Operator Hourly Matrix -->
			<div class="ie-panel">
				<div class="ie-panel__head">
					<h2>Operator Hourly Production Matrix (1 Employee / Row)</h2>
					<button type="button" class="ie-btn ie-btn--soft ie-btn--sm" @click="addOpRow">
						<i class="pi pi-plus"></i> Add Operator Row
					</button>
				</div>
				<div class="ie-table-scroll">
					<table class="ie-table ie-hourly-matrix">
						<thead>
							<tr>
								<th class="ie-col-operator">Operator</th>
								<th class="ie-col-operation">Operation</th>
								<th style="width:62px;">SAM</th>
								<th style="width:46px;" title="Last Operation = Line Output">Last</th>
								<th v-for="h in hourColumns" :key="h" style="width:56px;">H{{ h }}</th>
								<th style="width:48px;">Hrs</th>
								<th style="width:64px;">Total</th>
								<th style="width:68px;">Eff %</th>
								<th style="width:36px;"></th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="(row, idx) in opForm.entries" :key="row._uid">
								<td class="ie-col-operator">
									<IeSearchSelect
										v-model="row.employee"
										:options="operatorOptions"
										placeholder="Search Operator..."
										compact
										@change="syncEmpName(row)"
									/>
								</td>
								<td class="ie-col-operation">
									<LinkField
										v-model="row.operation_name"
										doctype="SD YRP Sewing Operation"
										placeholder="Search Operation..."
										:show-open-button="false"
										cell-editor
										@update:model-value="syncOpSam(row)"
									/>
								</td>
								<td class="ie-cell-center">
									<strong>{{ Number(row.sam || 0).toFixed(3) }}</strong>
								</td>
								<td class="ie-cell-center">
									<input
										v-model="row.is_last_operation"
										type="checkbox"
										:true-value="1"
										:false-value="0"
										:disabled="hasLastOp && !row.is_last_operation"
										:title="hasLastOp && !row.is_last_operation ? 'Unselect the current Last Operation first' : 'Mark as Last Operation (Line Output)'"
									/>
								</td>
								<td v-for="h in hourColumns" :key="h" class="ie-cell-center">
									<input
										:value="row.hourly[String(h)] ?? ''"
										type="number"
										min="0"
										class="ie-cell-input ie-hour-input"
										@input="setHourVal(row, h, $event.target.value)"
									/>
								</td>
								<td class="ie-cell-center"><strong>{{ rowMetrics(row).hrs }}</strong></td>
								<td class="ie-cell-center"><strong>{{ rowMetrics(row).total }}</strong></td>
								<td class="ie-cell-center">
									<span class="ie-badge" :class="effBadge(rowMetrics(row).eff)">
										{{ rowMetrics(row).eff.toFixed(1) }}%
									</span>
								</td>
								<td>
									<button type="button" class="ie-btn ie-btn--sm ie-btn--danger" @click="opForm.entries.splice(idx, 1)">×</button>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>

			<!-- Line Helpers Section -->
			<div class="ie-panel">
				<div class="ie-panel__head">
					<h3>Line Helpers (Included in Line Available Mins)</h3>
					<button type="button" class="ie-btn ie-btn--soft ie-btn--sm" @click="addHelperRow">
						<i class="pi pi-plus"></i> Add Helper
					</button>
				</div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr>
								<th style="min-width:220px;">Helper</th>
								<th>Agent</th>
								<th class="num" style="width:120px;">Hours Worked</th>
								<th>Remarks</th>
								<th style="width:42px;"></th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="!opForm.helpers.length">
								<td colspan="5" style="text-align:center;color:var(--erp-text-muted);">No line helpers added.</td>
							</tr>
							<tr v-for="(h, idx) in opForm.helpers" :key="h._uid">
								<td>
									<IeSearchSelect
										v-model="h.employee"
										:options="helperOptions"
										placeholder="Search Helper..."
										compact
										@change="syncHelperName(h)"
									/>
								</td>
								<td>{{ h.manpower_agent || 'Direct' }}</td>
								<td class="num">
									<input v-model.number="h.hours_worked" type="number" step="0.5" min="0" class="ie-cell-input ie-cell-input--num" />
								</td>
								<td><input v-model="h.remarks" class="ie-cell-input" placeholder="Optional note" /></td>
								<td><button type="button" class="ie-btn ie-btn--sm ie-btn--danger" @click="opForm.helpers.splice(idx, 1)">×</button></td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== CHECKER & AQL TAB ==================== -->
		<template v-else>
			<div class="ie-toolbar">
				<div class="ie-field" style="min-width:165px;">
					<DateField
						v-model="chkForm.entry_date"
						label="Date"
						@update:model-value="loadCheckerForDateUnit"
					/>
				</div>
				<div class="ie-field" style="min-width:210px;">
					<LinkField
						v-model="chkForm.supplier"
						doctype="Supplier"
						label="Sewing Unit"
						placeholder="Search Sewing Unit..."
						:filters="{ is_company_location: 1 }"
						:show-open-button="false"
						@update:model-value="loadCheckerForDateUnit"
					/>
				</div>
				<button type="button" class="ie-btn ie-btn--soft" @click="addCheckerRow">
					<i class="pi pi-plus"></i> Add Checker Row
				</button>
				<button
					v-if="chkForm.name ? capabilities?.sections?.checker?.can_write : capabilities?.sections?.checker?.can_create"
					type="button"
					class="ie-btn ie-btn--primary"
					:disabled="saving"
					@click="saveChkEntry"
				>
					<i class="pi pi-check"></i> {{ saving ? 'Saving...' : 'Save Checker Detail' }}
				</button>
			</div>

			<div v-if="hrWarning" class="ie-alert ie-alert--warn">{{ hrWarning }}</div>
			<div v-if="errorMsg" class="ie-alert ie-alert--danger">{{ errorMsg }}</div>

			<div class="ie-panel">
				<div class="ie-panel__head">
					<h2>Checker Performance &amp; AQL Audit Entry</h2>
					<span style="font-size:12px;color:var(--erp-text-muted);">
						{{ chkForm.name ? `Editing ${chkForm.name}` : 'New entry for selected date & unit' }} · Working hours unbounded (4h, 8h, 12h, 15h+).
					</span>
				</div>
				<div class="ie-table-scroll">
					<table class="ie-table ie-hourly-matrix">
						<thead>
							<tr>
								<th class="ie-col-checker">Checker</th>
								<th class="ie-col-line">Line</th>
								<th class="ie-col-lot">Lot</th>
								<th style="width:62px;">Hrs</th>
								<th style="width:64px;">Pass</th>
								<th style="width:64px;">Rework</th>
								<th style="width:64px;">Recheck</th>
								<th style="width:64px;">OT Pass</th>
								<th style="width:62px;">Total</th>
								<th style="width:64px;">AQL Tot</th>
								<th style="width:64px;">AQL Pass</th>
								<th style="width:64px;">Eff %</th>
								<th style="width:64px;">AQL %</th>
								<th style="width:36px;"></th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="!chkForm.entries.length">
								<td colspan="14" class="ie-empty">No checker rows for this date &amp; unit yet. Click "+ Add Checker Row".</td>
							</tr>
							<tr v-for="(row, idx) in chkForm.entries" :key="row._uid">
								<td class="ie-col-checker">
									<IeSearchSelect
										v-model="row.checker"
										:options="checkerOptions"
										placeholder="Search Checker..."
										compact
										@change="syncCheckerName(row)"
									/>
								</td>
								<td class="ie-col-line">
									<LinkField
										v-model="row.work_station"
										doctype="YRP Work Station"
										placeholder="Line..."
										:filters="{ process_name: 'Stitching', disabled: 0 }"
										:show-open-button="false"
										cell-editor
									/>
								</td>
								<td class="ie-col-lot">
									<LinkField
										v-model="row.lot"
										doctype="SD YRP Lot"
										placeholder="Search Lot..."
										:filters="{ item: ['is', 'set'] }"
										:show-open-button="false"
										cell-editor
										@update:model-value="syncCheckerLot(row)"
									/>
								</td>
								<td class="ie-cell-center"><input v-model.number="row.working_hours" type="number" step="0.5" class="ie-cell-input ie-hour-input" /></td>
								<td class="ie-cell-center"><input v-model.number="row.pass_qty" type="number" class="ie-cell-input ie-hour-input" /></td>
								<td class="ie-cell-center"><input v-model.number="row.rework_qty" type="number" class="ie-cell-input ie-hour-input" /></td>
								<td class="ie-cell-center"><input v-model.number="row.recheck_qty" type="number" class="ie-cell-input ie-hour-input" /></td>
								<td class="ie-cell-center"><input v-model.number="row.ot_pass_qty" type="number" class="ie-cell-input ie-hour-input" /></td>
								<td class="ie-cell-center"><strong>{{ checkerTotal(row) }}</strong></td>
								<td class="ie-cell-center"><input v-model.number="row.aql_total_qty" type="number" class="ie-cell-input ie-hour-input" /></td>
								<td class="ie-cell-center"><input v-model.number="row.aql_pass_qty" type="number" class="ie-cell-input ie-hour-input" /></td>
								<td class="ie-cell-center"><span class="ie-badge" :class="effBadge(checkerEff(row))">{{ checkerEff(row).toFixed(1) }}%</span></td>
								<td class="ie-cell-center"><span class="ie-badge" :class="checkerQual(row) >= 95 ? 'ie-badge--success' : 'ie-badge--warn'">{{ checkerQual(row).toFixed(1) }}%</span></td>
								<td><button type="button" class="ie-btn ie-btn--sm ie-btn--danger" @click="chkForm.entries.splice(idx, 1)">×</button></td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

	</IeWorkspaceShell>
</template>

<script setup>
import { useToast } from "primevue/usetoast"
import { computed, onMounted, ref } from "vue"

import {
	getCheckerEntry,
	getHourlyEntry,
	getHrSewingEmployees,
	getIeReferenceOptions,
	listCheckerEntries,
	listHourlyEntries,
	prefillHourlyFromLotOrWo,
	saveCheckerEntry,
	saveHourlyEntry,
} from "../../api/ie.js"
import DateField from "../../components/common/DateField.vue"
import LinkField from "../../components/common/LinkField.vue"
import InlinePageNavigation from "../../components/navigation/InlinePageNavigation.vue"
import { formatDisplayDate } from "../../utils/dateFormat.js"
import { useActionConfirmation } from "../../utils/useActionConfirmation.js"
import { todayLocalIso } from "./ieHelpers.js"
import IeSearchSelect from "./IeSearchSelect.vue"
import IeWorkspaceShell from "./IeWorkspaceShell.vue"

const primeToast = useToast()
const confirmAction = useActionConfirmation()
let rowUidSeq = 0
const nextRowUid = () => `hr-${++rowUidSeq}`

const activeTab = ref("operator")
const refs = ref({ workstations: [], suppliers: [], items: [], work_orders: [], lot_items: [], operations: [] })
const allHrEmps = ref([])
const hrWarning = ref("")
const hrCache = new Map()
let hrLoadSeq = 0
let hourlySelectSeq = 0
let checkerSelectSeq = 0
let prefillSeq = 0

const hourlyList = ref([])
const checkerList = ref([])
const selectedHourlyName = ref("")
const selectedCheckerName = ref("")
const saving = ref(false)
const errorMsg = ref("")

const todayStr = todayLocalIso()

function blankOpForm() {
	return {
		name: "",
		entry_date: todayStr,
		supplier: refs.value.suppliers?.[0] || "",
		work_station: refs.value.workstations?.[0]?.name || "",
		work_order: "",
		lot: "",
		item: "",
		operation_bulletin: "",
		supervisor: "",
		max_hours: 10,
		entries: [],
		helpers: [],
	}
}

function blankChkForm() {
	return {
		name: "",
		entry_date: todayStr,
		supplier: refs.value.suppliers?.[0] || "",
		work_station: "",
		entries: [],
	}
}

const opForm = ref(blankOpForm())
const chkForm = ref(blankChkForm())

function fmtDate(v) {
	return formatDisplayDate(v, "-")
}

const hourlyEntryOptions = computed(() =>
	hourlyList.value.map((h) => ({
		value: h.name,
		label: `${fmtDate(h.entry_date)} · ${h.work_station} · ${h.lot || h.item || h.name}`,
	}))
)

const operatorOptions = computed(() =>
	allHrEmps.value
		.filter((e) => !(e.designation || "").toUpperCase().includes("SUPERVISOR"))
		.map((e) => ({ value: e.name, label: `${e.employee_name} (${e.name})` }))
)

const helperOptions = computed(() =>
	allHrEmps.value
		.filter((e) => (e.designation || "").toUpperCase().includes("HELPER"))
		.map((e) => ({ value: e.name, label: `${e.employee_name} (${e.name})` }))
)

const checkerOptions = computed(() => {
	const list = allHrEmps.value.filter((e) => (e.designation || "").toUpperCase().includes("CHECKER"))
	return (list.length ? list : allHrEmps.value).map((e) => ({ value: e.name, label: `${e.employee_name} (${e.name})` }))
})

const hourColumns = computed(() => Array.from({ length: Number(opForm.value.max_hours || 10) }, (_, i) => i + 1))
const hasLastOp = computed(() => (opForm.value.entries || []).some((r) => Boolean(r.is_last_operation)))

function setHourVal(row, h, val) {
	if (!row.hourly) row.hourly = {}
	if (val === "" || val === null) delete row.hourly[String(h)]
	else row.hourly[String(h)] = Number(val)
}

function rowMetrics(row) {
	const hmap = row.hourly || {}
	const keys = Object.keys(hmap).filter((k) => hmap[k] !== "" && hmap[k] !== null && hmap[k] !== undefined)
	const hrs = keys.length
	const total = keys.reduce((s, k) => s + Number(hmap[k] || 0), 0)
	const avail = hrs * 60
	const earned = total * Number(row.sam || 0)
	const eff = avail > 0 ? (earned / avail) * 100 : 0
	return { hrs, total, avail, earned, eff }
}

const opLiveSummary = computed(() => {
	let lineOutput = 0
	let avail = 0
	let earned = 0
	for (const r of opForm.value.entries || []) {
		const m = rowMetrics(r)
		avail += m.avail
		earned += m.earned
		if (r.is_last_operation) lineOutput += m.total
	}
	for (const h of opForm.value.helpers || []) {
		avail += Number(h.hours_worked || 0) * 60
	}
	return { lineOutput, avail, earned, lineEff: avail > 0 ? (earned / avail) * 100 : 0 }
})

function effBadge(eff) {
	if (eff >= 65) return "ie-badge--success"
	if (eff >= 45) return "ie-badge--warn"
	return "ie-badge--danger"
}

function checkerTotal(r) {
	return Number(r.pass_qty || 0) + Number(r.rework_qty || 0) + Number(r.recheck_qty || 0) + Number(r.ot_pass_qty || 0) + Number(r.ot_rework_qty || 0)
}
function checkerEff(r) {
	const target = Number(r.working_hours || 0) * Number(r.target_per_hour || 100)
	return target > 0 ? (checkerTotal(r) / target) * 100 : 0
}
function checkerQual(r) {
	const tot = Number(r.aql_total_qty || 0)
	return tot > 0 ? (Number(r.aql_pass_qty || 0) / tot) * 100 : 0
}

function showToast(msg, severity = "success") {
	primeToast.add({ severity, summary: msg, life: 2600 })
}

async function loadHrEmployeesForContext({ workStation = "", supplier = "" } = {}) {
	const wsList = refs.value.workstations || []
	const matchedWs =
		(workStation && wsList.find((w) => w.name === workStation)) ||
		(supplier && wsList.find((w) => w.warehouse === supplier && (w.hr_department || w.hr_branch))) ||
		wsList.find((w) => w.hr_department || w.hr_branch) ||
		null
	const params = {}
	if (matchedWs?.hr_branch) params.branch = matchedWs.hr_branch
	if (matchedWs?.hr_department) params.department = matchedWs.hr_department
	const cacheKey = `${params.branch || "*"}::${params.department || "*"}`
	if (hrCache.has(cacheKey)) {
		allHrEmps.value = hrCache.get(cacheKey)
		hrWarning.value = ""
		return
	}
	const seq = ++hrLoadSeq
	try {
		const rows = (await getHrSewingEmployees(params)) || []
		if (seq !== hrLoadSeq) return
		hrCache.set(cacheKey, rows)
		allHrEmps.value = rows
		hrWarning.value = ""
	} catch (e) {
		if (seq !== hrLoadSeq) return
		allHrEmps.value = []
		hrWarning.value = `HRMS employee sync unavailable (${e?.message || "network error"}). Operator/Checker dropdowns may be empty.`
	}
}

function addHourColumn() {
	const curr = Number(opForm.value.max_hours || 10)
	if (curr >= 24) return
	opForm.value.max_hours = curr + 1
}

function removeHourColumn() {
	const curr = Number(opForm.value.max_hours || 10)
	if (curr <= 1) return
	const key = String(curr)
	const hasValues = (opForm.value.entries || []).some((row) => {
		const v = row.hourly?.[key]
		return v !== undefined && v !== null && v !== ""
	})
	const applyRemove = () => {
		for (const row of opForm.value.entries || []) {
			if (row.hourly && key in row.hourly) {
				delete row.hourly[key]
			}
		}
		opForm.value.max_hours = curr - 1
	}
	if (!hasValues) {
		applyRemove()
		return
	}
	confirmAction({
		header: `Remove Hour H${curr}?`,
		message: `Hour H${curr} has production values entered. Removing it will clear those entries for H${curr}.`,
		acceptLabel: `Remove H${curr}`,
		rejectLabel: "Keep Column",
		acceptSeverity: "danger",
		accept: applyRemove,
	})
}

function resolveWoForLot(lot, supplier) {
	if (!lot) return null
	const wos = refs.value.work_orders || []
	return (
		(supplier && wos.find((w) => w.lot === lot && w.supplier === supplier)) ||
		wos.find((w) => w.lot === lot) ||
		null
	)
}

function onWsChange() {
	const ws = (refs.value.workstations || []).find((w) => w.name === opForm.value.work_station)
	if (ws) {
		if (ws.warehouse) opForm.value.supplier = ws.warehouse
		if (ws.supervisor) opForm.value.supervisor = ws.supervisor
	}
	if (opForm.value.lot) {
		const wo = resolveWoForLot(opForm.value.lot, opForm.value.supplier)
		opForm.value.work_order = wo?.name || ""
	}
	loadHrEmployeesForContext({ workStation: opForm.value.work_station, supplier: opForm.value.supplier })
}

async function onLotSelected() {
	const lotName = opForm.value.lot || ""
	opForm.value.work_order = ""
	opForm.value.item = ""
	opForm.value.operation_bulletin = ""
	if (!lotName) return
	const lotRow = (refs.value.lot_items || []).find((l) => l.name === lotName)
	const wo = resolveWoForLot(lotName, opForm.value.supplier)
	opForm.value.item = lotRow?.item || wo?.item || ""
	opForm.value.work_order = wo?.name || ""
	if (!opForm.value.supplier && wo?.supplier) opForm.value.supplier = wo.supplier
	if (!opForm.value.entries.length) {
		await prefillFromOb()
	}
}

function syncOpSam(row) {
	const op = (refs.value.operations || []).find((o) => o.operation_name === row.operation_name)
	if (op && Number(op.default_cycle_time_seconds) > 0) {
		row.sam = Number((Number(op.default_cycle_time_seconds) / 60).toFixed(4))
		row.machine_type = op.default_machine_type || row.machine_type
	}
}

function syncEmpName(row) {
	const e = allHrEmps.value.find((x) => x.name === row.employee)
	if (e) {
		row.employee_name = e.employee_name
		row.designation = e.designation || "OPERATOR"
		row.manpower_agent = e.manpower_agent || "Direct"
	}
}

function syncHelperName(row) {
	const e = allHrEmps.value.find((x) => x.name === row.employee)
	if (e) {
		row.employee_name = e.employee_name
		row.manpower_agent = e.manpower_agent || "Direct"
	}
}

function syncCheckerName(row) {
	const e = allHrEmps.value.find((x) => x.name === row.checker)
	if (e) {
		row.checker_name = e.employee_name
		row.manpower_agent = e.manpower_agent || "Direct"
	}
}

function syncCheckerLot(row) {
	const lotName = row.lot || ""
	row.work_order = ""
	row.item = ""
	if (!lotName) return
	const lotRow = (refs.value.lot_items || []).find((l) => l.name === lotName)
	const ws = (refs.value.workstations || []).find((w) => w.name === row.work_station)
	const supplier = ws?.warehouse || chkForm.value.supplier
	const wo = resolveWoForLot(lotName, supplier)
	row.item = lotRow?.item || wo?.item || ""
	row.work_order = wo?.name || ""
}

function addOpRow() {
	opForm.value.entries.push({
		_uid: nextRowUid(),
		employee: "",
		employee_name: "",
		designation: "OPERATOR",
		manpower_agent: "Direct",
		operation_name: "",
		machine_type: "",
		sam: 0.5,
		is_last_operation: 0,
		hourly_target: 78,
		operator_capacity: 120,
		hourly: {},
	})
}

function addHelperRow() {
	opForm.value.helpers.push({ _uid: nextRowUid(), employee: "", employee_name: "", manpower_agent: "Direct", hours_worked: 8, remarks: "" })
}

function addCheckerRow() {
	chkForm.value.entries.push({
		_uid: nextRowUid(),
		checker: "",
		checker_name: "",
		manpower_agent: "Direct",
		work_station: refs.value.workstations?.[0]?.name || "",
		work_order: "",
		lot: "",
		item: "",
		working_hours: 8,
		target_per_hour: 100,
		pass_qty: 0,
		rework_qty: 0,
		recheck_qty: 0,
		ot_pass_qty: 0,
		ot_rework_qty: 0,
		aql_total_qty: 0,
		aql_pass_qty: 0,
		aql_fail_qty: 0,
	})
}

async function prefillFromOb() {
	const seq = ++prefillSeq
	errorMsg.value = ""
	try {
		const res = await prefillHourlyFromLotOrWo({
			lot: opForm.value.lot || undefined,
			item: opForm.value.item || undefined,
			entry_date: opForm.value.entry_date,
			work_station: opForm.value.work_station,
		})
		if (seq !== prefillSeq) return
		opForm.value.work_order = res.work_order || opForm.value.work_order
		opForm.value.lot = res.lot || opForm.value.lot
		opForm.value.item = res.item || opForm.value.item
		opForm.value.supplier = res.supplier || opForm.value.supplier
		opForm.value.operation_bulletin = res.operation_bulletin || ""
		opForm.value.supervisor = res.supervisor || opForm.value.supervisor
		opForm.value.entries = (res.entries || []).map((e) => ({ _uid: nextRowUid(), ...e, hourly: e.hourly || {} }))
		opForm.value.helpers = (res.helpers || []).map((h) => ({ _uid: nextRowUid(), ...h }))
		showToast(`Loaded ${opForm.value.entries.length} OB operations & ${opForm.value.helpers.length} helpers`)
	} catch (e) {
		if (seq === prefillSeq) errorMsg.value = e?.message || "Prefill failed"
	}
}

async function onSelectHourly() {
	const seq = ++hourlySelectSeq
	errorMsg.value = ""
	if (!selectedHourlyName.value) {
		opForm.value = blankOpForm()
		return
	}
	try {
		const doc = await getHourlyEntry(selectedHourlyName.value)
		if (seq !== hourlySelectSeq) return
		opForm.value = {
			name: doc.name,
			entry_date: doc.entry_date,
			supplier: doc.supplier,
			work_station: doc.work_station,
			work_order: doc.work_order || "",
			lot: doc.lot || "",
			item: doc.item || "",
			operation_bulletin: doc.operation_bulletin || "",
			supervisor: doc.supervisor || "",
			max_hours: Number(doc.max_hours || 10),
			entries: (doc.entries || []).map((e) => ({ _uid: e.name || nextRowUid(), ...e, hourly: e.hourly || {} })),
			helpers: (doc.helpers || []).map((h) => ({ _uid: h.name || nextRowUid(), ...h })),
		}
		loadHrEmployeesForContext({ workStation: doc.work_station, supplier: doc.supplier })
	} catch (e) {
		if (seq === hourlySelectSeq) errorMsg.value = e?.message || "Unable to load hourly detail"
	}
}

async function saveOpEntry() {
	errorMsg.value = ""
	if (!opForm.value.work_station || !opForm.value.lot) {
		errorMsg.value = "Sewing Line and Lot are mandatory."
		return
	}
	const incomplete = (opForm.value.entries || []).filter((r) => !String(r.employee || "").trim() || !String(r.operation_name || "").trim())
	if (incomplete.length) {
		errorMsg.value = `${incomplete.length} operator row(s) are missing an Operator or Operation. Complete or remove them before saving.`
		return
	}
	saving.value = true
	try {
		const saved = await saveHourlyEntry(opForm.value)
		hourlyList.value = (await listHourlyEntries()) || []
		selectedHourlyName.value = saved.name
		await onSelectHourly()
		showToast(`Saved ${saved.name} · Line Output ${Math.round(saved.total_line_output)} pcs`)
	} catch (e) {
		errorMsg.value = e?.message || "Save failed"
	} finally {
		saving.value = false
	}
}

async function loadCheckerForDateUnit() {
	const seq = ++checkerSelectSeq
	errorMsg.value = ""
	const d = chkForm.value.entry_date
	const s = chkForm.value.supplier
	loadHrEmployeesForContext({ supplier: s })
	try {
		const matches = d && s ? (await listCheckerEntries({ entry_date: d, supplier: s })) || [] : []
		if (seq !== checkerSelectSeq) return
		const match = matches[0] || null
		if (match) {
			selectedCheckerName.value = match.name
			await onSelectChecker()
		} else {
			selectedCheckerName.value = ""
			chkForm.value = {
				name: "",
				entry_date: d,
				supplier: s,
				work_station: "",
				entries: [],
			}
		}
	} catch (e) {
		if (seq === checkerSelectSeq) errorMsg.value = e?.message || "Unable to check existing checker detail"
	}
}

async function onSelectChecker() {
	const seq = ++checkerSelectSeq
	errorMsg.value = ""
	if (!selectedCheckerName.value) {
		chkForm.value = blankChkForm()
		return
	}
	try {
		const doc = await getCheckerEntry(selectedCheckerName.value)
		if (seq !== checkerSelectSeq) return
		chkForm.value = {
			name: doc.name,
			entry_date: doc.entry_date,
			supplier: doc.supplier,
			work_station: doc.work_station || "",
			entries: (doc.entries || []).map((e) => ({ _uid: e.name || nextRowUid(), ...e })),
		}
		loadHrEmployeesForContext({ supplier: doc.supplier })
	} catch (e) {
		if (seq === checkerSelectSeq) errorMsg.value = e?.message || "Unable to load checker detail"
	}
}

async function saveChkEntry() {
	errorMsg.value = ""
	const incomplete = (chkForm.value.entries || []).filter((r) => !String(r.checker || "").trim())
	if (incomplete.length) {
		errorMsg.value = `${incomplete.length} checker row(s) are missing a Checker. Select a Checker or remove empty rows before saving.`
		return
	}
	const payload = {
		...chkForm.value,
		entries: (chkForm.value.entries || []).map((r) => {
			const tot = Math.max(Number(r.aql_total_qty || 0), 0)
			const pass = Math.max(Number(r.aql_pass_qty || 0), 0)
			return {
				...r,
				aql_total_qty: tot,
				aql_pass_qty: pass,
				aql_fail_qty: tot > 0 ? Math.max(tot - pass, 0) : 0,
			}
		}),
	}
	saving.value = true
	try {
		const saved = await saveCheckerEntry(payload)
		checkerList.value = (await listCheckerEntries()) || []
		selectedCheckerName.value = saved.name
		await onSelectChecker()
		showToast(`Saved Checker Entry ${saved.name}`)
	} catch (e) {
		errorMsg.value = e?.message || "Save failed"
	} finally {
		saving.value = false
	}
}

onMounted(async () => {
	try {
		const [r, hList, cList] = await Promise.all([
			getIeReferenceOptions(),
			listHourlyEntries(),
			listCheckerEntries(),
		])
		refs.value = r || { workstations: [], suppliers: [], items: [], work_orders: [], operations: [] }
		hourlyList.value = hList || []
		checkerList.value = cList || []
		if (hourlyList.value.length) {
			selectedHourlyName.value = hourlyList.value[0].name
			await onSelectHourly()
		} else {
			opForm.value = blankOpForm()
			await loadHrEmployeesForContext({
				workStation: opForm.value.work_station,
				supplier: opForm.value.supplier,
			})
		}
		if (checkerList.value.length) {
			selectedCheckerName.value = checkerList.value[0].name
			await onSelectChecker()
		} else {
			chkForm.value = blankChkForm()
		}
	} catch (e) {
		errorMsg.value = e?.message || "Failed to initialize IE Hourly Entry."
	}
})
</script>

<style scoped>
.ie-hourly-matrix thead th {
	text-align: center;
}

.ie-hour-stepper {
	display: inline-flex;
	align-items: center;
	gap: 6px;
}

.ie-hourly-matrix .ie-col-operator {
	width: 155px;
	min-width: 145px;
	max-width: 165px;
}

.ie-hourly-matrix .ie-col-operation {
	width: 165px;
	min-width: 150px;
	max-width: 175px;
}

.ie-hourly-matrix .ie-col-checker {
	width: 155px;
	min-width: 145px;
	max-width: 165px;
}

.ie-hourly-matrix .ie-col-line {
	width: 135px;
	min-width: 125px;
	max-width: 145px;
}

.ie-hourly-matrix .ie-col-lot {
	width: 140px;
	min-width: 130px;
	max-width: 150px;
}

.ie-hourly-matrix .ie-cell-center {
	text-align: center;
	font-variant-numeric: tabular-nums;
}

.ie-hour-input {
	width: 52px;
	min-width: 52px;
	text-align: center;
	padding: 0 4px;
}
</style>

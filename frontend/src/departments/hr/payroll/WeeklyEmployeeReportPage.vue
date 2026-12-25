<template>
	<DepartmentPage title="Payroll Process" back-to="/hr" back-label="HR" :show-title="false" flat full-width inline-navigation>
		<div class="payroll-report erp-workspace">
			<div v-if="loading" class="payroll-report__loading" aria-label="Loading Payroll Process"><Skeleton height="56px" /><Skeleton height="320px" /></div>
			<WorkspaceLoadError v-else-if="loadError" :message="loadError" :loading="loading" @retry="load" />
			<WorkspaceLoadError v-else-if="!capability.can_read" title="Payroll Process unavailable" message="You do not have permission to run payroll." :retryable="false" />
			<template v-else>
				<header class="payroll-report__header erp-card">
					<div class="payroll-report__title">
						<InlinePageNavigation />
						<div><h1>Payroll Process</h1><p>Weekly Employee Report</p></div>
					</div>
				</header>
				<section class="payroll-report__recent erp-card" aria-label="Recent payroll processes">
					<div class="payroll-report__recent-header">
						<h2>Recent payroll processes</h2>
						<Button label="View all" icon="pi pi-arrow-right" icon-pos="right" severity="secondary" text size="small" @click="router.push({ name: 'hr-payroll-process-list' })" />
					</div>
					<p v-if="recentError" class="payroll-report__muted">{{ recentError }}</p>
					<p v-else-if="!recent.length" class="payroll-report__muted">No payroll processes yet.</p>
					<div v-else class="payroll-report__recent-list">
						<RouterLink v-for="process in recent" :key="process.name" class="payroll-report__recent-item" :to="{ name: 'hr-payroll-process-doc', params: { processId: process.name } }">
							<span class="payroll-report__recent-name"><strong>{{ process.name }}</strong><Tag :value="process.status" :severity="STATUS_SEVERITY[process.status] || 'secondary'" /></span>
							<span>{{ formatDate(process.from_date) }} → {{ formatDate(process.to_date) }} · {{ process.branch || "All units" }}<template v-if="process.employment_type"> · {{ process.employment_type }}</template></span>
							<span class="payroll-report__muted">{{ process.total_employees || 0 }} employees · {{ formatMoney(process.total_net) }}</span>
						</RouterLink>
					</div>
				</section>
				<ReportShell title="Weekly Employee Report" :loading="running" :generated="generated" :error="reportError" :has-results="rows.length > 0" :actions="reportMenuActions" @generate="generate" @reset="reset">
					<template #filters>
						<DateField v-model="filters.from_date" label="From Date" required @pointerdown.capture="openCalendarBelow" />
						<DateField v-model="filters.to_date" label="To Date" required @pointerdown.capture="openCalendarBelow" />
						<LinkField v-model="filters.company" doctype="Company" label="Company" required show-clear :show-open-button="false" :allow-create="false" :search-handler="hrSearch('Company')" />
						<LinkField v-for="field in LINK_FILTERS" :key="field.fieldname" v-model="filters[field.fieldname]" :doctype="field.doctype" :label="field.label" show-clear :show-open-button="false" :allow-create="false" :search-handler="hrSearch(field.doctype, field.fieldname)" />
						<label class="payroll-report__field"><span class="erp-field-label">View</span><Select v-model="filters.select" :options="REPORT_VIEWS" option-label="label" option-value="value" fluid /></label>
						<label class="payroll-report__field"><span class="erp-field-label">Employment Status</span><Select v-model="filters.status" :options="STATUS_OPTIONS" option-label="label" option-value="value" fluid /></label>
						<template v-if="filters.select === DAY_WISE">
							<label v-for="check in DAY_WISE_CHECKS" :key="check.fieldname" class="payroll-report__check"><Checkbox v-model="filters[check.fieldname]" binary :true-value="1" :false-value="0" /><span>{{ check.label }}</span></label>
						</template>
					</template>
					<template #actions>
						<Button v-if="capability.can_create" type="button" label="Start" icon="pi pi-arrow-right" icon-pos="right" class="erp-action-button erp-action-button--primary" :disabled="!canStart" :title="canStart ? 'Start a payroll process for these employees' : 'Generate the report first'" @click="startVisible = true" />
					</template>
					<div class="erp-table-wrap report-table-frame" role="region" aria-label="Weekly Employee Report results" tabindex="0">
						<table class="erp-data-table report-table payroll-report__table">
							<thead><tr><th v-for="column in columns" :key="column.key" :class="[cellAlign(column), cellTypeClass(column)]" :style="{ minWidth: `${column.width}px` }">{{ column.label }}</th></tr><ReportFilterRow :columns="columns" :filter="inlineFilter" /></thead>
							<tbody>
								<tr v-for="(row, index) in renderedRows" :key="index"><td v-for="column in columns" :key="column.key" :class="[cellAlign(column), cellTypeClass(column)]">{{ cellText(row[column.fieldname], column) }}</td></tr>
								<tr v-if="unrenderedCount" ref="moreRowsSentinel"><td :colspan="columns.length"><Button :label="`Show more rows (${unrenderedCount} left)`" size="small" severity="secondary" text @click="renderMoreRows" /></td></tr>
							</tbody>
						</table>
					</div>
				</ReportShell>
			</template>
		</div>
		<PayrollStartDialog v-model:visible="startVisible" :initial="startFormFromFilters(generatedFilters || {})" :employee-count="rows.length" :employees="reportEmployees" />
	</DepartmentPage>
</template>

<script setup>
import Button from "primevue/button"
import Checkbox from "primevue/checkbox"
import Select from "primevue/select"
import Skeleton from "primevue/skeleton"
import Tag from "primevue/tag"
import { computed, onMounted, reactive, ref, shallowRef, watch } from "vue"
import { RouterLink, useRoute, useRouter } from "vue-router"

import { getHrCapabilities } from "../../../api/hr.js"
import DepartmentPage from "../../../components/DepartmentPage.vue"
import DateField from "../../../components/common/DateField.vue"
import LinkField from "../../../components/common/LinkField.vue"
import WorkspaceLoadError from "../../../components/common/WorkspaceLoadError.vue"
import InlinePageNavigation from "../../../components/navigation/InlinePageNavigation.vue"
import ReportFilterRow from "../../../components/reports/ReportFilterRow.vue"
import ReportShell from "../../../components/reports/ReportShell.vue"
import { formatDate } from "../../../components/reports/reportUtils.js"
import { formatMoney } from "./payrollRules.js"
import { cellAlign, cellTypeClass } from "../../../composables/reportColumns.js"
import { useIncrementalRows } from "../../../composables/useIncrementalRows.js"
import { useInlineFilters } from "../../../composables/useInlineFilters.js"
import { exportPayrollProcessExcel, listRecentProcesses, runWeeklyEmployeeReport, searchPayrollLink } from "./payrollApi.js"
import PayrollStartDialog from "./PayrollStartDialog.vue"
import {
	DAY_WISE, DAY_WISE_CHECKS, LINK_FILTERS, REPORT_VIEWS, STATUS_OPTIONS, STATUS_SEVERITY, buildWeeklyReportExportRows,
	cellText, defaultReportFilters, normalizeReportResult, reportFiltersFromQuery, reportRequestFilters,
	startFormFromFilters, validateReportFilters, weeklyReportExportTitle,
} from "./weeklyReport.js"

const route = useRoute()
const router = useRouter()
const CALENDAR_ROOM = 340
const loading = ref(true)
const loadError = ref("")
const capability = ref({})
const recent = ref([])
const recentError = ref("")
const startVisible = ref(false)
const filters = reactive({ ...defaultReportFilters(), ...reportFiltersFromQuery(route.query) })
const running = ref(false)
const exporting = ref(false)
const generated = ref(false)
const generatedFilters = ref(null)
const reportError = ref("")
const result = shallowRef({ columns: [], rows: [] })
const columns = computed(() => result.value.columns)
const rows = computed(() => result.value.rows)
const reportEmployees = computed(() => [...new Set(rows.value.map((row) => row.employee).filter(Boolean))])
const canStart = computed(() => generated.value && rows.value.length > 0)

const cellValue = (row, column) => row[column.fieldname]
const inlineFilter = useInlineFilters(rows, columns, { cellValue, cellText: (row, column) => cellText(cellValue(row, column), column) })
const reportMenuActions = computed(() => [
	{
		label: exporting.value ? "Exporting..." : "Export Excel",
		icon: "pi pi-file-excel",
		disabled: running.value || exporting.value || !generated.value || !inlineFilter.filteredRows.value.length,
		command: () => exportExcel(),
	},
])
const { renderedRows, unrenderedCount, sentinel: moreRowsSentinel, renderMoreRows } = useIncrementalRows(inlineFilter.filteredRows, {
	resetOn: [rows, inlineFilter.keywords],
})

async function load() {
	loading.value = true
	loadError.value = ""
	try {
		capability.value = (await getHrCapabilities())?.sections?.payroll_process || {}
	} catch (reason) {
		capability.value = {}
		loadError.value = reason?.message || "Unable to load Payroll Process."
	} finally {
		loading.value = false
	}
	if (capability.value.can_read) await Promise.all([loadRecent(), preselectCompany()])
}

async function loadRecent() {
	recentError.value = ""
	try {
		recent.value = await listRecentProcesses({ limit: 5 })
	} catch (reason) {
		recentError.value = reason?.message || "Unable to load recent payroll processes."
	}
}

/** Link filters list the HR site's records; Employee is narrowed to the chosen company. */
function hrSearch(doctype, fieldname = "") {
	return (text) => searchPayrollLink(doctype, text, fieldname === "employee" && filters.company ? { company: filters.company } : {})
}

async function preselectCompany() {
	if (filters.company) return
	const companies = await searchPayrollLink("Company", "", {}, 2).catch(() => [])
	if (companies.length === 1 && !filters.company) filters.company = companies[0].name
}

let reportSeq = 0

async function generate() {
	reportError.value = validateReportFilters(filters)
	if (reportError.value || running.value) return
	const seq = ++reportSeq
	running.value = true
	try {
		const used = { ...filters }
		const data = normalizeReportResult(await runWeeklyEmployeeReport(reportRequestFilters(used)))
		if (seq !== reportSeq) return
		result.value = data
		generatedFilters.value = used
		generated.value = true
	} catch (reason) {
		if (seq === reportSeq) {
			reportError.value = reason?.message || "Unable to generate the Weekly Employee Report."
		}
	} finally {
		if (seq === reportSeq) running.value = false
	}
}

async function exportExcel() {
	const exportSourceRows = inlineFilter.filteredRows.value
	if (exporting.value || !generated.value || !exportSourceRows.length || !columns.value.length) return
	exporting.value = true
	reportError.value = ""
	try {
		const title = weeklyReportExportTitle(generatedFilters.value || filters)
		const exportRows = buildWeeklyReportExportRows(columns.value, exportSourceRows)
		await exportPayrollProcessExcel(title, exportRows)
	} catch (reason) {
		reportError.value = reason?.message || "Unable to export the Weekly Employee Report."
	} finally {
		exporting.value = false
	}
}

function reset() {
	reportSeq++
	running.value = false
	const company = filters.company
	Object.assign(filters, defaultReportFilters(), { company })
	result.value = { columns: [], rows: [] }
	generated.value = false
	generatedFilters.value = null
	reportError.value = ""
}

watch(() => route.query, (query) => Object.assign(filters, reportFiltersFromQuery(query)))
onMounted(load)

function openCalendarBelow(event) {
	const field = event.currentTarget
	const room = window.innerHeight - field.getBoundingClientRect().bottom
	if (room >= CALENDAR_ROOM || document.querySelector(".erp-date-time-panel")) return
	event.preventDefault()
	window.scrollBy({ top: CALENDAR_ROOM - room, behavior: "instant" })
	const skipClick = (click) => click.stopPropagation()
	window.addEventListener("click", skipClick, { capture: true, once: true })
	setTimeout(() => window.removeEventListener("click", skipClick, { capture: true }), 600)
	const input = field.querySelector("input")
	input.blur()
	input.focus()
}
</script>

<style scoped>
.payroll-report { display: grid; min-width: 0; gap: var(--erp-space-2); padding-top: var(--erp-space-2); }
.payroll-report__loading { display: grid; gap: var(--erp-space-3); }
.payroll-report__header { display: flex; align-items: center; justify-content: space-between; gap: var(--erp-space-3); padding: var(--erp-space-3); }
.payroll-report__title { display: flex; align-items: center; gap: var(--erp-space-3); min-width: 0; }
.payroll-report__title h1 { margin: 0; font-size: var(--erp-font-size-title, 1.25rem); }
.payroll-report__title p { margin: 0; color: var(--erp-text-muted); font-size: var(--erp-font-size-caption); }
.payroll-report__recent { display: grid; gap: var(--erp-space-2); padding: var(--erp-space-3); }
.payroll-report__recent-header { display: flex; align-items: center; justify-content: space-between; gap: var(--erp-space-2); }
.payroll-report__recent h2 { margin: 0; font-size: var(--erp-font-size-body); font-weight: 700; }
.payroll-report__recent-list { display: flex; gap: var(--erp-space-2); overflow-x: auto; padding-bottom: 2px; }
.payroll-report__recent-item { display: grid; flex: 0 0 auto; gap: 4px; min-width: 15rem; padding: 10px 12px; border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); color: var(--erp-text); font-size: var(--erp-font-size-caption); text-decoration: none; }
.payroll-report__recent-item:hover, .payroll-report__recent-item:focus-visible { border-color: var(--erp-accent); }
.payroll-report__recent-name { display: flex; align-items: center; justify-content: space-between; gap: var(--erp-space-2); }
.payroll-report__muted { margin: 0; color: var(--erp-text-muted); font-size: var(--erp-font-size-caption); }
.payroll-report__field { display: grid; gap: 6px; }
.payroll-report__field > .erp-field-label { margin-bottom: 0; }
.payroll-report__check { display: flex; align-items: center; gap: 8px; font-size: var(--erp-font-size-caption); }
.payroll-report__table { width: max-content; min-width: 100%; }
.payroll-report__table td.report-cell--text { white-space: pre-line; }
@media (max-width: 640px) {
	.payroll-report__header { align-items: stretch; flex-direction: column; }
}
/* Half a phone row is too narrow for DD-MM-YYYY next to the calendar button. */
@media (max-width: 480px) {
	.payroll-report :deep(.report-filter-grid > .erp-date-time-field) { grid-column: 1 / -1; }
}
</style>

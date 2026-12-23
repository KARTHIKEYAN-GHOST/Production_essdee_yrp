<template>
	<ReportShell :actions="[{ label: 'Pick Columns', icon: 'pi pi-table', disabled: !generated || !allColumns.length, command: () => { pickerVisible = true } }, { label: 'Download', icon: 'pi pi-download', visible: isBackgroundResult, command: download }]" :title="config.title" :generated="generated" :loading="loading" :error="filterError || layoutError" :has-results="rows.length > 0" :generate-disabled="isBusy" :status-only="statusOnly" :export-source="exportSource" @generate="generate" @reset="reset">
		<template #filters>
			<template v-for="field in visibleFilters" :key="field.fieldname">
				<LinkField v-if="field.fieldtype === 'Link'" v-model="filters[field.fieldname]" :doctype="field.options" :fieldname="field.fieldname" :label="field.label" :filters="fieldFilters(field)" :search-handler="querySearch(field)" :required="Boolean(field.reqd)" :show-open-button="false" show-clear />
				<LinkMultiPickerField v-else-if="field.fieldtype === 'MultiSelectList'" v-model="filters[field.fieldname]" :doctype="field.options" :label="field.label" :search-handler="querySearch(field)" />
				<DateField v-else-if="field.fieldtype === 'Date'" v-model="filters[field.fieldname]" :label="field.label" :required="Boolean(field.reqd)" />
				<label v-else-if="field.fieldtype === 'Int'" class="desk-report-field"><span>{{ field.label }}</span><InputNumber v-model="filters[field.fieldname]" :required="Boolean(field.reqd)" :use-grouping="false" :max-fraction-digits="0" fluid /></label>
				<label v-else-if="field.fieldtype === 'Select'" class="desk-report-field"><span>{{ field.label }}</span><Select v-model="filters[field.fieldname]" :options="field.options" option-label="label" option-value="value" fluid /></label>
				<label v-else-if="field.fieldtype === 'Check'" class="desk-report-check"><Checkbox v-model="filters[field.fieldname]" binary :true-value="1" :false-value="0" /><span>{{ field.label }}</span></label>
			</template>
		</template>
		<template #status><ReportRunStatus :state="state" :job="job" :error="reportError" @rebuild="generate" /></template>
		<div class="erp-table-wrap report-table-frame" role="region" :aria-label="`${config.title} results`" tabindex="0">
			<table class="erp-data-table report-table desk-report-table" data-column-layout="results" data-column-order>
				<thead><tr><th v-for="column in columns" :key="column.key" :class="[cellAlign(column), cellTypeClass(column)]" :style="{ minWidth: `${column.width}px` }">{{ column.label }}</th></tr><ReportFilterRow :columns="columns" :filter="inlineFilter" /></thead>
				<tbody>
					<tr v-for="(row, index) in displayedRows" :key="index" :class="{ 'report-total-row': row.is_total_row }"><template v-for="(column, columnIndex) in columns" :key="column.key"><td v-if="cellLinkTargets(row, column).length || (column.fieldname === 'item_variant' && ledgerUrl(row))" :class="[cellAlign(column), cellTypeClass(column), cellToneClass(row, column), { 'report-cell--last-column': columnIndex === columns.length - 1 }]"><template v-if="cellLinkTargets(row, column).length"><template v-for="(target, targetIndex) in cellLinkTargets(row, column)" :key="`${target.doctype}:${target.name}:${targetIndex}`"><template v-if="targetIndex > 0">, </template><ReportDocumentLink :doctype="target.doctype" :name="target.name" :label="target.label" :current-path="currentWebPath" /></template></template><template v-else>{{ stockCellValue(cellValue(row, column), column) }}</template><a v-if="column.fieldname === 'item_variant' && ledgerUrl(row)" class="desk-report-link" :href="ledgerUrl(row)" target="_blank" rel="noopener" title="Open Stock Ledger">Ledger</a></td><td v-else :class="[cellAlign(column), cellTypeClass(column), cellToneClass(row, column), { 'report-cell--last-column': columnIndex === columns.length - 1 }]">{{ stockCellValue(cellValue(row, column), column) }}</td></template></tr>
					<tr v-if="unrenderedCount" ref="moreRowsSentinel" class="desk-report-more"><td class="report-cell--last-column" :colspan="columns.length"><div class="desk-report-more__inner"><span>Showing {{ renderedRows.length.toLocaleString() }} of {{ inlineFilter.filteredRows.value.length.toLocaleString() }} rows</span><Button label="Show more rows" size="small" severity="secondary" text @click="renderMoreRows" /></div></td></tr>
				</tbody>
			</table>
		</div>
	</ReportShell>
	<ReportColumnPicker v-model:visible="pickerVisible" :columns="allColumns" :link-sources="linkSources" :fields-by-source="fieldsBySource" :load-field-options="loadFieldOptions" :apply-layout="applyLayout" :save-layout="saveLayout" :reset-layout="resetLayout" :error="layoutError" />
</template>

<script setup>
import Button from "primevue/button"
import Checkbox from "primevue/checkbox"
import InputNumber from "primevue/inputnumber"
import Select from "primevue/select"
import { computed, onMounted, reactive, ref, watch } from "vue"
import { useRoute } from "vue-router"
import { searchLinkQuery } from "../../api/frappe.js"
import { cellTypeClass } from "../../composables/reportColumns.js"
import { ROW_RENDER_STEP, useIncrementalRows } from "../../composables/useIncrementalRows.js"
import { useInlineFilters } from "../../composables/useInlineFilters.js"
import { useOrderedColumns } from "../../composables/useReportColumnLayout.js"
import { useReportColumns } from "../../composables/useReportColumns.js"
import { getSingleLocationOptions } from "../../composables/useSingleOptionAutofill.js"
import { useWebReport } from "../../composables/useWebReport.js"
import DateField from "../common/DateField.vue"
import LinkField from "../common/LinkField.vue"
import LinkMultiPickerField from "../common/LinkMultiPickerField.vue"
import { deskReportConfig, deskReportDefaults, deskReportQueryFilters } from "./deskReportConfig.js"
import { normalizeWebPath, reportColumnLinkTarget } from "./reportCellLink.js"
import ReportDocumentLink from "./ReportDocumentLink.vue"
import { appliedFilterLabels, deskExportSource } from "./reportExport.js"
import ReportColumnPicker from "./ReportColumnPicker.vue"
import ReportFilterRow from "./ReportFilterRow.vue"
import ReportRunStatus from "./ReportRunStatus.vue"
import ReportShell from "./ReportShell.vue"
import { stockCellValue, todayIso } from "./reportUtils.js"

const props = defineProps({ reportKey: { type: String, required: true }, supplier: { type: String, default: "" } })
const config = deskReportConfig[props.reportKey]
const route = useRoute()
const supplierField = config.filters.find(field => field.fieldname === "supplier")
const initialSupplier = () => (props.supplier ? (supplierField?.fieldtype === "MultiSelectList" ? [props.supplier] : props.supplier) : null)
const defaults = () => ({ ...deskReportDefaults(props.reportKey, todayIso()), ...(initialSupplier() ? { supplier: initialSupplier() } : {}), ...deskReportQueryFilters(props.reportKey, route.query) })
const filters = reactive(defaults())
const visibleFilters = computed(() => config.filters.filter(field => !field.depends_on || filters[field.depends_on]))
const filterError = ref("")
const pickerVisible = ref(false)
const {
	state, sourceColumns, sourceRows, job, error: reportError, activeFilters,
	loading, isBusy, generated, isBackgroundResult, statusOnly, generate: generateReport, filtersChanged, clear, download,
} = useWebReport({ reportKey: props.reportKey })
const {
	columns: allColumns, displayColumns: pickedColumns, rows, linkSources, fieldsBySource,
	layoutError, loadLayout, loadFieldOptions, applyLayout, saveLayout, resetLayout, cellAlign, cellValue,
} = useReportColumns({ reportKey: props.reportKey, sourceColumns, sourceRows })
const columns = useOrderedColumns("results", pickedColumns, { report: config.title })

const inlineFilter = useInlineFilters(rows, columns, { cellValue, cellText: (row, column) => stockCellValue(cellValue(row, column), column) })
const exportSource = computed(() => config.renderedExport
	? { reportKey: props.reportKey, appliedFilters: appliedFilterLabels(config.filters, activeFilters.value || {}) }
	: deskExportSource(props.reportKey, activeFilters.value, columns.value, config.filters, inlineFilter.matchingIndices.value))

// A rendered export reads the table DOM, so it keeps every row mounted.
const { renderedRows, unrenderedCount, sentinel: moreRowsSentinel, renderMoreRows } = useIncrementalRows(inlineFilter.filteredRows, {
	step: config.renderedExport ? Infinity : ROW_RENDER_STEP, resetOn: [sourceRows, inlineFilter.keywords],
})

// Desk keeps its total row in the footer, so it stays visible while later rows are unmounted.
const displayedRows = computed(() => {
	const last = inlineFilter.filteredRows.value.at(-1)
	return unrenderedCount.value && last?.is_total_row ? [...renderedRows.value, last] : renderedRows.value
})
const ledgerUrl = row => config.ledgerUrl?.(row, activeFilters.value || filters) || ""
const currentWebPath = computed(() => normalizeWebPath(route?.path))

function cellLinkTargets(row, column) {
	if (!row || row.is_total_row) return []
	const raw = cellValue(row, column)
	const override = config.cellLinks?.(column, row, currentWebPath.value)
	if (override !== undefined) {
		if (!override) return []
		return Array.isArray(override) ? override : [override]
	}
	const target = reportColumnLinkTarget(column, row, raw, currentWebPath.value)
	if (!target) return []
	return [{ ...target, label: stockCellValue(raw, column) }]
}
// Supplier limits Warehouse to its own locations.
function selectedSuppliers(value = filters.supplier) {
	if (Array.isArray(value)) return value.filter(Boolean)
	return value ? [value] : []
}
function fieldFilters(field) {
	if (config.supplierWarehouse && field.fieldname === "warehouse") {
		const suppliers = selectedSuppliers()
		return suppliers.length
			? { supplier: suppliers.length === 1 ? suppliers[0] : ["in", suppliers], disabled: 0 }
			: { disabled: 0 }
	}
	return field.filters
}
function querySearch(field) {
	return field.query ? text => searchLinkQuery(field.options, text, field.query, field.queryFilters(filters)) : null
}
async function onSupplierChange(supplier) {
	const suppliers = selectedSuppliers(supplier)
	if (suppliers.length !== 1) {
		filters.warehouse = ""
		return
	}
	const onlySupplier = suppliers[0]
	const { warehouse } = await getSingleLocationOptions({ supplier: onlySupplier }) || {}
	const current = selectedSuppliers()
	if (current.length === 1 && current[0] === onlySupplier && warehouse) filters.warehouse = warehouse
	else if (current.length === 1 && current[0] === onlySupplier) filters.warehouse = ""
}

function cellToneClass(row, column) {
	const tone = config.cellTone?.(column.fieldname, cellValue(row, column))
	return ["success", "danger", "warning"].includes(tone) ? `desk-report-cell--${tone}` : ""
}

async function generate() {
	const missing = config.filters.find(field => field.reqd && !filters[field.fieldname])
	filterError.value = missing ? `${missing.label} is required.` : ""
	if (filterError.value) return
	if (visibleFilters.value.some(field => field.fieldname === "from_date") && filters.from_date && filters.to_date && filters.from_date > filters.to_date) {
		filterError.value = "From Date cannot be after To Date."
		return
	}
	await generateReport({ ...filters })
}
function reset() {
	Object.assign(filters, defaults())
	filterError.value = ""
	clear()
}
watch(filters, () => filtersChanged({ ...filters }), { deep: true })
watch(activeFilters, request => { if (request) Object.assign(filters, request) }, { flush: "sync" })
watch(() => props.supplier, () => reset())
for (const field of config.filters.filter(field => field.clears)) {
	// Compared by value: re-applying the request copies Multi Select arrays without changing them.
	watch(() => JSON.stringify(filters[field.fieldname]), () => { for (const fieldname of field.clears) filters[fieldname] = defaults()[fieldname] })
}
if (config.supplierWarehouse) watch(() => JSON.stringify(filters.supplier), (supplier, previous) => { if (supplier !== previous) onSupplierChange(filters.supplier) })
watch(() => route.query, () => reset(), { deep: true })
onMounted(() => {
	if (Object.keys(deskReportQueryFilters(props.reportKey, route.query)).length) reset()
	loadLayout()
})
</script>

<style scoped>
.desk-report-field { display: grid; gap: 6px; font-size: var(--erp-font-size-caption); font-weight: 680; }
.desk-report-check { display: flex; align-items: center; gap: 8px; font-size: var(--erp-font-size-caption); }
.desk-report-table { width: max-content; min-width: 100%; }
.desk-report-table td.report-cell--text { white-space: pre-line; }
.desk-report-table:not(.is-column-sized) td.report-cell--text { max-width: 18rem; }
.desk-report-link { margin-left: var(--erp-space-2); color: var(--erp-accent); font-weight: 650; }
.desk-report-more__inner { position: sticky; left: 0; display: inline-flex; align-items: center; gap: var(--erp-space-3); color: var(--erp-text-muted); font-size: var(--erp-font-size-caption); }
.desk-report-table .desk-report-cell--success { color: var(--erp-success-text); font-weight: 650; }
.desk-report-table .desk-report-cell--danger { color: var(--erp-danger); font-weight: 650; }
.desk-report-table .desk-report-cell--warning { color: var(--erp-warning); font-weight: 650; }
</style>

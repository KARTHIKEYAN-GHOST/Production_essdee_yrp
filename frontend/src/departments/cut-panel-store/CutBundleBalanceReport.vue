<template>
	<ReportShell :actions="[{ label: 'Pick Columns', icon: 'pi pi-table', disabled: !generated || !allColumns.length, command: () => { pickerVisible = true } }, { label: 'Download', icon: 'pi pi-download', visible: isBackgroundResult, command: download }]" :export-source="{ reportKey: 'cut-bundle-balance' }"
		title="Cut Bundle Balance"
		:generated="generated"
		:loading="loading"
		:error="layoutError"
		:has-results="rows.length > 0"
		:generate-disabled="isBusy"
		:status-only="statusOnly"
		:before-export="renderAllRows"
		@generate="generate"
		@reset="reset"
	>
		<template #filters>
			<LinkField v-model="filters.lot" doctype="SD YRP Lot" label="Lot" placeholder="All lots" :show-open-button="false" show-clear />
			<LinkField v-model="filters.supplier" doctype="Supplier" label="Supplier" placeholder="All suppliers" :show-open-button="false" show-clear />
		</template>
		<template #status>
			<ReportRunStatus :state="state" :job="job" :generated-at="generatedAt" :tracking-started-at="trackingStartedAt" :show-generated="isBackgroundResult || reused" :has-linked-columns="hasLinkedColumns" :error="reportError" determinate @rebuild="rebuild" />
		</template>

		<template #metrics>
			<div class="report-metric"><i class="pi pi-list" /><div><span>Balance rows</span><strong>{{ number(dataRows.length) }}</strong></div></div>
			<div class="report-metric"><i class="pi pi-box" /><div><span>Bundle quantity</span><strong>{{ number(totalQuantity) }}</strong></div></div>
			<div class="report-metric"><i class="pi pi-tags" /><div><span>Lots</span><strong>{{ number(uniqueLots) }}</strong></div></div>
			<div class="report-metric"><i class="pi pi-building" /><div><span>Suppliers</span><strong>{{ number(uniqueSuppliers) }}</strong></div></div>
		</template>

		<div class="erp-table-wrap cut-bundle-balance__table-wrap" role="region" aria-label="Cut Bundle Balance results" tabindex="0">
			<table class="erp-data-table report-table cut-bundle-balance__table" data-column-layout="results" data-column-order>
				<colgroup><col v-for="column in columns" :key="column.key" :style="{ width: `${column.width}px` }" /></colgroup>
				<thead>
					<tr><th v-for="column in columns" :key="column.key" :class="[cellAlign(column), cellTypeClass(column)]">{{ column.label }}</th></tr>
					<ReportFilterRow :columns="columns" :filter="inlineFilter" />
				</thead>
				<tbody>
					<tr v-for="(row, index) in renderedRows" :key="`${row.name || 'row'}-${index}`" :class="{ 'report-total-row': row.is_total_row }">
						<td v-for="(column, columnIndex) in columns" :key="column.key" :class="[cellAlign(column), cellTypeClass(column), { 'report-cell--last-column': columnIndex === columns.length - 1 }]">
							<strong v-if="column.kind === 'base' && column.fieldname === 'qty'">{{ number(cellValue(row, column)) }}</strong>
							<span v-else-if="cellLink(row, column)"><ReportDocumentLink v-bind="cellLink(row, column)" :current-path="currentPath" /></span>
							<span v-else>{{ cellText(row, column) || "—" }}</span>
						</td>
					</tr>
					<tr v-if="unrenderedCount" ref="moreRowsSentinel" class="cut-bundle-balance__more" data-export-ignore><td class="report-cell--last-column" :colspan="columns.length"><div class="cut-bundle-balance__more-inner"><span>Showing {{ renderedRows.length.toLocaleString() }} of {{ inlineFilter.filteredRows.value.length.toLocaleString() }} rows</span><Button label="Show more rows" size="small" severity="secondary" text @click="renderMoreRows" /></div></td></tr>
				</tbody>
			</table>
		</div>
	</ReportShell>
	<ReportColumnPicker v-model:visible="pickerVisible" :columns="allColumns" :link-sources="linkSources" :fields-by-source="fieldsBySource" :load-field-options="loadFieldOptions" :apply-layout="applyLayout" :save-layout="saveLayout" :reset-layout="resetLayout" :error="layoutError" />
</template>

<script setup>
import Button from "primevue/button"
import { computed, onMounted, reactive, ref, watch } from "vue"
import { useRoute } from "vue-router"

import { cellTypeClass } from "../../composables/reportColumns.js"
import { useIncrementalRows } from "../../composables/useIncrementalRows.js"
import { useInlineFilters } from "../../composables/useInlineFilters.js"
import { useOrderedColumns } from "../../composables/useReportColumnLayout.js"
import { useReportColumns } from "../../composables/useReportColumns.js"
import { useWebReport } from "../../composables/useWebReport.js"
import LinkField from "../../components/common/LinkField.vue"
import { normalizeWebPath, reportColumnLinkTarget } from "../../components/reports/reportCellLink.js"
import ReportColumnPicker from "../../components/reports/ReportColumnPicker.vue"
import ReportDocumentLink from "../../components/reports/ReportDocumentLink.vue"
import ReportFilterRow from "../../components/reports/ReportFilterRow.vue"
import { cutBundleFormFilters } from "../../components/reports/reportFilterState.js"
import ReportRunStatus from "../../components/reports/ReportRunStatus.vue"
import ReportShell from "../../components/reports/ReportShell.vue"
import { number } from "../../components/reports/reportUtils.js"
import { formatDisplayByFieldtype } from "../../utils/dateFormat.js"

const filters = reactive(defaultFilters())
const pickerVisible = ref(false)
const {
	state, sourceColumns, sourceRows, job, generatedAt, reused, error: reportError, activeFilters,
	trackingStartedAt, loading, isBusy, generated, isBackgroundResult, statusOnly,
	generate: generateReport, filtersChanged, clear, download,
} = useWebReport({ reportKey: "cut-bundle-balance" })
const {
	columns: allColumns, displayColumns: reportColumns, rows, linkSources, fieldsBySource,
	hasLinkedColumns, layoutError, loadLayout, loadFieldOptions, applyLayout,
	saveLayout, resetLayout, cellAlign, cellValue,
} = useReportColumns({ reportKey: "cut-bundle-balance", sourceColumns, sourceRows })

const route = useRoute()
const currentPath = computed(() => normalizeWebPath(route?.path))
const columns = useOrderedColumns("results", () => reportColumns.value.filter(column => column.fieldname !== "name"), { report: "Cut Bundle Balance" })
const inlineFilter = useInlineFilters(rows, columns, { cellValue, cellText: (row, column) => column.kind === "base" && column.fieldname === "qty" ? number(cellValue(row, column)) : cellText(row, column) })
function cellText(row, column) { return formatDisplayByFieldtype(cellValue(row, column), column.fieldtype, { fallback: "" }) }
function cellLink(row, column) { return reportColumnLinkTarget(column, row, cellValue(row, column), currentPath.value) }
const dataRows = computed(() => inlineFilter.filteredRows.value.filter((row) => !row.is_total_row))
// The rendered export reads the table DOM, so ReportShell calls renderAllRows before it.
const { renderedRows, unrenderedCount, sentinel: moreRowsSentinel, renderMoreRows, renderAllRows } = useIncrementalRows(inlineFilter.filteredRows, { resetOn: [sourceRows, inlineFilter.keywords] })
const totalQuantity = computed(() => dataRows.value.reduce((total, row) => total + Number(row.qty || 0), 0))
const uniqueLots = computed(() => new Set(dataRows.value.map((row) => row.lot).filter(Boolean)).size)
const uniqueSuppliers = computed(() => new Set(dataRows.value.map((row) => row.supplier).filter(Boolean)).size)

function defaultFilters() {
	return { lot: "", supplier: "" }
}

async function generate() {
	await generateReport(requestFilters())
}

function requestFilters() { return { lot: filters.lot, supplier: filters.supplier } }
function rebuild() { return generateReport(requestFilters(), { refresh: true }) }

function reset() {
	Object.assign(filters, defaultFilters())
	clear()
}
function restoreFilters(request) {
	if (request) Object.assign(filters, cutBundleFormFilters(request))
}

watch(filters, () => filtersChanged(requestFilters()), { deep: true })
watch(activeFilters, restoreFilters, { flush: "sync" })
onMounted(loadLayout)
</script>

<style scoped>
.cut-bundle-balance__table-wrap{max-width:100%;overflow:auto}.cut-bundle-balance__table{min-width:1120px}.cut-bundle-balance__table:not(.is-column-sized) td{max-width:220px}.cut-bundle-balance__table td span{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.cut-bundle-balance__table td strong{color:var(--erp-accent-hover);font-variant-numeric:tabular-nums}
.cut-bundle-balance__table .cut-bundle-balance__more td{max-width:none}.cut-bundle-balance__table .cut-bundle-balance__more span{display:inline;overflow:visible}.cut-bundle-balance__more-inner{position:sticky;left:0;display:inline-flex;align-items:center;gap:var(--erp-space-3);color:var(--erp-text-muted);font-size:var(--erp-font-size-caption)}
</style>

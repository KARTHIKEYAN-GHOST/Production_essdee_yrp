<template>
	<section data-finishing-report="finishing-plan-report" aria-label="Finishing Plan Report">
		<ReportShell :actions="[{ label: 'Pick Columns', icon: 'pi pi-table', disabled: !generated || !allColumns.length, command: () => { pickerVisible = true } }, { label: 'Download', icon: 'pi pi-download', visible: isBackgroundResult, command: download }]" :export-source="deskExportSource('finishing-plan', activeFilters, columns, [], inlineFilter.matchingIndices.value)" title="Finishing Plan Report" :generated="generated" :loading="loading" :error="layoutError" :has-results="rows.length > 0" :generate-disabled="isBusy" :status-only="statusOnly" copyable keep-results-while-loading @generate="generate" @reset="reset">
			<template #filters>
				<LinkField v-model="filters.lot" doctype="SD YRP Lot" label="Lot" placeholder="Search lot…" :show-open-button="false" show-clear />
				<LinkField v-model="filters.item" doctype="Item" label="Item" placeholder="Search item…" :filters="{ has_variants: 1 }" :show-open-button="false" show-clear />
				<LinkField v-model="filters.season" doctype="SD YRP Product Season" label="Season" placeholder="Search season…" :show-open-button="false" show-clear />
				<LinkField v-model="filters.productCategory" doctype="SD YRP Product Category" label="Product Category" placeholder="Search category…" :show-open-button="false" show-clear />
			</template>
			<template #status>
				<ReportRunStatus :state="state" :job="job" :generated-at="generatedAt" :tracking-started-at="trackingStartedAt" :show-generated="isBackgroundResult || reused" :has-linked-columns="hasLinkedColumns" :error="reportError" @rebuild="rebuild" />
			</template>
			<template #metrics>
				<div class="report-metric"><i class="pi pi-box" /><div><span>Finishing Plans</span><strong>{{ formatQuantity(dataRows.length) }}</strong></div></div>
			</template>
			<div class="finishing-stack">
				<FinishingReportHeading title="Finishing Plan Report" :period="period" />
				<div class="finishing-scroll fp-report__scroll" role="region" tabindex="0" aria-label="Finishing Plan Report results">
					<table ref="table" class="finishing-table report-table fp-report__table" data-column-layout="results" data-column-order>
						<colgroup><col v-for="column in columns" :key="column.key" :style="{ width: `${column.width}px` }" /></colgroup>
						<thead>
							<tr>
								<th v-for="column in columns" :key="column.key" :class="headerClass(column)" :style="frozenStyle(column, true)">{{ column.label }}</th>
							</tr>
							<ReportFilterRow :columns="columns" :filter="inlineFilter" :cell-class="headerClass" :cell-style="column => frozenStyle(column, true)" />
						</thead>
						<tbody>
							<tr v-for="(row, index) in inlineFilter.filteredRows.value" :key="index" :class="{ 'report-total-row': row.is_total_row }">
								<td v-for="column in columns" :key="column.key" :class="cellClass(column, row)" :style="frozenStyle(column, false)">
									<ReportDocumentLink v-if="cellLink(column, row)" :doctype="cellLink(column, row).doctype" :name="cellLink(column, row).name" :label="formattedCell(column, row)" :current-path="currentPath" />
									<template v-else>{{ formattedCell(column, row) }}</template>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</ReportShell>
		<ReportColumnPicker v-model:visible="pickerVisible" :columns="allColumns" :link-sources="linkSources" :fields-by-source="fieldsBySource" :load-field-options="loadFieldOptions" :apply-layout="applyLayout" :save-layout="saveLayout" :reset-layout="resetLayout" :error="layoutError" />
	</section>
</template>

<script setup>
import { useReportQueryPrefill } from "../../../composables/useReportQueryPrefill.js"
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue"
import { useRoute } from "vue-router"

import { cellTypeClass } from "../../../composables/reportColumns.js"
import { useInlineFilters } from "../../../composables/useInlineFilters.js"
import { useOrderedColumns } from "../../../composables/useReportColumnLayout.js"
import { useReportColumns } from "../../../composables/useReportColumns.js"
import { useWebReport } from "../../../composables/useWebReport.js"
import LinkField from "../../../components/common/LinkField.vue"
import ReportColumnPicker from "../../../components/reports/ReportColumnPicker.vue"
import ReportDocumentLink from "../../../components/reports/ReportDocumentLink.vue"
import ReportFilterRow from "../../../components/reports/ReportFilterRow.vue"
import { normalizeWebPath, reportColumnLinkTarget } from "../../../components/reports/reportCellLink.js"
import { finishingPlanFormFilters } from "../../../components/reports/reportFilterState.js"
import ReportRunStatus from "../../../components/reports/ReportRunStatus.vue"
import ReportShell from "../../../components/reports/ReportShell.vue"
import { deskExportSource } from "../../../components/reports/reportExport.js"
import { formatQuantity } from "../finishingViews.js"
import FinishingReportHeading from "./FinishingReportHeading.vue"
import { FROZEN_COLUMNS, formatReportCell, frozenColumnOffsets, reportCellTone } from "./finishingReports.js"

const route = useRoute()
const currentPath = computed(() => normalizeWebPath(route?.path))
const filters = reactive(defaultFilters())
const period = ref("")
const table = ref(null)
const frozenLefts = ref({})
const pickerVisible = ref(false)
const {
	state, sourceColumns, sourceRows, job, generatedAt, reused, error: reportError, activeFilters,
	trackingStartedAt, loading, isBusy, generated, isBackgroundResult, statusOnly,
	generate: generateReport, filtersChanged, clear, download,
} = useWebReport({ reportKey: "finishing-plan" })
const {
	columns: allColumns, displayColumns: pickedColumns, rows, linkSources, fieldsBySource,
	hasLinkedColumns, layoutError, loadLayout, loadFieldOptions, applyLayout,
	saveLayout, resetLayout, cellAlign, cellValue,
} = useReportColumns({ reportKey: "finishing-plan", sourceColumns, sourceRows })
const columns = useOrderedColumns("results", pickedColumns, { report: "Finishing Plan Report", isPinned: isFrozen })
const inlineFilter = useInlineFilters(rows, columns, { cellValue, cellText: (row, column) => formattedCell(column, row) })
const dataRows = computed(() => inlineFilter.filteredRows.value.filter((row) => !row.is_total_row))

function defaultFilters() {
	return { lot: "", item: "", season: "", productCategory: "" }
}

function headerClass(column) {
	return { [cellAlign(column)]: true, "fp-report__frozen": isFrozen(column), "fp-report__frozen-edge": column.kind === "base" && column.fieldname === FROZEN_COLUMNS.at(-1) }
}

function cellClass(column, row) {
	const tone = column.kind === "base" ? reportCellTone(column, row) : ""
	return { ...headerClass(column), [cellTypeClass(column)]: true, [`finishing-value--${tone}`]: Boolean(tone), "finishing-table__colour": column.kind === "base" && column.fieldname === "item", "fp-report__lot": column.kind === "base" && column.fieldname === "lot", "report-cell--last-column": column.key === columns.value.at(-1)?.key }
}

function isFrozen(column) { return column.kind === "base" && FROZEN_COLUMNS.includes(column.fieldname) }
function formattedCell(column, row) { return formatReportCell(column, { [column.fieldname]: cellValue(row, column) }) }
function cellLink(column, row) { return reportColumnLinkTarget(column, row, cellValue(row, column), currentPath.value) }

function frozenStyle(column, header) {
	if (!isFrozen(column)) return {}
	const left = frozenLefts.value[column.key]
	if (left === undefined) return {}
	return { position: "sticky", left: `${left}px`, zIndex: header ? 3 : 2 }
}

function measureFrozen() {
	const cells = table.value?.querySelectorAll("thead th") || []
	const widths = columns.value.map((_column, index) => cells[index]?.offsetWidth || 0)
	const lefts = frozenColumnOffsets(columns.value, widths)
	frozenLefts.value = window.innerWidth > 700 ? lefts : {}
}

async function generate() {
	const values = { lot: filters.lot, item: filters.item, season: filters.season, product_category: filters.productCategory }
	const applied = Object.fromEntries(Object.entries(values).filter(([, value]) => value))
	period.value = Object.values(applied).join(" · ")
	await generateReport(applied)
}

function requestFilters() {
	return Object.fromEntries(Object.entries({ lot: filters.lot, item: filters.item, season: filters.season, product_category: filters.productCategory }).filter(([, value]) => value))
}

function rebuild() { return generateReport(requestFilters(), { refresh: true }) }

function reset() {
	Object.assign(filters, defaultFilters())
	period.value = ""
	clear()
}

function restoreFilters(request) {
	if (!request) return
	Object.assign(filters, finishingPlanFormFilters(request))
	period.value = Object.values(request).filter(Boolean).join(" · ")
}

watch(filters, () => filtersChanged(requestFilters()), { deep: true })
watch(activeFilters, restoreFilters, { flush: "sync" })
watch(columns, async () => {
	frozenLefts.value = {}
	await nextTick()
	measureFrozen()
})
onMounted(() => {
	window.addEventListener("resize", measureFrozen)
	loadLayout()
})
onBeforeUnmount(() => window.removeEventListener("resize", measureFrozen))
useReportQueryPrefill(filters, ["lot", "item"], generate)
</script>

<style scoped>
.fp-report__scroll { max-height: min(70vh, 720px); }
.fp-report__frozen { background: var(--erp-surface); }
thead .fp-report__frozen { background: var(--erp-surface-muted); }
.fp-report__frozen-edge { box-shadow: inset -1px 0 0 var(--erp-border-strong); }
.fp-report__table td.report-cell--text { min-width: 10ch; }
.fp-report__table td.finishing-table__colour { min-width: 16ch; }
.fp-report__table td.fp-report__lot { white-space: nowrap; }
</style>

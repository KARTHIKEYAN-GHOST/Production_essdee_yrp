<template>
	<section data-finishing-report="rework-completion" aria-label="Rework Completion">
		<ReportShell :export-source="{ doctype: 'SD YRP Finishing Plan' }" title="Rework Completion" :generated="generated" :loading="loading" :has-results="colours.length > 0" copyable keep-results-while-loading @generate="generate" @reset="reset">
			<template #filters>
				<LinkField v-model="filters.lot" doctype="SD YRP Lot" label="Lot" placeholder="Search lot…" required :show-open-button="false" show-clear />
				<LinkField v-model="filters.process" doctype="YRP Process" label="Process" placeholder="Search process…" required :show-open-button="false" show-clear />
			</template>
			<template #metrics>
				<div class="report-metric"><i class="pi pi-palette" /><div><span>Colours</span><strong>{{ formatQuantity(colours.length) }}</strong></div></div>
				<div class="report-metric"><i class="pi pi-check-circle" /><div><span>Reworked Pieces</span><strong>{{ formatQuantity(grandTotal) }}</strong></div></div>
			</template>
			<div class="finishing-stack">
				<header class="rework-completion__heading">
					<h2>Rework Completion</h2>
					<span v-if="applied.lot || applied.process"><ReportDocumentLink doctype="SD YRP Lot" :name="applied.lot" /><template v-if="applied.lot && applied.process"> · </template>{{ applied.process }}</span>
				</header>
				<div class="finishing-scroll" role="region" tabindex="0" aria-label="Rework completion by colour and size">
					<table class="finishing-table report-table">
						<thead>
							<tr>
								<th class="finishing-table__index report-cell--num">S.No</th>
								<th class="finishing-table__colour">Colour</th>
								<th v-if="data.is_set_item" class="report-cell--text">{{ data.set_attr }}</th>
								<th class="finishing-table__type report-cell--text">Types</th>
								<th v-for="size in data.primary_values" :key="size" class="erp-number report-cell--num">{{ size }}</th>
								<th class="erp-number report-cell--num">Total</th>
							</tr>
						</thead>
						<tbody v-for="(colour, index) in colours" :key="colour">
							<tr v-for="(type, typeIndex) in data.types" :key="type">
								<template v-if="typeIndex === 0">
									<td :rowspan="data.types.length + 1" class="finishing-table__index report-cell--num">{{ index + 1 }}</td>
									<td :rowspan="data.types.length + 1" class="finishing-table__colour">{{ colour }}</td>
									<td v-if="data.is_set_item" :rowspan="data.types.length + 1" class="report-cell--text">{{ data.data[colour].part }}</td>
								</template>
								<td class="finishing-table__type report-cell--text">{{ type }}</td>
								<td v-for="size in data.primary_values" :key="size" class="erp-number report-cell--num">{{ formatQuantity(data.data[colour].values?.[size]?.[type] ?? 0) }}</td>
								<td class="erp-number report-cell--num finishing-table__row-total report-cell--last-column">{{ formatQuantity(data.data[colour].type_wise_total?.[type] ?? 0) }}</td>
							</tr>
							<tr class="finishing-table__total-row report-total-row">
								<td class="finishing-table__type report-cell--text">Total</td>
								<td v-for="size in data.primary_values" :key="size" class="erp-number report-cell--num">{{ formatQuantity(data.data[colour].size_wise_total?.[size] ?? 0) }}</td>
								<td class="erp-number report-cell--num report-cell--last-column">{{ formatQuantity(data.data[colour].colour_total?.total) }}</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</ReportShell>
		<DocumentErrorDialog :message="error" title="Rework Completion could not be generated" @dismiss="error = ''" />
	</section>
</template>

<script setup>
import { computed, reactive, ref } from "vue"

import { getReworkCompletion } from "../../../api/finishing.js"
import LinkField from "../../../components/common/LinkField.vue"
import DocumentErrorDialog from "../../../components/documents/DocumentErrorDialog.vue"
import ReportDocumentLink from "../../../components/reports/ReportDocumentLink.vue"
import ReportShell from "../../../components/reports/ReportShell.vue"
import { formatQuantity } from "../finishingViews.js"
import { useReportRequest } from "./useReportRequest.js"

const filters = reactive({ lot: "", process: "" })
const data = ref({})
const applied = ref({ lot: "", process: "" })
const { loading, generated, error, run, clear } = useReportRequest()
const colours = computed(() => Object.keys(data.value.data || {}))
const grandTotal = computed(() => colours.value.reduce((sum, colour) => sum + Number(data.value.data[colour].colour_total?.total || 0), 0))

function generate() {
	const message = !filters.lot ? "Select a Lot" : !filters.process ? "Select a Process" : ""
	const request = { lot: filters.lot, process: filters.process }
	run(message, () => getReworkCompletion(request), (value) => {
		data.value = value || {}
		applied.value = request
	})
}

function reset() {
	Object.assign(filters, { lot: "", process: "" })
	data.value = {}
	applied.value = { lot: "", process: "" }
	clear()
}
</script>

<style scoped>
.rework-completion__heading { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; min-width: 0; }
.rework-completion__heading h2 { margin: 0; color: var(--erp-text); font-size: var(--erp-font-size-section); font-weight: 700; }
.rework-completion__heading span { color: var(--erp-text-secondary); font-size: var(--erp-font-size-table); font-weight: 600; font-variant-numeric: tabular-nums; }
</style>

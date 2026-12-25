<template>
	<Dialog
		:visible="visible"
		modal
		header="Print Work Entry"
		class="erp-dialog--lg we-print-dialog"
		@update:visible="onUpdateVisible"
	>
		<div v-if="loading" class="we-dialog-body" aria-label="Loading print data">
			<Skeleton height="28px" />
			<Skeleton height="160px" />
		</div>

		<div v-else-if="!printData.rows.length" class="we-empty">
			No entries selected
		</div>

		<div v-else class="we-print-sheet">
			<div class="we-print-meta">
				<strong>{{ entryCountLabel }}</strong>
				<span>{{ printData.showAdvance ? "Manual & Combined Summary" : "Cutting Summary" }}</span>
			</div>

			<div class="we-print-table-wrap">
				<table class="we-print-table">
					<thead>
						<tr>
							<th>Emp ID</th>
							<th>Name</th>
							<th>Operation</th>
							<th v-if="printData.showAdvance" class="we-r">Advance</th>
							<th class="we-r">Total Qty</th>
							<th class="we-r">Total Value</th>
						</tr>
					</thead>
					<tbody>
						<tr v-for="(row, idx) in printData.rows" :key="`${row.entryId}-${idx}`">
							<td><strong>{{ row.empId }}</strong></td>
							<td>{{ row.name }}</td>
							<td>{{ row.operation }}</td>
							<td v-if="printData.showAdvance" class="we-r we-num">
								<span v-if="row.isCut" class="we-dash">—</span>
								<template v-else>{{ formatCurrency(row.advance) }}</template>
							</td>
							<td class="we-r we-num">{{ formatQty(row.totalQty) }}</td>
							<td class="we-r we-num"><strong>{{ formatCurrency(row.totalValue) }}</strong></td>
						</tr>
					</tbody>
				</table>
			</div>
		</div>

		<template #footer>
			<div class="we-dialog-footer">
				<Button label="Close" severity="secondary" text @click="close" />
				<Button
					label="Print"
					icon="pi pi-print"
					:disabled="loading || !printData.rows.length"
					@click="printNow"
				/>
			</div>
		</template>
	</Dialog>
</template>

<script setup>
import Button from "primevue/button"
import Dialog from "primevue/dialog"
import Skeleton from "primevue/skeleton"
import { computed } from "vue"

import { buildPrintRows, formatCurrency, formatQty } from "./workEntryUtils.js"

const props = defineProps({
	visible: { type: Boolean, default: false },
	entries: { type: Array, default: () => [] },
	loading: { type: Boolean, default: false },
})

const emit = defineEmits(["update:visible"])

const printData = computed(() => buildPrintRows(props.entries))

const entryCountLabel = computed(() => {
	const n = (props.entries || []).length
	return `${n} ${n === 1 ? "entry" : "entries"}`
})

function close() {
	emit("update:visible", false)
}

function onUpdateVisible(next) {
	emit("update:visible", next)
}

function printNow() {
	if (typeof window !== "undefined") window.print()
}
</script>

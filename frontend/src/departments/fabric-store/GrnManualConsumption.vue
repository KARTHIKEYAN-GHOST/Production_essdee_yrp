<template>
	<section class="grn-manual-consumption" aria-label="Consumed materials">
		<header class="grn-manual-consumption__header">
			<div><span>Manual entry process</span><h2>Consumed materials</h2></div>
			<strong>{{ formatQty(total) }}</strong>
		</header>
		<p class="grn-manual-consumption__hint">This process is not calculated. Enter only what the supplier actually consumed. Leave it empty to consume nothing.</p>
		<div class="erp-table-wrap" role="region" tabindex="0" aria-label="Consumed material quantities">
			<table v-entry-table class="erp-data-table">
				<thead><tr>
					<th>Item</th><th>Lot</th><th>Received Type</th>
					<th class="erp-number">Delivered</th><th class="erp-number">Already consumed</th>
					<th v-if="hasSupplierStock" class="erp-number">Supplier stock</th>
					<th class="erp-number">Consumed qty</th><th>UOM</th>
				</tr></thead>
				<tbody>
					<tr v-for="option in context.options || []" :key="option.work_order_deliverable">
						<td><DocumentLink doctype="Item" :name="option.item_variant" :label="option.item_variant" /></td>
						<td><DocumentLink v-if="option.lot" doctype="SD YRP Lot" :name="option.lot" :label="option.lot" /><span v-else>—</span></td>
						<td>{{ option.received_type || "—" }}</td>
						<td class="erp-number">{{ formatQty(option.delivered_qty) }}</td>
						<td class="erp-number">{{ formatQty(option.consumed_qty) }}</td>
						<td v-if="hasSupplierStock" class="erp-number">{{ formatQty(option.supplier_stock) }}</td>
						<td class="erp-number grn-manual-consumption__quantity">
							<InputNumber v-if="editable" :model-value="modelValue[option.work_order_deliverable] ?? null" :aria-label="`Consumed qty for ${option.item_variant}`" :min="0" :max-fraction-digits="3" fluid @update:model-value="update(option, $event)" @input="update(option, $event.value)" />
							<span v-else>{{ formatQty(option.quantity) }}</span>
						</td>
						<td>{{ option.uom }}</td>
					</tr>
					<tr v-if="!(context.options || []).length"><td :colspan="hasSupplierStock ? 8 : 7">The Work Order has no input rows.</td></tr>
				</tbody>
			</table>
		</div>
	</section>
</template>

<script setup>
import InputNumber from "primevue/inputnumber"
import { computed } from "vue"

import DocumentLink from "../../components/common/DocumentLink.vue"
import { vEntryTable } from "../../components/common/childGrid/entryTable.js"
import { manualConsumptionTotal } from "./grnManualConsumption.js"

const props = defineProps({
	context: { type: Object, default: () => ({}) },
	modelValue: { type: Object, default: () => ({}) },
	editable: { type: Boolean, default: false },
})
const emit = defineEmits(["update:modelValue"])

const hasSupplierStock = computed(() => (props.context.options || []).some((option) => option.supplier_stock !== undefined))
const total = computed(() => props.editable ? manualConsumptionTotal(props.modelValue) : (props.context.options || []).reduce((sum, option) => sum + Number(option.quantity || 0), 0))

function update(option, value) {
	emit("update:modelValue", { ...props.modelValue, [option.work_order_deliverable]: value })
}
function formatQty(value) { return Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 3 }) }
</script>

<style scoped>
.grn-manual-consumption { display: grid; gap: 0.5rem; }
.grn-manual-consumption__header { display: flex; justify-content: space-between; align-items: end; }
.grn-manual-consumption__header span { color: var(--p-text-muted-color); font-size: 0.75rem; }
.grn-manual-consumption__header h2 { margin: 0; font-size: 1rem; }
.grn-manual-consumption__hint { margin: 0; color: var(--p-text-muted-color); font-size: 0.8125rem; }
.grn-manual-consumption__quantity { width: 9rem; }
</style>

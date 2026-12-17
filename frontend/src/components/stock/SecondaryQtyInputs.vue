<template>
	<div v-if="entries.length" class="secondary-qty-inputs">
		<div class="secondary-qty-inputs__entries">
			<div v-for="entry in entries" :key="entry.uom" class="secondary-qty-inputs__entry">
				<InputNumber :model-value="shownQty(entry)" :aria-label="`${label} (${entry.uom})`" :placeholder="secondaryQtyLabel(entry.uom)" :min="0" :max-fraction-digits="3" :disabled="disabled" :invalid="isMissing" fluid @update:model-value="setQty(entry.uom, $event)" @input="setQty(entry.uom, $event.value)" />
				<span class="secondary-qty-inputs__uom">{{ entry.uom }}</span>
			</div>
		</div>
		<span v-if="rule.mandatory.length" class="erp-required-mark" aria-hidden="true">*</span>
	</div>
</template>

<script setup>
import InputNumber from "primevue/inputnumber"
import { computed } from "vue"
import { hasRequiredSecondaryQuantity, secondaryEntries, secondaryQtyLabel, secondaryRule } from "../../engine/stock/secondaryQuantities.js"

const props = defineProps({
	cell: { type: Object, required: true },
	itemRule: { type: Object, default: null },
	fallbackUom: { type: String, default: "" },
	disabled: Boolean,
	requireMandatory: Boolean,
	label: { type: String, default: "Secondary quantity" },
})
const emit = defineEmits(["update"])

const rule = computed(() => secondaryRule(props.itemRule, props.fallbackUom))
// One box per Manage Stock UOM (else the Default); at least one Manage Stock box must be above zero.
const entries = computed(() => secondaryEntries(props.cell, rule.value))
const isMissing = computed(() => props.requireMandatory && !hasRequiredSecondaryQuantity(props.cell, rule.value))

// A required box left at 0 shows blank, so it reads as still to be entered.
function shownQty(entry) {
	return rule.value.mandatory.length && !entry.qty ? null : entry.qty
}
function setQty(uom, value) {
	emit("update", entries.value.map((entry) => (entry.uom === uom ? { ...entry, qty: Math.max(Number(value) || 0, 0) } : entry)))
}
</script>

<style scoped>
.secondary-qty-inputs { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 4px; }
.secondary-qty-inputs__entries { display: grid; gap: 4px; min-width: 0; }
.secondary-qty-inputs__entry { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 4px; }
.secondary-qty-inputs__uom { color: var(--erp-text-muted); font-size: var(--erp-font-size-min); white-space: nowrap; }
</style>

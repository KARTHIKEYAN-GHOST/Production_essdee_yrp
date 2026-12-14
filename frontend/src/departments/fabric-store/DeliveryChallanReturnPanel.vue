<template>
	<section class="delivery-challan-return-panel" aria-label="Delivery Challan return">
		<header class="delivery-challan-return-panel__header">
			<div><span>Return</span><h2>Select return quantities</h2></div>
			<strong>{{ formatQty(selectedQuantity) }} selected</strong>
		</header>

		<div class="delivery-challan-return-panel__controls">
			<LinkField
				v-if="context.has_received_type"
				v-model="receivedType"
				label="Received Type *"
				doctype="YRP Received Type"
				:show-open-button="false"
				:disabled="Boolean(acting)"
			/>
			<label v-if="variants.whole_bundle" class="delivery-challan-return-panel__toggle">
				<span><strong>Return whole bundles</strong><small>Use a dedicated Cut Panel Movement for the returned bundles.</small></span>
				<ToggleSwitch v-model="returnWholeBundles" :disabled="Boolean(acting)" />
			</label>
			<LinkField
				v-if="returnWholeBundles"
				v-model="cutPanelMovement"
				label="Return Cut Panel Movement *"
				doctype="SD YRP Cut Panel Movement"
				:filters="variants.cut_panel_movement_filters || {}"
				:show-open-button="false"
				:disabled="Boolean(acting)"
			/>
		</div>
		<p v-if="movementNotice" class="delivery-challan-return-panel__notice" :class="{ 'is-error': movementError }" role="status">{{ movementNotice }}</p>

		<div v-if="rows.length" class="erp-table-wrap delivery-challan-return-panel__table" role="region" tabindex="0" aria-label="Delivery Challan return quantities">
			<table v-entry-table class="erp-data-table">
				<thead>
					<tr>
						<th>Item Variant</th><th>UOM</th><th class="erp-number">Delivered</th>
						<th class="erp-number">Consumed</th><th class="erp-number">Returned</th>
						<th class="erp-number">Returnable</th>
						<th v-if="showsSecondary" class="erp-number">Returnable {{ secondaryHeading }}</th>
						<th class="erp-number">Return Qty</th>
						<th v-if="showsSecondary" class="erp-number">{{ secondaryHeading }}</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="(row, index) in rows" :key="row.delivery_challan_item || `${row.item_variant}-${index}`">
						<td><strong>{{ row.item_variant || row.item || "—" }}</strong></td>
						<td>{{ row.uom || "—" }}</td>
						<td class="erp-number">{{ formatQty(row.delivered_quantity) }}</td>
						<td class="erp-number">{{ formatQty(row.consumed_quantity) }}</td>
						<td class="erp-number">{{ formatQty(row.already_returned) }}</td>
						<td class="erp-number delivery-challan-return-panel__available">{{ formatQty(row.returnable_quantity) }}</td>
						<td v-if="showsSecondary" class="erp-number delivery-challan-return-panel__available">{{ returnableSecondaryText(row.returnable_secondary) || "—" }}</td>
						<td class="erp-number">
							<InputNumber
								v-model="row.return_quantity" @input="row.return_quantity = $event.value"
								:aria-label="`Return quantity for ${row.item_variant || row.item || `item ${index + 1}`}`"
								:min="0"
								:max="Number(row.returnable_quantity || 0)"
								:max-fraction-digits="3"
								:disabled="Boolean(acting) || isLocked(row)"
								fluid
							/>
						</td>
						<td v-if="showsSecondary" class="erp-number delivery-challan-return-panel__secondary">
							<SecondaryQtyInputs
								v-if="row.secondary_uoms?.uoms?.length"
								:cell="row"
								:item-rule="row.secondary_uoms"
								:label="`Secondary quantity for ${row.item_variant || row.item || `item ${index + 1}`}`"
								:disabled="Boolean(acting)"
								:require-mandatory="Number(row.return_quantity) > 0"
								@update="setSecondaryEntries(row, $event)"
							/>
						</td>
					</tr>
				</tbody>
				<tfoot>
					<tr v-for="total in returnTotals" :key="`total-${total.uom}`" class="delivery-challan-return-panel__footer">
						<th scope="row">Total</th><td>{{ total.uom || "—" }}</td>
						<td class="erp-number">{{ formatQty(total.delivered_quantity) }}</td><td class="erp-number">{{ formatQty(total.consumed_quantity) }}</td><td class="erp-number">{{ formatQty(total.already_returned) }}</td>
						<td class="erp-number">{{ formatQty(total.returnable_quantity) }}</td>
						<td v-if="showsSecondary" />
						<td class="erp-number">{{ formatQty(total.return_quantity) }}</td>
						<td v-if="showsSecondary" />
					</tr>
				</tfoot>
			</table>
		</div>
		<div v-else class="delivery-challan-return-panel__empty"><i class="pi pi-inbox" /><span>No quantity is available to return.</span></div>

		<footer>
			<Button label="Close Return" severity="secondary" text :disabled="Boolean(acting)" @click="emit('close')" />
			<Button label="Create Return GRN" icon="pi pi-replay" :disabled="!canCreate" :loading="acting === 'return'" @click="createReturn" />
		</footer>
	</section>
	<DocumentErrorDialog :message="error" title="Delivery Challan return could not be created" />
</template>

<script setup>
import Button from "primevue/button"
import InputNumber from "primevue/inputnumber"
import ToggleSwitch from "primevue/toggleswitch"
import { computed, ref, watch } from "vue"

import { getDeliveryChallanReturnMovement } from "../../api/fabricStore.js"
import LinkField from "../../components/common/LinkField.vue"
import { vEntryTable } from "../../components/common/childGrid/entryTable.js"
import DocumentErrorDialog from "../../components/documents/DocumentErrorDialog.vue"
import SecondaryQtyInputs from "../../components/stock/SecondaryQtyInputs.vue"
import { getReturnTotalsByUom } from "../../engine/stock/deliveryChallanTotals.js"
import { exceedsReturnableSecondary, hasRequiredSecondaryQuantity, returnableSecondaryText, secondaryQtyLabel, secondaryRule, setSecondaryEntries } from "../../engine/stock/secondaryQuantities.js"

const props = defineProps({
	context: { type: Object, default: () => ({}) },
	acting: { type: String, default: "" },
	error: { type: String, default: "" },
})
const emit = defineEmits(["create", "close"])

const rows = ref([])
const receivedType = ref("")
const returnWholeBundles = ref(false)
const cutPanelMovement = ref("")
const movementRows = ref(null)
const movementError = ref("")
const loadingMovement = ref(false)
const variants = computed(() => props.context.variants || {})
const returnTotals = computed(() => getReturnTotalsByUom(rows.value))
const selectedQuantity = computed(() => rows.value.reduce((total, row) => total + Number(row.return_quantity || 0), 0))
const showsSecondary = computed(() => rows.value.some((row) => row.secondary_uoms?.uoms?.length))
const secondaryHeading = computed(() => secondaryQtyLabel(rows.value.flatMap((row) => row.secondary_uoms?.uoms || [])))
// Like a DC or GRN row, a returned row of a Manage Stock Item needs its Secondary Qty.
const hasSecondaryQuantities = computed(() => rows.value.every((row) => !(Number(row.return_quantity) > 0) || (hasRequiredSecondaryQuantity(row, secondaryRule(row.secondary_uoms)) && !exceedsReturnableSecondary(row, row.returnable_secondary))))
const canCreate = computed(() => Boolean(
	selectedQuantity.value > 0
	&& hasSecondaryQuantities.value
	&& (!props.context.has_received_type || receivedType.value)
	&& (!returnWholeBundles.value || (cutPanelMovement.value && movementRows.value && !movementError.value))
	&& !loadingMovement.value
	&& !props.acting,
))
const movementNotice = computed(() => {
	if (movementError.value) return movementError.value
	if (returnWholeBundles.value && movementRows.value) return `Every panel of ${cutPanelMovement.value} is filled in and locked. A Cut Panel Movement return must take back the whole movement.`
	if (returnWholeBundles.value) return "Select the Cut Panel Movement that holds the returned bundles. Its quantities fill in and lock."
	if (variants.value.whole_bundle) return `Typed panel quantities come back as collapsed stock${props.context.return_location ? ` at ${props.context.return_location}` : ""}, not as bundles. Later moves of that stock need Allow Non Bundle or a collapsed Cut Panel Movement.`
	return ""
})

function isLocked(row) {
	return Boolean(returnWholeBundles.value && (movementRows.value?.panel_rows || []).includes(row.delivery_challan_item))
}

let movementRequest = 0
watch([returnWholeBundles, cutPanelMovement], async ([wholeBundles, movement]) => {
	const request = ++movementRequest
	movementError.value = ""
	loadingMovement.value = false
	if (movementRows.value) rows.value.forEach((row) => { if (isLockedBy(movementRows.value, row)) row.return_quantity = 0 })
	movementRows.value = null
	if (!wholeBundles || !movement || !props.context.delivery_challan) return
	loadingMovement.value = true
	try {
		const result = await getDeliveryChallanReturnMovement(props.context.delivery_challan, movement)
		if (request !== movementRequest) return
		movementRows.value = result
		rows.value.forEach((row) => {
			if (isLockedBy(result, row)) row.return_quantity = Number(result.quantities?.[row.delivery_challan_item] || 0)
		})
	} catch (failure) {
		if (request === movementRequest) movementError.value = failure?.message || String(failure)
	} finally {
		if (request === movementRequest) loadingMovement.value = false
	}
})
function isLockedBy(result, row) { return (result?.panel_rows || []).includes(row.delivery_challan_item) }

watch(
	() => props.context,
	(context) => {
		rows.value = clone(context.items || [])
		receivedType.value = context.default_received_type || ""
		returnWholeBundles.value = false
		cutPanelMovement.value = ""
	},
	{ immediate: true },
)

function createReturn() {
	if (!canCreate.value) return
	emit("create", {
		items: rows.value.filter((row) => Number(row.return_quantity || 0) > 0),
		received_type: receivedType.value || undefined,
		return_whole_bundles: returnWholeBundles.value ? 1 : 0,
		cut_panel_movement: returnWholeBundles.value ? cutPanelMovement.value : undefined,
	})
}
function formatQty(value) { return Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 3 }) }
function clone(value) { return JSON.parse(JSON.stringify(value || [])) }
</script>

<style scoped>
.delivery-challan-return-panel { display: grid; overflow: hidden; border: 1px solid var(--erp-border); border-radius: var(--erp-panel-radius); background: var(--erp-surface); box-shadow: 0 7px 20px rgb(28 61 45 / 4%); }
.delivery-challan-return-panel__header { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 13px; border-bottom: 1px solid var(--erp-border); border-left: 3px solid color-mix(in srgb, var(--erp-accent) 68%, var(--erp-surface)); background: color-mix(in srgb, var(--erp-surface-soft) 78%, var(--erp-surface)); }
.delivery-challan-return-panel__header > div { display: grid; gap: 2px; }
.delivery-challan-return-panel__header span { color: var(--erp-accent-dark); font-size: var(--erp-font-size-min); font-weight: 800; letter-spacing: .05em; text-transform: uppercase; }
.delivery-challan-return-panel__header h2 { margin: 0; font-size: var(--erp-font-size-section); }
.delivery-challan-return-panel__header > strong { padding: 4px 8px; color: var(--erp-accent); font-size: var(--erp-font-size-caption); background: var(--erp-accent-soft); border-radius: var(--erp-pill-radius); }
.delivery-challan-return-panel__controls { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); align-items: end; gap: var(--erp-space-3); padding: var(--erp-space-3); }
.delivery-challan-return-panel__toggle { display: flex; min-height: 56px; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 10px; border-left: 3px solid var(--erp-border-strong); background: var(--erp-surface-soft); }
.delivery-challan-return-panel__toggle > span { display: grid; gap: 2px; }
.delivery-challan-return-panel__toggle strong { color: var(--erp-text); font-size: var(--erp-font-size-caption); }
.delivery-challan-return-panel__toggle small { color: var(--erp-text-muted); font-size: var(--erp-font-size-min); line-height: 1.25; }
.delivery-challan-return-panel__notice { white-space: pre-line; margin: 0 var(--erp-space-3) var(--erp-space-3); padding: 8px 10px; color: var(--erp-text); font-size: var(--erp-font-size-caption); border-left: 3px solid var(--erp-accent); background: var(--erp-accent-soft); }
.delivery-challan-return-panel__notice.is-error { border-left-color: var(--erp-danger, #c0392b); background: color-mix(in srgb, var(--erp-danger, #c0392b) 10%, var(--erp-surface)); }
.delivery-challan-return-panel__table { margin: 0 var(--erp-space-3); border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); }
.delivery-challan-return-panel__table table { min-width: 1000px; }
.delivery-challan-return-panel__secondary { min-width: 180px; }
.delivery-challan-return-panel__table :deep(.p-inputnumber) { min-width: 96px; }
.delivery-challan-return-panel__table :deep(.p-inputnumber-input) { height: 32px; padding: 5px 8px; text-align: right; }
.delivery-challan-return-panel__available { color: var(--erp-accent); font-weight: 800; }
.delivery-challan-return-panel__empty { display: grid; min-height: 110px; place-items: center; align-content: center; gap: 6px; color: var(--erp-text-muted); }
.delivery-challan-return-panel footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: var(--erp-space-3); }
@media (max-width: 900px) { .delivery-challan-return-panel__controls { grid-template-columns: 1fr; } }
@media (max-width: 640px) { .delivery-challan-return-panel footer { align-items: stretch; flex-direction: column; } }
@media (max-width: 1024px), (pointer: coarse) { .delivery-challan-return-panel :deep(.p-button) { min-width: 44px; min-height: 44px; } .delivery-challan-return-panel__table :deep(.p-inputnumber-input) { height: 44px; min-height: 44px; } }
.delivery-challan-return-panel__footer th, .delivery-challan-return-panel__footer td { color: var(--erp-text); font-weight: 800; text-align: left; background: var(--erp-surface-muted); border-top: 1px solid var(--erp-border-strong); }
.delivery-challan-return-panel__footer td.erp-number { text-align: right; font-variant-numeric: tabular-nums; }
</style>

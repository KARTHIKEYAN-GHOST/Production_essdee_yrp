<template>
	<Dialog
		:visible="visible"
		modal
		:dismissable-mask="false"
		maximizable
		:header="title"
		class="fabric-stock-operation-dialog erp-entity-dialog erp-dialog--xl"
		@update:visible="requestVisibility"
	>
		<div v-if="loading" class="fabric-stock-loading"><Skeleton v-for="index in 6" :key="index" height="3rem" /></div>
		<div v-else class="fabric-stock-stack">
			<section class="fabric-operation-fields">
				<FormField v-for="field in headerFields" :key="field.fieldname" :class="{ 'fabric-select-field': field.fieldtype === 'Select', 'fabric-wide-field': field.fieldtype === 'Small Text' }" :field="field" :form="form" :search-handler="stockEntryFields.linkSearchHandlers[field.fieldname]?.(form)" :model-value="form[field.fieldname]" :required="Boolean(field.reqd)" :invalid="Boolean(fieldErrors[field.fieldname])" :error="fieldErrors[field.fieldname] || ''" :show-open-button="false" :show-clear="!field.read_only" @update:model-value="updateField(field.fieldname, $event)" />
			</section>

			<StockItemComposer
				v-model="itemDetails"
				:operation="operation"
				:purpose="form.purpose"
				:update-type="form.update_type"
				:editor="editor"
				:read-only="editor.protected_completion"
				:inline-editable="operation === 'stock_entry' && !editor.protected_completion"
				:schema-loader="loadSchema"
				:row-preparer="prepareRow"
			/>
		</div>

		<template #footer>
			<div class="fabric-stock-footer">
				<Button label="Close" severity="secondary" text :disabled="saving" @click="requestVisibility(false)" />
				<div><DocumentDeleteButton v-if="canDelete" :doctype="editor.doctype" :document-label="labels[operation]" :name="currentName" :docstatus="Number(editor.docstatus ?? editor.record?.docstatus ?? 0)" :disabled="saving" :redirect="false" @deleted="documentDeleted" /><Button v-if="canDiscard" label="Discard Draft" icon="pi pi-trash" severity="danger" outlined :disabled="saving" @click="requestDiscard" /><DocumentSaveButton :saved="Boolean(currentName)" :dirty="dirty" :docstatus="Number(editor.docstatus || editor.record?.docstatus || 0)" :document-label="`${labels[operation]} ${currentName}`.trim()" :show-save="!editor.protected_completion && (editor.permissions?.can_create || editor.permissions?.can_write)" :show-submit="Boolean(editor.permissions?.can_submit)" :submit-label="editor.protected_completion ? 'Submit Completion' : 'Submit'" :disabled="!canSave" :loading="saving" @save="save(false)" @submit="save(true)" /></div>
			</div>
		</template>
	</Dialog>
	<DocumentErrorDialog :message="error" :title="`${title} could not be completed`" @dismiss="error = ''" />
</template>

<script setup>
import stockEntryFields from "../../config/fields/stock-entry.js"
import Button from "primevue/button"
import Dialog from "primevue/dialog"
import Skeleton from "primevue/skeleton"
import { computed, reactive, ref, watch } from "vue"

import { getCount } from "../../api/frappe.js"
import { discardCompletionDraft, getFabricStockItemSchema, getFabricStockOperationEditor, getStockUpdateRates, saveFabricStockOperation } from "../../api/fabricStore.js"
import FormField from "../../components/common/FormField.vue"
import DocumentDeleteButton from "../../components/documents/DocumentDeleteButton.vue"
import DocumentErrorDialog from "../../components/documents/DocumentErrorDialog.vue"
import DocumentSaveButton from "../../components/documents/DocumentSaveButton.vue"
import StockItemComposer from "../../components/stock/StockItemComposer.vue"
import { hasRequiredSecondaryQuantity, secondaryRule } from "../../engine/stock/secondaryQuantities.js"
import { mapFieldError, requiredFieldErrors } from "../../utils/fieldErrors.js"
import { useActionConfirmation } from "../../utils/useActionConfirmation.js"
import { prepareStockUpdateRow, refreshStockUpdateGroupRates } from "../../utils/stockItemComposer.js"
import { buildStockHeaderFields, createSupplierAutofill, createWarehouseCheck } from "./stockHeaderFields.js"
import { createStockEntryAutofill } from "./stockEntryAutofill.js"
import { withNewDocumentDefaults } from "../../utils/newDocumentDefaults.js"

const props = defineProps({
	visible: { type: Boolean, default: false },
	operation: { type: String, required: true },
	name: { type: String, default: "" },
	expectedModified: { type: String, default: "" },
	initialEditor: { type: Object, default: null },
	sourceContext: { type: Object, default: () => ({}) },
	newDefaults: { type: Object, default: () => ({}) },
})
const emit = defineEmits(["update:visible", "changed"])
const confirmAction = useActionConfirmation()

const labels = { stock_entry: "Stock Entry", stock_reconciliation: "Stock Reconciliation", stock_update: "Stock Update", lot_transfer: "Lot Transfer" }
const loading = ref(false)
const saving = ref(false)
const saveMode = ref("")
const error = ref("")
const fieldErrors = ref({})
const currentName = ref(props.name)
const cleanSignature = ref("")
const editor = ref({ dimensions: [], permissions: {} })
const itemDetails = ref([])
const form = reactive(emptyForm())
const signature = computed(() => JSON.stringify({ form, itemDetails: itemDetails.value }))
const dirty = computed(() => !loading.value && signature.value !== cleanSignature.value)
const title = computed(() => `${currentName.value ? "Edit" : "Create"} ${labels[props.operation] || "Stock Document"}${currentName.value ? ` · ${currentName.value}` : ""}`)
const canSave = computed(() => {
	const canMutate = editor.value.protected_completion
		? editor.value.permissions?.can_submit
		: editor.value.permissions?.can_create || editor.value.permissions?.can_write
	return Boolean(canMutate)
})

const headerFields = computed(() => buildStockHeaderFields(props.operation, form, editor.value))
const warehouseCheck = createWarehouseCheck(
	form,
	async (warehouse, supplier) => Boolean(await getCount("Warehouse", [["name", "=", warehouse], ["supplier", "=", supplier]])),
	(reason) => { error.value = reason?.message || "Unable to check the Warehouse for this Supplier." },
)
const supplierAutofill = createSupplierAutofill(form, warehouseCheck, {
	onChange: (changes) => { if ("warehouse" in changes) refreshStockUpdateRates() },
	onError: (reason) => { error.value = reason?.message || "Unable to fill the Warehouse for this Supplier." },
})
const stockEntryAutofill = createStockEntryAutofill(form, warehouseCheck, () => headerFields.value, {
	onChange: (changes) => { for (const fieldname in changes) delete fieldErrors.value[fieldname] },
	onError: (reason) => { error.value = reason?.message || "Unable to fill the Warehouse for this Location." },
})
function updateField(fieldname, value) {
	form[fieldname] = value
	delete fieldErrors.value[fieldname]
	warehouseCheck.supplierChanged(fieldname)
	supplierAutofill.supplierChanged(props.operation, fieldname)
	stockEntryAutofill.locationChanged(props.operation, fieldname)
	if (fieldname === "purpose" && value === "Material Receipt") form.from_warehouse = ""
	if (fieldname === "purpose" && (value === "Material Issue" || value === "Material Consumed")) form.to_warehouse = ""
	if (fieldname === "warehouse") refreshStockUpdateRates()
}

const canDiscard = computed(() => Boolean(currentName.value && editor.value.protected_completion && editor.value.permissions?.can_delete))

const canDelete = computed(() => Boolean(currentName.value && Number(editor.value.docstatus ?? editor.value.record?.docstatus ?? 0) === 0 && editor.value.permissions?.can_delete && !canDiscard.value))
function documentDeleted() {
	emit("update:visible", false)
	emit("changed")
}

watch(() => [props.visible, props.operation, props.name, JSON.stringify(props.sourceContext || {}), props.initialEditor], ([visible]) => { if (visible) { currentName.value = props.name; load() } }, { immediate: true })

async function load(reload = false) {
	loading.value = true
	error.value = ""
	fieldErrors.value = {}
	itemDetails.value = []
	Object.assign(form, emptyForm())
	supplierAutofill.forget()
	stockEntryAutofill.forget()
	try {
		editor.value = (!reload && props.initialEditor) || await getFabricStockOperationEditor(props.operation, { name: currentName.value, sourceContext: props.sourceContext }) || { dimensions: [], permissions: {} }
		Object.assign(form, editor.value.defaults || {})
		itemDetails.value = clone(editor.value.item_groups || [])
		if (!currentName.value && !props.initialEditor && !Object.keys(props.sourceContext || {}).length) await applyNewDefaults()
		cleanSignature.value = signature.value
	} catch (reason) { error.value = reason?.message || "Unable to prepare this stock document." }
	finally { loading.value = false }
}

/** Fills the list's filter values into empty header fields, with the autofill a field change runs. */
async function applyNewDefaults() {
	const known = Object.fromEntries(Object.entries(props.newDefaults || {}).filter(([fieldname]) => fieldname in form))
	const next = withNewDocumentDefaults(form, known)
	for (const fieldname of Object.keys(known)) if (next[fieldname] !== form[fieldname]) updateField(fieldname, next[fieldname])
	await Promise.all([warehouseCheck.settled(), supplierAutofill.settled(), stockEntryAutofill.settled()])
}

function loadSchema(operation, item) { return getFabricStockItemSchema(operation, item) }
async function prepareRow(row) {
	if (props.operation !== "stock_update") return row
	return prepareStockUpdateRow(row, form.warehouse, getStockUpdateRates)
}
async function refreshStockUpdateRates() {
	const warehouse = form.warehouse
	if (props.operation !== "stock_update" || !warehouse || !itemDetails.value.length) return
	try {
		const groups = await refreshStockUpdateGroupRates(itemDetails.value, warehouse, getStockUpdateRates)
		if (warehouse === form.warehouse) itemDetails.value = groups
	} catch (reason) { error.value = reason?.message || "Unable to refresh the Valuation Rates." }
}
async function save(submit) {
	if (!canSave.value) return
	await warehouseCheck.settled()
	await supplierAutofill.settled()
	await stockEntryAutofill.settled()
	fieldErrors.value = requiredFieldErrors(headerFields.value, form)
	if (Object.keys(fieldErrors.value).length) return
	if (!itemDetails.value.some((group) => group.items?.length)) { error.value = "Add at least one Item."; return }
	const mandatoryDimensions = (editor.value.dimensions || []).filter((dim) => dim.mandatory)
	let positiveRows = 0
	for (const group of itemDetails.value) {
		for (const row of group.items || []) {
			const cells = Object.values(row.values || {})
			const rowHasQty = cells.some((cell) => Number(cell?.qty || 0) > 0)
			if (!rowHasQty && props.operation !== "stock_reconciliation") continue
			positiveRows += 1
			for (const dim of mandatoryDimensions) {
				if (!row.dimensions?.[dim.fieldname]) {
					error.value = `${dim.label} is required for ${row.name || "every item"}.`
					return
				}
			}
			const rule = secondaryRule(row.secondary_uoms, row.secondary_uom)
			if (props.operation === "stock_entry" && rule.mandatory.length) {
				for (const cell of cells) {
					if (Number(cell?.qty || 0) > 0 && !hasRequiredSecondaryQuantity(cell, rule)) {
						error.value = `Secondary Qty (${rule.mandatory.join(" / ")}) is required for ${row.name || "item"}.`
						return
					}
				}
			}
		}
	}
	if (props.operation !== "stock_reconciliation" && positiveRows === 0) {
		error.value = "Enter a quantity greater than zero for at least one Item."
		return
	}
	saving.value = true
	saveMode.value = submit ? "submit" : "draft"
	error.value = ""
	try {
		const saved = await saveFabricStockOperation(props.operation, { ...form, item_details: itemDetails.value }, { name: currentName.value, expectedModified: editor.value.modified || props.expectedModified, submit })
		cleanSignature.value = signature.value
		currentName.value = saved.record?.name || saved.name
		if (!submit) await load(true)
		emit("changed", saved)
		if (submit) emit("update:visible", false)
	} catch (reason) {
		const mapped = mapFieldError(reason, headerFields.value, "Unable to save this stock document.")
		fieldErrors.value = mapped.fields
		error.value = mapped.message
	}
	finally { saving.value = false; saveMode.value = "" }
}
function requestDiscard() {
	confirmAction({
		header: "Discard completion draft?",
		message: `Delete draft ${currentName.value}? Complete Transfer will prepare a fresh entry from the pending quantities.`,
		acceptLabel: "Discard Draft",
		rejectLabel: "Keep Draft",
		acceptIcon: "pi pi-trash",
		accept: discard,
	})
}
async function discard() {
	saving.value = true
	error.value = ""
	try {
		const discarded = await discardCompletionDraft(currentName.value, editor.value.modified || props.expectedModified)
		cleanSignature.value = signature.value
		emit("changed", discarded)
		emit("update:visible", false)
	} catch (reason) { error.value = reason?.message || "Unable to discard this draft." }
	finally { saving.value = false }
}
function requestVisibility(value) {
	if (value) return
	if (dirty.value) return confirmAction({
		header: "Discard stock document changes?",
		message: "Discard the unsaved stock document changes? This cannot be undone.",
		acceptLabel: "Discard Changes",
		rejectLabel: "Keep Editing",
		acceptIcon: "pi pi-trash",
		accept: () => emit("update:visible", false),
	})
	emit("update:visible", false)
}
function emptyForm() { return { against: "", against_id: "", material_request: "", from_supplier: "", to_supplier: "", outgoing_stock_entry: "", skip_transit: 0, purpose: "", update_type: "", from_warehouse: "", to_warehouse: "", default_warehouse: "", default_supplier: "", warehouse: "", supplier: "", posting_date: "", posting_time: "", edit_posting_date_and_time: 0, transfer_supplier: "", vehicle_no: "", terms_and_condition: "", additional_amount: 0, sd_yrp_excess_from_purchase_order: 0, comments: "" } }
function clone(value) { return JSON.parse(JSON.stringify(value || [])) }
</script>

<style scoped>
.fabric-stock-loading, .fabric-stock-stack { display: grid; gap: var(--erp-space-3); }
.fabric-stock-stack { overflow-y: visible; padding: 1px; }
.fabric-operation-fields { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--erp-space-3); }
.fabric-wide-field { grid-column: 1 / -1; }
.fabric-select-field { display: grid; align-content: start; gap: 6px; }
.fabric-select-field > span { color: #405047; font-size: var(--erp-font-size-caption); font-weight: 700; }
.fabric-stock-footer { display: flex; width: 100%; align-items: center; justify-content: space-between; gap: 12px; }
.fabric-stock-footer > div { display: flex; gap: 8px; }
@media (max-width: 860px) { .fabric-operation-fields { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 640px) {
	.fabric-operation-fields { grid-template-columns: 1fr; }
	.fabric-stock-footer { align-items: stretch; flex-direction: column; }
	.fabric-stock-footer > div { display: grid; grid-template-columns: 1fr; }
	.fabric-stock-footer > :deep(.p-button),
	.fabric-stock-footer > div,
	.fabric-stock-footer > div :deep(.document-save-button) { width: 100%; }
}
</style>

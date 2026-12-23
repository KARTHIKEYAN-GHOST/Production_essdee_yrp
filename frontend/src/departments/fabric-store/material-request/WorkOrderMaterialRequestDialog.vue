<template>
	<Dialog
		:visible="visible"
		modal
		header="Create Material Request"
		class="erp-dialog--lg"
		:dismissable-mask="false"
		@update:visible="emit('update:visible', $event)"
	>
		<div v-if="loading" class="mr-dlg-loading">Loading Work Order deliverables…</div>
		<div v-else class="mr-dlg">
			<Message v-if="error" severity="error" :closable="false">{{ error }}</Message>

			<div class="mr-dlg-meta">
				<div><span>Work Order</span><strong>{{ workOrder.name }}</strong></div>
				<div v-if="workOrder.lot"><span>Lot</span><strong>{{ workOrder.lot }}</strong></div>
				<div v-if="workOrder.process_name"><span>Process</span><strong>{{ workOrder.process_name }}</strong></div>
				<div v-if="workOrder.supplier_name || workOrder.supplier"><span>Supplier</span><strong>{{ workOrder.supplier_name || workOrder.supplier }}</strong></div>
			</div>

			<div class="mr-dlg-fields">
				<DateField v-model="postingDate" label="Date *" :disabled="isBusy" />
				<div class="mr-dlg-field">
					<label class="erp-field-label" for="mr-dlg-comments">Comments</label>
					<InputText id="mr-dlg-comments" v-model="comments" placeholder="Optional note…" :disabled="isBusy" />
				</div>
			</div>

			<div class="mr-dlg-section-head">
				<strong>Requested Items</strong>
				<Button label="Add Item" icon="pi pi-plus" size="small" severity="secondary" outlined :disabled="isBusy" @click="addRow" />
			</div>

			<div v-if="!rows.length" class="mr-dlg-empty">No items added yet. Click "Add Item" to add materials.</div>
			<div v-else class="mr-dlg-table-wrap">
				<table class="mr-dlg-table">
					<thead>
						<tr>
							<th class="mr-col-check">
								<Checkbox :model-value="allSelected" binary :disabled="isBusy" @update:model-value="toggleAll" />
							</th>
							<th>Item</th>
							<th>Lot</th>
							<th>UOM</th>
							<th class="mr-num">WO Pending</th>
							<th class="mr-num">Prev. Requested</th>
							<th class="mr-num">Requested Qty</th>
							<th class="mr-col-check" />
						</tr>
					</thead>
					<tbody>
						<tr v-for="(row, idx) in rows" :key="row.ref_docname || `row-${idx}`" :class="{ 'mr-row--muted': !row.selected }">
							<td class="mr-col-check">
								<Checkbox v-model="row.selected" binary :disabled="isBusy" />
							</td>
							<td class="mr-item-cell">
								<LinkField
									v-model="row.item_variant"
									doctype="Item"
									label=""
									placeholder="Select Item…"
									:allow-variants="true"
									:allow-create="false"
									:disabled="isBusy"
									@update:model-value="onRowItemChange(row)"
								/>
							</td>
							<td class="mr-lot-cell">
								<LinkField
									v-model="row.lot"
									doctype="SD YRP Lot"
									label=""
									placeholder="Lot…"
									:allow-create="false"
									:disabled="isBusy"
								/>
							</td>
							<td>{{ row.uom || "—" }}</td>
							<td class="mr-num">{{ formatQty(row.pending_qty) }}</td>
							<td class="mr-num">{{ formatQty(row.already_requested_qty) }}</td>
							<td class="mr-num">
								<input
									type="text"
									inputmode="decimal"
									class="mr-qty-input"
									:value="rowQtyText(row)"
									:disabled="isBusy"
									@input="applyRowQtyInput(row, $event.target.value)"
									@blur="commitRowQtyInput(row)"
									@keydown.enter.prevent="commitRowQtyInput(row)"
								/>
							</td>
							<td class="mr-col-check">
								<Button icon="pi pi-trash" text rounded severity="danger" size="small" :disabled="isBusy" aria-label="Remove item" @click="removeRow(idx)" />
							</td>
						</tr>
					</tbody>
				</table>
			</div>
		</div>

		<template #footer>
			<div class="mr-dlg-footer">
				<span v-if="rows.length" class="mr-dlg-total">{{ selectedCount }} selected · Total: <strong>{{ formatQty(totalRequested) }}</strong></span>
				<div class="mr-dlg-actions">
					<Button label="Cancel" severity="secondary" text :disabled="isBusy" @click="emit('update:visible', false)" />
					<Button label="Save Draft" icon="pi pi-save" severity="secondary" outlined :loading="busy === 'draft'" :disabled="isBusy || !selectedCount" @click="save(false)" />
					<Button v-if="canSubmit" label="Save & Submit" icon="pi pi-check" :loading="busy === 'submit'" :disabled="isBusy || !selectedCount" @click="save(true)" />
				</div>
			</div>
		</template>
	</Dialog>
</template>

<script setup>
import Button from "primevue/button"
import Checkbox from "primevue/checkbox"
import Dialog from "primevue/dialog"
import InputText from "primevue/inputtext"
import Message from "primevue/message"
import { useToast } from "primevue/usetoast"
import { computed, ref, watch } from "vue"

import { getMaterialRequestDefaults, saveMaterialRequest } from "../../../api/materialRequest.js"
import DateField from "../../../components/common/DateField.vue"
import LinkField from "../../../components/common/LinkField.vue"
import { applyRowQtyInput, commitRowQtyInput, formatQty, normalizeEditableItems, rowQtyText, selectedPayloadItems } from "./materialRequestViews.js"

const props = defineProps({
	visible: { type: Boolean, default: false },
	workOrder: { type: Object, default: () => ({}) },
})
const emit = defineEmits(["update:visible", "created"])
const toast = useToast()

const loading = ref(false)
const busy = ref("")
const error = ref("")
const postingDate = ref("")
const comments = ref("")
const rows = ref([])
const canSubmit = ref(false)

const isBusy = computed(() => Boolean(busy.value))
const selectedCount = computed(() => rows.value.filter((row) => row.selected && row.item_variant && Number(row.requested_qty) > 0).length)
const allSelected = computed(() => rows.value.length > 0 && rows.value.every((row) => row.selected))
const totalRequested = computed(() => rows.value.reduce((sum, row) => sum + (row.selected ? Number(row.requested_qty) || 0 : 0), 0))

watch(() => props.visible, (open) => {
	if (open && props.workOrder?.name) loadDefaults()
})

async function loadDefaults() {
	loading.value = true
	error.value = ""
	busy.value = ""
	try {
		const data = await getMaterialRequestDefaults({ against: "YRP Work Order", againstId: props.workOrder.name })
		postingDate.value = data.posting_date || ""
		comments.value = ""
		rows.value = normalizeEditableItems(data.items || [])
		canSubmit.value = Boolean(data.permissions?.can_submit)
	} catch (reason) {
		error.value = reason?.message || "Unable to load Work Order deliverables."
	} finally {
		loading.value = false
	}
}

function toggleAll(checked) {
	for (const row of rows.value) {
		row.selected = Boolean(checked)
		if (checked && Number(row.requested_qty) <= 0 && Number(row.pending_qty) > 0) {
			delete row._qtyText
			row.requested_qty = Number(row.pending_qty)
		}
	}
}

function addRow() {
	rows.value.push({
		selected: true,
		ref_docname: "",
		item_variant: "",
		lot: props.workOrder?.lot || "",
		uom: "",
		received_type: "",
		pending_qty: 0,
		already_requested_qty: 0,
		requested_qty: 1,
		delivered_qty: 0,
		remaining_qty: 0,
		set_combination: "",
	})
}

function removeRow(index) {
	rows.value.splice(index, 1)
}

function onRowItemChange(row) {
	row.ref_docname = ""
	row.uom = ""
	row.pending_qty = 0
}

async function save(submit) {
	const items = selectedPayloadItems(rows.value)
	if (!items.length) {
		error.value = "Enter a Requested Qty greater than zero for at least one item."
		return
	}
	busy.value = submit ? "submit" : "draft"
	error.value = ""
	try {
		const result = await saveMaterialRequest(
			{
				against: "YRP Work Order",
				against_id: props.workOrder.name,
				posting_date: postingDate.value,
				comments: comments.value,
				items,
			},
			{ submit },
		)
		toast.add({
			severity: "success",
			summary: submit ? `Submitted ${result.record.name}` : `Created draft ${result.record.name}`,
			life: 2500,
		})
		emit("created", result)
		emit("update:visible", false)
	} catch (reason) {
		error.value = reason?.message || "Unable to save Material Request."
	} finally {
		busy.value = ""
	}
}
</script>

<style scoped>
.mr-dlg { display: grid; gap: 14px; }
.mr-dlg-loading, .mr-dlg-empty { padding: 24px; color: var(--erp-text-muted); text-align: center; }
.mr-dlg-meta { display: flex; flex-wrap: wrap; gap: 12px 24px; padding: 10px 12px; border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); background: var(--erp-surface-soft); font-size: 13px; }
.mr-dlg-meta > div { display: grid; gap: 2px; }
.mr-dlg-meta span { color: var(--erp-text-muted); font-size: 11px; font-weight: 650; text-transform: uppercase; letter-spacing: .03em; }
.mr-dlg-fields { display: grid; grid-template-columns: minmax(160px, .45fr) minmax(0, 1fr); gap: 12px; align-items: start; }
.mr-dlg-field { display: grid; gap: 6px; }
.mr-dlg-section-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.mr-dlg-table-wrap { max-height: 360px; overflow: auto; border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); }
.mr-dlg-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.mr-dlg-table th, .mr-dlg-table td { padding: 8px 10px; border-bottom: 1px solid var(--erp-border); text-align: left; vertical-align: middle; }
.mr-dlg-table th { position: sticky; top: 0; z-index: 1; background: var(--erp-surface-soft); color: var(--erp-text-muted); font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; }
.mr-col-check { width: 38px; text-align: center !important; }
.mr-num { text-align: right !important; font-variant-numeric: tabular-nums; white-space: nowrap; }
.mr-item-cell { font-weight: 600; min-width: 210px; }
.mr-lot-cell { min-width: 140px; }
.mr-row--muted { opacity: 0.55; }
.mr-qty-input { width: 108px; padding: 5px 8px; border: 1px solid var(--erp-border-strong); border-radius: var(--erp-control-radius); background: var(--erp-surface); color: var(--erp-text); text-align: right; font-variant-numeric: tabular-nums; }
.mr-qty-input:focus { outline: none; border-color: var(--erp-accent); }
.mr-dlg-footer { display: flex; width: 100%; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.mr-dlg-total { color: var(--erp-text-muted); font-size: 13px; }
.mr-dlg-actions { display: flex; align-items: center; gap: 8px; margin-left: auto; }
@media (max-width: 640px) { .mr-dlg-fields { grid-template-columns: minmax(0, 1fr); } }
</style>

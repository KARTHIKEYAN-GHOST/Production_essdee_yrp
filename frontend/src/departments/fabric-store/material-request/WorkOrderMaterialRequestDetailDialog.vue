<template>
	<Dialog
		:visible="visible"
		modal
		class="erp-dialog--lg mr-detail-dialog"
		:dismissable-mask="false"
		@update:visible="emit('update:visible', $event)"
	>
		<template #header>
			<div class="mr-detail-header">
				<div class="mr-detail-header__title">
					<strong>{{ workspace?.record?.name || requestName || "Material Request" }}</strong>
					<DocumentStatusBadge v-if="workspace?.record" :docstatus="workspace.record.docstatus" />
				</div>
				<Button
					v-if="workspace?.record?.name"
					icon="pi pi-external-link"
					text
					rounded
					severity="secondary"
					size="small"
					aria-label="Open full Material Request"
					title="Open full Material Request"
					@click="openFullPage"
				/>
			</div>
		</template>

		<div v-if="loading" class="mr-detail-loading">Loading Material Request…</div>
		<div v-else-if="workspace?.record" class="mr-detail">
			<Message v-if="error" severity="error" :closable="false">{{ error }}</Message>

			<div class="mr-detail-meta">
				<div><span>Date</span><strong>{{ formatDisplayDate(workspace.record.posting_date) }}</strong></div>
				<div v-if="workspace.record.against"><span>{{ againstLabel(workspace.record.against) }}</span><strong>{{ workspace.record.against_id }}</strong></div>
				<div v-if="workspace.record.lot"><span>Lot</span><strong>{{ workspace.record.lot }}</strong></div>
				<div v-if="workspace.record.process_name"><span>Process</span><strong>{{ workspace.record.process_name }}</strong></div>
				<div v-if="workspace.record.supplier_name"><span>Supplier</span><strong>{{ workspace.record.supplier_name }}</strong></div>
				<div><span>Total Requested</span><strong>{{ formatQty(totalRequested) }}</strong></div>
				<div v-if="isSubmitted"><span>Total Delivered</span><strong>{{ formatQty(workspace.record.total_delivered_qty) }}</strong></div>
				<div v-if="isSubmitted"><span>Remaining</span><strong>{{ formatQty(workspace.record.remaining_qty) }}</strong></div>
			</div>

			<p v-if="workspace.record.comments" class="mr-detail-comments">{{ workspace.record.comments }}</p>

			<div v-if="canEditDraft" class="mr-detail-section-head">
				<strong>Requested Items</strong>
				<Button label="Add Item" icon="pi pi-plus" size="small" severity="secondary" outlined :disabled="isBusy" @click="addRow" />
			</div>

			<div class="mr-detail-table-wrap">
				<table class="mr-detail-table">
					<thead>
						<tr>
							<th>Item</th>
							<th>Lot</th>
							<th>UOM</th>
							<th class="mr-num">WO Pending</th>
							<th class="mr-num">Requested Qty</th>
							<th v-if="isSubmitted" class="mr-num">Delivered</th>
							<th v-if="isSubmitted" class="mr-num">Remaining</th>
							<th v-if="canEditDraft" class="mr-col-check" />
						</tr>
					</thead>
					<tbody>
						<tr v-for="(row, idx) in editableRows" :key="row.ref_docname || `row-${idx}`">
							<td class="mr-item-cell">
								<LinkField
									v-if="canEditDraft"
									v-model="row.item_variant"
									doctype="Item"
									label=""
									placeholder="Select Item…"
									:allow-variants="true"
									:allow-create="false"
									:disabled="isBusy"
									@update:model-value="onRowItemChange(row)"
								/>
								<span v-else>{{ row.item_variant }}</span>
							</td>
							<td class="mr-lot-cell">
								<LinkField
									v-if="canEditDraft"
									v-model="row.lot"
									doctype="SD YRP Lot"
									label=""
									placeholder="Lot…"
									:allow-create="false"
									:disabled="isBusy"
								/>
								<span v-else>{{ row.lot || "—" }}</span>
							</td>
							<td>{{ row.uom || "—" }}</td>
							<td class="mr-num">{{ formatQty(row.pending_qty) }}</td>
							<td class="mr-num">
								<input
									v-if="canEditDraft"
									type="text"
									inputmode="decimal"
									class="mr-qty-input"
									:value="rowQtyText(row)"
									:disabled="isBusy"
									@input="applyRowQtyInput(row, $event.target.value)"
									@blur="commitRowQtyInput(row)"
									@keydown.enter.prevent="commitRowQtyInput(row)"
								/>
								<strong v-else>{{ formatQty(row.requested_qty) }}</strong>
							</td>
							<td v-if="isSubmitted" class="mr-num">{{ formatQty(row.delivered_qty) }}</td>
							<td v-if="isSubmitted" class="mr-num"><strong>{{ formatQty(row.remaining_qty) }}</strong></td>
							<td v-if="canEditDraft" class="mr-col-check">
								<Button icon="pi pi-trash" text rounded severity="danger" size="small" :disabled="isBusy" aria-label="Remove item" @click="removeRow(idx)" />
							</td>
						</tr>
					</tbody>
				</table>
			</div>

			<div v-if="workspace.delivery_challans?.length" class="mr-detail-dcs">
				<h4>Delivery Challans ({{ workspace.delivery_challans.length }})</h4>
				<div class="mr-detail-dc-chips">
					<button
						v-for="dc in workspace.delivery_challans"
						:key="dc.name"
						type="button"
						class="mr-dc-chip"
						:class="{ 'mr-dc-chip--cancelled': Number(dc.docstatus) === 2 }"
						@click="emit('open-dc', dc.name)"
					>
						<strong>{{ dc.name }}</strong>
						<span>{{ formatQty(dc.total_delivered_qty) }}</span>
					</button>
				</div>
			</div>

			<div v-if="workspace.stock_entries?.length" class="mr-detail-dcs">
				<h4>Stock Entries ({{ workspace.stock_entries.length }})</h4>
				<div class="mr-detail-dc-chips">
					<button
						v-for="se in workspace.stock_entries"
						:key="se.name"
						type="button"
						class="mr-dc-chip"
						:class="{ 'mr-dc-chip--cancelled': Number(se.docstatus) === 2 }"
						@click="emit('open-stock-entry', se)"
					>
						<strong>{{ se.name }}</strong>
						<span>{{ formatQty(se.total_qty) }}</span>
					</button>
				</div>
			</div>
		</div>

		<template #footer>
			<div v-if="workspace?.record" class="mr-detail-footer">
				<div class="mr-detail-footer__left">
					<Button
						v-if="isSubmitted && workspace.permissions?.can_cancel"
						label="Cancel Request"
						icon="pi pi-ban"
						severity="danger"
						text
						:loading="busy === 'cancel'"
						:disabled="isBusy"
						@click="requestCancel"
					/>
				</div>
				<div class="mr-detail-footer__right">
					<Button label="Close" severity="secondary" text :disabled="isBusy" @click="emit('update:visible', false)" />
					<Button
						v-if="canEditDraft && dirty"
						label="Save"
						icon="pi pi-save"
						severity="secondary"
						outlined
						:loading="busy === 'save'"
						:disabled="isBusy"
						@click="saveDraft"
					/>
					<Button
						v-if="isDraft && workspace.permissions?.can_submit"
						label="Submit"
						icon="pi pi-check"
						:loading="busy === 'submit'"
						:disabled="isBusy"
						@click="submit"
					/>
					<Button
						v-if="isSubmitted && workspace.permissions?.can_create_stock_entry"
						label="Create Stock Entry"
						icon="pi pi-box"
						severity="secondary"
						outlined
						:disabled="isBusy"
						@click="createStockEntry"
					/>
					<Button
						v-if="isSubmitted && workspace.permissions?.can_create_dc"
						label="Create DC"
						icon="pi pi-truck"
						:disabled="isBusy"
						@click="createDc"
					/>
				</div>
			</div>
		</template>
	</Dialog>

	<DocumentConfirmationDialog
		v-model:visible="cancelConfirmVisible"
		title="Cancel Material Request?"
		:message="cancelMessage"
		confirm-label="Cancel Request"
		severity="danger"
		:busy="busy === 'cancel'"
		@confirm="cancelRequest"
	/>
</template>

<script setup>
import Button from "primevue/button"
import Dialog from "primevue/dialog"
import Message from "primevue/message"
import { useToast } from "primevue/usetoast"
import { computed, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"

import {
	cancelMaterialRequest,
	getMaterialRequestWorkspace,
	saveMaterialRequest,
	submitMaterialRequest,
} from "../../../api/materialRequest.js"
import LinkField from "../../../components/common/LinkField.vue"
import DocumentConfirmationDialog from "../../../components/documents/DocumentConfirmationDialog.vue"
import DocumentStatusBadge from "../../../components/documents/DocumentStatusBadge.vue"
import { formatDisplayDate } from "../../../utils/dateFormat.js"
import {
	againstLabel,
	applyRowQtyInput,
	cancelBlockedMessage,
	commitRowQtyInput,
	formatQty,
	materialRequestFullPath,
	normalizeEditableItems,
	rowQtyText,
	selectedPayloadItems,
} from "./materialRequestViews.js"

const props = defineProps({
	visible: { type: Boolean, default: false },
	requestName: { type: String, default: "" },
})
const emit = defineEmits(["update:visible", "changed", "create-dc", "open-dc", "create-stock-entry", "open-stock-entry"])
const route = useRoute()
const router = useRouter()
const toast = useToast()

const loading = ref(false)
const busy = ref("")
const error = ref("")
const workspace = ref(null)
const editableRows = ref([])
const originalSignature = ref("")
const cancelConfirmVisible = ref(false)

const isBusy = computed(() => Boolean(busy.value))
const isDraft = computed(() => Number(workspace.value?.record?.docstatus) === 0)
const isSubmitted = computed(() => Number(workspace.value?.record?.docstatus) === 1)
const canEditDraft = computed(() => isDraft.value && Boolean(workspace.value?.permissions?.can_write))
const currentSignature = computed(() => JSON.stringify(editableRows.value.map((row) => [row.ref_docname || "", row.item_variant || "", row.lot || "", Number(row.requested_qty) || 0])))
const dirty = computed(() => currentSignature.value !== originalSignature.value)
const totalRequested = computed(() => editableRows.value.reduce((sum, row) => sum + (Number(row.requested_qty) || 0), 0))
const cancelMessage = computed(() => `Cancel ${workspace.value?.record?.name || ""}?`)

function requestCancel() {
	const blocked = cancelBlockedMessage(
		workspace.value?.record?.name || "",
		workspace.value?.delivery_challans || [],
		workspace.value?.stock_entries || [],
	)
	if (blocked) {
		error.value = blocked
		return
	}
	error.value = ""
	cancelConfirmVisible.value = true
}

watch(() => [props.visible, props.requestName], ([open, name]) => {
	if (open && name) load(name)
})

async function load(name) {
	loading.value = true
	error.value = ""
	busy.value = ""
	try {
		const data = await getMaterialRequestWorkspace(name)
		applyWorkspace(data)
	} catch (reason) {
		error.value = reason?.message || "Unable to load Material Request."
	} finally {
		loading.value = false
	}
}

function applyWorkspace(data) {
	workspace.value = data
	editableRows.value = normalizeEditableItems(data.items || [])
	originalSignature.value = currentSignature.value
}

function addRow() {
	editableRows.value.push({
		selected: true,
		ref_docname: "",
		item_variant: "",
		lot: workspace.value?.record?.lot || "",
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
	editableRows.value.splice(index, 1)
}

function onRowItemChange(row) {
	row.ref_docname = ""
	row.uom = ""
	row.pending_qty = 0
}

async function saveDraft() {
	const items = selectedPayloadItems(editableRows.value)
	if (!items.length) {
		error.value = "Enter a Requested Qty greater than zero for at least one item."
		return false
	}
	busy.value = "save"
	error.value = ""
	try {
		const saved = await saveMaterialRequest(
			{
				posting_date: workspace.value.record.posting_date,
				comments: workspace.value.record.comments,
				items,
			},
			{
				name: workspace.value.record.name,
				expectedModified: workspace.value.record.modified,
			},
		)
		applyWorkspace(saved)
		toast.add({ severity: "success", summary: "Saved", life: 2000 })
		emit("changed", saved)
		return true
	} catch (reason) {
		error.value = reason?.message || "Unable to save changes."
		return false
	} finally {
		busy.value = ""
	}
}

async function submit() {
	if (canEditDraft.value && dirty.value) {
		const ok = await saveDraft()
		if (!ok) return
	}
	busy.value = "submit"
	error.value = ""
	try {
		const submitted = await submitMaterialRequest(workspace.value.record.name, workspace.value.record.modified)
		applyWorkspace(submitted)
		toast.add({ severity: "success", summary: `Submitted ${submitted.record.name}`, life: 2500 })
		emit("changed", submitted)
	} catch (reason) {
		error.value = reason?.message || "Unable to submit Material Request."
	} finally {
		busy.value = ""
	}
}

async function cancelRequest() {
	busy.value = "cancel"
	error.value = ""
	try {
		const cancelled = await cancelMaterialRequest(workspace.value.record.name, workspace.value.record.modified)
		cancelConfirmVisible.value = false
		applyWorkspace(cancelled)
		toast.add({ severity: "success", summary: `Cancelled ${cancelled.record.name}`, life: 2500 })
		emit("changed", cancelled)
	} catch (reason) {
		cancelConfirmVisible.value = false
		error.value = reason?.message || "Unable to cancel Material Request."
	} finally {
		busy.value = ""
	}
}

function createDc() {
	emit("create-dc", workspace.value.record)
	emit("update:visible", false)
}

function createStockEntry() {
	emit("create-stock-entry", workspace.value.record)
	emit("update:visible", false)
}

function openFullPage() {
	const name = workspace.value?.record?.name
	if (!name) return
	emit("update:visible", false)
	router.push(materialRequestFullPath(name, route.path))
}
</script>

<style scoped>
.mr-detail-header { display: flex; width: 100%; align-items: center; justify-content: space-between; gap: 10px; padding-right: 6px; }
.mr-detail-header__title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.mr-detail { display: grid; gap: 14px; }
.mr-detail-loading { padding: 24px; color: var(--erp-text-muted); text-align: center; }
.mr-detail-meta { display: flex; flex-wrap: wrap; gap: 10px 22px; padding: 10px 12px; border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); background: var(--erp-surface-soft); font-size: 13px; }
.mr-detail-meta > div { display: grid; gap: 2px; }
.mr-detail-meta span { color: var(--erp-text-muted); font-size: 11px; font-weight: 650; text-transform: uppercase; letter-spacing: .03em; }
.mr-detail-comments { margin: 0; color: var(--erp-text-muted); font-size: 13px; }
.mr-detail-section-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.mr-detail-table-wrap { max-height: 320px; overflow: auto; border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); }
.mr-detail-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.mr-detail-table th, .mr-detail-table td { padding: 8px 10px; border-bottom: 1px solid var(--erp-border); text-align: left; vertical-align: middle; }
.mr-detail-table th { position: sticky; top: 0; z-index: 1; background: var(--erp-surface-soft); color: var(--erp-text-muted); font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; }
.mr-col-check { width: 38px; text-align: center !important; }
.mr-num { text-align: right !important; font-variant-numeric: tabular-nums; white-space: nowrap; }
.mr-item-cell { font-weight: 600; min-width: 210px; }
.mr-lot-cell { min-width: 140px; }
.mr-qty-input { width: 108px; padding: 5px 8px; border: 1px solid var(--erp-border-strong); border-radius: var(--erp-control-radius); background: var(--erp-surface); color: var(--erp-text); text-align: right; font-variant-numeric: tabular-nums; }
.mr-qty-input:focus { outline: none; border-color: var(--erp-accent); }
.mr-detail-dcs h4 { margin: 0 0 6px; font-size: 12.5px; color: var(--erp-text-muted); text-transform: uppercase; letter-spacing: .03em; }
.mr-detail-dc-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.mr-dc-chip { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border: 1px solid var(--erp-border-strong); border-radius: var(--erp-pill-radius); background: var(--erp-surface-soft); color: var(--erp-accent-hover); font-size: 12px; cursor: pointer; }
.mr-dc-chip:hover { border-color: var(--erp-accent); }
.mr-dc-chip--cancelled { text-decoration: line-through; opacity: 0.6; }
.mr-detail-footer { display: flex; width: 100%; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.mr-detail-footer__left, .mr-detail-footer__right { display: flex; align-items: center; gap: 8px; }
.mr-fulfilled { display: inline-flex; align-items: center; padding: 4px 10px; border-radius: var(--erp-pill-radius); background: var(--erp-success-soft, #e7f6ec); color: var(--erp-success, #166534); font-size: 12px; font-weight: 650; }
</style>

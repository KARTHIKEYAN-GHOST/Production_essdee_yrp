<template>
	<Dialog :visible="visible" modal :dismissable-mask="false" header="Create Material Receipt" class="fabric-action-dialog erp-dialog--lg work-order-material-receipt-dialog" @update:visible="close">
		<div class="work-order-material-receipt">
			<template v-if="created">
				<Message severity="success" :closable="false">Material Receipt and Delivery Challan are submitted.</Message>
				<dl class="work-order-material-receipt__created">
					<div><dt>Material Receipt</dt><dd><DocumentLink doctype="YRP Stock Entry" :name="created.stock_entry" /></dd></div>
					<div><dt>Delivery Challan</dt><dd><DocumentLink doctype="YRP Delivery Challan" :name="created.delivery_challan" /></dd></div>
				</dl>
			</template>
			<template v-else>
				<Message severity="secondary" :closable="false">Receives these rows at <strong>{{ context.supplier }}</strong> ({{ context.warehouse }}), then submits a Delivery Challan for them from and to the same location. Delete rows you are not receiving; only Quantity and Rate can be changed.</Message>
				<Message v-if="error" severity="error" :closable="false">{{ error }}</Message>
				<Skeleton v-if="loading" height="160px" />
				<p v-else-if="!rows.length" class="work-order-material-receipt__empty">No rows left. Close and open the dialog again to start over.</p>
				<div v-else class="work-order-material-receipt__wrap" role="region" tabindex="0" aria-label="Material Receipt rows">
					<table class="erp-data-table">
						<thead><tr><th>Item</th><th class="erp-number">Pending</th><th class="erp-number">Quantity</th><th class="erp-number">Rate</th><th aria-label="Delete"></th></tr></thead>
						<tbody>
							<tr v-for="row in rows" :key="row.deliverable">
								<td><strong>{{ row.item_variant }}</strong><small v-if="row.lot || row.received_type">{{ [row.lot, row.received_type].filter(Boolean).join(" · ") }}</small></td>
								<td class="erp-number">{{ quantity(row.pending_quantity) }} <small>{{ row.uom }}</small></td>
								<td class="work-order-material-receipt__input"><InputNumber v-model="row.qty" :aria-label="`Quantity for ${row.item_variant}`" :min="0" :max-fraction-digits="3" :disabled="busy" fluid /></td>
								<td class="work-order-material-receipt__input"><InputNumber v-model="row.rate" :aria-label="`Rate for ${row.item_variant}`" :min="0" :max-fraction-digits="2" :disabled="busy" fluid /></td>
								<td class="work-order-material-receipt__delete"><Button icon="pi pi-trash" severity="danger" text rounded :aria-label="`Delete ${row.item_variant}`" :disabled="busy" @click="remove(row)" /></td>
							</tr>
						</tbody>
					</table>
				</div>
			</template>
		</div>
		<template #footer>
			<template v-if="created"><Button label="Close" @click="close(false)" /></template>
			<template v-else>
				<Button label="Cancel" severity="secondary" text :disabled="busy" @click="close(false)" />
				<Button label="Submit" icon="pi pi-check" :loading="busy" :disabled="loading || !rows.length" @click="submit" />
			</template>
		</template>
	</Dialog>
</template>

<script setup>
import Button from "primevue/button"
import Dialog from "primevue/dialog"
import InputNumber from "primevue/inputnumber"
import Message from "primevue/message"
import Skeleton from "primevue/skeleton"
import { ref, watch } from "vue"

import { executeWorkOrderCommand } from "../../api/fabricStore.js"
import DocumentLink from "../../components/common/DocumentLink.vue"
import { materialReceiptPayload, validateMaterialReceiptRows } from "./workOrderMaterialReceipt.js"

const props = defineProps({
	visible: { type: Boolean, default: false },
	workOrder: { type: Object, default: () => ({}) },
})
const emit = defineEmits(["update:visible", "changed"])

const rows = ref([])
const context = ref({})
const created = ref(null)
const loading = ref(false)
const busy = ref(false)
const error = ref("")

watch(() => props.visible, (visible) => { if (visible) load() })

async function load() {
	rows.value = []
	context.value = {}
	created.value = null
	error.value = ""
	loading.value = true
	try {
		const result = await executeWorkOrderCommand(props.workOrder.name, "get_material_receipt_rows") || {}
		context.value = result
		rows.value = (result.rows || []).map((row) => ({ ...row }))
	}
	catch (failure) { error.value = failure?.message || "Unable to load the deliverables." }
	finally { loading.value = false }
}

function remove(row) { rows.value = rows.value.filter((candidate) => candidate !== row) }

async function submit() {
	error.value = validateMaterialReceiptRows(rows.value)
	if (error.value) return
	busy.value = true
	try {
		const result = await executeWorkOrderCommand(props.workOrder.name, "create_material_receipt", { rows: materialReceiptPayload(rows.value) }, props.workOrder.modified)
		created.value = result?.material_receipt || null
		emit("changed", result)
	}
	catch (failure) { error.value = failure?.message || "Unable to create the Material Receipt." }
	finally { busy.value = false }
}

function close(visible) { if (!busy.value) emit("update:visible", Boolean(visible)) }

function quantity(value) { return Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 3 }) }
</script>

<style scoped>
.work-order-material-receipt { display: grid; gap: var(--erp-space-3); }
.work-order-material-receipt__empty { margin: 0; color: var(--erp-text-muted); font-size: var(--erp-font-size-caption); }
.work-order-material-receipt__wrap { max-width: 100%; max-height: 50vh; overflow: auto; border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); }
.work-order-material-receipt__wrap:focus-visible { outline: 2px solid var(--erp-accent-dark); outline-offset: -2px; }
.work-order-material-receipt table { width: 100%; min-width: 640px; }
.work-order-material-receipt td small { display: block; color: var(--erp-text-muted); font-size: var(--erp-font-size-min); }
.work-order-material-receipt td.erp-number small { display: inline; }
.work-order-material-receipt__input { width: 150px; }
.work-order-material-receipt__input :deep(.p-inputnumber-input) { height: 32px; padding: 5px 8px; text-align: right; }
.work-order-material-receipt__delete { width: 48px; text-align: center; }
.work-order-material-receipt__created { display: grid; gap: 8px; margin: 0; }
.work-order-material-receipt__created div { display: flex; gap: 12px; }
.work-order-material-receipt__created dt { min-width: 140px; color: var(--erp-text-muted); }
.work-order-material-receipt__created dd { margin: 0; font-weight: 600; }
</style>

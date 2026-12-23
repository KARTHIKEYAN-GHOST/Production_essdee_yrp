<template>
	<DepartmentPage title="Material Request" :back-to="materialRequestRoutes.listPath" :back-label="materialRequestRoutes.department" :show-title="false" flat full-width inline-navigation>
		<WorkspaceLoadError v-if="loadError" :message="loadError" :loading="loading" @retry="load" />
		<div v-else-if="loading" class="mr-loading erp-empty-state">Loading Material Request…</div>
		<div v-else class="mr-page">
			<header class="mr-header">
				<div class="mr-identity">
					<InlinePageNavigation title-target="mr-title" />
					<h1 id="mr-title" class="erp-doc-title">{{ title }}</h1>
					<DocumentNameCopy v-if="record.name" class="erp-doc-id" :name="record.name" />
					<DocumentStatusBadge v-if="record.name" :docstatus="record.docstatus" />
					<span v-if="dirty && editable" class="mr-unsaved">Not Saved</span>
				</div>
				<div class="mr-header-actions">
					<DocumentActionStrip :actions="actions" :doctype="DOCTYPE" :docname="record.name || ''" />
				</div>
			</header>

			<Message v-if="pageError" severity="error" :closable="false">{{ pageError }}</Message>

			<section class="mr-card">
				<div class="mr-fields">
					<DateField v-model="values.posting_date" label="Date *" :disabled="!editable || busy" />
					<div class="mr-field">
						<label class="erp-field-label" for="mr-against">Against</label>
						<Select
							id="mr-against"
							v-model="values.against"
							:options="AGAINST_OPTIONS"
							option-label="label"
							option-value="value"
							:disabled="Boolean(record.name) || busy"
							@update:model-value="onAgainstChange"
						/>
					</div>
					<LinkField
						v-if="values.against"
						:key="values.against"
						v-model="values.against_id"
						:doctype="values.against"
						:label="`${againstLabel(values.against)} *`"
						:placeholder="`Search ${againstLabel(values.against)}…`"
						:filters="againstFilters"
						:allow-create="false"
						:disabled="Boolean(record.name) || busy"
						@select="onAgainstIdSelected"
					/>
					<div class="mr-field">
						<label class="erp-field-label" for="mr-comments">Comments</label>
						<InputText id="mr-comments" v-model="values.comments" placeholder="Optional note…" :disabled="!editable || busy" />
					</div>
				</div>

				<div v-if="contextChips.length" class="mr-context">
					<div v-for="chip in contextChips" :key="chip.label" class="mr-context__item">
						<span>{{ chip.label }}</span>
						<DocumentLink v-if="chip.doctype && chip.value" :doctype="chip.doctype" :name="chip.value" :label="chip.display || chip.value" />
						<strong v-else>{{ chip.display || chip.value }}</strong>
					</div>
				</div>
			</section>

			<section class="mr-card">
				<header class="mr-section-head">
					<div>
						<h2>Requested Items</h2>
						<p v-if="values.items.length">
							{{ selectedCount }} of {{ values.items.length }} {{ values.items.length === 1 ? "item" : "items" }} selected · Total Requested: <strong>{{ formatQty(totalRequested) }}</strong>
							<template v-if="isSubmitted && isWorkOrder"> · Delivered: <strong>{{ formatQty(totalDelivered) }}</strong> · Remaining: <strong>{{ formatQty(totalRemaining) }}</strong></template>
						</p>
						<p v-else>{{ isWorkOrder ? "Select a Work Order to load its deliverable items." : "Add one or more items with requested quantities." }}</p>
					</div>
					<div class="mr-section-actions">
						<Button v-if="editable && isWorkOrder && values.against_id" label="Reload WO Items" icon="pi pi-refresh" size="small" severity="secondary" outlined :disabled="busy || loadingSource" @click="loadAgainstDefaults(values.against, values.against_id)" />
						<Button v-if="editable" label="Add Item" icon="pi pi-plus" size="small" severity="secondary" outlined :disabled="busy" @click="addManualRow" />
					</div>
				</header>

				<div v-if="loadingSource" class="mr-empty">Loading deliverables…</div>
				<div v-else-if="!values.items.length" class="mr-empty">No items added yet.</div>
				<div v-else class="mr-table-wrap">
					<table class="mr-table">
						<thead>
							<tr>
								<th v-if="editable && isWorkOrder" class="mr-col-check">
									<Checkbox :model-value="allSelected" binary :disabled="busy" @update:model-value="toggleAll" />
								</th>
								<th>Item</th>
								<th>Lot</th>
								<th>UOM</th>
								<th v-if="isWorkOrder" class="mr-num">WO Pending</th>
								<th v-if="!record.name && isWorkOrder" class="mr-num">Prev. Requested</th>
								<th class="mr-num">Requested Qty</th>
								<th v-if="isSubmitted && isWorkOrder" class="mr-num">Delivered</th>
								<th v-if="isSubmitted && isWorkOrder" class="mr-num">Remaining</th>
								<th v-if="editable" class="mr-col-check" />
							</tr>
						</thead>
						<tbody>
							<tr v-for="(row, idx) in values.items" :key="row.ref_docname || `row-${idx}`" :class="{ 'mr-row--muted': editable && isWorkOrder && !row.selected }">
								<td v-if="editable && isWorkOrder" class="mr-col-check">
									<Checkbox v-model="row.selected" binary :disabled="busy" />
								</td>
								<td class="mr-item-cell">
									<LinkField
										v-if="editable"
										v-model="row.item_variant"
										doctype="Item"
										label=""
										placeholder="Select Item…"
										:allow-variants="true"
										:allow-create="false"
										:disabled="busy"
										@update:model-value="onRowItemChange(row)"
									/>
									<span v-else>{{ row.item_variant }}</span>
								</td>
								<td class="mr-lot-cell">
									<LinkField
										v-if="editable"
										v-model="row.lot"
										doctype="SD YRP Lot"
										label=""
										placeholder="Lot…"
										:allow-create="false"
										:disabled="busy"
									/>
									<span v-else>{{ row.lot || "—" }}</span>
								</td>
								<td>{{ row.uom || "—" }}</td>
								<td v-if="isWorkOrder" class="mr-num">{{ formatQty(row.pending_qty) }}</td>
								<td v-if="!record.name && isWorkOrder" class="mr-num">{{ formatQty(row.already_requested_qty) }}</td>
								<td class="mr-num">
									<input
										v-if="editable"
										type="text"
										inputmode="decimal"
										class="mr-qty-input"
										:value="rowQtyText(row)"
										:disabled="busy"
										@input="applyRowQtyInput(row, $event.target.value)"
										@blur="commitRowQtyInput(row)"
										@keydown.enter.prevent="commitRowQtyInput(row)"
									/>
									<strong v-else>{{ formatQty(row.requested_qty) }}</strong>
								</td>
								<td v-if="isSubmitted && isWorkOrder" class="mr-num">{{ formatQty(row.delivered_qty) }}</td>
								<td v-if="isSubmitted && isWorkOrder" class="mr-num"><strong>{{ formatQty(row.remaining_qty) }}</strong></td>
								<td v-if="editable" class="mr-col-check">
									<Button icon="pi pi-trash" text rounded severity="danger" size="small" :disabled="busy" aria-label="Remove item" @click="removeManualRow(idx)" />
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</section>

			<section v-if="record.name && isWorkOrder && (isSubmitted || deliveryChallans.length)" class="mr-card">
				<header class="mr-section-head">
					<div>
						<h2>Delivery Challans ({{ deliveryChallans.length }})</h2>
						<p>Create Delivery Challans against this Material Request while it is submitted.</p>
					</div>
					<Button v-if="permissions.can_create_dc" label="Create DC" icon="pi pi-truck" size="small" :disabled="busy" @click="openCreateDc" />
				</header>

				<div v-if="!deliveryChallans.length" class="mr-empty">No Delivery Challans created yet for this Material Request.</div>
				<div v-else class="mr-table-wrap">
					<table class="mr-table">
						<thead>
							<tr>
								<th>Delivery Challan</th>
								<th>Date</th>
								<th>Status</th>
								<th>From Warehouse</th>
								<th>To Warehouse</th>
								<th class="mr-num">Delivered Qty</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="dc in deliveryChallans" :key="dc.name" class="mr-clickable" @click="openExistingDc(dc.name)">
								<td><strong>{{ dc.name }}</strong></td>
								<td>{{ formatDisplayDate(dc.posting_date) }}</td>
								<td><DocumentStatusBadge :docstatus="dc.docstatus" /></td>
								<td>{{ dc.from_warehouse || "—" }}</td>
								<td>{{ dc.to_warehouse || "—" }}</td>
								<td class="mr-num"><strong>{{ formatQty(dc.total_delivered_qty) }}</strong></td>
							</tr>
						</tbody>
					</table>
				</div>
			</section>

			<section v-if="record.name && isWorkOrder && (isSubmitted || stockEntries.length)" class="mr-card">
				<header class="mr-section-head">
					<div>
						<h2>Stock Entries ({{ stockEntries.length }})</h2>
						<p>Create Stock Entries against this Material Request while it is submitted.</p>
					</div>
					<Button v-if="permissions.can_create_stock_entry" label="Create Stock Entry" icon="pi pi-box" size="small" :disabled="busy" @click="openCreateStockEntry" />
				</header>

				<div v-if="!stockEntries.length" class="mr-empty">No Stock Entries created yet for this Material Request.</div>
				<div v-else class="mr-table-wrap">
					<table class="mr-table">
						<thead>
							<tr>
								<th>Stock Entry</th>
								<th>Purpose</th>
								<th>Date</th>
								<th>Status</th>
								<th>From Warehouse</th>
								<th>To Warehouse</th>
								<th class="mr-num">Qty</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="se in stockEntries" :key="se.name" class="mr-clickable" @click="openExistingStockEntry(se)">
								<td><strong>{{ se.name }}</strong></td>
								<td>{{ se.purpose || "—" }}</td>
								<td>{{ formatDisplayDate(se.posting_date) }}</td>
								<td><DocumentStatusBadge :docstatus="se.docstatus" /></td>
								<td>{{ se.from_warehouse || "—" }}</td>
								<td>{{ se.to_warehouse || "—" }}</td>
								<td class="mr-num"><strong>{{ formatQty(se.total_qty) }}</strong></td>
							</tr>
						</tbody>
					</table>
				</div>
			</section>
		</div>

		<RelatedDocumentWorkspaceDialog
			v-model:visible="dcDialogVisible"
			doctype="YRP Delivery Challan"
			:name="dcDialogName"
			:source-context="dcSourceContext"
			@changed="reload"
		/>
		<StockDocumentDialog
			v-model:visible="seDialogVisible"
			operation="stock_entry"
			doctype="YRP Stock Entry"
			:name="seDialogName"
			:docstatus="seDialogDocstatus"
			:expected-modified="seDialogModified"
			:source-context="seSourceContext"
			@changed="reload"
		/>
		<DocumentConfirmationDialog
			:visible="Boolean(confirmation)"
			:title="confirmation?.title || 'Confirm action'"
			:message="confirmation?.message || ''"
			:confirm-label="confirmation?.label || 'Continue'"
			:busy="busy"
			:severity="confirmation?.severity || 'danger'"
			@update:visible="!$event && (confirmation = null)"
			@confirm="confirmAction"
		/>
		<DocumentErrorDialog :message="operationError" :retry-label="isStale ? 'Reload' : ''" @dismiss="operationError = ''" @retry="reload" />
		<DocumentConfirmationDialog
			:visible="leaveVisible"
			title="Discard unsaved changes?"
			message="Your unsaved changes will be lost."
			confirm-label="Discard Changes"
			cancel-label="Keep Editing"
			severity="danger"
			@update:visible="leaveVisibility"
			@confirm="discardAndLeave"
		/>
	</DepartmentPage>
</template>

<script setup>
import Button from "primevue/button"
import Checkbox from "primevue/checkbox"
import InputText from "primevue/inputtext"
import Message from "primevue/message"
import Select from "primevue/select"
import { useToast } from "primevue/usetoast"
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue"
import { onBeforeRouteLeave, useRoute, useRouter } from "vue-router"

import {
	amendMaterialRequest,
	cancelMaterialRequest,
	deleteMaterialRequest,
	getMaterialRequestDefaults,
	getMaterialRequestWorkspace,
	saveMaterialRequest,
	submitMaterialRequest,
} from "../../../api/materialRequest.js"
import DepartmentPage from "../../../components/DepartmentPage.vue"
import DateField from "../../../components/common/DateField.vue"
import DocumentLink from "../../../components/common/DocumentLink.vue"
import DocumentNameCopy from "../../../components/common/DocumentNameCopy.vue"
import LinkField from "../../../components/common/LinkField.vue"
import WorkspaceLoadError from "../../../components/common/WorkspaceLoadError.vue"
import DocumentActionStrip from "../../../components/documents/DocumentActionStrip.vue"
import DocumentConfirmationDialog from "../../../components/documents/DocumentConfirmationDialog.vue"
import DocumentErrorDialog from "../../../components/documents/DocumentErrorDialog.vue"
import DocumentStatusBadge from "../../../components/documents/DocumentStatusBadge.vue"
import InlinePageNavigation from "../../../components/navigation/InlinePageNavigation.vue"
import { formatDisplayDate } from "../../../utils/dateFormat.js"
import RelatedDocumentWorkspaceDialog from "../RelatedDocumentWorkspaceDialog.vue"
import StockDocumentDialog from "../StockDocumentDialog.vue"
import {
	AGAINST_OPTIONS,
	FABRIC_STORE_MATERIAL_REQUEST_ROUTES,
	MATERIAL_REQUEST_DOCTYPE,
	againstLabel,
	applyRowQtyInput,
	cancelBlockedMessage,
	commitRowQtyInput,
	formatQty,
	materialRequestActions,
	normalizeEditableItems,
	rowQtyText,
	selectedPayloadItems,
	valuesSignature,
} from "./materialRequestViews.js"

const props = defineProps({
	requestId: { type: String, default: "" },
	materialRequestRoutes: {
		type: Object,
		default: () => FABRIC_STORE_MATERIAL_REQUEST_ROUTES,
	},
})
const materialRequestRoutes = props.materialRequestRoutes
const DOCTYPE = MATERIAL_REQUEST_DOCTYPE
const route = useRoute()
const router = useRouter()
const toast = useToast()

const loading = ref(true)
const loadingSource = ref(false)
const busy = ref(false)
const loadError = ref("")
const operationError = ref("")
const isStale = ref(false)
const pageError = ref("")
const record = reactive({})
const permissions = ref({})
const deliveryChallans = ref([])
const stockEntries = ref([])
const values = reactive({ posting_date: "", against: "YRP Work Order", against_id: "", comments: "", items: [] })
const baseline = ref("")
const confirmation = ref(null)
const leaveVisible = ref(false)
const dcDialogVisible = ref(false)
const dcDialogName = ref("")
const dcSourceContext = ref({})
const seDialogVisible = ref(false)
const seDialogName = ref("")
const seDialogDocstatus = ref(0)
const seDialogModified = ref("")
const seSourceContext = ref({})
let pendingRoute = null
let isLeaveAllowed = false
let loadSequence = 0

const name = computed(() => props.requestId || String(route.params.requestId || ""))
const title = computed(() => record.name || "New Material Request")
const editable = computed(() => !record.name || (Number(record.docstatus) === 0 && Boolean(permissions.value.can_write)))
const isSubmitted = computed(() => Number(record.docstatus) === 1)
const isWorkOrder = computed(() => values.against === "YRP Work Order")
const dirty = computed(() => valuesSignature(values) !== baseline.value)
const selectedCount = computed(() => values.items.filter((row) => row.selected && row.item_variant && Number(row.requested_qty) > 0).length)
const allSelected = computed(() => values.items.length > 0 && values.items.every((row) => row.selected))
const totalRequested = computed(() => values.items.reduce((sum, row) => sum + (editable.value && isWorkOrder.value && !row.selected ? 0 : Number(row.requested_qty) || 0), 0))
const totalDelivered = computed(() => values.items.reduce((sum, row) => sum + (Number(row.delivered_qty) || 0), 0))
const totalRemaining = computed(() => values.items.reduce((sum, row) => sum + (Number(row.remaining_qty) || 0), 0))
const againstFilters = computed(() => {
	if (values.against === "YRP Work Order") return { docstatus: ["!=", 2], open_status: ["!=", "Close"] }
	if (values.against === "SD YRP Lot") return { status: "Open" }
	return {}
})

const contextChips = computed(() => {
	const items = []
	if (record.against && record.against_id) items.push({ label: againstLabel(record.against), value: record.against_id, doctype: record.against })
	if (record.lot && record.against !== "SD YRP Lot") items.push({ label: "Lot", value: record.lot, doctype: "SD YRP Lot" })
	if (record.item) items.push({ label: "Item", value: record.item, doctype: "Item" })
	if (record.process_name) items.push({ label: "Process", value: record.process_name })
	if (record.supplier || record.supplier_name) items.push({ label: "Supplier", value: record.supplier, display: record.supplier_name || record.supplier, doctype: record.supplier ? "Supplier" : "" })
	return items
})

const actions = computed(() => materialRequestActions(
	{ record, permissions: permissions.value },
	{
		dirty: dirty.value,
		busy: busy.value,
		save,
		submit: () => {
			confirmation.value = {
				action: "submit",
				title: "Submit Material Request?",
				message: `Submit ${record.name}?`,
				label: "Submit",
				severity: "primary",
			}
		},
		createDc: openCreateDc,
		createStockEntry: openCreateStockEntry,
		amend: () => {
			confirmation.value = {
				action: "amend",
				title: "Amend Material Request?",
				message: `Create a new draft amendment from ${record.name}?`,
				label: "Create Amendment",
				severity: "primary",
			}
		},
		remove: () => {
			confirmation.value = {
				action: "delete",
				title: "Delete Material Request",
				message: `Delete draft ${record.name}? This cannot be undone.`,
				label: "Delete",
				severity: "danger",
			}
		},
		cancel: () => {
			const blocked = cancelBlockedMessage(record.name, deliveryChallans.value, stockEntries.value)
			if (blocked) {
				isStale.value = false
				operationError.value = blocked
				return
			}
			confirmation.value = {
				action: "cancel",
				title: "Cancel Material Request",
				message: `Cancel ${record.name}?`,
				label: "Cancel Request",
				severity: "danger",
			}
		},
	},
))

watch(name, (current) => {
	if (!current || current !== record.name) load()
}, { immediate: true })

onMounted(() => window.addEventListener("beforeunload", beforeUnload))
onBeforeUnmount(() => window.removeEventListener("beforeunload", beforeUnload))
onBeforeRouteLeave((to) => {
	if (isLeaveAllowed || !dirty.value || !editable.value) return true
	pendingRoute = to
	leaveVisible.value = true
	return false
})

async function load() {
	const sequence = ++loadSequence
	loading.value = true
	loadError.value = ""
	pageError.value = ""
	try {
		if (name.value) {
			const workspace = await getMaterialRequestWorkspace(name.value)
			if (sequence === loadSequence) applyWorkspace(workspace)
		} else {
			const queryAgainst = String(route.query.against || (route.query.work_order ? "YRP Work Order" : "YRP Work Order"))
			const queryAgainstId = String(route.query.against_id || route.query.work_order || "")
			const defaults = await getMaterialRequestDefaults({ against: queryAgainst, againstId: queryAgainstId })
			if (sequence !== loadSequence) return
			Object.assign(record, {
				name: "",
				docstatus: 0,
				modified: "",
				against: defaults.record?.against ?? queryAgainst,
				against_id: defaults.record?.against_id || "",
				lot: defaults.record?.lot || "",
				item: defaults.record?.item || "",
				process_name: defaults.record?.process_name || "",
				supplier: defaults.record?.supplier || "",
				supplier_name: defaults.record?.supplier_name || "",
				submitted_dc_count: 0,
				submitted_stock_entry_count: 0,
				is_fulfilled: false,
			})
			permissions.value = defaults.permissions || {}
			deliveryChallans.value = []
			stockEntries.value = []
			values.posting_date = defaults.posting_date || ""
			values.against = record.against
			values.against_id = record.against_id
			values.comments = ""
			values.items = normalizeEditableItems(defaults.items || [])
			baseline.value = valuesSignature(values)
		}
	} catch (reason) {
		if (sequence === loadSequence) loadError.value = reason?.message || "Unable to load Material Request."
	} finally {
		if (sequence === loadSequence) loading.value = false
	}
}

function applyWorkspace(workspace) {
	Object.assign(record, workspace.record || {})
	permissions.value = workspace.permissions || {}
	deliveryChallans.value = workspace.delivery_challans || []
	stockEntries.value = workspace.stock_entries || []
	values.posting_date = workspace.record?.posting_date || ""
	values.against = workspace.record?.against || ""
	values.against_id = workspace.record?.against_id || ""
	values.comments = workspace.record?.comments || ""
	values.items = normalizeEditableItems(workspace.items || [])
	baseline.value = valuesSignature(values)
}

function reload() {
	operationError.value = ""
	isStale.value = false
	load()
}

function showError(reason) {
	isStale.value = reason?.exc_type === "TimestampMismatchError" || /changed after you opened|Reload the record/.test(reason?.message || "")
	operationError.value = reason?.message || "Action could not be completed."
}

function onAgainstChange(nextAgainst) {
	values.against = nextAgainst || ""
	values.against_id = ""
	Object.assign(record, { against: values.against, against_id: "", lot: "", item: "", process_name: "", supplier: "", supplier_name: "" })
	values.items = []
	if (!values.against) addManualRow()
}

function onAgainstIdSelected(selection) {
	const id = typeof selection === "string" ? selection : selection?.name || ""
	if (id) loadAgainstDefaults(values.against, id)
}

async function loadAgainstDefaults(against, againstId) {
	if (!against || !againstId) return
	loadingSource.value = true
	pageError.value = ""
	try {
		const defaults = await getMaterialRequestDefaults({ against, againstId })
		Object.assign(record, {
			against: defaults.record?.against || against,
			against_id: defaults.record?.against_id || againstId,
			lot: defaults.record?.lot || "",
			item: defaults.record?.item || "",
			process_name: defaults.record?.process_name || "",
			supplier: defaults.record?.supplier || "",
			supplier_name: defaults.record?.supplier_name || "",
		})
		values.against = record.against
		values.against_id = record.against_id
		values.items = normalizeEditableItems(defaults.items || [])
		if (!isWorkOrder.value && !values.items.length) addManualRow()
	} catch (reason) {
		pageError.value = reason?.message || "Unable to load source details."
	} finally {
		loadingSource.value = false
	}
}

function addManualRow() {
	values.items.push({
		selected: true,
		ref_docname: "",
		item_variant: "",
		lot: record.lot || "",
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

function removeManualRow(index) {
	values.items.splice(index, 1)
}

function onRowItemChange(row) {
	row.ref_docname = ""
	row.uom = ""
	row.pending_qty = 0
}

function toggleAll(checked) {
	for (const row of values.items) {
		row.selected = Boolean(checked)
		if (checked && Number(row.requested_qty) <= 0 && Number(row.pending_qty) > 0) {
			delete row._qtyText
			row.requested_qty = Number(row.pending_qty)
		}
	}
}

async function save() {
	if (values.against && !values.against_id) {
		pageError.value = `Select a ${againstLabel(values.against)}.`
		return
	}
	const payloadItems = selectedPayloadItems(values.items)
	if (!payloadItems.length) {
		pageError.value = "Enter a Requested Qty greater than zero for at least one item."
		return
	}
	busy.value = true
	pageError.value = ""
	try {
		const saved = await saveMaterialRequest(
			{
				posting_date: values.posting_date,
				against: values.against,
				against_id: values.against_id,
				comments: values.comments,
				items: payloadItems,
			},
			{
				name: record.name || "",
				expectedModified: record.modified || "",
			},
		)
		applyWorkspace(saved)
		if (route.name === materialRequestRoutes.new) {
			await router.replace({
				name: materialRequestRoutes.view,
				params: { requestId: saved.record.name },
			})
		}
		toast.add({ severity: "success", summary: "Saved", life: 2500 })
	} catch (reason) {
		showError(reason)
	} finally {
		busy.value = false
	}
}

async function confirmAction() {
	if (!confirmation.value || busy.value) return
	const action = confirmation.value.action
	busy.value = true
	try {
		if (action === "submit") {
			applyWorkspace(await submitMaterialRequest(record.name, record.modified))
			toast.add({ severity: "success", summary: "Submitted", life: 2500 })
		} else if (action === "cancel") {
			applyWorkspace(await cancelMaterialRequest(record.name, record.modified))
			toast.add({ severity: "success", summary: "Cancelled", life: 2500 })
		} else if (action === "amend") {
			const amended = await amendMaterialRequest(record.name, record.modified)
			applyWorkspace(amended)
			await router.replace({
				name: materialRequestRoutes.view,
				params: { requestId: amended.record.name },
			})
			toast.add({ severity: "success", summary: `Created amendment ${amended.record.name}`, life: 2500 })
		} else if (action === "delete") {
			await deleteMaterialRequest(record.name, record.modified)
			confirmation.value = null
			isLeaveAllowed = true
			await router.push(materialRequestRoutes.listPath)
			return
		}
		confirmation.value = null
	} catch (reason) {
		confirmation.value = null
		showError(reason)
	} finally {
		busy.value = false
	}
}

function openCreateDc() {
	dcDialogName.value = ""
	dcSourceContext.value = {
		work_order: record.against_id,
		material_request: record.name,
	}
	dcDialogVisible.value = true
}

function openExistingDc(dcName) {
	dcDialogName.value = dcName
	dcSourceContext.value = {}
	dcDialogVisible.value = true
}

function openCreateStockEntry() {
	seDialogName.value = ""
	seDialogDocstatus.value = 0
	seDialogModified.value = ""
	seSourceContext.value = { material_request: record.name }
	seDialogVisible.value = true
}

function openExistingStockEntry(se) {
	seDialogName.value = se?.name || ""
	seDialogDocstatus.value = Number(se?.docstatus ?? 1)
	seDialogModified.value = se?.modified || ""
	seSourceContext.value = {}
	seDialogVisible.value = true
}

function beforeUnload(event) {
	if (!dirty.value || !editable.value) return
	event.preventDefault()
	event.returnValue = ""
}

function leaveVisibility(visible) {
	if (!visible) {
		leaveVisible.value = false
		pendingRoute = null
	}
}

async function discardAndLeave() {
	const to = pendingRoute
	leaveVisible.value = false
	pendingRoute = null
	baseline.value = valuesSignature(values)
	if (to) await router.push(to)
}
</script>

<style scoped>
.mr-page { width: 100%; min-width: 0; padding-bottom: var(--erp-space-3); }
.mr-header { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; margin-bottom: var(--erp-space-3); }
.mr-identity, .mr-header-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; }
.mr-identity h1 { margin: 0; }
.mr-unsaved { padding: 2px var(--erp-space-2); border-radius: var(--erp-control-radius); background: var(--erp-attention-soft); color: var(--erp-attention); font-size: var(--erp-font-size-caption); font-weight: 600; }
.mr-card { border: 1px solid var(--erp-border); border-radius: var(--erp-panel-radius); background: var(--erp-surface); padding: 18px; margin-bottom: var(--erp-space-3); }
.mr-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; align-items: start; }
.mr-field { display: grid; gap: 6px; }
.mr-context { display: flex; flex-wrap: wrap; gap: 10px 20px; margin-top: 14px; padding-top: 14px; border-top: 1px solid var(--erp-border); }
.mr-context__item { display: grid; gap: 2px; font-size: 13px; }
.mr-context__item span { color: var(--erp-text-muted); font-size: 11px; font-weight: 650; letter-spacing: .03em; text-transform: uppercase; }
.mr-section-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.mr-section-head h2 { margin: 0; font-size: 15px; }
.mr-section-head p { margin: 2px 0 0; color: var(--erp-text-muted); font-size: 12.5px; }
.mr-section-actions { display: flex; align-items: center; gap: 8px; }
.mr-table-wrap { width: 100%; overflow-x: auto; }
.mr-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.mr-table th, .mr-table td { padding: 9px 10px; border-bottom: 1px solid var(--erp-border); text-align: left; vertical-align: middle; }
.mr-table th { color: var(--erp-text-muted); font-size: 11px; font-weight: 700; letter-spacing: .04em; text-transform: uppercase; background: var(--erp-surface-soft); }
.mr-col-check { width: 38px; text-align: center !important; }
.mr-num { text-align: right !important; font-variant-numeric: tabular-nums; white-space: nowrap; }
.mr-item-cell { font-weight: 600; min-width: 220px; }
.mr-lot-cell { min-width: 150px; }
.mr-row--muted { opacity: 0.55; }
.mr-qty-input { width: 110px; padding: 5px 8px; border: 1px solid var(--erp-border-strong); border-radius: var(--erp-control-radius); background: var(--erp-surface); color: var(--erp-text); text-align: right; font-variant-numeric: tabular-nums; }
.mr-qty-input:focus { outline: none; border-color: var(--erp-accent); }
.mr-clickable { cursor: pointer; }
.mr-clickable:hover td { background: var(--erp-surface-soft); }
.mr-empty, .mr-loading { padding: 24px; color: var(--erp-text-muted); text-align: center; }
.mr-fulfilled { display: inline-flex; align-items: center; padding: 4px 10px; border-radius: var(--erp-pill-radius); background: var(--erp-success-soft, #e7f6ec); color: var(--erp-success, #166534); font-size: 12px; font-weight: 650; }
</style>

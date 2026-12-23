<template>
	<DepartmentPage title="Work Order" :back-to="backTo" :back-label="backLabel" :show-title="false" flat full-width inline-navigation>
		<section class="fabric-work-order-frame">
			<FabricDocumentWorkspace doctype="YRP Work Order" title="Work Order" :workspace="workspace" :loading="loading" :error="error || actionError" :acting="acting" :show-lifecycle-actions="false" @reload="loadWorkspace(true)" :live-reload="refreshWorkspace" @action="runWorkspaceAction">
				<template #header="{ record, headingId }">
					<div class="work-order-page__identity">
						<div class="work-order-page__title-row">
							<div class="work-order-page__title">
								<div class="work-order-page__meta">
									<span>Work order · <DocumentNameCopy :name="record.name" /></span>
									<span class="work-order-page__date"><span>WO date</span><strong>{{ woDate }}</strong></span>
								</div>
								<h1 :id="headingId" :aria-label="[record.lot, record.item || 'Work Order'].filter(Boolean).join(' · ')">
									<span v-if="record.lot" class="work-order-page__lot"><DocumentLink doctype="SD YRP Lot" :name="record.lot" :label="record.lot" /></span>
									<span v-if="record.lot && record.item" class="work-order-page__title-separator" aria-hidden="true">·</span>
									<span><DocumentLink doctype="Item" :name="record.item" :label="record.item || 'Work Order'" /></span>
								</h1>
							</div>
							<DocumentStatusBadge :docstatus="record.docstatus" :label="record.status || statusLabel(record.docstatus)" />
						</div>
					</div>
				</template>

				<template #header-actions>
					<DocumentActionStrip :actions="workOrderActions" doctype="YRP Work Order" :docname="workspace.record?.name || ''" />
				</template>

				<template #matrix>
					<Tabs v-model:value="activeTab" class="work-order-tabs erp-tabs">
						<TabList class="work-order-tablist">
							<Tab value="overview">Overview</Tab>
							<Tab v-if="deliverables.length" value="deliverables">Deliverables {{ deliverableCount }}</Tab>
							<Tab v-if="receivables.length" value="receivables">Receivables {{ receivableCount }}</Tab>
							<Tab v-if="corrections.length" value="corrections">Corrections {{ corrections.length }}</Tab>
							<Tab v-if="showSummary" value="summary">Summary</Tab>
							<Tab v-if="showMaterialRequests" value="material-requests">Material Request{{ materialRequests.length ? ` ${materialRequests.length}` : "" }}</Tab>
						</TabList>
						<TabPanels class="work-order-panels">
							<TabPanel value="overview"><WorkOrderOverview :details="visibleFields" /></TabPanel>
							<TabPanel v-if="deliverables.length" value="deliverables"><WorkOrderDetails :deliverables="deliverables" :process-cost-view-route-name="processCostViewRouteName" matrices-only /></TabPanel>
							<TabPanel v-if="receivables.length" value="receivables"><WorkOrderDetails :receivables="receivables" :process-cost-view-route-name="processCostViewRouteName" matrices-only /></TabPanel>
							<TabPanel v-if="corrections.length" value="corrections">
								<section v-for="correction in corrections" :key="correction.name" class="work-order-correction-block">
									<header><DocumentLink doctype="YRP Work Order Correction" :name="correction.name" :label="correction.name" /><span>{{ formatDisplayDate(correction.correction_date) }}</span><DocumentStatusBadge :docstatus="1" :label="correction.status" /><small v-if="correction.reason">{{ correction.reason }}</small></header>
									<WorkOrderDetails :deliverables="correction.deliverables" :receivables="correction.receivables" :process-cost-view-route-name="processCostViewRouteName" matrices-only />
								</section>
							</TabPanel>
							<TabPanel v-if="showSummary" value="summary"><WorkOrderSummary :summary="workspace.summary || {}" :process-cost-view-route-name="processCostViewRouteName" /></TabPanel>
							<TabPanel v-if="showMaterialRequests" value="material-requests">
								<WorkOrderMaterialRequests
									:rows="materialRequests"
									:can-create="Boolean(capabilities.create_material_request)"
									:can-create-dc="Boolean(capabilities.create_delivery_challan)"
									:can-create-stock-entry="Boolean(capabilities.create_stock_entry_from_mr)"
									@create="mrCreateVisible = true"
									@open="openMaterialRequestDetail"
									@create-dc="createDcFromMaterialRequest"
									@open-dc="openRelated('YRP Delivery Challan', $event)"
									@create-stock-entry="createStockEntryFromMaterialRequest"
									@open-stock-entry="openStockEntryFromMaterialRequest"
								/>
							</TabPanel>
						</TabPanels>
					</Tabs>
				</template>

				<template #rail>
					<QualityWorkOrderInspections v-if="quality && workspace.record?.name" :work-order="workspace.record.name" @can-create="canCreateQualityInspection = $event" />
					<div v-if="railTotals.length" class="work-order-page__totals"><div v-for="total in railTotals" :key="total.fieldname" class="work-order-page__total"><span>{{ total.label }}</span><strong>{{ formatNumber(total.value) }}</strong></div></div>
					<WorkOrderActivityRail ref="activityRail" :work-order="workspace.record?.name || ''" :delivery-challans="deliveryChallans" :goods-received-notes="goodsReceivedNotes" :permissions="relatedPermissions" @create="createRelated" @open="openRelatedRow" />
				</template>

			</FabricDocumentWorkspace>
		</section>

		<WorkOrderActionPanel v-model:visible="actionVisible" :mode="actionMode" :work-order="workspace.record || {}" :editor="actionEditor" @changed="actionChanged" />
		<WorkOrderCorrectionDialog v-model:visible="correctionVisible" :work-order="workspace.record || {}" @changed="actionChanged" />
		<WorkOrderRecalculateDialog v-model:visible="recalculateVisible" :work-order="workspace.record || {}" @changed="actionChanged" />
		<WorkOrderSecondaryQtyDialog v-model:visible="secondaryQtyVisible" :work-order="workspace.record || {}" @changed="actionChanged" />
		<WorkOrderMaterialReceiptDialog v-model:visible="materialReceiptVisible" :work-order="workspace.record || {}" @changed="actionChanged" />
		<WorkOrderMaterialRequestDialog v-model:visible="mrCreateVisible" :work-order="workspace.record || {}" @created="onMaterialRequestCreated" />
		<WorkOrderMaterialRequestDetailDialog v-model:visible="mrDetailVisible" :request-name="selectedMrName" @changed="refreshWorkspace" @create-dc="createDcFromMaterialRequest" @open-dc="openRelated('YRP Delivery Challan', $event)" @create-stock-entry="createStockEntryFromMaterialRequest" @open-stock-entry="openStockEntryFromMaterialRequest" />
		<StockDocumentDialog v-model:visible="mrStockEntryVisible" operation="stock_entry" doctype="YRP Stock Entry" :name="mrStockEntryName" :docstatus="mrStockEntryDocstatus" :expected-modified="mrStockEntryModified" :source-context="mrStockEntrySourceContext" @changed="onMrStockEntryChanged" />
		<RelatedDocumentWorkspaceDialog v-model:visible="relatedVisible" :doctype="relatedDoctype" :name="relatedName" :source-context="relatedSourceContext" @changed="relatedChanged" @closed="relatedClosed" />
		<DocumentConfirmationDialog v-model:visible="lifecycleConfirmVisible" :title="lifecycleConfirmTitle" :message="lifecycleConfirmMessage" :confirm-label="lifecycleConfirmLabel" :busy="Boolean(acting)" @confirm="confirmLifecycleAction" />
		<WorkOrderDuplicateDialog ref="duplicateDialog" />
		<FabricStockOperationDialog v-model:visible="materialIssueVisible" operation="stock_entry" :source-context="materialIssueContext" @changed="materialIssueChanged" />
		<Dialog v-model:visible="grnSourceVisible" modal header="Create Goods Received Note" class="fabric-action-dialog erp-dialog--md" :dismissable-mask="false">
			<div class="work-order-grn-source">
				<Message severity="secondary" :closable="false">{{ grnRequiresDeliveryChallan ? "This rework Work Order requires a submitted Delivery Challan." : "Choose the Delivery Challan being received, or continue without one when this receipt is not tied to a dispatch." }}</Message>
				<LinkField v-model="grnDeliveryChallan" :label="grnRequiresDeliveryChallan ? 'Delivery Challan *' : 'Delivery Challan'" doctype="YRP Delivery Challan" :filters="{ work_order: workspace.record?.name, docstatus: 1 }" :show-open-button="false" show-clear />
			</div>
			<template #footer><Button label="Cancel" severity="secondary" text @click="grnSourceVisible = false" /><Button label="Continue to GRN" icon="pi pi-arrow-right" :disabled="grnRequiresDeliveryChallan && !grnDeliveryChallan" @click="openGoodsReceivedNote" /></template>
		</Dialog>
	</DepartmentPage>
</template>

<script setup>
import DocumentLink from "../components/common/DocumentLink.vue"
import DocumentNameCopy from "../components/common/DocumentNameCopy.vue"
import Button from "primevue/button"
import Dialog from "primevue/dialog"
import Message from "primevue/message"
import Tab from "primevue/tab"
import TabList from "primevue/tablist"
import TabPanel from "primevue/tabpanel"
import TabPanels from "primevue/tabpanels"
import Tabs from "primevue/tabs"
import { computed, nextTick, onScopeDispose, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"

import { executeWorkOrderCommand, getWorkOrderEditor, getWorkOrderWorkspace } from "../api/fabricStore.js"
import { coalesceRefetch } from "../composables/live/useBackgroundData.js"
import { useRefetchOnReturn } from "../composables/live/useRefetchOnReturn.js"
import { useRelatedDocumentsRealtime } from "../composables/useRelatedDocumentsRealtime.js"
import DepartmentPage from "../components/DepartmentPage.vue"
import LinkField from "../components/common/LinkField.vue"
import DocumentActionStrip from "../components/documents/DocumentActionStrip.vue"
import DocumentConfirmationDialog from "../components/documents/DocumentConfirmationDialog.vue"
import DocumentStatusBadge from "../components/documents/DocumentStatusBadge.vue"
import { preserveListNavigationState } from "../router/listDocumentNavigation.js"
import { formatDisplayDate } from "../utils/dateFormat.js"
import { hasDocumentDisplayValue } from "../utils/documentValues.js"
import FabricDocumentWorkspace from "./fabric-store/FabricDocumentWorkspace.vue"
import FabricStockOperationDialog from "./fabric-store/FabricStockOperationDialog.vue"
import StockDocumentDialog from "./fabric-store/StockDocumentDialog.vue"
import RelatedDocumentWorkspaceDialog from "./fabric-store/RelatedDocumentWorkspaceDialog.vue"
import WorkOrderActionPanel from "./fabric-store/WorkOrderActionPanel.vue"
import WorkOrderActivityRail from "./fabric-store/WorkOrderActivityRail.vue"
import WorkOrderCorrectionDialog from "./fabric-store/WorkOrderCorrectionDialog.vue"
import WorkOrderRecalculateDialog from "./fabric-store/WorkOrderRecalculateDialog.vue"
import WorkOrderSecondaryQtyDialog from "./fabric-store/WorkOrderSecondaryQtyDialog.vue"
import WorkOrderMaterialReceiptDialog from "./fabric-store/WorkOrderMaterialReceiptDialog.vue"
import WorkOrderMaterialRequestDetailDialog from "./fabric-store/material-request/WorkOrderMaterialRequestDetailDialog.vue"
import WorkOrderMaterialRequestDialog from "./fabric-store/material-request/WorkOrderMaterialRequestDialog.vue"
import WorkOrderMaterialRequests from "./fabric-store/material-request/WorkOrderMaterialRequests.vue"
import WorkOrderDetails from "./fabric-store/WorkOrderDetails.vue"
import WorkOrderDuplicateDialog from "./fabric-store/WorkOrderDuplicateDialog.vue"
import WorkOrderOverview from "./fabric-store/WorkOrderOverview.vue"
import WorkOrderSummary from "./fabric-store/WorkOrderSummary.vue"
import QualityWorkOrderInspections from "./quality/components/QualityWorkOrderInspections.vue"

const props = defineProps({
	backTo: { type: String, default: "/fabric-store/work-orders" },
	backLabel: { type: String, default: "Work Orders" },
	viewRouteName: { type: String, default: "fabric-work-order" },
	newRouteName: { type: String, default: "fabric-work-order-new" },
	editRouteName: { type: String, default: "fabric-work-order-edit" },
	processCostViewRouteName: { type: String, default: "" },
	showEditorActions: { type: Boolean, default: true },
	quality: { type: Boolean, default: false },
})

const route = useRoute()
const router = useRouter()
const loading = ref(true)
const acting = ref("")
const error = ref("")
const actionError = ref("")
const activeTab = ref("overview")
const workspace = ref({})
const canCreateQualityInspection = ref(false)
const actionVisible = ref(false)
const correctionVisible = ref(false)
const recalculateVisible = ref(false)
const secondaryQtyVisible = ref(false)
const materialReceiptVisible = ref(false)
const mrCreateVisible = ref(false)
const mrDetailVisible = ref(false)
const selectedMrName = ref("")
const mrStockEntryVisible = ref(false)
const mrStockEntryName = ref("")
const mrStockEntryDocstatus = ref(0)
const mrStockEntryModified = ref("")
const mrStockEntrySourceContext = ref({})
const actionMode = ref("")
const actionEditor = ref({})
const actionSourceId = ref("")
const relatedVisible = ref(false)
const relatedDoctype = ref("YRP Delivery Challan")
const relatedName = ref("")
const relatedSourceContext = ref({})
const activityRail = ref(null)
const materialIssueVisible = ref(false)
const materialIssueContext = ref({})
const grnSourceVisible = ref(false)
const grnDeliveryChallan = ref("")
const grnRequiresDeliveryChallan = ref(false)
const lifecycleConfirmVisible = ref(false)
const pendingLifecycleCommand = ref("")
const duplicateDialog = ref(null)
let loadSequence = 0
let actionSequence = 0
const headerFieldnames = new Set(["status", "wo_date", "item", "lot"])

const capabilities = computed(() => workspace.value.capabilities || {})
const overviewLabels = { process_name: "Process", supplier: "Job worker", supplier_name: "Job worker" }
const visibleFields = computed(() => {
	const fields = workspace.value.fields?.length ? workspace.value.fields : workspace.value.details || []
	const hasSupplierName = fields.some((field) => field?.fieldname === "supplier_name" && hasDocumentDisplayValue(field.value))
	const byFieldname = new Map()
	for (const field of [...fields, ...(workspace.value.dimensions || [])]) {
		if (!field?.fieldname || field.hidden || headerFieldnames.has(field.fieldname) || byFieldname.has(field.fieldname) || !hasDocumentDisplayValue(field.value)) continue
		if (field.fieldname === "supplier" && hasSupplierName) continue
		byFieldname.set(field.fieldname, overviewLabels[field.fieldname] ? { ...field, label: overviewLabels[field.fieldname] } : field)
	}
	return [...byFieldname.values()]
})
const fieldValues = computed(() => new Map(
	[...(workspace.value.fields || workspace.value.details || []), ...(workspace.value.dimensions || [])]
		.filter((field) => field?.fieldname)
		.map((field) => [field.fieldname, field.value]),
))
const railTotals = computed(() => workspace.value.totals || [])
const woDate = computed(() => formatDisplayDate(fieldValues.value.get("wo_date")))
const deliverables = computed(() => workspace.value.matrices?.deliverables || workspace.value.deliverables || [])
const receivables = computed(() => workspace.value.matrices?.receivables || workspace.value.receivables || [])
const deliverableCount = computed(() => itemCount(deliverables.value))
const receivableCount = computed(() => itemCount(receivables.value))
const corrections = computed(() => workspace.value.corrections || [])
const deliveryChallans = computed(() => workspace.value.related?.delivery_challans || workspace.value.delivery_challans || [])
const goodsReceivedNotes = computed(() => workspace.value.related?.goods_received_notes || workspace.value.goods_received_notes || [])
const materialRequests = computed(() => workspace.value.related?.material_requests || [])
const showSummary = computed(() => Boolean(
	Number(workspace.value.record?.docstatus) === 1
	&& !workspace.value.record?.is_rework
	&& (workspace.value.summary?.item_detail?.length || workspace.value.summary?.deliverables?.length),
))
const showMaterialRequests = computed(() => Boolean(
	materialRequests.value.length || capabilities.value.create_material_request,
))
const QUALITY_HIDDEN_ACTIONS = ["create_delivery_challan", "create_goods_received_note"]
const relatedPermissions = computed(() => {
	const permissions = workspace.value.related_permissions || {}
	if (!props.quality) return permissions
	return Object.fromEntries(Object.entries(permissions).map(([key, value]) => [key, { ...value, can_create: false }]))
})
const workOrderActions = computed(() => {
	const busy = Boolean(acting.value)
	const actions = []
	if (props.quality && Number(workspace.value.record?.docstatus) === 1 && canCreateQualityInspection.value) {
		actions.push({ key: "new_quality_inspection", label: "New Quality Inspection", icon: "pi pi-verified", disabled: busy,
			command: () => router.push({ path: "/quality/inspections/new", query: { against_id: workspace.value.record.name } }),
		})
	}
	const add = (key, fallback, icon, command, options = {}) => {
		if (!props.showEditorActions && ["save", "amend"].includes(key)) return
		if (props.quality && QUALITY_HIDDEN_ACTIONS.includes(key)) return
		if (!capabilities.value[key]) return
		actions.push({
			key,
			label: capabilityLabel(key, fallback),
			icon,
			command,
			disabled: busy || Boolean(options.disabled),
			disabledReason: options.disabledReason || "",
			loading: acting.value === key,
			menuOnly: Boolean(options.menuOnly),
			shortcut: options.shortcut,
		})
	}
	add("create_delivery_challan", "Make DC", "pi pi-truck", () => openRelated("YRP Delivery Challan", "", capabilities.value.create_delivery_challan.source_context))
	add("create_goods_received_note", "Make GRN", "pi pi-plus", beginGoodsReceivedNote)
	add("calculate_garment", "Calculate Items", "pi pi-calculator", () => openAction("calculate_garment"))
	add("calculate_fabric", "Calculate Fabric Deliverables", "pi pi-calculator", () => openAction("calculate_fabric"))
	add("create_cutting_plan", "Make Cutting Plan", "pi pi-scissors", openCuttingPlan)
	add("create_work_order_correction", "Create Work Order Correction", "pi pi-file-edit", () => { correctionVisible.value = true })
	add("save", "Edit", "pi pi-pencil", editWorkOrder)
	add("submit", "Submit", "pi pi-check", () => requestLifecycleAction("submit"), { shortcut: "submit" })
	add("cancel", "Cancel Document", "pi pi-ban", () => requestLifecycleAction("cancel"), { menuOnly: true, shortcut: "cancel" })
	add("amend", "Amend", "pi pi-copy", () => requestLifecycleAction("amend"), { menuOnly: true })
	if (props.showEditorActions && workspace.value.permissions?.can_create) actions.push({ key: "duplicate", label: "Duplicate", icon: "pi pi-clone", command: duplicateWorkOrder, disabled: busy, loading: false, menuOnly: true })
	add("create_debit", "Create Debit", "pi pi-wallet", () => openAction("create_debit"), { menuOnly: true })
	add("create_rework", "Create Rework", "pi pi-replay", () => openAction("create_rework"), { menuOnly: true })
	add("calculate_pieces", "Calculate Pieces", "pi pi-calculator", () => openAction("calculate_pieces"), { menuOnly: true })
	add("change_delivery_date", "Change Delivery Date", "pi pi-calendar", () => openAction("change_delivery_date"), { menuOnly: true })
	add("change_item", "Change Item", "pi pi-sync", () => openAction("change_item"), { menuOnly: true })
	add("recalculate_deliverables", "Recalculate Deliverables", "pi pi-refresh", () => { recalculateVisible.value = true }, { menuOnly: true })
	if (deliverables.value.length || receivables.value.length) add("edit_secondary_qty", "Secondary Qty", "pi pi-pencil", () => { secondaryQtyVisible.value = true })
	add("request_close", "Request Close", "pi pi-lock", () => openAction("request_close"), { menuOnly: true })
	add("close", "Close", "pi pi-lock", () => openAction("close"), { menuOnly: true })
	add("approve_close", "Approve Close", "pi pi-check-circle", () => openAction("approve_close"), { menuOnly: true })
	add("reopen", "Reopen", "pi pi-lock-open", () => requestLifecycleAction("reopen"), { menuOnly: true })
	add("create_material_issue", "Material Issue", "pi pi-sign-out", openMaterialIssue, { menuOnly: true })
	add("create_material_receipt", "Create Material Receipt", "pi pi-sign-in", () => { materialReceiptVisible.value = true }, { menuOnly: true })
	add("create_material_request", "Create Material Request", "pi pi-list-check", () => { mrCreateVisible.value = true }, { menuOnly: true })
	add("create_recut", "Create Recut", "pi pi-clone", () => openAction("create_recut"), { menuOnly: true })
	add("create_sewing_plan", "Create Sewing Plan", "pi pi-plus", () => openAction("create_sewing_plan"), { menuOnly: true })
	add("open_sewing_plan", "Open Sewing Plan", "pi pi-arrow-up-right", openSewingPlan, { menuOnly: true })
	const submittedDcExists = deliveryChallans.value.some((row) => Number(row.docstatus) === 1)
	const primaryKey = capabilities.value.submit && deliverables.value.length
		? "submit"
		: capabilities.value.calculate_garment ? "calculate_garment"
			: capabilities.value.calculate_fabric ? "calculate_fabric"
				: capabilities.value.approve_close
		? "approve_close"
		: submittedDcExists && capabilities.value.create_goods_received_note
			? "create_goods_received_note"
			: capabilities.value.create_delivery_challan
				? "create_delivery_challan"
				: capabilities.value.create_goods_received_note ? "create_goods_received_note" : capabilities.value.amend ? "amend" : ""
	const preferredKey = actions.some(({ key }) => key === "new_quality_inspection") ? "new_quality_inspection" : primaryKey
	return actions.map((action) => ({ ...action, primary: action.key === preferredKey }))
})

async function loadWorkspace(refresh = false) {
	const requestedId = String(route.params.workOrderId || "")
	const sequence = ++loadSequence
	actionSequence += 1
	if (!refresh) {
		acting.value = ""
		actionVisible.value = false
		correctionVisible.value = false
		recalculateVisible.value = false
		secondaryQtyVisible.value = false
		materialReceiptVisible.value = false
		mrCreateVisible.value = false
		mrDetailVisible.value = false
		selectedMrName.value = ""
		actionSourceId.value = ""
		relatedVisible.value = false
		relatedName.value = ""
		relatedSourceContext.value = {}
		materialIssueVisible.value = false
		materialIssueContext.value = {}
		grnSourceVisible.value = false
		grnDeliveryChallan.value = ""
		lifecycleConfirmVisible.value = false
		pendingLifecycleCommand.value = ""
	}
	if (!refresh) loading.value = true
	else acting.value = "reload"
	error.value = ""
	if (!refresh) {
		workspace.value = {}
		canCreateQualityInspection.value = false
		actionError.value = ""
	}
	try {
		const data = await getWorkOrderWorkspace(requestedId) || {}
		if (sequence === loadSequence && requestedId === String(route.params.workOrderId || "")) workspace.value = data
	}
	catch (reason) {
		if (sequence === loadSequence) error.value = reason?.message || "Unable to load this Work Order."
	}
	finally {
		if (sequence === loadSequence) { loading.value = false; acting.value = "" }
	}
}
/** Silent refetch: keeps the page, tab and buttons as they are and drops its result if a load or action started meanwhile. */
const refreshWorkspace = coalesceRefetch(async () => {
	const requestedId = String(route.params.workOrderId || "")
	if (!requestedId || loading.value || acting.value) return
	const [loadAtStart, actionAtStart] = [loadSequence, actionSequence]
	const data = await getWorkOrderWorkspace(requestedId) || {}
	if (!isDisposed && loadAtStart === loadSequence && actionAtStart === actionSequence && !acting.value && requestedId === String(route.params.workOrderId || "")) workspace.value = data
})
let isDisposed = false
onScopeDispose(() => { isDisposed = true; refreshWorkspace.cancel() })
useRelatedDocumentsRealtime(() => {
	const name = workspace.value.record?.name
	return name ? [
		{ doctype: "YRP Delivery Challan", filters: { work_order: name } },
		{ doctype: "YRP Goods Received Note", filters: { against: "YRP Work Order", against_id: name } },
		{ doctype: "SD YRP Material Request", filters: { against: "YRP Work Order", against_id: name } },
	] : []
}, {
	knownNames: () => [...deliveryChallans.value, ...goodsReceivedNotes.value, ...materialRequests.value].map((row) => row.name),
	onChange: refreshWorkspace,
})
useRefetchOnReturn(refreshWorkspace)
function capabilityLabel(name, fallback) { return capabilities.value[name]?.label || fallback }
function statusLabel(docstatus) { return Number(docstatus) === 1 ? "Submitted" : Number(docstatus) === 2 ? "Cancelled" : "Draft" }
function formatNumber(value) { return Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 3 }) }
function itemCount(groups) { return groups.reduce((count, group) => count + (group.items?.length || 0), 0) }
function editWorkOrder() { router.push({ name: props.editRouteName, params: { workOrderId: workspace.value.record.name }, state: preserveListNavigationState(workspace.value.record.name, workspace.value.record.modified) }) }
function duplicateWorkOrder() { router.push({ name: props.newRouteName, query: { duplicate_from: workspace.value.record.name } }) }
const lifecycleConfirmTitle = computed(() => pendingLifecycleCommand.value === "submit" ? "Submit Work Order?" : pendingLifecycleCommand.value === "cancel" ? "Cancel Work Order?" : pendingLifecycleCommand.value === "reopen" ? "Reopen Work Order?" : "Amend Work Order?")
const lifecycleConfirmLabel = computed(() => pendingLifecycleCommand.value === "submit" ? "Submit" : pendingLifecycleCommand.value === "cancel" ? "Cancel Work Order" : pendingLifecycleCommand.value === "reopen" ? "Reopen" : "Create Amendment")
const lifecycleConfirmMessage = computed(() => pendingLifecycleCommand.value === "submit" ? `Permanently submit ${workspace.value.record?.name}?` : pendingLifecycleCommand.value === "reopen" ? "Are you sure you want to reopen this Work Order?" : pendingLifecycleCommand.value === "cancel" ? `Cancel ${workspace.value.record?.name}? This keeps the document for audit but stops further processing.` : `Create a new draft amendment from ${workspace.value.record?.name}?`)
async function runWorkspaceAction(action) { if (action === "save") return editWorkOrder(); if (["submit", "cancel", "amend", "reopen"].includes(action)) return requestLifecycleAction(action); return openAction(action) }
function requestLifecycleAction(command) { pendingLifecycleCommand.value = command; lifecycleConfirmVisible.value = true }
async function confirmLifecycleAction() { const command = pendingLifecycleCommand.value; lifecycleConfirmVisible.value = false; pendingLifecycleCommand.value = ""; if (command) await runLifecycleAction(command) }
async function runLifecycleAction(command) {
	const requestedId = String(route.params.workOrderId || "")
	const source = workspace.value.record
	const sequence = ++actionSequence
	acting.value = command; actionError.value = ""
	try {
		const result = await executeWorkOrderCommand(source.name, command, {}, source.modified) || {}
		if (sequence !== actionSequence || requestedId !== String(route.params.workOrderId || "")) return
		const name = result.record?.name || source.name
		workspace.value = result
		if (command === "submit") duplicateDialog.value?.check(name)
		if (name !== requestedId) await router.replace({ name: props.viewRouteName, params: { workOrderId: name }, state: preserveListNavigationState(name) })
	}
	catch (reason) { if (sequence === actionSequence && requestedId === String(route.params.workOrderId || "")) actionError.value = reason?.message || `Unable to ${command} this Work Order.` }
	finally { if (sequence === actionSequence) acting.value = "" }
}
async function openAction(mode) {
	actionError.value = ""
	actionSourceId.value = String(route.params.workOrderId || "")
	if (["calculate_garment", "calculate_fabric"].includes(mode)) {
		const requestedId = actionSourceId.value
		const sequence = ++actionSequence
		acting.value = mode
		try {
			const result = await getWorkOrderEditor(workspace.value.record.name) || {}
			if (sequence !== actionSequence || requestedId !== String(route.params.workOrderId || "")) return
			actionEditor.value = result
		}
		catch (reason) { if (sequence === actionSequence && requestedId === String(route.params.workOrderId || "")) actionError.value = reason?.message || "Unable to load the Work Order calculation."; return }
		finally { if (sequence === actionSequence) acting.value = "" }
	} else actionEditor.value = {}
	if (actionSourceId.value !== String(route.params.workOrderId || "")) return
	actionMode.value = mode; actionVisible.value = true
}
async function actionChanged(result) {
	if (actionSourceId.value && actionSourceId.value !== String(route.params.workOrderId || "")) return
	if (!result?.record) return refreshWorkspace()
	const resultName = result.record.name
	workspace.value = result
	if (resultName && resultName !== route.params.workOrderId) await router.replace({ name: props.viewRouteName, params: { workOrderId: resultName }, state: preserveListNavigationState(resultName) })
}
function openRelated(doctype, name = "", sourceContext = {}) { relatedDoctype.value = doctype; relatedName.value = name; relatedSourceContext.value = { ...(sourceContext || {}) }; relatedVisible.value = true }
function createRelated(type) {
	if (type === "goods_received_note") return beginGoodsReceivedNote()
	const capability = capabilities.value.create_delivery_challan
	openRelated("YRP Delivery Challan", "", capability?.source_context || { work_order: workspace.value.record.name })
}
function openRelatedRow({ type, row }) { openRelated(type === "delivery_challan" ? "YRP Delivery Challan" : "YRP Goods Received Note", row.name) }
async function relatedChanged() { await refreshWorkspace() }
function relatedClosed() {
	relatedVisible.value = false
	nextTick(() => activityRail.value?.reopenExpanded?.())
}
function openCuttingPlan() { router.push({ name: "cutting-plan-new", query: capabilities.value.create_cutting_plan?.source_context || {} }) }
function openMaterialIssue() { materialIssueContext.value = { ...(capabilities.value.create_material_issue?.source_context || {}) }; materialIssueVisible.value = true }
async function materialIssueChanged() { materialIssueVisible.value = false; await refreshWorkspace() }
function beginGoodsReceivedNote() {
	const capability = capabilities.value.create_goods_received_note || {}
	const submitted = deliveryChallans.value.filter((row) => Number(row.docstatus) === 1)
	grnRequiresDeliveryChallan.value = Boolean(capability.requires_delivery_challan || workspace.value.record?.is_rework)
	grnDeliveryChallan.value = submitted.length === 1 ? submitted[0].name : ""
	grnSourceVisible.value = true
}
function openGoodsReceivedNote() {
	if (grnRequiresDeliveryChallan.value && !grnDeliveryChallan.value) return
	const source = { ...(capabilities.value.create_goods_received_note?.source_context || { work_order: workspace.value.record.name }) }
	if (grnDeliveryChallan.value) source.delivery_challan = grnDeliveryChallan.value
	grnSourceVisible.value = false
	openRelated("YRP Goods Received Note", "", source)
}
function openSewingPlan() {
	const capability = capabilities.value.open_sewing_plan || {}
	if (capability.name) router.push({ path: "/sewing/plans", query: { ...(capability.source_context || {}), tab: "data-entry" } })
}
function openMaterialRequestDetail(row) {
	selectedMrName.value = row?.name || ""
	if (selectedMrName.value) mrDetailVisible.value = true
}
function createDcFromMaterialRequest(mr) {
	if (!mr?.name || Number(mr.docstatus) !== 1) return
	const source = {
		...(capabilities.value.create_delivery_challan?.source_context || { work_order: workspace.value.record.name }),
		material_request: mr.name,
	}
	openRelated("YRP Delivery Challan", "", source)
}
function createStockEntryFromMaterialRequest(mr) {
	if (!mr?.name || Number(mr.docstatus) !== 1) return
	mrStockEntryName.value = ""
	mrStockEntryDocstatus.value = 0
	mrStockEntryModified.value = ""
	mrStockEntrySourceContext.value = { material_request: mr.name }
	mrStockEntryVisible.value = true
}
function openStockEntryFromMaterialRequest(se) {
	const name = typeof se === "string" ? se : se?.name
	if (!name) return
	mrStockEntryName.value = name
	mrStockEntryDocstatus.value = typeof se === "string" ? 1 : Number(se?.docstatus ?? 1)
	mrStockEntryModified.value = typeof se === "string" ? "" : se?.modified || ""
	mrStockEntrySourceContext.value = {}
	mrStockEntryVisible.value = true
}
async function onMrStockEntryChanged() {
	await refreshWorkspace()
}
async function onMaterialRequestCreated() {
	activeTab.value = "material-requests"
	await refreshWorkspace()
}

watch(() => [route.params.workOrderId, props.quality], () => loadWorkspace(false), { immediate: true })
</script>

<style scoped>
.fabric-work-order-frame { width: 100%; min-width: 0; margin: 0 0 var(--erp-space-3); }
.work-order-page__identity { display: grid; width: 100%; min-width: 0; padding-block: 5px; }
.work-order-page__title-row { display: flex; min-width: 0; align-items: center; gap: 12px; }
.work-order-page__title { display: grid; min-width: 0; gap: 3px; }
.work-order-page__meta { display: flex; min-width: 0; align-items: center; gap: 12px; color: var(--erp-text-muted); font-size: var(--erp-font-size-min); font-weight: 720; letter-spacing: .035em; text-transform: uppercase; }
.work-order-page__date { display: inline-flex; align-items: center; gap: 5px; padding-left: 12px; border-left: 1px solid var(--erp-border); }
.work-order-page__date strong { color: var(--erp-text); font-weight: 780; font-variant-numeric: tabular-nums; }
.work-order-page__identity h1 { display: flex; max-width: min(1080px, 73vw); min-width: 0; align-items: baseline; gap: 7px; margin: 0; overflow: hidden; color: var(--erp-text); font-size: clamp(19px, 1.45vw, 24px); line-height: 1.12; letter-spacing: -.025em; white-space: nowrap; }
.work-order-page__identity h1 > span:last-child { overflow: hidden; text-overflow: ellipsis; }
.work-order-page__lot { flex: 0 0 auto; color: var(--erp-accent-hover); font-variant-numeric: tabular-nums; }
.work-order-page__title-separator { flex: 0 0 auto; color: var(--erp-text-muted); font-weight: 500; }
.work-order-page__total span { color: var(--erp-text-muted); font-size: var(--erp-font-size-min); font-weight: 750; letter-spacing: .035em; text-transform: uppercase; }
.work-order-tabs { min-width: 0; overflow: clip; border: 1px solid var(--erp-border); border-radius: var(--erp-panel-radius); background: var(--erp-surface); box-shadow: 0 7px 20px rgb(28 61 45 / 4%); }
.work-order-tablist { background: var(--erp-surface); }
.work-order-panels { padding: var(--erp-space-3); background: color-mix(in srgb, var(--erp-bg) 72%, var(--erp-surface)); }
.work-order-panels :deep(.p-tabpanel) { padding: 0; }
.work-order-page__totals { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; }
.work-order-page__total { display: grid; min-height: 66px; align-content: center; gap: 3px; padding: 9px 11px; border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); background: var(--erp-surface); box-shadow: inset 3px 0 0 color-mix(in srgb, var(--erp-accent) 58%, var(--erp-surface)); }
.work-order-page__total strong { color: var(--erp-accent-hover); font-size: 17px; font-weight: 780; }
.work-order-grn-source { display: grid; gap: var(--erp-space-3); }
.work-order-correction-block { display: grid; gap: var(--erp-space-2); }
.work-order-correction-block + .work-order-correction-block { margin-top: var(--erp-space-4); }
.work-order-correction-block > header { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; font-weight: 720; }
.work-order-correction-block > header span, .work-order-correction-block > header small { color: var(--erp-text-muted); }
@media (max-width: 900px) { .work-order-page__totals, :deep(.work-order-activity-rail) { grid-column: 1 / -1; } }
@media (max-width: 640px) { .fabric-work-order-frame { margin-bottom: 0; } .work-order-page__identity { width: 100%; } .work-order-page__meta { flex-wrap: wrap; gap: 2px 10px; } .work-order-page__date { padding-left: 0; border-left: 0; } .work-order-page__identity h1 { max-width: 100%; flex-wrap: wrap; row-gap: 0; white-space: normal; overflow-wrap: anywhere; } .work-order-page__total:nth-child(odd):last-child { grid-column: 1 / -1; } .work-order-page__totals { grid-template-columns: repeat(2, minmax(0, 1fr)); } .work-order-panels { padding: var(--erp-space-2); } }
</style>

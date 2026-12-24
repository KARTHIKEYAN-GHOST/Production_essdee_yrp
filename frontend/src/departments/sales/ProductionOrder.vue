<template>
	<DepartmentPage title="Production Order" :back-to="backTo" :back-label="backLabel" :show-title="false" flat full-width inline-navigation>
		<section class="ppo-page-frame">
			<FabricDocumentWorkspace print-label="Print Format" :show-delete="false" doctype="YRP Production Order" title="Production Order" :workspace="workspace" :loading="loading" :error="error" :acting="acting" :show-lifecycle-actions="false" compact-mobile-rail @reload="load(true)" :live-reload="() => load(true)">
				<template #header="{ record, headingId }">
					<div class="ppo-page__identity">
						<div class="ppo-page__title"><span>Production order · <DocumentNameCopy :name="record.name" /></span><h1 class="erp-doc-title" :id="headingId"><DocumentLink doctype="Item" :name="record.item" :label="record.item || 'Production Order'" /></h1></div>
						<DocumentStatusBadge :docstatus="record.docstatus" :label="record.status_label" />
					</div>
				</template>
				<template #header-actions>
					<CustomPrintButtons v-if="workspace.record?.name" doctype="YRP Production Order" :record="workspace.record" :permissions="workspace.permissions" :disabled="Boolean(acting)" />
					<DocumentActionStrip :actions="actions" doctype="YRP Production Order" :docname="workspace.record?.name || ''" />
				</template>
				<template #fields>
					<Tabs v-model:value="activeTab" class="ppo-tabs erp-tabs">
						<TabList>
							<Tab value="details">Details</Tab>
							<Tab value="transfers">Quantity Transferred <span>{{ workspace.histories?.transfers?.length || 0 }}</span></Tab>
							<Tab v-if="showTimeAndAction && workspace.record?.name && timeAndAction.context.value?.can_read" value="time_and_action">Time and Action</Tab>
							<Tab v-for="lot in linkedLots" :key="lot" :value="lotTabKey(lot)">{{ lot }}</Tab>
						</TabList>
						<TabPanels>
							<TabPanel value="details">
								<div class="ppo-details">
									<ProductionOrderOverview :fields="workspace.fields || []" />
									<ProductionOrderPendingRequest :request="workspace.pending_request" />
									<section v-if="workspace.histories?.comments" class="ppo-comment-log erp-card"><h2>Comment Log</h2><p>{{ formatDatesInText(workspace.histories.comments) }}</p></section>
									<ProductionOrderMatrix :rows="workspace.matrix || []" :ordered="workspace.ordered || []" lot-clickable @open-lot="openLotOcr" />
									<section v-if="dateActivity.length" class="ppo-activity erp-card"><header><span>DATE CHANGES</span><h2>Schedule history</h2></header><div v-for="entry in dateActivity" :key="entry.key"><strong>{{ entry.label }}</strong><span>{{ entry.value }}</span></div></section>
								</div>
							</TabPanel>
							<TabPanel value="transfers"><ProductionOrderTransferHistory :rows="workspace.histories?.transfers || []" :view-route-name="transferViewRouteName" /></TabPanel>
							<TabPanel v-if="showTimeAndAction && workspace.record?.name && timeAndAction.context.value?.can_read" value="time_and_action"><ProductionOrderTimeAndActionTab :update-route-name="timeAndActionUpdateRouteName" :context="timeAndAction.context.value" :loading="timeAndAction.loading.value" :error="timeAndAction.error.value" @create="createTimeAndActionVisible = true" @changed="timeAndAction.load" /></TabPanel>
							<TabPanel v-for="lot in linkedLots" :key="lot" :value="lotTabKey(lot)"><ProductionOrderLotTab v-if="openedLotTabs.has(lot)" :lot="lot" /></TabPanel>
						</TabPanels>
					</Tabs>
				</template>
				<template #rail>
					<div class="ppo-page__metric"><span>Total quantity</span><strong>{{ formatNumber(workspace.record?.total_quantity) }}</strong><small>boxes</small></div>
					<div class="ppo-page__metric"><span>Delivery date</span><strong>{{ formatDate(workspace.record?.delivery_date) }}</strong></div>
					<div class="ppo-page__metric"><span>Lead time</span><strong>{{ workspace.record?.lead_time_given || 0 }} days</strong></div>
					<div v-if="workspace.linked_lots?.length" class="ppo-page__lots"><span>Linked Lots</span><strong v-for="lot in workspace.linked_lots" :key="lot"><DocumentLink doctype="SD YRP Lot" :name="lot" :label="lot" /></strong></div>
					<div v-if="workspace.purchase_orders?.length" class="ppo-page__lots"><span>Purchase Orders</span><button v-for="order in workspace.purchase_orders" :key="order.name" type="button" class="ppo-page__purchase-order" @click="openPurchaseOrder(order.name)">{{ order.supplier_name ? `${order.name} · ${order.supplier_name}` : order.name }}</button></div>
				</template>
			</FabricDocumentWorkspace>
		</section>

		<ProductionOrderActionDialog v-model:visible="actionVisible" :mode="actionMode" :matrix="workspace.matrix || []" :current-status="workspace.record?.status || ''" :current-location="workspace.record?.location || ''" :busy="Boolean(acting)" @submit="submitAction" />
		<ProductionOrderUpdatePriceDialog v-model:visible="priceVisible" :production-order="workspace.record?.name || ''" :busy="Boolean(acting)" :error="error" @submit="submitPrice" />
		<ProductionOrderPurchaseOrderDialog v-model:visible="purchaseOrderVisible" :production-order="workspace.record?.name || ''" :purchase-order="selectedPurchaseOrder" @changed="purchaseOrderChanged" />
		<CreateTimeAndActionDialog v-if="showTimeAndAction && workspace.record?.name" v-model:visible="createTimeAndActionVisible" against="YRP Production Order" :against-id="workspace.record.name" :item="timeAndAction.context.value?.item || ''" :qty="timeAndAction.context.value?.qty || 0" @created="timeAndActionCreated" />
		<ProductionOrderLotOcrDialog v-model:visible="lotOcrVisible" :production-order="workspace.record?.name || ''" :lot="selectedLot" :item="workspace.record?.item || ''" />
		<DocumentConfirmationDialog v-model:visible="confirmVisible" :title="confirmTitle" :message="confirmMessage" :confirm-label="confirmLabel" :busy="Boolean(acting)" @confirm="confirmAction">
			<ProductionOrderPendingRequest v-if="approvalRequest" :request="approvalRequest" />
		</DocumentConfirmationDialog>
	</DepartmentPage>
</template>

<script setup>
import DocumentLink from "../../components/common/DocumentLink.vue"
import DocumentNameCopy from "../../components/common/DocumentNameCopy.vue"
import CustomPrintButtons from "../../components/documents/CustomPrintButtons.vue"
import Tab from "primevue/tab"
import TabList from "primevue/tablist"
import TabPanel from "primevue/tabpanel"
import TabPanels from "primevue/tabpanels"
import Tabs from "primevue/tabs"
import { useToast } from "primevue/usetoast"
import { computed, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"

import { executeProductionOrderCommand, getProductionOrderWorkspace } from "../../api/sales.js"
import DepartmentPage from "../../components/DepartmentPage.vue"
import DocumentActionStrip from "../../components/documents/DocumentActionStrip.vue"
import DocumentConfirmationDialog from "../../components/documents/DocumentConfirmationDialog.vue"
import DocumentStatusBadge from "../../components/documents/DocumentStatusBadge.vue"
import { preserveListNavigationState } from "../../router/listDocumentNavigation.js"
import { formatDatesInText, formatDisplayDate as formatDate } from "../../utils/dateFormat.js"
import { useDuplicateAction } from "../../composables/useDuplicateAction.js"
import FabricDocumentWorkspace from "../fabric-store/FabricDocumentWorkspace.vue"
import ProductionOrderActionDialog from "./ProductionOrderActionDialog.vue"
import ProductionOrderLotOcrDialog from "./ProductionOrderLotOcrDialog.vue"
import ProductionOrderLotTab from "./ProductionOrderLotTab.vue"
import { lotFromTabKey, lotTabKey } from "./productionOrderLotTabs.js"
import ProductionOrderMatrix from "./ProductionOrderMatrix.vue"
import ProductionOrderOverview from "./ProductionOrderOverview.vue"
import ProductionOrderPendingRequest from "./ProductionOrderPendingRequest.vue"
import ProductionOrderPurchaseOrderDialog from "./ProductionOrderPurchaseOrderDialog.vue"
import { productionOrderApprovalRequest } from "./productionOrderPendingRequest.js"
import { productionOrderConfirmation, productionOrderSuccess } from "./productionOrderMessages.js"
import ProductionOrderTransferHistory from "./ProductionOrderTransferHistory.vue"
import ProductionOrderUpdatePriceDialog from "./ProductionOrderUpdatePriceDialog.vue"
import CreateTimeAndActionDialog from "../planning/time-and-action/CreateTimeAndActionDialog.vue"
import ProductionOrderTimeAndActionTab from "../planning/time-and-action/ProductionOrderTimeAndActionTab.vue"
import { createTimeAndActionActions } from "../planning/time-and-action/productionOrderTimeAndAction.js"
import { useProductionOrderTimeAndAction } from "../planning/time-and-action/useProductionOrderTimeAndAction.js"

const props = defineProps({
	backTo: { type: String, default: "/sales/production-orders" },
	backLabel: { type: String, default: "Production Orders" },
	viewRouteName: { type: String, default: "sales-production-order" },
	transferViewRouteName: { type: String, default: "sales-production-order" },
	editRouteName: { type: String, default: "sales-production-order-edit" },
	listRouteName: { type: String, default: "sales-production-orders" },
	newRouteName: { type: String, default: "" },
	showTimeAndAction: { type: Boolean, default: false },
	timeAndActionUpdateRouteName: { type: String, default: undefined },
})

const route = useRoute()
const router = useRouter()
const toast = useToast()
const workspace = ref({})
const loading = ref(true)
const error = ref("")
const acting = ref("")
const activeTab = ref("details")
const actionVisible = ref(false)
const actionMode = ref("")
const priceVisible = ref(false)
const lotOcrVisible = ref(false)
const purchaseOrderVisible = ref(false)
const selectedPurchaseOrder = ref("")
const selectedLot = ref("")
const confirmVisible = ref(false)
const pendingConfirm = ref("")
const createTimeAndActionVisible = ref(false)
const openedLotTabs = ref(new Set())
const linkedLots = computed(() => workspace.value.linked_lots || [])
const timeAndAction = useProductionOrderTimeAndAction(() => workspace.value.record?.name, () => props.showTimeAndAction)
let loadSequence = 0

const dialogModes = new Set(["request_changes", "change_dates", "change_location", "change_status", "update_quantity_ratio", "transfer_quantity", "create_lot", "link_lot"])
const iconMap = { save: "pi pi-pencil", request_ppo_approval: "pi pi-send", submit_ppo: "pi pi-check", approve_ppo: "pi pi-check-circle", request_changes: "pi pi-undo", update_price: "pi pi-indian-rupee", change_dates: "pi pi-calendar", change_location: "pi pi-map-marker", change_status: "pi pi-sync", update_quantity_ratio: "pi pi-sliders-h", approve_quantity_ratio: "pi pi-check", approve_status: "pi pi-check", transfer_quantity: "pi pi-arrow-right-arrow-left", approve_transfer: "pi pi-check", create_lot: "pi pi-plus", link_lot: "pi pi-link", create_purchase_order: "pi pi-shopping-cart", reopen: "pi pi-lock-open", cancel: "pi pi-ban", delete: "pi pi-trash", amend: "pi pi-copy" }
const priority = ["approve_ppo", "submit_ppo", "request_ppo_approval", "approve_quantity_ratio", "approve_status", "approve_transfer", "save", "update_quantity_ratio", "update_price", "change_dates", "change_status", "transfer_quantity", "create_lot", "link_lot", "create_purchase_order", "reopen", "change_location", "request_changes", "cancel", "amend", "delete"]
const duplicateAction = useDuplicateAction({
	canCreate: () => workspace.value.permissions?.can_create,
	newRouteName: () => props.newRouteName || props.editRouteName.replace(/-edit$/, "-new"),
	name: () => workspace.value.record?.name,
	busy: () => Boolean(acting.value),
	router,
})
const actions = computed(() => [...createTimeAndActionActions(timeAndAction.context.value, { busy: acting.value, onCreate: () => { createTimeAndActionVisible.value = true } }), ...priority.flatMap((key) => {
	const capability = workspace.value.capabilities?.[key]
	if (!capability?.allowed) return []
	return [{ key, label: capability.label, icon: iconMap[key], primary: key === priority.find((candidate) => workspace.value.capabilities?.[candidate]?.allowed), menuOnly: ["cancel", "delete", "amend", "reopen", "create_lot", "link_lot"].includes(key), shortcut: key === "cancel" ? "cancel" : undefined, command: () => beginAction(key) }]
}), ...(duplicateAction.value ? [duplicateAction.value] : [])])
const dateActivity = computed(() => (workspace.value.histories?.dates || []).map((row, index) => ({
	key: `date-${index}`,
	label: row.date_field || "Date changed",
	value: `${formatDate(row.previous_date || row.old_date)} → ${formatDate(row.new_date)}${row.reason ? ` · ${row.reason}` : ""}`,
})))
const confirmTitle = computed(() => ({ cancel: "Cancel Production Order?", delete: "Delete Production Order?", amend: "Create an amendment?", approve_ppo: "Approve this PPO?", approve_quantity_ratio: "Approve quantity & ratio?", approve_status: "Approve status change?", approve_transfer: "Approve quantity transfer?", reopen: "Reopen Production Order?", request_ppo_approval: "Send for PPO approval?", submit_ppo: "Submit this Production Order?" }[pendingConfirm.value] || "Confirm action"))
const confirmLabel = computed(() => workspace.value.capabilities?.[pendingConfirm.value]?.label || "Continue")
const confirmMessage = computed(() => productionOrderConfirmation(pendingConfirm.value, workspace.value.record?.name))
const approvalRequest = computed(() => productionOrderApprovalRequest(pendingConfirm.value, workspace.value.pending_request))

async function load(refresh = false) {
	const id = String(route.params.productionOrderId || "")
	const sequence = ++loadSequence
	if (!refresh) { loading.value = true; workspace.value = {} }
	else acting.value = "reload"
	error.value = ""
	try {
		const payload = await getProductionOrderWorkspace(id) || {}
		if (sequence === loadSequence && id === String(route.params.productionOrderId || "")) workspace.value = payload
	} catch (reason) { if (sequence === loadSequence) error.value = reason?.message || "Unable to load this Production Order." }
	finally { if (sequence === loadSequence) { loading.value = false; acting.value = "" } }
}
function openPurchaseOrder(name = "") { selectedPurchaseOrder.value = name; purchaseOrderVisible.value = true }
function purchaseOrderChanged() { load(true) }
function timeAndActionCreated() { timeAndAction.load(); activeTab.value = "time_and_action" }
function openLotOcr(lot) { selectedLot.value = lot; lotOcrVisible.value = true }
function beginAction(command) {
	if (command === "save") return router.push({ name: props.editRouteName, params: { productionOrderId: workspace.value.record.name }, state: preserveListNavigationState(workspace.value.record.name, workspace.value.record.modified) })
	if (command === "update_price") { error.value = ""; priceVisible.value = true; return }
	if (command === "create_purchase_order") return openPurchaseOrder()
	if (dialogModes.has(command)) { actionMode.value = command; actionVisible.value = true; return }
	pendingConfirm.value = command; confirmVisible.value = true
}
async function submitAction(payload) { actionVisible.value = false; await runCommand(actionMode.value, payload) }
async function submitPrice(payload) { if (await runCommand("update_price", payload)) priceVisible.value = false }
async function confirmAction() { const command = pendingConfirm.value; confirmVisible.value = false; pendingConfirm.value = ""; if (command) await runCommand(command) }
async function runCommand(command, payload = {}) {
	const source = workspace.value.record
	const label = workspace.value.capabilities?.[command]?.label
	acting.value = command; error.value = ""
	try {
		const result = await executeProductionOrderCommand(source.name, command, payload, source.modified) || {}
		toast.add({ severity: "success", summary: productionOrderSuccess(command, label, result), life: 3500 })
		if (result.deleted) { await router.replace({ name: props.listRouteName }); return true }
		workspace.value = result
		timeAndAction.load()
		const name = result.record?.name || source.name
		if (name !== route.params.productionOrderId) await router.replace({ name: props.viewRouteName, params: { productionOrderId: name }, state: preserveListNavigationState(name) })
		return true
	} catch (reason) { error.value = reason?.message || `Unable to ${command.replaceAll("_", " ")} this Production Order.`; return false }
	finally { acting.value = "" }
}
function formatNumber(value) { return Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 3 }) }
watch(activeTab, (tab) => {
	const lot = lotFromTabKey(tab)
	if (lot && !openedLotTabs.value.has(lot)) openedLotTabs.value = new Set([...openedLotTabs.value, lot])
})
watch(linkedLots, (lots) => { if (lotFromTabKey(activeTab.value) && !lots.includes(lotFromTabKey(activeTab.value))) activeTab.value = "details" })
watch(() => route.params.productionOrderId, () => { priceVisible.value = false; lotOcrVisible.value = false; purchaseOrderVisible.value = false; selectedLot.value = ""; openedLotTabs.value = new Set(); load(false) }, { immediate: true })
</script>

<style scoped>
.ppo-page-frame {
	width: 100%;
	min-width: 0;
}
.ppo-page-frame :deep(.fabric-document-workspace__commandbar),
.ppo-page-frame :deep(.fabric-document-workspace__domain-actions) { flex-wrap: wrap; }
.ppo-page-frame :deep(.fabric-document-workspace__domain-actions) { min-width: 0; flex: 1 1 auto; }
.ppo-page-frame :deep(.fabric-document-workspace__domain-actions .p-button) { flex-shrink: 0; white-space: nowrap; }
.ppo-page-frame :deep(.document-print-button) { width: auto; padding-inline: var(--erp-space-3); flex-shrink: 0; }
.ppo-page-frame :deep(.document-print-button .p-button-label) { display: inline; }
.ppo-comment-log { min-width: 0; padding: 13px; }
.ppo-comment-log h2 { margin: 0 0 8px; color: var(--erp-text); font-size: var(--erp-font-size-md); }
.ppo-comment-log p { margin: 0; color: var(--erp-text-secondary); white-space: pre-wrap; overflow-wrap: anywhere; font-size: var(--erp-font-size-caption); }
.ppo-page__identity { display: flex; min-width: 0; align-items: center; gap: 12px; padding-block: 4px; }
.ppo-page__title { display: grid; min-width: 0; gap: 2px; }
.ppo-page__title > span {
	min-width: 0;
	overflow: hidden;
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
	font-weight: var(--erp-font-weight-semibold);
	text-overflow: ellipsis;
	white-space: nowrap;
}
.ppo-page__title h1 { max-width: min(980px, 70vw); margin: 0; overflow: hidden; color: var(--erp-text); text-overflow: ellipsis; white-space: nowrap; }
.ppo-page__metric {
	display: grid;
	min-width: 0;
	min-height: 72px;
	align-content: center;
	gap: 3px;
	padding: 10px 13px;
	border-bottom: 1px solid var(--erp-border-subtle);
	background: var(--erp-surface);
}
.ppo-page__metric span, .ppo-page__metric small, .ppo-page__lots > span {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-min);
	font-weight: 700;
	letter-spacing: .07em;
	text-transform: uppercase;
	overflow-wrap: anywhere;
}
.ppo-page__metric strong {
	min-width: 0;
	color: var(--erp-text);
	font-size: var(--erp-font-size-section);
	font-weight: 700;
	letter-spacing: -.01em;
	font-variant-numeric: tabular-nums;
	overflow-wrap: anywhere;
}
.ppo-page__lots { display: grid; gap: 5px; padding: 12px 13px; }
.ppo-page__purchase-order { padding: 0; color: var(--erp-accent); font: inherit; font-size: var(--erp-font-size-table); text-align: left; overflow-wrap: anywhere; background: none; border: 0; cursor: pointer; }
.ppo-page__purchase-order:hover { text-decoration: underline; }
.ppo-page__purchase-order:focus-visible { outline: 2px solid var(--erp-accent); outline-offset: 2px; }
.ppo-page__lots strong {
	min-width: 0;
	color: var(--erp-text);
	font-size: var(--erp-font-size-table);
	font-weight: 500;
	overflow-wrap: anywhere;
}
.ppo-tabs :deep(.p-tablist-tab-list) { padding-inline: 2px; }
.ppo-tabs :deep(.p-tab span) { margin-left: 5px; padding: 2px 6px; color: var(--erp-text-muted); background: var(--erp-surface-muted); border-radius: var(--erp-pill-radius); font-size: var(--erp-font-size-min); }
.ppo-tabs :deep(.p-tabpanels) { padding: 12px 0 0; background: transparent; }
.ppo-details { display: grid; min-width: 0; gap: 12px; }
.ppo-activity { overflow: hidden; border-color: var(--erp-border); }
.ppo-activity > header {
	padding: 9px 13px;
	border-bottom: 1px solid var(--erp-border);
	background: transparent;
}
.ppo-activity > header span {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-min);
	font-weight: 600;
	letter-spacing: .05em;
}
.ppo-activity h2 {
	margin: 2px 0 0;
	font-size: var(--erp-font-size-md);
	font-weight: 600;
}
.ppo-activity > div { display: grid; grid-template-columns: minmax(150px, .35fr) 1fr; gap: 10px; padding: 9px 13px; border-bottom: 1px solid var(--erp-border); font-size: var(--erp-font-size-caption); }
.ppo-activity > div:last-child { border-bottom: 0; }
.ppo-activity > div span { color: var(--erp-text-secondary); }
.ppo-page__metric:last-child {
	border-bottom: 0;
}
@media (max-width: 900px) {
	.ppo-page__metric {
		align-content: start;
		border-bottom: 0;
	}
	.ppo-page__metric:nth-child(3) {
		grid-column: 1 / -1;
		min-height: 0;
	}
	.ppo-page__lots {
		grid-column: 1 / -1;
		display: flex;
		flex-wrap: wrap;
		gap: 4px 12px;
	}
	.ppo-page__lots > span {
		flex-basis: 100%;
	}
}
@media (max-width: 640px) {
	.ppo-activity > div { grid-template-columns: 1fr; gap: 2px; }
}
</style>

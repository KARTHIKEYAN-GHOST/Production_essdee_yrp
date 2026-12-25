import { createRouter, createWebHistory } from "vue-router"

import { departments } from "../departments/registry.js"
import { getLockedRedirect, getWorkspaceHomeRedirect, LAYOUT_UNAVAILABLE_PATH } from "./departmentLock.js"
import { getBuilderRedirect } from "../departments/workspace/builderAccess.js"
import { getPermissionRedirect, NO_PERMISSION_PATH } from "./listPermission.js"
import { isChunkLoadError, reloadChunkTarget } from "./chunkReload.js"
import { PD_ROUTES } from "../departments/pd/pdRoutes.js"
import { PURCHASE_ROUTES } from "../departments/purchase/purchaseRoutes.js"
import { PLANNING_ROUTES } from "../departments/planning/planningRoutes.js"
import { MERCH_ROUTES } from "../departments/merch/merchRoutes.js"
import { ACCOUNTS_ROUTES } from "../departments/accounts/accountsRoutes.js"
import { MERCH_PD_ROUTES } from "../departments/merch-pd/merchPdRoutes.js"
import { MERCH_PURCHASE_ROUTES } from "../departments/merch-purchase/merchPurchaseRoutes.js"
import { QUALITY_ROUTES } from "../departments/quality/qualityRoutes.js"

const AdministratorPage = () => import("../components/AdministratorPage.vue")
const ConfiguredWorkspace = () => import("../departments/workspace/ConfiguredWorkspace.vue")
const LayoutBuilder = () => import("../departments/workspace/LayoutBuilder.vue")
const DocumentUnavailable = () => import("../components/documents/DocumentUnavailable.vue")
const CuttingPlan = () => import("../departments/CuttingPlan.vue")
const CuttingPlanEditorPage = () => import("../departments/CuttingPlanEditorPage.vue")
const CuttingPlans = () => import("../departments/CuttingPlans.vue")
const CuttingOrders = () => import("../departments/CuttingOrders.vue")
const CuttingOrder = () => import("../departments/CuttingOrder.vue")
const CuttingOrderEditorPage = () => import("../departments/CuttingOrderEditorPage.vue")
const CuttingBulkLaySheets = () => import("../departments/CuttingBulkLaySheets.vue")
const CuttingBulkLaySheet = () => import("../departments/CuttingBulkLaySheet.vue")
const CuttingBulkLaySheetEditorPage = () => import("../departments/CuttingBulkLaySheetEditorPage.vue")
const CuttingLaySheetPlanners = () => import("../departments/CuttingLaySheetPlanners.vue")
const CuttingLaySheetPlanner = () => import("../departments/CuttingLaySheetPlanner.vue")
const CuttingLaySheetPlannerEditorPage = () => import("../departments/CuttingLaySheetPlannerEditorPage.vue")
const CuttingReports = () => import("../departments/CuttingReports.vue")
const CuttingRateListPage = () => import("../departments/cutting/work-entry/CuttingRateListPage.vue")
const CuttingWorkEntryListPage = () => import("../departments/cutting/work-entry/CuttingWorkEntryListPage.vue")
const CuttingWorkEntryEditorPage = () => import("../departments/cutting/work-entry/CuttingWorkEntryEditorPage.vue")
const CuttingWorkEntryDocPage = () => import("../departments/cutting/work-entry/CuttingWorkEntryDocPage.vue")
const FabricPurchaseOrder = () => import("../departments/FabricPurchaseOrder.vue")
const FabricPurchaseOrderEditorPage = () => import("../departments/FabricPurchaseOrderEditorPage.vue")
const FabricWorkOrder = () => import("../departments/FabricWorkOrder.vue")
const FabricWorkOrderEditorPage = () => import("../departments/FabricWorkOrderEditorPage.vue")
const FabricDeliveryChallan = () => import("../departments/FabricDeliveryChallan.vue")
const FabricGoodsReceivedNote = () => import("../departments/FabricGoodsReceivedNote.vue")
const FabricStoreSection = () => import("../departments/FabricStoreSection.vue")
const CutPanelStoreSection = () => import("../departments/CutPanelStoreSection.vue")
const BoxStickerPrintPage = () => import("../departments/cut-panel-store/BoxStickerPrintPage.vue")
const SewingPlans = () => import("../departments/sewing/SewingPlans.vue")
const SewingReports = () => import("../departments/sewing/SewingReports.vue")
const SewingAttendance = () => import("../departments/sewing/SewingAttendance.vue")
const IeOperationBulletin = () => import("../departments/ie/IeOperationBulletin.vue")
const IeLineAllocation = () => import("../departments/ie/IeLineAllocation.vue")
const IeHourlyEntry = () => import("../departments/ie/IeHourlyEntry.vue")
const IeNptEntry = () => import("../departments/ie/IeNptEntry.vue")
const IeReports = () => import("../departments/ie/IeReports.vue")
const FinishingPlans = () => import("../departments/finishing/FinishingPlans.vue")
const FinishingPlan = () => import("../departments/finishing/FinishingPlan.vue")
const FinishingReports = () => import("../departments/finishing/FinishingReports.vue")
const FinishingReworkDetails = () => import("../departments/finishing/FinishingReworkDetails.vue")
const FinishingDispatches = () => import("../departments/finishing/FinishingDispatches.vue")
const FinishingDispatch = () => import("../departments/finishing/FinishingDispatch.vue")
const FinishingRateListPage = () => import("../departments/finishing/work-entry/FinishingRateListPage.vue")
const FinishingWorkEntryListPage = () => import("../departments/finishing/work-entry/FinishingWorkEntryListPage.vue")
const FinishingWorkEntryEditorPage = () => import("../departments/finishing/work-entry/FinishingWorkEntryEditorPage.vue")
const SalesSection = () => import("../departments/sales/SalesSection.vue")
const ProductionOrder = () => import("../departments/sales/ProductionOrder.vue")
const ProductionOrderEditorPage = () => import("../departments/sales/ProductionOrderEditorPage.vue")
const SalesReports = () => import("../departments/sales/SalesReports.vue")
const SalesItemPricePage = () => import("../departments/sales/SalesItemPrice.vue")
const PdSection = () => import("../departments/pd/PdSection.vue")
const ProductPage = () => import("../departments/pd/ProductPage.vue")
const ProductReleasePage = () => import("../departments/pd/ProductReleasePage.vue")
const LotwiseItemProfitPage = () => import("../departments/pd/LotwiseItemProfitPage.vue")
const PurchaseInvoices = () => import("../departments/accounts/PurchaseInvoices.vue")
const PurchaseInvoice = () => import("../departments/accounts/PurchaseInvoice.vue")
const PurchaseInvoiceEditorPage = () => import("../departments/accounts/PurchaseInvoiceEditorPage.vue")
const AccountsReports = () => import("../departments/accounts/AccountsReports.vue")
const BillTrackings = () => import("../departments/hr/BillTrackings.vue")
const BillTracking = () => import("../departments/hr/BillTracking.vue")
const BillTrackingEditorPage = () => import("../departments/hr/BillTrackingEditorPage.vue")
const HrReports = () => import("../departments/hr/HrReports.vue")
const WeeklyEmployeeReportPage = () => import("../departments/hr/payroll/WeeklyEmployeeReportPage.vue")
const PayrollProcessesListPage = () => import("../departments/hr/payroll/PayrollProcessesListPage.vue")
const PayrollProcessPage = () => import("../departments/hr/payroll/PayrollProcessPage.vue")
const QualityInspections = () => import("../departments/quality/QualityInspections.vue")
const QualityInspection = () => import("../departments/quality/QualityInspection.vue")
const QualityInspectionEditorPage = () => import("../departments/quality/QualityInspectionEditorPage.vue")
const QualityReports = () => import("../departments/quality/QualityReports.vue")
const LotsList = () => import("../departments/purchase/lot/LotsList.vue")
const LotPage = () => import("../departments/purchase/lot/LotPage.vue")
const LotEditorPage = () => import("../departments/purchase/lot/LotEditorPage.vue")
const PlanningLotsList = () => import("../departments/planning/lot/LotsList.vue")
const PlanningLotPage = () => import("../departments/planning/lot/LotPage.vue")
const PlanningLotEditorPage = () => import("../departments/planning/lot/LotEditorPage.vue")
const PlanningReports = () => import("../departments/planning/PlanningReports.vue")
const PlanningDashboard = () => import("../departments/planning/dashboard/PlanningDashboard.vue")
const PlanningBulkClose = () => import("../departments/planning/PlanningBulkClose.vue")
const PlanningTimeAndActionUpdate = () => import("../departments/planning/time-and-action/TimeAndActionUpdate.vue")
const PlanningTimeAndActionSheet = () => import("../departments/planning/time-and-action/sheet/TimeAndActionSheet.vue")
/** Lot departments with their own "Update dates" page, so a department-locked layout can open it; names match lotTimeAndActionUpdateRouteName. */
const LOT_TIME_AND_ACTION_DEPARTMENTS = ["purchase", "merch", "merch-pd", "merch-purchase", "accounts", "quality"]
const PlanningActionMasters = () => import("../departments/planning/action-master/ActionMasters.vue")
const PlanningActionMasterPage = () => import("../departments/planning/action-master/ActionMasterPage.vue")
const ItemsList = () => import("../departments/purchase/ItemsList.vue")
const ItemPage = () => import("../departments/purchase/ItemPage.vue")
const ItemEditorPage = () => import("../departments/purchase/ItemEditorPage.vue")
const ItemPricesList = () => import("../departments/purchase/ItemPricesList.vue")
const ItemPricePage = () => import("../departments/purchase/ItemPricePage.vue")
const ItemPriceEditor = () => import("../departments/purchase/ItemPriceEditor.vue")
const IpdList = () => import("../departments/merch/ipd/IpdList.vue")
const MerchLotsList = () => import("../departments/merch/lot/MerchLotsList.vue")
const MerchLotPage = () => import("../departments/merch/lot/MerchLotPage.vue")
const MerchLotEditorPage = () => import("../departments/merch/lot/MerchLotEditorPage.vue")
const MerchPdLotsList = () => import("../departments/merch-pd/lot/MerchLotsList.vue")
const MerchPdLotPage = () => import("../departments/merch-pd/lot/MerchLotPage.vue")
const MerchPdLotEditorPage = () => import("../departments/merch-pd/lot/MerchLotEditorPage.vue")
const MerchPurchaseLotsList = () => import("../departments/merch-purchase/lot/MerchLotsList.vue")
const MerchPurchaseLotPage = () => import("../departments/merch-purchase/lot/MerchLotPage.vue")
const MerchPurchaseLotEditorPage = () => import("../departments/merch-purchase/lot/MerchLotEditorPage.vue")
const AccountsLotsList = () => import("../departments/accounts/lot/MerchLotsList.vue")
const AccountsLotPage = () => import("../departments/accounts/lot/MerchLotPage.vue")
const AccountsLotEditorPage = () => import("../departments/accounts/lot/MerchLotEditorPage.vue")
const QualityLotsList = () => import("../departments/quality/lot/LotsList.vue")
const QualityLotPage = () => import("../departments/quality/lot/LotPage.vue")
const QualityLotEditorPage = () => import("../departments/quality/lot/LotEditorPage.vue")
const MerchReports = () => import("../departments/merch/MerchReports.vue")
const IpdPage = () => import("../departments/merch/ipd/IpdPage.vue")
const IpdEditorPage = () => import("../departments/merch/ipd/IpdEditorPage.vue")
const ProcessCostsList = () => import("../departments/merch/process-cost/ProcessCostsList.vue")
const ProcessCostPage = () => import("../departments/merch/process-cost/ProcessCostPage.vue")
const ProcessCostEditorPage = () => import("../departments/merch/process-cost/ProcessCostEditorPage.vue")
const SuppliersList = () => import("../departments/merch/supplier/SuppliersList.vue")
const SupplierPage = () => import("../departments/merch/supplier/SupplierPage.vue")
const LaySheetGrammageApprovals = () => import("../departments/merch/laysheet-grammage/LaySheetGrammageApprovals.vue")

const PLANNING_IPD_ROUTES = { department: "Planning", departmentPath: "/planning", listPath: "/planning/item-production-details", list: PLANNING_ROUTES.ipds, new: PLANNING_ROUTES.ipdNew, view: PLANNING_ROUTES.ipd, edit: PLANNING_ROUTES.ipdEdit }
const PLANNING_PROCESS_COST_ROUTES = { department: "Planning", departmentPath: "/planning", listPath: "/planning/process-costs", list: PLANNING_ROUTES.processCosts, new: PLANNING_ROUTES.processCostNew, view: PLANNING_ROUTES.processCost, edit: PLANNING_ROUTES.processCostEdit, workOrder: PLANNING_ROUTES.workOrder }
const MERCH_PO_MATERIAL_REQUEST_ROUTES = { department: "Merch", departmentPath: "/merch", listPath: "/merch/po-material-requests", list: MERCH_ROUTES.poMaterialRequests, new: MERCH_ROUTES.poMaterialRequestNew, view: MERCH_ROUTES.poMaterialRequest }
const MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES = { department: "Merch & Purchase", departmentPath: "/merch-purchase", listPath: "/merch-purchase/po-material-requests", list: MERCH_PURCHASE_ROUTES.poMaterialRequests, new: MERCH_PURCHASE_ROUTES.poMaterialRequestNew, view: MERCH_PURCHASE_ROUTES.poMaterialRequest, purchaseOrderPath: "/purchase/purchase-orders/new", purchaseOrderViewPath: "/purchase/purchase-orders" }
const PURCHASE_PO_MATERIAL_REQUEST_ROUTES = { department: "Purchase", departmentPath: "/purchase", listPath: "/purchase/po-material-requests", list: PURCHASE_ROUTES.poMaterialRequests, new: PURCHASE_ROUTES.poMaterialRequestNew, view: PURCHASE_ROUTES.poMaterialRequest, purchaseOrderPath: "/purchase/purchase-orders/new", purchaseOrderViewPath: "/purchase/purchase-orders" }
const MERCH_PD_PO_MATERIAL_REQUEST_ROUTES = { department: "Merch PD", departmentPath: "/merch-pd", listPath: "/merch-pd/po-material-requests", list: MERCH_PD_ROUTES.poMaterialRequests, new: MERCH_PD_ROUTES.poMaterialRequestNew, view: MERCH_PD_ROUTES.poMaterialRequest, purchaseOrderViewPath: "/purchase/purchase-orders" }
const idProps = (param, extra) => (route) => ({ [param]: String(route.params[param] || ""), ...extra })

const Debits = () => import("../departments/accounts/Debits.vue")
const BulkWorkOrders = () => import("../departments/bulk-work-order/BulkWorkOrders.vue")
const BulkWorkOrderEditorPage = () => import("../departments/bulk-work-order/BulkWorkOrderEditorPage.vue")
const MaterialRequestsList = () => import("../departments/fabric-store/material-request/MaterialRequestsList.vue")
const MaterialRequestPage = () => import("../departments/fabric-store/material-request/MaterialRequestPage.vue")

const FABRIC_MATERIAL_REQUEST_ROUTES = {
	department: "Fabric Store",
	departmentPath: "/fabric-store",
	listPath: "/fabric-store/material-requests",
	list: "fabric-material-requests",
	new: "fabric-material-request-new",
	view: "fabric-material-request",
}
const ACCESSORY_MATERIAL_REQUEST_ROUTES = {
	department: "Accessory Store",
	departmentPath: "/accessory-store",
	listPath: "/accessory-store/material-requests",
	list: "accessory-material-requests",
	new: "accessory-material-request-new",
	view: "accessory-material-request",
}
function materialRequestPages(routesConfig) {
	return [
		{ path: routesConfig.listPath, name: routesConfig.list, component: MaterialRequestsList, props: { materialRequestRoutes: routesConfig } },
		{ path: `${routesConfig.listPath}/new`, name: routesConfig.new, component: MaterialRequestPage, props: { materialRequestRoutes: routesConfig } },
		{ path: `${routesConfig.listPath}/:requestId`, name: routesConfig.view, component: MaterialRequestPage, props: idProps("requestId", { materialRequestRoutes: routesConfig }) },
	]
}

/** New and document pages of the Box Sticker Print list at `listPath`; the list links to them by these route names. */
function boxStickerPrintPages(listPath, { newRouteName, viewRouteName }) {
	const props = { backTo: listPath, backLabel: "Box Sticker Prints", newRouteName, viewRouteName }
	return [
		{ path: `${listPath}/new`, name: newRouteName, component: BoxStickerPrintPage, props },
		{ path: `${listPath}/:boxStickerPrintId`, name: viewRouteName, component: BoxStickerPrintPage, props: idProps("boxStickerPrintId", props) },
	]
}
/** List, new and document pages of the Bulk Work Orders at `listPath`, beside a department's Work Orders. */
function bulkWorkOrderPages(listPath, backLabel) {
	const list = listPath.slice(1).replace(/\//g, "-")
	const routeNames = { list, new: `${list}-new`, view: `${list}-view` }
	const props = { listPath, routeNames }
	return [
		{ path: listPath, name: list, component: BulkWorkOrders, props: { backTo: listPath.slice(0, listPath.lastIndexOf("/")), backLabel, routeNames } },
		{ path: `${listPath}/new`, name: routeNames.new, component: BulkWorkOrderEditorPage, props },
		{ path: `${listPath}/:bulkWorkOrderId`, name: routeNames.view, component: BulkWorkOrderEditorPage, props },
	]
}
const FabricBills = () => import("../departments/fabric-bill/FabricBills.vue")
const FabricBillPage = () => import("../departments/fabric-bill/FabricBillPage.vue")
/** Shared read-only Fabric Bill list and page of department `key`; one without its own Work Orders workspace gets Work Order pages under its bills. */
function fabricBillPages(key, listPath, ownsWorkOrders = false) {
	const names = { list: `${key}-fabric-bills`, view: `${key}-fabric-bill`, workOrder: `${key}-fabric-bill-work-order` }
	const props = (route) => ({ fabricBillId: String(route.params.fabricBillId || ""), departmentKey: key })
	const editor = { backTo: listPath, backLabel: "Fabric Bills", listRouteName: names.list, viewRouteName: names.workOrder }
	const workOrderPages = [
		{ path: `${listPath}/work-orders/new`, name: `${names.workOrder}-new`, component: FabricWorkOrderEditorPage, props: editor },
		{ path: `${listPath}/work-orders/:workOrderId/edit`, name: `${names.workOrder}-edit`, component: FabricWorkOrderEditorPage, props: editor },
		{ path: `${listPath}/work-orders/:workOrderId`, name: names.workOrder, component: FabricWorkOrder, props: { backTo: listPath, backLabel: "Fabric Bills", viewRouteName: names.workOrder, newRouteName: `${names.workOrder}-new`, editRouteName: `${names.workOrder}-edit` } },
	]
	return [
		{ path: listPath, name: names.list, component: FabricBills, props: { departmentKey: key } },
		...(ownsWorkOrders ? workOrderPages : []),
		{ path: `${listPath}/:fabricBillId`, name: names.view, component: FabricBillPage, props },
	]
}
const WO_ASSIGNMENT_PATH = "/merch-pd/work-order-assignments"
/** Merch PD Work Order Assignment pages, with the Work Order and Bulk Work Order pages they create kept inside Merch PD. */
function workOrderAssignmentPages() {
	const names = MERCH_PD_ROUTES
	const workOrderEditor = { backTo: WO_ASSIGNMENT_PATH, backLabel: "Work Order Assignments", listRouteName: names.workOrderAssignments, viewRouteName: names.assignmentWorkOrder }
	const bulk = { listPath: WO_ASSIGNMENT_PATH, routeNames: { list: names.workOrderAssignments, new: names.assignmentBulkWorkOrderNew, view: names.assignmentBulkWorkOrder } }
	return [
		{ path: WO_ASSIGNMENT_PATH, name: names.workOrderAssignments, component: () => import("../departments/merch-pd/wo-assignment/WoAssignmentsList.vue") },
		{ path: `${WO_ASSIGNMENT_PATH}/new`, name: names.workOrderAssignmentNew, component: () => import("../departments/merch-pd/wo-assignment/WoAssignmentPage.vue") },
		{ path: `${WO_ASSIGNMENT_PATH}/work-orders/new`, name: names.assignmentWorkOrderNew, component: FabricWorkOrderEditorPage, props: workOrderEditor },
		{ path: `${WO_ASSIGNMENT_PATH}/work-orders/:workOrderId/edit`, name: names.assignmentWorkOrderEdit, component: FabricWorkOrderEditorPage, props: workOrderEditor },
		{ path: `${WO_ASSIGNMENT_PATH}/work-orders/:workOrderId`, name: names.assignmentWorkOrder, component: FabricWorkOrder, props: { backTo: WO_ASSIGNMENT_PATH, backLabel: "Work Order Assignments", viewRouteName: names.assignmentWorkOrder, newRouteName: names.assignmentWorkOrderNew, editRouteName: names.assignmentWorkOrderEdit } },
		{ path: `${WO_ASSIGNMENT_PATH}/bulk-work-orders/new`, name: names.assignmentBulkWorkOrderNew, component: BulkWorkOrderEditorPage, props: bulk },
		{ path: `${WO_ASSIGNMENT_PATH}/bulk-work-orders/:bulkWorkOrderId`, name: names.assignmentBulkWorkOrder, component: BulkWorkOrderEditorPage, props: bulk },
		{ path: `${WO_ASSIGNMENT_PATH}/:assignmentId`, name: names.workOrderAssignment, component: () => import("../departments/merch-pd/wo-assignment/WoAssignmentPage.vue"), props: idProps("assignmentId") },
	]
}
const CUT_PANEL_BOX_STICKER_PAGES = { newRouteName: "cut-panel-box-sticker-print-new", viewRouteName: "cut-panel-box-sticker-print" }
const PURCHASE_BOX_STICKER_PAGES = { newRouteName: "purchase-box-sticker-print-new", viewRouteName: "purchase-box-sticker-print" }
const PLANNING_BOX_STICKER_PAGES = { newRouteName: PLANNING_ROUTES.boxStickerNew, viewRouteName: PLANNING_ROUTES.boxSticker }

/** Delivery Challan and GRN lists of a department at `listPaths` (null skips one); `pages` adds the document pages, `editable` their new and edit pages. */
function departmentDocumentRoutes(prefix, storeName, listPaths, { pages = true, editable = true } = {}) {
	const firstPath = listPaths.find(Boolean)
	const basePath = firstPath.slice(0, firstPath.lastIndexOf("/"))
	const viewRoutes = { deliveryChallanViewRouteName: `${prefix}-delivery-challan`, deliveryChallanNewRouteName: editable ? `${prefix}-delivery-challan-new` : "", goodsReceivedNoteViewRouteName: `${prefix}-goods-received-note`, goodsReceivedNoteNewRouteName: editable ? `${prefix}-goods-received-note-new` : "" }
	const documents = [
		["delivery-challans", "delivery-challan", "deliveryChallanId", FabricDeliveryChallan, "Delivery Challans"],
		["goods-received-notes", "goods-received-note", "goodsReceivedNoteId", FabricGoodsReceivedNote, "Goods Received Notes"],
	]
	return documents.flatMap(([segment, single, param, component, label], index) => {
		const listPath = listPaths[index]
		if (!listPath) return []
		const list = { path: listPath, name: `${prefix}-${segment}`, component: FabricStoreSection, props: { section: segment.replaceAll("-", "_"), storeName, basePath, ...viewRoutes } }
		if (!pages) return [list]
		const pageProps = { backTo: listPath, backLabel: label, viewRouteName: `${prefix}-${single}`, ...(editable ? { duplicateRouteName: `${prefix}-${single}-new` } : {}) }
		const page = (path, name) => ({ path, name, component, props: pageProps })
		return [
			list,
			page(`${listPath}/:${param}`, `${prefix}-${single}`),
			...(editable ? [page(`${listPath}/new`, `${prefix}-${single}-new`), page(`${listPath}/:${param}/edit`, `${prefix}-${single}-edit`)] : []),
		]
	})
}

const routes = [
	...bulkWorkOrderPages("/merch/bulk-work-orders", "Merch"),
	...fabricBillPages("merch", "/merch/fabric-bills"),
	...fabricBillPages("purchase", "/purchase/fabric-bills", true),
	...fabricBillPages("fabric-store", "/fabric-store/fabric-bills"),
	{
		path: "/quality/work-orders", name: "quality-work-orders", component: FabricStoreSection,
		props: { section: "work_orders", storeName: "Quality", basePath: "/quality", workOrderViewRouteName: "quality-work-order" },
	},
	{
		path: "/quality/work-orders/:workOrderId", name: "quality-work-order", component: FabricWorkOrder,
		props: { backTo: "/quality/work-orders", backLabel: "Work Orders", viewRouteName: "quality-work-order", showEditorActions: false, quality: true },
	},
	...departmentDocumentRoutes("quality", "Quality", ["/quality/delivery-challans", "/quality/goods-received-notes"], { editable: false }),
	{ path: "/quality/reports", name: "quality-reports", component: QualityReports },
	{ path: "/quality/inspections", name: "quality-inspections", component: QualityInspections },
	{ path: "/quality/inspections/new", name: "quality-inspection-new", component: QualityInspectionEditorPage },
	{ path: "/quality/inspections/:inspectionId/edit", name: "quality-inspection-edit", component: QualityInspectionEditorPage, props: true },
	{ path: "/quality/inspections/:inspectionId", name: "quality-inspection", component: QualityInspection, props: true },
	{ path: "/accounts/debits", name: "accounts-debits", component: Debits },
	{ path: "/accounts/debits/:debitId", name: "accounts-debit", component: Debits },
	{
		path: "/",
		name: "administrator",
		component: AdministratorPage,
	},
	{ path: "/workspace", name: "workspace", component: ConfiguredWorkspace, beforeEnter: () => getWorkspaceHomeRedirect() },
	{ path: "/layout-builder", name: "layout-builder", component: LayoutBuilder, beforeEnter: () => getBuilderRedirect() },
	...departments.map((department) => ({
		path: department.path,
		name: department.key,
		component: department.component,
	})),
	{ path: "/sewing/plans", name: "sewing-plans", component: SewingPlans },
	{
		path: "/sewing/work-orders",
		name: "sewing-work-orders",
		component: FabricStoreSection,
		props: {
			section: "work_orders",
			storeName: "Sewing",
			basePath: "/sewing",
			workOrderViewRouteName: "sewing-work-order",
			workOrderNewRouteName: "sewing-work-order-new",
		},
	},
	{
		path: "/sewing/work-orders/new",
		name: "sewing-work-order-new",
		component: FabricWorkOrderEditorPage,
		props: {
			backTo: "/sewing/work-orders",
			backLabel: "Work Orders",
			listRouteName: "sewing-work-orders",
			viewRouteName: "sewing-work-order",
		},
	},
	{
		path: "/sewing/work-orders/:workOrderId/edit",
		name: "sewing-work-order-edit",
		component: FabricWorkOrderEditorPage,
		props: {
			backTo: "/sewing/work-orders",
			backLabel: "Work Orders",
			listRouteName: "sewing-work-orders",
			viewRouteName: "sewing-work-order",
		},
	},
	{
		path: "/sewing/work-orders/:workOrderId",
		name: "sewing-work-order",
		component: FabricWorkOrder,
		props: {
			backTo: "/sewing/work-orders",
			backLabel: "Work Orders",
			viewRouteName: "sewing-work-order",
			newRouteName: "sewing-work-order-new",
			editRouteName: "sewing-work-order-edit",
		},
	},
	{
		path: "/sewing/delivery-challans/new",
		name: "sewing-delivery-challan-new",
		component: FabricDeliveryChallan,
		props: { backTo: "/sewing/work-orders", backLabel: "Work Orders", viewRouteName: "sewing-delivery-challan", duplicateRouteName: "sewing-delivery-challan-new" },
	},
	{
		path: "/sewing/delivery-challans/:deliveryChallanId/edit",
		name: "sewing-delivery-challan-edit",
		component: FabricDeliveryChallan,
		props: { backTo: "/sewing/work-orders", backLabel: "Work Orders", viewRouteName: "sewing-delivery-challan", duplicateRouteName: "sewing-delivery-challan-new" },
	},
	{
		path: "/sewing/delivery-challans/:deliveryChallanId",
		name: "sewing-delivery-challan",
		component: FabricDeliveryChallan,
		props: { backTo: "/sewing/work-orders", backLabel: "Work Orders", viewRouteName: "sewing-delivery-challan", duplicateRouteName: "sewing-delivery-challan-new" },
	},
	{
		path: "/sewing/goods-received-notes/new",
		name: "sewing-goods-received-note-new",
		component: FabricGoodsReceivedNote,
		props: { backTo: "/sewing/work-orders", backLabel: "Work Orders", viewRouteName: "sewing-goods-received-note", duplicateRouteName: "sewing-goods-received-note-new" },
	},
	{
		path: "/sewing/goods-received-notes/:goodsReceivedNoteId/edit",
		name: "sewing-goods-received-note-edit",
		component: FabricGoodsReceivedNote,
		props: { backTo: "/sewing/work-orders", backLabel: "Work Orders", viewRouteName: "sewing-goods-received-note", duplicateRouteName: "sewing-goods-received-note-new" },
	},
	{
		path: "/sewing/goods-received-notes/:goodsReceivedNoteId",
		name: "sewing-goods-received-note",
		component: FabricGoodsReceivedNote,
		props: { backTo: "/sewing/work-orders", backLabel: "Work Orders", viewRouteName: "sewing-goods-received-note", duplicateRouteName: "sewing-goods-received-note-new" },
	},
	...departmentDocumentRoutes("sewing", "Sewing", ["/sewing/delivery-challans", "/sewing/goods-received-notes"], { pages: false }),
	{ path: "/sewing/reports", name: "sewing-reports", component: SewingReports },
	{ path: "/sewing/attendance", name: "sewing-attendance", component: SewingAttendance },
	{ path: "/ie/ob", name: "ie-ob", component: IeOperationBulletin },
	{ path: "/ie/line-allocation", name: "ie-line-allocation", component: IeLineAllocation },
	{ path: "/ie/hourly", name: "ie-hourly", component: IeHourlyEntry },
	{ path: "/ie/npt", name: "ie-npt", component: IeNptEntry },
	{ path: "/ie/reports", name: "ie-reports", component: IeReports },
	{
		path: "/sewing/finishing-plans", name: "sewing-finishing-plans", component: FinishingPlans,
		props: { backTo: "/sewing", backLabel: "Sewing", viewRouteName: "sewing-finishing-plan" },
	},
	{
		path: "/sewing/finishing-plans/:finishingPlanId", name: "sewing-finishing-plan", component: FinishingPlan,
		props: { backTo: "/sewing/finishing-plans", backLabel: "Finishing Plans" },
	},
	{
		path: "/sewing/stock-transfers", name: "sewing-stock-transfers", component: FabricStoreSection,
		props: { section: "stock_transfers", storeName: "Sewing", basePath: "/sewing" },
	},
	{ path: "/finishing/plans", name: "finishing-plans", component: FinishingPlans },
	{ path: "/finishing/sewing-plans", name: "finishing-sewing-plans", component: SewingPlans, props: { backTo: "/finishing", backLabel: "Finishing" } },
	{
		path: "/finishing/work-orders", name: "finishing-work-orders", component: FabricStoreSection,
		props: { section: "work_orders", storeName: "Finishing", basePath: "/finishing", workOrderViewRouteName: "finishing-work-order", workOrderNewRouteName: "finishing-work-order-new" },
	},
	{
		path: "/finishing/work-orders/new", name: "finishing-work-order-new", component: FabricWorkOrderEditorPage,
		props: { backTo: "/finishing/work-orders", backLabel: "Work Orders", listRouteName: "finishing-work-orders", viewRouteName: "finishing-work-order" },
	},
	{
		path: "/finishing/work-orders/:workOrderId/edit", name: "finishing-work-order-edit", component: FabricWorkOrderEditorPage,
		props: { backTo: "/finishing/work-orders", backLabel: "Work Orders", listRouteName: "finishing-work-orders", viewRouteName: "finishing-work-order" },
	},
	{
		path: "/finishing/work-orders/:workOrderId", name: "finishing-work-order", component: FabricWorkOrder,
		props: { backTo: "/finishing/work-orders", backLabel: "Work Orders", viewRouteName: "finishing-work-order", newRouteName: "finishing-work-order-new", editRouteName: "finishing-work-order-edit" },
	},
	...departmentDocumentRoutes("finishing", "Finishing", ["/finishing/delivery-challans", "/finishing/goods-received-notes"]),
	{ path: "/finishing/plans/:finishingPlanId", name: "finishing-plan", component: FinishingPlan },
	{ path: "/finishing/reports", name: "finishing-reports", component: FinishingReports },
	{ path: "/finishing/rework-details", name: "finishing-rework-details", component: FinishingReworkDetails },
	{ path: "/finishing/dispatches", name: "finishing-dispatches", component: FinishingDispatches },
	{ path: "/finishing/dispatches/new", name: "finishing-dispatch-new", component: FinishingDispatch },
	{ path: "/finishing/dispatches/:dispatchId", name: "finishing-dispatch", component: FinishingDispatch },
	{ path: "/finishing/rate-list", name: "finishing-rate-list", component: FinishingRateListPage },
	{ path: "/finishing/work-entry", name: "finishing-work-entry", component: FinishingWorkEntryListPage },
	{ path: "/finishing/work-entry/new", name: "finishing-work-entry-new", component: FinishingWorkEntryEditorPage },
	{ path: "/finishing/work-entry/:entryId", name: "finishing-work-entry-doc", component: FinishingWorkEntryEditorPage, props: true },
	...[["/planning/dispatches", "planning-dispatches", FinishingDispatches], ["/planning/dispatches/new", "planning-dispatch-new", FinishingDispatch], ["/planning/dispatches/:dispatchId", "planning-dispatch", FinishingDispatch]].map(([path, name, component]) => (
		{ path, name, component, props: { basePath: "/planning", backLabel: "Planning", viewRouteName: "planning-dispatch" } }
	)),
	{ path: "/sales/production-orders", name: "sales-production-orders", component: SalesSection },
	{ path: "/sales/production-orders/new", name: "sales-production-order-new", component: ProductionOrderEditorPage },
	{ path: "/sales/production-orders/:productionOrderId/edit", name: "sales-production-order-edit", component: ProductionOrderEditorPage, props: true },
	{ path: "/sales/production-orders/:productionOrderId", name: "sales-production-order", component: ProductionOrder, props: true },
	{ path: "/sales/item-prices", name: "sales-item-prices", component: SalesItemPricePage },
	{ path: "/sales/reports", name: "sales-reports", component: SalesReports },
	{ path: "/pd/products", name: PD_ROUTES.products, component: PdSection, props: { section: "products" } },
	{ path: "/pd/products/new", name: PD_ROUTES.productNew, component: ProductPage },
	{ path: "/pd/products/:productId/edit", name: PD_ROUTES.productEdit, component: ProductPage, props: true },
	{ path: "/pd/products/:productId", name: PD_ROUTES.product, component: ProductPage, props: true },
	{
		path: "/pd/product-releases",
		name: PD_ROUTES.releases,
		component: PdSection,
		props: { section: "product_releases" },
	},
	{
		path: "/pd/product-releases/:releaseId",
		name: PD_ROUTES.release,
		component: ProductReleasePage,
		props: true,
	},
	{
		path: "/pd/lotwise-item-profits",
		name: PD_ROUTES.lotwiseList,
		component: PdSection,
		props: { section: "lotwise_item_profits" },
	},
	{
		path: "/pd/lotwise-item-profits/new",
		name: PD_ROUTES.lotwiseNew,
		component: LotwiseItemProfitPage,
	},
	{
		path: "/pd/lotwise-item-profits/:profitId",
		name: PD_ROUTES.lotwise,
		component: LotwiseItemProfitPage,
		props: true,
	},
	{
		path: "/pd/lay-sheet-planner", name: PD_ROUTES.laySheetPlanners, component: CuttingLaySheetPlanners,
		props: { backTo: "/pd", backLabel: "PD", viewRouteName: PD_ROUTES.laySheetPlanner, newRouteName: PD_ROUTES.laySheetPlannerNew },
	},
	{
		path: "/pd/lay-sheet-planner/new", name: PD_ROUTES.laySheetPlannerNew, component: CuttingLaySheetPlannerEditorPage,
		props: { backTo: "/pd/lay-sheet-planner", viewRouteName: PD_ROUTES.laySheetPlanner },
	},
	{ path: "/pd/lay-sheet-planner/:plannerId", name: PD_ROUTES.laySheetPlanner, component: CuttingLaySheetPlanner, props: { backTo: "/pd/lay-sheet-planner" } },
	{
		path: "/cutting/plans",
		name: "cutting-plans",
		component: CuttingPlans,
	},
	{
		path: "/cutting/plans/new",
		name: "cutting-plan-new",
		component: CuttingPlanEditorPage,
	},
	{
		path: "/cutting/reports",
		name: "cutting-reports",
		component: CuttingReports,
	},
	{
		path: "/cutting/orders",
		name: "cutting-orders",
		component: CuttingOrders,
	},
	{
		path: "/cutting/orders/new",
		name: "cutting-order-new",
		component: CuttingOrderEditorPage,
	},
	{
		path: "/cutting/orders/:cuttingOrderId",
		name: "cutting-order",
		component: CuttingOrder,
	},
	{
		path: "/cutting/bulk-lay-sheets",
		name: "cutting-bulk-lay-sheets",
		component: CuttingBulkLaySheets,
	},
	{
		path: "/cutting/bulk-lay-sheets/new",
		name: "cutting-bulk-lay-sheet-new",
		component: CuttingBulkLaySheetEditorPage,
	},
	{
		path: "/cutting/bulk-lay-sheets/:bulkLaySheetsId",
		name: "cutting-bulk-lay-sheet",
		component: CuttingBulkLaySheet,
	},
	{
		path: "/cutting/lay-sheet-planner",
		name: "cutting-lay-sheet-planners",
		component: CuttingLaySheetPlanners,
	},
	{
		path: "/cutting/lay-sheet-planner/new",
		name: "cutting-lay-sheet-planner-new",
		component: CuttingLaySheetPlannerEditorPage,
	},
	{
		path: "/cutting/lay-sheet-planner/:plannerId",
		name: "cutting-lay-sheet-planner",
		component: CuttingLaySheetPlanner,
	},
	{
		path: "/cutting/stock-transfers", name: "cutting-stock-transfers", component: FabricStoreSection,
		props: { section: "stock_transfers", storeName: "Cutting", basePath: "/cutting" },
	},
	{
		path: "/cutting/rate-list",
		name: "cutting-rate-list",
		component: CuttingRateListPage,
	},
	{
		path: "/cutting/work-entry",
		name: "cutting-work-entry",
		component: CuttingWorkEntryListPage,
	},
	{
		path: "/cutting/work-entry/new",
		name: "cutting-work-entry-new",
		component: CuttingWorkEntryEditorPage,
	},
	{
		path: "/cutting/work-entry/:entryId",
		name: "cutting-work-entry-doc",
		component: CuttingWorkEntryDocPage,
		props: true,
	},
	{
		path: "/cutting/plans/:cuttingPlanId",
		name: "cutting-plan",
		component: CuttingPlan,
	},
	{
		path: "/cutting/:cuttingPlanId",
		redirect: (to) => ({
			name: "cutting-plan",
			params: { cuttingPlanId: to.params.cuttingPlanId },
		}),
	},
	{
		path: "/fabric-store/work-orders",
		name: "fabric-work-orders",
		component: FabricStoreSection,
		props: { section: "work_orders" },
	},
	...materialRequestPages(FABRIC_MATERIAL_REQUEST_ROUTES),
	{
		path: "/cut-panel-store/movements",
		name: "cut-panel-movements",
		component: CutPanelStoreSection,
		props: { section: "movements" },
	},
	{
		path: "/cut-panel-store/work-orders",
		name: "cut-panel-work-orders",
		component: CutPanelStoreSection,
		props: { section: "work_orders" },
	},
	{
		path: "/cut-panel-store/work-orders/new",
		name: "cut-panel-work-order-new",
		component: FabricWorkOrderEditorPage,
		props: {
			backTo: "/cut-panel-store/work-orders",
			backLabel: "Work Orders",
			listRouteName: "cut-panel-work-orders",
			viewRouteName: "cut-panel-work-order",
		},
	},
	{
		path: "/cut-panel-store/work-orders/:workOrderId/edit",
		name: "cut-panel-work-order-edit",
		component: FabricWorkOrderEditorPage,
		props: {
			backTo: "/cut-panel-store/work-orders",
			backLabel: "Work Orders",
			listRouteName: "cut-panel-work-orders",
			viewRouteName: "cut-panel-work-order",
		},
	},
	{
		path: "/cut-panel-store/work-orders/:workOrderId",
		name: "cut-panel-work-order",
		component: FabricWorkOrder,
		props: {
			backTo: "/cut-panel-store/work-orders",
			backLabel: "Work Orders",
			viewRouteName: "cut-panel-work-order",
			newRouteName: "cut-panel-work-order-new",
			editRouteName: "cut-panel-work-order-edit",
		},
	},
	{
		path: "/cut-panel-store/cut-bundle-edits",
		name: "cut-panel-cut-bundle-edits",
		component: CutPanelStoreSection,
		props: { section: "cut_bundle_edits" },
	},
	{
		path: "/cut-panel-store/box-sticker-prints",
		name: "cut-panel-box-stickers",
		component: CutPanelStoreSection,
		props: { section: "box_stickers", ...CUT_PANEL_BOX_STICKER_PAGES },
	},
	...boxStickerPrintPages("/cut-panel-store/box-sticker-prints", CUT_PANEL_BOX_STICKER_PAGES),
	{
		path: "/cut-panel-store/excel-sticker-prints",
		name: "cut-panel-excel-stickers",
		component: CutPanelStoreSection,
		props: { section: "excel_stickers" },
	},
	{
		path: "/cut-panel-store/reports",
		name: "cut-panel-reports",
		component: CutPanelStoreSection,
		props: { section: "reports" },
	},
	{
		path: "/fabric-store/purchase-orders",
		name: "fabric-purchase-orders",
		component: FabricStoreSection,
		props: { section: "purchase_orders" },
	},
	{
		path: "/fabric-store/stock-transfers",
		name: "fabric-stock-transfers",
		component: FabricStoreSection,
		props: { section: "stock_transfers" },
	},
	{
		path: "/fabric-store/item-conversions",
		name: "fabric-item-conversions",
		component: FabricStoreSection,
		props: { section: "item_conversions" },
	},
	{
		path: "/fabric-store/reports",
		name: "fabric-reports",
		component: FabricStoreSection,
		props: { section: "reports" },
	},
	{
		path: "/fabric-store/work-orders/new",
		name: "fabric-work-order-new",
		component: FabricWorkOrderEditorPage,
	},
	{
		path: "/fabric-store/work-orders/:workOrderId/edit",
		name: "fabric-work-order-edit",
		component: FabricWorkOrderEditorPage,
	},
	{
		path: "/fabric-store/work-orders/:workOrderId",
		name: "fabric-work-order",
		component: FabricWorkOrder,
	},
	{
		path: "/fabric-store/purchase-orders/new",
		name: "fabric-purchase-order-new",
		component: FabricPurchaseOrderEditorPage,
	},
	{
		path: "/fabric-store/purchase-orders/:purchaseOrderId/edit",
		name: "fabric-purchase-order-edit",
		component: FabricPurchaseOrderEditorPage,
	},
	{
		path: "/fabric-store/purchase-orders/:purchaseOrderId",
		name: "fabric-purchase-order",
		component: FabricPurchaseOrder,
	},
	{
		path: "/cut-panel-store/delivery-challans",
		name: "cut-panel-delivery-challans",
		component: CutPanelStoreSection,
		props: { section: "delivery_challans" },
	},
	{
		path: "/cut-panel-store/delivery-challans/:deliveryChallanId",
		name: "cut-panel-delivery-challan",
		component: FabricDeliveryChallan,
		props: { backTo: "/cut-panel-store/delivery-challans", backLabel: "Delivery Challans", viewRouteName: "cut-panel-delivery-challan" },
	},

	{
		path: "/cut-panel-store/goods-received-notes",
		name: "cut-panel-goods-received-notes",
		component: CutPanelStoreSection,
		props: { section: "goods_received_notes" },
	},
	{
		path: "/cut-panel-store/goods-received-notes/:goodsReceivedNoteId",
		name: "cut-panel-goods-received-note",
		component: FabricGoodsReceivedNote,
		props: { backTo: "/cut-panel-store/goods-received-notes", backLabel: "Goods Received Notes", viewRouteName: "cut-panel-goods-received-note" },
	},

	...departmentDocumentRoutes("fabric", "Fabric Store", ["/fabric-store/delivery-challans", "/fabric-store/goods-received-notes"], { pages: false }),
	{
		path: "/fabric-store/delivery-challans/new",
		name: "fabric-delivery-challan-new",
		component: FabricDeliveryChallan,
	},
	{
		path: "/fabric-store/delivery-challans/:deliveryChallanId/edit",
		name: "fabric-delivery-challan-edit",
		component: FabricDeliveryChallan,
	},
	{
		path: "/fabric-store/delivery-challans/:deliveryChallanId",
		name: "fabric-delivery-challan",
		component: FabricDeliveryChallan,
	},
	{
		path: "/fabric-store/goods-received-notes/new",
		name: "fabric-goods-received-note-new",
		component: FabricGoodsReceivedNote,
	},
	{
		path: "/fabric-store/goods-received-notes/:goodsReceivedNoteId/edit",
		name: "fabric-goods-received-note-edit",
		component: FabricGoodsReceivedNote,
	},
	{
		path: "/fabric-store/goods-received-notes/:goodsReceivedNoteId",
		name: "fabric-goods-received-note",
		component: FabricGoodsReceivedNote,
	},
	{
		path: "/accessory-store/work-orders",
		name: "accessory-work-orders",
		component: FabricStoreSection,
		props: {
			section: "work_orders",
			storeName: "Accessory Store",
			basePath: "/accessory-store",
			workOrderViewRouteName: "accessory-work-order",
			workOrderNewRouteName: "accessory-work-order-new",
		},
	},
	{
		path: "/accessory-store/purchase-orders",
		name: "accessory-purchase-orders",
		component: FabricStoreSection,
		props: {
			section: "purchase_orders",
			storeName: "Accessory Store",
			basePath: "/accessory-store",
			purchaseOrderViewRouteName: "accessory-purchase-order",
			purchaseOrderNewRouteName: "accessory-purchase-order-new",
		},
	},
	{
		path: "/accessory-store/stock-transfers",
		name: "accessory-stock-transfers",
		component: FabricStoreSection,
		props: { section: "stock_transfers", storeName: "Accessory Store", basePath: "/accessory-store" },
	},
	{
		path: "/accessory-store/item-conversions",
		name: "accessory-item-conversions",
		component: FabricStoreSection,
		props: { section: "item_conversions", storeName: "Accessory Store", basePath: "/accessory-store" },
	},
	{
		path: "/accessory-store/reports",
		name: "accessory-reports",
		component: FabricStoreSection,
		props: { section: "reports", storeName: "Accessory Store", basePath: "/accessory-store" },
	},
	{
		path: "/accessory-store/excel-sticker-prints",
		name: "accessory-excel-stickers",
		component: CutPanelStoreSection,
		props: { section: "excel_stickers", backTo: "/accessory-store", backLabel: "Accessory Store" },
	},
	{
		path: "/accessory-store/work-orders/new",
		name: "accessory-work-order-new",
		component: FabricWorkOrderEditorPage,
		props: {
			backTo: "/accessory-store/work-orders",
			backLabel: "Work Orders",
			listRouteName: "accessory-work-orders",
			viewRouteName: "accessory-work-order",
		},
	},
	{
		path: "/accessory-store/work-orders/:workOrderId/edit",
		name: "accessory-work-order-edit",
		component: FabricWorkOrderEditorPage,
		props: {
			backTo: "/accessory-store/work-orders",
			backLabel: "Work Orders",
			listRouteName: "accessory-work-orders",
			viewRouteName: "accessory-work-order",
		},
	},
	{
		path: "/accessory-store/work-orders/:workOrderId",
		name: "accessory-work-order",
		component: FabricWorkOrder,
		props: {
			backTo: "/accessory-store/work-orders",
			backLabel: "Work Orders",
			viewRouteName: "accessory-work-order",
			newRouteName: "accessory-work-order-new",
			editRouteName: "accessory-work-order-edit",
		},
	},
	{
		path: "/accessory-store/purchase-orders/new",
		name: "accessory-purchase-order-new",
		component: FabricPurchaseOrderEditorPage,
		props: {
			backTo: "/accessory-store/purchase-orders",
			backLabel: "Purchase Orders",
			listRouteName: "accessory-purchase-orders",
			viewRouteName: "accessory-purchase-order",
		},
	},
	{
		path: "/accessory-store/purchase-orders/:purchaseOrderId/edit",
		name: "accessory-purchase-order-edit",
		component: FabricPurchaseOrderEditorPage,
		props: {
			backTo: "/accessory-store/purchase-orders",
			backLabel: "Purchase Orders",
			listRouteName: "accessory-purchase-orders",
			viewRouteName: "accessory-purchase-order",
		},
	},
	{
		path: "/accessory-store/purchase-orders/:purchaseOrderId",
		name: "accessory-purchase-order",
		component: FabricPurchaseOrder,
		props: {
			backTo: "/accessory-store/purchase-orders",
			backLabel: "Purchase Orders",
			viewRouteName: "accessory-purchase-order",
			newRouteName: "accessory-purchase-order-new",
			editRouteName: "accessory-purchase-order-edit",
		},
	},
	...materialRequestPages(ACCESSORY_MATERIAL_REQUEST_ROUTES),
	...departmentDocumentRoutes("accessory", "Accessory Store", ["/accessory-store/delivery-challans", "/accessory-store/goods-received-notes"], { pages: false }),
	{
		path: "/accessory-store/delivery-challans/new",
		name: "accessory-delivery-challan-new",
		component: FabricDeliveryChallan,
		props: { backTo: "/accessory-store/work-orders", backLabel: "Work Orders", viewRouteName: "accessory-delivery-challan", duplicateRouteName: "accessory-delivery-challan-new" },
	},
	{
		path: "/accessory-store/delivery-challans/:deliveryChallanId/edit",
		name: "accessory-delivery-challan-edit",
		component: FabricDeliveryChallan,
		props: { backTo: "/accessory-store/work-orders", backLabel: "Work Orders", viewRouteName: "accessory-delivery-challan", duplicateRouteName: "accessory-delivery-challan-new" },
	},
	{
		path: "/accessory-store/delivery-challans/:deliveryChallanId",
		name: "accessory-delivery-challan",
		component: FabricDeliveryChallan,
		props: { backTo: "/accessory-store/work-orders", backLabel: "Work Orders", viewRouteName: "accessory-delivery-challan", duplicateRouteName: "accessory-delivery-challan-new" },
	},
	{
		path: "/accessory-store/goods-received-notes/new",
		name: "accessory-goods-received-note-new",
		component: FabricGoodsReceivedNote,
		props: { backTo: "/accessory-store/work-orders", backLabel: "Work Orders", viewRouteName: "accessory-goods-received-note", duplicateRouteName: "accessory-goods-received-note-new" },
	},
	{
		path: "/accessory-store/goods-received-notes/:goodsReceivedNoteId/edit",
		name: "accessory-goods-received-note-edit",
		component: FabricGoodsReceivedNote,
		props: { backTo: "/accessory-store/work-orders", backLabel: "Work Orders", viewRouteName: "accessory-goods-received-note", duplicateRouteName: "accessory-goods-received-note-new" },
	},
	{
		path: "/accessory-store/goods-received-notes/:goodsReceivedNoteId",
		name: "accessory-goods-received-note",
		component: FabricGoodsReceivedNote,
		props: { backTo: "/accessory-store/work-orders", backLabel: "Work Orders", viewRouteName: "accessory-goods-received-note", duplicateRouteName: "accessory-goods-received-note-new" },
	},
	{
		path: "/purchase/purchase-orders",
		name: "purchase-purchase-orders",
		component: FabricStoreSection,
		props: {
			section: "purchase_orders",
			storeName: "Purchase",
			basePath: "/purchase",
			purchaseOrderViewRouteName: "purchase-purchase-order",
			purchaseOrderNewRouteName: "purchase-purchase-order-new",
		},
	},
	...departmentDocumentRoutes("purchase", "Purchase", [null, "/purchase/goods-received-notes"]),
	{ path: "/purchase/po-material-requests", name: PURCHASE_ROUTES.poMaterialRequests, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestsList.vue"), props: { poMaterialRequestRoutes: PURCHASE_PO_MATERIAL_REQUEST_ROUTES } },
	{ path: "/purchase/po-material-requests/new", name: PURCHASE_ROUTES.poMaterialRequestNew, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestPage.vue"), props: { poMaterialRequestRoutes: PURCHASE_PO_MATERIAL_REQUEST_ROUTES } },
	{ path: "/purchase/po-material-requests/:requestId", name: PURCHASE_ROUTES.poMaterialRequest, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestPage.vue"), props: idProps("requestId", { poMaterialRequestRoutes: PURCHASE_PO_MATERIAL_REQUEST_ROUTES }) },
	{ path: "/purchase/lots", name: PURCHASE_ROUTES.lots, component: LotsList },
	{ path: "/purchase/lots/new", name: PURCHASE_ROUTES.lotNew, component: LotEditorPage },
	{ path: "/purchase/lots/:lotId", name: PURCHASE_ROUTES.lot, component: LotPage, props: true },
	{ path: "/purchase/lots/:lotId/edit", name: PURCHASE_ROUTES.lotEdit, component: LotEditorPage, props: true },
	{
		path: "/purchase/production-orders", name: PURCHASE_ROUTES.productionOrders, component: SalesSection,
		props: { backTo: "/purchase", backLabel: "Purchase", viewRouteName: PURCHASE_ROUTES.productionOrder, newRouteName: PURCHASE_ROUTES.productionOrderNew, eyebrow: "Purchase" },
	},
	{
		path: "/purchase/production-orders/new", name: PURCHASE_ROUTES.productionOrderNew, component: ProductionOrderEditorPage,
		props: { backTo: "/purchase/production-orders", backLabel: "Production Orders", viewRouteName: PURCHASE_ROUTES.productionOrder },
	},
	{
		path: "/purchase/production-orders/:productionOrderId/edit", name: PURCHASE_ROUTES.productionOrderEdit, component: ProductionOrderEditorPage,
		props: idProps("productionOrderId", { backTo: "/purchase/production-orders", backLabel: "Production Orders", viewRouteName: PURCHASE_ROUTES.productionOrder }),
	},
	{
		path: "/purchase/production-orders/:productionOrderId", name: PURCHASE_ROUTES.productionOrder, component: ProductionOrder,
		props: { backTo: "/purchase/production-orders", backLabel: "Production Orders", viewRouteName: PURCHASE_ROUTES.productionOrder, transferViewRouteName: PURCHASE_ROUTES.productionOrder, editRouteName: PURCHASE_ROUTES.productionOrderEdit, listRouteName: PURCHASE_ROUTES.productionOrders },
	},
	{
		path: "/planning/cutting-plans", name: PLANNING_ROUTES.cuttingPlans, component: CuttingPlans,
		props: { backTo: "/planning", backLabel: "Planning", viewRouteName: PLANNING_ROUTES.cuttingPlan, newRouteName: PLANNING_ROUTES.cuttingPlanNew },
	},
	{
		path: "/planning/cutting-plans/new", name: PLANNING_ROUTES.cuttingPlanNew, component: CuttingPlanEditorPage,
		props: { backTo: "/planning/cutting-plans", backLabel: "Cutting Plans", viewRouteName: PLANNING_ROUTES.cuttingPlan },
	},
	{
		path: "/planning/cutting-plans/:cuttingPlanId", name: PLANNING_ROUTES.cuttingPlan, component: CuttingPlan,
		props: { backTo: "/planning/cutting-plans", backLabel: "Cutting Plans" },
	},
	{
		path: "/planning/sewing-plans", name: PLANNING_ROUTES.sewingPlans, component: SewingPlans,
		props: { backTo: "/planning", backLabel: "Planning" },
	},
	{
		path: "/planning/finishing-plans", name: PLANNING_ROUTES.finishingPlans, component: FinishingPlans,
		props: { backTo: "/planning", backLabel: "Planning", viewRouteName: PLANNING_ROUTES.finishingPlan },
	},
	{
		path: "/planning/finishing-plans/:finishingPlanId", name: PLANNING_ROUTES.finishingPlan, component: FinishingPlan,
		props: { backTo: "/planning/finishing-plans", backLabel: "Finishing Plans" },
	},
	{ path: "/planning/lots", name: PLANNING_ROUTES.lots, component: PlanningLotsList },
	{ path: "/planning/lots/:lotId", name: PLANNING_ROUTES.lot, component: PlanningLotPage, props: true },
	{ path: "/planning/lots/:lotId/edit", name: PLANNING_ROUTES.lotEdit, component: PlanningLotEditorPage, props: true },
	{ path: "/planning/item-production-details", name: PLANNING_ROUTES.ipds, component: IpdList, props: { ipdRoutes: PLANNING_IPD_ROUTES } },
	{ path: "/planning/item-production-details/new", name: PLANNING_ROUTES.ipdNew, component: IpdEditorPage, props: { ipdRoutes: PLANNING_IPD_ROUTES } },
	{ path: "/planning/item-production-details/:ipdId", name: PLANNING_ROUTES.ipd, component: IpdPage, props: idProps("ipdId", { ipdRoutes: PLANNING_IPD_ROUTES }) },
	{ path: "/planning/item-production-details/:ipdId/edit", name: PLANNING_ROUTES.ipdEdit, component: IpdEditorPage, props: idProps("ipdId", { ipdRoutes: PLANNING_IPD_ROUTES }) },
	{ path: "/planning/process-costs", name: PLANNING_ROUTES.processCosts, component: ProcessCostsList, props: { processCostRoutes: PLANNING_PROCESS_COST_ROUTES } },
	{ path: "/planning/process-costs/new", name: PLANNING_ROUTES.processCostNew, component: ProcessCostEditorPage, props: { processCostRoutes: PLANNING_PROCESS_COST_ROUTES } },
	{ path: "/planning/process-costs/:processCostId", name: PLANNING_ROUTES.processCost, component: ProcessCostPage, props: idProps("processCostId", { processCostRoutes: PLANNING_PROCESS_COST_ROUTES }) },
	{ path: "/planning/process-costs/:processCostId/edit", name: PLANNING_ROUTES.processCostEdit, component: ProcessCostEditorPage, props: idProps("processCostId", { processCostRoutes: PLANNING_PROCESS_COST_ROUTES }) },
	{
		path: "/planning/production-orders", name: PLANNING_ROUTES.productionOrders, component: SalesSection,
		props: { backTo: "/planning", backLabel: "Planning", viewRouteName: PLANNING_ROUTES.productionOrder, newRouteName: PLANNING_ROUTES.productionOrderNew },
	},
	{
		path: "/planning/production-orders/new", name: PLANNING_ROUTES.productionOrderNew, component: ProductionOrderEditorPage,
		props: { backTo: "/planning/production-orders", backLabel: "Production Orders", viewRouteName: PLANNING_ROUTES.productionOrder },
	},
	{
		path: "/planning/production-orders/:productionOrderId/edit", name: PLANNING_ROUTES.productionOrderEdit, component: ProductionOrderEditorPage,
		props: idProps("productionOrderId", { backTo: "/planning/production-orders", backLabel: "Production Orders", viewRouteName: PLANNING_ROUTES.productionOrder }),
	},
	{
		path: "/planning/production-orders/:productionOrderId", name: PLANNING_ROUTES.productionOrder, component: ProductionOrder,
		props: { backTo: "/planning/production-orders", backLabel: "Production Orders", viewRouteName: PLANNING_ROUTES.productionOrder, editRouteName: PLANNING_ROUTES.productionOrderEdit, listRouteName: PLANNING_ROUTES.productionOrders, showTimeAndAction: true },
	},
	{
		path: "/planning/work-orders", name: PLANNING_ROUTES.workOrders, component: FabricStoreSection,
		props: { section: "work_orders", storeName: "Planning", basePath: "/planning", workOrderViewRouteName: PLANNING_ROUTES.workOrder, workOrderNewRouteName: PLANNING_ROUTES.workOrderNew },
	},
	{
		path: "/planning/work-orders/new", name: PLANNING_ROUTES.workOrderNew, component: FabricWorkOrderEditorPage,
		props: { backTo: "/planning/work-orders", backLabel: "Work Orders", listRouteName: PLANNING_ROUTES.workOrders, viewRouteName: PLANNING_ROUTES.workOrder },
	},
	{
		path: "/planning/work-orders/:workOrderId/edit", name: PLANNING_ROUTES.workOrderEdit, component: FabricWorkOrderEditorPage,
		props: { backTo: "/planning/work-orders", backLabel: "Work Orders", listRouteName: PLANNING_ROUTES.workOrders, viewRouteName: PLANNING_ROUTES.workOrder },
	},
	{
		path: "/planning/work-orders/:workOrderId", name: PLANNING_ROUTES.workOrder, component: FabricWorkOrder,
		props: { backTo: "/planning/work-orders", backLabel: "Work Orders", viewRouteName: PLANNING_ROUTES.workOrder, newRouteName: PLANNING_ROUTES.workOrderNew, editRouteName: PLANNING_ROUTES.workOrderEdit, processCostViewRouteName: PLANNING_ROUTES.processCost },
	},
	...departmentDocumentRoutes("planning", "Planning", ["/planning/delivery-challans", "/planning/goods-received-notes"]),
	{
		path: "/planning/stock-transfers", name: PLANNING_ROUTES.stockTransfers, component: FabricStoreSection,
		props: { section: "stock_transfers", storeName: "Planning", basePath: "/planning" },
	},
	{
		path: "/planning/rework-details", name: PLANNING_ROUTES.reworkDetails, component: FinishingReworkDetails,
		props: { backTo: "/planning", backLabel: "Planning" },
	},
	{
		path: "/planning/purchase-orders", name: PLANNING_ROUTES.purchaseOrders, component: FabricStoreSection,
		props: { section: "purchase_orders", storeName: "Planning", basePath: "/planning", purchaseOrderViewRouteName: PLANNING_ROUTES.purchaseOrder },
	},
	{
		path: "/planning/purchase-orders/:purchaseOrderId", name: PLANNING_ROUTES.purchaseOrder, component: FabricPurchaseOrder,
		props: { backTo: "/planning/purchase-orders", backLabel: "Purchase Orders", viewRouteName: PLANNING_ROUTES.purchaseOrder },
	},
	{
		path: "/planning/box-sticker-prints", name: PLANNING_ROUTES.boxStickers, component: CutPanelStoreSection,
		props: { section: "box_stickers", backTo: "/planning", backLabel: "Planning", ...PLANNING_BOX_STICKER_PAGES },
	},
	...boxStickerPrintPages("/planning/box-sticker-prints", PLANNING_BOX_STICKER_PAGES),
	{ path: "/planning/bulk-close", name: PLANNING_ROUTES.bulkClose, component: PlanningBulkClose },
	{ path: "/planning/time-and-action-update", name: PLANNING_ROUTES.timeAndActionUpdate, component: PlanningTimeAndActionUpdate },
	{ path: "/planning/time-and-action", name: PLANNING_ROUTES.timeAndActionSheet, component: PlanningTimeAndActionSheet },
	{ path: "/planning/action-masters", name: PLANNING_ROUTES.actionMasters, component: PlanningActionMasters, props: { kind: "master" } },
	{ path: "/planning/action-masters/new", name: PLANNING_ROUTES.actionMasterNew, component: PlanningActionMasterPage, props: { kind: "master" } },
	{ path: "/planning/action-masters/:documentName", name: PLANNING_ROUTES.actionMaster, component: PlanningActionMasterPage, props: (route) => ({ kind: "master", documentName: route.params.documentName }) },
	{ path: "/planning/action-master-templates", name: PLANNING_ROUTES.actionMasterTemplates, component: PlanningActionMasters, props: { kind: "template" } },
	{ path: "/planning/action-master-templates/new", name: PLANNING_ROUTES.actionMasterTemplateNew, component: PlanningActionMasterPage, props: { kind: "template" } },
	{ path: "/planning/action-master-templates/:documentName", name: PLANNING_ROUTES.actionMasterTemplate, component: PlanningActionMasterPage, props: (route) => ({ kind: "template", documentName: route.params.documentName }) },
	{ path: "/planning/product-seasons", name: PLANNING_ROUTES.productSeasons, component: () => import("../departments/planning/product-season/ProductSeasonsList.vue") },
	{ path: "/planning/product-seasons/new", name: PLANNING_ROUTES.productSeasonNew, component: () => import("../departments/planning/product-season/ProductSeasonPage.vue") },
	{ path: "/planning/product-seasons/:seasonId", name: PLANNING_ROUTES.productSeason, component: () => import("../departments/planning/product-season/ProductSeasonPage.vue"), props: true },
	{ path: "/planning/reports", name: PLANNING_ROUTES.reports, component: PlanningReports },
	{ path: "/planning/dashboard", name: PLANNING_ROUTES.dashboard, component: PlanningDashboard },
	{ path: "/merch/item-production-details", name: MERCH_ROUTES.ipds, component: IpdList },
	{ path: "/merch/lots", name: MERCH_ROUTES.lots, component: MerchLotsList },
	{ path: "/merch/lots/new", name: MERCH_ROUTES.lotNew, component: MerchLotEditorPage },
	...LOT_TIME_AND_ACTION_DEPARTMENTS.map((department) => ({
		path: `/${department}/lots/time-and-action-update`, name: `${department}-lot-time-and-action-update`, component: PlanningTimeAndActionUpdate,
		props: { backTo: `/${department}/lots`, backLabel: "Lots" },
	})),
	{ path: "/merch/lots/:lotId", name: MERCH_ROUTES.lot, component: MerchLotPage, props: true },
	{ path: "/merch/lots/:lotId/edit", name: MERCH_ROUTES.lotEdit, component: MerchLotEditorPage, props: true },
	{ path: "/merch/po-material-requests", name: MERCH_ROUTES.poMaterialRequests, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestsList.vue"), props: { poMaterialRequestRoutes: MERCH_PO_MATERIAL_REQUEST_ROUTES } },
	{ path: "/merch/po-material-requests/new", name: MERCH_ROUTES.poMaterialRequestNew, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestPage.vue"), props: { poMaterialRequestRoutes: MERCH_PO_MATERIAL_REQUEST_ROUTES } },
	{ path: "/merch/po-material-requests/:requestId", name: MERCH_ROUTES.poMaterialRequest, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestPage.vue"), props: idProps("requestId", { poMaterialRequestRoutes: MERCH_PO_MATERIAL_REQUEST_ROUTES }) },
	{ path: "/merch-pd/lots", name: MERCH_PD_ROUTES.lots, component: MerchPdLotsList },
	{ path: "/merch-pd/lots/new", name: MERCH_PD_ROUTES.lotNew, component: MerchPdLotEditorPage },
	{ path: "/merch-pd/lots/:lotId", name: MERCH_PD_ROUTES.lot, component: MerchPdLotPage, props: true },
	{ path: "/merch-pd/lots/:lotId/edit", name: MERCH_PD_ROUTES.lotEdit, component: MerchPdLotEditorPage, props: true },
	{ path: "/merch-pd/po-material-requests", name: MERCH_PD_ROUTES.poMaterialRequests, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestsList.vue"), props: { poMaterialRequestRoutes: MERCH_PD_PO_MATERIAL_REQUEST_ROUTES } },
	{ path: "/merch-pd/po-material-requests/new", name: MERCH_PD_ROUTES.poMaterialRequestNew, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestPage.vue"), props: { poMaterialRequestRoutes: MERCH_PD_PO_MATERIAL_REQUEST_ROUTES } },
	{ path: "/merch-pd/po-material-requests/:requestId", name: MERCH_PD_ROUTES.poMaterialRequest, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestPage.vue"), props: idProps("requestId", { poMaterialRequestRoutes: MERCH_PD_PO_MATERIAL_REQUEST_ROUTES }) },
	...workOrderAssignmentPages(),
	{ path: "/merch-purchase/lots", name: MERCH_PURCHASE_ROUTES.lots, component: MerchPurchaseLotsList },
	{ path: "/merch-purchase/lots/new", name: MERCH_PURCHASE_ROUTES.lotNew, component: MerchPurchaseLotEditorPage },
	{ path: "/merch-purchase/lots/:lotId", name: MERCH_PURCHASE_ROUTES.lot, component: MerchPurchaseLotPage, props: true },
	{ path: "/merch-purchase/lots/:lotId/edit", name: MERCH_PURCHASE_ROUTES.lotEdit, component: MerchPurchaseLotEditorPage, props: true },
	{ path: "/merch-purchase/po-material-requests", name: MERCH_PURCHASE_ROUTES.poMaterialRequests, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestsList.vue"), props: { poMaterialRequestRoutes: MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES } },
	{ path: "/merch-purchase/po-material-requests/new", name: MERCH_PURCHASE_ROUTES.poMaterialRequestNew, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestPage.vue"), props: { poMaterialRequestRoutes: MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES } },
	{ path: "/merch-purchase/po-material-requests/:requestId", name: MERCH_PURCHASE_ROUTES.poMaterialRequest, component: () => import("../departments/merch-purchase/po-material-request/PoMaterialRequestPage.vue"), props: idProps("requestId", { poMaterialRequestRoutes: MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES }) },
	{ path: "/merch-purchase/item-attribute-values", name: MERCH_PURCHASE_ROUTES.itemAttributeValues, component: () => import("../departments/merch-purchase/item-attribute-value/ItemAttributeValuesList.vue") },
	{ path: "/merch-purchase/item-attribute-values/new", name: MERCH_PURCHASE_ROUTES.itemAttributeValueNew, component: () => import("../departments/merch-purchase/item-attribute-value/ItemAttributeValuePage.vue") },
	{ path: "/merch-purchase/item-attribute-values/:valueId", name: MERCH_PURCHASE_ROUTES.itemAttributeValue, component: () => import("../departments/merch-purchase/item-attribute-value/ItemAttributeValuePage.vue"), props: true },
	{ path: "/accounts/lots", name: ACCOUNTS_ROUTES.lots, component: AccountsLotsList },
	{ path: "/accounts/lots/new", name: ACCOUNTS_ROUTES.lotNew, component: AccountsLotEditorPage },
	{ path: "/accounts/lots/:lotId", name: ACCOUNTS_ROUTES.lot, component: AccountsLotPage, props: true },
	{ path: "/accounts/lots/:lotId/edit", name: ACCOUNTS_ROUTES.lotEdit, component: AccountsLotEditorPage, props: true },
	{ path: "/quality/lots", name: QUALITY_ROUTES.lots, component: QualityLotsList },
	{ path: "/quality/lots/:lotId", name: QUALITY_ROUTES.lot, component: QualityLotPage, props: true },
	{ path: "/quality/lots/:lotId/edit", name: QUALITY_ROUTES.lotEdit, component: QualityLotEditorPage, props: true },
	{ path: "/merch/reports", name: MERCH_ROUTES.reports, component: MerchReports },
	{ path: "/merch-purchase/reports", name: "merch-purchase-reports", component: MerchReports, props: { department: "merch-purchase" } },
	{ path: "/merch/item-production-details/new", name: MERCH_ROUTES.ipdNew, component: IpdEditorPage },
	{ path: "/merch/item-production-details/:ipdId", name: MERCH_ROUTES.ipd, component: IpdPage, props: true },
	{ path: "/merch/item-production-details/:ipdId/edit", name: MERCH_ROUTES.ipdEdit, component: IpdEditorPage, props: true },
	{
		path: "/merch/production-orders", name: MERCH_ROUTES.productionOrders, component: SalesSection,
		props: { backTo: "/merch", backLabel: "Merch", viewRouteName: MERCH_ROUTES.productionOrder, newRouteName: MERCH_ROUTES.productionOrderNew, initialStatus: "PPO Request", eyebrow: "Merch" },
	},
	{
		path: "/merch/production-orders/new", name: MERCH_ROUTES.productionOrderNew, component: ProductionOrderEditorPage,
		props: { backTo: "/merch/production-orders", backLabel: "Production Orders", viewRouteName: MERCH_ROUTES.productionOrder },
	},
	{
		path: "/merch/production-orders/:productionOrderId/edit", name: MERCH_ROUTES.productionOrderEdit, component: ProductionOrderEditorPage,
		props: idProps("productionOrderId", { backTo: "/merch/production-orders", backLabel: "Production Orders", viewRouteName: MERCH_ROUTES.productionOrder }),
	},
	{
		path: "/merch/production-orders/:productionOrderId", name: MERCH_ROUTES.productionOrder, component: ProductionOrder,
		props: { backTo: "/merch/production-orders", backLabel: "Production Orders", viewRouteName: MERCH_ROUTES.productionOrder, transferViewRouteName: MERCH_ROUTES.productionOrder, editRouteName: MERCH_ROUTES.productionOrderEdit, listRouteName: MERCH_ROUTES.productionOrders, showTimeAndAction: true, timeAndActionUpdateRouteName: "merch-lot-time-and-action-update" },
	},
	{
		path: "/merch/work-orders", name: MERCH_ROUTES.workOrders, component: FabricStoreSection,
		props: { section: "work_orders", storeName: "Merch", basePath: "/merch", workOrderViewRouteName: MERCH_ROUTES.workOrder, workOrderNewRouteName: MERCH_ROUTES.workOrderNew },
	},
	{
		path: "/merch/work-orders/new", name: MERCH_ROUTES.workOrderNew, component: FabricWorkOrderEditorPage,
		props: { backTo: "/merch/work-orders", backLabel: "Work Orders", listRouteName: MERCH_ROUTES.workOrders, viewRouteName: MERCH_ROUTES.workOrder },
	},
	{
		path: "/merch/work-orders/:workOrderId/edit", name: MERCH_ROUTES.workOrderEdit, component: FabricWorkOrderEditorPage,
		props: { backTo: "/merch/work-orders", backLabel: "Work Orders", listRouteName: MERCH_ROUTES.workOrders, viewRouteName: MERCH_ROUTES.workOrder },
	},
	{
		path: "/merch/work-orders/:workOrderId", name: MERCH_ROUTES.workOrder, component: FabricWorkOrder,
		props: { backTo: "/merch/work-orders", backLabel: "Work Orders", viewRouteName: MERCH_ROUTES.workOrder, newRouteName: MERCH_ROUTES.workOrderNew, editRouteName: MERCH_ROUTES.workOrderEdit, processCostViewRouteName: MERCH_ROUTES.processCost },
	},
	{
		path: "/merch/cutting-plans", name: MERCH_ROUTES.cuttingPlans, component: CuttingPlans,
		props: { backTo: "/merch", backLabel: "Merch", viewRouteName: MERCH_ROUTES.cuttingPlan, newRouteName: MERCH_ROUTES.cuttingPlanNew },
	},
	{
		path: "/merch/cutting-plans/new", name: MERCH_ROUTES.cuttingPlanNew, component: CuttingPlanEditorPage,
		props: { backTo: "/merch/cutting-plans", backLabel: "Cutting Plans", viewRouteName: MERCH_ROUTES.cuttingPlan },
	},
	{
		path: "/merch/cutting-plans/:cuttingPlanId", name: MERCH_ROUTES.cuttingPlan, component: CuttingPlan,
		props: { backTo: "/merch/cutting-plans", backLabel: "Cutting Plans" },
	},
	...departmentDocumentRoutes("merch", "Merch", ["/merch/delivery-challans", "/merch/goods-received-notes"]),
	{
		path: "/merch/bill-tracking", name: MERCH_ROUTES.billTrackings, component: BillTrackings,
		props: { backTo: "/merch", backLabel: "Merch", eyebrow: "Merch", viewRouteName: MERCH_ROUTES.billTracking, newRouteName: MERCH_ROUTES.billTrackingNew },
	},
	{
		path: "/merch/bill-tracking/new", name: MERCH_ROUTES.billTrackingNew, component: BillTrackingEditorPage,
		props: { basePath: "/merch/bill-tracking", viewRouteName: MERCH_ROUTES.billTracking, listRouteName: MERCH_ROUTES.billTrackings },
	},
	{
		path: "/merch/bill-tracking/:billTrackingId/edit", name: MERCH_ROUTES.billTrackingEdit, component: BillTrackingEditorPage,
		props: idProps("billTrackingId", { basePath: "/merch/bill-tracking", viewRouteName: MERCH_ROUTES.billTracking, listRouteName: MERCH_ROUTES.billTrackings }),
	},
	{
		path: "/merch/bill-tracking/:billTrackingId", name: MERCH_ROUTES.billTracking, component: BillTracking,
		props: idProps("billTrackingId", { backTo: "/merch/bill-tracking", backLabel: "Bill Tracking", listRouteName: MERCH_ROUTES.billTrackings, editRouteName: MERCH_ROUTES.billTrackingEdit, purchaseInvoiceNewRouteName: MERCH_ROUTES.purchaseInvoiceNew, purchaseInvoiceViewRouteName: MERCH_ROUTES.purchaseInvoice }),
	},
	{
		path: "/merch/purchase-invoices", name: MERCH_ROUTES.purchaseInvoices, component: PurchaseInvoices,
		props: { backTo: "/merch", backLabel: "Merch", eyebrow: "Merch", viewRouteName: MERCH_ROUTES.purchaseInvoice, newRouteName: MERCH_ROUTES.purchaseInvoiceNew },
	},
	{
		path: "/merch/purchase-invoices/new", name: MERCH_ROUTES.purchaseInvoiceNew, component: PurchaseInvoiceEditorPage,
		props: { basePath: "/merch/purchase-invoices", viewRouteName: MERCH_ROUTES.purchaseInvoice, listRouteName: MERCH_ROUTES.purchaseInvoices },
	},
	{
		path: "/merch/purchase-invoices/:purchaseInvoiceId/edit", name: MERCH_ROUTES.purchaseInvoiceEdit, component: PurchaseInvoiceEditorPage,
		props: idProps("purchaseInvoiceId", { basePath: "/merch/purchase-invoices", viewRouteName: MERCH_ROUTES.purchaseInvoice, listRouteName: MERCH_ROUTES.purchaseInvoices }),
	},
	{
		path: "/merch/purchase-invoices/:purchaseInvoiceId", name: MERCH_ROUTES.purchaseInvoice, component: PurchaseInvoice,
		props: idProps("purchaseInvoiceId", { backTo: "/merch/purchase-invoices", backLabel: "Purchase Invoices", listRouteName: MERCH_ROUTES.purchaseInvoices, editRouteName: MERCH_ROUTES.purchaseInvoiceEdit }),
	},
	{ path: "/merch/process-costs", name: MERCH_ROUTES.processCosts, component: ProcessCostsList },
	{ path: "/merch/process-costs/new", name: MERCH_ROUTES.processCostNew, component: ProcessCostEditorPage },
	{ path: "/merch/process-costs/:processCostId", name: MERCH_ROUTES.processCost, component: ProcessCostPage, props: true },
	{ path: "/merch/process-costs/:processCostId/edit", name: MERCH_ROUTES.processCostEdit, component: ProcessCostEditorPage, props: true },
	{ path: "/merch/suppliers", name: MERCH_ROUTES.suppliers, component: SuppliersList },
	{ path: "/merch/suppliers/new", name: MERCH_ROUTES.supplierNew, component: SupplierPage },
	{ path: "/merch/suppliers/:supplierId", name: MERCH_ROUTES.supplier, component: SupplierPage, props: true },
	{ path: "/merch/laysheet-grammage-approvals", name: MERCH_ROUTES.laysheetGrammageApprovals, component: LaySheetGrammageApprovals },
	{
		path: "/purchase/items",
		name: PURCHASE_ROUTES.items,
		component: ItemsList,
	},
	{
		path: "/purchase/items/new",
		name: PURCHASE_ROUTES.itemNew,
		component: ItemEditorPage,
	},
	{
		path: "/purchase/items/:itemId/edit",
		name: PURCHASE_ROUTES.itemEdit,
		component: ItemEditorPage,
		props: true,
	},
	{
		path: "/purchase/items/:itemId",
		name: PURCHASE_ROUTES.item,
		component: ItemPage,
		props: true,
	},
	{
		path: "/purchase/item-prices",
		name: PURCHASE_ROUTES.itemPrices,
		component: ItemPricesList,
	},
	{
		path: "/purchase/item-prices/new",
		name: PURCHASE_ROUTES.itemPriceNew,
		component: ItemPriceEditor,
	},
	{
		path: "/purchase/item-prices/:priceId/edit",
		name: PURCHASE_ROUTES.itemPriceEdit,
		component: ItemPriceEditor,
		props: true,
	},
	{
		path: "/purchase/item-prices/:priceId",
		name: PURCHASE_ROUTES.itemPrice,
		component: ItemPricePage,
		props: true,
	},
	{
		path: "/purchase/bill-tracking", name: PURCHASE_ROUTES.billTrackings, component: BillTrackings,
		props: { backTo: "/purchase", backLabel: "Purchase", eyebrow: "Purchase", viewRouteName: PURCHASE_ROUTES.billTracking, newRouteName: PURCHASE_ROUTES.billTrackingNew },
	},
	{
		path: "/purchase/bill-tracking/new", name: PURCHASE_ROUTES.billTrackingNew, component: BillTrackingEditorPage,
		props: { basePath: "/purchase/bill-tracking", viewRouteName: PURCHASE_ROUTES.billTracking, listRouteName: PURCHASE_ROUTES.billTrackings },
	},
	{
		path: "/purchase/bill-tracking/:billTrackingId/edit", name: PURCHASE_ROUTES.billTrackingEdit, component: BillTrackingEditorPage,
		props: idProps("billTrackingId", { basePath: "/purchase/bill-tracking", viewRouteName: PURCHASE_ROUTES.billTracking, listRouteName: PURCHASE_ROUTES.billTrackings }),
	},
	{
		path: "/purchase/bill-tracking/:billTrackingId", name: PURCHASE_ROUTES.billTracking, component: BillTracking,
		props: idProps("billTrackingId", { backTo: "/purchase/bill-tracking", backLabel: "Bill Tracking", listRouteName: PURCHASE_ROUTES.billTrackings, editRouteName: PURCHASE_ROUTES.billTrackingEdit, purchaseInvoiceNewRouteName: PURCHASE_ROUTES.purchaseInvoiceNew, purchaseInvoiceViewRouteName: PURCHASE_ROUTES.purchaseInvoice }),
	},
	{
		path: "/purchase/purchase-invoices", name: PURCHASE_ROUTES.purchaseInvoices, component: PurchaseInvoices,
		props: { backTo: "/purchase", backLabel: "Purchase", eyebrow: "Purchase", viewRouteName: PURCHASE_ROUTES.purchaseInvoice, newRouteName: PURCHASE_ROUTES.purchaseInvoiceNew },
	},
	{
		path: "/purchase/purchase-invoices/new", name: PURCHASE_ROUTES.purchaseInvoiceNew, component: PurchaseInvoiceEditorPage,
		props: { basePath: "/purchase/purchase-invoices", viewRouteName: PURCHASE_ROUTES.purchaseInvoice, listRouteName: PURCHASE_ROUTES.purchaseInvoices },
	},
	{
		path: "/purchase/purchase-invoices/:purchaseInvoiceId/edit", name: PURCHASE_ROUTES.purchaseInvoiceEdit, component: PurchaseInvoiceEditorPage,
		props: idProps("purchaseInvoiceId", { basePath: "/purchase/purchase-invoices", viewRouteName: PURCHASE_ROUTES.purchaseInvoice, listRouteName: PURCHASE_ROUTES.purchaseInvoices }),
	},
	{
		path: "/purchase/purchase-invoices/:purchaseInvoiceId", name: PURCHASE_ROUTES.purchaseInvoice, component: PurchaseInvoice,
		props: idProps("purchaseInvoiceId", { backTo: "/purchase/purchase-invoices", backLabel: "Purchase Invoices", listRouteName: PURCHASE_ROUTES.purchaseInvoices, editRouteName: PURCHASE_ROUTES.purchaseInvoiceEdit }),
	},
	{
		path: "/purchase/stock-transfers",
		name: "purchase-stock-transfers",
		component: FabricStoreSection,
		props: { section: "stock_transfers", storeName: "Purchase", basePath: "/purchase" },
	},
	{
		path: "/purchase/item-conversions",
		name: "purchase-item-conversions",
		component: FabricStoreSection,
		props: { section: "item_conversions", storeName: "Purchase", basePath: "/purchase" },
	},
	{
		path: "/purchase/box-sticker-prints",
		name: "purchase-box-stickers",
		component: CutPanelStoreSection,
		props: { section: "box_stickers", backTo: "/purchase", backLabel: "Purchase", ...PURCHASE_BOX_STICKER_PAGES },
	},
	...boxStickerPrintPages("/purchase/box-sticker-prints", PURCHASE_BOX_STICKER_PAGES),
	{
		path: "/purchase/excel-sticker-prints",
		name: "purchase-excel-stickers",
		component: CutPanelStoreSection,
		props: { section: "excel_stickers", backTo: "/purchase", backLabel: "Purchase" },
	},
	{
		path: "/purchase/reports",
		name: "purchase-reports",
		component: FabricStoreSection,
		props: {
			section: "reports",
			storeName: "Purchase",
			basePath: "/purchase",
			reportKeys: ["stock_balance", "purchase_order_itemwise", "lot_cut_quantity"],
		},
	},
	{
		path: "/purchase/purchase-orders/new",
		name: "purchase-purchase-order-new",
		component: FabricPurchaseOrderEditorPage,
		props: {
			backTo: "/purchase/purchase-orders",
			backLabel: "Purchase Orders",
			listRouteName: "purchase-purchase-orders",
			viewRouteName: "purchase-purchase-order",
		},
	},
	{
		path: "/purchase/purchase-orders/:purchaseOrderId/edit",
		name: "purchase-purchase-order-edit",
		component: FabricPurchaseOrderEditorPage,
		props: {
			backTo: "/purchase/purchase-orders",
			backLabel: "Purchase Orders",
			listRouteName: "purchase-purchase-orders",
			viewRouteName: "purchase-purchase-order",
		},
	},
	{
		path: "/purchase/purchase-orders/:purchaseOrderId",
		name: "purchase-purchase-order",
		component: FabricPurchaseOrder,
		props: {
			backTo: "/purchase/purchase-orders",
			backLabel: "Purchase Orders",
			viewRouteName: "purchase-purchase-order",
			newRouteName: "purchase-purchase-order-new",
			editRouteName: "purchase-purchase-order-edit",
		},
	},
	{
		path: "/document-unavailable",
		name: "document-unavailable",
		component: DocumentUnavailable,
	},
	{
		path: "/accounts/purchase-invoices",
		name: "accounts-purchase-invoices",
		component: PurchaseInvoices,
	},
	{
		path: "/accounts/purchase-invoices/new",
		name: "accounts-purchase-invoice-new",
		component: PurchaseInvoiceEditorPage,
	},
	{
		path: "/accounts/purchase-invoices/:purchaseInvoiceId/edit",
		name: "accounts-purchase-invoice-edit",
		component: PurchaseInvoiceEditorPage,
		props: true,
	},
	{
		path: "/accounts/purchase-invoices/:purchaseInvoiceId",
		name: "accounts-purchase-invoice",
		component: PurchaseInvoice,
		props: true,
	},
	{
		path: "/accounts/bill-tracking", name: ACCOUNTS_ROUTES.billTrackings, component: BillTrackings,
		props: { backTo: "/accounts", backLabel: "Accounts", eyebrow: "Accounts", viewRouteName: ACCOUNTS_ROUTES.billTracking, newRouteName: ACCOUNTS_ROUTES.billTrackingNew },
	},
	{
		path: "/accounts/bill-tracking/new", name: ACCOUNTS_ROUTES.billTrackingNew, component: BillTrackingEditorPage,
		props: { basePath: "/accounts/bill-tracking", viewRouteName: ACCOUNTS_ROUTES.billTracking, listRouteName: ACCOUNTS_ROUTES.billTrackings },
	},
	{
		path: "/accounts/bill-tracking/:billTrackingId/edit", name: ACCOUNTS_ROUTES.billTrackingEdit, component: BillTrackingEditorPage,
		props: idProps("billTrackingId", { basePath: "/accounts/bill-tracking", viewRouteName: ACCOUNTS_ROUTES.billTracking, listRouteName: ACCOUNTS_ROUTES.billTrackings }),
	},
	{
		path: "/accounts/bill-tracking/:billTrackingId", name: ACCOUNTS_ROUTES.billTracking, component: BillTracking,
		props: idProps("billTrackingId", { backTo: "/accounts/bill-tracking", backLabel: "Bill Tracking", listRouteName: ACCOUNTS_ROUTES.billTrackings, editRouteName: ACCOUNTS_ROUTES.billTrackingEdit, purchaseInvoiceNewRouteName: "accounts-purchase-invoice-new", purchaseInvoiceViewRouteName: "accounts-purchase-invoice" }),
	},
	{
		path: "/accounts/reports",
		name: "accounts-reports",
		component: AccountsReports,
	},
	{
		path: "/hr/bill-tracking",
		name: "hr-bill-trackings",
		component: BillTrackings,
	},
	{
		path: "/hr/bill-tracking/new",
		name: "hr-bill-tracking-new",
		component: BillTrackingEditorPage,
	},
	{
		path: "/hr/bill-tracking/:billTrackingId/edit",
		name: "hr-bill-tracking-edit",
		component: BillTrackingEditorPage,
		props: true,
	},
	{
		path: "/hr/bill-tracking/:billTrackingId",
		name: "hr-bill-tracking",
		component: BillTracking,
		props: true,
	},
	{
		path: "/hr/reports",
		name: "hr-reports",
		component: HrReports,
	},
	{
		path: "/hr/payroll-process",
		name: "hr-payroll-process",
		component: WeeklyEmployeeReportPage,
	},
	{
		path: "/hr/payroll-process/list",
		name: "hr-payroll-process-list",
		component: PayrollProcessesListPage,
	},
	{
		path: "/hr/payroll-process/:processId",
		name: "hr-payroll-process-doc",
		component: PayrollProcessPage,
		props: true,
	},
	{
		path: LAYOUT_UNAVAILABLE_PATH,
		name: "not-in-your-layout",
		component: DocumentUnavailable,
		meta: { layoutUnavailable: true },
	},
	{
		path: NO_PERMISSION_PATH,
		name: "no-permission",
		component: DocumentUnavailable,
		meta: { permissionDenied: true },
	},
	{
		path: "/:pathMatch(.*)*",
		component: DocumentUnavailable,
	},
]

const router = createRouter({
	history: createWebHistory("/web/"),
	routes,
})

let chunkReloadTarget = null
router.beforeEach((to) => {
	chunkReloadTarget = to
	return getLockedRedirect(to) || getPermissionRedirect(to)
})
router.afterEach(() => { chunkReloadTarget = null })

export function reloadRouteChunk(to = chunkReloadTarget || router.currentRoute.value) {
	return reloadChunkTarget(router.resolve(to).href)
}

router.onError((error, to) => {
	if (isChunkLoadError(error)) reloadRouteChunk(to)
})

export default router

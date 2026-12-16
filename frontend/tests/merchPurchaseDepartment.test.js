import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import vm from "node:vm"
import { createMemoryHistory, createRouter } from "vue-router"
import { ACCOUNTS_ROUTES } from "../src/departments/accounts/accountsViews.js"

import { combinedDeskReports, departmentDeskReports } from "../src/components/reports/deskReportConfig.js"
import { merchPurchaseLauncherItems } from "../src/departments/merch-purchase/merchPurchaseViews.js"
import { MERCH_PO_MATERIAL_REQUEST_ROUTES, MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES, MERCH_PD_PO_MATERIAL_REQUEST_ROUTES, PURCHASE_PO_MATERIAL_REQUEST_ROUTES } from "../src/departments/merch-purchase/po-material-request/poMaterialRequestViews.js"
import { MERCH_ROUTES, merchLauncherItems, visibleMerchLauncherItems } from "../src/departments/merch/merchViews.js"
import { PD_ROUTES } from "../src/departments/pd/pdViews.js"
import { PLANNING_ROUTES } from "../src/departments/planning/planningViews.js"
import { PURCHASE_ROUTES, PURCHASE_STORE_WORKSPACE_KEYS, purchaseLauncherItems } from "../src/departments/purchase/purchaseViews.js"
import { departments, getWorkspacePaths } from "../src/departments/registry.js"
import { MERCH_PD_ROUTES } from "../src/departments/merch-pd/merchPdRoutes.js"
import { MERCH_PURCHASE_ROUTES } from "../src/departments/merch-purchase/merchPurchaseRoutes.js"
import { QUALITY_ROUTES } from "../src/departments/quality/qualityRoutes.js"
import { getLockedDepartment, getLockedRedirect, isLockedExit, isWorkspaceInLayout, LAYOUT_UNAVAILABLE_PATH } from "../src/router/departmentLock.js"
import { canOpenList, getPermissionRedirect, NO_PERMISSION_PATH } from "../src/router/listPermission.js"
import { webDocumentPath } from "../src/router/webDocumentRoutes.js"
import { lockedDepartment } from "./helpers/layout.js"

const source = (path) => readFileSync(new URL(path, import.meta.url), "utf8")
const items = merchPurchaseLauncherItems()
const locked = lockedDepartment("merch-purchase", items.map((item) => item.key))
const notInLayout = (from) => ({ path: LAYOUT_UNAVAILABLE_PATH, query: { from }, replace: true })

function loadRouter() {
	const routerSource = source("../src/router/index.js").replace(/^import .*\n/gm, "")
		.replace(/export function /g, "function ").replace("export default router", "globalThis.router = router")
	const context = { ACCOUNTS_ROUTES, departments, PD_ROUTES, PURCHASE_ROUTES, PLANNING_ROUTES, MERCH_ROUTES, MERCH_PD_ROUTES, MERCH_PURCHASE_ROUTES, QUALITY_ROUTES, LAYOUT_UNAVAILABLE_PATH,
		createRouter, createWebHistory: () => createMemoryHistory("/web/"), getLockedRedirect: () => undefined, getPermissionRedirect: () => undefined, NO_PERMISSION_PATH }
	vm.runInNewContext(routerSource, context)
	return context.router
}

test("Merch & Purchase combines every Merch and Purchase card once", () => {
	const keys = items.map((item) => item.key)
	assert.deepEqual(keys, ["lots", "item_production_details", "production_orders", "work_orders", "delivery_challans", "goods_received_notes", "bulk_work_orders", "fabric_bills", "cutting_plans", "process_costs", "po_material_requests", "bill_tracking", "purchase_invoices", "suppliers", "laysheet_grammage_approvals", "items", "item_prices", "purchase_orders", "stock_transfers", "item_conversions", "box_stickers", "excel_stickers", "item_attribute_values", "reports"])
	assert.equal(new Set(keys).size, keys.length)
	for (const key of [...merchLauncherItems(), ...purchaseLauncherItems()].map((item) => item.key).concat(PURCHASE_STORE_WORKSPACE_KEYS)) assert.ok(keys.includes(key), key)
	assert.deepEqual(items.filter((item) => item.label === "Lot").map((item) => item.to), ["/merch-purchase/lots"])
	assert.equal(items.find((item) => item.key === "reports").to, "/merch-purchase/reports")
	assert.equal(items.find((item) => item.key === "purchase_orders").to, "/purchase/purchase-orders")
	assert.equal(items.find((item) => item.key === "po_material_requests").to, "/merch-purchase/po-material-requests")
})

test("the department combines Merch and Purchase sections in the registry", () => {
	const department = departments.find((item) => item.key === "merch-purchase")
	assert.equal(department.label, "Merch & Purchase")
	assert.deepEqual(department.combines, ["merch", "purchase"])
	const paths = getWorkspacePaths(department)
	assert.deepEqual(paths.lots, ["/merch-purchase/lots", "/merch/lots", "/purchase/lots"])
	assert.deepEqual(paths.reports, ["/merch-purchase/reports", "/merch/reports", "/purchase/reports"])
	assert.deepEqual(getLockedDepartment({ ui_config: { meta: { render_mode: "Registered Experience", experience_key: "merch-purchase" } } }).workspaces, Object.keys(paths))
})

test("a Merch & Purchase layout opens every combined card, list and create flow", () => {
	const router = loadRouter()
	for (const item of items) {
		assert.ok(isWorkspaceInLayout(item, locked), item.to)
		assert.notEqual(router.resolve(item.to).matched.length, 0, item.to)
		assert.equal(getLockedRedirect(router.resolve(item.to), locked), undefined, item.to)
	}
	for (const path of ["/merch-purchase", "/merch/lots/new", "/purchase/purchase-orders/new", "/merch/production-orders/new", "/purchase/items/new", "/purchase/item-prices/new", "/merch/item-production-details/new", "/merch/lots/LOT-1", "/purchase/lots"]) {
		assert.equal(getLockedRedirect(router.resolve(path), locked), undefined, path)
	}
	assert.equal(router.resolve("/merch-purchase/reports").name, "merch-purchase-reports")
	assert.deepEqual(JSON.parse(JSON.stringify(router.resolve("/merch-purchase/reports").matched.at(-1).props.default)), { department: "merch-purchase" })
})

test("all departments register PO Material Request list, new and view routes with their route config", () => {
	const router = loadRouter()
	for (const routes of [MERCH_PO_MATERIAL_REQUEST_ROUTES, MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES, MERCH_PD_PO_MATERIAL_REQUEST_ROUTES, PURCHASE_PO_MATERIAL_REQUEST_ROUTES]) {
		const list = router.resolve(routes.listPath)
		assert.equal(list.name, routes.list)
		assert.equal(router.resolve(`${routes.listPath}/new`).name, routes.new)
		assert.equal(router.resolve(`${routes.listPath}/REQ-1`).name, routes.view)
		assert.deepEqual(JSON.parse(JSON.stringify(list.matched.at(-1).props.default.poMaterialRequestRoutes)), routes)
		assert.deepEqual(JSON.parse(JSON.stringify(router.resolve(`${routes.listPath}/new`).matched.at(-1).props.default.poMaterialRequestRoutes)), routes)
		const view = router.resolve(`${routes.listPath}/REQ-1`)
		assert.deepEqual(JSON.parse(JSON.stringify(view.matched.at(-1).props.default(view).poMaterialRequestRoutes)), routes)
	}
})

test("the workspaces page and the combined landings open Merch & Purchase; other departments stay closed", () => {
	const router = loadRouter()
	for (const path of ["/", "/merch", "/purchase"]) assert.deepEqual(getLockedRedirect(router.resolve(path), locked), { path: "/merch-purchase", replace: true }, path)
	for (const path of ["/sales", "/sales/production-orders", "/fabric-store/purchase-orders", "/accounts/purchase-invoices", "/planning/lots"]) {
		assert.deepEqual(getLockedRedirect(router.resolve(path), locked), notInLayout(path), path)
	}
	assert.equal(isLockedExit("/merch", locked), false)
	assert.equal(isLockedExit("/purchase", locked), false)
	assert.equal(isLockedExit("/", locked), true)
	assert.equal(isLockedExit("/sales", locked), true)
	const narrow = lockedDepartment("merch-purchase", ["lots"])
	assert.deepEqual(getLockedRedirect(router.resolve("/purchase/purchase-orders"), narrow), notInLayout("/purchase/purchase-orders"))
	assert.equal(getLockedRedirect(router.resolve("/merch/lots"), narrow), undefined)
})

test("cards and list URLs for unreadable DocTypes are hidden from the combined department", () => {
	const boot = { user: { name: "merch@example.com", can_read: ["SD YRP Lot", "Item", "YRP Item Price", "YRP Production Order"] } }
	const card = items.find((item) => item.key === "purchase_orders")
	assert.equal(canOpenList(card.to, boot), false)
	assert.equal(canOpenList(items.find((item) => item.key === "lots").to, boot), true)
	assert.deepEqual(getPermissionRedirect({ path: card.to, fullPath: card.to, params: {} }, boot), {
		path: NO_PERMISSION_PATH, query: { doctype: "Purchase Order", from: card.to }, replace: true,
	})
	const sections = Object.fromEntries(items.map((item) => [item.key, { can_read: item.key !== "items" }]))
	assert.deepEqual(visibleMerchLauncherItems(sections, items).map((item) => item.key), items.map((item) => item.key).filter((key) => key !== "items"))
	assert.deepEqual(visibleMerchLauncherItems({}, items), [])
})

test("the combined Reports page lists Merch and Purchase desk reports once each", () => {
	const capabilities = Object.fromEntries(["grn_report", "grn_summary", "dc_report", "stock_entry_report", "stock_reconciliation_report", "stock_update_report", "purchase_order_log", "lot_purchase_summary", "purchase_order_itemwise"].map((key) => [key, { can_read: true }]))
	const tabs = combinedDeskReports(["merch", "purchase"], capabilities).map((tab) => tab.value)
	assert.equal(new Set(tabs).size, tabs.length)
	assert.deepEqual(new Set(tabs), new Set([...departmentDeskReports("merch", capabilities), ...departmentDeskReports("purchase", capabilities)].map((tab) => tab.value)))
	assert.ok(tabs.includes("grn-report") && tabs.includes("lot-purchase-summary"))
	const page = source("../src/departments/merch/MerchReports.vue")
	const catalog = source("../src/departments/departmentReports.js")
	assert.match(page, /"merch-purchase": getMerchPurchaseCapabilities/)
	assert.match(catalog, /"merch-purchase": \["merch", "purchase"\]/)
	assert.match(catalog, /key: "stock_balance"/)
	assert.match(catalog, /key: "lot_cut_quantity"/)
	assert.match(page, /merchReportTabs\(props\.department, reports\.value\)/)
})

test("Purchase shows Vendor Bill Tracking once, with routes and record links kept inside Purchase", () => {
	const card = purchaseLauncherItems().find((item) => item.key === "bill_tracking")
	assert.deepEqual([card.label, card.to], ["Vendor Bill Tracking", "/purchase/bill-tracking"])
	assert.deepEqual(items.filter((item) => item.key === "bill_tracking").map((item) => item.to), ["/merch/bill-tracking"])
	const router = loadRouter()
	for (const [path, name] of [["/purchase/bill-tracking", PURCHASE_ROUTES.billTrackings], ["/purchase/bill-tracking/new", PURCHASE_ROUTES.billTrackingNew], ["/purchase/bill-tracking/BT-1", PURCHASE_ROUTES.billTracking], ["/purchase/bill-tracking/BT-1/edit", PURCHASE_ROUTES.billTrackingEdit]]) {
		assert.equal(router.resolve(path).name, name, path)
	}
	assert.equal(webDocumentPath("YRP Bill Tracking", "BT/1", "/web/purchase/bill-tracking"), "/web/purchase/bill-tracking/BT%2F1")
	const boot = { user: { name: "purchase@example.com", can_read: ["SD YRP Lot"] } }
	assert.equal(canOpenList(card.to, boot), false)
	assert.equal(canOpenList(card.to, { user: { name: "purchase@example.com", can_read: ["YRP Bill Tracking"] } }), true)
	const purchaseLocked = lockedDepartment("purchase", ["bill_tracking"])
	assert.equal(getLockedRedirect(router.resolve("/purchase/bill-tracking/BT-1"), purchaseLocked), undefined)
})

test("Purchase Bill Tracking creates and shows Purchase Invoices inside Purchase", () => {
	const card = purchaseLauncherItems().find((item) => item.key === "purchase_invoices")
	assert.deepEqual([card.label, card.to], ["Purchase Invoice", "/purchase/purchase-invoices"])
	const router = loadRouter()
	for (const [path, name] of [["/purchase/purchase-invoices", PURCHASE_ROUTES.purchaseInvoices], ["/purchase/purchase-invoices/new", PURCHASE_ROUTES.purchaseInvoiceNew], ["/purchase/purchase-invoices/PI-1", PURCHASE_ROUTES.purchaseInvoice], ["/purchase/purchase-invoices/PI-1/edit", PURCHASE_ROUTES.purchaseInvoiceEdit]]) {
		assert.equal(router.resolve(path).name, name, path)
	}
	const billTracking = router.resolve("/purchase/bill-tracking/BT-1")
	const billTrackingProps = billTracking.matched.at(-1).props.default(billTracking)
	assert.equal(router.resolve({ name: billTrackingProps.purchaseInvoiceNewRouteName }).path, "/purchase/purchase-invoices/new")
	assert.equal(router.resolve({ name: billTrackingProps.purchaseInvoiceViewRouteName, params: { purchaseInvoiceId: "PI-1" } }).path, "/purchase/purchase-invoices/PI-1")
	assert.deepEqual(JSON.parse(JSON.stringify(router.resolve("/purchase/purchase-invoices/new").matched.at(-1).props.default)), {
		basePath: "/purchase/purchase-invoices", viewRouteName: PURCHASE_ROUTES.purchaseInvoice, listRouteName: PURCHASE_ROUTES.purchaseInvoices,
	})
	assert.equal(webDocumentPath("YRP Purchase Invoice", "PI/1", "/web/purchase/bill-tracking/BT-1"), "/web/purchase/purchase-invoices/PI%2F1")
	const override = { ui_config: { meta: { render_mode: "Registered Experience", experience_key: "purchase", department_layout: "Purchase" }, department_workspaces: { purchase: { layout: "Purchase", sections: [{ label: "Purchase", cards: ["purchase:bill_tracking"] }] } } } }
	for (const department of [lockedDepartment("purchase", ["bill_tracking"]), getLockedDepartment(override)]) {
		for (const path of ["/purchase/purchase-invoices/new?bill_tracking=BT-1", "/purchase/purchase-invoices/PI-1", "/purchase/purchase-invoices/PI-1/edit"]) {
			assert.equal(getLockedRedirect(router.resolve(path), department), undefined, path)
		}
	}
	assert.equal(getLockedRedirect(router.resolve("/purchase/purchase-invoices"), lockedDepartment("purchase", ["purchase_invoices"])), undefined)
})

test("Merch and Merch & Purchase open Cutting Plan lists, records and the editor inside Merch", () => {
	const router = loadRouter()
	const merchLocked = lockedDepartment("merch", ["cutting_plans"])
	for (const launcher of [merchLauncherItems(), items]) {
		const card = launcher.find((item) => item.key === "cutting_plans")
		assert.deepEqual([card.label, card.to], ["Cutting Plan", "/merch/cutting-plans"])
	}
	for (const [path, name] of [["/merch/cutting-plans", MERCH_ROUTES.cuttingPlans], ["/merch/cutting-plans/new", MERCH_ROUTES.cuttingPlanNew], ["/merch/cutting-plans/CP-1", MERCH_ROUTES.cuttingPlan]]) {
		const route = router.resolve(path)
		assert.equal(route.name, name, path)
		for (const department of [merchLocked, locked]) assert.equal(getLockedRedirect(route, department), undefined, path)
	}
	assert.deepEqual(JSON.parse(JSON.stringify(router.resolve("/merch/cutting-plans").matched.at(-1).props.default)), {
		backTo: "/merch", backLabel: "Merch", viewRouteName: MERCH_ROUTES.cuttingPlan, newRouteName: MERCH_ROUTES.cuttingPlanNew,
	})
	assert.equal(webDocumentPath("SD YRP Cutting Plan", "CP/1", "/web/merch/lots/LOT-1"), "/web/merch/cutting-plans/CP%2F1")
	assert.equal(canOpenList("/merch/cutting-plans", { user: { name: "merch@example.com", can_read: ["SD YRP Lot"] } }), false)
	assert.deepEqual(getLockedRedirect(router.resolve("/planning/cutting-plans"), merchLocked), notInLayout("/planning/cutting-plans"))
})

import { h } from "vue"

import { getDepartmentWorkspace } from "./workspace/departmentWorkspaces.js"

/** Saved Layout Builder landing for department `key`, bound to it so the module sidebar renders the same cards on its section pages. */
const configuredLanding = (key) => import("./workspace/ConfiguredWorkspace.vue").then((module) => ({ name: "ConfiguredDepartmentWorkspace", render: () => h(module.default, { departmentKey: key }) }))

/** Department landing page: the Layout Builder sections when its built-in layout is overridden, else `load`. */
const landing = (key, load) => () => (getDepartmentWorkspace(key) ? configuredLanding(key) : load())

/** /web departments. `sections` maps each launcher workspace key to the route segment(s) under `path` it owns; `combines` adds the sections of other departments, limited to `combinedSections` when set. */
export const departments = [
	{
		key: "cutting",
		label: "Cutting",
		shortLabel: "CT",
		path: "/cutting",
		sections: { "cutting-plans": "plans", "cutting-orders": "orders", "bulk-lay-sheets": "bulk-lay-sheets", "lay-sheet-planner": "lay-sheet-planner", "stock-transfers": "stock-transfers", "work-entry": "work-entry", "rate-list": "rate-list", reports: "reports" },
		component: landing("cutting", () => import("./Cutting.vue")),
	},
	{
		key: "fabric-store",
		label: "Fabric Store",
		shortLabel: "FS",
		path: "/fabric-store",
		sections: { work_orders: ["work-orders", "delivery-challans", "goods-received-notes"], material_requests: "material-requests", fabric_bills: "fabric-bills", delivery_challans: "delivery-challans", goods_received_notes: "goods-received-notes", purchase_orders: ["purchase-orders", "goods-received-notes"], stock_transfers: "stock-transfers", item_conversions: "item-conversions", reports: "reports" },
		component: landing("fabric-store", () => import("./FabricStore.vue")),
	},
	{
		key: "cut-panel-store",
		label: "Cut Panel Store",
		shortLabel: "CP",
		path: "/cut-panel-store",
		sections: { delivery_challans: "delivery-challans", goods_received_notes: "goods-received-notes", movements: "movements", work_orders: "work-orders", cut_bundle_edits: "cut-bundle-edits", box_stickers: "box-sticker-prints", excel_stickers: "excel-sticker-prints", reports: "reports" },
		component: landing("cut-panel-store", () => import("./CutPanelStore.vue")),
	},
	{
		key: "accessory-store",
		label: "Accessory Store",
		shortLabel: "AS",
		path: "/accessory-store",
		sections: { work_orders: ["work-orders", "delivery-challans", "goods-received-notes"], material_requests: "material-requests", delivery_challans: "delivery-challans", goods_received_notes: "goods-received-notes", purchase_orders: ["purchase-orders", "goods-received-notes"], stock_transfers: "stock-transfers", item_conversions: "item-conversions", excel_stickers: "excel-sticker-prints", reports: "reports" },
		component: landing("accessory-store", () => import("./AccessoryStore.vue")),
	},
	{
		key: "sewing",
		label: "Sewing",
		shortLabel: "SW",
		path: "/sewing",
		sections: { plans: "plans", finishing_plans: "finishing-plans", work_orders: ["work-orders", "delivery-challans", "goods-received-notes"], delivery_challans: "delivery-challans", goods_received_notes: "goods-received-notes", stock_transfers: "stock-transfers", reports: "reports", attendance: "attendance" },
		component: landing("sewing", () => import("./Sewing.vue")),
	},
	{
		key: "ie",
		label: "IE",
		shortLabel: "IE",
		path: "/ie",
		sections: { ob: "ob", line_allocation: "line-allocation", hourly: "hourly", npt: "npt", reports: "reports" },
		component: landing("ie", () => import("./IE.vue")),
	},
	{
		key: "finishing",
		label: "Finishing",
		shortLabel: "FN",
		path: "/finishing",
		sections: { plans: "plans", sewing_plans: "sewing-plans", reports: "reports", rework_details: "rework-details", dispatches: "dispatches", work_orders: "work-orders", work_entry: "work-entry", rate_list: "rate-list", delivery_challans: "delivery-challans", goods_received_notes: "goods-received-notes" },
		component: landing("finishing", () => import("./Finishing.vue")),
	},
	{
		key: "quality",
		label: "Quality",
		shortLabel: "QA",
		path: "/quality",
		combines: ["planning", "merch", "pd", "accounts"],
		combinedSections: ["cutting_plans", "lots", "sewing_plans", "finishing_plans", "process_costs", "products", "lotwise_item_profits", "debits"],
		sections: { lots: "lots", inspections: "inspections", work_orders: "work-orders", delivery_challans: "delivery-challans", goods_received_notes: "goods-received-notes", reports: "reports" },
		component: landing("quality", () => import("./Quality.vue")),
	},
	{
		key: "merch",
		label: "Merch",
		shortLabel: "MR",
		path: "/merch",
		sections: { lots: "lots", item_production_details: "item-production-details", production_orders: "production-orders", work_orders: "work-orders", bulk_work_orders: "bulk-work-orders", fabric_bills: "fabric-bills", delivery_challans: "delivery-challans", goods_received_notes: "goods-received-notes", cutting_plans: "cutting-plans", process_costs: "process-costs", po_material_requests: "po-material-requests", bill_tracking: "bill-tracking", purchase_invoices: "purchase-invoices", suppliers: "suppliers", laysheet_grammage_approvals: "laysheet-grammage-approvals", reports: "reports" },
		component: landing("merch", () => import("./Merch.vue")),
	},
	{
		key: "purchase",
		label: "Purchase",
		shortLabel: "PU",
		path: "/purchase",
		sections: { lots: "lots", production_orders: "production-orders", items: "items", item_prices: "item-prices", bill_tracking: ["bill-tracking", "purchase-invoices"], purchase_invoices: "purchase-invoices", po_material_requests: "po-material-requests", fabric_bills: "fabric-bills", goods_received_notes: "goods-received-notes", purchase_orders: "purchase-orders", stock_transfers: "stock-transfers", item_conversions: "item-conversions", box_stickers: "box-sticker-prints", excel_stickers: "excel-sticker-prints", reports: "reports" },
		component: landing("purchase", () => import("./Purchase.vue")),
	},
	{
		key: "merch-purchase",
		label: "Merch & Purchase",
		shortLabel: "MP",
		path: "/merch-purchase",
		combines: ["merch", "purchase"],
		sections: { lots: "lots", po_material_requests: "po-material-requests", item_attribute_values: "item-attribute-values", reports: "reports" },
		component: landing("merch-purchase", () => import("./MerchPurchase.vue")),
	},
	{
		key: "merch-pd",
		label: "Merch PD",
		shortLabel: "MD",
		path: "/merch-pd",
		combines: ["merch", "purchase", "pd"],
		combinedSections: ["lots", "item_production_details", "purchase_orders", "bill_tracking", "lotwise_item_profits", "po_material_requests", "work_order_assignments"],
		sections: { lots: "lots", po_material_requests: "po-material-requests", work_order_assignments: "work-order-assignments" },
		component: landing("merch-pd", () => import("./MerchPd.vue")),
	},
	{
		key: "sales",
		label: "Sales",
		shortLabel: "SA",
		path: "/sales",
		sections: { production_orders: "production-orders", item_prices: "item-prices", reports: "reports" },
		component: landing("sales", () => import("./Sales.vue")),
	},
	{
		key: "planning",
		label: "Planning",
		shortLabel: "PL",
		path: "/planning",
		sections: { dashboard: "dashboard", cutting_plans: "cutting-plans", sewing_plans: "sewing-plans", finishing_plans: "finishing-plans", lots: "lots", item_production_details: "item-production-details", process_costs: "process-costs", time_and_action_update: "time-and-action-update", time_and_action_sheet: "time-and-action", action_masters: "action-masters", action_master_templates: "action-master-templates", production_orders: "production-orders", work_orders: "work-orders", bulk_close: "bulk-close", delivery_challans: "delivery-challans", goods_received_notes: "goods-received-notes", dispatches: "dispatches", stock_transfers: "stock-transfers", rework_details: "rework-details", purchase_orders: "purchase-orders", box_stickers: "box-sticker-prints", product_seasons: "product-seasons", reports: "reports" },
		component: landing("planning", () => import("./Planning.vue")),
	},
	{
		key: "pd",
		label: "PD",
		shortLabel: "PD",
		path: "/pd",
		sections: { products: "products", product_releases: "product-releases", lotwise_item_profits: "lotwise-item-profits", lay_sheet_planner: "lay-sheet-planner" },
		component: landing("pd", () => import("./PD.vue")),
	},
	{
		key: "accounts",
		label: "Accounts",
		shortLabel: "AC",
		path: "/accounts",
		combines: ["merch", "pd"],
		combinedSections: ["lots", "process_costs", "lotwise_item_profits"],
		sections: { lots: "lots", debits: "debits", purchase_invoices: "purchase-invoices", bill_tracking: "bill-tracking", reports: "reports" },
		component: landing("accounts", () => import("./Accounts.vue")),
	},
	{
		key: "hr",
		label: "HR",
		shortLabel: "HR",
		path: "/hr",
		sections: { bill_tracking: "bill-tracking", payroll_process: "payroll-process", reports: "reports" },
		component: landing("hr", () => import("./HR.vue")),
	},
]

/** Route paths each workspace key of `department` owns, including the sections of the departments it combines (only `combinedSections` when set). */
export function getWorkspacePaths(department) {
	const sources = [department, ...(department.combines || []).map((key) => departments.find((item) => item.key === key))]
	const paths = {}
	for (const source of sources) {
		for (const [key, segments] of Object.entries(source.sections)) {
			if (source !== department && department.combinedSections && !department.combinedSections.includes(key)) continue
			paths[key] = [...(paths[key] || []), ...[segments].flat().map((segment) => `${source.path}/${segment}`)]
		}
	}
	return paths
}

import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import test from "node:test"
import { FilterService } from "@primevue/core/api"

import * as reportConfig from "../src/components/reports/deskReportConfig.js"
import * as reportCellLink from "../src/components/reports/reportCellLink.js"
import * as reportExport from "../src/components/reports/reportExport.js"
import * as filterState from "../src/components/reports/reportFilterState.js"
import * as reportUtils from "../src/components/reports/reportUtils.js"
import { cellAlign, reconcileReportLayout, reportCellValue } from "../src/composables/reportColumns.js"
import * as incrementalRows from "../src/composables/useIncrementalRows.js"
import * as inlineFilters from "../src/composables/useInlineFilters.js"
import * as linkTarget from "../src/utils/linkTarget.js"
import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"

const nodes = (root, type) => findNodes(root, (node) => node.type === type)
const textOf = (node) => (node.type === "comment" ? "" : (node.text || "")) + (node.children || []).map(textOf).join("")
const tick = async () => { await new Promise((done) => setImmediate(done)); await Vue.nextTick() }
const control = () => null

async function withReadable(allowed, run) {
	const previousWindow = globalThis.window
	globalThis.window = { frappe: { boot: { user: { can_read: allowed } } } }
	try {
		await run()
	} finally {
		globalThis.window = previousWindow
	}
}

function clickAnchor(anchor, overrides = {}) {
	const event = {
		button: 0, ctrlKey: false, metaKey: false, shiftKey: false, altKey: false,
		defaultPrevented: false,
		preventDefault() { this.defaultPrevented = true },
		stopPropagation() {},
		...overrides,
	}
	for (const fn of [anchor.props.onClick].flat().filter(Boolean)) fn(event)
	return event
}

const ALL_WEB_DOCTYPES = [
	"Item", "SD YRP Lot", "YRP Work Order", "Purchase Order",
	"YRP Delivery Challan", "YRP Goods Received Note", "Supplier",
	"YRP Stock Entry", "YRP Stock Reconciliation", "YRP Stock Update",
	"SD YRP Lot Transfer", "SD YRP Item Conversion", "SD YRP Cutting Plan",
	"Warehouse", "UOM", "Item Group", "Brand", "User",
	"SD YRP Sewing Plan", "YRP Received Type", "YRP Stock Ledger Entry",
]

function mountDeskReport({ reportKey, routePath = "/purchase/reports", columns, rows, activeFilters = null }) {
	const pushed = []
	const sourceColumns = Vue.ref(columns)
	const sourceRows = Vue.ref(rows)
	const component = loadComponent(resolve("frontend/src/components/reports/DeskBackedReport.vue"), {
		"vue-router": {
			useRoute: () => ({ path: routePath, query: {} }),
			useRouter: () => ({ push: (to) => pushed.push(to) }),
		},
		"../../utils/linkTarget.js": linkTarget,
		"./reportCellLink.js": reportCellLink,
		"./deskReportConfig.js": reportConfig,
		"./reportExport.js": reportExport,
		"./reportUtils.js": reportUtils,
		"primevue/button": control, "primevue/checkbox": control, "primevue/inputnumber": control, "primevue/select": control,
		"../common/DateField.vue": control, "../common/LinkField.vue": control, "../common/LinkMultiPickerField.vue": control,
		"../../api/frappe.js": { searchLinkQuery: async () => [] },
		"../../composables/useSingleOptionAutofill.js": { getSingleLocationOptions: async () => ({}) },
		"./ReportShell.vue": (_props, { slots }) => Vue.h("report-shell", slots.default?.()),
		"./ReportColumnPicker.vue": control, "./ReportRunStatus.vue": control,
		"../../composables/useIncrementalRows.js": incrementalRows,
		"../../composables/useInlineFilters.js": inlineFilters,
		"../../composables/useWebReport.js": {
			useWebReport: () => ({
				sourceColumns, sourceRows, activeFilters: Vue.ref(activeFilters),
				filtersChanged() {}, clear() {}, generate: async () => {},
			}),
		},
		"../../composables/useReportColumns.js": {
			useReportColumns: () => {
				const displayColumns = Vue.computed(() => reconcileReportLayout(sourceColumns.value, null))
				return {
					columns: displayColumns, displayColumns, rows: sourceRows,
					linkSources: Vue.ref({}), fieldsBySource: Vue.ref({}),
					loadLayout() {}, cellValue: reportCellValue, cellAlign,
				}
			},
		},
	})
	return { root: mountComponent(component, { reportKey }), pushed }
}

test("DeskBackedReport links /web DocTypes with SPA left-click and native Ctrl-click, skips excluded DocTypes and total rows", () => withReadable(ALL_WEB_DOCTYPES, async () => {
	const { root, pushed } = mountDeskReport({
		reportKey: "quality-inspection-rft",
		routePath: "/quality/reports",
		columns: [
			{ fieldname: "against_id", label: "Against ID", fieldtype: "Link", options: "YRP Work Order" },
			{ fieldname: "supplier", label: "Supplier", fieldtype: "Link", options: "Supplier" },
			{ fieldname: "lot", label: "Lot", fieldtype: "Link", options: "SD YRP Lot" },
			{ fieldname: "item", label: "Item", fieldtype: "Link", options: "Item" },
			{ fieldname: "uom", label: "UOM", fieldtype: "Link", options: "UOM" },
			{ fieldname: "warehouse", label: "Warehouse", fieldtype: "Link", options: "Warehouse" },
			{ fieldname: "sewing_plan", label: "Sewing Plan", fieldtype: "Link", options: "SD YRP Sewing Plan" },
			{ fieldname: "modified_by", label: "Modified By", fieldtype: "Link", options: "User" },
		],
		rows: [
			{
				against_id: "WO-001", supplier: "SUP-1", lot: "LOT/1", item: "STYLE-1",
				uom: "Nos", warehouse: "WH-1", sewing_plan: "SP-1", modified_by: "user@example.com",
			},
			{
				against_id: "Total", supplier: "SUP-1", lot: "LOT/1", item: "STYLE-1",
				uom: "", warehouse: "", sewing_plan: "", modified_by: "", is_total_row: true,
			},
		],
	})
	try {
		await tick()
		const bodyRows = nodes(nodes(root, "tbody")[0], "tr")
		assert.equal(bodyRows.length, 2)

		const dataLinks = nodes(bodyRows[0], "a")
		assert.deepEqual(
			dataLinks.map((a) => [textOf(a), a.props.href]),
			[
				["WO-001", "/web/quality/work-orders/WO-001"],
				["SUP-1", "/web/merch/suppliers/SUP-1"],
				["LOT/1", "/web/purchase/lots/LOT%2F1"],
				["STYLE-1", "/web/purchase/items/STYLE-1"],
			],
		)

		const leftEvent = clickAnchor(dataLinks[0])
		assert.equal(leftEvent.defaultPrevented, true)
		assert.deepEqual(pushed, ["/quality/work-orders/WO-001"])

		const ctrlEvent = clickAnchor(dataLinks[1], { ctrlKey: true })
		assert.equal(ctrlEvent.defaultPrevented, false)
		assert.equal(pushed.length, 1, "Ctrl+click leaves browser tab navigation untouched")

		const totalLinks = nodes(bodyRows[1], "a")
		assert.equal(totalLinks.length, 0, "total row cells must never be linked")
	} finally {
		root.__vue_app__.unmount()
	}
}))

test("DeskBackedReport permission-gates links when user lacks read access", () => withReadable(["Item"], async () => {
	const { root } = mountDeskReport({
		reportKey: "grn-summary",
		routePath: "/purchase/reports",
		columns: [
			{ fieldname: "lot", label: "Lot", fieldtype: "Link", options: "SD YRP Lot" },
			{ fieldname: "item_variant", label: "Item Variant", fieldtype: "Link", options: "Item" },
		],
		rows: [{ lot: "LOT-1", item_variant: "ITEM-1" }],
	})
	try {
		await tick()
		const anchors = nodes(nodes(root, "tbody")[0], "a")
		assert.deepEqual(anchors.map((a) => [textOf(a), a.props.href]), [["ITEM-1", "/web/purchase/items/ITEM-1"]])
	} finally {
		root.__vue_app__.unmount()
	}
}))

test("DeskBackedReport purchase-order-itemwise links supplier_name and delivery_location_name using hidden IDs", () => withReadable(ALL_WEB_DOCTYPES, async () => {
	const { root } = mountDeskReport({
		reportKey: "purchase-order-itemwise",
		routePath: "/purchase/reports",
		columns: [
			{ fieldname: "name", label: "PO Number", fieldtype: "Link", options: "Purchase Order" },
			{ fieldname: "supplier_name", label: "Supplier Name", fieldtype: "Data" },
			{ fieldname: "delivery_location_name", label: "Delivery Location Name", fieldtype: "Data" },
		],
		rows: [
			{ name: "PO-001", supplier: "SUP/A", supplier_name: "Apex Mills", delivery_location: "LOC/1", delivery_location_name: "Main Unit" },
			{ name: "Total", supplier: "SUP/A", supplier_name: "Apex Mills", delivery_location: "LOC/1", delivery_location_name: "Main Unit", is_total_row: true },
		],
	})
	try {
		await tick()
		const bodyRows = nodes(nodes(root, "tbody")[0], "tr")
		const links = nodes(bodyRows[0], "a")
		assert.deepEqual(
			links.map((a) => [textOf(a), a.props.href]),
			[
				["PO-001", "/web/purchase/purchase-orders/PO-001"],
				["Apex Mills", "/web/merch/suppliers/SUP%2FA"],
				["Main Unit", "/web/merch/suppliers/LOC%2F1"],
			],
		)
		assert.equal(nodes(bodyRows[1], "a").length, 0)
	} finally {
		root.__vue_app__.unmount()
	}
}))

test("DeskBackedReport purchase-audit-report splits comma-separated suppliers and preserves the Ledger link on item_variant", () => withReadable(ALL_WEB_DOCTYPES, async () => {
	const { root } = mountDeskReport({
		reportKey: "purchase-audit-report",
		routePath: "/purchase/reports",
		activeFilters: { from_date: "2026-09-01", to_date: "2026-09-30" },
		columns: [
			{ fieldname: "item_variant", label: "Item Variant", fieldtype: "Link", options: "Item" },
			{ fieldname: "warehouse", label: "Warehouse", fieldtype: "Link", options: "Warehouse" },
			{ fieldname: "suppliers", label: "Suppliers", fieldtype: "Data" },
		],
		rows: [
			{ item_variant: "FAB-RED", warehouse: "WH-MAIN", suppliers: "SUP-1, SUP-2" },
			{ item_variant: "FAB-BLUE", warehouse: "WH-MAIN", suppliers: "" },
		],
	})
	try {
		await tick()
		const bodyRows = nodes(nodes(root, "tbody")[0], "tr")
		const firstRowCells = nodes(bodyRows[0], "td")
		const variantLinks = nodes(firstRowCells[0], "a")
		assert.equal(variantLinks.length, 2)
		assert.deepEqual([textOf(variantLinks[0]), variantLinks[0].props.href], ["FAB-RED", "/web/purchase/items/FAB-RED"])
		assert.equal(textOf(variantLinks[1]), "Ledger")
		assert.match(variantLinks[1].props.href, /^\/app\/query-report\/SD%20YRP%20Stock%20Ledger\?/)
		assert.equal(nodes(firstRowCells[1], "a").length, 0, "Warehouse is excluded")

		const supplierLinks = nodes(firstRowCells[2], "a")
		assert.deepEqual(
			supplierLinks.map((a) => [textOf(a), a.props.href]),
			[
				["SUP-1", "/web/merch/suppliers/SUP-1"],
				["SUP-2", "/web/merch/suppliers/SUP-2"],
			],
		)
		assert.equal(textOf(firstRowCells[2]), "SUP-1, SUP-2")

		const secondRowSupplierCell = nodes(bodyRows[1], "td")[2]
		assert.equal(nodes(secondRowSupplierCell, "a").length, 0)
		assert.equal(textOf(secondRowSupplierCell), "—")
	} finally {
		root.__vue_app__.unmount()
	}
}))

test("DeskBackedReport links item_name on ageing reports and suppresses Warehouse-ID columns mislabeled as Supplier", () => withReadable(ALL_WEB_DOCTYPES, async () => {
	const ageing = mountDeskReport({
		reportKey: "lot-wise-stock-ageing",
		routePath: "/purchase/reports",
		columns: [
			{ fieldname: "item", label: "Item", fieldtype: "Link", options: "Item" },
			{ fieldname: "item_name", label: "Item Name", fieldtype: "Data" },
			{ fieldname: "warehouse", label: "Warehouse", fieldtype: "Link", options: "Supplier" },
		],
		rows: [{ item: "FAB-1-M", item_name: "FAB-1", warehouse: "WH-NOT-A-SUPPLIER" }],
	})
	try {
		await tick()
		assert.deepEqual(
			nodes(nodes(ageing.root, "tbody")[0], "a").map((a) => [textOf(a), a.props.href]),
			[
				["FAB-1-M", "/web/purchase/items/FAB-1-M"],
				["FAB-1", "/web/purchase/items/FAB-1"],
			],
		)
	} finally {
		ageing.root.__vue_app__.unmount()
	}

	const stockAgeing = mountDeskReport({
		reportKey: "stock-ageing",
		routePath: "/purchase/reports",
		columns: [
			{ fieldname: "item", label: "Item", fieldtype: "Link", options: "Item" },
			{ fieldname: "item_name", label: "Item Name", fieldtype: "Data" },
		],
		rows: [{ item: "FAB-2-L", item_name: "FAB-2" }],
	})
	try {
		await tick()
		assert.deepEqual(
			nodes(nodes(stockAgeing.root, "tbody")[0], "a").map((a) => [textOf(a), a.props.href]),
			[
				["FAB-2-L", "/web/purchase/items/FAB-2-L"],
				["FAB-2", "/web/purchase/items/FAB-2"],
			],
		)
	} finally {
		stockAgeing.root.__vue_app__.unmount()
	}

	const recon = mountDeskReport({
		reportKey: "stock-reconciliation-report",
		routePath: "/purchase/reports",
		columns: [
			{ fieldname: "stock_reconciliation", label: "Stock Reconciliation", fieldtype: "Link", options: "YRP Stock Reconciliation" },
			{ fieldname: "supplier", label: "Supplier", fieldtype: "Link", options: "Supplier" },
			{ fieldname: "lot", label: "Lot", fieldtype: "Link", options: "SD YRP Lot" },
		],
		rows: [{ stock_reconciliation: "SR-1", supplier: "WH-RECON-1", lot: "LOT-9" }],
	})
	try {
		await tick()
		assert.deepEqual(
			nodes(nodes(recon.root, "tbody")[0], "a").map((a) => [textOf(a), a.props.href]),
			[
				["SR-1", "/web/purchase/stock-transfers?operation=stock_reconciliation&name=SR-1"],
				["LOT-9", "/web/purchase/lots/LOT-9"],
			],
		)
	} finally {
		recon.root.__vue_app__.unmount()
	}

	const consumption = mountDeskReport({
		reportKey: "lot-consumption-report",
		routePath: "/purchase/reports",
		columns: [
			{ fieldname: "from_warehouse", label: "From Warehouse", fieldtype: "Link", options: "Supplier" },
			{ fieldname: "to_warehouse", label: "To Warehouse", fieldtype: "Link", options: "Supplier" },
			{ fieldname: "voucher_type", label: "Voucher Type", fieldtype: "Data" },
			{ fieldname: "voucher_no", label: "Voucher No", fieldtype: "Dynamic Link", options: "voucher_type" },
		],
		rows: [
			{ from_warehouse: "WH-1", to_warehouse: "SUP-DC", voucher_type: "YRP Delivery Challan", voucher_no: "DC-1" },
			{ from_warehouse: "WH-1", to_warehouse: "WH-2", voucher_type: "YRP Stock Entry", voucher_no: "STE-1" },
		],
	})
	try {
		await tick()
		const bodyRows = nodes(nodes(consumption.root, "tbody")[0], "tr")
		assert.deepEqual(
			nodes(bodyRows[0], "a").map((a) => [textOf(a), a.props.href]),
			[
				["SUP-DC", "/web/merch/suppliers/SUP-DC"],
				["DC-1", "/web/fabric-store/delivery-challans/DC-1"],
			],
		)
		assert.deepEqual(
			nodes(bodyRows[1], "a").map((a) => [textOf(a), a.props.href]),
			[["STE-1", "/web/purchase/stock-transfers?operation=stock_entry&name=STE-1"]],
		)
	} finally {
		consumption.root.__vue_app__.unmount()
	}

	const fg = mountDeskReport({
		reportKey: "fg-stock-with-lot",
		routePath: "/accounts/reports",
		columns: [
			{ fieldname: "item", label: "Item", fieldtype: "Link", options: "Item" },
			{ fieldname: "warehouse", label: "Warehouse", fieldtype: "Link", options: "Supplier" },
		],
		rows: [{ item: "FG-1", warehouse: "SUP-FG" }],
	})
	try {
		await tick()
		assert.deepEqual(
			nodes(nodes(fg.root, "tbody")[0], "a").map((a) => [textOf(a), a.props.href]),
			[
				["FG-1", "/web/purchase/items/FG-1"],
				["SUP-FG", "/web/merch/suppliers/SUP-FG"],
			],
		)
	} finally {
		fg.root.__vue_app__.unmount()
	}
}))

test("StockBalanceReport links Item, Lot dimension and user-added Link columns while preserving inward_split and skipping excluded/total rows", () => withReadable(ALL_WEB_DOCTYPES, async () => {
	const pushed = []
	const sourceColumns = Vue.ref([
		{ fieldname: "parent_item", label: "Item", fieldtype: "Link", options: "Item" },
		{ fieldname: "item", label: "Item Variant", fieldtype: "Link", options: "Item" },
		{ fieldname: "warehouse", label: "Warehouse", fieldtype: "Link", options: "Warehouse" },
		{ fieldname: "lot", label: "Lot", fieldtype: "Link", options: "SD YRP Lot" },
		{ fieldname: "received_type", label: "Received Type", fieldtype: "Link", options: "YRP Received Type" },
		{ fieldname: "inward_split", label: "Inward Date Split", fieldtype: "Data" },
		{ fieldname: "bal_qty", label: "Balance Qty", fieldtype: "Float" },
	])
	const linkedColumn = {
		key: "linked:lot:supplier", column_key: "linked:lot:supplier", kind: "linked",
		source_column: "lot", target_field: "supplier", fieldname: "supplier",
		label: "Lot · Supplier", fieldtype: "Link", options: "Supplier", visible: true, width: 120, align: "auto",
	}
	const sourceRows = Vue.ref([
		{
			parent_item: "TPL-1", item: "TPL-1-M", warehouse: "WH-1", lot: "LOT-7",
			received_type: "Accepted", inward_split: "2026-10-23: 5", bal_qty: 5,
			__linked: { lot: { supplier: "SUP-7" } },
		},
		{
			parent_item: "Total", item: "", warehouse: "", lot: "", received_type: "",
			inward_split: "", bal_qty: 5, is_total_row: true,
		},
	])
	const component = loadComponent(resolve("frontend/src/components/reports/StockBalanceReport.vue"), {
		"vue-router": {
			useRoute: () => ({ path: "/merch/reports", query: {} }),
			useRouter: () => ({ push: (to) => pushed.push(to) }),
		},
		"../../utils/linkTarget.js": linkTarget,
		"./reportCellLink.js": reportCellLink,
		"primevue/button": control, "@primevue/core/api": { FilterService },
		"../common/DateField.vue": control, "../common/LinkField.vue": control, "../common/MultiSelectField.vue": control,
		"./ReportShell.vue": (_props, { slots }) => Vue.h("report-shell", slots.default?.()),
		"./ReportColumnPicker.vue": control, "./ReportRunStatus.vue": control,
		"./reportExport.js": reportExport, "./reportFilterState.js": filterState, "./reportUtils.js": reportUtils,
		"../../api/frappe.js": { callMethod: async () => [], searchLink: async () => [] },
		"../../composables/useIncrementalRows.js": incrementalRows,
		"../../composables/useInlineFilters.js": inlineFilters,
		"../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
		"../../composables/useWebReport.js": {
			useWebReport: () => ({
				state: Vue.ref("ready"), sourceColumns, sourceRows, job: Vue.ref(null),
				activeFilters: Vue.ref(null), generate: async () => {}, filtersChanged() {}, clear() {},
			}),
		},
		"../../composables/useReportColumns.js": {
			useReportColumns: () => {
				const displayColumns = Vue.computed(() => [...reconcileReportLayout(sourceColumns.value, null), linkedColumn])
				return {
					columns: displayColumns, displayColumns, rows: sourceRows,
					linkSources: Vue.ref({}), fieldsBySource: Vue.ref({}),
					loadLayout() {}, cellValue: reportCellValue, cellAlign,
				}
			},
		},
	})
	const root = mountComponent(component)
	try {
		await tick()
		const bodyRows = nodes(nodes(root, "tbody")[0], "tr")
		const dataLinks = nodes(bodyRows[0], "a")
		assert.deepEqual(
			dataLinks.map((a) => [textOf(a), a.props.href]),
			[
				["TPL-1", "/web/purchase/items/TPL-1"],
				["TPL-1-M", "/web/purchase/items/TPL-1-M"],
				["LOT-7", "/web/merch/lots/LOT-7"],
				["SUP-7", "/web/merch/suppliers/SUP-7"],
			],
		)
		const left = clickAnchor(dataLinks[2])
		assert.equal(left.defaultPrevented, true)
		assert.deepEqual(pushed, ["/merch/lots/LOT-7"])
		const ctrl = clickAnchor(dataLinks[0], { ctrlKey: true })
		assert.equal(ctrl.defaultPrevented, false)
		assert.equal(pushed.length, 1)

		const splitSpan = nodes(bodyRows[0], "span").find((span) => span.props.class === "multiline-cell")
		assert.equal(splitSpan.text, "23-10-2026: 5")
		assert.equal(nodes(bodyRows[1], "a").length, 0, "total row cells must never be linked")
	} finally {
		root.__vue_app__.unmount()
	}
}))

test("LotCutQuantityReport links Lot, Item and department-aware Cutting Plan", () => withReadable(ALL_WEB_DOCTYPES, async () => {
	const mountLotCut = ({ routePath, canReadCuttingPlan }) => {
		const pushed = []
		let triggerPrefill = null
		const component = loadComponent(resolve("frontend/src/components/reports/LotCutQuantityReport.vue"), {
			"vue-router": {
				useRoute: () => ({ path: routePath, query: {} }),
				useRouter: () => ({ push: (to) => pushed.push(to) }),
			},
			"../../utils/linkTarget.js": linkTarget,
			"./reportCellLink.js": reportCellLink,
			"../../composables/useReportQueryPrefill.js": {
				useReportQueryPrefill(state, _fields, onPrefill) {
					triggerPrefill = () => { state.lot = ["LOT-10"]; onPrefill() }
				},
			},
			"../../api/purchaseReports.js": {
				getLotCutQuantity: async () => ({
					lots: [{
						lot: "LOT-10",
						cutting_plans: [
							{ name: "CP-1", item: "STYLE-A", completed_items: [] },
							{ name: "CP-2", item: "STYLE-B", completed_items: [] },
						],
					}],
				}),
			},
			"../../departments/cutting/CuttingCompletedReport.vue": control,
			"../../departments/cutting/cuttingCompletedReport.js": { normaliseCompletedGroups: () => [] },
			"../../departments/cutting/reports/AsyncLinkMultiSelect.vue": control,
			"./ReportShell.vue": (_props, { slots }) => Vue.h("report-shell", slots.default?.()),
			"./reportUtils.js": reportUtils,
		})
		const root = mountComponent(component, { canReadCuttingPlan })
		return { root, pushed, triggerPrefill }
	}

	const planning = mountLotCut({ routePath: "/planning/reports", canReadCuttingPlan: true })
	try {
		planning.triggerPrefill()
		await tick()
		const anchors = nodes(planning.root, "a")
		assert.deepEqual(
			anchors.map((a) => [textOf(a), a.props.href]),
			[
				["LOT-10", "/web/planning/lots/LOT-10"],
				["STYLE-A", "/web/purchase/items/STYLE-A"],
				["CP-1", "/web/planning/cutting-plans/CP-1"],
				["CP-2", "/web/planning/cutting-plans/CP-2"],
				["STYLE-B", "/web/purchase/items/STYLE-B"],
			],
		)
		const left = clickAnchor(anchors[2])
		assert.equal(left.defaultPrevented, true)
		assert.deepEqual(planning.pushed, ["/planning/cutting-plans/CP-1"])
		const ctrl = clickAnchor(anchors[2], { metaKey: true })
		assert.equal(ctrl.defaultPrevented, false)
		assert.equal(planning.pushed.length, 1)
	} finally {
		planning.root.__vue_app__.unmount()
	}

	const merch = mountLotCut({ routePath: "/merch/reports", canReadCuttingPlan: true })
	try {
		merch.triggerPrefill()
		await tick()
		assert.deepEqual(
			nodes(merch.root, "a").map((a) => [textOf(a), a.props.href]),
			[
				["LOT-10", "/web/merch/lots/LOT-10"],
				["STYLE-A", "/web/purchase/items/STYLE-A"],
				["CP-1", "/web/merch/cutting-plans/CP-1"],
				["CP-2", "/web/merch/cutting-plans/CP-2"],
				["STYLE-B", "/web/purchase/items/STYLE-B"],
			],
		)
	} finally {
		merch.root.__vue_app__.unmount()
	}

	const restricted = mountLotCut({ routePath: "/sewing/reports", canReadCuttingPlan: false })
	try {
		restricted.triggerPrefill()
		await tick()
		assert.deepEqual(
			nodes(restricted.root, "a").map((a) => [textOf(a), a.props.href]),
			[
				["LOT-10", "/web/purchase/lots/LOT-10"],
				["STYLE-A", "/web/purchase/items/STYLE-A"],
				["STYLE-B", "/web/purchase/items/STYLE-B"],
			],
			"Cutting Plan stays unlinked when canReadCuttingPlan is false",
		)
	} finally {
		restricted.root.__vue_app__.unmount()
	}
}))

test("Backend RFT and GRN Summary reports declare Link columns for against_id and lot", () => {
	const rft = readFileSync(resolve("essdee_yrp/essdee_yrp/report/sd_yrp_qualily_inspection_rft/sd_yrp_qualily_inspection_rft.py"), "utf8")
	assert.match(rft, /"fieldname": "against_id"[\s\S]*?"fieldtype": "Link"[\s\S]*?"options": "YRP Work Order"/)
	const grnSummary = readFileSync(resolve("essdee_yrp/essdee_yrp/report/sd_yrp_grn_summary/sd_yrp_grn_summary.py"), "utf8")
	assert.match(grnSummary, /"fieldname": "lot",\s*"label": "Lot",\s*"fieldtype": "Link",\s*"options": "SD YRP Lot"/)
})

import assert from "node:assert/strict"
import test from "node:test"
import { resolve } from "node:path"

import { isWebReportLinkable, normalizeWebPath, reportColumnLinkTarget, splitWebLinkTargets } from "../src/components/reports/reportCellLink.js"
import { hasWebDocumentPage, webDocumentPath, webDocumentRoute } from "../src/router/webDocumentRoutes.js"
import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"

const tick = async () => { await new Promise((done) => setImmediate(done)); await Vue.nextTick() }

test("Supplier and Stock Transfer / Item Conversion DocTypes resolve to department-aware /web routes", () => {
	assert.equal(webDocumentPath("Supplier", "SUP/1", "/web/purchase/reports"), "/web/merch/suppliers/SUP%2F1")
	assert.equal(webDocumentPath("Supplier", "SUP/1", "/web/sewing/reports"), "/web/merch/suppliers/SUP%2F1")

	for (const [doctype, op] of [
		["YRP Stock Entry", "stock_entry"],
		["YRP Stock Reconciliation", "stock_reconciliation"],
		["YRP Stock Update", "stock_update"],
		["SD YRP Lot Transfer", "lot_transfer"],
	]) {
		assert.equal(hasWebDocumentPage(doctype, "/web/purchase/reports"), true)
		assert.equal(webDocumentPath(doctype, "DOC/1", "/web/purchase/reports"), `/web/purchase/stock-transfers?operation=${op}&name=DOC%2F1`)
		assert.equal(webDocumentPath(doctype, "DOC/1", "/web/cutting/reports"), `/web/cutting/stock-transfers?operation=${op}&name=DOC%2F1`)
		assert.equal(webDocumentPath(doctype, "DOC/1", "/web/accounts/reports"), `/web/fabric-store/stock-transfers?operation=${op}&name=DOC%2F1`)
	}

	assert.equal(webDocumentPath("SD YRP Item Conversion", "IC/1", "/web/purchase/reports"), "/web/purchase/item-conversions?name=IC%2F1")
	assert.equal(webDocumentPath("SD YRP Item Conversion", "IC/1", "/web/accessory-store/reports"), "/web/accessory-store/item-conversions?name=IC%2F1")
	assert.equal(webDocumentRoute("SD YRP Item Conversion", "IC/1", "/web/cutting/reports"), "/fabric-store/item-conversions?name=IC%2F1")
})

test("excluded DocTypes never become report links", () => {
	const excluded = [
		"SD YRP Sewing Plan", "YRP Process", "Item Group", "Brand", "UOM", "User",
		"SD YRP Cutter", "YRP Work Station", "Warehouse", "YRP Received Type",
		"YRP Stock Ledger Entry", "SD YRP Sewing Plan Input Type", "SD YRP GRN Rework Item",
	]
	for (const doctype of excluded) {
		assert.equal(isWebReportLinkable(doctype, "DOC-1", "/web/purchase/reports"), false, doctype)
		assert.equal(reportColumnLinkTarget({ fieldtype: "Link", options: doctype }, { col: "DOC-1" }, "DOC-1", "/web/purchase/reports"), null, doctype)
	}
})

test("reportColumnLinkTarget resolves Link, Dynamic Link, and skips total rows", () => {
	const itemCol = { fieldname: "item", fieldtype: "Link", options: "Item" }
	assert.deepEqual(reportColumnLinkTarget(itemCol, { item: "STYLE-1" }, "STYLE-1", "/web/purchase/reports"), {
		doctype: "Item", name: "STYLE-1", label: "STYLE-1",
	})
	assert.equal(reportColumnLinkTarget(itemCol, { item: "Total", is_total_row: true }, "Total", "/web/purchase/reports"), null)

	const dynCol = { fieldname: "voucher_no", fieldtype: "Dynamic Link", options: "voucher_type" }
	assert.deepEqual(
		reportColumnLinkTarget(dynCol, { voucher_type: "YRP Stock Entry", voucher_no: "STE-1" }, "STE-1", "/web/purchase/reports"),
		{ doctype: "YRP Stock Entry", name: "STE-1", label: "STE-1" },
	)
	assert.deepEqual(
		reportColumnLinkTarget(dynCol, { voucher_type: "YRP Delivery Challan", voucher_no: "DC-1" }, "DC-1", "/web/purchase/reports"),
		{ doctype: "YRP Delivery Challan", name: "DC-1", label: "DC-1" },
	)
	assert.equal(
		reportColumnLinkTarget(dynCol, { voucher_type: "Warehouse", voucher_no: "WH-1" }, "WH-1", "/web/purchase/reports"),
		null,
	)

	assert.deepEqual(splitWebLinkTargets("Supplier", "SUP-1, SUP-2", "/web/purchase/reports"), [
		{ doctype: "Supplier", name: "SUP-1", label: "SUP-1" },
		{ doctype: "Supplier", name: "SUP-2", label: "SUP-2" },
	])
	assert.equal(normalizeWebPath("/merch/reports"), "/web/merch/reports")
})

test("FabricStockTransfers deep-links to operation and document from route query", async () => {
	const query = Vue.reactive({ operation: "stock_update", name: "SU-001" })
	const fetched = []
	const stub = (type, props) => Vue.defineComponent({ props, setup: (componentProps) => () => Vue.h(type, componentProps) })
	const component = loadComponent(resolve("frontend/src/departments/fabric-store/FabricStockTransfers.vue"), {
		"vue-router": { useRoute: () => ({ query }) },
		"primevue/button": stub("button", ["label"]),
		"../../api/frappe.js": { getDoc: async (doctype, name) => { fetched.push([doctype, name]); return { name, docstatus: 1, modified: "m1" } } },
		"../../components/common/ListView.vue": stub("list-view", ["doctype"]),
		"./StockDocumentDialog.vue": stub("stock-dialog", ["visible", "operation", "doctype", "name", "docstatus", "expectedModified"]),
		"../../utils/newDocumentDefaults.js": { takeNewDocumentDefaults: () => ({}) },
	})
	const capability = {
		operations: {
			stock_entry: { doctype: "YRP Stock Entry", label: "Stock Entry" },
			stock_update: { doctype: "YRP Stock Update", label: "Stock Update" },
		},
	}
	const root = mountComponent(component, { capability })
	await tick()
	assert.deepEqual(fetched, [["YRP Stock Update", "SU-001"]])
	const dialog = findNodes(root, (node) => node.type === "stock-dialog")[0]
	assert.equal(dialog.props.visible, true)
	assert.equal(dialog.props.operation, "stock_update")
	assert.equal(dialog.props.doctype, "YRP Stock Update")
	assert.equal(dialog.props.name, "SU-001")
	assert.equal(dialog.props.docstatus, 1)
})

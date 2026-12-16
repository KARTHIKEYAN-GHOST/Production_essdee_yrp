import test from "node:test"
import assert from "node:assert/strict"

import { additionRows, applyAddition, clothSelection, setClothSelected, draftValues, isColourSelected, setColourSelected, valuesSignature, MERCH_PO_MATERIAL_REQUEST_ROUTES, MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES, MERCH_PD_PO_MATERIAL_REQUEST_ROUTES, PURCHASE_PO_MATERIAL_REQUEST_ROUTES, requestActions, summaryRows, yarnTotals } from "../src/departments/merch-purchase/po-material-request/poMaterialRequestViews.js"
import { merchLauncherItems, visibleMerchLauncherItems } from "../src/departments/merch/merchViews.js"
import { merchPurchaseLauncherItems } from "../src/departments/merch-purchase/merchPurchaseViews.js"
import { merchPdLauncherItems } from "../src/departments/merch-pd/merchPdViews.js"
import { purchaseLauncherItems } from "../src/departments/purchase/purchaseViews.js"
import { webDocumentPath } from "../src/router/webDocumentRoutes.js"

const PO_MATERIAL_REQUEST_ROUTES = [MERCH_PO_MATERIAL_REQUEST_ROUTES, MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES, MERCH_PD_PO_MATERIAL_REQUEST_ROUTES, PURCHASE_PO_MATERIAL_REQUEST_ROUTES]

test("PO Material Request route config is department-specific", () => {
	assert.deepEqual(PO_MATERIAL_REQUEST_ROUTES.map(({ department, departmentPath, listPath }) => [department, departmentPath, listPath]), [
		["Merch", "/merch", "/merch/po-material-requests"],
		["Merch & Purchase", "/merch-purchase", "/merch-purchase/po-material-requests"],
		["Merch PD", "/merch-pd", "/merch-pd/po-material-requests"],
		["Purchase", "/purchase", "/purchase/po-material-requests"],
	])
	assert.equal(new Set(PO_MATERIAL_REQUEST_ROUTES.map(({ list, new: newRoute, view }) => [list, newRoute, view].join("|"))).size, 4)
	assert.deepEqual(PO_MATERIAL_REQUEST_ROUTES.map(({ purchaseOrderPath }) => purchaseOrderPath), [undefined, "/purchase/purchase-orders/new", undefined, "/purchase/purchase-orders/new"])
})

test("all three launcher cards use their department PO Material Request path", () => {
	const launchers = [merchLauncherItems(), merchPurchaseLauncherItems(), merchPdLauncherItems(), purchaseLauncherItems()]
	assert.deepEqual(launchers.map((items) => items.filter(({ key }) => key === "po_material_requests").map(({ label, to }) => [label, to])), [
		[["PO Material Request", "/merch/po-material-requests"]],
		[["PO Material Request", "/merch-purchase/po-material-requests"]],
		[["PO Material Request", "/merch-pd/po-material-requests"]],
		[["PO Material Request", "/purchase/po-material-requests"]],
	])
	assert.deepEqual(launchers.map((items) => visibleMerchLauncherItems({ po_material_requests: { can_read: false } }, items.filter(({ key }) => key === "po_material_requests"))), [[], [], [], []])
})

test("PO Material Request DocumentLinks stay in the current department", () => {
	for (const path of ["/web/merch/po-material-requests", "/web/merch-purchase/po-material-requests", "/web/merch-pd/po-material-requests", "/web/purchase/po-material-requests"]) {
		assert.equal(webDocumentPath("SD YRP PO Material Request", "X", path), `${path}/X`)
	}
})

test("draft payload preserves lots and editable additions only", () => {
	assert.deepEqual(draftValues({ posting_date: "2026-12-03" }, [{ lot: "L1", item: "Item" }], [{ lot: "L1", colour: null, additional_weight: -2 }]), {
		posting_date: "2026-12-03", supplier: "", lots: [{ lot: "L1" }], cloth_programs: [{ selected: 1, lot: "L1", cloth_item: undefined, fabric_type: undefined, colour: "", additional_weight: -2 }],
	})
})

test("add weight edits match the controller row by cloth, fabric and colour", () => {
	const values = { cloth_programs: [{ lot: "L1", cloth_item: "Cloth", fabric_type: "Main", colour: "Red", additional_weight: 1 }] }
	applyAddition(values, "L1", "Cloth", "Main", "Red", -4)
	assert.deepEqual(additionRows(values, "L1").map((row) => row.additional_weight), [-4])
})

test("summary groups by yarn and colour and calculates lot totals", () => {
	const rows = summaryRows([{ lot: "L1", yarn_item: "Yarn", yarn_colour: "Red", qty: 2 }, { lot: "L2", yarn_item: "Yarn", yarn_colour: "Red", qty: 3 }], [{ lot: "L1" }, { lot: "L2" }])
	assert.equal(rows.length, 1)
	assert.deepEqual(yarnTotals([{ lot: "L1", qty: 2 }, { lot: "L2", qty: 3 }], [{ lot: "L1" }, { lot: "L2" }]), { total: 5, byLot: { L1: 2, L2: 3 } })
})

test("actions respect state and permissions", () => {
	const submitted = { record: { docstatus: 1 }, permissions: { can_read: true, can_cancel: false } }
	assert.deepEqual(requestActions(submitted, { purchaseOrderPath: "/purchase/purchase-orders/new" }).map((row) => row.key), ["purchase-order"])
	for (const routes of [MERCH_PO_MATERIAL_REQUEST_ROUTES, MERCH_PD_PO_MATERIAL_REQUEST_ROUTES]) {
		assert.deepEqual(requestActions(submitted, { purchaseOrderPath: routes.purchaseOrderPath }), [], routes.department)
	}
})

test("values signature ignores row order and extra server fields", async () => {
	const { valuesSignature, draftValues } = await import("../src/departments/merch-purchase/po-material-request/poMaterialRequestViews.js")
	const rows = [
		{ lot: "L1", cloth_item: "C", fabric_type: "Main", colour: "Red", additional_weight: 2, name: "x", program_weight: 40 },
		{ lot: "L1", cloth_item: "C", fabric_type: "Main", colour: "", additional_weight: 0 },
	]
	const saved = draftValues({ posting_date: "2026-12-03" }, [{ lot: "L1" }], rows)
	const previewed = { ...saved, cloth_programs: draftValues({}, [], [...rows].reverse()).cloth_programs }
	assert.equal(valuesSignature(previewed), valuesSignature(saved))
	previewed.cloth_programs[0].additional_weight = 5
	assert.notEqual(valuesSignature(previewed), valuesSignature(saved))
})

test("kg formatting and yarn kind hints", async () => {
	const { formatKg, formatKg3, formatSignedKg, rowColour, yarnKind } = await import("../src/departments/merch-purchase/po-material-request/poMaterialRequestViews.js")
	assert.deepEqual([formatKg(1234.6), formatKg3(2), formatSignedKg(5), formatSignedKg(-3), formatSignedKg(0)], ["1,235", "2.000", "+5", "-3", "—"])
	assert.deepEqual([rowColour("No Colour"), rowColour("Red"), yarnKind("Greige"), yarnKind("Red")], ["", "Red", "non-dyed", "dyed yarn"])
})

test("an unsaved new request offers no Delete", async () => {
	const { requestActions } = await import("../src/departments/merch-purchase/po-material-request/poMaterialRequestViews.js")
	const permissions = { can_create: true, can_write: true, can_submit: true, can_delete: true }
	const keys = (record) => requestActions({ record, permissions }, { dirty: true, busy: false }).map((action) => action.key)
	assert.ok(!keys({ name: "", docstatus: 0 }).includes("delete"))
	assert.ok(keys({ name: "YRP-PMR-1", docstatus: 0 }).includes("delete"))
})

test("colour header checkbox ticks every fabric row of that lot, cloth and colour", () => {
	const values = draftValues({ posting_date: "2026-12-04", supplier: "S1" }, [{ lot: "L1" }], [
		{ lot: "L1", cloth_item: "C", fabric_type: "Main", colour: "Red", selected: 1 },
		{ lot: "L1", cloth_item: "C", fabric_type: "Folding", colour: "Red" },
		{ lot: "L1", cloth_item: "C", fabric_type: "Main", colour: "", selected: 0 },
		{ lot: "L2", cloth_item: "C", fabric_type: "Main", colour: "Red", selected: 1 },
	])
	assert.deepEqual(values.cloth_programs.map((row) => row.selected), [1, 1, 0, 1])
	assert.equal(isColourSelected(values.cloth_programs, "L1", "C", "No Colour"), false)
	const saved = valuesSignature(values)
	setColourSelected(values, "L1", "C", "Red", false)
	assert.deepEqual(values.cloth_programs.map((row) => row.selected), [0, 0, 0, 1])
	assert.equal(isColourSelected(values.cloth_programs, "L1", "C", "Red"), false)
	assert.equal(isColourSelected(values.cloth_programs, "L2", "C", "Red"), true)
	assert.notEqual(valuesSignature(values), saved)
	setColourSelected(values, "L1", "C", "Red", true)
	assert.equal(valuesSignature(values), saved)
	assert.notEqual(valuesSignature({ ...values, supplier: "S2" }), saved)
})

test("fabric card checkbox selects and clears every row of that lot's cloth only", () => {
	const values = draftValues({}, [{ lot: "L1" }], [
		{ lot: "L1", cloth_item: "C", fabric_type: "Main", colour: "Red", selected: 0 },
		{ lot: "L1", cloth_item: "C", fabric_type: "Rib", colour: "", selected: 0 },
		{ lot: "L1", cloth_item: "D", fabric_type: "Main", colour: "Red", selected: 0 },
		{ lot: "L2", cloth_item: "C", fabric_type: "Main", colour: "Red", selected: 0 },
	])
	assert.equal(clothSelection(values.cloth_programs, "L1", "C"), "none")
	setClothSelected(values, "L1", "C", true)
	assert.deepEqual(values.cloth_programs.map((row) => row.selected), [1, 1, 0, 0])
	assert.equal(clothSelection(values.cloth_programs, "L1", "C"), "all")
	setColourSelected(values, "L1", "C", "Red", false)
	assert.equal(clothSelection(values.cloth_programs, "L1", "C"), "some")
	setClothSelected(values, "L1", "C", false)
	assert.deepEqual(values.cloth_programs.map((row) => row.selected), [0, 0, 0, 0])
	assert.equal(clothSelection([], "L1", "C"), "none")
})

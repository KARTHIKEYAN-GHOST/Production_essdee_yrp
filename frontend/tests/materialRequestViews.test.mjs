import assert from "node:assert/strict"
import test from "node:test"

import {
	AGAINST_OPTIONS,
	againstLabel,
	cancelBlockedMessage,
	materialRequestActions,
	materialRequestFullPath,
	normalizeEditableItems,
	selectedPayloadItems,
	valuesSignature,
} from "../src/departments/fabric-store/material-request/materialRequestViews.js"

test("materialRequestActions enforces Submit on Draft and Create DC / Create Stock Entry only on Submitted with remaining qty", () => {
	const noop = () => {}
	const handlers = { save: noop, submit: noop, remove: noop, createDc: noop, createStockEntry: noop, cancel: noop, amend: noop }

	const draftNew = materialRequestActions(
		{ record: { name: "", docstatus: 0 }, permissions: { can_create: true, can_write: true, can_submit: true } },
		{ dirty: true, busy: false, ...handlers },
	)
	assert.deepEqual(draftNew.map((a) => a.key), ["save", "submit"])
	assert.equal(draftNew.find((a) => a.key === "submit").disabled, true)

	const submittedOpen = materialRequestActions(
		{
			record: { name: "YRP-MR-2026-00001", docstatus: 1 },
			permissions: { can_create_dc: true, can_create_stock_entry: true, can_cancel: true },
		},
		{ dirty: false, busy: false, ...handlers },
	)
	assert.deepEqual(submittedOpen.map((a) => a.key), ["create-dc", "create-stock-entry", "cancel"])

	const submittedCovered = materialRequestActions(
		{
			record: { name: "YRP-MR-2026-00001", docstatus: 1, is_fulfilled: true },
			permissions: { can_create_dc: true, can_create_stock_entry: true, can_cancel: true },
		},
		{ dirty: false, busy: false, ...handlers },
	)
	assert.deepEqual(submittedCovered.map((a) => a.key), ["create-dc", "create-stock-entry", "cancel"])

	const cancelled = materialRequestActions(
		{ record: { name: "YRP-MR-2026-00001", docstatus: 2 }, permissions: { can_amend: true } },
		{ dirty: false, busy: false, ...handlers },
	)
	assert.deepEqual(cancelled.map((a) => a.key), ["amend"])
})

test("against options include Standalone, Work Order, Production Order, Lot and Plans", () => {
	const values = AGAINST_OPTIONS.map((opt) => opt.value)
	assert.ok(values.includes(""))
	assert.ok(values.includes("YRP Work Order"))
	assert.ok(values.includes("YRP Production Order"))
	assert.ok(values.includes("SD YRP Lot"))
	assert.ok(values.includes("SD YRP Bulk Work Order"))
	assert.ok(values.includes("SD YRP Cutting Plan"))
	assert.ok(values.includes("SD YRP Sewing Plan"))
	assert.ok(values.includes("SD YRP Finishing Plan"))
	assert.equal(againstLabel("YRP Work Order"), "Work Order")
	assert.equal(againstLabel(""), "Standalone")
})

test("editable items preserve edited requested_qty and route paths stay in current store", () => {
	const rows = normalizeEditableItems([
		{ ref_docname: "D-1", item_variant: "Yarn-40s", lot: "LOT-1", uom: "Kg", pending_qty: 100, requested_qty: 60 },
		{ ref_docname: "D-2", item_variant: "Button-12L", lot: "LOT-1", uom: "Pcs", pending_qty: 500, requested_qty: 0 },
	])
	rows[0].requested_qty = 45
	rows[1].selected = true
	rows[1].requested_qty = 200
	const payload = selectedPayloadItems(rows)
	assert.equal(payload.length, 2)
	assert.equal(payload[0].requested_qty, 45)
	assert.equal(payload[1].requested_qty, 200)
	assert.notEqual(
		valuesSignature({ posting_date: "2026-12-23", against: "YRP Work Order", against_id: "WO-1", comments: "", items: rows }),
		valuesSignature({ posting_date: "2026-12-23", against: "SD YRP Lot", against_id: "LOT-1", comments: "", items: rows }),
	)
	assert.equal(
		materialRequestFullPath("YRP-MR-2026-00001", "/accessory-store/work-orders/WO-1"),
		"/accessory-store/material-requests/YRP-MR-2026-00001",
	)
	assert.equal(
		materialRequestFullPath("YRP-MR-2026-00001", "/fabric-store/work-orders/WO-1"),
		"/fabric-store/material-requests/YRP-MR-2026-00001",
	)
})

test("cancelBlockedMessage blocks cancelling MR while any non-cancelled DC or Stock Entry exists", () => {
	assert.equal(cancelBlockedMessage("YRP-MR-1", [], []), "")
	assert.equal(
		cancelBlockedMessage("YRP-MR-1", [{ name: "DC-1", docstatus: 2 }], [{ name: "STE-1", docstatus: 2 }]),
		"",
	)
	assert.match(
		cancelBlockedMessage("YRP-MR-1", [{ name: "DC-1", docstatus: 1 }], []),
		/Delivery Challan \(DC-1\) already created from it\. Please cancel them first\./,
	)
	assert.match(
		cancelBlockedMessage("YRP-MR-1", [], [{ name: "STE-1", docstatus: 1 }]),
		/Stock Entry \(STE-1\) already created from it\. Please cancel them first\./,
	)
	assert.match(
		cancelBlockedMessage("YRP-MR-1", [{ name: "DC-1", docstatus: 1 }], [{ name: "STE-1", docstatus: 0 }]),
		/Delivery Challan \(DC-1\) and Stock Entry \(STE-1\) already created from it/,
	)
})

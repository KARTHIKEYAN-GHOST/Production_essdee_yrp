import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

import {
	AGAINST_OPTIONS,
	againstLabel,
	applyRowQtyInput,
	cancelBlockedMessage,
	commitRowQtyInput,
	materialRequestActions,
	materialRequestFullPath,
	normalizeEditableItems,
	rowQtyText,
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

test("materialRequestActions keeps Save enabled on new prefilled MR and disabled on clean saved draft", () => {
	const noop = () => {}
	const handlers = { save: noop, submit: noop, remove: noop, createDc: noop, createStockEntry: noop, cancel: noop, amend: noop }

	const newPrefilled = materialRequestActions(
		{ record: { name: "", docstatus: 0 }, permissions: { can_create: true, can_write: true, can_submit: true } },
		{ dirty: false, busy: false, ...handlers },
	)
	assert.equal(newPrefilled.find((a) => a.key === "save").disabled, false)
	assert.equal(newPrefilled.find((a) => a.key === "submit").disabled, true)

	const cleanSavedDraft = materialRequestActions(
		{ record: { name: "YRP-MR-2026-00001", docstatus: 0 }, permissions: { can_create: true, can_write: true, can_submit: true } },
		{ dirty: false, busy: false, ...handlers },
	)
	assert.equal(cleanSavedDraft.find((a) => a.key === "save").disabled, true)
	assert.equal(cleanSavedDraft.find((a) => a.key === "submit").disabled, false)
})

test("MR qty helpers allow typing decimals without resetting to 0 and ignore untouched blurs", () => {
	const row = normalizeEditableItems([{ item_variant: "Yarn-40s", requested_qty: 12.5 }])[0]
	assert.equal(rowQtyText(row), "12.5")

	// Untouched blur must not wipe requested_qty
	commitRowQtyInput(row)
	assert.equal(row.requested_qty, 12.5)
	assert.equal(rowQtyText(row), "12.5")

	// Clear then type "2." -> "2.0" -> "2.05"
	applyRowQtyInput(row, "")
	assert.equal(rowQtyText(row), "")
	assert.equal(row.requested_qty, 0)
	assert.equal(row.selected, false)

	applyRowQtyInput(row, "2.")
	assert.equal(rowQtyText(row), "2.")
	assert.equal(row.requested_qty, 2)
	assert.equal(row.selected, true)

	applyRowQtyInput(row, "2.0")
	assert.equal(rowQtyText(row), "2.0")
	assert.equal(row.requested_qty, 2)

	applyRowQtyInput(row, "2.05")
	assert.equal(rowQtyText(row), "2.05")
	assert.equal(row.requested_qty, 2.05)

	commitRowQtyInput(row)
	assert.equal(row.requested_qty, 2.05)
	assert.equal(rowQtyText(row), "2.05")

	// Second commit (e.g. Enter followed by blur) keeps committed value
	commitRowQtyInput(row)
	assert.equal(row.requested_qty, 2.05)

	// Payload excludes transient _qtyText
	applyRowQtyInput(row, ".5")
	assert.equal(rowQtyText(row), ".5")
	assert.equal(row.requested_qty, 0.5)
	const payload = selectedPayloadItems([row])
	assert.equal(payload[0].requested_qty, 0.5)
	assert.equal("_qtyText" in payload[0], false)
})

test("all Material Request editors allow Item Variants and use decimal text qty inputs", () => {
	const files = [
		"../src/departments/fabric-store/material-request/MaterialRequestPage.vue",
		"../src/departments/fabric-store/material-request/WorkOrderMaterialRequestDialog.vue",
		"../src/departments/fabric-store/material-request/WorkOrderMaterialRequestDetailDialog.vue",
	]
	for (const rel of files) {
		const src = readFileSync(new URL(rel, import.meta.url), "utf8")
		assert.match(src, /doctype="Item"[\s\S]*?:allow-variants="true"/, `${rel} should enable Item Variants`)
		assert.match(src, /type="text"\s+inputmode="decimal"\s+class="mr-qty-input"/, `${rel} should use decimal text input`)
	}
})

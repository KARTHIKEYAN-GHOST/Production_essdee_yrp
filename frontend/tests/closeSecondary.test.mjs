import assert from "node:assert/strict"
import test from "node:test"
import { closeSecondaryPayload, closeSecondaryProblems } from "../src/engine/stock/closeSecondary.js"

const rows = (rolls) => [{ deliverable: "DEL-1", item_variant: "Fabric-White", qty: 27, uom: "Kg", quantities: [{ uom: "Roll", work_order_qty: 4, qty: rolls }, { uom: "Bag", work_order_qty: 0, qty: 0 }] }]

test("the close sends every UOM entered per Deliverable, blanks as zero", () => {
	assert.deepEqual(closeSecondaryPayload(rows(null)), { "DEL-1": [{ uom: "Roll", qty: 0 }, { uom: "Bag", qty: 0 }] })
	assert.deepEqual(closeSecondaryPayload(rows(2)), { "DEL-1": [{ uom: "Roll", qty: 2 }, { uom: "Bag", qty: 0 }] })
})

test("more than this Work Order has, or below zero, is a problem", () => {
	assert.deepEqual(closeSecondaryProblems(rows(4)), [])
	assert.deepEqual(closeSecondaryProblems(rows(5)), ["Fabric-White: enter 0 to 4 Roll."])
	assert.deepEqual(closeSecondaryProblems(rows(-1)), ["Fabric-White: enter 0 to 4 Roll."])
})

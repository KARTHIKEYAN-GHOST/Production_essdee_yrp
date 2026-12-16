import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

import { manualConsumptionPayload, manualConsumptionQuantities, manualConsumptionTotal } from "../src/departments/fabric-store/grnManualConsumption.js"

const workspaceSource = readFileSync(new URL("../src/departments/fabric-store/GoodsReceivedNoteWorkspace.vue", import.meta.url), "utf8")

test("Saved consumed quantities load per Work Order input row", () => {
	const context = { options: [{ work_order_deliverable: "D-1", quantity: 12.5 }, { work_order_deliverable: "D-2", quantity: 0 }] }
	assert.deepEqual(manualConsumptionQuantities(context), { "D-1": 12.5 })
	assert.deepEqual(manualConsumptionQuantities({}), {})
})

test("Only positive entered quantities are sent, and nothing entered sends an empty list", () => {
	assert.deepEqual(manualConsumptionPayload({ "D-1": 4, "D-2": 0, "D-3": null }), [{ work_order_deliverable: "D-1", quantity: 4 }])
	assert.deepEqual(manualConsumptionPayload({}), [])
	assert.equal(manualConsumptionTotal({ "D-1": 4, "D-2": 1.5 }), 5.5)
})

test("GRN workspace shows the manual editor and saves its quantities", () => {
	assert.match(workspaceSource, /<GrnManualConsumption v-if="manualConsumption\.enabled"/)
	assert.match(workspaceSource, /manual_consumption: manualConsumptionPayload\(manualQuantities\.value\)/)
})

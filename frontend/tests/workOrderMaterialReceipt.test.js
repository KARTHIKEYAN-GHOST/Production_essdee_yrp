import assert from "node:assert/strict"
import fs from "node:fs"
import test from "node:test"

import { materialReceiptPayload, validateMaterialReceiptRows } from "../src/departments/fabric-store/workOrderMaterialReceipt.js"

const page = fs.readFileSync(new URL("../src/departments/FabricWorkOrder.vue", import.meta.url), "utf8")
const row = (values = {}) => ({ deliverable: "D1", item_variant: "Shirt-M", qty: 5, rate: 10, lot: "L1", ...values })

test("at least one row is required", () => {
	assert.equal(validateMaterialReceiptRows([]), "Keep at least one row to receive.")
})

test("quantity must be greater than zero", () => {
	assert.equal(validateMaterialReceiptRows([row(), row({ qty: 0 })]), "Row 2: Quantity must be greater than zero.")
	assert.equal(validateMaterialReceiptRows([row({ qty: null })]), "Row 1: Quantity must be greater than zero.")
})

test("rate of zero is accepted and a negative or blank rate is refused", () => {
	assert.equal(validateMaterialReceiptRows([row({ rate: 0 })]), "")
	assert.equal(validateMaterialReceiptRows([row({ rate: -1 })]), "Row 1: Rate cannot be negative.")
	assert.equal(validateMaterialReceiptRows([row({ rate: null })]), "Row 1: Rate cannot be negative.")
})

test("payload sends only the deliverable, quantity and rate", () => {
	assert.deepEqual(materialReceiptPayload([row({ qty: "3", rate: 0 })]), [{ deliverable: "D1", qty: 3, rate: 0 }])
})

test("work order page offers Create Material Receipt", () => {
	assert.match(page, /add\("create_material_receipt", "Create Material Receipt"/)
	assert.match(page, /<WorkOrderMaterialReceiptDialog/)
})

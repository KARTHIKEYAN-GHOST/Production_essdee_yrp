import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import { offersSecondaryQuantity } from "../src/utils/stockItemComposer.js"

test("secondary qty is offered on stock and purchase editors when the Item has a secondary UOM rule", () => {
	const fabric = { uoms: ["Roll", "Bag"], mandatory: ["Roll", "Bag"], default: null }
	for (const operation of ["stock_entry", "stock_update", "stock_reconciliation", "lot_transfer", "purchase_order"]) {
		assert.equal(offersSecondaryQuantity(operation, fabric), true, operation)
	}
	assert.equal(offersSecondaryQuantity("work_order", fabric), false)
	assert.equal(offersSecondaryQuantity("stock_entry", { uoms: [] }), false)
	assert.equal(offersSecondaryQuantity("stock_entry", null), false)
})

test("added items list every secondary rule UOM of a filled cell, zeros included", () => {
	const composer = readFileSync(new URL("../src/components/stock/StockItemComposer.vue", import.meta.url), "utf8")
	assert.match(composer, /rowSecondaryText\(row, row\.values\?\.default\)/)
	assert.match(composer, /secondaryEntries\(cell, row\.secondary_uoms\)\.map\(\(entry\) => `\$\{formatQty\(entry\.qty\)\} \$\{entry\.uom\}`\)/)
})

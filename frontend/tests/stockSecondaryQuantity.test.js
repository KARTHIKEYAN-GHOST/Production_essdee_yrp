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
	assert.match(composer, /<input v-if="inlineEditable && !readOnly" type="text" inputmode="decimal" class="stock-composer__inline-qty"/)
	assert.match(composer, /if \(qty !== prevQty && hasSecondaryQuantity\(nextCell\)\)[\s\S]*?clearSecondaryQuantities\(nextCell\)/)
	assert.match(composer, /function commitInlineQty[\s\S]*?if \(!Object\.prototype\.hasOwnProperty\.call\(inlineQtyDrafts, draftKey\)\) return/)
	assert.match(composer, /<SecondaryQtyInputs v-if="inlineEditable && !readOnly && rowOffersSecondary\(row\)"/)
})

test("item conversion asks each side's Manage Stock Secondary Qty and saves every rule UOM", async () => {
	const { sideProblems, sideSaveValues } = await import("../src/departments/fabric-store/item-conversion/itemConversion.js")
	const schema = { secondary_uoms: { uoms: ["Roll", "Bag"], mandatory: ["Roll", "Bag"], default: null } }
	const side = { item: "Fabric", lot: "L", received_type: "Accepted", qty: 20, secondary_quantities: [] }
	assert.deepEqual(sideProblems(side, schema, "from"), ["Enter the From Secondary Qty in Roll or Bag."])
	const filled = { ...side, secondary_quantities: [{ uom: "Bag", qty: 3 }] }
	assert.deepEqual(sideProblems(filled, schema, "from"), [])
	assert.deepEqual(sideSaveValues(filled, schema).secondary_quantities, [{ uom: "Roll", qty: 0 }, { uom: "Bag", qty: 3 }])
})

test("SD YRP Stock Summary shows each row's Secondary Qty after the balance", () => {
	const summary = readFileSync(new URL("../../essdee_yrp/public/js/Stock/StockSummary.vue", import.meta.url), "utf8")
	assert.match(summary, /<th class="text-right">Balance<\/th>\s*<th class="text-right">Secondary Qty<\/th>/)
	assert.match(summary, /\{\{ row\.secondary_qty \|\| "-" \}\}/)
})

test("SD YRP Stock Summary prints Balance and Rate as plain text, not formatter HTML", () => {
	const summary = readFileSync(new URL("../../essdee_yrp/public/js/Stock/StockSummary.vue", import.meta.url), "utf8")
	assert.doesNotMatch(summary, /frappe\.format\(/)
	assert.match(summary, /window\.format_number\(value \|\| 0, null, 3\)/)
	assert.match(summary, /window\.format_currency\(value \|\| 0\)/)
})

test("SD YRP Stock Summary offers secondary reconcile-to-zero and reduce actions", () => {
	const summary = readFileSync(new URL("../../essdee_yrp/public/js/Stock/StockSummary.vue", import.meta.url), "utf8")
	assert.match(summary, /@click="reconcile_secondary">Reconcile Secondary to Zero</)
	assert.match(summary, /@click="reduce_secondary">Reduce Secondary Stock</)
	assert.match(summary, /call\("reconcile_secondary_stock", \{ warehouse, entries: reductions \}\)/)
})

test("DC returns show the returnable Secondary Qty and refuse more than it", async () => {
	const { exceedsReturnableSecondary, returnableSecondaryText } = await import("../src/engine/stock/secondaryQuantities.js")
	const returnable = [{ uom: "Roll", qty: 2 }, { uom: "Bag", qty: 0 }]
	assert.equal(returnableSecondaryText(returnable), "2 Roll · 0 Bag")
	assert.equal(exceedsReturnableSecondary({ secondary_quantities: [{ uom: "Roll", qty: 2 }] }, returnable), false)
	assert.equal(exceedsReturnableSecondary({ secondary_quantities: [{ uom: "Roll", qty: 3 }] }, returnable), true)
	const panel = readFileSync(new URL("../src/departments/fabric-store/DeliveryChallanReturnPanel.vue", import.meta.url), "utf8")
	assert.match(panel, /Returnable \{\{ secondaryHeading \}\}/)
	const desk = readFileSync(new URL("../../essdee_yrp/public/js/DeliveryChallan/ReturnItemsMatrix.vue", import.meta.url), "utf8")
	assert.match(desk, /returnableSecondaryText\(row\.returnable_secondary\)/)
	assert.match(desk, /exceedsReturnableSecondary\(row, row\.returnable_secondary\)/)
})

test("DC return panel leaves room for every Secondary Qty box and its UOM", () => {
	const panel = readFileSync(new URL("../src/departments/fabric-store/DeliveryChallanReturnPanel.vue", import.meta.url), "utf8")
	assert.match(panel, /class="erp-number delivery-challan-return-panel__secondary"/)
	assert.match(panel, /\.delivery-challan-return-panel__secondary \{ min-width: 180px; \}/)
})

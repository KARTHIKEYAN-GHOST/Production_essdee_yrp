import assert from "node:assert/strict"
import test from "node:test"
import { groupItemsForDisplay, setAggregatedSecondaryQuantities } from "../src/engine/stock/groupItemsForDisplay.js"
import { hasRequiredSecondaryQuantity, secondaryEntries, secondaryQtyLabel, secondaryQtyText } from "../src/engine/stock/secondaryQuantities.js"

const mandatory = { uoms: ["Kg", "Box"], mandatory: ["Kg", "Box"], default: null, primary: "Kg" }
const cell = (qty, kg, box) => ({ qty, pending_quantity: qty, secondary_uom: "Kg", secondary_qty: kg, secondary_quantities: [{ uom: "Kg", qty: kg }, { uom: "Box", qty: box }] })
const routeRows = () => [{ items: [
	{ name: "Tee", secondary_uoms: mandatory, row_index: 0, values: { S: cell(30, 3, 1) } },
	{ name: "Tee", secondary_uoms: mandatory, row_index: 1, values: { S: cell(10, 1, 1) } },
] }]

test("a cell offers one box per Manage Stock UOM and needs any one filled", () => {
	assert.deepEqual(secondaryEntries({}, mandatory), [{ uom: "Kg", qty: 0 }, { uom: "Box", qty: 0 }])
	assert.deepEqual(secondaryEntries({ secondary_uom: "Box", secondary_qty: 2 }, mandatory), [{ uom: "Kg", qty: 0 }, { uom: "Box", qty: 2 }])
	assert.equal(hasRequiredSecondaryQuantity({ secondary_uom: "Box", secondary_qty: 2 }, mandatory), true)
	assert.equal(hasRequiredSecondaryQuantity({}, mandatory), false)
})

test("route rows show one display row with each UOM summed", () => {
	const [display] = groupItemsForDisplay(routeRows())[0].items
	assert.deepEqual(display.values.S.secondary_quantities, [{ uom: "Kg", qty: 4 }, { uom: "Box", qty: 2 }])
})

test("a display entry splits each UOM across route rows by pending qty", () => {
	const groups = routeRows()
	const [display] = groupItemsForDisplay(groups)[0].items
	setAggregatedSecondaryQuantities(display, "S", [{ uom: "Kg", qty: 8 }, { uom: "Box", qty: 4 }])
	assert.deepEqual(groups[0].items.map((row) => row.values.S.secondary_quantities), [
		[{ uom: "Kg", qty: 6 }, { uom: "Box", qty: 3 }],
		[{ uom: "Kg", qty: 2 }, { uom: "Box", qty: 1 }],
	])
	assert.deepEqual(groups[0].items.map((row) => row.values.S.secondary_qty), [6, 2])
	assert.deepEqual(display.values.S.secondary_quantities, [{ uom: "Kg", qty: 8 }, { uom: "Box", qty: 4 }])
})

test("each size cell keeps its own UOMs", () => {
	const row = [{ secondary_quantities: [{ uom: "Box", qty: 1 }] }, { secondary_quantities: [{ uom: "Kg", qty: 4 }] }]
	assert.deepEqual(row.map((cell) => secondaryEntries(cell, mandatory)), [
		[{ uom: "Kg", qty: 0 }, { uom: "Box", qty: 1 }],
		[{ uom: "Kg", qty: 4 }, { uom: "Box", qty: 0 }],
	])
})

test("Secondary Qty labels name the selected UOM when one applies", () => {
	assert.equal(secondaryQtyLabel("Kg"), "Secondary Qty (Kg)")
	assert.equal(secondaryQtyLabel(["Kg", "Kg", ""]), "Secondary Qty (Kg)")
	assert.equal(secondaryQtyLabel(["Kg", "Box"]), "Secondary Qty")
	assert.equal(secondaryQtyLabel([]), "Secondary Qty")
})

test("Secondary Qty text shows each entered quantity under its UOM label", () => {
	assert.equal(secondaryQtyText({ secondary_uom: "Kg", secondary_qty: 12.5 }), "Secondary Qty (Kg): 12.5")
	assert.equal(secondaryQtyText({ secondary_uom: "Kg", secondary_qty: 0 }), "")
})

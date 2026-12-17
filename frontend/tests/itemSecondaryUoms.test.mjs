import assert from "node:assert/strict"
import test from "node:test"
import { itemTableSaveValues, secondaryUomGrid, secondaryUomGridRows, secondaryUomProblems } from "../src/departments/purchase/item/itemTables.js"

const rows = (...specs) => specs.map(([uom, is_default, is_mandatory]) => ({ uom, is_default, is_mandatory }))
const messages = (list) => secondaryUomProblems(list).map((problem) => problem.message)

test("a Mandatory secondary UOM rules out a Default", () => {
	assert.deepEqual(messages(rows(["Roll", 0, 1], ["Bag", 1, 0])), ["Remove Default from Secondary UOM Bag: an Item with a Manage Stock Secondary UOM has no Default."])
})

test("secondary UOMs need one Default unless one is Mandatory", () => {
	assert.deepEqual(messages(rows(["Roll", 1, 0], ["Bag", 0, 0])), [])
	assert.deepEqual(messages(rows(["Roll", 0, 1], ["Bag", 0, 1])), [])
	const needsDefault = ["Mark exactly one Secondary UOM as Default, or mark at least one as Manage Stock."]
	assert.deepEqual(messages(rows(["Roll", 0, 0])), needsDefault)
	assert.deepEqual(messages(rows(["Roll", 1, 0], ["Bag", 1, 0])), needsDefault)
	assert.deepEqual(messages([]), [])
})

test("secondary UOM rows reject blanks, repeats and double flags", () => {
	assert.deepEqual(messages(rows(["", 1, 0])), ["Secondary Units of Measure row 1: select a UOM."])
	assert.deepEqual(messages(rows(["Roll", 1, 0], ["Roll", 0, 0])), ["Secondary UOM Roll is repeated."])
	assert.ok(messages(rows(["Roll", 1, 1])).includes("Secondary UOM Roll cannot be both Default and Manage Stock."))
})

test("an Item with a Dependent Attribute has one rule per stage", () => {
	const staged = (...specs) => specs.map(([stage, uom, is_default, is_mandatory]) => ({ stage, uom, is_default, is_mandatory }))
	const stageMessages = (list) => secondaryUomProblems(list, "Stage").map((problem) => problem.message)
	assert.deepEqual(stageMessages(staged(["Cut", "Kg", 0, 1], ["Pack", "Kg", 1, 0], ["Pack", "Box", 0, 0])), [])
	assert.deepEqual(stageMessages(staged(["Cut", "Kg", 0, 1], ["Cut", "Roll", 1, 0])), ["Stage Cut: Remove Default from Secondary UOM Roll: an Item with a Manage Stock Secondary UOM has no Default."])
	assert.deepEqual(stageMessages(staged(["Pack", "Box", 0, 0])), ["Stage Pack: Mark exactly one Secondary UOM as Default, or mark at least one as Manage Stock."])
	assert.deepEqual(stageMessages(staged(["", "Box", 1, 0], ["Cut", "Kg", 0, 1], ["Cut", "Box", 0, 0])), [], "blank stage rows are the rule for other stages")
	assert.deepEqual(stageMessages(staged(["Cut", "Kg", 1, 0], ["Cut", "Kg", 0, 0])), ["Stage Cut: Secondary UOM Kg is repeated."])
})

test("secondary UOMs are saved as a table", () => {
	const saved = itemTableSaveValues({ secondary_uoms: rows(["Roll", 0, 1]) })
	assert.deepEqual(saved.secondary_uoms, [{ name: null, stage: null, uom: "Roll", is_default: 0, is_mandatory: 1 }])
	assert.equal("secondary_unit_of_measure" in saved, false)
})

test("the stage grid ticks Mandatory per stage and keeps one Default for the rest", () => {
	const stages = ["Cut", "Piece", "Pack"]
	const legacy = [{ name: "old", stage: null, uom: "Box", is_default: 1, is_mandatory: 0 }]
	const grid = secondaryUomGrid(legacy, stages, ["Box", "Kg"])
	assert.deepEqual(grid.defaults, { Cut: "Box", Piece: "Box", Pack: "Box" }, "a blank-stage Default applies to every stage")
	grid.mandatory.Cut = ["Kg"]
	grid.defaults.Pack = ""
	const rows = secondaryUomGridRows(grid, stages, legacy)
	assert.deepEqual(rows.map((row) => [row.stage, row.uom, row.is_default, row.is_mandatory]), [
		["Cut", "Kg", 0, 1],
		["Piece", "Box", 1, 0],
	])
	assert.deepEqual(secondaryUomProblems(rows, "Stage"), [])
	assert.deepEqual(secondaryUomGrid(rows, stages, ["Box", "Kg"]).defaults, { Cut: "", Piece: "Box", Pack: "" }, "the grid reads back what it wrote")
})

test("every stage needs a Mandatory UOM or a Default once the Item has secondary UOMs", () => {
	const rows = [{ stage: "Cut", uom: "Kg", is_default: 0, is_mandatory: 1 }, { stage: "Pack", uom: "Box", is_default: 1, is_mandatory: 0 }]
	const stageMessages = (list) => secondaryUomProblems(list, "Stage", ["Cut", "Piece", "Pack"]).map((problem) => problem.message)
	assert.deepEqual(stageMessages(rows), ["Stage Piece: select a Default Secondary UOM or tick a Manage Stock one."])
	assert.deepEqual(stageMessages([]), [], "an Item without secondary UOMs is fine")
	assert.deepEqual(stageMessages([...rows, { stage: "Piece", uom: "Kg", is_default: 1, is_mandatory: 0 }]), [])
})

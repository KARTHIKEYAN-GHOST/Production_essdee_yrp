import assert from "node:assert/strict"
import test from "node:test"

import {
	buildFabricPayload,
	fabricContractItemText,
	fabricMatrixQuantities,
	fabricMatrixSecondaryQuantities,
	fabricSortedReceivables,
	hydrateFabricRows,
} from "../src/departments/fabric-store/fabricCalculate.js"
import { buildFabricMatrices, matrixCellIndex } from "../src/departments/fabric-store/fabricMatrix.js"
import { groupItemsForDisplay } from "../src/engine/stock/groupItemsForDisplay.js"
import {
	getKnittingContractFields,
	getKnittingContractPayload,
} from "../../essdee_yrp/public/js/work_order_knitting_contract.js"

const ATTRIBUTES = { colour: "Colour", dia: "Dia" }
const CLOTH = "34s Combed Cotton"
const YARN = "34s Combed Yarn"

function knittingContextWithAccessories() {
	const yarnInput = { key: "input:0", item: YARN, attrs: {}, uom: "Kg", qty_per_output: 1.05 }
	return {
		attributes: ATTRIBUTES,
		rows: [{
			fabric_row: "F-1",
			kind: "knitting",
			manual_io: true,
			reference_routed: true,
			cloth_item: CLOTH,
			secondary_uom: "Roll",
			has_colour: true,
			greige_colour: "Greige",
			colour_options: ["Greige"],
			qty_rows: [
				{
					key: "M1:0::Main Fabric",
					matrix_key: "M1:0",
					fabric_type: "Main Fabric",
					output_item: CLOTH,
					output_uom: "Kg",
					output_secondary_uom: "Roll",
					out_attrs: { Dia: "24 Dia" },
					target_attrs: { Dia: "24 Dia", Colour: "Red" },
					knit_colour: "Greige",
					knit_dia: "24 Dia",
					reference_item_variant: `${CLOTH}-24 Dia-Red`,
					program: 80,
					prefill: 80,
					secondary_prefill: 4,
					knitting_inputs: [{ ...yarnInput, prefill: 84 }],
				},
				{
					key: "M1:0::Folding Fabric",
					matrix_key: "M1:0",
					fabric_type: "Folding Fabric",
					output_item: CLOTH,
					output_uom: "Kg",
					output_secondary_uom: "Roll",
					out_attrs: { Dia: "24 Dia" },
					target_attrs: { Dia: "24 Dia", Colour: "Red" },
					knit_colour: "Greige",
					knit_dia: "24 Dia",
					reference_item_variant: `${CLOTH}-24 Dia-Red`,
					program: 20,
					prefill: 20,
					secondary_prefill: 1,
					knitting_inputs: [{ ...yarnInput, prefill: 21 }],
				},
				{
					key: "M1:0::Neck Seri Fabric",
					matrix_key: "M1:0",
					fabric_type: "Neck Seri Fabric",
					output_item: CLOTH,
					output_uom: "Kg",
					output_secondary_uom: "Roll",
					out_attrs: { Dia: "24 Dia" },
					target_attrs: { Dia: "24 Dia", Colour: "Red" },
					knit_colour: "Greige",
					knit_dia: "24 Dia",
					reference_item_variant: `${CLOTH}-24 Dia-Red`,
					program: 10,
					prefill: 10,
					secondary_prefill: 1,
					knitting_inputs: [{ ...yarnInput, prefill: 10.5 }],
				},
			],
		}],
	}
}

test("manual knitting keeps Main Fabric and two same-variant accessories separate while consolidating yarn", () => {
	const context = knittingContextWithAccessories()
	const [row] = hydrateFabricRows(context)

	// Yarn deliverables consolidate into one row across all three fabric types
	assert.equal(row.manualEntry.manualDeliverables.length, 1)
	assert.equal(row.manualEntry.manualDeliverables[0].item, YARN)
	assert.equal(row.manualEntry.manualDeliverables[0].qty, 115.5)

	// Fabric receivables keep Main Fabric, Folding Fabric, Neck Seri Fabric separate on same 24 Dia Greige
	const receivables = fabricSortedReceivables(row)
	assert.deepEqual(
		receivables.map((item) => [item.fabric_type, item.qty, item.secondary_qty, item.secondary_uom]),
		[
			["Main Fabric", 80, 4, "Roll"],
			["Folding Fabric", 20, 1, "Roll"],
			["Neck Seri Fabric", 10, 1, "Roll"],
		],
	)
	assert.deepEqual(fabricContractItemText(receivables[0]), { title: "Greige · 24 Dia", subtitle: "Main Fabric" })
	assert.deepEqual(fabricContractItemText(receivables[1]), { title: "Greige · 24 Dia", subtitle: "Folding Fabric" })
	assert.deepEqual(fabricContractItemText(receivables[2]), { title: "Greige · 24 Dia", subtitle: "Neck Seri Fabric" })
	// Yarn deliverables keep the yarn name (with or without attributes)
	assert.deepEqual(fabricContractItemText(row.manualEntry.manualDeliverables[0]), { title: YARN, subtitle: "" })
	assert.deepEqual(
		fabricContractItemText({ item: YARN, attrs: { Colour: "Greige" } }),
		{ title: "Greige", subtitle: YARN },
	)
	// Fabric receivable without fabric_type keeps showing the cloth item name in small muted style
	assert.deepEqual(
		fabricContractItemText({ item: CLOTH, attrs: { Colour: "Greige", Dia: "24 Dia" }, fabric_type: "" }),
		{ title: "Greige · 24 Dia", subtitle: CLOTH },
	)

	// Tick yarn deliverable, edit rolls, and verify payload preserves fabric_type and secondary_qty per line
	row.manualEntry.manualDeliverables[0].selected = true
	receivables[0].secondary_qty = 5
	receivables[1].secondary_qty = 2
	receivables[2].secondary_qty = 1

	const payload = buildFabricPayload(context, [row])
	assert.equal(payload.rows.length, 1)
	assert.deepEqual(
		payload.rows[0].entries.map((entry) => ({
			matrix_key: entry.matrix_key,
			fabric_type: entry.fabric_type,
			qty: entry.qty,
			secondary_qty: entry.secondary_qty,
		})),
		[
			{ matrix_key: "M1:0", fabric_type: "Main Fabric", qty: 80, secondary_qty: 5 },
			{ matrix_key: "M1:0", fabric_type: "Folding Fabric", qty: 20, secondary_qty: 2 },
			{ matrix_key: "M1:0", fabric_type: "Neck Seri Fabric", qty: 10, secondary_qty: 1 },
		],
	)
})

test("Desk knitting contract exposes separate fabric_type and Roll fields matching /web payload", () => {
	const context = knittingContextWithAccessories()
	const rows = hydrateFabricRows(context)
	const fields = getKnittingContractFields(rows)
	const names = fields.map((field) => field.fieldname).filter(Boolean)

	assert.ok(names.includes("contract_1_1_0") === false)
	assert.ok(names.includes("contract_0_1_0"))
	assert.ok(names.includes("contract_0_1_1"))
	assert.ok(names.includes("contract_0_1_2"))
	assert.ok(names.includes("contract_sec_0_0"))
	assert.ok(names.includes("contract_sec_0_1"))
	assert.ok(names.includes("contract_sec_0_2"))

	// Desk receivable descriptions drop the cloth name and highlight fabric_type (HTML-escaped)
	const byName = Object.fromEntries(fields.filter((f) => f.fieldname).map((f) => [f.fieldname, f]))
	assert.match(byName.contract_0_1_0.description, /class="yrp-knitting-contract-fabric-type"[^>]*>Main Fabric<\/span>/)
	assert.doesNotMatch(byName.contract_0_1_0.description, new RegExp(CLOTH))
	assert.match(byName.contract_0_1_1.description, /class="yrp-knitting-contract-fabric-type"[^>]*>Folding Fabric<\/span>/)
	assert.equal(byName.contract_pick_0_0.label, YARN)

	// Desk escapes HTML in fabric_type and keeps item name when fabric_type is blank
	const specialCtx = knittingContextWithAccessories()
	specialCtx.rows[0].qty_rows = [
		{ ...specialCtx.rows[0].qty_rows[0], fabric_type: 'Neck <Rib> & "Trim"' },
		{ ...specialCtx.rows[0].qty_rows[1], key: "M1:0::plain", fabric_type: "", out_attrs: { Dia: "26 Dia" }, knit_dia: "26 Dia" },
	]
	const specialFields = getKnittingContractFields(hydrateFabricRows(specialCtx))
	const specialByName = Object.fromEntries(specialFields.filter((f) => f.fieldname).map((f) => [f.fieldname, f]))
	assert.equal(specialByName.contract_0_1_0.description, CLOTH)
	assert.ok(specialByName.contract_0_1_1.description.includes("Neck &lt;Rib&gt; &amp; &quot;Trim&quot;"))
	assert.ok(!specialByName.contract_0_1_1.description.includes("<Rib>"))

	const values = {
		contract_pick_0_0: 1,
		contract_0_0_0: 115.5,
		contract_0_1_0: 80,
		contract_sec_0_0: 4,
		contract_0_1_1: 20,
		contract_sec_0_1: 1,
		contract_0_1_2: 10,
		contract_sec_0_2: 1,
	}
	const result = getKnittingContractPayload(context, rows, values)
	assert.equal(result.error, "")
	assert.deepEqual(
		result.payload.rows[0].entries.map((e) => [e.fabric_type, e.qty, e.secondary_qty]),
		[
			["Main Fabric", 80, 4],
			["Folding Fabric", 20, 1],
			["Neck Seri Fabric", 10, 1],
		],
	)
})

test("dyeing matrix separates Main Fabric and accessories sharing the same Dia and Colour with independent rolls", () => {
	const qtyRows = [
		{
			key: "M2:0::Folding Fabric",
			matrix_key: "M2:0",
			fabric_type: "Folding Fabric",
			out_attrs: { Dia: "24 Dia", Colour: "Red" },
			target_attrs: { Dia: "24 Dia", Colour: "Red" },
			input_specs: [{ item: CLOTH, attrs: { Dia: "24 Dia", Colour: "Greige" }, qty: 1 }],
			knitting_inputs: [],
			prefill: 20,
			secondary_prefill: 1,
			output_secondary_uom: "Roll",
			source_available: 20,
			source_pool_key: `${CLOTH}-24 Dia-Greige|Folding Fabric`,
		},
		{
			key: "M2:0::Main Fabric",
			matrix_key: "M2:0",
			fabric_type: "Main Fabric",
			out_attrs: { Dia: "24 Dia", Colour: "Red" },
			target_attrs: { Dia: "24 Dia", Colour: "Red" },
			input_specs: [{ item: CLOTH, attrs: { Dia: "24 Dia", Colour: "Greige" }, qty: 1 }],
			knitting_inputs: [],
			prefill: 80,
			secondary_prefill: 4,
			output_secondary_uom: "Roll",
			source_available: 80,
			source_pool_key: `${CLOTH}-24 Dia-Greige|Main Fabric`,
		},
		{
			key: "M2:0::Neck Seri Fabric",
			matrix_key: "M2:0",
			fabric_type: "Neck Seri Fabric",
			out_attrs: { Dia: "24 Dia", Colour: "Red" },
			target_attrs: { Dia: "24 Dia", Colour: "Red" },
			input_specs: [{ item: CLOTH, attrs: { Dia: "24 Dia", Colour: "Greige" }, qty: 1 }],
			knitting_inputs: [],
			prefill: 10,
			secondary_prefill: 1,
			output_secondary_uom: "Roll",
			source_available: 10,
			source_pool_key: `${CLOTH}-24 Dia-Greige|Neck Seri Fabric`,
		},
	]
	const context = {
		attributes: ATTRIBUTES,
		rows: [{ fabric_row: "F-1", kind: "dyeing", cloth_item: CLOTH, secondary_uom: "Roll", qty_rows: qtyRows }],
	}
	const [row] = hydrateFabricRows(context)
	const [matrix] = row.matrices

	assert.equal(matrix.hasFabricType, true)
	// Main Fabric always sorts first, then accessories alphabetically
	assert.deepEqual(
		matrix.rows.map((r) => [r.fabricType, r.label, r.available]),
		[
			["Main Fabric", "24 Dia", 80],
			["Folding Fabric", "24 Dia", 20],
			["Neck Seri Fabric", "24 Dia", 10],
		],
	)

	const mainIndex = matrixCellIndex(matrix, matrix.rows[0].key, "Red")
	const foldIndex = matrixCellIndex(matrix, matrix.rows[1].key, "Red")
	const neckIndex = matrixCellIndex(matrix, matrix.rows[2].key, "Red")
	assert.equal(fabricMatrixQuantities(row).get(mainIndex), 80)
	assert.equal(fabricMatrixSecondaryQuantities(row).get(mainIndex), 4)
	fabricMatrixSecondaryQuantities(row).set(foldIndex, 2)
	assert.equal(fabricMatrixSecondaryQuantities(row).get(foldIndex), 2)
	assert.equal(fabricMatrixSecondaryQuantities(row).get(neckIndex), 1)

	const payload = buildFabricPayload(context, [row])
	assert.deepEqual(
		payload.rows[0].entries.map((entry) => [entry.fabric_type, entry.qty, entry.secondary_qty]),
		[
			["Folding Fabric", 20, 2],
			["Main Fabric", 80, 4],
			["Neck Seri Fabric", 10, 1],
		],
	)
})

test("groupItemsForDisplay keeps same-variant rows with different fabric_type separate", () => {
	const groups = [{
		attributes: ["Dia", "Colour"],
		primary_attribute: null,
		primary_attribute_values: [],
		items: [
			{
				name: CLOTH,
				fabric_type: "Main Fabric",
				attributes: { Dia: "24 Dia", Colour: "Red" },
				dimensions: { lot: "LOT-1" },
				default_uom: "Kg",
				values: { default: { qty: 80, pending_quantity: 80, ref_docname: "WOD-1" } },
			},
			{
				name: CLOTH,
				fabric_type: "Folding Fabric",
				attributes: { Dia: "24 Dia", Colour: "Red" },
				dimensions: { lot: "LOT-1" },
				default_uom: "Kg",
				values: { default: { qty: 20, pending_quantity: 20, ref_docname: "WOD-2" } },
			},
			{
				name: CLOTH,
				fabric_type: "Neck Seri Fabric",
				attributes: { Dia: "24 Dia", Colour: "Red" },
				dimensions: { lot: "LOT-1" },
				default_uom: "Kg",
				values: { default: { qty: 10, pending_quantity: 10, ref_docname: "WOD-3" } },
			},
		],
	}]
	const displayed = groupItemsForDisplay(groups)
	assert.equal(displayed[0].items.length, 3)
	assert.deepEqual(
		displayed[0].items.map((item) => [item.fabric_type, item.values.default.qty]),
		[
			["Main Fabric", 80],
			["Folding Fabric", 20],
			["Neck Seri Fabric", 10],
		],
	)
})

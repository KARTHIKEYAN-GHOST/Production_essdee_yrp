import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

import { lotwiseSummaryMetrics } from "../src/departments/pd/lotwiseTotals.js"
import { mergeComputedValues } from "../src/departments/pd/pdViews.js"

const rail = readFileSync(new URL("../src/departments/pd/components/LotwiseTotalsRail.vue", import.meta.url), "utf8")
const values = {
	total_qty: 20, total_selling_value: 4200, total_weight: 2, total_cloth_value: 1672, cloth_value_per_piece: 83.6,
	production_cost_per_piece: 20, production_cost: 2072, total_trade_discount: 420, total_other_cost: 20,
	gst_value: 189, cost_price: 2701, avg_cost_per_piece: 135.05, avg_rate_per_piece: 210, profit: 1499,
	profit_percent: 55.5, profit_percent_markdown: 35.69,
	per_piece_totals: {
		total_selling_value: 210, total_weight: 0.1, total_cloth_value: 83.6, production_cost: 103.6,
		total_trade_discount: 21, total_other_cost: 1, gst_value: 9.45, cost_price: 135.05, profit: 74.95,
	},
}
const TODAY = [
	["Total Qty", "20"], ["Total Selling Value", "₹4,200"], ["Total Weight", "2"], ["Total Cloth Value", "₹1,672"],
	["Cloth Value / Piece", "₹83.6"], ["Production Cost / Piece", "₹20"], ["Production Cost", "₹2,072"],
	["Trade Discount", "₹420"], ["Other Cost", "₹20"], ["GST Value", "₹189"], ["Cost Price", "₹2,701"],
	["Avg Cost / Piece", "₹135.05"], ["Avg Rate / Piece", "₹210"], ["Profit", "₹1,499"],
	["Profit % (Markup)", "55.5%"], ["Profit % (Markdown)", "35.69%"],
]
const pairs = (metrics) => metrics.map(({ label, display }) => [label, display])

test("Per Piece off shows today's labels and totals", () => {
	assert.deepEqual(pairs(lotwiseSummaryMetrics(values, false)), TODAY)
})

test("Per Piece on shows the server's per-piece totals with per-piece labels", () => {
	assert.deepEqual(pairs(lotwiseSummaryMetrics(values, true)), [
		["Total Qty", "20"], ["Selling Value / Piece", "₹210"], ["Weight / Piece", "0.1"],
		["Total Cloth Value / Piece", "₹83.6"], ["Cloth Value / Piece", "₹83.6"], ["Production Cost / Piece", "₹20"],
		["Total Production Cost / Piece", "₹103.6"], ["Trade Discount / Piece", "₹21"],
		["Other Cost / Piece", "₹1"], ["GST Value / Piece", "₹9.45"], ["Cost Price / Piece", "₹135.05"],
		["Avg Cost / Piece", "₹135.05"], ["Avg Rate / Piece", "₹210"], ["Profit / Piece", "₹74.95"],
		["Profit % (Markup)", "55.5%"], ["Profit % (Markdown)", "35.69%"],
	])
})

test("Per Piece on without server per-piece values shows zero, not totals", () => {
	const { per_piece_totals: _ignored, ...withoutPerPiece } = values
	const metric = lotwiseSummaryMetrics(withoutPerPiece, true).find(({ fieldname }) => fieldname === "cost_price")
	assert.equal(metric.display, "₹0")
})

test("the totals rail renders the summary metrics behind a Per Piece checkbox", () => {
	assert.match(rail, /lotwiseSummaryMetrics\(props\.values, perPiece\.value\)/)
	assert.match(rail, /<Checkbox[^>]*v-model="perPiece"[^>]*binary/)
	assert.match(rail, />Per Piece</)
})

test("a live recalculation refreshes the per-piece totals", () => {
	const merged = mergeComputedValues({ gst: 5, per_piece_totals: { profit: 1 } }, { per_piece_totals: { profit: 2 } })
	assert.deepEqual(merged, { gst: 5, per_piece_totals: { profit: 2 } })
})

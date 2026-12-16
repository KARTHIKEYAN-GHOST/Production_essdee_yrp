import test from "node:test"
import assert from "node:assert/strict"

import {
	LOT_NOT_LINKED,
	LOT_NOT_LINKED_PO_CREATED,
	LOTS_CLOSED,
	NO_WORK_ORDER,
	PO_CREATED,
	TA_NOT_CREATED,
	dashboardOptions,
	dashboardTotals,
	emptyDashboardFilters,
	filterDashboardRows,
	groupDashboardRows,
	statusCards,
	statusTone,
} from "../src/departments/planning/dashboard/dashboardRows.js"

const lot = (values) => ({
	has_work_order: true,
	status: "In sewing",
	status_rank: 1000,
	qty: 100,
	ppo_qty: 100,
	cut: 0,
	stitch: 0,
	packed: 0,
	dispatch: 0,
	to_alternative: 0,
	balance: 100,
	ta_not_created: false,
	...values,
})

const rows = [
	lot({ lot: "L-1", ppo: "PPO-1", item: "A", status: "In sewing", status_rank: 1000, qty: 400, cut: 410, ta_not_created: true }),
	lot({ lot: "L-2", ppo: "PPO-1", item: "A", status: PO_CREATED, status_rank: 400, has_work_order: false, qty: 300, ta_not_created: true }),
	lot({ lot: "L-3", ppo: "PPO-1", item: "A", status: "In sewing", status_rank: 1000, qty: 200, ta_not_created: false }),
	lot({ lot: "L-4", ppo: "PPO-2", item: "B", status: "Dispatched", status_rank: 1300, qty: 500, cut: 520, dispatch: 500, balance: 0, ta_not_created: false }),
	{ lot: null, ppo: "PPO-3", item: "C", status: LOT_NOT_LINKED, status_rank: 100, ppo_qty: null, has_work_order: false, ta_not_created: true },
	{ lot: null, ppo: "PPO-4", item: "D", status: LOT_NOT_LINKED_PO_CREATED, status_rank: 200, ppo_qty: null, has_work_order: false, ta_not_created: false },
	{ lot: null, ppo: "PPO-5", item: "E", status: LOTS_CLOSED, status_rank: 300, closed_lots: "L-9 (Closed)", ppo_qty: null, has_work_order: false, ta_not_created: false },
]

const ppos = {
	"PPO-1": { item: "A", item_name: "Alpha", boxes: 90, pieces: 900 },
	"PPO-2": { item: "B", item_name: "Beta", boxes: 50, pieces: 500 },
	"PPO-3": { item: "C", item_name: "Gamma", boxes: 20, pieces: null },
	"PPO-4": { item: "D", item_name: "Delta", boxes: 10, pieces: null },
	"PPO-5": { item: "E", item_name: "Epsilon", boxes: 15, pieces: null },
}

const data = { as_of: "2026-12-16", ppos, lots: rows }

test("T&A Not Created sits next to early-stage cards with red tone and clear mix subtitle", () => {
	const cards = statusCards(rows)
	assert.deepEqual(
		cards.map((card) => card.status),
		[LOT_NOT_LINKED, LOT_NOT_LINKED_PO_CREATED, LOTS_CLOSED, TA_NOT_CREATED, PO_CREATED, "In sewing", "Dispatched"],
	)
	assert.equal(statusTone(TA_NOT_CREATED), "red")

	const taCard = cards.find((card) => card.status === TA_NOT_CREATED)
	assert.equal(taCard.count, 3)
	assert.equal(taCard.lotCount, 2)
	assert.equal(taCard.ppoCount, 1)
	assert.equal(taCard.pieces, 710) // 410 (cut) + 300 (qty) + 0 (unlinked PPO)
	assert.equal(taCard.caption, "2 lots + 1 PPO · 710 pcs")

	// Overlapping view: sibling cards keep their full counts and pieces.
	assert.equal(cards.find((card) => card.status === LOT_NOT_LINKED).count, 1)
	assert.equal(cards.find((card) => card.status === PO_CREATED).count, 1)
	assert.equal(cards.find((card) => card.status === "In sewing").count, 2)
	assert.equal(cards.find((card) => card.status === "In sewing").pieces, 610)
})

test("T&A Not Created subtitle adapts for lots-only and PPOs-only mixes", () => {
	const lotsOnly = statusCards([rows[0], rows[1]]).find((card) => card.status === TA_NOT_CREATED)
	assert.equal(lotsOnly.caption, "2 lots · 710 pcs")

	const pposOnly = statusCards([rows[4]]).find((card) => card.status === TA_NOT_CREATED)
	assert.equal(pposOnly.caption, "1 PPO")

	const ppoWithPieces = statusCards([{ ...rows[4], ppo_qty: 250 }]).find((card) => card.status === TA_NOT_CREATED)
	assert.equal(ppoWithPieces.caption, "1 PPO · 250 pcs")

	// When no PPO-only cards exist, T&A Not Created still appears at the front (before PO Created).
	assert.equal(statusCards([rows[0], rows[1]])[0].status, TA_NOT_CREATED)
})

test("Clicking T&A Not Created filters to both matching lots and lot-less PPOs", () => {
	const filtered = filterDashboardRows(rows, { ...emptyDashboardFilters(), status: [TA_NOT_CREATED] })
	assert.deepEqual(
		filtered.map((row) => [row.ppo, row.lot]),
		[
			["PPO-1", "L-1"],
			["PPO-1", "L-2"],
			["PPO-3", null],
		],
	)
})

test("Header totals stay consistent and unpolluted by T&A Not Created", () => {
	const all = dashboardTotals(data, emptyDashboardFilters())
	assert.equal(all.rows.length, 4) // L-1, L-2, L-3, L-4
	assert.equal(all.open.length, 2) // L-1, L-3 (with WO, not dispatched)
	assert.equal(all.lots.length - all.open.length, 1) // L-4 (dispatched)
	assert.equal(all.notStarted.length, 1) // L-2 (no WO)
	assert.equal(all.open.length + (all.lots.length - all.open.length) + all.notStarted.length, all.rows.length)

	const filtered = dashboardTotals(data, { ...emptyDashboardFilters(), status: [TA_NOT_CREATED] })
	assert.equal(filtered.tableRows.length, 3) // 2 lots + 1 PPO
	assert.equal(filtered.rows.length, 2) // L-1, L-2
	assert.equal(filtered.open.length, 1) // L-1
	assert.equal(filtered.notStarted.length, 1) // L-2
	assert.equal(filtered.open.length + (filtered.lots.length - filtered.open.length) + filtered.notStarted.length, filtered.rows.length)
})

test("Status dropdown lists T&A Not Created with its mix hint; grouping ignores the overlapping flag", () => {
	const options = dashboardOptions(rows, emptyDashboardFilters(), "status", ppos)
	assert.deepEqual(
		options.map((option) => option.value),
		[LOT_NOT_LINKED, LOT_NOT_LINKED_PO_CREATED, LOTS_CLOSED, TA_NOT_CREATED, PO_CREATED, "In sewing", "Dispatched"],
	)
	assert.equal(options.find((option) => option.value === TA_NOT_CREATED).hint, "2 lots + 1 PPO")

	const group = groupDashboardRows([rows[0]])[0]
	assert.equal(group.status, "In sewing")
	assert.equal(group.otherStatuses, 0)
	assert.equal(group.breakdown, "In sewing: 1")
})

test("T&A Not Created card is omitted when every eligible row has a T&A", () => {
	const allCovered = [rows[2], rows[3], rows[5], rows[6], lot({ lot: "L-5", ppo: "PPO-6", status: NO_WORK_ORDER, status_rank: 0, has_work_order: false, ta_not_created: false })]
	assert.ok(!statusCards(allCovered).some((card) => card.status === TA_NOT_CREATED))
	assert.ok(!dashboardOptions(allCovered, emptyDashboardFilters(), "status", ppos).some((option) => option.value === TA_NOT_CREATED))
})

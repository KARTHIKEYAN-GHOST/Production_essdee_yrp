import { readFileSync } from "node:fs"
import test from "node:test"
import assert from "node:assert/strict"

import {
	IN_CUTTING,
	NO_DC_GRN_STATUSES,
	NO_WORK_ORDER,
	PO_CREATED,
	TA_NOT_CREATED,
	dashboardCsv,
	dashboardOptions,
	dashboardTableMode,
	dashboardTotals,
	filterDashboardRows,
	groupDashboardRows,
	hasDashboardFilter,
	isPoCreatedStatusFilter,
	isProcessStatusFilter,
	isProcessTotalsFilter,
	isSplitTaStatusFilter,
	rowDrill,
	shouldDrillPpoClick,
	showBalanceColumn,
	showCuttingDatesColumn,
	showPreviousStageColumn,
	sortDashboardRows,
	statusCards,
	statusTone,
	tileDrill,
} from "../src/departments/planning/dashboard/dashboardRows.js"
import { windowRows } from "../src/departments/planning/dashboard/rowWindow.js"
import { dashboardTiles } from "../src/departments/planning/dashboard/summaryCards.js"

const ppos = {
	"PPO-1": { item: "A", item_name: "Alpha", boxes: 100, pieces_per_box: 10, pieces: 1000, conversion: "packing combo", delivery: "2026-10-01" },
	"PPO-2": { item: "B", item_name: "Beta", boxes: 50.5, pieces_per_box: null, pieces: null, conversion: "", delivery: "2026-12-01" },
	"PPO-3": { item: "C", item_name: "Gamma", boxes: 1000, pieces_per_box: 5, pieces: 1000, conversion: "stored in pieces", delivery: "2026-12-01" },
}
const lot = (values) => ({ has_work_order: true, cut: 0, stitch: 0, packed: 0, dispatch: 0, to_alternative: 0, total: 0, balance: 0, qty: 0, ppo_qty: 0, ...values })
const rows = [
	lot({ lot: "L-2", ppo: "PPO-1", item: "A", status: "In sewing", status_rank: 500, delivery: "2026-10-01", qty: 400, cut: 410, stitch: 100, total: 410, ppo_qty: 400, balance: 400 }),
	lot({ lot: "L-1", ppo: "PPO-1", item: "A", status: "Dispatched", status_rank: 800, delivery: "2026-10-01", qty: 500, cut: 520, stitch: 520, packed: 500, dispatch: 500, total: 520, ppo_qty: 500, balance: 0 }),
	lot({ lot: "L-10", ppo: "PPO-2", item: "B", status: "Fabric not received", status_rank: 100, delivery: "2026-12-01", qty: 300, total: 300, balance: 0 }),
	{ lot: "L-3", ppo: "PPO-1", item: "A", status: NO_WORK_ORDER, status_rank: 0, has_work_order: false, delivery: "2026-10-01", qty: 50, ppo_qty: 100, cut: 0, stitch: 0, packed: 0, dispatch: 0, to_alternative: 0, total: 0, balance: 100 },
]
const data = { as_of: "2026-11-06", ppos, lots: rows }
const empty = { ppo: [], lot: [], item: [], status: [] }

test("filters narrow rows and options ignore their own filter", () => {
	const filters = { ...empty, status: ["In sewing"] }
	assert.deepEqual(filterDashboardRows(rows, filters).map((row) => row.lot), ["L-2"])
	assert.deepEqual(dashboardOptions(rows, filters, "status", ppos).map((option) => option.value), ["Fabric not received", "In sewing", "Dispatched", NO_WORK_ORDER])
	assert.deepEqual(dashboardOptions(rows, filters, "ppo", ppos), [{ value: "PPO-1", hint: "Alpha · 1 lot" }])
	assert.deepEqual(dashboardOptions(rows, { ...empty, item: ["B"] }, "lot", ppos), [{ value: "L-10", hint: "B" }])
})

test("tiles add up exactly the table rows, with or without a filter", () => {
	const all = dashboardTotals(data, empty)
	assert.deepEqual([all.ppoCount, all.allPpoCount, all.lots.length, all.open.length, all.notStarted.length, all.ppoWithWorkOrders], [2, 3, 3, 2, 1, 2])
	assert.deepEqual([all.ppoQty, all.lotQty, all.notPlanned, all.cut, all.dispatched, all.moved, all.balance], [1000, 1250, 50, 930, 500, 0, 500])
	assert.deepEqual(all.withoutPieces, [{ name: "PPO-2", boxes: 50.5 }])
	assert.deepEqual(all.overPlanned, [{ name: "PPO-2", over: 300 }])
	assert.deepEqual(all.late.map((row) => row.lot), ["L-2"])
	const filtered = dashboardTotals(data, { ...empty, item: ["B"] })
	assert.deepEqual([filtered.ppoCount, filtered.ppoQty, filtered.notPlanned, filtered.withoutPieces.length], [1, 0, 0, 1])
})

test("every card equals the sum of its table column for each filter, sets counted once", () => {
	const cutting = lot({ lot: "L-20", ppo: "PPO-3", item: "C", status: "In cutting", status_rank: 400, qty: 900, ppo_qty: 900, total: 900, cut: 0, balance: 900, is_set: true })
	const moved = lot({ lot: "L-21", ppo: "PPO-3", item: "C", status: "In cutting", status_rank: 400, qty: 100, ppo_qty: 100, cut: 100, dispatch: 10, to_alternative: 30, balance: 90 })
	const all = { ...data, lots: [...rows, cutting, moved] }
	const column = (list, field) => list.reduce((total, row) => total + (row[field] || 0), 0)
	for (const filters of [empty, { ...empty, status: ["In cutting"] }, { ...empty, item: ["A"] }, { ...empty, lot: ["L-2", "L-21"] }]) {
		const totals = dashboardTotals(all, filters)
		const grouped = groupDashboardRows(totals.rows)
		assert.equal(totals.ppoQty, column(totals.rows, "ppo_qty"))
		assert.equal(totals.lotQty, column(totals.rows, "qty"))
		assert.equal(totals.cut, column(totals.rows, "cut"))
		assert.equal(totals.dispatched + totals.moved, column(totals.rows, "dispatch") + column(totals.rows, "to_alternative"))
		assert.equal(totals.balance, column(totals.rows, "balance"))
		assert.equal(totals.balance, totals.ppoQty - totals.dispatched)
		assert.equal(totals.notPlanned, grouped.reduce((total, row) => total + Math.max(row.ppo_qty - row.qty, 0), 0))
	}
	const inCutting = dashboardTotals(all, { ...empty, status: ["In cutting"] })
	assert.deepEqual([inCutting.ppoCount, inCutting.ppoQty, inCutting.cut, inCutting.balance, inCutting.moved, inCutting.setLots], [1, 1000, 100, 990, 30, 1])
	const grouped = groupDashboardRows(inCutting.rows)
	assert.deepEqual([grouped[0].balance, grouped[0].to_alternative, grouped[0].is_set], [990, 30, true])
})

test("status cards add up to the rows and use Lot pcs for lots with no Work Order", () => {
	const cards = statusCards(dashboardTotals(data, empty).rows)
	assert.deepEqual(cards.map((card) => [card.status, card.count, card.pieces]), [
		["Fabric not received", 1, 300], ["In sewing", 1, 410], ["Dispatched", 1, 520], [NO_WORK_ORDER, 1, 50],
	])
})

test("fabric process statuses order by rank between Fabric not received and Waiting for cutting", () => {
	const processRows = [
		lot({ lot: "P-1", ppo: "PPO-3", item: "C", status: "Waiting for cutting", status_rank: 200, qty: 50 }),
		lot({ lot: "P-2", ppo: "PPO-3", item: "C", status: "Washing", status_rank: 103, qty: 40 }),
		lot({ lot: "P-3", ppo: "PPO-3", item: "C", status: "Knitting", status_rank: 101, qty: 30 }),
		lot({ lot: "P-4", ppo: "PPO-3", item: "C", status: "Dyeing", status_rank: 102, qty: 20 }),
		{ lot: "P-5", ppo: "PPO-3", item: "C", status: "Fabric not received", status_rank: 100, has_work_order: false, qty: 70, total: 0 },
	]
	assert.deepEqual(statusCards(processRows).map((card) => [card.status, card.pieces]), [
		["Fabric not received", 70], ["Knitting", 30], ["Dyeing", 20], ["Washing", 40], ["Waiting for cutting", 50],
	])
	assert.deepEqual(dashboardOptions(processRows, empty, "status", ppos).map((option) => option.value), ["Fabric not received", "Knitting", "Dyeing", "Washing", "Waiting for cutting"])
	const group = groupDashboardRows(processRows.slice(0, 4))[0]
	assert.equal(group.status, "Knitting")
	assert.equal(group.breakdown, "Knitting: 1\nDyeing: 1\nWashing: 1\nWaiting for cutting: 1")
	assert.deepEqual(sortDashboardRows(processRows, { key: "status", direction: 1 }, ppos).map((row) => row.lot), ["P-5", "P-3", "P-4", "P-2", "P-1"])
	assert.deepEqual(["Knitting", "In cutting", NO_WORK_ORDER].map(statusTone), ["process", "amber", "neutral"])
})

test("PO Created and Yarn / Fabric Received sit before fabric processes and a split lot counts in both cards", () => {
	const split = { status: PO_CREATED, status_rank: 100, pieces: 600 }
	const purchaseRows = [
		lot({ lot: "S-1", ppo: "PPO-3", item: "C", status: "Knitting", status_rank: 301, total: 1000, qty: 1000, purchase_split: split }),
		{ lot: "S-2", ppo: "PPO-3", item: "C", status: PO_CREATED, status_rank: 100, has_work_order: false, qty: 500, total: 0 },
		{ lot: "S-3", ppo: "PPO-3", item: "C", status: "Yarn / Fabric Received", status_rank: 200, has_work_order: false, qty: 300, total: 0 },
		{ lot: "S-4", ppo: "PPO-3", item: "C", status: NO_WORK_ORDER, status_rank: 0, has_work_order: false, qty: 50, total: 0 },
	]
	assert.deepEqual(statusCards(purchaseRows).map((card) => [card.status, card.count, card.pieces]), [
		[PO_CREATED, 2, 1100], ["Yarn / Fabric Received", 1, 300], ["Knitting", 1, 400], [NO_WORK_ORDER, 1, 50],
	])
	assert.deepEqual(filterDashboardRows(purchaseRows, { ...empty, status: [PO_CREATED] }).map((row) => row.lot), ["S-1", "S-2"])
	assert.deepEqual(dashboardOptions(purchaseRows, empty, "status", ppos).map((option) => [option.value, option.hint]), [
		[PO_CREATED, "2 lots"], ["Yarn / Fabric Received", "1 lot"], ["Knitting", "1 lot"], [NO_WORK_ORDER, "1 lot"],
	])
	assert.equal(groupDashboardRows(purchaseRows.slice(0, 3))[0].breakdown, "PO Created: 2\nYarn / Fabric Received: 1\nKnitting: 1")
	assert.deepEqual([PO_CREATED, "Yarn / Fabric Received"].map(statusTone), ["amber", "blue"])
})

test("group by PPO sums lots and their PPO shares and shows the furthest-behind open status", () => {
	const groups = groupDashboardRows(rows)
	const first = groups.find((row) => row.ppo === "PPO-1")
	assert.equal(first.lotCount, 3)
	assert.equal(first.lot, "L-2, L-1, L-3")
	assert.deepEqual([first.qty, first.ppo_qty, first.balance], [950, 1000, 500])
	assert.equal(first.cut, 930)
	assert.equal(first.dispatch, 500)
	assert.equal(first.status, NO_WORK_ORDER)
	assert.equal(first.otherStatuses, 2)
	assert.equal(groupDashboardRows([rows[1]])[0].status, "Dispatched")
	assert.equal(groupDashboardRows([rows[0], rows[1]])[0].status, "In sewing")
})

test("sorting is numeric-aware and reversible; rows render in scroll chunks", () => {
	const byLot = sortDashboardRows(rows, { key: "lot", direction: 1 }, ppos).map((row) => row.lot)
	assert.deepEqual(byLot, ["L-1", "L-2", "L-3", "L-10"])
	const byCut = sortDashboardRows(rows, { key: "cut", direction: -1 }, ppos).map((row) => row.lot)
	assert.equal(byCut[0], "L-1")
	const many = Array.from({ length: 120 }, (_, index) => ({ lot: String(index) }))
	assert.deepEqual([windowRows(many, 60).rows.length, windowRows(many, 60).hasMore, windowRows(many, 180).rows.length, windowRows(many, 180).hasMore], [60, true, 120, false])
})

test("CSV writes every row with the lot's PPO share and T&A columns (including T&A Resc Date) without Balance on Home", () => {
	const text = dashboardCsv(sortDashboardRows(rows, { key: "ppo", direction: 1 }, ppos), false, ppos)
	const lines = text.split("\n")
	assert.equal(lines[0], "#,PPO,Lot,Item,Product Category,Status,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Cut Qty,Stitching Qty,Packed Qty,Dispatched Qty,Moved to alternative,T&A Status")
	assert.equal(lines.length, 5)
	assert.ok(lines.some((line) => line.includes("PPO-2,L-10,B,,Fabric not received,0,300")))
	const grouped = dashboardCsv(groupDashboardRows(rows), true, ppos).split("\n")
	assert.equal(grouped[0].split(",")[2], "Lots")
	assert.ok(grouped[1].includes('"L-2, L-1, L-3"'))

	const dispatchedCsv = dashboardCsv(rows, false, ppos, "default", { showBalance: true }).split("\n")
	assert.equal(dispatchedCsv[0], "#,PPO,Lot,Item,Product Category,Status,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Cut Qty,Stitching Qty,Packed Qty,Dispatched Qty,Moved to alternative,Balance,T&A Status")
})

test("drills open PPO Tracking with the tile or row selection", () => {
	const totals = dashboardTotals(data, empty)
	assert.deepEqual(tileDrill("ppos", totals), { ppo: ["PPO-1", "PPO-2"], lot: [], dispatched: false })
	assert.deepEqual(tileDrill("cut", totals), { ppo: [], lot: ["L-2", "L-1"], dispatched: true })
	assert.deepEqual(tileDrill("late", totals), { ppo: [], lot: ["L-2"], dispatched: false })
	assert.deepEqual(rowDrill(rows[1], true), { ppo: ["PPO-1"], lot: ["L-1"], dispatched: true })
	assert.deepEqual(rowDrill(rows[0], false), { ppo: ["PPO-1"], lot: [], dispatched: false })
})

test("tiles say their formula in a hover card, name unconverted and over-planned PPOs and sets", () => {
	const tiles = dashboardTiles(dashboardTotals(data, empty))
	const byKey = Object.fromEntries(tiles.map((tile) => [tile.key, tile]))
	assert.deepEqual(tiles.map((tile) => tile.key), ["ppos", "lots", "ppoQty", "lotQty", "notPlanned", "cut", "dispatched", "balance", "late"])
	assert.ok(tiles.every((tile) => tile.help?.formula && !("title" in tile)))
	assert.equal(byKey.ppoQty.foot, "pcs · 1 PPO with no pcs per box")
	assert.ok(byKey.ppoQty.help.lines.some((line) => line.includes("PPO-2 (50.5 boxes)")))
	assert.equal(byKey.notPlanned.help.formula, "Not Planned = PPO Qty − Lot Qty, per PPO")
	assert.ok(byKey.notPlanned.help.lines[0].startsWith("Covers only the 2 PPOs listed"))
	assert.ok(byKey.notPlanned.help.lines.some((line) => line.includes("PPO-2 (+300 pcs)")))
	assert.equal(byKey.balance.help.formula, "Balance = PPO Qty − Dispatched")
	assert.equal(byKey.balance.help.lines[0], "= 1,000 pcs − 500 pcs (PPO Qty already excludes pieces moved to alternative).")
	const withSet = dashboardTiles(dashboardTotals({ ...data, lots: [...rows, lot({ lot: "S-1", ppo: "PPO-3", item: "C", status: "In cutting", qty: 10, ppo_qty: 10, is_set: true })] }, empty))
	const lotQty = withSet.find((tile) => tile.key === "lotQty")
	assert.ok(lotQty.help.lines.some((line) => line.includes("1 set-item lot converted to component pieces")))
	assert.ok(withSet.find((tile) => tile.key === "ppoQty").help.lines.some((line) => line.includes("PPO-3 (1,000 → 1,000 pcs, stored in pieces)")))
})

test("PO Created view swaps cut/stitching/packed/dispatched for Purchase Order, Last GRN Date and split T&A in sorting, grouping and CSV", () => {
	assert.equal(isPoCreatedStatusFilter([PO_CREATED]), true)
	assert.equal(isPoCreatedStatusFilter([]), false)
	assert.equal(isPoCreatedStatusFilter([PO_CREATED, "In sewing"]), false)
	assert.equal(isPoCreatedStatusFilter(["In sewing"]), false)
	assert.equal(isSplitTaStatusFilter([PO_CREATED]), true)
	assert.equal(isSplitTaStatusFilter(["Lot not linked"]), true)
	assert.equal(isSplitTaStatusFilter(["Lot not linked, PO created"]), true)
	assert.equal(isSplitTaStatusFilter(["In cutting"]), true)
	assert.equal(isSplitTaStatusFilter([]), true)
	assert.equal(showBalanceColumn([]), false)
	assert.equal(showBalanceColumn(["Packing in progress"]), true)
	assert.equal(showBalanceColumn(["Dispatched"]), true)
	assert.equal(showBalanceColumn(["Packing in progress", "Dispatched"]), true)
	assert.equal(showBalanceColumn(["In cutting"]), false)
	assert.equal(showBalanceColumn([PO_CREATED]), false)

	const poRows = [
		lot({ lot: "P-2", ppo: "PPO-1", item: "A", status: PO_CREATED, status_rank: 400, has_work_order: false, qty: 300, ppo_qty: 300, balance: 300, purchase_orders: [{ name: "PO-020", status: "To Receive" }], po_last_grn: { name: "GRN-020", posting_date: "2026-12-21" }, ta_status: "Delayed", ta_expected_delivery: "2026-10-10" }),
		lot({ lot: "P-1", ppo: "PPO-1", item: "A", status: PO_CREATED, status_rank: 400, has_work_order: false, qty: 200, ppo_qty: 200, balance: 200, purchase_orders: [{ name: "PO-005", status: "To Receive" }, { name: "PO-020", status: "To Receive" }], po_last_grn: { name: "GRN-005", posting_date: "2026-12-15" }, ta_status: "On Time", ta_expected_delivery: "2026-09-25" }),
	]
	assert.deepEqual(sortDashboardRows(poRows, { key: "purchase_orders", direction: 1 }, ppos).map((row) => row.lot), ["P-1", "P-2"])
	assert.deepEqual(sortDashboardRows(poRows, { key: "po_last_grn", direction: 1 }, ppos).map((row) => row.lot), ["P-1", "P-2"])
	assert.deepEqual(sortDashboardRows(poRows, { key: "ta_expected_delivery", direction: 1 }, ppos).map((row) => row.lot), ["P-1", "P-2"])

	const grouped = groupDashboardRows(poRows)
	assert.deepEqual(grouped[0].purchase_orders.map((order) => order.name), ["PO-020", "PO-005"])
	assert.equal(grouped[0].po_last_grn.name, "GRN-020")

	const csv = dashboardCsv(poRows, false, ppos, "po-created").split("\n")
	assert.equal(csv[0], "#,PPO,Lot,Item,Product Category,Status,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Purchase Order,Last GRN Date,T&A Status")
	assert.ok(csv[1].includes("PPO-1,P-2,A,,PO Created,300,300,,2026-10-10,PO-020,2026-12-21,Delayed"), csv[1])
	assert.ok(csv[2].includes('PPO-1,P-1,A,,PO Created,200,200,,2026-09-25,"PO-005, PO-020",2026-12-15,On Time'), csv[2])
})

test("stage-aware table modes drop always-zero downstream columns and surface Last DC and Last GRN", () => {
	assert.equal(dashboardTableMode([]), "default")
	assert.equal(dashboardTableMode(["Lot not linked"]), "ppo-only")
	assert.equal(dashboardTableMode(["Lots closed, PPO open"]), "default")
	assert.equal(dashboardTableMode([PO_CREATED]), "po-created")
	assert.equal(dashboardTableMode(["Knitting"]), "pre-cutting")
	assert.equal(dashboardTableMode(["Knitting", "Dyeing"]), "pre-cutting")
	assert.equal(dashboardTableMode(["Yarn / Fabric Received"]), "pre-cutting")
	assert.equal(dashboardTableMode(["Fabric not received"]), "pre-cutting")
	assert.equal(dashboardTableMode(["Waiting for cutting"]), "pre-cutting")
	assert.equal(dashboardTableMode([NO_WORK_ORDER]), "pre-cutting")
	assert.equal(dashboardTableMode(["In cutting"]), "cutting")
	assert.equal(dashboardTableMode(["Waiting for sewing"]), "cutting")
	assert.equal(dashboardTableMode(["Knitting", "In cutting"]), "cutting")
	assert.equal(dashboardTableMode(["In sewing"]), "sewing")
	assert.equal(dashboardTableMode(["Ready for packing"]), "sewing")
	assert.equal(dashboardTableMode(["In cutting", "In sewing"]), "sewing")
	assert.equal(dashboardTableMode(["Packing in progress"]), "packing")
	assert.equal(dashboardTableMode(["Dispatched"]), "default")
	assert.equal(dashboardTableMode([TA_NOT_CREATED]), "default")
	assert.equal(dashboardTableMode(["Knitting", "Dispatched"]), "default")

	const stageRows = [
		lot({
			lot: "D-2", ppo: "PPO-1", item: "A", status: "Dyeing", status_rank: 602, qty: 300, ppo_qty: 300, cut: 250, stitch: 100, balance: 300,
			last_dc: { name: "DC-020", posting_date: "2026-12-18", process_name: "Knitting" },
			last_grn: { name: "GRN-015", posting_date: "2026-12-17", process_name: "Knitting" },
		}),
		lot({
			lot: "D-1", ppo: "PPO-1", item: "A", status: "Dyeing", status_rank: 602, qty: 200, ppo_qty: 200, cut: 150, stitch: 50, balance: 200,
			last_dc: { name: "DC-005", posting_date: "2026-12-12", process_name: "Knitting" },
			last_grn: { name: "GRN-021", posting_date: "2026-12-19", process_name: "Dyeing" },
		}),
	]
	assert.deepEqual(sortDashboardRows(stageRows, { key: "last_dc", direction: 1 }, ppos).map((row) => row.lot), ["D-1", "D-2"])
	assert.deepEqual(sortDashboardRows(stageRows, { key: "last_grn", direction: -1 }, ppos).map((row) => row.lot), ["D-1", "D-2"])

	// Sorting Last DC / Last GRN orders by posting_date (not doc name), and Group by PPO breaks same-day ties by posting_time
	const amendedRows = [
		lot({
			lot: "A-1", ppo: "PPO-1", item: "A", status: "Bleaching", status_rank: 603, previous_stage: null,
			last_dc: { name: "DC-2026-00417-1", posting_date: "2026-12-23", posting_time: "17:00:00", process_name: "Bleaching" },
			last_grn: { name: "GRN-001", posting_date: "2026-12-23", posting_time: "18:00:00", process_name: "Bleaching" },
		}),
		lot({
			lot: "A-2", ppo: "PPO-1", item: "A", status: "Bleaching", status_rank: 603, previous_stage: "Dyeing",
			last_dc: { name: "DC-2026-00418", posting_date: "2026-12-23", posting_time: "09:00:00", process_name: "Bleaching" },
			last_grn: { name: "GRN-002", posting_date: "2026-12-22", posting_time: "10:00:00", process_name: "Bleaching" },
		}),
	]
	assert.deepEqual(sortDashboardRows(amendedRows, { key: "last_dc", direction: -1 }, ppos).map((row) => row.lot), ["A-1", "A-2"])
	assert.deepEqual(sortDashboardRows(amendedRows, { key: "last_grn", direction: -1 }, ppos).map((row) => row.lot), ["A-1", "A-2"])
	const groupedAmended = groupDashboardRows(amendedRows)[0]
	assert.equal(groupedAmended.previous_stage, "Dyeing")
	assert.equal(groupedAmended.last_dc.name, "DC-2026-00417-1")
	assert.equal(groupedAmended.last_grn.name, "GRN-001")

	const grouped = groupDashboardRows(stageRows)
	assert.equal(grouped[0].last_dc.name, "DC-020")
	assert.equal(grouped[0].last_grn.name, "GRN-021")

	const preCutCsv = dashboardCsv(stageRows, false, ppos, "pre-cutting").split("\n")
	assert.equal(preCutCsv[0], "#,PPO,Lot,Item,Product Category,Status,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Last DC Date,Last GRN Date,T&A Status")
	assert.ok(preCutCsv[1].includes("PPO-1,D-2,A,,Dyeing,300,300,,,2026-12-18,2026-12-17"), preCutCsv[1])

	const materialCsv = dashboardCsv(stageRows, false, ppos, "pre-cutting", { hideDc: true }).split("\n")
	assert.equal(materialCsv[0], "#,PPO,Lot,Item,Product Category,Status,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Last GRN Date,T&A Status")
	assert.ok(materialCsv[1].includes("PPO-1,D-2,A,,Dyeing,300,300,,,2026-12-17"), materialCsv[1])

	assert.deepEqual([...NO_DC_GRN_STATUSES], [NO_WORK_ORDER, "Fabric not received", "Waiting for cutting", IN_CUTTING, "Waiting for sewing", "Ready for packing"])
	const noFabricCsv = dashboardCsv(stageRows, false, ppos, "pre-cutting", { hideDc: true, hideGrn: true }).split("\n")
	assert.equal(noFabricCsv[0], "#,PPO,Lot,Item,Product Category,Status,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,T&A Status")

	assert.equal(isProcessStatusFilter(["Knitting"]), true)
	assert.equal(showPreviousStageColumn(["Knitting"], [lot({ lot: "K-1", status: "Knitting", previous_stage: null })]), false)
	assert.equal(showPreviousStageColumn(["Knitting"], [lot({ lot: "K-2", status: "Knitting", previous_stage: "Yarn Dyeing" })]), true)
	assert.equal(showPreviousStageColumn(["In cutting"], [lot({ lot: "C-1", status: "In cutting", previous_stage: null })]), true)
	assert.equal(showPreviousStageColumn(["In cutting"], [lot({ lot: "C-2", status: "In cutting", previous_stage: "Dyeing" })]), true)
	assert.equal(showPreviousStageColumn(["Dyeing"], [lot({ lot: "D-1", status: "Dyeing", previous_stage: "Knitting" })]), true)
	assert.equal(isProcessStatusFilter(["Knitting", "Dyeing"]), true)
	assert.equal(isProcessStatusFilter(["Fabric not received"]), false)
	assert.equal(isProcessStatusFilter(["Waiting for cutting"]), true)
	assert.equal(isProcessStatusFilter(["In cutting"]), true)
	assert.equal(isProcessStatusFilter(["In sewing"]), true)
	assert.equal(isProcessStatusFilter(["Ready for packing"]), true)
	assert.equal(isProcessStatusFilter(["Packing in progress"]), true)
	assert.equal(isProcessStatusFilter(["Dispatched"]), true)
	assert.equal(isProcessStatusFilter(["Knitting", "In cutting"]), true)
	assert.equal(isProcessStatusFilter([]), false)
	assert.equal(isProcessStatusFilter([NO_WORK_ORDER]), false)
	assert.equal(isProcessStatusFilter([PO_CREATED]), false)
	assert.equal(isProcessStatusFilter(["Yarn / Fabric Received"]), false)
	assert.equal(isProcessStatusFilter([TA_NOT_CREATED]), false)
	assert.equal(isProcessStatusFilter(["Lot not linked"]), false)

	const withPrev = stageRows.map((row, idx) => ({ ...row, previous_stage: idx === 0 ? "Knitting" : "No Work Order yet" }))
	assert.deepEqual(sortDashboardRows(withPrev, { key: "previous_stage", direction: 1 }, ppos).map((row) => row.lot), ["D-2", "D-1"])
	assert.equal(groupDashboardRows(withPrev)[0].previous_stage, "Knitting")
	const prevCsv = dashboardCsv(withPrev, false, ppos, "pre-cutting", { showPreviousStage: true }).split("\n")
	assert.equal(prevCsv[0], "#,PPO,Lot,Item,Product Category,Status,Previous Stage,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Last DC Date,Last GRN Date,T&A Status")
	assert.ok(prevCsv[1].includes("PPO-1,D-2,A,,Dyeing,Knitting,300,300,,,2026-12-18,2026-12-17"), prevCsv[1])

	const defaultPrevCsv = dashboardCsv(withPrev, false, ppos, "default", { showPreviousStage: true, showBalance: true }).split("\n")
	assert.equal(defaultPrevCsv[0], "#,PPO,Lot,Item,Product Category,Status,Previous Stage,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Cut Qty,Stitching Qty,Packed Qty,Dispatched Qty,Moved to alternative,Balance,T&A Status")

	assert.equal(isProcessTotalsFilter(["Knitting"]), true)
	assert.equal(isProcessTotalsFilter(["Dyeing", "Washing"]), true)
	assert.equal(isProcessTotalsFilter(["In cutting"]), true)
	assert.equal(isProcessTotalsFilter(["In sewing"]), true)
	assert.equal(isProcessTotalsFilter(["Packing in progress"]), true)
	assert.equal(isProcessTotalsFilter(["Dispatched"]), true)
	assert.equal(isProcessTotalsFilter(["Waiting for cutting"]), false)
	assert.equal(isProcessTotalsFilter(["Fabric not received"]), false)
	assert.equal(isProcessTotalsFilter([PO_CREATED]), false)
	assert.equal(isProcessTotalsFilter([]), false)

	const knitRows = [
		{ ...withPrev[0], status: "Knitting", process_delivered: 40, process_received: 20, process_delivered_uom: "Kg", process_received_uom: "Kg" },
		{ ...withPrev[1], status: "Knitting", process_delivered: 35, process_received: 15, process_delivered_uom: "Kg", process_received_uom: "Kg" },
	]
	assert.deepEqual(sortDashboardRows(knitRows, { key: "process_delivered", direction: 1 }, ppos).map((row) => row.lot), ["D-1", "D-2"])
	assert.deepEqual(sortDashboardRows(knitRows, { key: "process_received", direction: -1 }, ppos).map((row) => row.lot), ["D-2", "D-1"])
	assert.equal(groupDashboardRows(knitRows)[0].process_delivered, 75)
	assert.equal(groupDashboardRows(knitRows)[0].process_received, 35)
	assert.equal(groupDashboardRows(knitRows)[0].process_delivered_uom, "Kg")
	assert.equal(groupDashboardRows(knitRows)[0].process_received_uom, "Kg")
	const mixedUom = groupDashboardRows([
		{ ...knitRows[0], process_delivered_uom: "Kg", process_received_uom: "Kg" },
		{ ...knitRows[1], process_delivered_uom: "pcs", process_received_uom: "pcs" },
	])[0]
	assert.equal(mixedUom.process_delivered_uom, null)
	assert.equal(mixedUom.process_received_uom, null)
	const knitCsv = dashboardCsv(knitRows, false, ppos, "pre-cutting", { showPreviousStage: true, showProcessTotals: true }).split("\n")
	assert.equal(knitCsv[0], "#,PPO,Lot,Item,Product Category,Status,Previous Stage,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Total Delivered,Total Received,Last DC Date,Last GRN Date,T&A Status")
	assert.ok(knitCsv[1].includes("PPO-1,D-2,A,,Knitting,Knitting,300,300,,,40,20,2026-12-18,2026-12-17"), knitCsv[1])

	const packCsv = dashboardCsv(knitRows, false, ppos, "packing", { showPreviousStage: true, showProcessTotals: true, showBalance: true }).split("\n")
	assert.equal(packCsv[0], "#,PPO,Lot,Item,Product Category,Status,Previous Stage,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Total Delivered,Total Received,Cut Qty,Stitching Qty,Packed Qty,Dispatched Qty,Moved to alternative,Balance,Last DC Date,Last GRN Date,T&A Status")
	assert.ok(packCsv[1].includes("PPO-1,D-2,A,,Knitting,Knitting,300,300,,,40,20,250,100,0,0,0,300,2026-12-18,2026-12-17"), packCsv[1])

	const cutCsv = dashboardCsv(stageRows, false, ppos, "cutting").split("\n")
	assert.equal(cutCsv[0], "#,PPO,Lot,Item,Product Category,Status,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Cut Qty,Last DC Date,Last GRN Date,T&A Status")
	assert.ok(cutCsv[1].includes("PPO-1,D-2,A,,Dyeing,300,300,,,250,2026-12-18,2026-12-17"), cutCsv[1])

	const sewCsv = dashboardCsv(stageRows, false, ppos, "sewing").split("\n")
	assert.equal(sewCsv[0], "#,PPO,Lot,Item,Product Category,Status,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Cut Qty,Stitching Qty,Last DC Date,Last GRN Date,T&A Status")
	assert.ok(sewCsv[1].includes("PPO-1,D-2,A,,Dyeing,300,300,,,250,100,2026-12-18,2026-12-17"), sewCsv[1])

	const groupedTa = groupDashboardRows([
		{ ...knitRows[0], ta_status: "On Time", ta_last_action: "KNITTING", ta_expected_action: "DISPATCH", ta_last_rescheduled_date: "2026-12-10", delivery: "2027-01-10" },
		{ ...knitRows[1], ta_status: "Delayed", ta_last_action: "DYEING", ta_expected_action: "PACKING", ta_last_rescheduled_date: "2026-12-12", delivery: "2027-01-10" },
	])[0]
	assert.equal(groupedTa.ta_status, "Delayed")
	assert.equal(groupedTa.ta_last_action, "DYEING")
	assert.equal(groupedTa.ta_expected_action, "PACKING")

	const taMissingCsv = dashboardCsv(
		[{ ...rows[0], ta_status: TA_NOT_CREATED, ta_last_action: null, ta_last_rescheduled_date: null, ta_expected_delivery: null }],
		false,
		ppos,
		"default",
	).split("\n")
	assert.equal(taMissingCsv[0], "#,PPO,Lot,Item,Product Category,Status,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Cut Qty,Stitching Qty,Packed Qty,Dispatched Qty,Moved to alternative,T&A Status")
	assert.ok(taMissingCsv[1].endsWith(",T&A Not Created"), taMissingCsv[1])
})

test("In cutting replaces Last DC / Last GRN with Cutting Start Date and Cutting End Date while keeping Previous Stage", () => {
	assert.equal(showCuttingDatesColumn([IN_CUTTING]), true)
	assert.equal(showCuttingDatesColumn(["Waiting for sewing"]), false)
	assert.equal(showCuttingDatesColumn([IN_CUTTING, "Waiting for sewing"]), true)
	assert.equal(showCuttingDatesColumn([IN_CUTTING, "In sewing"]), false)
	assert.equal(showCuttingDatesColumn(["Knitting", IN_CUTTING]), false)
	assert.equal(showCuttingDatesColumn([IN_CUTTING, "Dispatched"]), false)
	assert.equal(showCuttingDatesColumn([]), false)
	assert.equal(showPreviousStageColumn([IN_CUTTING], [lot({ lot: "C-1", status: IN_CUTTING, previous_stage: "Dyeing" })]), true)

	const cuttingRows = [
		lot({
			lot: "C-2", ppo: "PPO-1", item: "A", status: IN_CUTTING, status_rank: 800, previous_stage: "Dyeing",
			qty: 300, ppo_qty: 300, cut: 120, process_delivered: 45, process_received: 120,
			cutting_start_date: "2026-12-12", cutting_end_date: "2026-12-18",
			last_dc: { name: "DC-1" }, last_grn: { name: "GRN-1" },
		}),
		lot({
			lot: "C-1", ppo: "PPO-1", item: "A", status: IN_CUTTING, status_rank: 800, previous_stage: "Dyeing",
			qty: 200, ppo_qty: 200, cut: 80, process_delivered: 30, process_received: 80,
			cutting_start_date: "2026-12-08", cutting_end_date: "2026-12-15",
		}),
		lot({
			lot: "C-3", ppo: "PPO-2", item: "B", status: IN_CUTTING, status_rank: 800, previous_stage: "Knitting",
			qty: 100, ppo_qty: 100, cut: 0,
			cutting_start_date: null, cutting_end_date: null,
		}),
	]

	assert.deepEqual(sortDashboardRows(cuttingRows, { key: "cutting_start_date", direction: 1 }, ppos).map((row) => row.lot), ["C-3", "C-1", "C-2"])
	assert.deepEqual(sortDashboardRows(cuttingRows, { key: "cutting_start_date", direction: -1 }, ppos).map((row) => row.lot), ["C-2", "C-1", "C-3"])
	assert.deepEqual(sortDashboardRows(cuttingRows, { key: "cutting_end_date", direction: -1 }, ppos).map((row) => row.lot), ["C-2", "C-1", "C-3"])

	const grouped = groupDashboardRows(cuttingRows)
	const ppo1 = grouped.find((row) => row.ppo === "PPO-1")
	const ppo2 = grouped.find((row) => row.ppo === "PPO-2")
	assert.equal(ppo1.cutting_start_date, "2026-12-08")
	assert.equal(ppo1.cutting_end_date, "2026-12-18")
	assert.equal(ppo2.cutting_start_date, null)
	assert.equal(ppo2.cutting_end_date, null)

	const inCuttingCsv = dashboardCsv(cuttingRows, false, ppos, "cutting", {
		hideDc: true,
		hideGrn: true,
		showCuttingDates: true,
		showPreviousStage: true,
		showProcessTotals: true,
	}).split("\n")
	assert.equal(
		inCuttingCsv[0],
		"#,PPO,Lot,Item,Product Category,Status,Previous Stage,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Total Delivered,Total Received,Cut Qty,Cutting Start Date,Cutting End Date,T&A Status",
	)
	assert.ok(inCuttingCsv[1].includes("PPO-1,C-2,A,,In cutting,Dyeing,300,300,,,45,120,120,2026-12-12,2026-12-18"), inCuttingCsv[1])
	assert.ok(inCuttingCsv[3].includes("PPO-2,C-3,B,,In cutting,Knitting,100,100,,,0,0,0,,"), inCuttingCsv[3])

	const waitingSewingCsv = dashboardCsv(cuttingRows, false, ppos, "cutting", {
		hideDc: true,
		hideGrn: true,
		showCuttingDates: false,
		showPreviousStage: true,
		showProcessTotals: true,
	}).split("\n")
	assert.equal(
		waitingSewingCsv[0],
		"#,PPO,Lot,Item,Product Category,Status,Previous Stage,PPO Qty,Lot Qty,PPO Delivery Date,T&A Resc Date,Total Delivered,Total Received,Cut Qty,T&A Status",
	)
})

test("every status filter preserves the exact same canonical column order", () => {
	const canonical = [
		"#", "PPO", "Lot", "Item", "Product Category", "Status", "Previous Stage",
		"PPO Qty", "Lot Qty", "PPO Delivery Date", "T&A Resc Date",
		"Purchase Order",
		"Total Delivered", "Total Received",
		"Cut Qty", "Stitching Qty", "Packed Qty", "Dispatched Qty", "Moved to alternative",
		"Balance",
		"Cutting Start Date", "Cutting End Date",
		"Last DC Date", "Last GRN Date",
		"T&A Status",
	]
	const sampleRow = [lot({ lot: "L-1", ppo: "PPO-1", item: "A", status: "Dyeing", previous_stage: "Knitting" })]
	const cases = [
		[[], {}],
		[["Lot not linked"], { hideLot: true, splitTaExpected: true }],
		[["Lot not linked, PO created"], { lotLabel: "PO", splitTaExpected: true }],
		[["Lots closed, PPO open"], {}],
		[[TA_NOT_CREATED], {}],
		[[NO_WORK_ORDER], { hideDc: true, hideGrn: true }],
		[[PO_CREATED], { splitTaExpected: true }],
		[["Yarn / Fabric Received"], { hideDc: true }],
		[["Fabric not received"], { hideDc: true, hideGrn: true }],
		[["Knitting"], { showPreviousStage: false, showProcessTotals: true }],
		[["Dyeing"], { showPreviousStage: true, showProcessTotals: true }],
		[["Washing"], { showPreviousStage: true, showProcessTotals: true }],
		[["Waiting for cutting"], { hideDc: true, hideGrn: true, showPreviousStage: true, showProcessTotals: false }],
		[["In cutting"], { hideDc: true, hideGrn: true, showCuttingDates: true, showPreviousStage: true, showProcessTotals: true }],
		[["In cutting", "Waiting for sewing"], { hideDc: true, hideGrn: true, showCuttingDates: true, showPreviousStage: true, showProcessTotals: true }],
		[["In cutting", "In sewing"], { showCuttingDates: false, showPreviousStage: true, showProcessTotals: true }],
		[["Knitting", "In cutting"], { showCuttingDates: false, showPreviousStage: true, showProcessTotals: true }],
		[["In cutting", "Dispatched"], { showCuttingDates: false, showPreviousStage: true, showProcessTotals: true }],
		[["Waiting for sewing"], { hideDc: true, hideGrn: true, showPreviousStage: true, showProcessTotals: true }],
		[["In sewing"], { showPreviousStage: true, showProcessTotals: true }],
		[["Ready for packing"], { hideDc: true, hideGrn: true, showPreviousStage: true, showProcessTotals: true }],
		[["Packing in progress"], { showPreviousStage: true, showProcessTotals: true, showBalance: true }],
		[["Dispatched"], { showPreviousStage: true, showProcessTotals: true, showBalance: true }],
	]
	for (const [statuses, options] of cases) {
		const mode = dashboardTableMode(statuses)
		const headers = dashboardCsv(sampleRow, false, ppos, mode, options).split("\n")[0].split(",")
		assert.ok(headers.includes("T&A Resc Date"), `Missing T&A Resc Date in ${statuses}: ${headers}`)
		assert.ok(headers.includes("PPO Delivery Date"), `Missing PPO Delivery Date in ${statuses}: ${headers}`)
		assert.equal(headers.at(-1), "T&A Status", `T&A Status must be last in ${statuses}: ${headers}`)
		// In "Lot not linked, PO created", "PO" intentionally occupies the "Lot" slot.
		const normalized = headers.map((h) => (h === "PO" ? "Lot" : h))
		const indices = normalized.map((h) => canonical.indexOf(h))
		assert.ok(indices.every((idx) => idx >= 0), `Unknown header in ${statuses}: ${headers}`)
		for (let i = 1; i < indices.length; i += 1) {
			assert.ok(indices[i] > indices[i - 1], `Out-of-order columns in ${statuses}: ${headers}`)
		}
	}
})

test("DashboardTable renders renamed columns, date-only Last DC/GRN with hover, and T&A Resc Date with ta_expected_action subtext", () => {
	const tableSource = readFileSync(new URL("../src/departments/planning/dashboard/DashboardTable.vue", import.meta.url), "utf8")
	assert.doesNotMatch(tableSource, /Last Action Resc Date|Last Resc Date|Delivery Date \(PPO\)/)
	assert.match(tableSource, /key:\s*"ta_expected_delivery",\s*label:\s*"T&A Resc Date"/)
	assert.match(tableSource, /key:\s*"delivery",\s*label:\s*"PPO Delivery Date"/)
	assert.match(tableSource, /key:\s*"last_dc",\s*label:\s*"Last DC Date",\s*isDate:\s*true/)
	assert.match(tableSource, /key:\s*"last_grn",\s*label:\s*"Last GRN Date",\s*isDate:\s*true/)
	assert.match(tableSource, /<small v-if="row\.ta_expected_action" class="pd-sub" data-ta-expected-action>\{\{\s*row\.ta_expected_action\s*\}\}<\/small>/)
	assert.doesNotMatch(tableSource, /docSubtext/)
	assert.doesNotMatch(tableSource, /row\.po_last_grn\.posting_date" class="pd-sub"/)
	assert.match(tableSource, /data-last-dc @mouseenter="docCard\?\.show\([^"]+\)"[\s\S]*?formatDisplayDate\(row\.last_dc\.posting_date\)/)
	assert.match(tableSource, /data-last-grn @mouseenter="docCard\?\.show\([^"]+\)"[\s\S]*?formatDisplayDate\(row\.last_grn\.posting_date\)/)
	assert.match(tableSource, /data-po-last-grn @mouseenter="docCard\?\.show\([^"]+\)"[\s\S]*?formatDisplayDate\(row\.po_last_grn\.posting_date\)/)
	assert.match(tableSource, /<td v-if="showCuttingDates" class="pd-date" data-col="cutting_start_date">/)
	assert.match(tableSource, /formatDisplayDate\(row\.cutting_start_date\)/)
	assert.match(tableSource, /<td v-if="showCuttingDates" class="pd-date" data-col="cutting_end_date">/)
	assert.match(tableSource, /formatDisplayDate\(row\.cutting_end_date\)/)
})

test("PPO and Lot clicks drill into PPO Tracking on plain click and open directly on Ctrl/Cmd+Click", () => {
	assert.equal(shouldDrillPpoClick({ button: 0, ctrlKey: false, metaKey: false, shiftKey: false, altKey: false }), true)
	assert.equal(shouldDrillPpoClick({ button: 0, ctrlKey: true, metaKey: false, shiftKey: false, altKey: false }), false)
	assert.equal(shouldDrillPpoClick({ button: 0, ctrlKey: false, metaKey: true, shiftKey: false, altKey: false }), false)
	assert.equal(shouldDrillPpoClick({ button: 0, ctrlKey: false, metaKey: false, shiftKey: true, altKey: false }), false)
	assert.equal(shouldDrillPpoClick({ button: 1, ctrlKey: false, metaKey: false, shiftKey: false, altKey: false }), false)

	const tableSource = readFileSync(new URL("../src/departments/planning/dashboard/DashboardTable.vue", import.meta.url), "utf8")
	assert.match(tableSource, /<RouterLink v-else custom v-slot="\{ href \}" :to="ppoRoute\(row\)">/)
	assert.match(tableSource, /<a :href="href" class="pd-link" data-ppo-link @click="onPpoClick\(\$event, row\)">/)
	assert.match(tableSource, /const lotRoute = \(lotName\) => \(\{ name: PLANNING_ROUTES\.lot, params: \{ lotId: lotName \} \}\)/)
	assert.match(tableSource, /<RouterLink custom v-slot="\{ href \}" :to="lotRoute\(lot\.lot\)"><a :href="href" class="pd-link" data-lot-link @click="onLotClick\(\$event, lot\)">\{\{ lot\.lot \}\}<\/a><\/RouterLink>/)
	assert.match(tableSource, /<RouterLink v-else-if="!isGrouped" custom v-slot="\{ href \}" :to="lotRoute\(row\.lot\)">/)
	assert.match(tableSource, /function onLotClick\(event, row\) \{\n\tif \(!shouldDrillPpoClick\(event\)\) return\n\tevent\.preventDefault\(\)\n\temit\("drill", rowDrill\(row, true\)\)\n\}/)
})

test("Location filter narrows Dashboard rows and options and is wired in DashboardView and ProcessStatusView", () => {
	const locRows = [
		lot({ lot: "L-T1", ppo: "PPO-1", item: "A", status: "In sewing", location: "Tiruppur" }),
		lot({ lot: "L-T2", ppo: "PPO-1", item: "A", status: "In cutting", location: "Tiruppur" }),
		lot({ lot: "L-C1", ppo: "PPO-2", item: "B", status: "In sewing", location: "Chengapalli" }),
		lot({ lot: "L-NONE", ppo: "PPO-3", item: "C", status: "In sewing", location: null }),
	]
	assert.deepEqual(
		dashboardOptions(locRows, empty, "location", ppos),
		[{ value: "Chengapalli", hint: "1 lot" }, { value: "Tiruppur", hint: "2 lots" }],
	)
	const onlyTiruppur = { ...empty, location: ["Tiruppur"] }
	assert.equal(hasDashboardFilter(onlyTiruppur), true)
	assert.deepEqual(filterDashboardRows(locRows, onlyTiruppur).map((r) => r.lot), ["L-T1", "L-T2"])
	assert.deepEqual(
		dashboardOptions(locRows, { ...empty, status: ["In cutting"] }, "location", ppos),
		[{ value: "Tiruppur", hint: "1 lot" }],
	)

	const dashView = readFileSync(new URL("../src/departments/planning/dashboard/DashboardView.vue", import.meta.url), "utf8")
	assert.match(dashView, /kind:\s*"location",\s*label:\s*"Location",\s*placeholder:\s*"All locations"/)
	const processView = readFileSync(new URL("../src/departments/planning/dashboard/ProcessStatusView.vue", import.meta.url), "utf8")
	assert.match(processView, /kind:\s*"location",\s*label:\s*"Location",\s*placeholder:\s*"All locations"/)
	const ppoEditor = readFileSync(new URL("../src/departments/sales/ProductionOrderEditor.vue", import.meta.url), "utf8")
	assert.match(ppoEditor, /v-model="form\.location" :options="selectOptions\('location'\)"/)
	const ppoView = readFileSync(new URL("../src/departments/sales/ProductionOrder.vue", import.meta.url), "utf8")
	assert.match(ppoView, /"change_location"/)
	assert.match(ppoView, /:current-location="workspace\.record\?\.location \|\| ''"/)
	const ppoDialog = readFileSync(new URL("../src/departments/sales/ProductionOrderActionDialog.vue", import.meta.url), "utf8")
	assert.match(ppoDialog, /mode === 'change_location'/)
	assert.match(ppoDialog, /const locationOptions = \["Tiruppur", "Chengapalli"\]/)
})

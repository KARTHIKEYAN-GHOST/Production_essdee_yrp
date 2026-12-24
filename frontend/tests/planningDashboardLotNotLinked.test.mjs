import test from "node:test"
import assert from "node:assert/strict"

import { LOT_NOT_LINKED, LOT_NOT_LINKED_PO_CREATED, LOTS_CLOSED, TA_NOT_CREATED, isPpoOnlyRow, isPpoOnlyStatusFilter, taStatusTone, dashboardCsv, dashboardOptions, dashboardTotals, emptyDashboardFilters, filterDashboardRows, groupDashboardRows, orderStatuses, sortDashboardRows, statusCards, statusTone } from "../src/departments/planning/dashboard/dashboardRows.js"

const lot = (values) => ({ has_work_order: true, status: "In sewing", status_rank: 600, qty: 100, ppo_qty: 100, cut: 0, stitch: 0, packed: 0, dispatch: 0, balance: 100, ...values })
const unlinked = { lot: null, ppo: "PPO-9", item: "VEST-7", item_name: "Casual Designer Vest - 7", delivery: "2026-10-15", boxes: 4000, ppo_qty: null, has_work_order: false, status: LOT_NOT_LINKED, status_rank: 100 }
const rows = [
	lot({ lot: "L-1", ppo: "PPO-1", item: "A" }),
	lot({ lot: "L-2", ppo: "PPO-1", item: "A", status: "PO Created", status_rank: 300, has_work_order: false }),
	unlinked,
]
const ppos = { "PPO-1": { item: "A", boxes: 10, pieces: 100 }, "PPO-9": { item: "VEST-7", item_name: "Casual Designer Vest - 7", boxes: 4000, pieces: null } }
const data = { as_of: "2026-11-27", ppos, lots: rows }

test("Lot not linked is its own status, ordered before PO Created", () => {
	assert.equal(LOT_NOT_LINKED, "Lot not linked")
	assert.deepEqual(orderStatuses(rows), [LOT_NOT_LINKED, "PO Created", "In sewing"])
	assert.deepEqual(dashboardOptions(rows, emptyDashboardFilters(), "status", ppos).map((option) => option.value), [LOT_NOT_LINKED, "PO Created", "In sewing"])
	assert.equal(statusTone(LOT_NOT_LINKED), "red")
	assert.deepEqual(sortDashboardRows(rows, { key: "status", direction: 1 }).map((row) => row.ppo), ["PPO-9", "PPO-1", "PPO-1"])
})

test("A lot-less PPO is in the PPO filter and filters to its row; never a Lot option", () => {
	const options = dashboardOptions(rows, emptyDashboardFilters(), "ppo", ppos)
	assert.deepEqual(options.find((option) => option.value === "PPO-9"), { value: "PPO-9", hint: "Casual Designer Vest - 7 · Lot not linked" })
	assert.deepEqual(dashboardOptions(rows, emptyDashboardFilters(), "lot", ppos).map((option) => option.value), ["L-1", "L-2"])
	const filters = { ...emptyDashboardFilters(), ppo: ["PPO-9"] }
	assert.deepEqual(filterDashboardRows(rows, filters), [unlinked])
	assert.deepEqual(filterDashboardRows(rows, { ...emptyDashboardFilters(), status: [LOT_NOT_LINKED] }), [unlinked])
})

test("Lot-based totals ignore lot-less rows; the table and status cards show them", () => {
	const totals = dashboardTotals(data, emptyDashboardFilters())
	assert.deepEqual(totals.tableRows.map((row) => row.ppo), ["PPO-1", "PPO-1", "PPO-9"])
	assert.deepEqual(totals.rows.map((row) => row.lot), ["L-1", "L-2"])
	assert.deepEqual(totals.ppoNames, ["PPO-1"])
	assert.equal(totals.notStarted.length, 1)
	assert.equal(totals.ppoQty, 200)
	assert.deepEqual(statusCards(totals.tableRows).map((card) => [card.status, card.count]), [[LOT_NOT_LINKED, 1], ["PO Created", 1], ["In sewing", 1]])
})

test("Grouping and CSV keep a lot-less PPO without a lot", () => {
	const group = groupDashboardRows([unlinked])[0]
	assert.equal(group.lot, "")
	assert.equal(group.lotCount, 0)
	assert.equal(group.status, LOT_NOT_LINKED)
	assert.equal(group.ppo_qty, null)
	assert.equal(group.balance, null)
	const line = dashboardCsv([unlinked], false, ppos).split("\n")[1].split(",")
	assert.deepEqual(line.slice(1, 7), ["PPO-9", "", "VEST-7", "", LOT_NOT_LINKED, ""])
	const groupedPpoOnly = dashboardCsv([group], true, ppos, "ppo-only").split("\n")[1]
	assert.ok(groupedPpoOnly.includes("PPO-9,,VEST-7,,Lot not linked,4000"), groupedPpoOnly)
})

test("Process Status keeps only lot rows", async () => {
	const { processStatusRows } = await import("../src/departments/planning/dashboard/processStatusRows.js")
	assert.deepEqual(processStatusRows(data, { lots: {} }).map((row) => row.lot), ["L-1", "L-2"])
})

const closed = { lot: null, closed_lots: "F-1/1 (Closed)", ppo: "PPO-8", item: "TEE", delivery: "2026-10-20", ppo_qty: 50, has_work_order: false, status: LOTS_CLOSED, status_rank: 200 }
const withClosed = [...rows, closed]

test("Lots closed, PPO open sits right after Lot not linked and counts PPOs", () => {
	assert.equal(LOTS_CLOSED, "Lots closed, PPO open")
	assert.deepEqual(orderStatuses(withClosed), [LOT_NOT_LINKED, LOTS_CLOSED, "PO Created", "In sewing"])
	assert.equal(dashboardOptions(withClosed, emptyDashboardFilters(), "status", ppos).find((option) => option.value === LOTS_CLOSED).hint, "1 PPO")
	assert.deepEqual(dashboardOptions(withClosed, emptyDashboardFilters(), "ppo", ppos).find((option) => option.value === "PPO-8").hint, " · Lots closed, PPO open")
	assert.deepEqual(filterDashboardRows(withClosed, { ...emptyDashboardFilters(), status: [LOTS_CLOSED] }), [closed])
	assert.ok(isPpoOnlyRow(closed) && isPpoOnlyRow(unlinked))
	const cards = statusCards(withClosed)
	assert.deepEqual(cards.map((card) => [card.status, card.count, card.ppoCaption]), [[LOT_NOT_LINKED, 1, "open PPOs with no lot"], [LOTS_CLOSED, 1, "open PPOs whose lots are all closed"], ["PO Created", 1, undefined], ["In sewing", 1, undefined]])
})

test("Lots closed rows stay out of lot totals; CSV and grouping show the closed lots", () => {
	const totals = dashboardTotals({ ...data, lots: withClosed }, emptyDashboardFilters())
	assert.deepEqual(totals.rows.map((row) => row.lot), ["L-1", "L-2"])
	assert.equal(totals.ppoQty, 200)
	const group = groupDashboardRows([closed])[0]
	assert.equal(group.status, LOTS_CLOSED)
	assert.equal(group.lotCount, 0)
	assert.equal(group.closed_lots, "F-1/1 (Closed)")
	const line = dashboardCsv([closed], false, ppos).split("\n")[1]
	assert.ok(line.includes("PPO-8,F-1/1 (Closed),TEE"))
	assert.deepEqual(sortDashboardRows(withClosed, { key: "status", direction: 1 }).map((row) => row.ppo), ["PPO-9", "PPO-8", "PPO-1", "PPO-1"])
})

const withPo = { lot: null, closed_lots: null, purchase_orders: [{ name: "PO-1", status: "To Receive" }, { name: "PO-2", status: "Draft" }], ppo: "PPO-7", posting_date: "2026-10-31", item: "TEE", delivery: "2026-11-20", ppo_qty: 30, has_work_order: false, status: LOT_NOT_LINKED_PO_CREATED, status_rank: 150 }
const withPoRows = [...withClosed, withPo]

test("Lot not linked, PO created is a PPO-only status between Lot not linked and Lots closed", () => {
	assert.equal(LOT_NOT_LINKED_PO_CREATED, "Lot not linked, PO created")
	assert.ok(isPpoOnlyRow(withPo))
	assert.deepEqual(orderStatuses(withPoRows), [LOT_NOT_LINKED, LOT_NOT_LINKED_PO_CREATED, LOTS_CLOSED, "PO Created", "In sewing"])
	assert.equal(dashboardOptions(withPoRows, emptyDashboardFilters(), "status", ppos).find((option) => option.value === LOT_NOT_LINKED_PO_CREATED).hint, "1 PPO")
	assert.deepEqual(filterDashboardRows(withPoRows, { ...emptyDashboardFilters(), status: [LOT_NOT_LINKED_PO_CREATED] }), [withPo])
	const card = statusCards(withPoRows).find((entry) => entry.status === LOT_NOT_LINKED_PO_CREATED)
	assert.deepEqual([card.count, card.ppoCaption], [1, "open PPOs with a PO but no lot"])
	assert.equal(statusTone(LOT_NOT_LINKED_PO_CREATED), "red")
})

test("Lot not linked, PO created rows stay out of lot totals; CSV and grouping list the Purchase Orders", () => {
	const totals = dashboardTotals({ ...data, lots: withPoRows }, emptyDashboardFilters())
	assert.deepEqual(totals.rows.map((row) => row.lot), ["L-1", "L-2"])
	const group = groupDashboardRows([withPo])[0]
	assert.equal(group.lotCount, 0)
	assert.deepEqual(group.purchase_orders.map((order) => order.name), ["PO-1", "PO-2"])
	const line = dashboardCsv([withPo], false, ppos).split("\n")[1]
	assert.ok(line.includes("PPO-7,\"PO-1, PO-2\",TEE"), line)
})

test("PPO-only status filter enables T&A columns view only for Lot not linked and Lot not linked, PO created", () => {
	assert.equal(isPpoOnlyStatusFilter([]), false)
	assert.equal(isPpoOnlyStatusFilter([LOT_NOT_LINKED]), true)
	assert.equal(isPpoOnlyStatusFilter([LOT_NOT_LINKED_PO_CREATED]), true)
	assert.equal(isPpoOnlyStatusFilter([LOTS_CLOSED]), false)
	assert.equal(isPpoOnlyStatusFilter([LOT_NOT_LINKED, LOT_NOT_LINKED_PO_CREATED]), true)
	assert.equal(isPpoOnlyStatusFilter([LOT_NOT_LINKED, LOTS_CLOSED]), false)
	assert.equal(isPpoOnlyStatusFilter([LOT_NOT_LINKED, "In sewing"]), false)
	assert.equal(isPpoOnlyStatusFilter([TA_NOT_CREATED]), false)
	assert.deepEqual(["On Time", "Delayed", TA_NOT_CREATED, "In Progress"].map(taStatusTone), ["green", "red", "red", "blue"])
})

test("PPO-only T&A columns sort, group and export to CSV without lot quantity columns", () => {
	const taRows = [
		{ ...unlinked, ta_name: "TA-1", ta_status: "On Time", ta_last_action: "FABRIC PO RELESING", ta_last_rescheduled_date: "2026-12-10", ta_last_actual_date: "2026-12-12", ta_expected_delivery: "2026-10-10" },
		{ ...withPo, ta_name: "TA-2", ta_status: "Delayed", ta_last_action: "FILE RECEIPT", ta_last_rescheduled_date: "2026-12-15", ta_last_actual_date: "2026-12-16", ta_expected_delivery: "2026-11-30" },
		{ ...closed, ta_name: null, ta_status: TA_NOT_CREATED, ta_last_action: null, ta_last_rescheduled_date: null, ta_last_actual_date: null, ta_expected_delivery: null },
	]
	assert.deepEqual(sortDashboardRows(taRows, { key: "ta_status", direction: 1 }, ppos).map((row) => row.ppo), ["PPO-8", "PPO-7", "PPO-9"])
	assert.deepEqual(sortDashboardRows(taRows, { key: "delivery", direction: 1 }, ppos).map((row) => row.ppo), ["PPO-9", "PPO-8", "PPO-7"])
	assert.deepEqual(sortDashboardRows(taRows, { key: "ta_last_rescheduled_date", direction: -1 }, ppos).map((row) => row.ppo), ["PPO-7", "PPO-9", "PPO-8"])

	const grouped = groupDashboardRows(taRows)
	const ppo9 = grouped.find((row) => row.ppo === "PPO-9")
	assert.equal(ppo9.ta_status, "On Time")
	assert.equal(ppo9.ta_last_action, "FABRIC PO RELESING")
	assert.equal(ppo9.ta_last_rescheduled_date, "2026-12-10")
	assert.equal(ppo9.delivery, "2026-10-15")

	const csv = dashboardCsv(taRows, false, ppos, true).split("\n")
	assert.equal(csv[0], "#,PPO,Lot,Item,Product Category,Status,PPO Qty,T&A Status,Last Resc Date,Delivery Date (PPO)")
	assert.ok(csv[1].includes("PPO-9,,VEST-7,,Lot not linked,4000,On Time,2026-10-10,2026-10-15"), csv[1])
	assert.ok(csv[2].includes("PPO-7,\"PO-1, PO-2\",TEE,,\"Lot not linked, PO created\",30,Delayed,2026-11-30,2026-11-20"), csv[2])
	assert.ok(csv[3].includes("PPO-8,F-1/1 (Closed),TEE,,\"Lots closed, PPO open\",50,T&A Not Created,,2026-10-20"), csv[3])

	const noLotCsv = dashboardCsv([taRows[0]], false, ppos, "ppo-only", { hideLot: true }).split("\n")
	assert.equal(noLotCsv[0], "#,PPO,Item,Product Category,Status,PPO Qty,T&A Status,Last Resc Date,Delivery Date (PPO)")
	assert.ok(noLotCsv[1].includes("PPO-9,VEST-7,,Lot not linked,4000,On Time,2026-10-10,2026-10-15"), noLotCsv[1])

	const poLabelCsv = dashboardCsv([taRows[1]], false, ppos, "ppo-only", { lotLabel: "PO" }).split("\n")
	assert.equal(poLabelCsv[0], "#,PPO,PO,Item,Product Category,Status,PPO Qty,T&A Status,Last Resc Date,Delivery Date (PPO)")
})

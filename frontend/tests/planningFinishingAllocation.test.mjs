import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

import {
	ALLOCATION_COLUMNS, clearedSplitRow, isEditingInput, isFinishingCompleted, isSplitRow, mergeBackCard, mrpTone, moveRow, pendingCountsText, pendingTotal, reorderBlockedText, rowCard, rowName, rowPayload, slipText, slipTone, statusTone, unitTotals, workOrderUnitWarning,
} from "../src/departments/planning/time-and-action/finishing-allocation/finishingAllocation.js"

const rows = [
	{ name: "a", lot: "L1", target: 12000, planned_qty: 24000, lot_qty: 24000, is_done: true, end_date: "2026-10-01", status: "Dispatched" },
	{ name: "b", lot: "L2", target: 12000, planned_qty: 6000, lot_qty: 6000, is_pending: true, end_date: "2026-12-01", status: "In sewing" },
	{ name: "c", lot: "L3", target: 6000, quantity: 3000, planned_qty: 3000, lot_qty: 6000, is_pending: true, end_date: "2026-12-03", status: "No T&A" },
]

test("columns follow the sheet: style, lot, MRP, accessory, work order, qty, remarks, target, duration, dates, freeze, status", () => {
	const keys = ALLOCATION_COLUMNS.map((column) => column.key)
	assert.deepEqual(keys, [
		"handle", "idx", "lot", "style", "mrp_status", "accessory_details", "work_order", "planned_qty", "quantity", "remarks",
		"target", "duration", "start_date", "end_date", "revised_dispatch_date", "frozen_dispatch_date", "status",
	])
	assert.deepEqual(ALLOCATION_COLUMNS.filter((column) => column.editable).map((column) => column.key), ["accessory_details", "quantity", "remarks", "target"])
	assert.equal(ALLOCATION_COLUMNS.find((column) => column.key === "planned_qty").label, "Quantity")
	assert.equal(ALLOCATION_COLUMNS.some((column) => column.key === "pending_qty"), false)
	const cell = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/AllocationCell.vue", import.meta.url), "utf8")
	const table = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/UnitAllocationTable.vue", import.meta.url), "utf8")
	assert.ok(cell.includes("column.key === 'planned_qty'") && cell.includes("formatQty(row.planned_qty)"))
	assert.ok(!cell.includes("row.lot_qty"))
	assert.ok(table.includes('planned_qty: "is-number"'))
})

test("a focused drag handle does not hold the row order; only a focused input does", () => {
	const body = { contains: (element) => Boolean(element?.inBody) }
	assert.equal(isEditingInput(body, { inBody: true, matches: (selector) => selector.includes("input") }), true)
	assert.equal(isEditingInput(body, { inBody: true, matches: () => false }), false)
	assert.equal(isEditingInput(body, { inBody: false, matches: () => true }), false)
	assert.equal(isEditingInput(null, null), false)
})

test("reordering says plainly why it is off", () => {
	assert.equal(reorderBlockedText({ canWrite: true, sorts: [] }), "")
	assert.equal(reorderBlockedText({ canWrite: true, sorts: [{ key: "lot" }] }), "Drag to reorder is off while the rows are sorted. Clear the sort to reorder.")
	assert.equal(reorderBlockedText({ canWrite: false, sorts: [] }), "")
})

test("only lots pending on the Machine or Manual tab are open; the rest wait behind Show completed", () => {
	assert.deepEqual(rows.filter((row) => !isFinishingCompleted(row)).map((row) => row.name), ["b", "c"])
	assert.equal(isFinishingCompleted({ is_done: true, is_pending: true }), false)
	assert.equal(isFinishingCompleted({ is_open: true }), true)
	assert.equal(isFinishingCompleted({ production_order: "PPO-1", is_pending: true }), false)
})

test("the page shows the Machine and Manual tab counts and their total", () => {
	assert.equal(pendingCountsText({ Machine: 32, Manual: 16 }), "Machine 32 · Manual 16 · Total 48")
	assert.equal(pendingCountsText(null), "")
	const tab = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/FinishingAllocationTab.vue", import.meta.url), "utf8")
	assert.ok(tab.includes("payload?.pending_counts") && tab.includes("pendingCountsText("))
})

test("the Finishing Allocation tab shows the page Total as a badge like Machine and Manual, without opening it", () => {
	assert.equal(pendingTotal({ Machine: 32, Manual: 16 }), 48)
	assert.equal(pendingTotal(null), 0)
	const page = readFileSync(new URL("../src/departments/planning/time-and-action/sheet/TimeAndActionSheet.vue", import.meta.url), "utf8")
	assert.ok(page.includes('<Tab value="finishing-allocation">Finishing Allocation <span v-if="finishingPending !== null" class="ta-page-tabs__count">{{ finishingPending }}</span></Tab>'))
	assert.ok(page.includes("pendingTotal(await getPendingTabCounts())"))
	assert.ok(page.includes(`@counts="finishingPending = pendingTotal($event)"`))
	const tab = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/FinishingAllocationTab.vue", import.meta.url), "utf8")
	assert.ok(tab.includes('emit("counts", counts)'))
	assert.equal(tab.match(/setCounts\(await getPendingTabCounts\(\)\)/g).length, 1)
	assert.ok(tab.includes("setCounts(listed?.pending_counts || null)"))
	assert.ok(page.includes('<Tab value="leave-allocation">Leave Allocation</Tab>'))
})

test("dragging a row before another reorders the full list, hidden rows included", () => {
	assert.deepEqual(moveRow(rows, "c", "b").map((row) => row.name), ["a", "c", "b"])
	assert.deepEqual(moveRow(rows, "b", null).map((row) => row.name), ["a", "c", "b"])
	assert.deepEqual(moveRow(rows, "b", "b").map((row) => row.name), ["a", "b", "c"])
})

test("payload sends only the editable fields in order, with a typed Start only on a typed row", () => {
	const auto = { is_start_auto: 1, start_date: null }
	assert.deepEqual(rowPayload(rows.slice(1, 3)), [
		{ name: "b", lot: "L2", production_order: null, quantity: null, target: 12000, accessory_details: "", remarks: "", ...auto },
		{ name: "c", lot: "L3", production_order: null, quantity: 3000, target: 6000, accessory_details: "", remarks: "", ...auto },
	])
	assert.deepEqual(rowPayload([{ name: "p", production_order: "PPO-1", target: 5000, is_start_auto: true, start_date: "2026-12-04" }]), [
		{ name: "p", lot: null, production_order: "PPO-1", quantity: null, target: 5000, accessory_details: "", remarks: "", ...auto },
	])
	assert.deepEqual(rowPayload([{ name: "t", lot: "L4", target: 5000, is_start_auto: false, start_date: "2026-12-10" }])[0], {
		name: "t", lot: "L4", production_order: null, quantity: null, target: 5000, accessory_details: "", remarks: "", is_start_auto: 0, start_date: "2026-12-10",
	})
})

test("totals count pending rows, their pieces and the last end date", () => {
	assert.deepEqual(unitTotals(rows), { open: 2, done: 1, pieces: 9000, lastEnd: "03-12-2026" })
})

test("a Production Order row is named by its Production Order", () => {
	assert.equal(rowName({ lot: "L1" }), "L1")
	assert.equal(rowName({ lot: null, production_order: "PPO-1" }), "PPO-1")
	assert.equal(rowCard({ production_order: "PPO-1", planned_qty: 30100 }).title, "PPO-1")
	assert.deepEqual(mergeBackCard({ production_order: "PPO-1" }).lines[0], { label: "Production Order", value: "PPO-1" })
})

test("every row offers Delete; Unassigned rows, Production Orders too, get a unit picker and Delete", () => {
	const folder = new URL("../src/departments/planning/time-and-action/finishing-allocation/", import.meta.url)
	const cell = readFileSync(new URL("AllocationCell.vue", folder), "utf8")
	const unit = readFileSync(new URL("UnitAllocationTable.vue", folder), "utf8")
	const tab = readFileSync(new URL("FinishingAllocationTab.vue", folder), "utf8")
	const card = readFileSync(new URL("UnassignedLotsTable.vue", folder), "utf8")
	assert.ok(cell.includes(`<button v-if="canWrite" type="button" class="fa-delete"`) && cell.includes("emit('delete')"))
	assert.ok(unit.includes(`@delete="emit('delete', row)"`))
	assert.ok(tab.includes(`@delete="(row) => deleteRow(unit, row)"`) && tab.includes("deleteAllocationRow(unit.allocation, row.name)"))
	assert.ok(tab.includes(`@delete="deleteUnassignedRow"`) && tab.includes("deleteUnassigned(lot.time_and_action)"))
	assert.ok(card.includes(`<Select :model-value="null"`) && !card.includes("canWrite && lot.lot"))
	assert.ok(card.includes(`emit('assign', lot, $event)`) && card.includes(`emit('delete', lot)`))
	assert.ok(tab.includes("{ lot: lot.lot, production_order: lot.production_order, target: lastTarget(unit) }"))
})

test("deleting a unit row reloads Unassigned and the counts from the server", () => {
	const tab = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/FinishingAllocationTab.vue", import.meta.url), "utf8")
	const api = readFileSync(new URL("../src/api/finishingAllocation.js", import.meta.url), "utf8")
	const deleteRow = tab.slice(tab.indexOf("function deleteRow("), tab.indexOf("function deleteUnassignedRow("))
	assert.ok(deleteRow.includes("const listed = await getUnassignedLots()"))
	assert.ok(deleteRow.includes("unassigned.lots = listed?.unassigned || []"))
	assert.ok(deleteRow.includes("setCounts(listed?.pending_counts || null)"))
	assert.ok(api.includes("callMethod(`${WEB}.get_unassigned_lots`)"))
})

test("chip tones", () => {
	assert.equal(mrpTone("Updated"), "success")
	assert.equal(mrpTone("Not updated"), "danger")
	assert.equal(mrpTone("No PPO"), "muted")
	assert.equal(statusTone(rows[0]), "success")
	assert.equal(statusTone({ status: "Completed" }), "success")
	assert.equal(statusTone(rows[1]), "info")
	assert.equal(statusTone(rows[2]), "warning")
})

test("slip shows signed working days against the frozen date", () => {
	assert.equal(slipText(2), "+2")
	assert.equal(slipText(-1), "−1")
	assert.equal(slipText(0), "0")
	assert.equal(slipText(null), "")
	assert.equal(slipTone(2), "danger")
	assert.equal(slipTone(-1), "success")
	assert.equal(slipTone(0), "")
})

test("warns when the packing Work Order is at another unit", () => {
	assert.equal(workOrderUnitWarning({ work_order_unit: "S-1", work_order_unit_name: "Other" }, "S-2"), "WO at Other")
	assert.equal(workOrderUnitWarning({ work_order_unit: "S-2" }, "S-2"), "")
	assert.equal(workOrderUnitWarning({}, "S-2"), "")
})

test("hover card lists dates as DD-MM-YYYY", () => {
	const card = rowCard({ ...rows[1], start_date: "2026-11-28", revised_dispatch_date: "2026-12-02", frozen_dispatch_date: "2026-11-30", slip: 2, work_order: "WO-1", duration: 0.5 })
	assert.equal(card.title, "L2")
	const lines = Object.fromEntries(card.lines.map((line) => [line.label, line.value]))
	assert.equal(lines.Start, "28-11-2026")
	assert.equal(lines["Frozen dispatch"], "30-11-2026 (+2 working days)")
	assert.equal(Object.fromEntries(rowCard({ ...rows[1], frozen_dispatch_date: "2026-11-30", slip: -1 }).lines.map((line) => [line.label, line.value]))["Frozen dispatch"], "30-11-2026 (−1 working day)")
	assert.equal(lines.Duration, "0.50 days")
	assert.equal(lines.Quantity, "6,000 · Lot qty")
	assert.equal(lines["Lot total"], undefined)
	assert.equal(Object.fromEntries(rowCard({ ...rows[1], is_cutting_completed: true }).lines.map((line) => [line.label, line.value])).Quantity, "6,000 · Cutting qty (cutting completed)")
	const splitLines = Object.fromEntries(rowCard(rows[2]).lines.map((line) => [line.label, line.value]))
	assert.equal(splitLines.Quantity, "3,000 · Lot qty")
	assert.equal(splitLines["Lot total"], "6,000")
	const balanceLines = Object.fromEntries(rowCard({ lot: "F0826-19", quantity: null, is_balance: true, planned_qty: 1252, lot_qty: 1752 }).lines.map((line) => [line.label, line.value]))
	assert.equal(balanceLines.Quantity, "1,252 · Lot qty")
	assert.equal(balanceLines["Lot total"], "1,752")
})

test("the finishing grid freezes only # by default and chosen columns first, keeps the drag handle out of the column chooser", async () => {
	const { arrangedAllocationColumns, CHOOSABLE_COLUMNS, FINISHING_LAYOUT_KEY } = await import("../src/departments/planning/time-and-action/finishing-allocation/finishingAllocation.js")
	const { emptySheetLayout, moveColumn, setFrozen } = await import("../src/departments/planning/time-and-action/sheet/sheetLayout.js")
	assert.equal(FINISHING_LAYOUT_KEY, "WebFinishingAllocation")
	assert.ok(!CHOOSABLE_COLUMNS.some((column) => column.key === "handle"))
	assert.deepEqual(CHOOSABLE_COLUMNS.filter((column) => column.locked).map((column) => column.key), ["idx"])
	const defaults = arrangedAllocationColumns(emptySheetLayout())
	assert.deepEqual(defaults.slice(0, 5).map((column) => [column.key, column.frozen]), [["handle", true], ["idx", true], ["lot", false], ["style", false], ["mrp_status", false]])
	assert.equal(defaults[1].lastFrozen, true)
	assert.deepEqual(defaults.map((column) => column.key), ALLOCATION_COLUMNS.map((column) => column.key))
	const saved = { ...setFrozen(setFrozen(setFrozen(emptySheetLayout(), "idx", false), "lot", true), "status", true), order: ["status", "style", "lot", "idx"], visibility: { idx: false, style: false } }
	const arranged = arrangedAllocationColumns(saved)
	assert.deepEqual(arranged.slice(0, 5).map((column) => [column.key, column.frozen]), [["handle", true], ["idx", true], ["status", true], ["lot", true], ["mrp_status", false]])
	assert.ok(!arranged.some((column) => column.key === "style"))
	assert.equal(arranged[3].lastFrozen, true)
	assert.deepEqual(moveColumn(CHOOSABLE_COLUMNS, emptySheetLayout(), "idx", "status").order, [])
	assert.equal(moveColumn(CHOOSABLE_COLUMNS, emptySheetLayout(), "style", "lot").order.slice(0, 3).join(), "idx,style,lot")
})

test("Finishing Allocation widths come from the saved layout, frozen offsets follow them, and the header word floor holds", async () => {
	const { arrangedAllocationColumns } = await import("../src/departments/planning/time-and-action/finishing-allocation/finishingAllocation.js")
	const { emptySheetLayout, frozenOffsets, headerMinWidth, setFrozen, setWidth } = await import("../src/departments/planning/time-and-action/sheet/sheetLayout.js")
	const layout = setWidth(setWidth(setFrozen(setFrozen(setFrozen(emptySheetLayout(), "lot", true), "style", true), "status", true), "lot", 220), "frozen_dispatch_date", 10)
	const arranged = arrangedAllocationColumns(layout)
	const byKey = Object.fromEntries(arranged.map((column) => [column.key, column]))
	assert.equal(byKey.lot.width, 220)
	assert.equal(byKey.frozen_dispatch_date.width, headerMinWidth({ label: "Frozen Dispatch" }))
	assert.deepEqual(frozenOffsets(arranged), { handle: 0, idx: 30, lot: 30 + byKey.idx.width, style: 30 + byKey.idx.width + 220, status: 30 + byKey.idx.width + 220 + byKey.style.width })
})

test("the intro helper text is gone from the Finishing Allocation tab", () => {
	const source = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/FinishingAllocationTab.vue", import.meta.url), "utf8")
	assert.ok(!source.includes("Lots per finishing unit in priority order"))
})

test("every row's Start is typed, Dispatched rows included; the first open row's sets the unit start; a new unit has no start date field; only the Allocation Edit User gets the input", async () => {
	const { startDateRow } = await import("../src/departments/planning/time-and-action/finishing-allocation/finishingAllocation.js")
	assert.equal(startDateRow(rows).name, "b")
	assert.equal(startDateRow([]), null)
	const cell = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/AllocationCell.vue", import.meta.url), "utf8")
	assert.ok(cell.includes("column.key === 'start_date'") && cell.includes('<DateField v-if="canWrite && canEditAllocation" class="fa-start"'))
	assert.ok(cell.includes("props.row.is_start_auto = props.isStartRow || !value"))
	const tab = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/FinishingAllocationTab.vue", import.meta.url), "utf8")
	const table = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/UnitAllocationTable.vue", import.meta.url), "utf8")
	assert.ok(!tab.includes("First start date") && !table.includes("First start date"))
	assert.ok(tab.includes("canEditAllocation.value = Boolean(payload?.can_edit_allocation)") && table.includes(':can-edit-allocation="canEditAllocation"'))
})

test("a typed Start shows a blue dot; an auto Start does not", () => {
	const cell = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/AllocationCell.vue", import.meta.url), "utf8")
	assert.ok(cell.includes('<span v-if="row.is_start_auto === false" class="fa-typed-dot"'))
	assert.match(cell, /\.fa-typed-dot \{[^}]*background: var\(--erp-info\)/)
	assert.ok(!cell.includes("is-typed"))
})

test("split and balance rows offer Merge back; a plain row does not", () => {
	assert.equal(isSplitRow({ quantity: 1000 }), true)
	assert.equal(isSplitRow({ quantity: null, is_balance: true }), true)
	assert.equal(isSplitRow({ quantity: null, is_balance: false }), false)
	assert.equal(isSplitRow({ quantity: 0 }), false)
	const card = mergeBackCard({ lot: "L9" })
	assert.equal(card.title, "Merge back")
	assert.deepEqual(card.lines.map((line) => line.label), ["Lot", "Result", "Removes"])
})

test("clearing a saved Split Qty (blank or 0) marks the row for merge back", () => {
	const saved = [{ name: "a", quantity: 1000 }, { name: "b", quantity: null }, { name: "c", quantity: 500 }]
	assert.equal(clearedSplitRow(saved, [{ name: "a", quantity: 1000 }, { name: "b", quantity: "" }, { name: "c", quantity: 600 }]), null)
	assert.equal(clearedSplitRow(saved, [{ name: "a", quantity: "" }, { name: "b" }, { name: "c", quantity: 500 }]).name, "a")
	assert.equal(clearedSplitRow(saved, [{ name: "a", quantity: 1000 }, { name: "b" }, { name: "c", quantity: 0 }]).name, "c")
	assert.equal(clearedSplitRow(saved, [{ name: "new", quantity: "" }]), null)
})

test("the tab merges back through the merge endpoint, from the action and from a cleared Split Qty", () => {
	const tab = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/FinishingAllocationTab.vue", import.meta.url), "utf8")
	const cell = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/AllocationCell.vue", import.meta.url), "utf8")
	assert.match(tab, /@merge="\(row\) => mergeBack\(unit, row.name\)"/)
	assert.match(tab, /createAllocationSaves\(/)
	assert.match(cell, /class="fa-merge"/)
	assert.doesNotMatch(cell, /\stitle=/)
})

function splitUnit(name, lot) {
	const rows = [{ name: `${name}-1`, lot, quantity: 1000 }, { name: `${name}-2`, lot, quantity: null, is_balance: true }]
	return { allocation: { name, modified: "m0", rows }, rows: rows.map((row) => ({ ...row })), saving: false, merging: false, version: 0, extra: {}, timer: null, inflight: null, error: "" }
}

test("two units clearing a Split Qty at once both merge, one after the other, without waiting on each other", async () => {
	const { createAllocationSaves } = await import("../src/departments/planning/time-and-action/finishing-allocation/allocationSaves.js")
	const units = [splitUnit("A", "LA"), splitUnit("B", "LB")]
	const calls = []
	let running = 0
	const merge = async (allocation, row, others) => {
		running += 1
		assert.equal(running, 1, "merges never overlap")
		calls.push({ name: allocation.name, row, others })
		await new Promise((resolve) => setTimeout(resolve, 15))
		running -= 1
		const merged = { name: allocation.name, modified: `${allocation.modified}+`, rows: [{ name: row, lot: allocation.rows[0].lot, quantity: null }] }
		return { allocation: merged, others: [] }
	}
	const saves = createAllocationSaves({ units: () => units, save: async () => assert.fail("a cleared split must not plain-save"), merge, delay: 5 })
	units[0].rows[0].quantity = ""
	saves.queueSave(units[0])
	await new Promise((resolve) => setTimeout(resolve, 2))
	units[1].rows[0].quantity = 0
	saves.queueSave(units[1])
	const settled = Promise.all(units.map(saves.settle))
	const timeout = new Promise((_, reject) => setTimeout(() => reject(new Error("merge saves hung")), 1000))
	await Promise.race([settled, timeout])
	assert.deepEqual(calls.map((call) => [call.name, call.row]), [["A", "A-1"], ["B", "B-1"]])
	assert.deepEqual(calls[1].others, { A: "m0+" })
	for (const unit of units) {
		assert.equal(unit.error, "")
		assert.equal(unit.saving, false)
		assert.deepEqual(unit.rows.map((row) => row.name), [`${unit.allocation.name}-1`])
	}
})

test("a merge result drops the rows the server removed even while the user has newer edits", async () => {
	const { createAllocationSaves } = await import("../src/departments/planning/time-and-action/finishing-allocation/allocationSaves.js")
	const unit = splitUnit("A", "LA")
	unit.rows.push({ name: "", lot: "NEW", quantity: null })
	unit.version = 2
	const saves = createAllocationSaves({ units: () => [unit], save: null, merge: null })
	saves.applyResult(unit, { name: "A", modified: "m1", rows: [{ name: "A-1", lot: "LA", quantity: null }] }, 1)
	assert.deepEqual(unit.rows.map((row) => row.name), ["A-1", ""])
})

test("a save result keeps a Start the user typed meanwhile and takes the server's date on auto rows", async () => {
	const { createAllocationSaves } = await import("../src/departments/planning/time-and-action/finishing-allocation/allocationSaves.js")
	const server = [{ name: "A-1", lot: "LA", start_date: "2026-12-01", is_start_auto: true }, { name: "A-2", lot: "LB", start_date: "2026-12-02", is_start_auto: true }]
	const unit = {
		allocation: { name: "A", rows: server }, version: 2,
		rows: [{ ...server[0], start_date: "2026-12-10", is_start_auto: false }, { ...server[1], start_date: "2026-11-01" }],
	}
	createAllocationSaves({ units: () => [unit], save: null, merge: null }).applyResult(unit, { name: "A", modified: "m1", rows: server }, 1)
	assert.deepEqual(unit.rows.map((row) => [row.start_date, row.is_start_auto]), [["2026-12-10", false], ["2026-12-02", true]])
})

test("open lots on no unit show in an Unassigned card where a unit is picked", () => {
	const tab = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/FinishingAllocationTab.vue", import.meta.url), "utf8")
	const card = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/UnassignedLotsTable.vue", import.meta.url), "utf8")
	assert.ok(tab.includes("<UnassignedLotsTable"))
	assert.ok(tab.includes("payload?.unassigned"))
	assert.ok(card.includes("Unassigned"))
	assert.ok(card.includes("<Select"))
	assert.ok(card.includes('doctype="YRP Production Order"') && card.includes("lot.lot_qty") && card.includes(">Quantity<") && !card.includes("Lot Qty"))
	assert.ok(!card.includes("pending_qty") && !card.includes("Pending Qty"))
	assert.ok(tab.includes(":lots=\"shownUnassigned\""))
})

test("lots come in on their own: no Add lots button or dialog, and the Columns menu has no helper text", () => {
	const folder = new URL("../src/departments/planning/time-and-action/", import.meta.url)
	const unit = readFileSync(new URL("finishing-allocation/UnitAllocationTable.vue", folder), "utf8")
	const tab = readFileSync(new URL("finishing-allocation/FinishingAllocationTab.vue", folder), "utf8")
	const columns = readFileSync(new URL("sheet/SheetColumnsPanel.vue", folder), "utf8")
	assert.doesNotMatch(unit, /Add lots/)
	assert.doesNotMatch(tab, /AddLotsDialog/)
	assert.doesNotMatch(columns, /Tick to show/)
})

test("only the Allocation Edit User gets the drag handles", () => {
	const table = readFileSync(new URL("../src/departments/planning/time-and-action/finishing-allocation/UnitAllocationTable.vue", import.meta.url), "utf8")
	assert.ok(table.includes(`<span v-if="column.key === 'handle' && canWrite && canEditAllocation && !reorderBlocked" class="fa-handle__grip" draggable="true"`))
	assert.ok(table.includes("reorderBlockedText({ canWrite: props.canWrite && props.canEditAllocation"))
})

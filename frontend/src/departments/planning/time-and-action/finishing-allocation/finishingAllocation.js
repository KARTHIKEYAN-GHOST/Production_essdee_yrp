import { formatDisplayDate } from "../../../../utils/dateFormat.js"
import { arrangeColumns } from "../sheet/sheetLayout.js"

export const FINISHING_LAYOUT_KEY = "WebFinishingAllocation"

/** Finishing Allocation columns in the "Winter Finishing plan" sheet order, # locked like the T&A sheet Serial No; `editable` cells save inline. */
export const ALLOCATION_COLUMNS = [
	{ key: "handle", label: "", width: 30 },
	{ key: "idx", label: "#", width: 44, numeric: true, locked: true },
	{ key: "lot", label: "Lot No", width: 230 },
	{ key: "style", label: "Style", width: 140 },
	{ key: "mrp_status", label: "MRP", width: 110 },
	{ key: "accessory_details", label: "Acc details", width: 110, editable: true, type: "text" },
	{ key: "work_order", label: "Work Order", width: 130 },
	{ key: "planned_qty", label: "Quantity", width: 100, numeric: true },
	{ key: "quantity", label: "Split Qty", width: 90, editable: true, type: "number" },
	{ key: "remarks", label: "Update IH", width: 140, editable: true, type: "text" },
	{ key: "target", label: "Target", width: 90, editable: true, type: "number" },
	{ key: "duration", label: "Duration", width: 80, numeric: true },
	{ key: "start_date", label: "Start", width: 150, date: true },
	{ key: "end_date", label: "End", width: 116, date: true },
	{ key: "revised_dispatch_date", label: "Rev Dispatch", width: 120, date: true },
	{ key: "frozen_dispatch_date", label: "Frozen Dispatch", width: 160, date: true },
	{ key: "status", label: "Status", width: 190 },
]

/** Columns offered in the column chooser; the drag handle always stays first. */
export const CHOOSABLE_COLUMNS = ALLOCATION_COLUMNS.filter((column) => column.key !== "handle")

/** Columns to render for a saved layout: the drag handle, then frozen columns, then the rest; the handle is frozen with them. */
export function arrangedAllocationColumns(layout) {
	const arranged = arrangeColumns(CHOOSABLE_COLUMNS, layout)
	return [{ ...ALLOCATION_COLUMNS[0], frozen: arranged.some((column) => column.frozen), lastFrozen: false }, ...arranged]
}

/** Hidden behind Show completed: anything not pending (not fully dispatched) on the T&A Machine or Manual tab. */
export const isFinishingCompleted = (row) => !row.is_pending

/** Machine + Manual pending T&As, the Finishing Allocation tab badge. */
export const pendingTotal = (counts) => Object.values(counts || {}).reduce((sum, count) => sum + count, 0)

/** "Machine 32 · Manual 16 · Total 48" from the T&A tab counts. */
export function pendingCountsText(counts) {
	if (!counts) return ""
	const parts = Object.entries(counts).map(([tab, count]) => `${tab} ${count}`)
	return [...parts, `Total ${pendingTotal(counts)}`].join(" · ")
}

/** The row whose typed Start is the unit's first start date: the first open row. Every other row, Done rows included, keeps a typed Start as its own. */
export const startDateRow = (rows) => rows.find((row) => !row.is_done) || null

/** Sort and filter accessor of sheetFilters.js for the allocation columns. */
export const finishingAccessor = {
	type: (column) => (column.numeric || column.type === "number" ? "number" : column.date ? "date" : "text"),
	value: (column, row) => row[column.key] ?? null,
	text: (column, row) => (column.date ? formatDisplayDate(row[column.key], "") : String(row[column.key] ?? "")),
}

const MRP_TONES = { Updated: "success", "Not updated": "danger" }

/** The full row list with `dragName` placed before `targetName` (or last when null). */
export function moveRow(rows, dragName, targetName) {
	if (dragName === targetName) return [...rows]
	const moving = rows.find((row) => row.name === dragName)
	const rest = rows.filter((row) => row.name !== dragName)
	const index = targetName ? rest.findIndex((row) => row.name === targetName) : -1
	rest.splice(index < 0 ? rest.length : index, 0, moving)
	return rest
}

export function rowPayload(rows) {
	return rows.map((row) => ({
		name: row.name,
		lot: row.lot || null,
		production_order: row.production_order || null,
		quantity: Number(row.quantity) || null,
		target: Number(row.target) || 0,
		accessory_details: row.accessory_details || "",
		remarks: row.remarks || "",
		is_start_auto: row.is_start_auto === false ? 0 : 1,
		start_date: row.is_start_auto === false ? row.start_date || null : null,
	}))
}

/** The row's Lot, else its Production Order. */
export const rowName = (row) => row.lot || row.production_order

/** A row of a split Lot: it has a Split Qty or is the Lot's balance row. */
export const isSplitRow = (row) => Boolean(Number(row.quantity) || row.is_balance)

/** The first row whose saved Split Qty was cleared (blank or 0); saving it merges the Lot back. */
export function clearedSplitRow(saved, rows) {
	const stored = new Map(saved.map((row) => [row.name, row]))
	return rows.find((row) => Number(stored.get(row.name)?.quantity) && !Number(row.quantity)) || null
}

/** Hover card of the Merge back action. */
export const mergeBackCard = (row) => ({
	title: "Merge back",
	lines: [
		{ label: row.lot ? "Lot" : "Production Order", value: rowName(row) },
		{ label: "Result", value: "One row here with the full Lot qty" },
		{ label: "Removes", value: "The Lot's other rows, in every unit" },
	],
})

export function unitTotals(rows) {
	const open = rows.filter((row) => row.is_pending)
	const lastEnd = open.reduce((latest, row) => (row.end_date && row.end_date > latest ? row.end_date : latest), "")
	return {
		open: open.length,
		done: rows.length - open.length,
		pieces: open.reduce((total, row) => total + (Number(row.planned_qty) || 0), 0),
		lastEnd: lastEnd ? formatDisplayDate(lastEnd) : "",
	}
}

export const mrpTone = (status) => MRP_TONES[status] || "muted"

const STATUS_TONES = { Dispatched: "success", Completed: "success", "No T&A": "warning" }

/** Tone of the T&A sheet Status shown on the row. */
export const statusTone = (row) => STATUS_TONES[row.status] || "info"

/** True while an input of the table body has focus; a focused drag handle does not count, so a dropped row moves at once. */
export const isEditingInput = (body, active) => Boolean(body?.contains(active) && active?.matches("input, select, textarea"))

/** Why rows cannot be dragged right now, or "" when they can. */
export function reorderBlockedText({ canWrite, sorts }) {
	if (!canWrite || !sorts.length) return ""
	return "Drag to reorder is off while the rows are sorted. Clear the sort to reorder."
}

export function slipText(slip) {
	if (slip === null || slip === undefined) return ""
	if (slip > 0) return `+${slip}`
	return slip < 0 ? `−${Math.abs(slip)}` : "0"
}

export function slipTone(slip) {
	if (!slip) return ""
	return slip > 0 ? "danger" : "success"
}

export function workOrderUnitWarning(row, unit) {
	if (!row.work_order_unit || row.work_order_unit === unit) return ""
	return `WO at ${row.work_order_unit_name || row.work_order_unit}`
}

export const formatDuration = (value) => (Number(value) || 0).toFixed(2)
export const formatQty = (value) => (Number(value) || 0).toLocaleString("en-IN")

/** Hover card of one row: dates, Work Order, Finishing Plan and T&A facts. */
export function rowCard(row) {
	const slip = row.slip ? ` (${slipText(row.slip)} working day${Math.abs(row.slip) === 1 ? "" : "s"})` : ""
	const frozen = row.frozen_dispatch_date ? `${formatDisplayDate(row.frozen_dispatch_date)}${slip}` : "Not frozen"
	const showLotTotal = row.lot_qty != null && (isSplitRow(row) || Number(row.lot_qty) !== Number(row.planned_qty))
	const lines = [
		{ label: "Style", value: row.style || "—" },
		{ label: "Quantity", value: `${formatQty(row.planned_qty)} · ${row.is_cutting_completed ? "Cutting qty (cutting completed)" : "Lot qty"}${row.split_excess ? " · split rows exceed the Lot's qty" : ""}` },
		...(showLotTotal ? [{ label: "Lot total", value: formatQty(row.lot_qty) }] : []),
		{ label: "Duration", value: `${formatDuration(row.duration)} days` },
		{ label: "Start", value: formatDisplayDate(row.start_date) },
		{ label: "End", value: formatDisplayDate(row.end_date) },
		{ label: "Rev dispatch", value: formatDisplayDate(row.revised_dispatch_date) },
		{ label: "Frozen dispatch", value: frozen },
		{ label: "Work Order", value: row.work_order ? `${row.work_order}${row.work_order_status ? ` · ${row.work_order_status}` : ""}` : "Not raised" },
		{ label: "Finishing Plan", value: row.finishing_plan ? `${row.finishing_plan} · ${row.fp_status}` : "—" },
		{ label: "T&A next action", value: row.next_action || "—" },
	]
	return { title: rowName(row), lines }
}

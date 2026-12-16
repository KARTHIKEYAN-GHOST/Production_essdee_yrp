import { callMethod } from "./frappe.js"

const WEB = "essdee_yrp.finishing_allocation.web"

export const getAllocations = () => callMethod(`${WEB}.get_allocations`)

export const getPendingTabCounts = () => callMethod(`${WEB}.get_pending_tab_counts`)

/** Unassigned rows and pending counts, reloaded after a unit row is deleted. */
export const getUnassignedLots = () => callMethod(`${WEB}.get_unassigned_lots`)


export function createAllocation(unit, startDate, holidayList) {
	return callMethod(`${WEB}.create_allocation`, { unit, start_date: startDate || null, holiday_list: holidayList || null })
}

/** Save rows (order = priority) and unit fields; the reply carries the recomputed dates. */
export function saveAllocation(allocation, { rows, startDate, holidayList } = {}) {
	return callMethod(`${WEB}.save_allocation`, {
		name: allocation.name,
		modified: allocation.modified,
		rows: rows ? JSON.stringify(rows) : null,
		start_date: startDate || null,
		holiday_list: holidayList === undefined ? null : holidayList,
	})
}

export function moveAllocationRow(source, row, target, index) {
	return callMethod(`${WEB}.move_row`, {
		source: source.name, row, target: target.name, index, source_modified: source.modified, target_modified: target.modified,
	})
}

/** Undo a split: every row of the row's Lot, in every unit, becomes one full-lot row in this unit; `others` maps allocation name to modified. */
export function mergeBackAllocationRow(allocation, row, others, rows) {
	return callMethod(`${WEB}.merge_back`, {
		name: allocation.name, modified: allocation.modified, row, others: JSON.stringify(others), rows: rows ? JSON.stringify(rows) : null,
	})
}

export function addAllocationLots(allocation, lots) {
	return callMethod(`${WEB}.add_lots`, { name: allocation.name, modified: allocation.modified, lots: JSON.stringify(lots) })
}

export function deleteAllocationRow(allocation, row) {
	return callMethod(`${WEB}.delete_row`, { name: allocation.name, modified: allocation.modified, row })
}

export const deleteUnassigned = (timeAndAction) => callMethod(`${WEB}.delete_unassigned`, { time_and_action: timeAndAction })

export function freezeDispatchDates(allocation) {
	return callMethod(`${WEB}.freeze_dispatch_dates`, { name: allocation.name, modified: allocation.modified })
}

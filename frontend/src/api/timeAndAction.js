import { callMethod, callRead } from "./frappe.js"

const CREATE = "essdee_yrp.time_and_action.create"
const UPDATE = "essdee_yrp.time_and_action.update"
const WEB = "essdee_yrp.time_and_action.web"
const SHEET = "essdee_yrp.time_and_action.sheet"
const PRODUCTION_ORDER = "essdee_yrp.time_and_action.production_order"

export function getOpenTimeAndActions(filters) {
	return callMethod(`${WEB}.get_open_time_and_actions`, {
		lot: filters.lot || null,
		item: filters.item || null,
		action: filters.action || null,
	})
}

export function getTimeAndActionSheet(filters) {
	return callMethod(`${SHEET}.get_time_and_action_sheet`, {
		masters: JSON.stringify(filters.masters || []), status: filters.status || null, search: filters.search || null, season: filters.season || null,
	})
}

const USER_SETTINGS = "frappe.model.utils.user_settings"
const SHEET_LAYOUT_KEY = "WebTimeAndActionSheet"

/** The user's saved grid layout under `key` in Frappe user settings of SD YRP Time and Action, or null. */
export async function getSheetLayout(key = SHEET_LAYOUT_KEY) {
	const raw = await callRead(`${USER_SETTINGS}.get`, { doctype: "SD YRP Time and Action" })
	const settings = typeof raw === "string" ? JSON.parse(raw || "{}") : raw || {}
	return settings?.[key] ?? null
}

export function saveSheetLayout(layout, key = SHEET_LAYOUT_KEY) {
	return callMethod(`${USER_SETTINGS}.save`, { doctype: "SD YRP Time and Action", user_settings: JSON.stringify({ [key]: layout }) })
}

export function getLotTimeAndAction(lot) {
	return callMethod(`${WEB}.get_lot_time_and_action`, { lot })
}

export function getUpdateData(timeAndAction) {
	return callMethod(`${UPDATE}.get_update_data`, { time_and_action: timeAndAction })
}

export function previewActualDates(timeAndAction, changes, modified) {
	return callMethod(`${UPDATE}.preview_actual_dates`, { time_and_action: timeAndAction, changes: JSON.stringify(changes), modified })
}

export function updateActualDates(timeAndAction, changes, modified) {
	return callMethod(`${UPDATE}.update_actual_dates`, { time_and_action: timeAndAction, changes: JSON.stringify(changes), modified })
}

export function completeTimeAndAction(timeAndAction) {
	return callMethod(`${UPDATE}.complete_time_and_action`, { time_and_action: timeAndAction })
}

export function updateStartDate(timeAndAction, startDate) {
	return callMethod(`${UPDATE}.update_start_date`, { time_and_action: timeAndAction, start_date: startDate })
}

export function reviseDates(timeAndAction, reason) {
	return callMethod(`${UPDATE}.revise_dates`, { time_and_action: timeAndAction, reason })
}

export function getSchedulePreview(master, startDate) {
	return callMethod(`${CREATE}.get_schedule_preview`, { master, start_date: startDate })
}

export function createTimeAndAction(against, againstId, master, startDate, workStations, plannedSuppliers) {
	return callMethod(`${CREATE}.create_time_and_action`, {
		against,
		against_id: againstId,
		master,
		start_date: startDate,
		work_stations: JSON.stringify(workStations || {}),
		planned_suppliers: JSON.stringify(plannedSuppliers || {}),
	})
}

export function getProductionOrderTimeAndAction(productionOrder) {
	return callMethod(`${PRODUCTION_ORDER}.get_production_order_time_and_action`, { production_order: productionOrder })
}

export function getConvertibleLots(timeAndAction) {
	return callMethod(`${PRODUCTION_ORDER}.get_convertible_lots`, { time_and_action: timeAndAction })
}

export function convertToLotTimeAndAction(timeAndAction, lots) {
	return callMethod(`${PRODUCTION_ORDER}.convert_to_lot_time_and_action`, { time_and_action: timeAndAction, lots: JSON.stringify(lots) })
}

const SPLIT = "essdee_yrp.time_and_action.split"

export function getSplitLots(timeAndAction, txt) {
	return callMethod(`${SPLIT}.get_split_lots`, { time_and_action: timeAndAction, txt: txt || null })
}

export function splitTimeAndAction(timeAndAction, lots, skippedActions = []) {
	return callMethod(`${SPLIT}.split_time_and_action`, { time_and_action: timeAndAction, lots: JSON.stringify(lots), skipped_actions: JSON.stringify(skippedActions) })
}

const SUPPLIERS = "essdee_yrp.time_and_action.suppliers"

export function getSupplierChips(timeAndAction) {
	return callMethod(`${SUPPLIERS}.get_supplier_chips`, { time_and_action: timeAndAction })
}

export function setPlannedSuppliers(timeAndAction, action, suppliers) {
	return callMethod(`${SUPPLIERS}.set_planned_suppliers`, { time_and_action: timeAndAction, action, suppliers: JSON.stringify(suppliers) })
}

export function revertTimeAndAction(timeAndAction) {
	return callMethod(`${UPDATE}.revert_time_and_action`, { time_and_action: timeAndAction })
}

export function getActionProcessQuantities(timeAndAction, action) {
	return callMethod("essdee_yrp.time_and_action.process_quantities.get_action_process_quantities", { time_and_action: timeAndAction, action })
}

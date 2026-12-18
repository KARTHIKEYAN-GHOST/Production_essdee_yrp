import { callMethod, callRead } from "./frappe.js"

const API = "essdee_yrp.ie.api"
const HR = "essdee_yrp.ie.hr_client"
const REPORTS = "essdee_yrp.ie.reports"

export function getIeCapabilities() {
	return callRead(`${API}.get_ie_capabilities`)
}

export function getIeReferenceOptions() {
	return callRead(`${API}.get_ie_reference_options`)
}

export function getHrWorkstationOptions() {
	return callRead(`${HR}.get_hr_workstation_options`)
}

export function getHrSewingEmployees(params = {}) {
	return callRead(`${HR}.get_hr_sewing_employees`, params)
}

export function updateWorkstationIeConfig(payload) {
	return callMethod(`${API}.update_workstation_ie_config`, payload)
}

// OB Sheet
export function listOperationBulletins() {
	return callRead(`${API}.list_operation_bulletins`)
}

export function getOperationBulletin(name) {
	return callRead(`${API}.get_operation_bulletin`, { name })
}

export function saveOperationBulletin(payload) {
	return callMethod(`${API}.save_operation_bulletin`, { payload: JSON.stringify(payload) })
}

export function deleteOperationBulletin(name) {
	return callMethod(`${API}.delete_operation_bulletin`, { name })
}

export function createSewingOperation(payload) {
	return callMethod(`${API}.create_sewing_operation`, payload)
}

// Line Allocation
export function getLineAllocationBoard(allocationDate, supplier) {
	return callRead(`${API}.get_line_allocation_board`, {
		allocation_date: allocationDate || undefined,
		supplier: supplier || undefined,
	})
}

export function saveLineAllocationBoard(payload) {
	return callMethod(`${API}.save_line_allocation_board`, {
		allocation_date: payload.allocation_date,
		supplier: payload.supplier,
		allocations: JSON.stringify(payload.allocations || []),
		hr_branch: payload.hr_branch,
		hr_department: payload.hr_department,
		remarks: payload.remarks,
	})
}

export function copyPreviousDayAllocation(allocationDate, supplier) {
	return callMethod(`${API}.copy_previous_day_allocation`, {
		allocation_date: allocationDate,
		supplier,
	})
}

// IE Hourly Operator & Checker
export function listHourlyEntries(params = {}) {
	return callRead(`${API}.list_hourly_entries`, params)
}

export function getHourlyEntry(name) {
	return callRead(`${API}.get_hourly_entry`, { name })
}

export function prefillHourlyFromLotOrWo(params = {}) {
	return callRead(`${API}.prefill_hourly_from_lot_or_wo`, params)
}

export function saveHourlyEntry(payload) {
	return callMethod(`${API}.save_hourly_entry`, { payload: JSON.stringify(payload) })
}

export function listCheckerEntries(params = {}) {
	return callRead(`${API}.list_checker_entries`, params)
}

export function getCheckerEntry(name) {
	return callRead(`${API}.get_checker_entry`, { name })
}

export function saveCheckerEntry(payload) {
	return callMethod(`${API}.save_checker_entry`, { payload: JSON.stringify(payload) })
}

// NPT Entry
export function listNptLogs(params = {}) {
	return callRead(`${API}.list_npt_logs`, params)
}

export function saveNptLog(payload) {
	return callMethod(`${API}.save_npt_log`, { payload: JSON.stringify(payload) })
}

export function deleteNptLog(name) {
	return callMethod(`${API}.delete_npt_log`, { name })
}

// Reports
export function runIeReport(reportKey, filters = {}) {
	return callRead(`${REPORTS}.run_ie_report`, {
		report_key: reportKey,
		filters: JSON.stringify(filters),
	})
}

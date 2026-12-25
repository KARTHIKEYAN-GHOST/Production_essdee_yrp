import { callMethod, callRead, downloadMethodFile } from "../../../api/frappe.js"

export const PAYROLL_DOCTYPE = "SD Payroll Process"
export const PAYROLL_ROW_DOCTYPE = "SD Payroll Process Employee"
export const WEEKLY_REPORT_NAME = "Weekly Employee Report"
/** Every payroll call goes through the essdee_yrp proxy, which forwards it to the HR site. */
const PAYROLL = "essdee_yrp.hr.payroll"
const BASIC_PROFILE_FIELDS = ["name", "employee_name", "designation", "department", "branch", "employment_type", "date_of_joining"]
export const PROFILE_FIELDS = [
	...BASIC_PROFILE_FIELDS, "cell_number", "sd_is_migrant", "hostel", "canteen", "sd_uan", "sd_esic", "sd_esic_uan_date",
	"sd_minimum_wages", "sd_shift_rate", "salary_mode", "sd_bank_account_status", "sd_staff_salary", "sd_pay_later", "sd_via_cash",
	"bank_name", "bank_ac_no", "sd_bank_account_name", "ifsc_code",
]
export const PROCESS_ACTIONS = ["request_pf_approval", "approve_pf", "reject_pf", "open_review", "back_to_edit", "refetch", "update_employee_details", "submit_with_options"]

/** Runs the HR site's desk report; `{ columns, rows }` as Frappe returns them. */
export async function runWeeklyEmployeeReport(filters) {
	const message = await callRead(`${PAYROLL}.get_weekly_report`, { filters })
	return { columns: message?.columns || [], rows: message?.rows || [] }
}

/** The server mirrors validate_duplicate: any open or submitted process sharing a day, same unit and employment type (empty = all), checked at the employee level when `employees` is given. */
export async function findExistingProcess({ company, branch, employmentType, fromDate, toDate, employees }) {
	const args = {
		company, branch: branch || null, employment_type: employmentType || null, from_date: fromDate, to_date: toDate,
	}
	if (Array.isArray(employees) && employees.length) args.employees = employees
	return (await callRead(`${PAYROLL}.find_existing_process`, args)) || null
}

export function createPayrollProcess({
	company, branch, employmentType, department, shift, employee, fromDate, toDate, employeeStatus = "",
}) {
	return callMethod(`${PAYROLL}.create_process`, {
		filters: {
			from_date: fromDate, to_date: toDate, company, branch: branch || null,
			employment_type: employmentType || null, department: department || null,
			shift: shift || null, employee: employee || null, status: employeeStatus,
		},
	})
}

export async function listRecentProcesses({ limit = 10 } = {}) {
	return (await callRead(`${PAYROLL}.get_recent_processes`, { limit })) || []
}

export function listPayrollProcesses(params = {}) {
	return callRead(`${PAYROLL}.list_processes`, params)
}

export function deletePayrollProcesses(names) {
	return callMethod(`${PAYROLL}.delete_processes`, { names })
}

export function cancelPayrollProcesses(names) {
	return callMethod(`${PAYROLL}.cancel_processes`, { names })
}

export function exportPayrollProcessExcel(title, rows) {
	const safeTitle = String(title || "Payroll Process").trim() || "Payroll Process"
	return downloadMethodFile(`${PAYROLL}.export_process_excel`, { title: safeTitle, rows }, `${safeTitle}.xlsx`)
}

export function getPayrollProcess(name) {
	return callRead(`${PAYROLL}.get_process`, { name })
}

const READ_ONLY_ROW_FIELDS = []

function stripReadOnlyRowFields(row) {
	if (!row || typeof row !== "object") return row
	const cleaned = { ...row }
	for (const field of READ_ONLY_ROW_FIELDS) delete cleaned[field]
	return cleaned
}

/** Sends every row with every field (including yrp_advance, which the server refreshes): a missing row is deleted and a missing field is nulled. */
export function savePayrollRows(doc) {
	const employees = Array.isArray(doc.employees) ? doc.employees.map(stripReadOnlyRowFields) : doc.employees
	return callMethod(`${PAYROLL}.save_process_rows`, { name: doc.name, modified: doc.modified, employees })
}

export async function runProcessAction(name, method, args = {}) {
	if (!PROCESS_ACTIONS.includes(method)) throw new Error(`Unknown payroll action: ${method}`)
	await callMethod(`${PAYROLL}.run_process_action`, { name, method, args })
}
export const requestPfApproval = (name) => runProcessAction(name, "request_pf_approval")
export const approvePf = (name) => runProcessAction(name, "approve_pf")
export const openReview = (name) => runProcessAction(name, "open_review")
export const backToEdit = (name) => runProcessAction(name, "back_to_edit")
export const refetchProcess = (name) => runProcessAction(name, "refetch")

/** Saves `{ employee: { field: value } }` to each Employee; the server rechecks the rows' issues. */
export const updateEmployeeDetails = (name, changes) => runProcessAction(name, "update_employee_details", { changes })

export function rejectPf(name, reason) {
	if (!String(reason || "").trim()) throw new Error("A rejection reason is required.")
	return runProcessAction(name, "reject_pf", { reason })
}

/** Sets the submit options and submits in one server request; slips are created on the long queue. */
export function submitPayrollProcess(name, { slipsAsDraft, skipIssues = false }) {
	return runProcessAction(name, "submit_with_options", { slips_as_draft: slipsAsDraft ? 1 : 0, skip_issue_rows: skipIssues ? 1 : 0 })
}

async function fetchProfiles(ids, fields) {
	const rows = (await callRead(`${PAYROLL}.get_employee_profiles`, { employees: ids, fields })) || []
	return new Map(rows.map((row) => [row.name, row]))
}

/** Best effort: full profile, then basic fields, then an empty Map. */
export async function getEmployeeProfiles(employeeIds) {
	const ids = [...new Set((employeeIds || []).filter(Boolean))]
	if (!ids.length) return new Map()
	for (const fields of [PROFILE_FIELDS, BASIC_PROFILE_FIELDS]) {
		try {
			return await fetchProfiles(ids, fields)
		} catch {
			// Try the next, smaller field set.
		}
	}
	return new Map()
}

export function getSalarySlipCount(name) {
	return callRead(`${PAYROLL}.get_salary_slip_count`, { name })
}

/** Link options from the HR site for the report filters; rows are `{ name, label, description }`. */
export async function searchPayrollLink(doctype, text = "", filters = {}, pageLength = 20) {
	const rows = await callRead(`${PAYROLL}.search_link`, { doctype, txt: text, filters, page_length: pageLength })
	return Array.isArray(rows) ? rows : []
}

/** Desk links open on the HR site: `deskUrl` is the capability's `desk_url`. */
export const processDeskUrl = (name, deskUrl = "") => `${deskUrl}/app/sd-payroll-process/${encodeURIComponent(name)}`
export const salarySlipsDeskUrl = (name, deskUrl = "") => `${deskUrl}/app/sd-salary-slip?payroll_process=${encodeURIComponent(name)}`

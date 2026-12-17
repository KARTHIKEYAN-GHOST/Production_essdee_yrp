import { callMethod, callRead, getCount, getDoc, getList, submitDoc, updateDoc } from "../../../api/frappe.js"

export const PAYROLL_DOCTYPE = "SD Payroll Process"
export const PAYROLL_ROW_DOCTYPE = "SD Payroll Process Employee"
export const WEEKLY_REPORT_NAME = "Weekly Employee Report"
const PROCESS = "essdee_attendance.essdee_attendance.doctype.sd_payroll_process.sd_payroll_process"
const RECENT_FIELDS = [
	"name", "status", "docstatus", "from_date", "to_date", "company", "branch",
	"total_employees", "total_net", "issue_count", "modified",
]
const BASIC_PROFILE_FIELDS = ["name", "employee_name", "designation", "department", "branch", "employment_type", "date_of_joining"]
export const PROFILE_FIELDS = [
	...BASIC_PROFILE_FIELDS, "cell_number", "sd_is_migrant", "hostel", "canteen", "sd_uan", "sd_esic",
	"sd_minimum_wages", "sd_shift_rate", "salary_mode", "sd_bank_account_status", "sd_staff_salary", "sd_pay_later", "sd_via_cash",
	"bank_name", "bank_ac_no", "sd_bank_account_name", "ifsc_code",
]
export const PROCESS_ACTIONS = ["request_pf_approval", "approve_pf", "reject_pf", "open_review", "back_to_edit", "refetch", "update_employee_details"]

/** Runs the desk report; `{ columns, rows }` exactly as Frappe returns them. */
export async function runWeeklyEmployeeReport(filters) {
	const message = await callRead("frappe.desk.query_report.run", {
		report_name: WEEKLY_REPORT_NAME,
		filters,
		ignore_prepared_report: true,
	})
	return { columns: message?.columns || [], rows: message?.result || [] }
}

/** Mirrors the server's validate_duplicate. */
export async function findExistingProcess({ company, branch, fromDate, toDate }) {
	const rows = await getList(PAYROLL_DOCTYPE, {
		fields: ["name", "status", "docstatus"],
		filters: [
			["company", "=", company],
			["from_date", "=", fromDate],
			["to_date", "=", toDate],
			["docstatus", "<", 2],
			branch ? ["branch", "=", branch] : ["branch", "is", "not set"],
		],
		pageLength: 1,
	})
	return rows[0] || null
}

export function createPayrollProcess({ company, branch, fromDate, toDate }) {
	return callMethod(`${PROCESS}.create_from_report`, {
		filters: { from_date: fromDate, to_date: toDate, company, branch: branch || null },
		added_columns: [],
	})
}

export function listRecentProcesses({ limit = 10 } = {}) {
	return getList(PAYROLL_DOCTYPE, { fields: RECENT_FIELDS, orderBy: "modified desc", pageLength: limit })
}

export function getPayrollProcess(name) {
	return getDoc(PAYROLL_DOCTYPE, name)
}

/** Sends every row with every field: a missing row is deleted and a missing field is nulled. */
export function savePayrollRows(doc) {
	return updateDoc(PAYROLL_DOCTYPE, doc.name, { modified: doc.modified, employees: doc.employees })
}

export async function runProcessAction(name, method, args = {}) {
	if (!PROCESS_ACTIONS.includes(method)) throw new Error(`Unknown payroll action: ${method}`)
	await callMethod("frappe.handler.run_doc_method", { dt: PAYROLL_DOCTYPE, dn: name, method, args })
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

/** Saves the submit options when they changed, then submits; slips are created on the long queue. */
export async function submitPayrollProcess(doc, { slipsAsDraft, skipIssues = false }) {
	let current = doc
	const options = { slips_as_draft: slipsAsDraft ? 1 : 0, skip_issue_rows: skipIssues ? 1 : 0 }
	if (Object.entries(options).some(([field, value]) => Number(doc[field] || 0) !== value)) {
		current = await updateDoc(PAYROLL_DOCTYPE, doc.name, { modified: doc.modified, ...options })
	}
	return submitDoc(PAYROLL_DOCTYPE, doc.name, current.modified)
}

async function fetchProfiles(ids, fields) {
	const rows = await getList("Employee", { fields, filters: [["name", "in", ids]], pageLength: ids.length })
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
	return getCount("SD Salary Slip", [["payroll_process", "=", name], ["docstatus", "<", 2]])
}

export const processDeskUrl = (name) => `/app/sd-payroll-process/${encodeURIComponent(name)}`
export const salarySlipsDeskUrl = (name) => `/app/sd-salary-slip?payroll_process=${encodeURIComponent(name)}`

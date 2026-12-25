import { stockCellValue, todayIso } from "../../../components/reports/reportUtils.js"
import { normalizeReportColumn, normalizeReportRows } from "../../../composables/reportColumns.js"
import { plainTextFromHtml } from "../../../utils/documentValues.js"

export const DAY_WISE = "Day Wise Report"
export const SUMMARIZED = "Summarized Report"
export const REPORT_VIEWS = [DAY_WISE, SUMMARIZED, "PF View"].map((value) => ({ value, label: value }))
export const STATUS_OPTIONS = [{ value: "Active", label: "Active" }, { value: "Inactive", label: "Inactive" }, { value: "", label: "All" }]
// Desk defaults of the Day Wise checks, shown only for the Day Wise view.
export const DAY_WISE_CHECKS = [
	{ fieldname: "show_in_out", label: "Show In Out", default: 1 },
	{ fieldname: "show_time_logs", label: "Show Time Logs", default: 0 },
	{ fieldname: "show_hours", label: "Show Hours", default: 1 },
	{ fieldname: "show_shift", label: "Show Shift", default: 1 },
	{ fieldname: "show_general_ot_shift", label: "Show General OT Shift", default: 1 },
]
export const LINK_FILTERS = [
	{ fieldname: "branch", label: "Branch (Unit)", doctype: "Branch" },
	{ fieldname: "employment_type", label: "Employment Type", doctype: "Employment Type" },
	{ fieldname: "department", label: "Department", doctype: "Department" },
	{ fieldname: "employee", label: "Employee", doctype: "Employee" },
	{ fieldname: "shift", label: "Shift", doctype: "Shift Type" },
]
const QUERY_FIELDS = ["from_date", "to_date", "company", "branch", "employment_type", "department", "shift", "employee"]
export const STATUS_SEVERITY = {
	Draft: "danger", "PF Pending": "warn", "PF Approved": "info", Review: "contrast", Submitted: "success", Cancelled: "secondary",
}

export function addDays(isoDate, days) {
	const [year, month, day] = isoDate.split("-").map(Number)
	const date = new Date(Date.UTC(year, month - 1, day + days))
	return date.toISOString().slice(0, 10)
}

// Pay week runs Friday to Thursday; the latest one ending on or before today.
export function lastPayWeekEnd(today = todayIso()) {
	const [year, month, day] = today.split("-").map(Number)
	const daysSinceThursday = (new Date(Date.UTC(year, month - 1, day)).getUTCDay() + 3) % 7
	return addDays(today, -daysSinceThursday)
}

export function defaultReportFilters(today = todayIso()) {
	const toDate = lastPayWeekEnd(today)
	const filters = { from_date: addDays(toDate, -6), to_date: toDate, company: "", select: SUMMARIZED, status: "Active" }
	for (const field of LINK_FILTERS) filters[field.fieldname] = ""
	for (const check of DAY_WISE_CHECKS) filters[check.fieldname] = check.default
	return filters
}

/** Prefill from the route, e.g. "Start another unit" carrying the week over. */
export function reportFiltersFromQuery(query = {}) {
	return Object.fromEntries(QUERY_FIELDS.filter((field) => typeof query[field] === "string" && query[field]).map((field) => [field, query[field]]))
}

/** Filters as the report expects them: no empty values, and Day Wise checks only for Day Wise. */
export function reportRequestFilters(filters) {
	const dayWise = filters.select === DAY_WISE
	const checks = new Set(DAY_WISE_CHECKS.map((check) => check.fieldname))
	return Object.fromEntries(Object.entries(filters).filter(([field, value]) => {
		if (checks.has(field)) return dayWise
		return value !== "" && value !== null && value !== undefined
	}))
}

export function validatePeriod({ fromDate, toDate, company }) {
	if (!fromDate || !toDate) return "From Date and To Date are required."
	if (fromDate > toDate) return "From Date cannot be after To Date."
	if (!company) return "Company is required."
	return ""
}

export const validateReportFilters = (filters) => validatePeriod({ fromDate: filters.from_date, toDate: filters.to_date, company: filters.company })

export function normalizeReportResult({ columns = [], rows = [] } = {}) {
	const normalized = columns.map(normalizeReportColumn)
	return { columns: normalized, rows: normalizeReportRows(rows, columns) }
}

/** Plain text for a report cell; desk HTML line breaks become newlines (render with pre-line). */
export function cellText(value, column) {
	if (typeof value === "string" && /<[a-z/]/i.test(value)) return plainTextFromHtml(value) || "—"
	return stockCellValue(value, column)
}

const NUMERIC_EXPORT_TYPES = new Set(["Currency", "Float", "Int", "Percent"])

export function weeklyReportExportTitle(filters = {}) {
	const parts = ["Weekly Employee Report"]
	if (filters.select) parts.push(filters.select)
	if (filters.from_date && filters.to_date) parts.push(`${filters.from_date} to ${filters.to_date}`)
	return parts.join(" - ")
}

export function buildWeeklyReportExportRows(columns = [], rows = []) {
	const header = columns.map((column) => column.label || column.fieldname || "")
	const body = (rows || []).map((row) =>
		columns.map((column) => {
			const raw = row?.[column.fieldname]
			if (raw === null || raw === undefined || raw === "") return ""
			if (NUMERIC_EXPORT_TYPES.has(column.fieldtype)) {
				const num = Number(raw)
				return Number.isFinite(num) ? num : String(raw)
			}
			if (typeof raw === "string" && /<[a-z/]/i.test(raw)) return plainTextFromHtml(raw)
			return String(raw)
		}),
	)
	return [header, ...body]
}

export function startFormFromFilters(filters) {
	return {
		fromDate: filters.from_date || "",
		toDate: filters.to_date || "",
		company: filters.company || "",
		branch: filters.branch || "",
		employmentType: filters.employment_type || "",
		department: filters.department || "",
		shift: filters.shift || "",
		employee: filters.employee || "",
		employeeStatus: filters.status || "",
	}
}

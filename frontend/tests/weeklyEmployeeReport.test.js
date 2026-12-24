import assert from "node:assert/strict"
import test from "node:test"
import {
	addDays, cellText, defaultReportFilters, normalizeReportResult, reportFiltersFromQuery,
	reportRequestFilters, startFormFromFilters, validatePeriod, validateReportFilters,
} from "../src/departments/hr/payroll/weeklyReport.js"

test("default filters cover the last Friday to Thursday week in the Summarized view for active employees", () => {
	const filters = defaultReportFilters("2026-12-03")
	assert.equal(filters.from_date, "2026-11-27")
	assert.equal(filters.to_date, "2026-12-03")
	assert.equal(defaultReportFilters("2026-12-19").from_date, "2026-12-11")
	assert.equal(defaultReportFilters("2026-12-19").to_date, "2026-12-17")
	assert.equal(defaultReportFilters("2026-12-17").to_date, "2026-12-17")
	assert.equal(defaultReportFilters("2026-12-16").to_date, "2026-12-10")
	assert.equal(filters.select, "Summarized Report")
	assert.equal(filters.status, "Active")
	assert.equal(filters.show_in_out, 1)
	assert.equal(filters.show_time_logs, 0)
	assert.equal(addDays("2026-03-01", -1), "2026-02-28")
})

test("request filters drop empty values and keep Day Wise checks only for Day Wise", () => {
	const filters = { ...defaultReportFilters("2026-12-10"), company: "Essdee", status: "" }
	const summarized = reportRequestFilters(filters)
	assert.deepEqual(summarized, { from_date: "2026-12-04", to_date: "2026-12-10", company: "Essdee", select: "Summarized Report" })
	const dayWise = reportRequestFilters({ ...filters, select: "Day Wise Report" })
	assert.equal(dayWise.show_in_out, 1)
	assert.equal(dayWise.show_time_logs, 0)
})

test("query prefill takes only the week, unit and company fields", () => {
	assert.deepEqual(reportFiltersFromQuery({ from_date: "2026-12-04", company: "Essdee", step: "pf", branch: "" }), { from_date: "2026-12-04", company: "Essdee" })
})

test("period validation needs dates in order and a company", () => {
	assert.equal(validatePeriod({ fromDate: "2026-12-04", toDate: "2026-12-10", company: "Essdee" }), "")
	assert.match(validatePeriod({ fromDate: "2026-12-11", toDate: "2026-12-10", company: "Essdee" }), /cannot be after/)
	assert.match(validatePeriod({ fromDate: "2026-12-04", toDate: "", company: "Essdee" }), /required/)
	assert.match(validateReportFilters({ from_date: "2026-12-04", to_date: "2026-12-10", company: "" }), /Company/)
})

test("report result is normalised and HTML line breaks become plain newlines", () => {
	const { columns, rows } = normalizeReportResult({
		columns: [{ fieldname: "employee", label: "Employee", fieldtype: "Link", options: "Employee" }, { fieldname: "2026-12-04", label: "Thu", fieldtype: "Data" }, { fieldname: "amount", fieldtype: "Float" }],
		rows: [{ employee: "E1", "2026-12-04": "09:00 - 18:00<br>Present - 8 hrs<br>1.5", amount: 6300 }],
	})
	assert.equal(columns[2].label, "amount")
	assert.equal(rows[0].employee, "E1")
	assert.equal(cellText(rows[0]["2026-12-04"], columns[1]), "09:00 - 18:00\nPresent - 8 hrs\n1.5")
	assert.equal(cellText(null, columns[1]), "—")
	assert.equal(cellText(6300, columns[2]), "6,300.000")
})

test("Start form comes from report filters", () => {
	assert.deepEqual(
		startFormFromFilters({ from_date: "a", to_date: "b", company: "Essdee", employment_type: "Shift", status: "Active" }),
		{
			fromDate: "a",
			toDate: "b",
			company: "Essdee",
			branch: "",
			employmentType: "Shift",
			department: "",
			shift: "",
			employee: "",
			employeeStatus: "Active",
		},
	)
	assert.deepEqual(
		startFormFromFilters({
			from_date: "2026-12-04",
			to_date: "2026-12-10",
			company: "Essdee",
			branch: "Unit - 1",
			employment_type: "Piece Rate",
			department: "Cutting",
			shift: "Day Shift",
			employee: "EMP-001",
			status: "Inactive",
		}),
		{
			fromDate: "2026-12-04",
			toDate: "2026-12-10",
			company: "Essdee",
			branch: "Unit - 1",
			employmentType: "Piece Rate",
			department: "Cutting",
			shift: "Day Shift",
			employee: "EMP-001",
			employeeStatus: "Inactive",
		},
	)
})

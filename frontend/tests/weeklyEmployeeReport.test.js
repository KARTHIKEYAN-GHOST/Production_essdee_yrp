import assert from "node:assert/strict"
import test from "node:test"
import { createRowFilter } from "../src/components/reports/inlineFilters.js"
import { cellAlign, cellTypeClass } from "../src/composables/reportColumns.js"
import {
	addDays, buildWeeklyReportExportRows, cellText, defaultReportFilters, normalizeReportResult, reportFiltersFromQuery,
	reportRequestFilters, startFormFromFilters, validatePeriod, validateReportFilters, weeklyReportExportTitle,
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

test("Currency columns (YRP Adv, Piece Amount, PF View figures) normalize, align, format, and inline-filter cleanly", () => {
	const { columns, rows } = normalizeReportResult({
		columns: [
			{ fieldname: "employee", label: "Employee", fieldtype: "Link", options: "Employee" },
			{ fieldname: "employee_name", label: "Employee Name", fieldtype: "Data" },
			{ fieldname: "piece_amount", label: "Piece Amount", fieldtype: "Currency", width: 120 },
			{ fieldname: "gross_salary", label: "Gross Salary", fieldtype: "Currency", width: 100 },
			{ fieldname: "pf", label: "PF", fieldtype: "Currency", width: 100 },
			{ fieldname: "esi", label: "ESI", fieldtype: "Currency", width: 100 },
			{ fieldname: "yrp_advance", label: "YRP Adv", fieldtype: "Currency", width: 100 },
			{ fieldname: "take_home", label: "Take Home", fieldtype: "Currency", width: 100 },
		],
		rows: [
			{ employee: "SD0201845", employee_name: "RUPAN DAS", piece_amount: 2140, gross_salary: 1776, pf: 213, esi: 13, yrp_advance: 300, take_home: 1914 },
			{ employee: "SD0200112", employee_name: "PANDIYAN", piece_amount: 1656, gross_salary: 1221, pf: 147, esi: 9, yrp_advance: 0, take_home: 1500 },
		],
	})
	const byField = Object.fromEntries(columns.map((column) => [column.fieldname, column]))
	for (const field of ["piece_amount", "gross_salary", "pf", "esi", "yrp_advance", "take_home"]) {
		assert.equal(cellAlign(byField[field]), "report-align-right")
		assert.equal(cellTypeClass(byField[field]), "report-cell--num")
	}
	assert.equal(cellText(rows[0].piece_amount, byField.piece_amount), "2,140.000")
	assert.equal(cellText(rows[0].gross_salary, byField.gross_salary), "1,776.000")
	assert.equal(cellText(rows[0].pf, byField.pf), "213.000")
	assert.equal(cellText(rows[0].esi, byField.esi), "13.000")
	assert.equal(cellText(rows[0].yrp_advance, byField.yrp_advance), "300.000")
	assert.equal(cellText(rows[0].take_home, byField.take_home), "1,914.000")
	assert.equal(cellText(rows[1].yrp_advance, byField.yrp_advance), "0.000")

	const rowFilter = createRowFilter(rows, columns, {
		cellValue: (row, column) => row[column.fieldname],
		cellText: (row, column) => cellText(row[column.fieldname], column),
	})
	assert.deepEqual(rowFilter.getMatchingIndices({ "base:yrp_advance": ">0" }), [0])
	assert.deepEqual(rowFilter.getMatchingIndices({ "base:piece_amount": "2000:2500" }), [0])
	assert.deepEqual(rowFilter.getMatchingIndices({ "base:take_home": "<1600" }), [1])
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

test("buildWeeklyReportExportRows builds header + numeric/text rows and strips HTML line breaks", () => {
	const { columns, rows } = normalizeReportResult({
		columns: [
			{ fieldname: "employee", label: "Employee", fieldtype: "Link" },
			{ fieldname: "2026-12-18", label: "18 Fri", fieldtype: "Data" },
			{ fieldname: "piece_amount", label: "Piece Amount", fieldtype: "Currency" },
			{ fieldname: "yrp_advance", label: "YRP Adv", fieldtype: "Currency" },
		],
		rows: [
			{ employee: "SD0201845", "2026-12-18": "1 (₹600)", piece_amount: 2140, yrp_advance: 300 },
			{ employee: "SD0201122", "2026-12-18": "09:00 - 18:00<br>1.0", piece_amount: "", yrp_advance: null },
		],
	})
	assert.deepEqual(buildWeeklyReportExportRows(columns, rows), [
		["Employee", "18 Fri", "Piece Amount", "YRP Adv"],
		["SD0201845", "1 (₹600)", 2140, 300],
		["SD0201122", "09:00 - 18:00\n1.0", "", ""],
	])
	assert.equal(
		weeklyReportExportTitle({ select: "PF View", from_date: "2026-12-18", to_date: "2026-12-24" }),
		"Weekly Employee Report - PF View - 2026-12-18 to 2026-12-24",
	)
})

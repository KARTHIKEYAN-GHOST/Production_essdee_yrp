import assert from "node:assert/strict"
import test from "node:test"
import {
	PAGE_SIZE,
	SORT_OPTIONS,
	STATUS_TABS,
	buildListQuery,
	classifyBulkSelection,
	listFingerprint,
	mergeAppendedRows,
	payrollStatusTone,
} from "../src/departments/hr/payroll/payrollList.js"

test("payrollList exports standard page size, status tabs and sort options", () => {
	assert.equal(PAGE_SIZE, 50)
	assert.deepEqual(STATUS_TABS, ["All", "Draft", "PF Pending", "PF Approved", "Review", "Submitted", "Cancelled"])
	assert.deepEqual(
		SORT_OPTIONS.map((option) => option.value),
		["modified", "from_date", "creation", "total_net", "name"],
	)
	assert.equal(payrollStatusTone("Submitted"), "success")
	assert.equal(payrollStatusTone("Cancelled"), "danger")
	assert.equal(payrollStatusTone("PF Pending"), "warning")
})

test("buildListQuery builds defaults and omits empty optional filters", () => {
	assert.deepEqual(buildListQuery(), {
		start: 0,
		page_length: 50,
		order_by: "modified desc",
		include_counts: 1,
	})
	assert.deepEqual(buildListQuery({ status: "All", search: "   ", branch: "" }), {
		start: 0,
		page_length: 50,
		order_by: "modified desc",
		include_counts: 1,
	})
})

test("buildListQuery maps filters, period range, sort order and pagination options", () => {
	const query = buildListQuery(
		{
			search: "  SD-PP-2026 ",
			status: "PF Pending",
			company: "Essdee",
			branch: "Unit - 1",
			employmentType: "Shift",
			period: ["2026-06-01", "2026-06-30"],
			sortField: "from_date",
			sortOrder: 1,
		},
		{ start: 50, pageLength: 50, includeCounts: false },
	)
	assert.deepEqual(query, {
		start: 50,
		page_length: 50,
		order_by: "from_date asc",
		include_counts: 0,
		search: "SD-PP-2026",
		status: "PF Pending",
		company: "Essdee",
		branch: "Unit - 1",
		employment_type: "Shift",
		from_date: "2026-06-01",
		to_date: "2026-06-30",
	})
})

test("buildListQuery clamps start and pageLength and supports string sort direction", () => {
	const query = buildListQuery(
		{ sortField: "total_net", sortOrder: "asc" },
		{ start: -10, pageLength: 500, includeCounts: true },
	)
	assert.equal(query.start, 0)
	assert.equal(query.page_length, 200)
	assert.equal(query.order_by, "total_net asc")
})

test("mergeAppendedRows preserves order and dedupes by name", () => {
	const existing = [{ name: "SD-PP-1", status: "Draft" }, { name: "SD-PP-2", status: "Review" }]
	const incoming = [
		{ name: "SD-PP-2", status: "Submitted" },
		{ name: "SD-PP-3", status: "Draft" },
		{ name: "SD-PP-3", status: "Draft" },
		{ name: "SD-PP-4", status: "Submitted" },
	]
	assert.deepEqual(
		mergeAppendedRows(existing, incoming).map((row) => [row.name, row.status]),
		[
			["SD-PP-1", "Draft"],
			["SD-PP-2", "Review"],
			["SD-PP-3", "Draft"],
			["SD-PP-4", "Submitted"],
		],
	)
})

test("listFingerprint is stable for equivalent queries and changes when filters or sort change", () => {
	const base = listFingerprint({ search: "", status: "All", sortField: "modified", sortOrder: -1 })
	const same = listFingerprint({ search: "  ", status: "", sortField: "modified", sortOrder: "desc" })
	assert.equal(base, same)
	assert.notEqual(base, listFingerprint({ status: "Draft" }))
	assert.notEqual(base, listFingerprint({ branch: "Unit - 1" }))
	assert.notEqual(base, listFingerprint({ period: ["2026-06-01", "2026-06-07"] }))
	assert.notEqual(base, listFingerprint({ sortField: "from_date", sortOrder: 1 }))
})

test("classifyBulkSelection splits submitted and non-submitted selected rows and respects canCancel", () => {
	const rows = [
		{ name: "SD-PP-1", docstatus: 0, status: "Draft" },
		{ name: "SD-PP-2", docstatus: 1, status: "Submitted" },
		{ name: "SD-PP-3", docstatus: 2, status: "Cancelled" },
		{ name: "SD-PP-4", docstatus: 0, status: "PF Pending" },
		{ name: "SD-PP-5", status: "Submitted" },
	]
	const full = classifyBulkSelection(rows, new Set(["SD-PP-1", "SD-PP-2", "SD-PP-3", "SD-PP-5", "SD-PP-MISSING"]))
	assert.deepEqual(
		full.selectedRows.map((row) => row.name),
		["SD-PP-1", "SD-PP-2", "SD-PP-3", "SD-PP-5"],
	)
	assert.deepEqual(full.cancellableIds, ["SD-PP-2", "SD-PP-5"])
	assert.deepEqual(full.deletableIds, ["SD-PP-1", "SD-PP-3"])

	const withoutCancel = classifyBulkSelection(rows, ["SD-PP-1", "SD-PP-2", "SD-PP-4"], { canCancel: false })
	assert.deepEqual(withoutCancel.cancellableIds, [])
	assert.deepEqual(withoutCancel.deletableIds, ["SD-PP-1", "SD-PP-4"])

	const withoutManager = classifyBulkSelection(rows, ["SD-PP-1", "SD-PP-2", "SD-PP-4"], {
		canCancel: false,
		canDelete: false,
	})
	assert.deepEqual(withoutManager.cancellableIds, [])
	assert.deepEqual(withoutManager.deletableIds, [])
})

test("PayrollProcessesListPage quick filters include only Branch (Unit), not Employment Type or Period", async () => {
	const { readFileSync } = await import("node:fs")
	const source = readFileSync(new URL("../src/departments/hr/payroll/PayrollProcessesListPage.vue", import.meta.url), "utf8")
	assert.match(source, /id="payroll-filter-branch"|for="payroll-filter-branch"/)
	assert.doesNotMatch(source, /payroll-filter-employment-type/)
	assert.doesNotMatch(source, /payroll-filter-period/)
	assert.doesNotMatch(source, /DateRangeFilter/)
})

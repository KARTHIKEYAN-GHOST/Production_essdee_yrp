import assert from "node:assert/strict"
import test from "node:test"
import {
	BULK_CANCEL_BATCH_SIZE,
	BULK_DELETE_BATCH_SIZE,
	PAGE_SIZE,
	SORT_OPTIONS,
	STATUS_TABS,
	buildBulkActionToast,
	buildListQuery,
	chunkIds,
	classifyBulkSelection,
	listFingerprint,
	mergeAppendedRows,
	payrollStatusTone,
	runBulkProcessBatches,
	selectionAfterBulkAction,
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

test("runBulkProcessBatches splits cancel and delete into sequential batches and aggregates results", async () => {
	assert.equal(BULK_CANCEL_BATCH_SIZE, 5)
	assert.equal(BULK_DELETE_BATCH_SIZE, 20)
	assert.deepEqual(chunkIds(["P1", "P2", "P1", "", "P3", "P4", "P5"], 2), [
		["P1", "P2"],
		["P3", "P4"],
		["P5"],
	])

	const ids = Array.from({ length: 12 }, (_, index) => `SD-PP-${index + 1}`)
	const calls = []
	const outcome = await runBulkProcessBatches({
		action: "cancel",
		ids,
		runBatch: async (chunk) => {
			calls.push(chunk)
			if (calls.length === 2) {
				return {
					cancelled: chunk.slice(0, 4),
					skipped: [{ name: chunk[4], reason: "Linked with payment" }],
				}
			}
			return { cancelled: chunk, skipped: [] }
		},
	})
	assert.deepEqual(calls.map((chunk) => chunk.length), [5, 5, 2])
	assert.equal(outcome.completed.length, 11)
	assert.deepEqual(outcome.skipped, [{ name: "SD-PP-10", reason: "Linked with payment" }])
	assert.equal(outcome.hadRequestError, false)
})

test("runBulkProcessBatches catches mid-way batch errors and marks remaining IDs as skipped", async () => {
	const ids = Array.from({ length: 12 }, (_, index) => `SD-PP-${index + 1}`)
	const calls = []
	const partial = await runBulkProcessBatches({
		action: "cancel",
		ids,
		runBatch: async (chunk) => {
			calls.push(chunk)
			if (calls.length === 2) throw new Error("HR connection timed out")
			return { cancelled: chunk, skipped: [] }
		},
	})
	assert.equal(calls.length, 2, "stops issuing further batches after a request failure")
	assert.deepEqual(partial.completed, ["SD-PP-1", "SD-PP-2", "SD-PP-3", "SD-PP-4", "SD-PP-5"])
	assert.equal(partial.hadRequestError, true)
	assert.equal(partial.requestError, "HR connection timed out")
	assert.deepEqual(
		partial.skipped,
		ids.slice(5).map((name) => ({ name, reason: "HR connection timed out" })),
	)

	const totalFailure = await runBulkProcessBatches({
		action: "delete",
		ids: ["SD-PP-1", "SD-PP-2"],
		runBatch: async () => {
			throw new Error("Network failure")
		},
	})
	assert.deepEqual(totalFailure.completed, [])
	assert.equal(totalFailure.hadRequestError, true)
	assert.deepEqual(totalFailure.skipped, [
		{ name: "SD-PP-1", reason: "Network failure" },
		{ name: "SD-PP-2", reason: "Network failure" },
	])
})

test("selectionAfterBulkAction keeps only skipped rows still visible and never keeps completed rows", () => {
	const rows = [
		{ name: "SD-PP-1", status: "Cancelled" },
		{ name: "SD-PP-2", status: "Submitted" },
		{ name: "SD-PP-3", status: "Submitted" },
	]
	assert.equal(
		selectionAfterBulkAction(rows, { completed: ["SD-PP-1"], skipped: [] }).size,
		0,
		"clears selection when nothing was skipped",
	)
	assert.deepEqual(
		[
			...selectionAfterBulkAction(rows, {
				completed: ["SD-PP-1"],
				skipped: [
					{ name: "SD-PP-1", reason: "duplicate" },
					{ name: "SD-PP-2", reason: "Timed out" },
					{ name: "SD-PP-404", reason: "Not found" },
				],
			}),
		],
		["SD-PP-2"],
	)
})

test("buildBulkActionToast produces success, partial warn, all-skipped warn, and request-error toasts", () => {
	assert.deepEqual(
		buildBulkActionToast("cancel", { completed: ["SD-PP-1", "SD-PP-2"], skipped: [] }),
		{ severity: "success", summary: "Cancelled 2 payroll processes", life: 4000 },
	)
	const partialToast = buildBulkActionToast("delete", {
		completed: ["SD-PP-1"],
		skipped: [
			{ name: "SD-PP-2", reason: "Submitted process cannot be deleted" },
			{ name: "SD-PP-3", reason: "Not found" },
			{ name: "SD-PP-4", reason: "Linked" },
			{ name: "SD-PP-5", reason: "Timed out" },
		],
		hadRequestError: true,
		requestError: "Timed out",
	})
	assert.equal(partialToast.severity, "warn")
	assert.equal(partialToast.summary, "Deleted 1 · 4 skipped")
	assert.match(partialToast.detail, /\+1 more$/)

	const allSkippedToast = buildBulkActionToast("delete", {
		completed: [],
		skipped: [{ name: "SD-PP-2", reason: "Submitted process cannot be deleted" }],
		hadRequestError: false,
	})
	assert.equal(allSkippedToast.severity, "warn")
	assert.equal(allSkippedToast.summary, "No payroll processes were deleted")

	const errorToast = buildBulkActionToast("cancel", {
		completed: [],
		skipped: [{ name: "SD-PP-2", reason: "HR connection timed out" }],
		hadRequestError: true,
		requestError: "HR connection timed out",
	})
	assert.equal(errorToast.severity, "error")
	assert.equal(errorToast.summary, "Unable to cancel payroll processes")
	assert.equal(errorToast.detail, "HR connection timed out")
})

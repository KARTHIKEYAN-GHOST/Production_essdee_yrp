import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import {
	cancelPayrollProcesses, createPayrollProcess, deletePayrollProcesses, findExistingProcess, getEmployeeProfiles, getPayrollProcess,
	getSalarySlipCount, listPayrollProcesses, listRecentProcesses, processDeskUrl, rejectPf, runProcessAction, runWeeklyEmployeeReport,
	salarySlipsDeskUrl, savePayrollRows, searchPayrollLink, submitPayrollProcess,
} from "../src/departments/hr/payroll/payrollApi.js"
import { canOpenList, getListDoctype } from "../src/router/listPermission.js"

const PROXY = "/api/method/essdee_yrp.hr.payroll"

async function withFetch(respond, run) {
	const previousWindow = globalThis.window, previousFetch = globalThis.fetch
	globalThis.window = { csrf_token: "token", location: {} }
	const requests = []
	globalThis.fetch = async (url, options) => {
		const body = options.body ? JSON.parse(options.body) : null
		requests.push({ url, method: options.method, body })
		const result = respond({ url, method: options.method, body }, requests.length)
		const status = result?.status || 200
		return { ok: status < 400, status, json: async () => result?.payload || {} }
	}
	try { await run(requests) } finally { globalThis.window = previousWindow; globalThis.fetch = previousFetch }
}

test("runWeeklyEmployeeReport goes through the proxy and returns columns and rows", async () => {
	await withFetch(() => ({ payload: { message: { columns: [{ fieldname: "employee" }], rows: [{ employee: "E1" }] } } }), async (requests) => {
		const filters = { from_date: "2026-12-04", to_date: "2026-12-10", company: "Essdee", select: "Summarized Report" }
		assert.deepEqual(await runWeeklyEmployeeReport(filters), { columns: [{ fieldname: "employee" }], rows: [{ employee: "E1" }] })
		assert.equal(requests[0].url, `${PROXY}.get_weekly_report`)
		assert.deepEqual(requests[0].body, { filters })
	})
})

test("findExistingProcess asks the proxy, which applies the unit and employment type rule on the server", async () => {
	await withFetch((_, count) => ({ payload: { message: count === 1 ? { name: "SD-PP-U1" } : null } }), async (requests) => {
		assert.equal((await findExistingProcess({ company: "Essdee", branch: "Unit - 1", employmentType: "Shift", fromDate: "2026-12-04", toDate: "2026-12-10" })).name, "SD-PP-U1")
		assert.equal(requests[0].url, `${PROXY}.find_existing_process`)
		assert.deepEqual(requests[0].body, { company: "Essdee", branch: "Unit - 1", employment_type: "Shift", from_date: "2026-12-04", to_date: "2026-12-10" })
		assert.equal(await findExistingProcess({ company: "Essdee", fromDate: "a", toDate: "b" }), null)
		assert.equal(requests[1].body.branch, null, "all units sends no branch")
		assert.equal(requests[1].body.employment_type, null, "all employment types sends no employment_type")
		assert.equal("employees" in requests[1].body, false, "omits employees when not provided")
		await findExistingProcess({ company: "Essdee", branch: "Unit - 1", fromDate: "a", toDate: "b", employees: ["EMP-1", "EMP-2"] })
		assert.deepEqual(requests[2].body.employees, ["EMP-1", "EMP-2"])
		await findExistingProcess({ company: "Essdee", fromDate: "a", toDate: "b", employees: [] })
		assert.equal("employees" in requests[3].body, false, "omits employees when empty")
	})
})

test("createPayrollProcess sends report filters and returns the new name", async () => {
	await withFetch(() => ({ payload: { message: "SD-PP-2026-00019" } }), async (requests) => {
		assert.equal(
			await createPayrollProcess({
				company: "Essdee", branch: "", employmentType: "Piece Rate",
				department: "Cutting", shift: "Day Shift", employee: "EMP-01",
				fromDate: "f", toDate: "t", employeeStatus: "Active",
			}),
			"SD-PP-2026-00019",
		)
		assert.equal(requests[0].url, `${PROXY}.create_process`)
		assert.deepEqual(requests[0].body, {
			filters: {
				from_date: "f", to_date: "t", company: "Essdee", branch: null,
				employment_type: "Piece Rate", department: "Cutting", shift: "Day Shift", employee: "EMP-01",
				status: "Active",
			},
		})
	})
})

test("recent processes, the process doc and the slip count read through the proxy", async () => {
	const answers = { get_recent_processes: [{ name: "P" }], get_process: { name: "P", employees: [] }, get_salary_slip_count: 3 }
	await withFetch(({ url }) => ({ payload: { message: answers[url.split(".").at(-1)] } }), async (requests) => {
		assert.deepEqual(await listRecentProcesses(), [{ name: "P" }])
		assert.deepEqual(await getPayrollProcess("P"), { name: "P", employees: [] })
		assert.equal(await getSalarySlipCount("P"), 3)
		assert.deepEqual(requests.map((request) => [request.url, request.body]), [
			[`${PROXY}.get_recent_processes`, { limit: 10 }],
			[`${PROXY}.get_process`, { name: "P" }],
			[`${PROXY}.get_salary_slip_count`, { name: "P" }],
		])
	})
})

test("savePayrollRows sends modified and every row", async () => {
	await withFetch(() => ({ payload: { message: { name: "P", modified: "m2" } } }), async (requests) => {
		const employees = [{ name: "r1", shift_count: 6 }]
		assert.deepEqual(await savePayrollRows({ name: "P", modified: "m1", employees, status: "Draft" }), { name: "P", modified: "m2" })
		assert.equal(requests[0].url, `${PROXY}.save_process_rows`)
		assert.deepEqual(requests[0].body, { name: "P", modified: "m1", employees })
	})
})

test("savePayrollRows preserves yrp_advance on row saves without mutating the caller row", async () => {
	await withFetch(() => ({ payload: { message: { name: "P", modified: "m2" } } }), async (requests) => {
		const row = { name: "r1", shift_count: 6, advance: 200, yrp_advance: 500 }
		await savePayrollRows({ name: "P", modified: "m1", employees: [row] })
		assert.equal(requests[0].url, `${PROXY}.save_process_rows`)
		assert.deepEqual(requests[0].body.employees, [{ name: "r1", shift_count: 6, advance: 200, yrp_advance: 500 }])
		assert.notEqual(requests[0].body.employees[0], row, "sends a shallow copy so caller row is not shared")
		assert.equal(row.yrp_advance, 500, "caller row is not mutated")
	})
})

test("a stale save keeps the HR site's TimestampMismatchError type for the reload bar", async () => {
	const payload = { exc_type: "TimestampMismatchError", _server_messages: JSON.stringify([JSON.stringify({ message: "Document has been modified after you have opened it" })]) }
	await withFetch(() => ({ status: 417, payload }), async () => {
		await assert.rejects(savePayrollRows({ name: "P", modified: "m1", employees: [] }), (error) => error.exc_type === "TimestampMismatchError")
	})
})

test("process actions go through the proxy and reject unknown methods", async () => {
	await withFetch(() => ({ payload: {} }), async (requests) => {
		await runProcessAction("P", "approve_pf")
		await rejectPf("P", "Wrong shifts")
		assert.equal(requests[0].url, `${PROXY}.run_process_action`)
		assert.deepEqual(requests[0].body, { name: "P", method: "approve_pf", args: {} })
		assert.deepEqual(requests[1].body.args, { reason: "Wrong shifts" })
		await assert.rejects(runProcessAction("P", "submit"))
		assert.throws(() => rejectPf("P", "  "))
		assert.equal(requests.length, 2)
	})
})

test("submitPayrollProcess sets the options and submits in one request", async () => {
	await withFetch(() => ({ payload: { message: null } }), async (requests) => {
		await submitPayrollProcess("P", { slipsAsDraft: true, skipIssues: true })
		assert.equal(requests.length, 1)
		assert.deepEqual(requests[0].body, { name: "P", method: "submit_with_options", args: { slips_as_draft: 1, skip_issue_rows: 1 } })
	})
})

test("getEmployeeProfiles falls back to basic fields, then an empty Map", async () => {
	await withFetch((_, count) => count === 1 ? { status: 417, payload: { exc_type: "DataError" } } : { payload: { message: [{ name: "E1", employee_name: "A" }] } }, async (requests) => {
		const profiles = await getEmployeeProfiles(["E1", "E1"])
		assert.equal(profiles.get("E1").employee_name, "A")
		assert.equal(requests[0].url, `${PROXY}.get_employee_profiles`)
		assert.deepEqual(requests[0].body.employees, ["E1"])
		assert.ok(requests[0].body.fields.includes("sd_uan"))
		assert.ok(!requests[1].body.fields.includes("sd_uan"))
	})
	await withFetch(() => ({ status: 500, payload: {} }), async () => {
		assert.equal((await getEmployeeProfiles(["E1"])).size, 0)
	})
})

test("searchPayrollLink lists the HR site's values for report filters", async () => {
	await withFetch(() => ({ payload: { message: [{ name: "Unit - 1", label: "Unit - 1" }] } }), async (requests) => {
		assert.deepEqual(await searchPayrollLink("Branch", "unit"), [{ name: "Unit - 1", label: "Unit - 1" }])
		assert.equal(requests[0].url, `${PROXY}.search_link`)
		assert.deepEqual(requests[0].body, { doctype: "Branch", txt: "unit", filters: {}, page_length: 20 })
	})
})

test("weekly report filters search the HR site and never offer local quick create", () => {
	const page = readFileSync(new URL("../src/departments/hr/payroll/WeeklyEmployeeReportPage.vue", import.meta.url), "utf8")
	const linkFields = page.match(/<LinkField [^>]+>/g)
	assert.equal(linkFields.length, 2)
	for (const field of linkFields) {
		assert.match(field, /:search-handler="hrSearch\(/)
		assert.match(field, /:allow-create="false"/)
	}
	assert.ok(!page.includes("getList("), "companies come from the HR site too")
})

test("desk urls open on the HR site and encode the process name", () => {
	assert.equal(processDeskUrl("SD-PP 1", "https://hr.example.com"), "https://hr.example.com/app/sd-payroll-process/SD-PP%201")
	assert.equal(salarySlipsDeskUrl("SD-PP-1", "https://hr.example.com"), "https://hr.example.com/app/sd-salary-slip?payroll_process=SD-PP-1")
	assert.equal(processDeskUrl("SD-PP-1"), "/app/sd-payroll-process/SD-PP-1")
})

test("listPayrollProcesses reads paginated processes and status counts through the proxy", async () => {
	const payload = { rows: [{ name: "SD-PP-1" }], total: 120, status_counts: { __all__: 120, Draft: 40 }, has_more: true }
	await withFetch(() => ({ payload: { message: payload } }), async (requests) => {
		const params = { start: 0, page_length: 50, status: "Draft", order_by: "modified desc", include_counts: 1 }
		assert.deepEqual(await listPayrollProcesses(params), payload)
		assert.equal(requests[0].url, `${PROXY}.list_processes`)
		assert.deepEqual(requests[0].body, params)
	})
})

test("deletePayrollProcesses and cancelPayrollProcesses post selected names through the proxy", async () => {
	await withFetch(
		({ url }) => ({
			payload: {
				message: url.endsWith("delete_processes")
					? { deleted: ["SD-PP-1"], skipped: [] }
					: { cancelled: ["SD-PP-2"], skipped: [] },
			},
		}),
		async (requests) => {
			assert.deepEqual(await deletePayrollProcesses(["SD-PP-1"]), { deleted: ["SD-PP-1"], skipped: [] })
			assert.deepEqual(await cancelPayrollProcesses(["SD-PP-2"]), { cancelled: ["SD-PP-2"], skipped: [] })
			assert.equal(requests[0].url, `${PROXY}.delete_processes`)
			assert.equal(requests[0].method, "POST")
			assert.deepEqual(requests[0].body, { names: ["SD-PP-1"] })
			assert.equal(requests[1].url, `${PROXY}.cancel_processes`)
			assert.equal(requests[1].method, "POST")
			assert.deepEqual(requests[1].body, { names: ["SD-PP-2"] })
		},
	)
})

test("the payroll routes are gated by the HR capability, not by a local DocType", () => {
	const boot = { user: { can_read: [] } }
	for (const path of ["/hr/payroll-process", "/hr/payroll-process/list", "/hr/payroll-process/SD-PP-1"]) {
		assert.equal(getListDoctype(path), null)
		assert.equal(canOpenList(path, boot), true)
	}
})

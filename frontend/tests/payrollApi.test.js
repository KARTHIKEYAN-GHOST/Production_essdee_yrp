import assert from "node:assert/strict"
import test from "node:test"
import {
	createPayrollProcess, findExistingProcess, getEmployeeProfiles, processDeskUrl, rejectPf,
	runProcessAction, runWeeklyEmployeeReport, salarySlipsDeskUrl, savePayrollRows, submitPayrollProcess,
} from "../src/departments/hr/payroll/payrollApi.js"

const PROCESS = "essdee_attendance.essdee_attendance.doctype.sd_payroll_process.sd_payroll_process"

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

test("runWeeklyEmployeeReport posts the report run and normalises columns and result", async () => {
	await withFetch(() => ({ payload: { message: { columns: [{ fieldname: "employee" }], result: [{ employee: "E1" }] } } }), async (requests) => {
		const filters = { from_date: "2026-12-04", to_date: "2026-12-10", company: "Essdee", select: "Summarized Report" }
		assert.deepEqual(await runWeeklyEmployeeReport(filters), { columns: [{ fieldname: "employee" }], rows: [{ employee: "E1" }] })
		assert.equal(requests[0].url, "/api/method/frappe.desk.query_report.run")
		assert.deepEqual(requests[0].body, { report_name: "Weekly Employee Report", filters, ignore_prepared_report: true })
	})
})

test("findExistingProcess finds overlapping processes of the same unit or all units", async () => {
	const data = [{ name: "SD-PP-U2", branch: "Unit - 2" }, { name: "SD-PP-U1", branch: "Unit - 1" }]
	await withFetch(() => ({ payload: { data } }), async (requests) => {
		assert.equal((await findExistingProcess({ company: "Essdee", branch: "Unit - 1", fromDate: "2026-12-04", toDate: "2026-12-10" })).name, "SD-PP-U1")
		const filters = JSON.parse(new URL(requests[0].url, "http://x").searchParams.get("filters"))
		assert.deepEqual(filters.slice(1), [["from_date", "<=", "2026-12-10"], ["to_date", ">=", "2026-12-04"], ["docstatus", "<", 2]])
		assert.equal((await findExistingProcess({ company: "Essdee", fromDate: "a", toDate: "b" })).name, "SD-PP-U2", "all units clashes with any unit")
		assert.equal(await findExistingProcess({ company: "Essdee", branch: "Unit - 3", fromDate: "a", toDate: "b" }), null)
	})
	await withFetch(() => ({ payload: { data: [{ name: "SD-PP-ALL", branch: null }] } }), async () => {
		assert.equal((await findExistingProcess({ company: "Essdee", branch: "Unit - 3", fromDate: "a", toDate: "b" })).name, "SD-PP-ALL")
	})
})

test("createPayrollProcess sends report filters and returns the new name", async () => {
	await withFetch(() => ({ payload: { message: "SD-PP-2026-00019" } }), async (requests) => {
		assert.equal(await createPayrollProcess({ company: "Essdee", branch: "", fromDate: "f", toDate: "t" }), "SD-PP-2026-00019")
		assert.equal(requests[0].url, `/api/method/${PROCESS}.create_from_report`)
		assert.deepEqual(requests[0].body, { filters: { from_date: "f", to_date: "t", company: "Essdee", branch: null, status: "" } })
	})
})

test("createPayrollProcess sends the employment status so Active means only Active employees", async () => {
	await withFetch(() => ({ payload: { message: "SD-PP-2026-00020" } }), async (requests) => {
		await createPayrollProcess({ company: "Essdee", branch: "", fromDate: "f", toDate: "t", employeeStatus: "Active" })
		assert.equal(requests[0].body.filters.status, "Active")
	})
})

test("savePayrollRows PUTs modified and every row", async () => {
	await withFetch(() => ({ payload: { data: { name: "P", modified: "m2" } } }), async (requests) => {
		const employees = [{ name: "r1", shift_count: 6 }]
		assert.deepEqual(await savePayrollRows({ name: "P", modified: "m1", employees, status: "Draft" }), { name: "P", modified: "m2" })
		assert.equal(requests[0].url, "/api/resource/SD%20Payroll%20Process/P")
		assert.equal(requests[0].method, "PUT")
		assert.deepEqual(requests[0].body, { modified: "m1", employees })
	})
})

test("process actions go through run_doc_method and reject unknown methods", async () => {
	await withFetch(() => ({ payload: {} }), async (requests) => {
		await runProcessAction("P", "approve_pf")
		await rejectPf("P", "Wrong shifts")
		assert.equal(requests[0].url, "/api/method/frappe.handler.run_doc_method")
		assert.deepEqual(requests[0].body, { dt: "SD Payroll Process", dn: "P", method: "approve_pf", args: {} })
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
		assert.deepEqual(requests[0].body, { dt: "SD Payroll Process", dn: "P", method: "submit_with_options", args: { slips_as_draft: 1, skip_issue_rows: 1 } })
	})
})

test("getEmployeeProfiles falls back to basic fields, then an empty Map", async () => {
	await withFetch((_, count) => count === 1 ? { status: 403, payload: { exc_type: "DataError" } } : { payload: { data: [{ name: "E1", employee_name: "A" }] } }, async (requests) => {
		const profiles = await getEmployeeProfiles(["E1", "E1"])
		assert.equal(profiles.get("E1").employee_name, "A")
		assert.ok(new URL(requests[0].url, "http://x").searchParams.get("fields").includes("sd_uan"))
		assert.ok(!new URL(requests[1].url, "http://x").searchParams.get("fields").includes("sd_uan"))
	})
	await withFetch(() => ({ status: 500, payload: {} }), async () => {
		assert.equal((await getEmployeeProfiles(["E1"])).size, 0)
	})
})

test("desk urls encode the process name", () => {
	assert.equal(processDeskUrl("SD-PP 1"), "/app/sd-payroll-process/SD-PP%201")
	assert.equal(salarySlipsDeskUrl("SD-PP-1"), "/app/sd-salary-slip?payroll_process=SD-PP-1")
})

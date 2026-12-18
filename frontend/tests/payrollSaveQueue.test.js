import assert from "node:assert/strict"
import test from "node:test"
import { effectScope } from "vue"

const realtime = await import("../src/api/realtime.js")
const { usePayrollProcess } = await import("../src/departments/hr/payroll/usePayrollProcess.js")
// No real socket.io connection in tests.
realtime.setSocketClientLoader(async () => ({ io: () => ({ connected: false, active: false, io: { on() {}, reconnectionAttempts() {}, reconnectionDelayMax() {} }, on() {}, off() {}, connect() {}, emit() {} }) }))

const tick = () => new Promise((resolve) => setTimeout(resolve, 0))

test("an edit typed while a save runs is saved too, so flush does not report unsaved edits", async () => {
	const doc = { name: "P", modified: "m0", status: "Draft", docstatus: 0, employees: [{ name: "r1", employee: "E1", canteen_amount: 0, hostel_amount: 0 }] }
	const puts = []
	let releaseFirst
	globalThis.window = { csrf_token: "t", location: {}, frappe: { boot: { user: { name: "Administrator", roles: [] } } } }
	globalThis.fetch = async (url, options = {}) => {
		const ok = (body) => ({ ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => body, text: async () => JSON.stringify(body) })
		if (String(url).endsWith(".save_process_rows")) {
			const body = JSON.parse(options.body)
			puts.push(body.employees[0])
			if (puts.length === 1) await new Promise((resolve) => { releaseFirst = resolve })
			return ok({ message: { ...doc, modified: `m${puts.length}`, employees: body.employees } })
		}
		if (String(url).endsWith(".get_process")) return ok({ message: doc })
		return ok({ message: [] })
	}
	const scope = effectScope()
	const p = scope.run(() => usePayrollProcess("P"))
	await p.load()
	p.edit("r1", { canteen_amount: 100 })
	const first = p.flush()
	await tick()
	p.edit("r1", { hostel_amount: 50 })
	const second = p.flush()
	releaseFirst()
	assert.equal(await first, true)
	assert.equal(await second, true)
	assert.equal(puts.length, 2)
	assert.equal(puts[1].hostel_amount, 50)
	assert.equal(p.isDirty.value, false)
	scope.stop()
})

test("a reload that brings new employees loads their profiles, so Min wages and the PF lock are right", async () => {
	let employees = [{ name: "r1", employee: "E1" }]
	const profileRequests = []
	globalThis.fetch = async (url) => {
		const ok = (body) => ({ ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => body, text: async () => JSON.stringify(body) })
		const text = String(url)
		if (text.endsWith(".get_employee_profiles")) {
			profileRequests.push(text)
			return ok({ message: employees.map((row) => ({ name: row.employee, sd_uan: row.employee === "E1" ? "1" : "", sd_esic: "2", sd_minimum_wages: 500 })) })
		}
		if (text.endsWith(".get_process")) return ok({ message: { name: "P", modified: "m", status: "Draft", docstatus: 0, employees } })
		return ok({ message: null })
	}
	const scope = effectScope()
	const p = scope.run(() => usePayrollProcess("P"))
	await p.load()
	await tick()
	assert.ok(p.profiles.value.has("E1"))
	employees = [{ name: "r1", employee: "E1" }, { name: "r2", employee: "E2" }]
	await p.action("refetch", async () => {})
	assert.equal(p.profiles.value.get("E2")?.sd_minimum_wages, 500)
	assert.equal(p.profiles.value.get("E2")?.sd_uan, "")
	const requests = profileRequests.length
	await p.reload()
	assert.equal(profileRequests.length, requests, "same employees: no new profile request")
	scope.stop()
})

test("opening another process drops the old one at once instead of showing it while loading", async () => {
	const { ref } = await import("vue")
	let release
	globalThis.fetch = async (url, options = {}) => {
		const ok = (body) => ({ ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => body, text: async () => JSON.stringify(body) })
		const text = String(url)
		if (text.endsWith(".get_employee_profiles")) return ok({ message: [{ name: "E1", sd_uan: "1", sd_esic: "2" }] })
		if (text.endsWith(".get_process") && JSON.parse(options.body).name === "B") {
			await new Promise((resolve) => { release = resolve })
			return ok({ message: { name: "B", modified: "m", status: "Draft", docstatus: 0, employees: [] } })
		}
		if (text.endsWith(".get_process")) return ok({ message: { name: "A", modified: "m", status: "Draft", docstatus: 0, employees: [{ name: "r1", employee: "E1" }] } })
		return ok({ message: null })
	}
	const id = ref("A")
	const scope = effectScope()
	const p = scope.run(() => usePayrollProcess(id))
	await p.load()
	await tick()
	assert.equal(p.doc.value.name, "A")
	p.edit("r1", { canteen_amount: 10 })
	id.value = "B"
	await tick()
	assert.equal(p.doc.value, null)
	assert.equal(p.profiles.value.size, 0)
	assert.equal(p.localEdits.value.size, 0)
	release()
	await tick(); await tick()
	assert.equal(p.doc.value?.name, "B")
	scope.stop()
})

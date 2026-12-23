import assert from "node:assert/strict"
import test from "node:test"

import { createPlanningDashboardStore } from "../src/departments/planning/dashboard/dashboardStore.js"

test("loadDashboard caches data across visits and only refetches on force refresh or reset", async () => {
	let dashboardCalls = 0
	const store = createPlanningDashboardStore({
		fetchDashboard: async () => {
			dashboardCalls += 1
			return { as_of: `2026-12-23#${dashboardCalls}`, ppos: {}, lots: [] }
		},
		fetchProcessStatus: async () => ({ processes: [], lots: {} }),
	})

	const first = await store.loadDashboard()
	const second = await store.loadDashboard()
	assert.equal(dashboardCalls, 1)
	assert.deepEqual(second, first)
	assert.equal(store.state.dashboard.as_of, "2026-12-23#1")

	const refreshed = await store.loadDashboard({ force: true })
	assert.equal(dashboardCalls, 2)
	assert.equal(refreshed.as_of, "2026-12-23#2")

	store.reset()
	await store.loadDashboard()
	assert.equal(dashboardCalls, 3)
})

test("loadDashboard deduplicates concurrent in-flight requests", async () => {
	let dashboardCalls = 0
	let release
	const pending = new Promise((resolve) => {
		release = resolve
	})
	const store = createPlanningDashboardStore({
		fetchDashboard: async () => {
			dashboardCalls += 1
			await pending
			return { as_of: "2026-12-23", ppos: {}, lots: [] }
		},
	})

	const p1 = store.loadDashboard()
	const p2 = store.loadDashboard()
	release()
	const [r1, r2] = await Promise.all([p1, p2])
	assert.equal(dashboardCalls, 1)
	assert.deepEqual(r1, r2)
})

test("loadProcessStatus reuses cached dashboard payload without refetching it", async () => {
	let dashboardCalls = 0
	let statusCalls = 0
	const store = createPlanningDashboardStore({
		fetchDashboard: async () => {
			dashboardCalls += 1
			return { as_of: "2026-12-23", ppos: {}, lots: [] }
		},
		fetchProcessStatus: async () => {
			statusCalls += 1
			return { processes: [{ name: "Knitting", kind: "fabric" }], lots: {} }
		},
	})

	await store.loadDashboard()
	await store.loadProcessStatus()
	await store.loadProcessStatus()
	assert.equal(dashboardCalls, 1)
	assert.equal(statusCalls, 1)

	await store.loadProcessStatus({ force: true })
	assert.equal(dashboardCalls, 2)
	assert.equal(statusCalls, 2)
})

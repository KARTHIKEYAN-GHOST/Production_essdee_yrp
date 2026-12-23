import { reactive } from "vue"

import { getPlanningDashboard, getPlanningProcessStatus } from "../../../api/planning.js"
import { emptyDashboardFilters } from "./dashboardRows.js"

/**
 * In-memory reactive store for Planning Dashboard & Process Status data.
 *
 * Persists across route navigations for the lifetime of the browser tab so
 * returning to the Planning Dashboard does not re-query the backend. A full
 * page reload (Ctrl+Shift+R) resets module memory and loads fresh data; explicit
 * Refresh button clicks pass `{ force: true }`.
 */
export function createPlanningDashboardStore({
	fetchDashboard = getPlanningDashboard,
	fetchProcessStatus = getPlanningProcessStatus,
} = {}) {
	const state = reactive({
		dashboard: null,
		dashboardLoading: false,
		dashboardError: "",
		dashboardFilters: emptyDashboardFilters(),
		processStatus: null,
		processStatusLoading: false,
		processStatusError: "",
		processStatusFilters: emptyDashboardFilters(),
	})

	let dashboardInFlight = null
	let processStatusInFlight = null

	async function loadDashboard({ force = false } = {}) {
		if (!force && state.dashboard !== null) return state.dashboard
		if (dashboardInFlight && !force) return dashboardInFlight

		state.dashboardLoading = true
		state.dashboardError = ""
		const request = Promise.resolve()
			.then(() => fetchDashboard())
			.then((payload) => {
				state.dashboard = payload
				return payload
			})
			.catch((reason) => {
				state.dashboardError = reason?.message || "Unable to load the Planning Dashboard."
				throw reason
			})
			.finally(() => {
				if (dashboardInFlight === request) dashboardInFlight = null
				state.dashboardLoading = false
			})

		dashboardInFlight = request
		try {
			return await request
		} catch {
			return null
		}
	}

	async function loadProcessStatus({ force = false } = {}) {
		if (!force && state.dashboard !== null && state.processStatus !== null) {
			return { dashboard: state.dashboard, status: state.processStatus }
		}
		if (processStatusInFlight && !force) return processStatusInFlight

		state.processStatusLoading = true
		state.processStatusError = ""
		const request = Promise.all([
			force || state.dashboard === null ? fetchDashboard() : Promise.resolve(state.dashboard),
			force || state.processStatus === null ? fetchProcessStatus() : Promise.resolve(state.processStatus),
		])
			.then(([dashboardData, statusData]) => {
				state.dashboard = dashboardData
				state.processStatus = statusData
				return { dashboard: dashboardData, status: statusData }
			})
			.catch((reason) => {
				state.processStatusError = reason?.message || "Unable to load the Process Status."
				throw reason
			})
			.finally(() => {
				if (processStatusInFlight === request) processStatusInFlight = null
				state.processStatusLoading = false
			})

		processStatusInFlight = request
		try {
			return await request
		} catch {
			return null
		}
	}

	function clearDashboardFilters() {
		Object.assign(state.dashboardFilters, emptyDashboardFilters())
	}

	function clearProcessStatusFilters() {
		Object.assign(state.processStatusFilters, emptyDashboardFilters())
	}

	function reset() {
		dashboardInFlight = null
		processStatusInFlight = null
		state.dashboard = null
		state.dashboardLoading = false
		state.dashboardError = ""
		Object.assign(state.dashboardFilters, emptyDashboardFilters())
		state.processStatus = null
		state.processStatusLoading = false
		state.processStatusError = ""
		Object.assign(state.processStatusFilters, emptyDashboardFilters())
	}

	return {
		state,
		loadDashboard,
		loadProcessStatus,
		clearDashboardFilters,
		clearProcessStatusFilters,
		reset,
	}
}

export const planningDashboardStore = createPlanningDashboardStore()

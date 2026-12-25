import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

import { CUTTING_WORKSPACES, FINISHING_WORKSPACES, HR_WORKSPACES } from "../src/departments/launcherCards.js"
import { departments, getWorkspacePaths } from "../src/departments/registry.js"
import {
	approveRate,
	bulkCancelRates,
	bulkCancelWorkEntries,
	bulkDeleteRates,
	bulkDeleteWorkEntries,
	bulkSubmitWorkEntries,
	cancelWorkEntry,
	duplicateRate,
	expireRate,
	fetchCuttingProduction,
	getActiveRate,
	getGrnOptions,
	getPrintEntries,
	getRateMap,
	getWorkEntry,
	getWorkEntryContext,
	listOperations,
	listRates,
	listWorkEntries,
	rejectRate,
	saveRate,
	saveWorkEntry,
	searchHrEmployees,
	searchLocalLink,
	submitCuttingBatch,
	submitWorkEntry,
} from "../src/departments/work-entry/workEntryApi.js"
import {
	CUTTING_UOM_OPTIONS,
	DEFAULT_CUTTING_DESIGNATIONS,
	DEFAULT_FINISHING_DESIGNATIONS,
	UOM_OPTIONS,
	approvedRateValue,
	buildPrintRows,
	buildWorkEntryPrintHtml,
	classifyRateBulkSelection,
	classifyWorkEntryBulkSelection,
	collectUnapprovedRates,
	commitAdvanceInput,
	computeGrnRemaining,
	computeRowAmount,
	computeWorkDetailsTotals,
	formatCurrency,
	formatDdmmyyyy,
	formatQtyByUom,
	getCuttingUomFactor,
	getUomFactor,
	groupCuttingRows,
	lookupCuttingRate,
	lookupRate,
	normalizeEmployeeOption,
	normalizeOperations,
	pickBestRate,
	rateKey,
	resolveAllowedDesignations,
	resolveLotMeta,
	resolveRowRate,
	sameWorkLine,
	validateManualDoc,
	validateManualRow,
} from "../src/departments/work-entry/workEntryUtils.js"
import { canOpenList, getListDoctype } from "../src/router/listPermission.js"

const API_PREFIX = "/api/method/essdee_yrp.hr.work_entry"

async function withFetch(respond, run) {
	const previousWindow = globalThis.window
	const previousFetch = globalThis.fetch
	globalThis.window = { csrf_token: "token", location: {} }
	const requests = []
	globalThis.fetch = async (url, options) => {
		const body = options.body ? JSON.parse(options.body) : null
		requests.push({ url, method: options.method, body })
		const result = respond({ url, method: options.method, body }, requests.length)
		const status = result?.status || 200
		return { ok: status < 400, status, json: async () => result?.payload || {} }
	}
	try {
		await run(requests)
	} finally {
		globalThis.window = previousWindow
		globalThis.fetch = previousFetch
	}
}

test("HR_WORKSPACES and registry hr.sections no longer include rate_list or work_entry", () => {
	assert.equal(HR_WORKSPACES.find((card) => card.key === "rate_list"), undefined)
	assert.equal(HR_WORKSPACES.find((card) => card.key === "work_entry"), undefined)

	const hr = departments.find((dept) => dept.key === "hr")
	assert.ok(hr)
	assert.equal(hr.sections.rate_list, undefined)
	assert.equal(hr.sections.work_entry, undefined)
})

test("FINISHING_WORKSPACES and registry finishing.sections register Finishing Work Entry and Rate List", () => {
	const workEntryCard = FINISHING_WORKSPACES.find((card) => card.key === "work_entry")
	const rateCard = FINISHING_WORKSPACES.find((card) => card.key === "rate_list")
	assert.ok(workEntryCard, "finishing work_entry card is registered")
	assert.equal(workEntryCard.label, "Finishing Work Entry")
	assert.equal(workEntryCard.icon, "pi pi-clipboard")
	assert.equal(workEntryCard.to, "/finishing/work-entry")

	assert.ok(rateCard, "finishing rate_list card is registered")
	assert.equal(rateCard.label, "Rate List")
	assert.equal(rateCard.icon, "pi pi-tags")
	assert.equal(rateCard.to, "/finishing/rate-list")

	const finishing = departments.find((dept) => dept.key === "finishing")
	assert.ok(finishing)
	assert.equal(finishing.sections.work_entry, "work-entry")
	assert.equal(finishing.sections.rate_list, "rate-list")
	const paths = getWorkspacePaths(finishing)
	assert.deepEqual(paths.work_entry, ["/finishing/work-entry"])
	assert.deepEqual(paths.rate_list, ["/finishing/rate-list"])
})

test("CUTTING_WORKSPACES and registry cutting.sections register Cutting Work Entry and Rate List", () => {
	const workEntryCard = CUTTING_WORKSPACES.find((card) => card.key === "work-entry")
	const rateCard = CUTTING_WORKSPACES.find((card) => card.key === "rate-list")
	assert.ok(workEntryCard, "cutting work-entry card is registered")
	assert.equal(workEntryCard.label, "Cutting Work Entry")
	assert.equal(workEntryCard.icon, "pi pi-clipboard")
	assert.equal(workEntryCard.to, "/cutting/work-entry")

	assert.ok(rateCard, "cutting rate-list card is registered")
	assert.equal(rateCard.label, "Rate List")
	assert.equal(rateCard.icon, "pi pi-tags")
	assert.equal(rateCard.to, "/cutting/rate-list")

	const cutting = departments.find((dept) => dept.key === "cutting")
	assert.ok(cutting)
	assert.equal(cutting.sections["work-entry"], "work-entry")
	assert.equal(cutting.sections["rate-list"], "rate-list")
	const paths = getWorkspacePaths(cutting)
	assert.deepEqual(paths["work-entry"], ["/cutting/work-entry"])
	assert.deepEqual(paths["rate-list"], ["/cutting/rate-list"])
})

test("finishing and cutting work-entry & rate-list routes are not blocked by unrelated local boot DocType permissions", () => {
	const boot = { user: { can_read: [] } }
	for (const path of [
		"/finishing/rate-list",
		"/finishing/work-entry",
		"/finishing/work-entry/new",
		"/finishing/work-entry/WE-0001",
		"/cutting/rate-list",
		"/cutting/work-entry",
		"/cutting/work-entry/new",
		"/cutting/work-entry/WE-0002",
	]) {
		assert.equal(getListDoctype(path), null)
		assert.equal(canOpenList(path, boot), true)
	}
})

test("router registers all 8 finishing & cutting routes, removes old /hr routes, orders /new before /:entryId, and updates skeleton counts", () => {
	const routerSource = readFileSync(new URL("../src/router/index.js", import.meta.url), "utf8")
	for (const expected of [
		'path: "/finishing/rate-list"',
		'name: "finishing-rate-list"',
		'path: "/finishing/work-entry"',
		'name: "finishing-work-entry"',
		'path: "/finishing/work-entry/new"',
		'name: "finishing-work-entry-new"',
		'path: "/finishing/work-entry/:entryId"',
		'name: "finishing-work-entry-doc"',
		'path: "/cutting/rate-list"',
		'name: "cutting-rate-list"',
		'path: "/cutting/work-entry"',
		'name: "cutting-work-entry"',
		'path: "/cutting/work-entry/new"',
		'name: "cutting-work-entry-new"',
		'path: "/cutting/work-entry/:entryId"',
		'name: "cutting-work-entry-doc"',
	]) {
		assert.ok(routerSource.includes(expected), `router includes ${expected}`)
	}

	for (const removed of [
		'path: "/hr/rate-list"',
		'path: "/hr/work-entry"',
		'path: "/hr/work-entry/new"',
		'path: "/hr/work-entry/cutting"',
		'path: "/hr/work-entry/:entryId"',
	]) {
		assert.ok(!routerSource.includes(removed), `router removes ${removed}`)
	}

	assert.ok(
		routerSource.indexOf('path: "/finishing/work-entry/new"') < routerSource.indexOf('path: "/finishing/work-entry/:entryId"'),
		"finishing /new route must be registered before :entryId catch-all",
	)
	assert.ok(
		routerSource.indexOf('path: "/cutting/work-entry/new"') < routerSource.indexOf('path: "/cutting/work-entry/:entryId"'),
		"cutting /new route must be registered before :entryId catch-all",
	)
	assert.ok(
		routerSource.indexOf('path: "/cutting/rate-list"') < routerSource.indexOf('path: "/cutting/:cuttingPlanId"'),
		"cutting rate-list route must be registered before /cutting/:cuttingPlanId redirect",
	)
	assert.ok(
		routerSource.indexOf('path: "/cutting/work-entry"') < routerSource.indexOf('path: "/cutting/:cuttingPlanId"'),
		"cutting work-entry route must be registered before /cutting/:cuttingPlanId redirect",
	)

	const hrVue = readFileSync(new URL("../src/departments/HR.vue", import.meta.url), "utf8")
	const finishingVue = readFileSync(new URL("../src/departments/Finishing.vue", import.meta.url), "utf8")
	const cuttingVue = readFileSync(new URL("../src/departments/Cutting.vue", import.meta.url), "utf8")
	assert.ok(hrVue.includes(':skeleton-count="2"'))
	assert.ok(finishingVue.includes(':skeleton-count="8"'))
	assert.ok(cuttingVue.includes(':skeleton-count="7"'))
})

test("workEntryApi rate endpoints call essdee_yrp.hr.work_entry methods with expected payloads", async () => {
	await withFetch(
		({ url }) => {
			if (url.endsWith(".list_operations")) return { payload: { message: ["Cutting", "Ironing"] } }
			if (url.endsWith(".list_rates")) return { payload: { message: { rows: [{ name: "R-1" }], total: 1 } } }
			if (url.endsWith(".get_active_rate")) return { payload: { message: { name: "R-1", rate: 14.5, uom: "Pcs" } } }
			return { payload: { message: { ok: true } } }
		},
		async (requests) => {
			assert.deepEqual(await listOperations(), ["Cutting", "Ironing"])
			assert.deepEqual(await listRates({ status: "Approved", operation: "Cutting", department_scope: "cutting" }), { rows: [{ name: "R-1" }], total: 1 })
			await saveRate({ item: "ITEM-1", operation: "Cutting", uom: "Pcs", rate: 14.5, note: "Test" }, null, "cutting")
			await saveRate({ item: "ITEM-1", operation: "Cutting", uom: "Pcs", rate: 15 }, "R-1")
			await approveRate("R-1", 15.5)
			await rejectRate("R-2", "Rate too high")
			await expireRate("R-1")
			await duplicateRate("R-1")
			await bulkCancelRates(["R-1", "R-2"])
			await bulkDeleteRates(["R-3"])
			assert.deepEqual(await getActiveRate("ITEM-1", "Cutting"), { name: "R-1", rate: 14.5, uom: "Pcs" })
			assert.deepEqual(await getActiveRate("ITEM-1", "Packing", "Set"), { name: "R-1", rate: 14.5, uom: "Pcs" })

			assert.deepEqual(
				requests.map((r) => [r.url, r.method, r.body]),
				[
					[`${API_PREFIX}.list_operations`, "POST", {}],
					[`${API_PREFIX}.list_rates`, "POST", { status: "Approved", operation: "Cutting", department_scope: "cutting" }],
					[`${API_PREFIX}.save_rate`, "POST", { values: { item: "ITEM-1", operation: "Cutting", uom: "Pcs", rate: 14.5, note: "Test" }, department_scope: "cutting" }],
					[`${API_PREFIX}.save_rate`, "POST", { values: { item: "ITEM-1", operation: "Cutting", uom: "Pcs", rate: 15 }, name: "R-1" }],
					[`${API_PREFIX}.approve_rate`, "POST", { name: "R-1", rate: 15.5 }],
					[`${API_PREFIX}.reject_rate`, "POST", { name: "R-2", reason: "Rate too high" }],
					[`${API_PREFIX}.expire_rate`, "POST", { name: "R-1" }],
					[`${API_PREFIX}.duplicate_rate`, "POST", { name: "R-1" }],
					[`${API_PREFIX}.bulk_cancel_rates`, "POST", { names: ["R-1", "R-2"] }],
					[`${API_PREFIX}.bulk_delete_rates`, "POST", { names: ["R-3"] }],
					[`${API_PREFIX}.get_active_rate`, "POST", { item: "ITEM-1", operation: "Cutting" }],
					[`${API_PREFIX}.get_active_rate`, "POST", { item: "ITEM-1", operation: "Packing", uom: "Set" }],
				],
			)
		},
	)
})

test("workEntryApi context, GRN, rate map, cutting & print endpoints call expected methods including department_scope", async () => {
	await withFetch(
		({ url }) => {
			if (url.endsWith(".get_work_entry_context")) return { payload: { message: { is_manager: true, entry_types: ["Manual", "Cutting"] } } }
			if (url.endsWith(".get_grn_options")) return { payload: { message: { lots: [], items: [], combinations: [] } } }
			if (url.endsWith(".get_rate_map")) return { payload: { message: { map: {}, rows: [] } } }
			if (url.endsWith(".fetch_cutting_production")) return { payload: { message: { date: "2026-12-16", location: "Manual", rows: [] } } }
			if (url.endsWith(".submit_cutting_batch")) return { payload: { message: { created: ["WE-1"], count: 1 } } }
			if (url.endsWith(".get_print_entries")) return { payload: { message: [{ name: "WE-1" }] } }
			if (url.endsWith(".search_local_link")) return { payload: { message: [{ name: "ITEM-1", label: "ITEM-1" }] } }
			if (url.endsWith(".search_hr_employees")) return { payload: { message: [{ name: "EMP-1", employee_name: "Ramesh" }] } }
			if (url.endsWith(".get_work_entry")) return { payload: { message: { name: "WE-1", work_details: [] } } }
			return { payload: { message: { ok: true } } }
		},
		async (requests) => {
			await getWorkEntryContext("finishing")
			await getGrnOptions({ operation: "Ironing", lot: "LOT-1", excludeEntry: "WE-1" })
			await getRateMap("cutting")
			await fetchCuttingProduction("2026-12-16")
			await submitCuttingBatch({ date: "2026-12-16", unit: "Unit - 2", cutting_location: "Manual", rows: [] }, "WE-DRAFT")
			await getPrintEntries(["WE-1", "WE-2"])
			await listWorkEntries({ entry_type: "Manual", unit: "Unit - 2", status: "Draft", department_scope: "finishing" })
			assert.deepEqual(await getWorkEntry("WE-1", "finishing"), { name: "WE-1", work_details: [] })
			await saveWorkEntry({ entry_type: "Manual", unit: "Unit - 2", work_details: [] }, { submit: false, departmentScope: "finishing" })
			await saveWorkEntry({ entry_type: "Cutting", unit: "Unit - 1", work_details: [] }, "WE-1", true, "cutting")
			await submitWorkEntry("WE-1")
			await cancelWorkEntry("WE-1")
			await bulkSubmitWorkEntries(["WE-1"])
			await bulkCancelWorkEntries(["WE-2"])
			await bulkDeleteWorkEntries(["WE-3"])
			assert.deepEqual(await searchLocalLink("Item", "polo", 15), [{ name: "ITEM-1", label: "ITEM-1" }])
			assert.deepEqual(await searchHrEmployees("ram", 10), [{ name: "EMP-1", employee_name: "Ramesh" }])
			assert.deepEqual(await searchHrEmployees("mani", 10, ["Cutter"]), [{ name: "EMP-1", employee_name: "Ramesh" }])

			assert.deepEqual(
				requests.map((r) => [r.url, r.method, r.body]),
				[
					[`${API_PREFIX}.get_work_entry_context`, "POST", { department_scope: "finishing" }],
					[`${API_PREFIX}.get_grn_options`, "POST", { operation: "Ironing", lot: "LOT-1", exclude_entry: "WE-1" }],
					[`${API_PREFIX}.get_rate_map`, "POST", { department_scope: "cutting" }],
					[`${API_PREFIX}.fetch_cutting_production`, "POST", { date: "2026-12-16" }],
					[`${API_PREFIX}.submit_cutting_batch`, "POST", { values: { date: "2026-12-16", unit: "Unit - 2", cutting_location: "Manual", rows: [] }, name: "WE-DRAFT" }],
					[`${API_PREFIX}.get_print_entries`, "POST", { names: ["WE-1", "WE-2"] }],
					[`${API_PREFIX}.list_work_entries`, "POST", { entry_type: "Manual", unit: "Unit - 2", status: "Draft", department_scope: "finishing" }],
					[`${API_PREFIX}.get_work_entry`, "POST", { name: "WE-1", department_scope: "finishing" }],
					[`${API_PREFIX}.save_work_entry`, "POST", { values: { entry_type: "Manual", unit: "Unit - 2", work_details: [] }, submit: false, department_scope: "finishing" }],
					[`${API_PREFIX}.save_work_entry`, "POST", { values: { entry_type: "Cutting", unit: "Unit - 1", work_details: [] }, name: "WE-1", submit: true, department_scope: "cutting" }],
					[`${API_PREFIX}.submit_work_entry`, "POST", { name: "WE-1" }],
					[`${API_PREFIX}.cancel_work_entry`, "POST", { name: "WE-1" }],
					[`${API_PREFIX}.bulk_submit_work_entries`, "POST", { names: ["WE-1"] }],
					[`${API_PREFIX}.bulk_cancel_work_entries`, "POST", { names: ["WE-2"] }],
					[`${API_PREFIX}.bulk_delete_work_entries`, "POST", { names: ["WE-3"] }],
					[`${API_PREFIX}.search_local_link`, "POST", { doctype: "Item", txt: "polo", page_length: 15 }],
					[`${API_PREFIX}.search_hr_employees`, "POST", { txt: "ram", page_length: 10 }],
					[`${API_PREFIX}.search_hr_employees`, "POST", { txt: "mani", page_length: 10, designations: ["Cutter"] }],
				],
			)
		},
	)
})

test("workEntryUtils calculates column totals without excess_qty, rate map priority, and advance blur commit", () => {
	// excess_qty is completely ignored in row amount, qtyByUom, and work details totals
	assert.equal(computeRowAmount({ qty: 10, excess_qty: 2, rate: 5.5 }), 55)
	const totals = computeWorkDetailsTotals([
		{ qty: 10, excess_qty: 2, uom: "Pcs", rate: 5.5 },
		{ qty: 4, excess_qty: 3, uom: "Pcs", rate: 10 },
	])
	assert.equal(totals.count, 2)
	assert.equal(totals.qty, 14)
	assert.equal(totals.excessQty, 0)
	assert.equal(totals.totalQty, 14)
	assert.equal(totals.rate, 15.5)
	assert.equal(totals.amount, 95)
	assert.equal(totals.qtyByUom, "14 Pcs")
	assert.equal(formatQtyByUom([{ qty: 50, excess_qty: 5, uom: "Pcs" }]), "50 Pcs")

	// Rate map priority: Approved > Pending > Rejected > Expired
	const best = pickBestRate([
		{ name: "R-EXP", status: "Expired", rate: 1.0, decided_on: "2026-12-10 10:00" },
		{ name: "R-REJ", status: "Rejected", rate: 1.2, decided_on: "2026-12-12 10:00" },
		{ name: "R-PND", status: "Pending", rate: 1.3, requested_on: "2026-12-15 10:00" },
		{ name: "R-APP", status: "Approved", rate: 0.85, decided_on: "2026-11-01 10:00" },
	])
	assert.equal(best.name, "R-APP")
	assert.equal(approvedRateValue(best), 0.85)
	assert.equal(approvedRateValue({ status: "Pending", rate: 0.9 }), null)

	const rateMap = { "Boxer Trunks||Ironing": best }
	assert.equal(lookupRate(rateMap, "Boxer Trunks", "Ironing")?.rate, 0.85)
	assert.equal(lookupRate(rateMap, "Boxer Trunks", "Ironing", "Pcs")?.rate, 0.85)
	assert.equal(lookupRate(rateMap, "Boxer Trunks", "Ironing", "Set"), null)
	assert.equal(lookupRate(rateMap, "Missing", "Ironing"), null)

	// Advance blur commit sanitization
	assert.deepEqual(commitAdvanceInput(" 250.567 "), { value: 250.57, text: "250.57" })
	assert.deepEqual(commitAdvanceInput("abc100.5.9"), { value: 100.59, text: "100.59" })
	assert.deepEqual(commitAdvanceInput("0"), { value: 0, text: "" })
	assert.deepEqual(commitAdvanceInput(""), { value: 0, text: "" })

	assert.equal(formatDdmmyyyy("2026-12-16"), "16-12-2026")
})

test("lookupRate, getUomFactor, getCuttingUomFactor, computeRowAmount, and computeWorkDetailsTotals support Pcs, Set, and Dozen", () => {
	assert.equal(rateKey("Track Suit", "Packing"), "Track Suit||Packing||Pcs")
	assert.equal(rateKey("Track Suit", "Packing", "Set"), "Track Suit||Packing||Set")
	assert.equal(rateKey("Track Suit", "Packing", "Dozen"), "Track Suit||Packing||Dozen")
	assert.equal(rateKey("Track Suit", "Cutting", "Pcs"), "Track Suit||Cutting||Pcs")
	assert.equal(rateKey("Track Suit", "Cutting", "Dozen"), "Track Suit||Cutting||Dozen")

	const rateMap = {
		"Track Suit||Packing||Pcs": { name: "R-PCS", status: "Approved", uom: "Pcs", rate: 3 },
		"Track Suit||Packing||Set": { name: "R-SET", status: "Approved", uom: "Set", rate: 4 },
		"Track Suit||Packing||Dozen": { name: "R-DOZ", status: "Approved", uom: "Dozen", rate: 3.5 },
		"Track Suit||Ironing||Dozen": { name: "R-IRN-DOZ", status: "Approved", uom: "Dozen", rate: 3.5 },
		"Track Suit||Cutting||Dozen": { name: "R-CUT-DOZ", status: "Approved", uom: "Dozen", rate: 12 },
	}
	assert.equal(lookupRate(rateMap, "Track Suit", "Packing", "Pcs")?.rate, 3)
	assert.equal(lookupRate(rateMap, "Track Suit", "Packing", "Set")?.rate, 4)
	assert.equal(lookupRate(rateMap, "Track Suit", "Packing", "Dozen")?.rate, 3.5)

	// Finishing getUomFactor: Pcs = 1, Dozen = 12, Set = set_part_count (fallback uom_factor or 1)
	assert.equal(getUomFactor("Pcs", { set_part_count: 2 }), 1)
	assert.equal(getUomFactor("Dozen", { set_part_count: 2 }), 12)
	assert.equal(getUomFactor("Set", { set_part_count: 2 }), 2)
	assert.equal(getUomFactor("Set", { uom_factor: 3 }), 3)
	assert.equal(getUomFactor("Set", null), 1)

	// Cutting getCuttingUomFactor: Pcs = 1, Dozen = 1 / 12 (LaySheet qty is already in pieces)
	assert.equal(getCuttingUomFactor("Pcs"), 1)
	assert.equal(getCuttingUomFactor(""), 1)
	assert.equal(getCuttingUomFactor(null), 1)
	assert.equal(getCuttingUomFactor("Dozen"), 1 / 12)

	// resolveLotMeta supports plain object, Map, array, and fallbackRow
	const lotObj = { "LOT-SET": { name: "LOT-SET", is_set_item: true, set_part_count: 2 } }
	const lotMapInst = new Map([["LOT-SET", { name: "LOT-SET", set_part_count: 2 }]])
	const lotArr = [{ name: "LOT-SET", set_part_count: 2 }]
	assert.equal(resolveLotMeta(lotObj, "LOT-SET")?.set_part_count, 2)
	assert.equal(resolveLotMeta(lotMapInst, "LOT-SET")?.set_part_count, 2)
	assert.equal(resolveLotMeta(lotArr, "LOT-SET")?.set_part_count, 2)
	assert.equal(resolveLotMeta(null, "LOT-SET", { set_part_count: 2 })?.set_part_count, 2)

	// Finishing Manual computeRowAmount with Pcs = 1, Dozen = 12, Set = 2 remains unchanged
	assert.equal(computeRowAmount({ lot: "LOT-SET", item: "Track Suit", operation: "Packing", uom: "Pcs", qty: 10, rate: 3 }, { lotMap: lotObj }), 30)
	assert.equal(computeRowAmount({ lot: "LOT-SET", item: "Track Suit", operation: "Packing", uom: "Dozen", qty: 5, rate: 3.5 }, { lotMap: lotObj }), 210)
	assert.equal(computeRowAmount({ lot: "LOT-SET", item: "Track Suit", operation: "Ironing", uom: "Dozen", qty: 5, rate: 3.5 }, { lotMap: lotObj }), 210)
	assert.equal(computeRowAmount({ lot: "LOT-SET", item: "Track Suit", operation: "Packing", uom: "Set", qty: 10, rate: 4 }, { lotMap: lotObj }), 80)

	// Cutting Dozen computeRowAmount: (rate / 12) * qty -> (12 / 12) * 120 = 120 (₹120.00)
	const cuttingDozenAmt = computeRowAmount({ lot: "LOT-CUT", item: "Track Suit", operation: "Cutting", uom: "Dozen", qty: 120, rate: 12 })
	assert.equal(cuttingDozenAmt, 120)
	assert.equal(formatCurrency(cuttingDozenAmt), "₹120.00")
	assert.equal(
		computeRowAmount({ lot: "LOT-CUT", item: "Track Suit", operation: "Cutting", uom: "Dozen", qty: 120 }, { rateMap }),
		120,
	)
	assert.equal(computeRowAmount({ lot: "LOT-CUT", item: "Track Suit", operation: "Cutting", uom: "Dozen", qty: 40, rate: 18 }), 60)
	assert.equal(computeRowAmount({ lot: "LOT-CUT", item: "Track Suit", operation: "Cutting", uom: "Pcs", qty: 120, rate: 1.5 }), 180)

	// Finishing computeWorkDetailsTotals with live rateMap + lotMap
	const rows = [
		{ lot: "LOT-SET", item: "Track Suit", operation: "Packing", uom: "Pcs", qty: 10 },
		{ lot: "LOT-SET", item: "Track Suit", operation: "Packing", uom: "Dozen", qty: 5 },
		{ lot: "LOT-SET", item: "Track Suit", operation: "Packing", uom: "Set", qty: 10 },
	]
	const totals = computeWorkDetailsTotals(rows, rateMap, lotObj)
	assert.equal(totals.count, 3)
	assert.equal(totals.qty, 25)
	assert.equal(totals.excessQty, 0)
	assert.equal(totals.totalQty, 25)
	assert.equal(totals.amount, 320) // 10*1*3 (30) + 5*12*3.5 (210) + 10*2*4 (80)
	assert.equal(totals.qtyByUom, "10 Pcs · 5 Dozen · 10 Set")

	// Cutting Dozen computeWorkDetailsTotals (with and without rateMap): 120 pcs @ ₹12/Dozen -> ₹120.00
	const cuttingTotalsLive = computeWorkDetailsTotals(
		[{ lot: "LOT-CUT", item: "Track Suit", operation: "Cutting", uom: "Dozen", qty: 120 }],
		rateMap,
	)
	assert.equal(cuttingTotalsLive.qty, 120)
	assert.equal(cuttingTotalsLive.amount, 120)
	assert.equal(formatCurrency(cuttingTotalsLive.amount), "₹120.00")

	const cuttingTotalsSaved = computeWorkDetailsTotals([
		{ lot: "LOT-CUT", item: "Track Suit", operation: "Cutting", uom: "Dozen", qty: 120, rate: 12 },
	])
	assert.equal(cuttingTotalsSaved.qty, 120)
	assert.equal(cuttingTotalsSaved.amount, 120)
	assert.equal(formatCurrency(cuttingTotalsSaved.amount), "₹120.00")

	// sameWorkLine compares UOM as well
	assert.equal(sameWorkLine(rows[0], rows[2]), false)
	assert.equal(sameWorkLine(rows[2], { ...rows[2], qty: 99 }), true)
})

test("manual validation skips GRN limits by default while still validating positive qty, duplicates, and unapproved rates", () => {
	const combinations = [
		{
			lot: "LOT-1",
			production_detail: "IPD-001",
			item: "Boxer Trunks",
			operation: "Ironing",
			grn_qty: 500,
			used_qty: 200,
			remaining_qty: 300,
			grn_ids: ["YRP-GRN-2026-00050"],
		},
	]
	const rows = [
		{ lot: "LOT-1", item: "Boxer Trunks", operation: "Ironing", uom: "Pcs", qty: 180 },
		{ lot: "LOT-1", item: "Boxer Trunks", operation: "Ironing", uom: "Pcs", qty: 150 },
	]
	// computeGrnRemaining helper stays available for explicit checks
	const grnCheck = computeGrnRemaining(combinations, rows, 1, rows[1])
	assert.equal(grnCheck.remaining, 120)
	assert.equal(grnCheck.overBy, 30)

	// Default manual validation does NOT enforce GRN limits
	const row1Check = validateManualRow(rows[1], 1, rows, combinations)
	assert.equal(row1Check.isQtyOver, false)
	assert.equal(row1Check.issues.length, 0)
	assert.equal(row1Check.dupOf, 0)

	// Zero qty is flagged incomplete (excess_qty does not satisfy qty > 0)
	const zeroRowCheck = validateManualRow(
		{ lot: "LOT-1", item: "Boxer Trunks", operation: "Ironing", uom: "Pcs", qty: 0 },
		0,
		[],
		combinations,
	)
	assert.equal(zeroRowCheck.incomplete, "Enter a quantity greater than 0")

	const ignoredExcessCheck = validateManualRow(
		{ lot: "LOT-1", item: "Boxer Trunks", operation: "Ironing", uom: "Pcs", qty: 0, excess_qty: 10 },
		0,
		[],
		combinations,
	)
	assert.equal(ignoredExcessCheck.incomplete, "Enter a quantity greater than 0")

	// Default validateManualDoc allows user-entered positive qty without GRN error, while still reporting unapproved rates
	const docCheck = validateManualDoc(
		{
			employee: "EMP-1",
			date: "2026-12-16",
			work_details: [
				...rows,
				{ lot: "LOT-1", item: "Boxer Trunks", operation: "Packing", uom: "Set", qty: 20 },
			],
		},
		combinations,
		{
			"Boxer Trunks||Ironing||Pcs": { status: "Pending", approver: "Arun (Manager)" },
		},
	)
	assert.equal(docCheck.blocked, false)
	assert.equal(docCheck.liveBad, 0)
	assert.equal(docCheck.rates.length, 2)
	assert.ok(docCheck.rates[0].includes("waiting for Arun's approval"))
	assert.ok(docCheck.rates[1].includes("Boxer Trunks · Packing (Set) is not approved yet"))

	// Explicit enforceGrn: true remains supported if requested
	const strictRowCheck = validateManualRow(rows[1], 1, rows, combinations, null, { enforceGrn: true })
	assert.equal(strictRowCheck.isQtyOver, true)
	assert.ok(strictRowCheck.issues[0].text.includes("Only 120 pcs remaining in GRN"))
})

test("groupCuttingRows groups by cutter, computes Pcs and Dozen ((rate / 12) * qty) subtotals, and detects unlinked cutters and missing rates", () => {
	const rateMap = {
		"Boxer Trunks||Cutting": { status: "Approved", uom: "Pcs", rate: 1.2 },
		"Polo||Cutting": { status: "Pending", uom: "Pcs", rate: 1.5, approver: "Arun" },
		"CoOrd||Cutting||Dozen": { status: "Approved", uom: "Dozen", rate: 12 },
	}
	const result = groupCuttingRows(
		[
			{ cutter: "RAJA-2", employee: "", employee_name: "", lot: "LOT-2", item: "Boxer Trunks", uom: "Pcs", qty: 100 },
			{ cutter: "MANI", employee: "EMP-061", employee_name: "Mani Kandan", lot: "LOT-1", item: "Boxer Trunks", uom: "Pcs", qty: 200 },
			{ cutter: "MANI", employee: "EMP-061", employee_name: "Mani Kandan", lot: "LOT-2", item: "Polo", uom: "Pcs", qty: 50 },
			{ cutter: "MANI", employee: "EMP-061", employee_name: "Mani Kandan", lot: "LOT-3", item: "CoOrd", uom: "Pcs", qty: 120 },
		],
		rateMap,
	)
	assert.equal(result.cutterCount, 2)
	assert.equal(result.groups[0].cutter, "MANI")
	assert.equal(result.groups[0].linked, true)
	assert.equal(result.groups[0].qtySum, 370)
	const coordRow = result.groups[0].items.find((r) => r.item === "CoOrd")
	assert.equal(coordRow.uom, "Dozen")
	assert.equal(coordRow.uom_factor, 1 / 12)
	assert.equal(coordRow.rate, 12)
	assert.equal(coordRow.amount, 120)
	assert.equal(formatCurrency(coordRow.amount), "₹120.00")
	// 200 * 1.2 (240) + (12 / 12) * 120 (120) = 360
	assert.equal(result.groups[0].amountSum, 360)
	assert.equal(result.groups[1].cutter, "RAJA-2")
	assert.equal(result.groups[1].linked, false)
	assert.equal(result.groups[1].amountSum, 120)
	assert.deepEqual(result.unlinkedCutters, ["RAJA-2"])
	assert.equal(result.missingRates.length, 1)
	assert.equal(result.grandAmount, 480)
})

test("buildPrintRows & buildWorkEntryPrintHtml enforce 6-col Manual vs 5-col Cutting layouts", () => {
	const manualPrint = buildPrintRows([
		{
			name: "WE-1",
			entry_type: "Manual",
			employee: "EMP-1",
			employee_name: "Ramesh",
			advance: 100,
			work_details: [
				{ operation: "Ironing", uom: "Pcs", qty: 10, excess_qty: 5, rate: 12 },
				{ operation: "Packing", uom: "Set", set_part_count: 2, qty: 5, rate: 10 },
			],
		},
	])
	assert.equal(manualPrint.showAdvance, true)
	assert.deepEqual(manualPrint.columns, ["Emp ID", "Name", "Operation", "Advance", "Total Qty", "Total Value"])
	assert.equal(manualPrint.totalAdvance, 100)
	assert.equal(manualPrint.totalQty, 15)
	assert.equal(manualPrint.totalValue, 220) // 10*1*12 (120) + 5*2*10 (100), excess_qty ignored

	const cuttingPrint = buildPrintRows([
		{
			name: "WE-2",
			entry_type: "Cutting",
			employee: "EMP-2",
			employee_name: "Suresh",
			advance: 500,
			work_details: [{ operation: "Cutting", qty: 20, excess_qty: 0, rate: 8 }],
		},
	])
	assert.equal(cuttingPrint.showAdvance, false)
	assert.deepEqual(cuttingPrint.columns, ["Emp ID", "Name", "Operation", "Total Qty", "Total Value"])
	assert.equal(cuttingPrint.totalAdvance, 0)
	assert.equal(cuttingPrint.totalQty, 20)
	assert.equal(cuttingPrint.totalValue, 160)

	const manualHtml = buildWorkEntryPrintHtml([
		{
			name: "WE-1",
			entry_type: "Manual",
			employee: "EMP-1",
			employee_name: "Ramesh",
			advance: 100,
			work_details: [{ operation: "Ironing", qty: 10, excess_qty: 0, rate: 12 }],
		},
	])
	assert.ok(manualHtml.includes("Advance"))
	assert.ok(manualHtml.includes("Total Value"))

	const cuttingHtml = buildWorkEntryPrintHtml([
		{
			name: "WE-2",
			entry_type: "Cutting",
			employee: "EMP-2",
			employee_name: "Suresh",
			advance: 500,
			work_details: [{ operation: "Cutting", qty: 20, excess_qty: 5, rate: 8 }],
		},
	])
	assert.ok(!cuttingHtml.includes(">Advance<"))
	assert.ok(cuttingHtml.includes("Total Qty"))
	assert.ok(cuttingHtml.includes("Total Value"))
})

test("bulk selection classifiers and normalizers work cleanly", () => {
	const rateSel = classifyRateBulkSelection(
		[
			{ name: "R-1", status: "Approved" },
			{ name: "R-2", status: "Pending" },
			{ name: "R-3", status: "Rejected" },
		],
		["R-1", "R-2", "R-3"],
		{ canManage: true },
	)
	assert.deepEqual(rateSel.cancellableIds, ["R-1"])
	assert.deepEqual(rateSel.deletableIds, ["R-1", "R-2", "R-3"])

	const entrySel = classifyWorkEntryBulkSelection(
		[
			{ name: "WE-1", status: "Draft", docstatus: 0 },
			{ name: "WE-2", status: "Submitted", docstatus: 1 },
			{ name: "WE-3", status: "Cancelled", docstatus: 2 },
		],
		["WE-1", "WE-2", "WE-3"],
	)
	assert.deepEqual(entrySel.submittableIds, ["WE-1"])
	assert.deepEqual(entrySel.cancellableIds, ["WE-2"])
	assert.deepEqual(entrySel.deletableIds, ["WE-1", "WE-3"])

	assert.deepEqual(normalizeOperations(["Cutting", { name: "Ironing" }, "Cutting"]), ["Cutting", "Ironing"])
	assert.deepEqual(normalizeEmployeeOption({ name: "EMP-1", employee_name: "Ramesh" }), {
		name: "EMP-1",
		label: "EMP-1 · Ramesh",
		employee_name: "Ramesh",
		description: "",
	})
	assert.deepEqual(
		resolveAllowedDesignations(null, { departmentScope: "finishing", isCuttingDoc: false }),
		DEFAULT_FINISHING_DESIGNATIONS,
	)
	assert.deepEqual(
		resolveAllowedDesignations(null, { departmentScope: "cutting", isCuttingDoc: false }),
		DEFAULT_CUTTING_DESIGNATIONS,
	)
	assert.deepEqual(
		resolveAllowedDesignations(null, { departmentScope: "finishing", isCuttingDoc: true }),
		DEFAULT_CUTTING_DESIGNATIONS,
	)
	assert.deepEqual(UOM_OPTIONS, ["Pcs", "Set", "Dozen"])
	assert.deepEqual(CUTTING_UOM_OPTIONS, ["Pcs", "Dozen"])
	assert.deepEqual(
		resolveAllowedDesignations(["IRONER"], { departmentScope: "finishing", isCuttingDoc: false }),
		["IRONER"],
	)

	const listVue = readFileSync(new URL("../src/departments/work-entry/WorkEntryListPage.vue", import.meta.url), "utf8")
	const rateVue = readFileSync(new URL("../src/departments/work-entry/WorkEntryRateListPage.vue", import.meta.url), "utf8")
	assert.ok(!listVue.includes('aria-label="Work entry summary"'), "Work Entry list omits KPI summary cards")
	assert.ok(!rateVue.includes(">All Rates<"), "Rate List omits All Rates KPI card")
	assert.ok(rateVue.includes(">Pending Approval<"), "Rate List keeps Pending Approval KPI card")
	assert.ok(rateVue.includes(">Approved<"), "Rate List keeps Approved KPI card")
	assert.ok(rateVue.includes(">Rejected / Expired<"), "Rate List keeps Rejected / Expired KPI card")

	const rateDialogVue = readFileSync(new URL("../src/departments/work-entry/WorkEntryRateDialog.vue", import.meta.url), "utf8")
	const addBlock = rateDialogVue.slice(
		rateDialogVue.indexOf("<!-- ADD MODE -->"),
		rateDialogVue.indexOf("<!-- REQUEST MODE -->"),
	)
	assert.ok(!addBlock.includes('we-field--wide">\n\t\t\t\t\t\t<label for="we-rate-item"'), "Add mode Item pairs on row 1 with Operation")
	assert.ok(!addBlock.includes('we-field--wide">\n\t\t\t\t\t\t<label for="we-rate-val"'), "Add mode Rate pairs on row 2 with UOM")
	assert.ok(addBlock.includes('class="we-field">\n\t\t\t\t\t\t<label for="we-rate-note"'), "Add mode Note has the exact same 1-col field size as Item")
	const reqBlock = rateDialogVue.slice(
		rateDialogVue.indexOf("<!-- REQUEST MODE -->"),
		rateDialogVue.indexOf("<!-- DETAIL MODE -->"),
	)
	assert.ok(
		reqBlock.includes('v-if="locked" class="we-ro-value"'),
		"Request mode locks UOM as read-only when locked is true while allowing Pcs/Dozen select in Cutting Rate List",
	)

	const rowDialogVue = readFileSync(new URL("../src/departments/work-entry/WorkEntryRowDialog.vue", import.meta.url), "utf8")
	assert.ok(!rowDialogVue.includes("we-row-excess"), "WorkEntryRowDialog removes we-row-excess field")
	assert.ok(!rowDialogVue.includes("Excess qty"), "WorkEntryRowDialog removes Excess qty label")
	assert.ok(!rowDialogVue.includes("excess_qty"), "WorkEntryRowDialog removes excess_qty state")
	assert.ok(
		rowDialogVue.includes('<div class="we-form-grid we-form-grid--2">\n\t\t\t\t<div class="we-field">\n\t\t\t\t\t<label for="we-row-qty">'),
		"Quantity stays 1-column left inside a 2-column grid without we-field--wide",
	)
	const rateRowMatch = rowDialogVue.indexOf('<label>Rate (₹)</label>')
	const totalValueMatch = rowDialogVue.indexOf('<label>Total Value (₹)</label>')
	assert.ok(rateRowMatch > 0 && totalValueMatch > rateRowMatch, "Rate (₹) and Total Value (₹) remain paired underneath")
	const rateGridStart = rowDialogVue.lastIndexOf('<div class="we-form-grid we-form-grid--2">', rateRowMatch)
	const rateGridSlice = rowDialogVue.slice(rateGridStart, totalValueMatch + 100)
	assert.ok(
		rateGridSlice.includes("<label>Rate (₹)</label>") && rateGridSlice.includes("<label>Total Value (₹)</label>"),
		"Rate (₹) and Total Value (₹) share the same 2-column grid row",
	)
})

test("fetchCuttingProduction omits empty location and forwards explicit Cutting Location filters", async () => {
	await withFetch(
		({ body }) => ({
			payload: {
				message: {
					date: body.date,
					location: body.location || "",
					rows: [],
				},
			},
		}),
		async (requests) => {
			const allDefault = await fetchCuttingProduction("2026-12-16")
			const allExplicit = await fetchCuttingProduction("2026-12-16", "")
			const manualLoc = await fetchCuttingProduction("2026-12-16", "Manual Cutting")
			const machineLoc = await fetchCuttingProduction("2026-12-16", "Machine Cutting")

			assert.equal(allDefault.location, "")
			assert.equal(allExplicit.location, "")
			assert.equal(manualLoc.location, "Manual Cutting")
			assert.equal(machineLoc.location, "Machine Cutting")

			assert.deepEqual(
				requests.map((r) => [r.url, r.method, r.body]),
				[
					[`${API_PREFIX}.fetch_cutting_production`, "POST", { date: "2026-12-16" }],
					[`${API_PREFIX}.fetch_cutting_production`, "POST", { date: "2026-12-16" }],
					[`${API_PREFIX}.fetch_cutting_production`, "POST", { date: "2026-12-16", location: "Manual Cutting" }],
					[`${API_PREFIX}.fetch_cutting_production`, "POST", { date: "2026-12-16", location: "Machine Cutting" }],
				],
			)
		},
	)
})

test("cutting row and rate calculations handle Pcs and Dozen across lookupCuttingRate, groupCuttingRows, totals, and print", () => {
	const rateMap = {
		"Brief||Cutting||Pcs": { name: "R-BRIEF-PCS", status: "Approved", uom: "Pcs", rate: 1.6 },
		"Vest||Cutting||Dozen": { name: "R-VEST-DOZ", status: "Approved", uom: "Dozen", rate: 15 },
		"Thermal||Cutting||Dozen": { name: "R-THERM-DOZ", status: "Approved", uom: "Dozen", rate: 14 },
		"DualItem||Cutting||Pcs": { name: "R-DUAL-PCS", status: "Approved", uom: "Pcs", rate: 2 },
		"DualItem||Cutting||Dozen": { name: "R-DUAL-DOZ", status: "Approved", uom: "Dozen", rate: 21 },
		"PendingDoz||Cutting||Dozen": { name: "R-PEND-DOZ", status: "Pending", uom: "Dozen", rate: 18, approver: "Karthik" },
	}

	// lookupCuttingRate resolves Pcs, falls back to approved Dozen when YRP row defaults to Pcs, and respects preferredUom
	assert.equal(lookupCuttingRate(rateMap, "Brief", "Pcs")?.rate, 1.6)
	assert.equal(lookupCuttingRate(rateMap, "Vest", "Pcs")?.uom, "Dozen")
	assert.equal(lookupCuttingRate(rateMap, "Vest", "Pcs")?.rate, 15)
	assert.equal(lookupCuttingRate(rateMap, "DualItem", "Pcs")?.rate, 2)
	assert.equal(lookupCuttingRate(rateMap, "DualItem", "Dozen")?.rate, 21)
	assert.equal(resolveRowRate({ item: "Vest", operation: "Cutting", uom: "Pcs" }, rateMap), 15)
	assert.equal(resolveRowRate({ item: "PendingDoz", operation: "Cutting", uom: "Dozen" }, rateMap), null)

	// groupCuttingRows with live rateMap (Pcs + Dozen including fractional dozens & pending Dozen rate)
	const groupedLive = groupCuttingRows(
		[
			{ cutter: "SELVAM", employee: "EMP-101", employee_name: "Selvam", lot: "LOT-A", item: "Brief", uom: "Pcs", qty: 150 },
			{ cutter: "SELVAM", employee: "EMP-101", employee_name: "Selvam", lot: "LOT-B", item: "Vest", uom: "Pcs", qty: 180 },
			{ cutter: "SELVAM", employee: "EMP-101", employee_name: "Selvam", lot: "LOT-C", item: "Thermal", uom: "Dozen", qty: 25 },
			{ cutter: "KUMAR", employee: "EMP-102", employee_name: "Kumar", lot: "LOT-D", item: "PendingDoz", uom: "Dozen", qty: 60 },
		],
		rateMap,
	)
	assert.equal(groupedLive.cutterCount, 2)
	const selvam = groupedLive.groups.find((g) => g.cutter === "SELVAM")
	assert.ok(selvam)
	const briefRow = selvam.items.find((r) => r.item === "Brief")
	const vestRow = selvam.items.find((r) => r.item === "Vest")
	const thermalRow = selvam.items.find((r) => r.item === "Thermal")
	assert.equal(briefRow.uom, "Pcs")
	assert.equal(briefRow.uom_factor, 1)
	assert.equal(briefRow.amount, 240) // 150 * 1.6
	assert.equal(vestRow.uom, "Dozen")
	assert.equal(vestRow.uom_factor, 1 / 12)
	assert.equal(vestRow.amount, 225) // (15 / 12) * 180
	assert.equal(thermalRow.uom, "Dozen")
	assert.equal(thermalRow.amount, 29.17) // round2((14 / 12) * 25)
	assert.equal(selvam.qtySum, 355)
	assert.equal(selvam.qtyByUom, "150 Pcs · 205 Dozen")
	assert.equal(selvam.amountSum, 494.17)

	const kumar = groupedLive.groups.find((g) => g.cutter === "KUMAR")
	assert.equal(kumar.items[0].rate, null)
	assert.equal(kumar.items[0].amount, null)
	assert.equal(kumar.amountSum, 0)
	assert.equal(groupedLive.grandAmount, 494.17)
	assert.equal(groupedLive.missingRates.length, 1)
	assert.ok(groupedLive.missingRates[0].includes("PendingDoz · Cutting (Dozen)"))
	assert.ok(collectUnapprovedRates([{ item: "PendingDoz", operation: "Cutting", uom: "Dozen" }], rateMap)[0].includes("Karthik"))

	// groupCuttingRows without rateMap (using rate_info payload from fetch_cutting_production)
	const groupedFromServer = groupCuttingRows([
		{
			cutter: "ARUL",
			employee: "EMP-201",
			employee_name: "Arul",
			lot: "LOT-10",
			item: "Brief",
			qty: 40,
			rate_info: { status: "Approved", uom: "Pcs", rate: 2.25 },
		},
		{
			cutter: "ARUL",
			employee: "EMP-201",
			employee_name: "Arul",
			lot: "LOT-11",
			item: "Vest",
			qty: 60,
			rate_info: { status: "Approved", uom: "Dozen", rate: 18 },
		},
	])
	assert.equal(groupedFromServer.groups[0].amountSum, 180) // (40 * 2.25 = 90) + ((18 / 12) * 60 = 90)
	assert.equal(groupedFromServer.grandQtyByUom, "40 Pcs · 60 Dozen")

	// buildPrintRows handles Cutting entries with Pcs and Dozen rows (with or without precomputed amount)
	const cuttingPrint = buildPrintRows([
		{
			name: "WE-CUT-1",
			entry_type: "Cutting",
			employee: "EMP-201",
			employee_name: "Arul",
			work_details: [
				{ operation: "Cutting", uom: "Pcs", qty: 40, rate: 2.25 },
				{ operation: "Cutting", uom: "Dozen", qty: 60, rate: 18 },
			],
		},
	])
	assert.equal(cuttingPrint.showAdvance, false)
	assert.equal(cuttingPrint.totalQty, 100)
	assert.equal(cuttingPrint.totalValue, 180)
})

test("CuttingEntryEditorPage defaults location to Manual Cutting, locks employee mapping, simplifies Subtotal, and removes Recent cutting dates", () => {
	const editorVue = readFileSync(
		new URL("../src/departments/work-entry/CuttingEntryEditorPage.vue", import.meta.url),
		"utf8",
	)
	assert.ok(editorVue.includes('const DEFAULT_CUTTING_LOCATION = "Manual Cutting"'))
	assert.ok(editorVue.includes('const CUTTING_LOCATION_OPTIONS = ['))
	assert.ok(editorVue.includes('{ label: "All locations", value: "" }'))
	assert.ok(editorVue.includes('{ label: "Manual Cutting", value: "Manual Cutting" }'))
	assert.ok(editorVue.includes('{ label: "Machine Cutting", value: "Machine Cutting" }'))
	assert.ok(editorVue.includes("const cuttingLocation = ref(DEFAULT_CUTTING_LOCATION)"))
	assert.ok(editorVue.includes("function normalizeCuttingLocation(val)"))
	assert.ok(editorVue.includes('input-id="we-cut-location"'))
	assert.ok(editorVue.includes('@change="onLocationChange"'))
	assert.ok(!editorVue.includes("Recent cutting dates:"))
	assert.ok(!editorVue.includes("we-avail-dates"))
	assert.ok(!editorVue.includes('label="Change"'))
	assert.ok(!editorVue.includes("unlinkCutter"))
	assert.ok(!editorVue.includes("WorkEntryEmployeeCombo"))
	assert.ok(editorVue.includes('<td colspan="3">Subtotal</td>'))
	assert.ok(!editorVue.includes("Subtotal ·"))
	assert.ok(editorVue.includes("const reqLocation = cuttingLocation.value"))
	assert.ok(editorVue.includes("fetchCuttingProduction(useDate, reqLocation)"))
	assert.ok(editorVue.includes('"YRP Daily Production"'))
	assert.ok(editorVue.includes("No piece-rate cutting production on {{ formatDdmmyyyy(appliedDate) }}"))
	assert.ok(editorVue.includes('"No piece-rate cutting production on this date."'))
})

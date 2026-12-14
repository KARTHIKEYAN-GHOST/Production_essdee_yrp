import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import test from "node:test"

import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"
import * as reportCellLink from "../src/components/reports/reportCellLink.js"
import { formatDate } from "../src/components/reports/reportUtils.js"
import * as auditUtils from "../src/departments/accounts/reports/auditPendingDashboardUtils.mjs"
import * as finishingReports from "../src/departments/finishing/reports/finishingReports.js"
import * as reportRequest from "../src/departments/finishing/reports/useReportRequest.js"
import * as linkTarget from "../src/utils/linkTarget.js"
import * as rowToggle from "../src/utils/rowToggle.js"

const ALL_DOCTYPES = [
	"Item",
	"SD YRP Lot",
	"Supplier",
	"YRP Goods Received Note",
	"SD YRP Finishing Plan",
	"SD YRP Finishing Plan Dispatch",
	"YRP Stock Entry",
	"YRP Process",
	"SD YRP GRN Rework Item",
]

const settle = async () => {
	for (let i = 0; i < 8; i++) await Vue.nextTick()
}
const textOf = (node) => [node.text, ...(node.children || []).map(textOf)].join(" ").replace(/\s+/g, " ").trim()
const linksIn = (root) => findNodes(root, (node) => node.type === "a")
const invokeClick = (node, event) => {
	const handler = node.props.onClick
	for (const fn of Array.isArray(handler) ? handler : [handler]) fn?.(event)
}
const stub = (type) => Vue.defineComponent({
	emits: ["generate", "reset", "update:modelValue", "dismiss"],
	setup(props, { slots, attrs, emit }) {
		return () => Vue.h(type, { ...attrs, onGenerate: () => emit("generate"), onReset: () => emit("reset") }, [
			slots.filters?.(),
			slots.metrics?.(),
			slots.default?.(),
		])
	},
})

function withEnvironment({ canRead = ALL_DOCTYPES, pathname = "/web/finishing/reports" } = {}, fn) {
	const previousWindow = globalThis.window
	const previousDocument = globalThis.document
	const previousLocation = globalThis.location
	globalThis.window = {
		innerWidth: 1280,
		addEventListener() {},
		removeEventListener() {},
		frappe: { boot: { user: { can_read: canRead } } },
	}
	globalThis.document = { activeElement: { focus() {} }, querySelector: () => null, querySelectorAll: () => [] }
	globalThis.location = { pathname }
	return Promise.resolve()
		.then(fn)
		.finally(() => {
			globalThis.window = previousWindow
			globalThis.document = previousDocument
			globalThis.location = previousLocation
		})
}

function routerModules(path = "/finishing/reports", pushed = []) {
	return {
		"vue-router": {
			useRoute: () => ({ path }),
			useRouter: () => ({ push: (route) => pushed.push(route) }),
		},
		"./reportCellLink.js": reportCellLink,
		"../../../components/reports/reportCellLink.js": reportCellLink,
		"../../utils/linkTarget.js": linkTarget,
	}
}

test("FinishingPackingDpr links lot and item via ReportDocumentLink and skips total rows", async () => {
	await withEnvironment({}, async () => {
		const component = loadComponent(resolve("frontend/src/departments/finishing/reports/FinishingPackingDpr.vue"), {
			...routerModules("/finishing/reports"),
			"primevue/checkbox": stub("checkbox"),
			"../../../api/finishing.js": {
				getPackingDpr: async () => ({
					data: [
						{ date: "2026-10-20", lot: "LOT-1", item: "STYLE-1", sizes: ["M"], size_qty: { M: 10 }, total_pieces: 10, pieces_per_box: 5, total_boxes: 2 },
						{ date: "2026-10-20", lot: "Total", item: "STYLE-TOTAL", sizes: ["M"], size_qty: { M: 10 }, total_pieces: 10, pieces_per_box: 5, total_boxes: 2, is_total_row: true },
					],
				}),
			},
			"../../../components/common/DateField.vue": stub("date-field"),
			"../../../components/documents/DocumentErrorDialog.vue": stub("error-dialog"),
			"../../../components/reports/ReportShell.vue": stub("report-shell"),
			"../../../components/reports/reportUtils.js": { formatDate, todayIso: () => "2026-10-20" },
			"../../cutting/reports/AsyncLinkMultiSelect.vue": stub("multi-select"),
			"../finishingViews.js": { formatQuantity: (v) => String(v ?? 0) },
			"./FinishingReportHeading.vue": stub("heading"),
			"./finishingReports.js": finishingReports,
			"./useReportRequest.js": reportRequest,
		})
		const root = mountComponent(component)
		findNodes(root, (node) => node.type === "report-shell")[0].props.onGenerate()
		await settle()
		assert.deepEqual(
			linksIn(root).map((link) => [textOf(link), link.props.href]),
			[
				["LOT-1", "/web/purchase/lots/LOT-1"],
				["STYLE-1", "/web/purchase/items/STYLE-1"],
			],
		)
	})
})

test("FinishingDispatchReport links lot and item via ReportDocumentLink and skips total rows", async () => {
	await withEnvironment({}, async () => {
		const component = loadComponent(resolve("frontend/src/departments/finishing/reports/FinishingDispatchReport.vue"), {
			...routerModules("/finishing/reports"),
			"../../../api/finishing.js": {
				getDispatchReport: async () => ({
					data: [
						{ lot: "LOT-2", item: "STYLE-2", sizes: ["L"], packed_qty: { L: 20 }, dispatched_qty: { L: 10 }, packed_total_boxes: 4, dispatched_total_boxes: 2, pieces_per_box: 5, packed_total_pieces: 20, dispatched_total_pieces: 10 },
						{ lot: "Total", item: "STYLE-TOTAL", sizes: ["L"], packed_qty: { L: 20 }, dispatched_qty: { L: 10 }, packed_total_boxes: 4, dispatched_total_boxes: 2, pieces_per_box: 5, packed_total_pieces: 20, dispatched_total_pieces: 10, is_total_row: true },
					],
				}),
			},
			"../../../components/common/DateField.vue": stub("date-field"),
			"../../../components/documents/DocumentErrorDialog.vue": stub("error-dialog"),
			"../../../components/reports/ReportShell.vue": stub("report-shell"),
			"../../../components/reports/reportUtils.js": { formatDate, firstDayOfMonthIso: () => "2026-10-01", todayIso: () => "2026-10-20" },
			"../../cutting/reports/AsyncLinkMultiSelect.vue": stub("multi-select"),
			"../finishingViews.js": { formatQuantity: (v) => String(v ?? 0) },
			"./FinishingReportHeading.vue": stub("heading"),
			"./finishingReports.js": finishingReports,
			"./useReportRequest.js": reportRequest,
		})
		const root = mountComponent(component)
		findNodes(root, (node) => node.type === "report-shell")[0].props.onGenerate()
		await settle()
		assert.deepEqual(
			linksIn(root).map((link) => [textOf(link), link.props.href]),
			[
				["LOT-2", "/web/purchase/lots/LOT-2"],
				["STYLE-2", "/web/purchase/items/STYLE-2"],
			],
		)
	})
})

test("FinishingIroningDpr links lot and item in the card heading", async () => {
	await withEnvironment({}, async () => {
		const component = loadComponent(resolve("frontend/src/departments/finishing/reports/FinishingIroningDpr.vue"), {
			...routerModules("/finishing/reports"),
			"primevue/checkbox": stub("checkbox"),
			"../../../api/finishing.js": {
				getIroningDpr: async () => ([
					{ date: "2026-10-20", lot: "LOT-3", item: "STYLE-3", primary_attributes: ["M"], rows: [{ s_no: 1, colour: "Black", M: 12, total_qty: 12 }] },
				]),
			},
			"../../../components/common/DateField.vue": stub("date-field"),
			"../../../components/documents/DocumentErrorDialog.vue": stub("error-dialog"),
			"../../../components/reports/ReportShell.vue": stub("report-shell"),
			"../../../components/reports/reportUtils.js": { formatDate, todayIso: () => "2026-10-20" },
			"../../cutting/reports/AsyncLinkMultiSelect.vue": stub("multi-select"),
			"../finishingViews.js": { formatQuantity: (v) => String(v ?? 0) },
			"./FinishingReportHeading.vue": stub("heading"),
			"./finishingReports.js": finishingReports,
			"./useReportRequest.js": reportRequest,
		})
		const root = mountComponent(component)
		findNodes(root, (node) => node.type === "report-shell")[0].props.onGenerate()
		await settle()
		const heading = findNodes(root, (node) => node.type === "h3" && node.props.class === "ironing-dpr__lot")[0]
		assert.deepEqual(
			linksIn(heading).map((link) => [textOf(link), link.props.href]),
			[
				["LOT-3", "/web/purchase/lots/LOT-3"],
				["STYLE-3", "/web/purchase/items/STYLE-3"],
			],
		)
	})
})

test("FinishingPlanReport links base and linked Link columns via reportColumnLinkTarget and skips excluded/total cells", async () => {
	await withEnvironment({}, async () => {
		const cols = [
			{ key: "base:item", kind: "base", fieldname: "item", label: "Style", fieldtype: "Link", options: "Item", width: 140, visible: true },
			{ key: "base:lot", kind: "base", fieldname: "lot", label: "Lot", fieldtype: "Link", options: "SD YRP Lot", width: 120, visible: true },
			{ key: "linked:lot.supplier", kind: "linked", fieldname: "supplier", source_column: "lot", target_field: "supplier", label: "Lot · Supplier", fieldtype: "Link", options: "Supplier", width: 140, visible: true },
			{ key: "linked:lot.process", kind: "linked", fieldname: "process", source_column: "lot", target_field: "process", label: "Lot · Process", fieldtype: "Link", options: "YRP Process", width: 140, visible: true },
			{ key: "base:cut_qty", kind: "base", fieldname: "cut_qty", label: "Cut Qty", fieldtype: "Int", width: 100, visible: true },
		]
		const reportRows = [
			{ item: "STYLE-FP", lot: "LOT-FP", __linked: { "linked:lot.supplier": "SUP-1", "linked:lot.process": "Ironing" }, cut_qty: 50 },
			{ item: "Total", lot: "LOT-TOT", __linked: { "linked:lot.supplier": "SUP-TOT", "linked:lot.process": "Ironing" }, cut_qty: 50, is_total_row: true },
		]
		const component = loadComponent(resolve("frontend/src/departments/finishing/reports/FinishingPlanReport.vue"), {
			...routerModules("/finishing/reports"),
			"../../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
			"../../../composables/useInlineFilters.js": {
				useInlineFilters: (rows) => ({ filteredRows: rows, matchingIndices: Vue.computed(() => []) }),
			},
			"../../../composables/useReportColumns.js": {
				useReportColumns: () => ({
					columns: Vue.ref(cols),
					displayColumns: Vue.ref(cols),
					rows: Vue.ref(reportRows),
					linkSources: Vue.ref({}),
					fieldsBySource: Vue.ref({}),
					hasLinkedColumns: Vue.ref(true),
					layoutError: Vue.ref(""),
					loadLayout() {},
					loadFieldOptions: async () => [],
					applyLayout() {},
					saveLayout: async () => {},
					resetLayout: async () => {},
					cellAlign: () => "report-align-left",
					cellValue: (row, col) => (col.kind === "linked" ? row.__linked?.[col.key] : row[col.fieldname]),
				}),
			},
			"../../../composables/useWebReport.js": {
				useWebReport: () => ({
					state: Vue.ref("ready"),
					sourceColumns: Vue.ref([]),
					sourceRows: Vue.ref([]),
					job: Vue.ref(null),
					generatedAt: Vue.ref(""),
					reused: Vue.ref(false),
					error: Vue.ref(""),
					activeFilters: Vue.ref(null),
					trackingStartedAt: Vue.ref(null),
					loading: Vue.ref(false),
					isBusy: Vue.ref(false),
					generated: Vue.ref(true),
					isBackgroundResult: Vue.ref(false),
					statusOnly: Vue.ref(false),
					generate: async () => {},
					filtersChanged() {},
					clear() {},
					download() {},
				}),
			},
			"../../../components/common/LinkField.vue": stub("link-field"),
			"../../../components/reports/ReportColumnPicker.vue": stub("column-picker"),
			"../../../components/reports/ReportFilterRow.vue": stub("filter-row"),
			"../../../components/reports/reportFilterState.js": { finishingPlanFormFilters: () => ({}) },
			"../../../components/reports/ReportRunStatus.vue": stub("run-status"),
			"../../../components/reports/ReportShell.vue": stub("report-shell"),
			"../../../components/reports/reportExport.js": { deskExportSource: () => ({}) },
			"../finishingViews.js": { formatQuantity: (v) => String(v ?? 0) },
			"./FinishingReportHeading.vue": stub("heading"),
			"./finishingReports.js": finishingReports,
		})
		const root = mountComponent(component)
		await settle()
		assert.deepEqual(
			linksIn(root).map((link) => [textOf(link), link.props.href]),
			[
				["STYLE-FP", "/web/purchase/items/STYLE-FP"],
				["LOT-FP", "/web/purchase/lots/LOT-FP"],
				["SUP-1", "/web/merch/suppliers/SUP-1"],
			],
		)
	})
})

test("FinishingSeriesTable links GRN, lot, item without linking series or toggling rows, and FinishingRejectionReport drops RelatedDocumentWorkspaceDialog", async () => {
	const pushed = []
	await withEnvironment({}, async () => {
		const table = loadComponent(resolve("frontend/src/departments/finishing/components/FinishingSeriesTable.vue"), {
			...routerModules("/finishing/reports", pushed),
			"../../../components/reports/reportUtils.js": { formatDate: (v) => v },
			"../../../utils/rowToggle.js": rowToggle,
			"../finishingViews.js": { formatQuantity: (v) => String(v) },
		})
		const toggled = []
		const rows = [{
			series: "RW-001",
			colour: "Navy",
			total: 5,
			values: { Stain: 5 },
			detail: { grn_number: "GRN-1", lot: "LOT-4", item: "STYLE-4", date: "2026-10-20" },
		}]
		const root = mountComponent(table, { rows, types: ["Stain"], onToggle: (s) => toggled.push(s) })
		const links = linksIn(root)
		assert.deepEqual(
			links.map((link) => [textOf(link), link.props.href]),
			[
				["GRN-1", "/web/finishing/goods-received-notes/GRN-1"],
				["LOT-4", "/web/purchase/lots/LOT-4"],
				["STYLE-4", "/web/purchase/items/STYLE-4"],
			],
		)
		// Verify series is not linked
		assert.ok(!links.some((link) => textOf(link) === "RW-001"))

		// Verify left-click stops propagation and uses SPA push, and Ctrl+click opens in new tab
		let stopped = false
		let prevented = false
		invokeClick(links[0], {
			button: 0,
			ctrlKey: false,
			metaKey: false,
			shiftKey: false,
			altKey: false,
			stopPropagation() { stopped = true },
			preventDefault() { prevented = true },
		})
		assert.equal(stopped, true)
		assert.equal(prevented, true)
		assert.deepEqual(pushed, ["/finishing/goods-received-notes/GRN-1"])
		assert.deepEqual(toggled, [])

		let ctrlPrevented = false
		let ctrlStopped = false
		invokeClick(links[0], {
			button: 0,
			ctrlKey: true,
			metaKey: false,
			shiftKey: false,
			altKey: false,
			stopPropagation() { ctrlStopped = true },
			preventDefault() { ctrlPrevented = true },
		})
		assert.equal(ctrlStopped, true)
		assert.equal(ctrlPrevented, false)
		assert.deepEqual(pushed, ["/finishing/goods-received-notes/GRN-1"])
	})

	const rejectionSource = readFileSync(resolve("frontend/src/departments/finishing/reports/FinishingRejectionReport.vue"), "utf8")
	assert.doesNotMatch(rejectionSource, /RelatedDocumentWorkspaceDialog/)
	assert.doesNotMatch(rejectionSource, /open-grn|openGrn/)
})

test("FinishingReworkCompletion links lot in the report heading and keeps process plain text", async () => {
	await withEnvironment({}, async () => {
		const component = loadComponent(resolve("frontend/src/departments/finishing/reports/FinishingReworkCompletion.vue"), {
			...routerModules("/finishing/reports"),
			"../../../api/finishing.js": {
				getReworkCompletion: async () => ({
					primary_values: ["M"],
					types: ["Stain"],
					data: {
						Red: { values: { M: { Stain: 4 } }, type_wise_total: { Stain: 4 }, size_wise_total: { M: 4 }, colour_total: { total: 4 } },
					},
				}),
			},
			"../../../components/common/LinkField.vue": Vue.defineComponent({
				props: ["label", "modelValue"],
				emits: ["update:modelValue"],
				setup: (props, { emit }) => () => Vue.h("link-field", { label: props.label, onSet: (v) => emit("update:modelValue", v) }),
			}),
			"../../../components/documents/DocumentErrorDialog.vue": stub("error-dialog"),
			"../../../components/reports/ReportShell.vue": stub("report-shell"),
			"../finishingViews.js": { formatQuantity: (v) => String(v ?? 0) },
			"./useReportRequest.js": reportRequest,
		})
		const root = mountComponent(component)
		const fields = findNodes(root, (node) => node.type === "link-field")
		fields.find((f) => f.props.label === "Lot").props.onSet("LOT-5")
		fields.find((f) => f.props.label === "Process").props.onSet("Ironing")
		findNodes(root, (node) => node.type === "report-shell")[0].props.onGenerate()
		await settle()
		assert.deepEqual(
			linksIn(root).map((link) => [textOf(link), link.props.href]),
			[["LOT-5", "/web/purchase/lots/LOT-5"]],
		)
		assert.ok(textOf(root).includes("Ironing"))
	})
})

test("AuditPendingFinishingPlans links master, detail header, and dispatch modal documents in Web and Desk modes", async () => {
	const plans = [
		{
			name: "FP-A",
			lot: "LOT-A",
			item: "STYLE-A",
			fp_status: "Dispatched",
			age_days: 18,
			status_since: "2026-05-15",
			total_cut: 100,
			sewing_received: 90,
			packed: 80,
			dispatch_history: [
				{ source_doctype: "SD YRP Finishing Plan Dispatch", source_name: "FPD-1", stock_entry: "STE-1", posting_date: "2026-05-15", boxes: 2, pieces: 20 },
				{ source_doctype: "SD YRP Finishing Plan", source_name: "FP-A", stock_entry: "STE-9", posting_date: "2026-05-16", boxes: 1, pieces: 10 },
			],
		},
	]
	const api = {
		getAuditPendingDashboard: async () => ({ plans, summary: { overdue: 1, dispatched: 1, oldest_days: 18 }, as_of: "2026-10-20" }),
		getAuditPendingBreakdown: async () => ({ parts: [] }),
		getAuditPendingDispatchDetail: async (_plan, history) => ({
			document: history.source_doctype === "SD YRP Finishing Plan Dispatch" ? history.source_name : history.stock_entry,
			finishing_plan: "FP-A",
			posting_date: history.posting_date,
			destination: "WH-1",
			item_detail: "STYLE-A",
			operator: "Admin",
			total_dispatched: history.pieces,
			rows: [],
			totals: { boxes: history.boxes, pieces: history.pieces },
		}),
	}

	// 1. Web mode
	await withEnvironment({ pathname: "/web/accounts/reports" }, async () => {
		const pushed = []
		const component = loadComponent(resolve("frontend/src/departments/accounts/reports/AuditPendingFinishingPlans.vue"), {
			vue: { ...Vue, vModelSelect: {}, vModelCheckbox: {} },
			...routerModules("/accounts/reports", pushed),
			"../../../components/reports/ReportShell.vue": stub("report-shell"),
			"../../../components/reports/reportUtils.js": { formatDate },
			"../../../api/accounts.js": api,
			"./auditPendingDashboardUtils.mjs": auditUtils,
		})
		const root = mountComponent(component)
		await settle()

		// Master + Detail header links
		const initialLinks = linksIn(root).map((link) => [textOf(link), link.props.href])
		assert.deepEqual(initialLinks, [
			["STYLE-A", "/web/purchase/items/STYLE-A"],
			["LOT-A", "/web/purchase/lots/LOT-A"],
			["FP-A", "/web/finishing/plans/FP-A"],
			["STYLE-A", "/web/purchase/items/STYLE-A"],
			["LOT-A", "/web/purchase/lots/LOT-A"],
			["FP-A", "/web/finishing/plans/FP-A"],
		])

		// Open Finishing Plan Dispatch modal
		const historyRows = findNodes(root, (node) => node.type === "tr" && node.props.class === "history-row")
		historyRows[0].props.onClick()
		await settle()
		const modal = findNodes(root, (node) => node.props.role === "dialog")[0]
		assert.deepEqual(
			linksIn(modal).map((link) => [textOf(link), link.props.href]),
			[
				["FPD-1", "/web/finishing/dispatches/FPD-1"],
				["FP-A", "/web/finishing/plans/FP-A"],
			],
		)

		// Open legacy YRP Stock Entry dispatch modal
		findNodes(root, (node) => node.type === "button" && node.props.class === "modal-close")[0].props.onClick()
		await settle()
		historyRows[1].props.onClick()
		await settle()
		const steModal = findNodes(root, (node) => node.props.role === "dialog")[0]
		assert.deepEqual(
			linksIn(steModal).map((link) => [textOf(link), link.props.href]),
			[
				["STE-9", "/web/fabric-store/stock-transfers?operation=stock_entry&name=STE-9"],
				["FP-A", "/web/finishing/plans/FP-A"],
			],
		)
		root.__vue_app__.unmount()
	})

	// 2. Desk mode (no vue-router installed)
	await withEnvironment({ pathname: "/app/audit-pending-finishing-plans" }, async () => {
		const component = loadComponent(resolve("frontend/src/departments/accounts/reports/AuditPendingFinishingPlans.vue"), {
			vue: { ...Vue, vModelSelect: {}, vModelCheckbox: {} },
			"vue-router": { useRoute: () => undefined, useRouter: () => undefined },
			"./reportCellLink.js": reportCellLink,
			"../../utils/linkTarget.js": linkTarget,
			"../../../components/reports/ReportShell.vue": stub("report-shell"),
			"../../../components/reports/reportUtils.js": { formatDate },
			"../../../api/accounts.js": api,
			"./auditPendingDashboardUtils.mjs": auditUtils,
		})
		const root = mountComponent(component, { desk: true })
		await settle()
		const planLink = linksIn(root).find((link) => link.props.href === "/web/finishing/plans/FP-A")
		assert.ok(planLink, "renders finishing plan link in Desk mode")
		let prevented = false
		let stopped = false
		invokeClick(planLink, { button: 0, stopPropagation() { stopped = true }, preventDefault() { prevented = true } })
		assert.equal(stopped, true)
		assert.equal(prevented, false, "Desk mode allows native browser navigation when vue-router is absent")
		root.__vue_app__.unmount()
	})
})

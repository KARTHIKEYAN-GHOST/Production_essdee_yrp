import assert from "node:assert/strict"
import { resolve } from "node:path"
import test from "node:test"
import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"
import * as reportCellLink from "../src/components/reports/reportCellLink.js"
import * as reportColumns from "../src/composables/reportColumns.js"
import * as incrementalRows from "../src/composables/useIncrementalRows.js"
import * as inlineFilters from "../src/composables/useInlineFilters.js"
import * as blocks from "../src/departments/planning/reports/inhouseQuantityBlocks.js"
import * as pendingAnnotations from "../src/departments/planning/reports/processPendingAnnotations.js"
import * as reportFilters from "../src/departments/planning/reports/productionReportFilters.js"
import * as supplierPending from "../src/departments/planning/reports/supplierPending.js"
import * as merchWip from "../src/departments/merch/reports/workInProgress.js"

const tick = async () => { for (let i = 0; i < 4; i += 1) { await new Promise((done) => setImmediate(done)); await Vue.nextTick() } }
const textOf = (node) => node.type === "comment" ? "" : (node.text || "") + node.children.map(textOf).join("")
const stub = (name = "div") => Vue.defineComponent({
	inheritAttrs: false,
	setup: (_, { slots, attrs }) => () => Vue.h(name, attrs, [slots.filters?.(), slots.default?.()]),
})
const docLinkStub = Vue.defineComponent({
	props: { doctype: String, name: [String, Number], label: [String, Number], currentPath: String, stopPropagation: Boolean },
	setup: (props, { slots }) => () => Vue.h("doc-link", { ...props }, slots.default ? slots.default() : String(props.label ?? props.name ?? "")),
})
const routerLinkStub = Vue.defineComponent({
	props: { to: [String, Object] },
	setup: (props, { slots, attrs }) => () => Vue.h("router-link", { ...attrs, to: props.to }, slots.default?.()),
})

function loadPlanningTable(routePath = "/planning/reports") {
	return loadComponent(resolve("frontend/src/departments/planning/reports/PlanningReportTable.vue"), {
		"vue-router": { RouterLink: routerLinkStub, useRoute: () => ({ path: routePath }) },
		"primevue/button": (props) => Vue.h("button", props),
		"../../../components/reports/ReportDocumentLink.vue": docLinkStub,
		"../../../components/reports/reportCellLink.js": reportCellLink,
		"../../../composables/useIncrementalRows.js": incrementalRows,
		"../../../composables/useInlineFilters.js": inlineFilters,
		"../../../composables/reportColumns.js": reportColumns,
	})
}

function docLinks(root) {
	return findNodes(root, (node) => node.type === "doc-link").map((node) => ({
		doctype: node.props.doctype,
		name: node.props.name,
		label: node.props.label,
		text: textOf(node),
	}))
}

test("PlanningReportTable links Link columns, linked columns, single and multi cellDocument targets, styles cellLink, and skips excluded DocTypes and totals", () => {
	const table = loadPlanningTable("/merch/reports")
	const columns = [
		{ key: "base:work_order", fieldname: "work_order", label: "Work Order", fieldtype: "Link", options: "YRP Work Order", width: 140 },
		{ key: "base:process_name", fieldname: "process_name", label: "Process", fieldtype: "Link", options: "YRP Process", width: 120 },
		{ key: "base:supplier", fieldname: "supplier", label: "Suppliers", fieldtype: "Data", width: 160 },
		{ key: "base:metric", fieldname: "metric", label: "Metric", fieldtype: "Float", width: 100 },
		{ key: "linked:lot:production_order", kind: "linked", source_column: "lot", target_field: "production_order", fieldname: "production_order", label: "Lot · PPO", fieldtype: "Link", options: "YRP Production Order", width: 140 },
	]
	const rows = [
		{
			work_order: "WO-1",
			process_name: "Sewing",
			supplier: "Unit A, Unit B",
			supplier_links: [{ id: "SUP-1", label: "Unit A" }, { id: "SUP-2", label: "Unit B" }],
			metric: 42,
			__linked: { lot: { production_order: "PPO-1" } },
		},
		{
			work_order: "Total",
			process_name: "",
			supplier: "Total",
			supplier_links: [{ id: "SUP-1", label: "Unit A" }],
			metric: 42,
			is_total_row: true,
		},
	]
	const root = mountComponent(table, {
		title: "Test Report",
		columns,
		rows,
		cellAlign: () => "",
		cellValue: (row, col) => col.kind === "linked" ? row.__linked?.[col.source_column]?.[col.target_field] : row[col.fieldname],
		formattedCell: (col, row) => String((col.kind === "linked" ? row.__linked?.[col.source_column]?.[col.target_field] : row[col.fieldname]) ?? ""),
		cellLink: (col, row) => col.fieldname === "metric" && !row.is_total_row ? { path: "/merch/reports", query: { report: "inhouse-quantity" } } : "",
		cellDocument: (col, row) => col.fieldname === "supplier" ? row.supplier_links.map((s) => ({ doctype: "Supplier", name: s.id, label: s.label })) : null,
	})
	try {
		const links = docLinks(root)
		assert.deepEqual(links, [
			{ doctype: "YRP Work Order", name: "WO-1", label: "WO-1", text: "WO-1" },
			{ doctype: "Supplier", name: "SUP-1", label: "Unit A", text: "Unit A" },
			{ doctype: "Supplier", name: "SUP-2", label: "Unit B", text: "Unit B" },
			{ doctype: "YRP Production Order", name: "PPO-1", label: "PPO-1", text: "PPO-1" },
		])
		const supplierCell = findNodes(root, (node) => node.type === "td" && textOf(node) === "Unit A, Unit B")
		assert.equal(supplierCell.length, 1, "multi-document cell renders comma-separated links")
		const routerLinks = findNodes(root, (node) => node.type === "router-link")
		assert.equal(routerLinks.length, 1)
		assert.match(String(routerLinks[0].props.class || ""), /planning-report-link/)
		const totalRow = findNodes(root, (node) => node.type === "tr" && String(node.props.class || "").includes("report-total-row"))[0]
		assert.equal(findNodes(totalRow, (node) => node.type === "doc-link" || node.type === "router-link").length, 0)
	} finally { root.__vue_app__.unmount() }
})

test("progressCellLink uses the current department reports path and skips total rows", () => {
	const row = { lot: "LOT-1", process_links: { sewing_sent: "Sewing" } }
	const col = { fieldname: "sewing_sent" }
	assert.deepEqual(reportFilters.progressCellLink(col, row, "/planning/reports"), {
		path: "/planning/reports", query: { report: "inhouse-quantity", lot: "LOT-1", process: "Sewing" },
	})
	assert.deepEqual(reportFilters.progressCellLink(col, row, "/merch/reports"), {
		path: "/merch/reports", query: { report: "inhouse-quantity", lot: "LOT-1", process: "Sewing" },
	})
	assert.deepEqual(reportFilters.progressCellLink(col, row, "/web/merch-purchase/reports"), {
		path: "/merch-purchase/reports", query: { report: "inhouse-quantity", lot: "LOT-1", process: "Sewing" },
	})
	assert.deepEqual(reportFilters.progressCellLink(col, row), {
		path: "/planning/reports", query: { report: "inhouse-quantity", lot: "LOT-1", process: "Sewing" },
	})
	assert.equal(reportFilters.progressCellLink(col, { ...row, is_total_row: true }, "/merch/reports"), "")
})

test("InhouseQuantityReport links header item and supplier rows via supplier_id", async () => {
	const table = loadPlanningTable("/planning/reports")
	const columns = [
		{ key: "number", fieldname: "number", label: "S.No", fieldtype: "Int", width: 60 },
		{ key: "colour", fieldname: "colour", label: "Colour", fieldtype: "Data", width: 100 },
		{ key: "supplier", fieldname: "supplier", label: "Supplier", fieldtype: "Data", width: 140 },
		{ key: "type", fieldname: "type", label: "Type", fieldtype: "Data", width: 100 },
	]
	const rows = [
		{ number: 1, colour: "Red", supplier: "Unit Alpha", supplier_id: "SUP-A", type: "Delivered" },
		{ number: 1, colour: "Red", supplier: "Unit Alpha", supplier_id: "SUP-A", type: "Received" },
		{ number: 1, colour: "Red", supplier: "Unit Alpha", supplier_id: "SUP-A", type: "Difference" },
		{ colour: "Total", type: "Delivered", is_total_row: true },
	]
	const component = loadComponent(resolve("frontend/src/departments/planning/reports/InhouseQuantityReport.vue"), {
		"primevue/button": () => null,
		"vue-router": { useRoute: () => Vue.reactive({ path: "/planning/reports", query: {} }) },
		"../../../components/reports/ReportDocumentLink.vue": docLinkStub,
		"../../../components/reports/ReportShell.vue": stub("shell"),
		"../../../components/reports/ReportRunStatus.vue": () => null,
		"../../../composables/useWebReport.js": { useWebReport: () => ({
			sourceColumns: Vue.ref(columns), sourceRows: Vue.ref(rows), activeFilters: Vue.ref(null),
			payload: Vue.ref({ summary: { item: "STYLE-100" } }), generated: Vue.ref(true),
			filtersChanged() {}, clear() {}, generate() {},
		}) },
		"./PlanningReportTable.vue": table,
		"./usePlanningQuantityColumns.js": { usePlanningQuantityColumns: (_k, cols, r) => ({
			columns: cols, rows: r, cellAlign: () => "", formattedCell: (col, row) => String(row[col.fieldname] ?? ""),
		}) },
		"../../../components/common/LinkField.vue": () => null,
		"./productionReportFilters.js": reportFilters,
		"./inhouseQuantityBlocks.js": blocks,
	})
	const root = mountComponent(component)
	try {
		await tick()
		assert.deepEqual(docLinks(root), [
			{ doctype: "Item", name: "STYLE-100", label: undefined, text: "STYLE-100" },
			{ doctype: "Supplier", name: "SUP-A", label: "Unit Alpha", text: "Unit Alpha" },
		])
	} finally { root.__vue_app__.unmount() }
})

test("ColourWiseDiffReport links header item and multiple suppliers per row", async () => {
	const table = loadPlanningTable("/planning/reports")
	const columns = [
		{ key: "colour", fieldname: "colour", label: "Colour", fieldtype: "Data", width: 100 },
		{ key: "supplier", fieldname: "supplier", label: "Supplier", fieldtype: "Data", width: 160 },
		{ key: "process", fieldname: "process", label: "Process", fieldtype: "Data", width: 120 },
	]
	const rows = [
		{
			colour: "Red",
			supplier: "Unit A,Unit B",
			supplier_links: [{ id: "SUP-1", label: "Unit A" }, { id: "SUP-2", label: "Unit B" }],
			process: "Sewing Sent",
		},
		{ colour: "Red", supplier: "", supplier_links: [], process: "Order Qty" },
	]
	const component = loadComponent(resolve("frontend/src/departments/planning/reports/ColourWiseDiffReport.vue"), {
		"../../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
		"primevue/button": () => null,
		"../../../components/common/LinkField.vue": () => null,
		"../../../components/reports/ReportDocumentLink.vue": docLinkStub,
		"../../../components/reports/ReportShell.vue": stub("shell"),
		"../../../components/reports/ReportRunStatus.vue": () => null,
		"../../../composables/useWebReport.js": { useWebReport: () => ({
			sourceColumns: Vue.ref(columns), sourceRows: Vue.ref(rows), activeFilters: Vue.ref(null),
			payload: Vue.ref({ summary: { item: "STYLE-DIFF" } }), generated: Vue.ref(true),
			filtersChanged() {}, clear() {}, generate() {},
		}) },
		"./PlanningReportTable.vue": table,
		"./OrderedProcessSelect.vue": () => null,
		"./usePlanningQuantityColumns.js": { usePlanningQuantityColumns: (_k, cols, r) => ({
			columns: cols, rows: r, cellAlign: () => "", formattedCell: (col, row) => String(row[col.fieldname] ?? ""),
		}) },
		"./productionReportFilters.js": reportFilters,
	})
	const root = mountComponent(component)
	try {
		await tick()
		assert.deepEqual(docLinks(root), [
			{ doctype: "Item", name: "STYLE-DIFF", label: undefined, text: "STYLE-DIFF" },
			{ doctype: "Supplier", name: "SUP-1", label: "Unit A", text: "Unit A" },
			{ doctype: "Supplier", name: "SUP-2", label: "Unit B", text: "Unit B" },
		])
	} finally { root.__vue_app__.unmount() }
})

test("WorkOrderPendingReport links production_order, work_order, lot, supplier_name, item_name, item_variant and excludes process_name", async () => {
	const table = loadPlanningTable("/planning/reports")
	const columns = [
		{ key: "production_order", fieldname: "production_order", label: "Production Order", fieldtype: "Link", options: "YRP Production Order", width: 140 },
		{ key: "work_order", fieldname: "work_order", label: "Work Order", fieldtype: "Link", options: "YRP Work Order", width: 140 },
		{ key: "lot", fieldname: "lot", label: "Lot", fieldtype: "Link", options: "SD YRP Lot", width: 120 },
		{ key: "process_name", fieldname: "process_name", label: "Process", fieldtype: "Link", options: "YRP Process", width: 120 },
		{ key: "supplier_name", fieldname: "supplier_name", label: "Supplier", fieldtype: "Data", width: 140 },
		{ key: "item_name", fieldname: "item_name", label: "Item", fieldtype: "Data", width: 140 },
		{ key: "item_variant", fieldname: "item_variant", label: "Item Variant", fieldtype: "Link", options: "Item", width: 160 },
	]
	const rows = [{
		production_order: "PPO-9", work_order: "WO-9", lot: "LOT-9", process_name: "Stitching",
		supplier: "SUP-9", supplier_name: "Nine Sewing", item: "STYLE-9", item_name: "Polo Nine", item_variant: "STYLE-9-M-RED",
	}]
	const component = loadComponent(resolve("frontend/src/departments/planning/reports/WorkOrderPendingReport.vue"), {
		"../../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
		"primevue/select": () => null,
		"../../../components/common/DateField.vue": () => null,
		"../../../components/reports/ReportShell.vue": stub("shell"),
		"../../../components/reports/ReportRunStatus.vue": () => null,
		"../../../components/reports/ReportColumnPicker.vue": () => null,
		"../../../composables/useWebReport.js": { useWebReport: () => ({
			sourceColumns: Vue.ref(columns), sourceRows: Vue.ref(rows), activeFilters: Vue.ref(null),
			reportSummary: Vue.ref([]), generated: Vue.ref(true), filtersChanged() {}, clear() {}, generate() {},
		}) },
		"./PlanningReportTable.vue": table,
		"./usePlanningReportColumns.js": { usePlanningReportColumns: (_k, cols, r) => ({
			columns: cols, displayColumns: cols, rows: r, linkSources: Vue.ref([]), fieldsBySource: Vue.ref({}),
			hasLinkedColumns: Vue.ref(false), layoutError: Vue.ref(""), pickerVisible: Vue.ref(false),
			cellAlign: () => "", cellValue: (row, col) => row[col.fieldname], formattedCell: (col, row) => String(row[col.fieldname] ?? ""),
		}) },
		"../../cutting/reports/AsyncLinkMultiSelect.vue": () => null,
		"./productionReportFilters.js": reportFilters,
	})
	const root = mountComponent(component)
	try {
		await tick()
		assert.deepEqual(docLinks(root), [
			{ doctype: "YRP Production Order", name: "PPO-9", label: "PPO-9", text: "PPO-9" },
			{ doctype: "YRP Work Order", name: "WO-9", label: "WO-9", text: "WO-9" },
			{ doctype: "SD YRP Lot", name: "LOT-9", label: "LOT-9", text: "LOT-9" },
			{ doctype: "Supplier", name: "SUP-9", label: "Nine Sewing", text: "Nine Sewing" },
			{ doctype: "Item", name: "STYLE-9", label: "Polo Nine", text: "Polo Nine" },
			{ doctype: "Item", name: "STYLE-9-M-RED", label: "STYLE-9-M-RED", text: "STYLE-9-M-RED" },
		])
	} finally { root.__vue_app__.unmount() }
})

test("WorkOrderReport and DispatchPercentageReport automatically link Link columns and supplier_name while excluding process_name", async () => {
	const table = loadPlanningTable("/planning/reports")
	const woCols = [
		{ key: "work_order", fieldname: "work_order", label: "Work Order", fieldtype: "Link", options: "YRP Work Order", width: 140 },
		{ key: "supplier", fieldname: "supplier", label: "Supplier", fieldtype: "Link", options: "Supplier", width: 140 },
		{ key: "supplier_name", fieldname: "supplier_name", label: "Supplier Name", fieldtype: "Data", width: 140 },
		{ key: "lot", fieldname: "lot", label: "Lot", fieldtype: "Link", options: "SD YRP Lot", width: 120 },
		{ key: "item", fieldname: "item", label: "Item", fieldtype: "Link", options: "Item", width: 140 },
		{ key: "process_name", fieldname: "process_name", label: "Process", fieldtype: "Link", options: "YRP Process", width: 120 },
	]
	const woRows = [{ work_order: "WO-1", supplier: "SUP-1", supplier_name: "Unit One", lot: "LOT-1", item: "STYLE-1", process_name: "Sewing" }]
	const woRoot = mountComponent(loadComponent(resolve("frontend/src/departments/planning/reports/WorkOrderReport.vue"), {
		"../../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
		"primevue/select": () => null,
		"../../../components/common/DateField.vue": () => null,
		"../../../components/common/LinkField.vue": () => null,
		"../../../components/reports/ReportShell.vue": stub("shell"),
		"../../../components/reports/ReportRunStatus.vue": () => null,
		"../../../components/reports/ReportColumnPicker.vue": () => null,
		"../../../composables/useWebReport.js": { useWebReport: () => ({
			sourceColumns: Vue.ref(woCols), sourceRows: Vue.ref(woRows), activeFilters: Vue.ref(null),
			generated: Vue.ref(true), filtersChanged() {}, clear() {}, generate() {},
		}) },
		"./PlanningReportTable.vue": table,
		"./usePlanningReportColumns.js": { usePlanningReportColumns: (_k, cols, r) => ({
			columns: cols, displayColumns: cols, rows: r, linkSources: Vue.ref([]), fieldsBySource: Vue.ref({}),
			hasLinkedColumns: Vue.ref(false), layoutError: Vue.ref(""), pickerVisible: Vue.ref(false),
			cellAlign: () => "", cellValue: (row, col) => row[col.fieldname], formattedCell: (col, row) => String(row[col.fieldname] ?? ""),
		}) },
		"./productionReportFilters.js": reportFilters,
	}))
	try {
		await tick()
		assert.deepEqual(docLinks(woRoot), [
			{ doctype: "YRP Work Order", name: "WO-1", label: "WO-1", text: "WO-1" },
			{ doctype: "Supplier", name: "SUP-1", label: "SUP-1", text: "SUP-1" },
			{ doctype: "Supplier", name: "SUP-1", label: "Unit One", text: "Unit One" },
			{ doctype: "SD YRP Lot", name: "LOT-1", label: "LOT-1", text: "LOT-1" },
			{ doctype: "Item", name: "STYLE-1", label: "STYLE-1", text: "STYLE-1" },
		])
	} finally { woRoot.__vue_app__.unmount() }

	const dpCols = [
		{ key: "date", fieldname: "date", label: "Date", fieldtype: "Date", width: 100 },
		{ key: "lot", fieldname: "lot", label: "Lot", fieldtype: "Link", options: "SD YRP Lot", width: 120 },
		{ key: "stock_entry", fieldname: "stock_entry", label: "Stock Entry", fieldtype: "Link", options: "YRP Stock Entry", width: 140 },
		{ key: "item", fieldname: "item", label: "Item", fieldtype: "Link", options: "Item", width: 140 },
	]
	const dpRows = [{ date: "2026-04-01", lot: "LOT-D", stock_entry: "STE-D", item: "STYLE-D" }]
	const dpRoot = mountComponent(loadComponent(resolve("frontend/src/departments/planning/reports/DispatchPercentageReport.vue"), {
		"../../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
		"primevue/button": () => null,
		"primevue/select": () => null,
		"primevue/dialog": () => null,
		"primevue/inputnumber": () => null,
		"primevue/textarea": () => null,
		"../../../components/reports/ReportShell.vue": stub("shell"),
		"../../../components/reports/ReportRunStatus.vue": () => null,
		"../../../components/reports/ReportColumnPicker.vue": () => null,
		"../../../composables/useWebReport.js": { useWebReport: () => ({
			sourceColumns: Vue.ref(dpCols), sourceRows: Vue.ref(dpRows), activeFilters: Vue.ref(null),
			generated: Vue.ref(true), filtersChanged() {}, clear() {}, generate() {},
		}) },
		"./PlanningReportTable.vue": table,
		"./usePlanningReportColumns.js": { usePlanningReportColumns: (_k, cols, r) => ({
			columns: cols, displayColumns: cols, rows: r, linkSources: Vue.ref([]), fieldsBySource: Vue.ref({}),
			hasLinkedColumns: Vue.ref(false), layoutError: Vue.ref(""), pickerVisible: Vue.ref(false),
			cellAlign: () => "", cellValue: (row, col) => row[col.fieldname], formattedCell: (col, row) => String(row[col.fieldname] ?? ""),
		}) },
		"../../cutting/reports/AsyncLinkMultiSelect.vue": () => null,
		"./productionReportFilters.js": reportFilters,
	}))
	try {
		await tick()
		assert.deepEqual(docLinks(dpRoot), [
			{ doctype: "SD YRP Lot", name: "LOT-D", label: "LOT-D", text: "LOT-D" },
			{ doctype: "YRP Stock Entry", name: "STE-D", label: "STE-D", text: "STE-D" },
			{ doctype: "Item", name: "STYLE-D", label: "STYLE-D", text: "STYLE-D" },
		])
	} finally { dpRoot.__vue_app__.unmount() }
})

test("ProcessPendingReport links lot and item via ReportDocumentLink and skips total rows", async () => {
	const table = loadPlanningTable("/merch/reports")
	const columns = [
		{ key: "item", fieldname: "item", label: "Item", fieldtype: "Data", width: 140 },
		{ key: "lot", fieldname: "lot", label: "Lot", fieldtype: "Link", options: "SD YRP Lot", width: 120 },
	]
	const rows = [
		{ item: "STYLE-1", lot: "LOT-1" },
		{ item: "Total", lot: "", is_total_row: true },
	]
	const component = loadComponent(resolve("frontend/src/departments/planning/reports/ProcessPendingReport.vue"), {
		"../../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
		"primevue/select": () => null,
		"../../../api/frappe.js": { callMethod: async () => ({ process: "Sewing" }) },
		"../../../components/reports/ReportShell.vue": stub("shell"),
		"../../../components/reports/ReportRunStatus.vue": () => null,
		"../../../composables/useWebReport.js": { useWebReport: () => ({
			sourceColumns: Vue.ref(columns), sourceRows: Vue.ref(rows), activeFilters: Vue.ref(null),
			reportSummary: Vue.ref([]), generated: Vue.ref(true), filtersChanged() {}, clear() {}, generate() {},
		}) },
		"./PlanningReportTable.vue": table,
		"./processPendingAnnotations.js": pendingAnnotations,
		"./usePlanningQuantityColumns.js": { usePlanningQuantityColumns: (_k, cols, r) => ({
			columns: cols, rows: r, cellAlign: () => "", formattedCell: (col, row) => String(row[col.fieldname] ?? ""),
		}) },
		"../../../components/common/LinkField.vue": () => null,
		"../../../components/common/WorkspaceLoadError.vue": () => null,
		"../../cutting/reports/AsyncLinkMultiSelect.vue": () => null,
		"./productionReportFilters.js": reportFilters,
		"../../../components/reports/PasteListDialog.vue": () => null,
		"../../../components/reports/pasteValues.js": { mergeNames: (v) => v },
	})
	const root = mountComponent(component)
	try {
		await tick()
		assert.deepEqual(docLinks(root), [
			{ doctype: "Item", name: "STYLE-1", label: "STYLE-1", text: "STYLE-1" },
			{ doctype: "SD YRP Lot", name: "LOT-1", label: "LOT-1", text: "LOT-1" },
		])
		assert.equal(findNodes(root, (node) => node.type === "router-link").length, 0)
	} finally { root.__vue_app__.unmount() }
})

test("Planning WorkInProgressReport links item and lot and routes process drilldown to the current department", async () => {
	const table = loadPlanningTable("/merch/reports")
	const columns = [
		{ key: "item", fieldname: "item", label: "Style", fieldtype: "Data", width: 140 },
		{ key: "lot", fieldname: "lot", label: "Lot", fieldtype: "Data", width: 120 },
		{ key: "sewing_sent", fieldname: "sewing_sent", label: "Sewing Sent", fieldtype: "Float", width: 120 },
	]
	const rows = [{ item: "STYLE-W", lot: "LOT-W", sewing_sent: 50, process_links: { sewing_sent: "Sewing" } }]
	const component = loadComponent(resolve("frontend/src/departments/planning/reports/WorkInProgressReport.vue"), {
		"../../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
		"primevue/select": () => null,
		"vue-router": { useRoute: () => ({ path: "/merch/reports", query: {} }) },
		"../../../components/common/LinkField.vue": () => null,
		"../../../components/common/DateField.vue": () => null,
		"../../../components/reports/ReportShell.vue": stub("shell"),
		"../../../components/reports/ReportRunStatus.vue": () => null,
		"../../../components/reports/ReportColumnPicker.vue": () => null,
		"../../../composables/useWebReport.js": { useWebReport: () => ({
			sourceColumns: Vue.ref(columns), sourceRows: Vue.ref(rows), activeFilters: Vue.ref(null),
			reportSummary: Vue.ref([]), isBackgroundResult: Vue.ref(false), generated: Vue.ref(true),
			filtersChanged() {}, clear() {}, generate() {}, download() {},
		}) },
		"../../cutting/reports/AsyncLinkMultiSelect.vue": () => null,
		"./PlanningReportTable.vue": table,
		"./OrderedProcessSelect.vue": () => null,
		"./usePlanningReportColumns.js": { usePlanningReportColumns: (_k, cols, r) => ({
			columns: cols, displayColumns: cols, rows: r, linkSources: Vue.ref([]), fieldsBySource: Vue.ref({}),
			hasLinkedColumns: Vue.ref(false), layoutError: Vue.ref(""), pickerVisible: Vue.ref(false),
			cellAlign: () => "", cellValue: (row, col) => row[col.fieldname], formattedCell: (col, row) => String(row[col.fieldname] ?? ""),
		}) },
		"../../../components/reports/PasteListDialog.vue": () => null,
		"../../../components/reports/pasteValues.js": { mergeNames: (v) => v },
		"./productionReportFilters.js": reportFilters,
	})
	const root = mountComponent(component)
	try {
		await tick()
		assert.deepEqual(docLinks(root), [
			{ doctype: "Item", name: "STYLE-W", label: "STYLE-W", text: "STYLE-W" },
			{ doctype: "SD YRP Lot", name: "LOT-W", label: "LOT-W", text: "LOT-W" },
		])
		const routerLinks = findNodes(root, (node) => node.type === "router-link")
		assert.equal(routerLinks.length, 1)
		assert.deepEqual(routerLinks[0].props.to, { path: "/merch/reports", query: { report: "inhouse-quantity", lot: "LOT-W", process: "Sewing" } })
	} finally { root.__vue_app__.unmount() }
})

test("Merch WorkInProgressReport links style, production_order, and lot while skipping total rows", async () => {
	const columns = [
		{ fieldname: "style", label: "Style", fieldtype: "Data", group: "" },
		{ fieldname: "production_order", label: "PPO", fieldtype: "Data", group: "" },
		{ fieldname: "lot", label: "Lot", fieldtype: "Data", group: "" },
		{ fieldname: "order_qty", label: "Order Qty", fieldtype: "Float", group: "Cut" },
	]
	const rows = [
		{ style: "STYLE-M", production_order: "PPO-M", lot: "LOT-M", order_qty: 20 },
		{ style: "Total", production_order: "", lot: "", order_qty: 20, is_total_row: true },
	]
	const component = loadComponent(resolve("frontend/src/departments/merch/reports/WorkInProgressReport.vue"), {
		"primevue/select": stub(),
		"../../../components/common/DateField.vue": stub(),
		"../../../components/common/LinkField.vue": stub(),
		"../../../components/reports/ReportDocumentLink.vue": docLinkStub,
		"../../../components/reports/ReportShell.vue": stub(),
		"../../../components/reports/PasteListDialog.vue": stub(),
		"../../../components/reports/ReportFilterRow.vue": () => null,
		"../../../components/reports/pasteValues.js": { mergeNames: (v) => v },
		"../../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
		"../../../composables/useWebReport.js": { useWebReport: () => ({
			sourceColumns: Vue.ref(columns), sourceRows: Vue.shallowRef(rows), reportSummary: Vue.ref([]),
			payload: Vue.ref({}), generated: Vue.ref(true), isBusy: Vue.ref(false), error: Vue.ref(""),
			filtersChanged() {}, generate() {}, clear() {},
		}) },
		"../../../composables/useInlineFilters.js": inlineFilters,
		"./WipLinkMultiSelect.vue": stub(),
		"./workInProgress.js": merchWip,
	})
	const root = mountComponent(component)
	try {
		await tick()
		assert.deepEqual(docLinks(root), [
			{ doctype: "Item", name: "STYLE-M", label: "STYLE-M", text: "STYLE-M" },
			{ doctype: "YRP Production Order", name: "PPO-M", label: "PPO-M", text: "PPO-M" },
			{ doctype: "SD YRP Lot", name: "LOT-M", label: "LOT-M", text: "LOT-M" },
		])
	} finally { root.__vue_app__.unmount() }
})

test("PpoReport links PPO, Item, and expanded dispatch Lot via ReportDocumentLink", async () => {
	const shell = Vue.defineComponent({
		emits: ["generate", "reset"],
		setup: (_, { slots, emit }) => () => Vue.h("shell", { onGenerate: () => emit("generate") }, slots.default?.()),
	})
	const button = Vue.defineComponent({
		props: { label: String },
		emits: ["click"],
		setup: (props, { emit }) => () => Vue.h("button", { label: props.label, onClick: () => emit("click") }, props.label),
	})
	const component = loadComponent(resolve("frontend/src/departments/sales/PpoReport.vue"), {
		"../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
		"primevue/button": button,
		"primevue/checkbox": () => null,
		"primevue/select": () => null,
		"primevue/tag": () => null,
		"../../api/sales.js": {
			getPpoReport: async () => ({
				orders: [{ name: "PPO-10", item: "STYLE-10", status: "Open", total: 100, group_sizes: ["M"], qty_by_position: [100] }],
				size_groups: [{ label: "Main", sizes: ["M"] }],
				max_columns: 1,
				summary: { total_orders: 1, total_quantity: 100, size_groups: 1 },
			}),
			getPpoDispatchSummary: async () => ({ sizes: ["M"], rows: [{ date: "2026-04-01", lot: "LOT-10", sizes: { M: 40 }, total: 40 }] }),
			getPpoDispatchSummaryBulk: async () => ({}),
			downloadPpoReport: async () => {},
		},
		"../../components/common/DateField.vue": () => null,
		"../../components/common/LinkField.vue": () => null,
		"../../components/documents/DocumentErrorDialog.vue": () => null,
		"../../components/reports/ReportDocumentLink.vue": docLinkStub,
		"../../components/reports/ReportShell.vue": shell,
		"../../components/reports/reportUtils.js": { formatDate: (v) => v || "—", number: (v) => String(v || 0) },
		"../cutting/reports/AsyncLinkMultiSelect.vue": () => null,
	})
	const root = mountComponent(component)
	try {
		await findNodes(root, (node) => node.type === "shell")[0].props.onGenerate()
		await tick()
		const summarize = findNodes(root, (node) => node.type === "button" && node.props.label === "Summarize")[0]
		await summarize.props.onClick()
		await tick()
		assert.deepEqual(docLinks(root), [
			{ doctype: "YRP Production Order", name: "PPO-10", label: undefined, text: "PPO-10" },
			{ doctype: "Item", name: "STYLE-10", label: undefined, text: "STYLE-10" },
			{ doctype: "SD YRP Lot", name: "LOT-10", label: undefined, text: "LOT-10" },
		])
	} finally { root.__vue_app__.unmount() }
})

test("InwardQuantity, MonthWiseDetail, SizeWiseStock, and SupplierPending link their headings to Item, Lot, and Supplier", async () => {
	const commonPlanning = (rows, payload = {}) => ({
		"../../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
		"primevue/button": () => null,
		"primevue/select": () => null,
		"../../../components/common/LinkField.vue": () => null,
		"../../../components/common/DateField.vue": () => null,
		"../../../components/reports/ReportDocumentLink.vue": docLinkStub,
		"../../../components/reports/ReportShell.vue": stub("shell"),
		"../../../components/reports/ReportRunStatus.vue": () => null,
		"../../../components/reports/PasteListDialog.vue": () => null,
		"../../../components/reports/pasteValues.js": { mergeNames: (v) => v },
		"../../cutting/reports/AsyncLinkMultiSelect.vue": () => null,
		"./OrderedProcessSelect.vue": () => null,
		"./PlanningReportTable.vue": () => null,
		"./usePlanningQuantityColumns.js": { usePlanningQuantityColumns: (_k, cols, r) => ({
			columns: cols, rows: r, cellAlign: () => "", formattedCell: () => "",
		}) },
		"./productionReportFilters.js": reportFilters,
		"../../../composables/useWebReport.js": { useWebReport: () => ({
			sourceColumns: Vue.ref([{ fieldname: "type", label: "Type" }, { fieldname: "total", label: "Total" }]),
			sourceRows: Vue.ref(rows), activeFilters: Vue.ref(null), payload: Vue.ref(payload),
			generated: Vue.ref(true), filtersChanged() {}, clear() {}, generate() {},
		}) },
	})

	const inward = mountComponent(loadComponent(resolve("frontend/src/departments/planning/reports/InwardQuantityReport.vue"), commonPlanning([], { summary: { item: "STYLE-INW" } })))
	try {
		assert.deepEqual(docLinks(inward), [{ doctype: "Item", name: "STYLE-INW", label: undefined, text: "STYLE-INW" }])
	} finally { inward.__vue_app__.unmount() }

	const monthWise = mountComponent(loadComponent(resolve("frontend/src/departments/planning/reports/MonthWiseDetailReport.vue"), commonPlanning([{ item: "STYLE-MW" }])))
	try {
		assert.deepEqual(docLinks(monthWise), [{ doctype: "Item", name: "STYLE-MW", label: undefined, text: "STYLE-MW" }])
	} finally { monthWise.__vue_app__.unmount() }

	const sizeWise = mountComponent(loadComponent(resolve("frontend/src/departments/planning/reports/SizeWiseStockReport.vue"), commonPlanning([
		{ matrix: "Lot", lot: "LOT-SW", item: "STYLE-SW", type: "Cut" },
		{ matrix: "Style", item: "STYLE-SW2", type: "Cut" },
	])))
	try {
		assert.deepEqual(docLinks(sizeWise), [
			{ doctype: "SD YRP Lot", name: "LOT-SW", label: undefined, text: "LOT-SW" },
			{ doctype: "Item", name: "STYLE-SW", label: undefined, text: "STYLE-SW" },
			{ doctype: "Item", name: "STYLE-SW2", label: undefined, text: "STYLE-SW2" },
		])
	} finally { sizeWise.__vue_app__.unmount() }

	const supplierPendingComp = loadComponent(resolve("frontend/src/departments/planning/reports/SupplierPendingReport.vue"), {
		"./supplierPending.js": supplierPending,
		"../../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
		"../../../api/planning.js": { getSupplierPendingReport: async () => ({
			supplier: "SUP-P", supplier_name: "Pending Unit",
			items: [{ item: "STYLE-P", lots: [{ lot: "LOT-P", primary_values: [], rows: [], totals: [] }] }],
		}) },
		"../../../components/common/LinkField.vue": (props) => Vue.h("link-field", props),
		"../../../components/reports/ReportDocumentLink.vue": docLinkStub,
		"../../../components/reports/ReportShell.vue": Vue.defineComponent({
			emits: ["generate", "reset"],
			setup: (_, { slots, emit }) => () => Vue.h("shell", { onGenerate: () => emit("generate") }, [slots.filters?.(), slots.default?.()]),
		}),
	})
	const spRoot = mountComponent(supplierPendingComp)
	try {
		const fields = findNodes(spRoot, (node) => node.type === "link-field")
		fields[0].props["onUpdate:modelValue"]("SUP-P")
		fields[1].props["onUpdate:modelValue"]("Sewing")
		await tick()
		await findNodes(spRoot, (node) => node.type === "shell")[0].props.onGenerate()
		await tick()
		assert.deepEqual(docLinks(spRoot), [
			{ doctype: "Supplier", name: "SUP-P", label: "Pending Unit", text: "Pending Unit" },
			{ doctype: "Item", name: "STYLE-P", label: undefined, text: "STYLE-P" },
			{ doctype: "SD YRP Lot", name: "LOT-P", label: undefined, text: "LOT-P" },
		])
	} finally { spRoot.__vue_app__.unmount() }
})

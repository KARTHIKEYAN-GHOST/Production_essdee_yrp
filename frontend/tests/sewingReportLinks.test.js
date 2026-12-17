import assert from "node:assert/strict"
import test from "node:test"
import { resolve } from "node:path"

import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"
import * as reportCellLink from "../src/components/reports/reportCellLink.js"
import * as reportUtils from "../src/components/reports/reportUtils.js"
import * as sewingReportTables from "../src/departments/sewing/reports/sewingReportTables.js"
import * as linkTarget from "../src/utils/linkTarget.js"

const nodes = (root, type) => findNodes(root, (node) => node.type === type)
const text = (node) => node.text + node.children.map(text).join("")
const fireClick = (node, event) => {
	const handlers = Array.isArray(node.props.onClick) ? node.props.onClick : [node.props.onClick]
	for (const handler of handlers) handler?.(event)
}
const tick = async () => {
	await new Promise((done) => setImmediate(done))
	await Vue.nextTick()
}

function readable(doctypes, fn) {
	const previous = globalThis.window
	globalThis.window = { frappe: { boot: { user: { can_read: doctypes } } } }
	return Promise.resolve().then(fn).finally(() => { globalThis.window = previous })
}

function realLinkModules(push = () => {}, path = "/sewing/reports") {
	return {
		"vue-router": { useRoute: () => ({ path }), useRouter: () => ({ push }) },
		"./reportCellLink.js": reportCellLink,
		"../../utils/linkTarget.js": linkTarget,
	}
}

function loadMatrix(push = () => {}) {
	return loadComponent(resolve("frontend/src/departments/sewing/components/SewingReportMatrix.vue"), {
		...realLinkModules(push),
		"../../../components/reports/inlineFilters.js": { columnTotal: () => 0 },
		"../../../components/reports/ReportFilterRow.vue": Vue.defineComponent({ render: () => null }),
		"../../../composables/useInlineFilters.js": { useInlineFilters: () => ({ filteredRows: Vue.ref([]), isFiltered: Vue.ref(false) }) },
	})
}

function shellStub() {
	return Vue.defineComponent({
		props: ["title", "loading", "generated", "hasResults"],
		emits: ["generate", "reset"],
		setup(props, { slots, emit }) {
			return () => Vue.h("div", { class: "report-shell", "data-title": props.title }, [
				Vue.h("button", { type: "button", class: "generate-btn", onClick: () => emit("generate") }, "Generate"),
				slots.metrics?.(),
				slots.default?.(),
			])
		},
	})
}

const noopStub = (tag = "div") => Vue.defineComponent({ setup: () => () => Vue.h(tag) })

function baseReportModules(sewingApi, push = () => {}) {
	const supplier = Vue.ref("SEW-UNIT-1")
	const requestGeneration = Vue.ref(0)
	return {
		...realLinkModules(push),
		"../../../api/sewing.js": sewingApi,
		"../../../components/common/DateField.vue": noopStub("date-field"),
		"../../../components/common/LinkField.vue": noopStub("link-field"),
		"../../../components/common/MultiSelectField.vue": noopStub("multi-select-field"),
		"../../../components/documents/DocumentErrorDialog.vue": noopStub("error-dialog"),
		"../../../components/reports/ReportShell.vue": shellStub(),
		"../../../components/reports/inlineFilters.js": { columnTotal: () => 0 },
		"../../../components/reports/ReportFilterRow.vue": Vue.defineComponent({ render: () => null }),
		"../../../components/reports/reportUtils.js": reportUtils,
		"../../../composables/useInlineFilters.js": { useInlineFilters: (rows) => ({ filteredRows: Vue.computed(() => Vue.toValue(rows) || []), isFiltered: Vue.ref(false) }) },
		"../useSewingContext.js": {
			useSewingContext: () => ({
				supplier,
				requestGeneration,
				beginRequest: () => ++requestGeneration.value,
				isCurrent: (generation) => generation === requestGeneration.value,
			}),
		},
		"./sewingReportTables.js": sewingReportTables,
		"primevue/checkbox": noopStub("checkbox"),
		"primevue/inputtext": Vue.defineComponent({ props: ["modelValue", "ariaLabel"], setup: (p) => () => Vue.h("input", { class: "dpr-remarks", "aria-label": p.ariaLabel, value: p.modelValue }) }),
		"primevue/message": Vue.defineComponent({ setup: (_, { slots }) => () => Vue.h("div", { class: "warn-msg" }, slots.default?.()) }),
		"primevue/multiselect": noopStub("multiselect"),
	}
}

test("SewingReportMatrix links doctype columns, skips summary/empty/excluded cells, and honors cell slots", () => readable(["Item", "SD YRP Lot"], () => {
	const pushed = []
	const Matrix = loadMatrix((route) => pushed.push(route))
	const Host = Vue.defineComponent({
		setup() {
			return () => Vue.h(Matrix, {
				label: "Sewing Links",
				columns: [
					{ key: "item", label: "Item", doctype: "Item" },
					{ key: "lot", label: "Lot", doctype: "SD YRP Lot" },
					{ key: "station", label: "Line", doctype: "YRP Work Station" },
					{ key: "custom", label: "Custom", doctype: "Item" },
					{ key: "qty", label: "Qty", numeric: true },
				],
				rows: [
					{ key: "r1", item: "STYLE/1", lot: "LOT-01", station: "Sewing Line 1", custom: "OVERRIDDEN", qty: 10 },
					{ key: "r2", item: "", lot: null, station: "Sewing Line 2", custom: "BLANK", qty: 5 },
					{ key: "t1", item: "Total", lot: "LOT-TOTAL", station: "", custom: "SUM", qty: 15, is_total: true },
					{ key: "t2", item: "Subtotal", lot: "LOT-SUB", station: "", custom: "SUM2", qty: 15, is_total_row: true },
					{ key: "t3", item: "Grand", lot: "LOT-GRAND", station: "", custom: "SUM3", qty: 15, isTotal: true },
				],
				totals: { qty: 15 },
			}, {
				"cell-custom": ({ row }) => Vue.h("strong", { class: "custom-slot" }, row.custom),
			})
		},
	})

	const root = mountComponent(Host)
	const anchors = nodes(root, "a")
	assert.deepEqual(
		anchors.map((a) => [text(a), a.props.href]),
		[
			["STYLE/1", "/web/purchase/items/STYLE%2F1"],
			["LOT-01", "/web/purchase/lots/LOT-01"],
		],
	)

	// Left-click navigates in SPA; Ctrl-click lets the browser open a new tab.
	const leftClick = { button: 0, prevented: false, preventDefault() { this.prevented = true } }
	fireClick(anchors[0], leftClick)
	assert.equal(leftClick.prevented, true)
	assert.deepEqual(pushed, ["/purchase/items/STYLE%2F1"])

	const ctrlClick = { button: 0, ctrlKey: true, prevented: false, preventDefault() { this.prevented = true } }
	fireClick(anchors[1], ctrlClick)
	assert.equal(ctrlClick.prevented, false)
	assert.deepEqual(pushed, ["/purchase/items/STYLE%2F1"])

	// Slot override took precedence over column.doctype on the custom column.
	assert.equal(nodes(root, "strong").length, 5)
	// Footer totals never render links.
	assert.equal(nodes(nodes(root, "tfoot")[0], "a").length, 0)
	root.__vue_app__.unmount()
}))

test("SewingReportMatrix respects read permissions for document links", () => readable(["Item"], () => {
	const Matrix = loadMatrix()
	const root = mountComponent(Matrix, {
		label: "Permission Check",
		columns: [
			{ key: "item", label: "Item", doctype: "Item" },
			{ key: "lot", label: "Lot", doctype: "SD YRP Lot" },
		],
		rows: [{ key: "r1", item: "Tee", lot: "LOT-01" }],
	})
	const anchors = nodes(root, "a")
	assert.deepEqual(anchors.map((a) => [text(a), a.props.href]), [["Tee", "/web/purchase/items/Tee"]])
	assert.match(text(root), /LOT-01/)
	root.__vue_app__.unmount()
}))

test("sewingReportTables attaches doctypes only to DPR lot and item columns", () => {
	const sections = sewingReportTables.dprSections([{
		date: "2026-07-10",
		headers: ["Line Output"],
		dpr_data: {
			"Line Output": {
				L1: {
					item: "Shirt",
					is_set_item: 0,
					primary_values: ["S"],
					details: { "Sewing Line 1": { Accepted: { Blue: { colour: "Blue", values: { S: 5 }, total: 5 } } } },
				},
			},
		},
	}])
	const dprDoctypes = Object.fromEntries(sections[0].tables[0].columns.map((column) => [column.key, column.doctype]))
	assert.equal(dprDoctypes.lot, "SD YRP Lot")
	assert.equal(dprDoctypes.item, "Item")
	assert.equal(dprDoctypes.station, undefined)
	assert.equal(dprDoctypes.type, undefined)
	assert.equal(dprDoctypes.colour, undefined)

	const scrDoctypes = sewingReportTables.scrColumns({ primary_values: ["S"], is_set_item: 1 }).filter((column) => column.doctype)
	assert.deepEqual(scrDoctypes, [])
})

test("SewingStatusSummary links item and lot columns and skips total rows", () => readable(["Item", "SD YRP Lot"], async () => {
	const StatusSummary = loadComponent(
		resolve("frontend/src/departments/sewing/reports/SewingStatusSummary.vue"),
		baseReportModules({
			getSewingStatusSummary: async () => ({
				header1: ["Item", "SD YRP Lot", "Colour", "Part"],
				header2: ["Order Qty"],
				header3: ["Work Order Status"],
				data: [
					{ is_total: true, item: "Total", lot: "ALL", "Order Qty": 30 },
					{ item: "Polo Tee", lot: "LOT-101", colour: "Navy", part: "", "Order Qty": 10, work_order_status: "Open" },
					{ item: "Tank Top", lot: "LOT-102", colour: "Red", part: "", "Order Qty": 20, work_order_status: "Open" },
				],
			}),
		}),
	)
	const root = mountComponent(StatusSummary, {
		filters: Vue.reactive({ lot: [], item: [], colour: [], part: [], fromDate: "", toDate: "" }),
	})
	await tick()

	const anchors = nodes(root, "a")
	assert.deepEqual(
		anchors.map((a) => [text(a), a.props.href]),
		[
			["Polo Tee", "/web/purchase/items/Polo%20Tee"],
			["LOT-101", "/web/purchase/lots/LOT-101"],
			["Tank Top", "/web/purchase/items/Tank%20Top"],
			["LOT-102", "/web/purchase/lots/LOT-102"],
		],
	)
	assert.equal(nodes(nodes(root, "tfoot")[0], "a").length, 0)
	root.__vue_app__.unmount()
}))

test("SewingDpr links Pending FI blocker lots and DPR lot/item cells without linking line or type", () => readable(["Item", "SD YRP Lot"], async () => {
	const SewingDpr = loadComponent(
		resolve("frontend/src/departments/sewing/reports/SewingDpr.vue"),
		baseReportModules({
			getSewingDpr: async () => ({
				date: "2026-07-10",
				pending_fi: [{ lot: "LOT-PENDING-1", colour: "Black", part: "Top" }],
				headers: ["Line Output"],
				dpr_data: {
					"Line Output": {
						"LOT-201": {
							item: "Classic Tee",
							is_set_item: 0,
							primary_values: ["M"],
							details: {
								"Sewing Line 3": {
									Accepted: {
										Navy: { colour: "Navy", values: { M: 12 }, total: 12 },
									},
								},
							},
						},
					},
				},
			}),
			getSewingItemSummaryOptions: async () => ({ items: [] }),
			getSewingSupplierLots: async () => [],
		}),
	)
	const root = mountComponent(SewingDpr, {
		filters: Vue.reactive({ mode: "daily", date: "2026-07-10", fromDate: "", toDate: "", workStation: "", inputType: "", lot: "", item: "" }),
	})
	nodes(root, "button")[0].props.onClick()
	await tick()

	const anchors = nodes(root, "a")
	assert.deepEqual(
		anchors.map((a) => [text(a), a.props.href]),
		[
			["LOT-PENDING-1", "/web/purchase/lots/LOT-PENDING-1"],
			["LOT-201", "/web/purchase/lots/LOT-201"],
			["Classic Tee", "/web/purchase/items/Classic%20Tee"],
		],
	)
	assert.equal(nodes(root, "input").length, 1, "remarks slot override stays rendered")
	assert.match(text(root), /Sewing Line 3/)
	assert.match(text(root), /Accepted/)
	root.__vue_app__.unmount()
}))

test("SewingScr links header item and lot without linking work station lines or type rows", () => readable(["Item", "SD YRP Lot"], async () => {
	const SewingScr = loadComponent(
		resolve("frontend/src/departments/sewing/reports/SewingScr.vue"),
		baseReportModules({
			getSewingScr: async () => ({
				item: "Summer Dress",
				primary_values: ["S"],
				headers: ["Order Qty"],
				colours: ["Blue"],
				data: {
					Blue: {
						lines: ["Sewing Line 2", "Sewing Line 5"],
						values: { S: { "Order Qty": 25 } },
						type_wise_total: { "Order Qty": 25 },
					},
				},
			}),
			getSewingSupplierLots: async () => [],
		}),
	)
	const root = mountComponent(SewingScr, {
		filters: Vue.reactive({ lot: "LOT-301", colours: [] }),
	})
	nodes(root, "button")[0].props.onClick()
	await tick()

	const anchors = nodes(root, "a")
	assert.deepEqual(
		anchors.map((a) => [text(a), a.props.href]),
		[
			["Summer Dress", "/web/purchase/items/Summer%20Dress"],
			["LOT-301", "/web/purchase/lots/LOT-301"],
		],
	)
	assert.match(text(root), /Sewing Line 2, Sewing Line 5/)
	root.__vue_app__.unmount()
}))

test("SewingItemSummary links group heading item and lot without linking work station or input type", () => readable(["Item", "SD YRP Lot"], async () => {
	const SewingItemSummary = loadComponent(
		resolve("frontend/src/departments/sewing/reports/SewingItemSummary.vue"),
		baseReportModules({
			getSewingItemSummaryOptions: async () => ({ lots: ["LOT-401"], items: ["Ribbed Vest"], lot_items: { "LOT-401": "Ribbed Vest" } }),
			getSewingItemSummary: async () => ({
				groups: [{
					item: "Ribbed Vest",
					lot: "LOT-401",
					has_part: false,
					headers: ["L"],
					rows: [{
						date: "2026-07-10",
						input_type: "Line Output",
						work_station: "Sewing Line 4",
						colour: "Olive",
						values: { L: 18 },
						total: 18,
					}],
				}],
			}),
		}),
	)
	const root = mountComponent(SewingItemSummary, {
		filters: Vue.reactive({ lots: ["LOT-401"], items: [] }),
	})
	await tick()
	nodes(root, "button")[0].props.onClick()
	await tick()

	const anchors = nodes(root, "a")
	assert.deepEqual(
		anchors.map((a) => [text(a), a.props.href]),
		[
			["Ribbed Vest", "/web/purchase/items/Ribbed%20Vest"],
			["LOT-401", "/web/purchase/lots/LOT-401"],
		],
	)
	assert.match(text(root), /Sewing Line 4/)
	assert.match(text(root), /Line Output/)
	root.__vue_app__.unmount()
}))

import assert from "node:assert/strict"
import { resolve } from "node:path"
import test from "node:test"

import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"
import * as reportCellLink from "../src/components/reports/reportCellLink.js"
import * as reportUtils from "../src/components/reports/reportUtils.js"
import { reconcileReportLayout, reportCellValue } from "../src/composables/reportColumns.js"
import * as incrementalRows from "../src/composables/useIncrementalRows.js"
import * as inlineFilters from "../src/composables/useInlineFilters.js"
import { formatDisplayByFieldtype } from "../src/utils/dateFormat.js"
import * as linkTarget from "../src/utils/linkTarget.js"

const tick = async () => { await new Promise((done) => setImmediate(done)); await Vue.nextTick() }
const nodes = (root, type) => findNodes(root, (node) => node.type === type)
const text = (node) => (node.type === "comment" ? "" : node.text + node.children.map(text).join(""))
const anchors = (root) => nodes(root, "a").map((node) => ({ text: text(node), href: node.props.href, node }))
const clickEvent = (overrides = {}) => ({
	button: 0,
	prevented: false,
	stopped: false,
	preventDefault() { this.prevented = true },
	stopPropagation() { this.stopped = true },
	...overrides,
})

function withReadable(doctypes, fn) {
	const previousWindow = globalThis.window
	globalThis.window = { frappe: { boot: { user: { can_read: doctypes } } } }
	return Promise.resolve().then(fn).finally(() => { globalThis.window = previousWindow })
}

function routerModules(path, pushed = []) {
	return {
		"vue-router": {
			useRoute: () => ({ path }),
			useRouter: () => ({ push: (route) => pushed.push(route) }),
		},
		"./reportCellLink.js": reportCellLink,
		"../../components/reports/reportCellLink.js": reportCellLink,
		"../../utils/linkTarget.js": linkTarget,
	}
}

const triggerClick = (node, event) => {
	const handlers = Array.isArray(node.props.onClick) ? node.props.onClick : [node.props.onClick]
	for (const handler of handlers) handler?.(event)
}

const shellStub = (props, { slots }) => Vue.h("report-shell", props, [
	slots.metrics?.(),
	slots.default?.(),
])

test("ProductionMatrix links style_no and lot_no while keeping cutter plain", async () => {
	await withReadable(["Item", "SD YRP Lot", "SD YRP Cutter"], () => {
		const pushed = []
		const Matrix = loadComponent(resolve("frontend/src/departments/cutting/reports/ProductionMatrix.vue"), {
			...routerModules("/cutting/reports", pushed),
			"../../../components/reports/reportUtils.js": reportUtils,
		})
		const groups = [
			{
				style_no: "TEE/01",
				lot_no: "LOT-101",
				location: "Machine Cutting",
				attributes: ["Colour"],
				primary_attribute_values: ["S"],
				total_sum: 50,
				total_planned_sum: 60,
				total_received_sum: 50,
				items: [{ attributes: { Colour: "Navy" }, cutter: "CUTTER-A", values: { S: 50 }, total_qty: 50, planned: 60, cumulative: 50 }],
			},
			{
				style_no: "",
				lot_no: "",
				location: "",
				attributes: [],
				primary_attribute_values: [],
				items: [{ cutter: "CUTTER-B", values: {}, total_qty: 0, planned: 0, cumulative: 0 }],
			},
		]
		const root = mountComponent(Matrix, { groups })
		try {
			const links = anchors(root)
			assert.deepEqual(
				links.map(({ text: label, href }) => [label, href]),
				[
					["TEE/01", "/web/purchase/items/TEE%2F01"],
					["LOT-101", "/web/purchase/lots/LOT-101"],
				],
			)
			assert.ok(!links.some(({ text: label }) => label.includes("CUTTER")), "SD YRP Cutter must not be linked")
			const fullText = text(root)
			assert.ok(fullText.includes("CUTTER-A"))
			assert.ok(fullText.includes("Unspecified item"))
			assert.ok(fullText.includes("No lot"))

			const plainClick = clickEvent()
			triggerClick(links[0].node, plainClick)
			assert.equal(plainClick.prevented, true)
			assert.deepEqual(pushed, ["/purchase/items/TEE%2F01"])

			const ctrlClick = clickEvent({ ctrlKey: true })
			triggerClick(links[1].node, ctrlClick)
			assert.equal(ctrlClick.prevented, false)
			assert.equal(pushed.length, 1)
		} finally {
			root.__vue_app__.unmount()
		}
	})

	await withReadable([], () => {
		const Matrix = loadComponent(resolve("frontend/src/departments/cutting/reports/ProductionMatrix.vue"), {
			...routerModules("/cutting/reports"),
			"../../../components/reports/reportUtils.js": reportUtils,
		})
		const root = mountComponent(Matrix, {
			groups: [{ style_no: "TEE/01", lot_no: "LOT-101", attributes: [], primary_attribute_values: [], items: [] }],
		})
		try {
			assert.equal(anchors(root).length, 0)
			assert.ok(text(root).includes("TEE/01"))
			assert.ok(text(root).includes("LOT-101"))
		} finally {
			root.__vue_app__.unmount()
		}
	})
})

test("DailyCutSheetReport links style_no and lot_no while keeping cutter plain", async () => {
	await withReadable(["Item", "SD YRP Lot", "SD YRP Cutter"], async () => {
		let onGenerate
		const CutSheet = loadComponent(resolve("frontend/src/departments/cutting/reports/DailyCutSheetReport.vue"), {
			...routerModules("/cutting/reports"),
			"../../../api/cuttingReports.js": {
				getDailyCutSheetReport: async () => [
					{
						style_no: "VEST-09",
						lot_no: "LOT-202",
						location: "Manual Cutting",
						attributes: ["Colour"],
						primary_attribute_values: ["M"],
						items: [{ attributes: { Colour: "White" }, cutter: "CUTTER-C", values: { M: { Front: 12 } }, total_panel_qty: { Front: 12 } }],
					},
					{
						style_no: "",
						lot_no: "",
						location: "",
						attributes: [],
						primary_attribute_values: [],
						items: [],
					},
				],
			},
			"../../../components/common/DateField.vue": () => null,
			"../../../components/reports/ReportShell.vue": (props, { slots }) => {
				onGenerate = props.onGenerate
				// Render only the non-<select> filter controls so v-model on AsyncLinkMultiSelect can be driven.
				const filterNodes = (slots.filters?.() || []).filter((vnode) => vnode.type !== "label")
				return Vue.h("report-shell", props, [...filterNodes, slots.metrics?.(), slots.default?.()])
			},
			"../../../components/reports/reportUtils.js": reportUtils,
		})
		const root = mountComponent(CutSheet)
		try {
			await onGenerate()
			await tick()
			const links = anchors(root)
			assert.deepEqual(
				links.map(({ text: label, href }) => [label, href]),
				[
					["VEST-09", "/web/purchase/items/VEST-09"],
					["LOT-202", "/web/purchase/lots/LOT-202"],
				],
			)
			assert.ok(!links.some(({ text: label }) => label.includes("CUTTER")), "cutter must stay plain")
			assert.ok(text(root).includes("CUTTER-C"))
			assert.ok(text(root).includes("Unspecified item"))
			assert.ok(text(root).includes("No lot"))
		} finally {
			root.__vue_app__.unmount()
		}
	})
})

test("MultiCCRReport links summary banner, accordions (with stopPropagation), cutting plan, and ClothTable items", async () => {
	await withReadable(["Item", "SD YRP Lot", "SD YRP Cutting Plan"], async () => {
		const pushed = []
		let onGenerate
		const multiSelectStub = (props) => Vue.h("multi-select", props)
		const MultiCCR = loadComponent(resolve("frontend/src/departments/cutting/reports/MultiCCRReport.vue"), {
			...routerModules("/cutting/reports", pushed),
			"../../../composables/useReportQueryPrefill.js": { useReportQueryPrefill() {} },
			"../../../api/cuttingReports.js": {
				getMultiCcrReport: async () => ({
					output_lots: ["LOT-1", "LOT-2"],
					output_items: ["TEE-1", "TEE-2"],
					item_data: {
						"TEE-1": {
							total_qty: 120,
							completed_json: [],
							cloth_details: [{ cloth_item_variant: "RIB-WHITE-30", cloth_type: "Rib", colour: "White", dia: "30", required_weight: 5, weight: 6, used_weight: 5, balance_weight: 1 }],
							cloth_total: { required: 5, received: 6, used: 5, balance: 1 },
						},
					},
					data: {
						"LOT-1": {
							item: "TEE-1",
							total_qty: 120,
							completed_json: [],
							panel_groups: [{ cutting_plan: "CP/001", panels: "Front, Back", sizes: ["S"], rows: [], totals: {} }],
							cloth_details: [{ cloth_item_variant: "JERSEY-RED-28", cloth_type: "Jersey", colour: "Red", dia: "28", required_weight: 10, weight: 10, used_weight: 9, balance_weight: 1 }],
							cloth_total: { required: 10, received: 10, used: 9, balance: 1 },
						},
					},
				}),
			},
			"../../../components/common/LinkField.vue": () => null,
			"./AsyncLinkMultiSelect.vue": multiSelectStub,
			"./CompletionMatrix.vue": () => null,
			"../../../components/reports/ReportShell.vue": (props, { slots }) => {
				onGenerate = props.onGenerate
				// Render only the non-<select> filter controls so v-model on AsyncLinkMultiSelect can be driven.
				const filterNodes = (slots.filters?.() || []).filter((vnode) => vnode.type !== "label")
				return Vue.h("report-shell", props, [...filterNodes, slots.metrics?.(), slots.default?.()])
			},
			"../../../components/reports/PasteListDialog.vue": () => null,
			"../../../components/reports/pasteValues.js": { mergeNames: (existing, incoming) => [...new Set([...existing, ...incoming])] },
			"../../../components/reports/reportUtils.js": reportUtils,
		})
		const root = mountComponent(MultiCCR)
		try {
			// Populate requested lots and items through v-model listeners on the stubbed filters before generating.
			const multiSelects = findNodes(root, (node) => node.type === "multi-select")
			multiSelects[0].props["onUpdate:modelValue"](["LOT-1", "LOT-2"])
			multiSelects[1].props["onUpdate:modelValue"](["TEE-1"])
			await tick()
			await onGenerate()
			await tick()

			const banner = findNodes(root, (node) => node.props.class === "selection-summary")[0]
			const bannerParagraphs = nodes(banner, "p").map(text)
			assert.deepEqual(bannerParagraphs, ["LOT-1, LOT-2", "LOT-1, LOT-2", "TEE-1", "TEE-1, TEE-2"])
			assert.deepEqual(
				anchors(banner).map(({ text: label, href }) => [label, href]),
				[
					["LOT-1", "/web/purchase/lots/LOT-1"],
					["LOT-2", "/web/purchase/lots/LOT-2"],
					["LOT-1", "/web/purchase/lots/LOT-1"],
					["LOT-2", "/web/purchase/lots/LOT-2"],
					["TEE-1", "/web/purchase/items/TEE-1"],
					["TEE-1", "/web/purchase/items/TEE-1"],
					["TEE-2", "/web/purchase/items/TEE-2"],
				],
			)

			const summaries = nodes(root, "summary")
			assert.equal(summaries.length, 2)
			const styleSummaryLinks = anchors(summaries[0])
			assert.deepEqual(
				styleSummaryLinks.map(({ text: label, href }) => [label, href]),
				[["TEE-1", "/web/purchase/items/TEE-1"]],
			)
			const lotSummaryLinks = anchors(summaries[1])
			assert.deepEqual(
				lotSummaryLinks.map(({ text: label, href }) => [label, href]),
				[
					["LOT-1", "/web/purchase/lots/LOT-1"],
					["TEE-1", "/web/purchase/items/TEE-1"],
				],
			)

			for (const summaryAnchor of [...styleSummaryLinks, ...lotSummaryLinks]) {
				const event = clickEvent()
				triggerClick(summaryAnchor.node, event)
				assert.equal(event.stopped, true, `clicking ${summaryAnchor.text} in <summary> must stop propagation`)
				assert.equal(event.prevented, true, `left-clicking ${summaryAnchor.text} must use SPA navigation`)
			}
			assert.deepEqual(pushed, ["/purchase/items/TEE-1", "/purchase/lots/LOT-1", "/purchase/items/TEE-1"])

			const allLinks = anchors(root).map(({ text: label, href }) => [label, href])
			assert.ok(allLinks.some(([label, href]) => label === "CP/001" && href === "/web/cutting/plans/CP%2F001"), "cutting plan linked")
			assert.ok(allLinks.some(([label, href]) => label === "RIB-WHITE-30" && href === "/web/purchase/items/RIB-WHITE-30"), "style cloth item linked")
			assert.ok(allLinks.some(([label, href]) => label === "JERSEY-RED-28" && href === "/web/purchase/items/JERSEY-RED-28"), "lot cloth item linked")
		} finally {
			root.__vue_app__.unmount()
		}
	})
})

test("ClothTable links cloth_item_variant and falls back cleanly for empty or unreadable rows", async () => {
	await withReadable(["Item"], () => {
		const ClothTable = loadComponent(resolve("frontend/src/departments/cutting/reports/ClothTable.vue"), {
			...routerModules("/cutting/reports"),
			"../../../components/reports/reportUtils.js": reportUtils,
		})
		const root = mountComponent(ClothTable, {
			rows: [
				{ cloth_item_variant: "RIB/01", cloth_type: "Rib", colour: "Red", dia: "30", required_weight: 2 },
				{ cloth_item_variant: "", cloth_type: "Rib", colour: "Blue", dia: "30", required_weight: 1 },
			],
			totals: { required: 3, received: 0, used: 0, balance: 0 },
		})
		try {
			assert.deepEqual(
				anchors(root).map(({ text: label, href }) => [label, href]),
				[["RIB/01", "/web/purchase/items/RIB%2F01"]],
			)
		} finally {
			root.__vue_app__.unmount()
		}
	})

	await withReadable([], () => {
		const ClothTable = loadComponent(resolve("frontend/src/departments/cutting/reports/ClothTable.vue"), {
			...routerModules("/cutting/reports"),
			"../../../components/reports/reportUtils.js": reportUtils,
		})
		const root = mountComponent(ClothTable, {
			rows: [{ cloth_item_variant: "RIB/01", cloth_type: "Rib" }],
		})
		try {
			assert.equal(anchors(root).length, 0)
			assert.ok(text(root).includes("RIB/01"))
		} finally {
			root.__vue_app__.unmount()
		}
	})
})

test("CutBundleBalanceReport links base and user-added Link columns, skips excluded DocTypes and total rows", async () => {
	const baseColumns = [
		{ fieldname: "lot", label: "Lot", fieldtype: "Link", options: "SD YRP Lot" },
		{ fieldname: "supplier", label: "Supplier", fieldtype: "Link", options: "Supplier" },
		{ fieldname: "supplier_name", label: "Supplier Name", fieldtype: "Data" },
		{ fieldname: "item", label: "Item", fieldtype: "Link", options: "Item" },
		{ fieldname: "qty", label: "Quantity", fieldtype: "Int" },
	]
	const linkedColumns = [
		{ key: "linked:lot:production_order", kind: "linked", source_column: "lot", target_field: "production_order", fieldname: "production_order", label: "Lot · Production Order", fieldtype: "Link", options: "YRP Production Order", visible: true },
		{ key: "linked:lot:warehouse", kind: "linked", source_column: "lot", target_field: "warehouse", fieldname: "warehouse", label: "Lot · Warehouse", fieldtype: "Link", options: "Warehouse", visible: true },
	]
	const sourceRows = Vue.shallowRef([
		{
			name: "ROW-1",
			lot: "LOT-10",
			supplier: "SUP/1",
			supplier_name: "Alpha Stitching",
			item: "STYLE-1",
			qty: 40,
			__linked: { lot: { production_order: "PPO-9", warehouse: "WH-MAIN" } },
		},
		{
			is_total_row: true,
			lot: "Total",
			supplier: "SUP/1",
			item: "STYLE-1",
			qty: 40,
		},
	])

	await withReadable(["SD YRP Lot", "Supplier", "Item", "YRP Production Order", "Warehouse"], async () => {
		const Report = loadComponent(resolve("frontend/src/departments/cut-panel-store/CutBundleBalanceReport.vue"), {
			...routerModules("/cut-panel-store/reports"),
			"primevue/button": (props) => Vue.h("button", props),
			"../../composables/useIncrementalRows.js": incrementalRows,
			"../../composables/useInlineFilters.js": inlineFilters,
			"../../composables/useWebReport.js": {
				useWebReport: () => ({
					state: Vue.ref("ready"),
					sourceColumns: Vue.ref(baseColumns),
					sourceRows,
					job: Vue.ref(null),
					activeFilters: Vue.ref(null),
					generate: async () => {},
					filtersChanged() {},
					clear() {},
				}),
			},
			"../../composables/useReportColumns.js": {
				useReportColumns: () => {
					const displayColumns = Vue.computed(() => [...reconcileReportLayout(baseColumns, null), ...linkedColumns])
					return {
						columns: displayColumns,
						displayColumns,
						rows: sourceRows,
						linkSources: Vue.ref({}),
						fieldsBySource: Vue.ref({}),
						loadLayout() {},
						cellValue: reportCellValue,
						cellAlign: () => "",
					}
				},
			},
			"../../components/common/LinkField.vue": () => null,
			"../../components/reports/ReportColumnPicker.vue": () => null,
			"../../components/reports/ReportFilterRow.vue": () => null,
			"../../components/reports/ReportRunStatus.vue": () => null,
			"../../components/reports/reportFilterState.js": { cutBundleFormFilters: (request) => request },
			"../../components/reports/ReportShell.vue": shellStub,
			"../../components/reports/reportUtils.js": { number: (value) => String(value ?? "") },
			"../../utils/dateFormat.js": { formatDisplayByFieldtype },
		})

		const root = mountComponent(Report)
		try {
			await tick()
			const bodyRows = nodes(nodes(root, "tbody")[0], "tr")
			assert.equal(bodyRows.length, 2)
			const [dataRow, totalRow] = bodyRows

			assert.deepEqual(
				anchors(dataRow).map(({ text: label, href }) => [label, href]),
				[
					["LOT-10", "/web/purchase/lots/LOT-10"],
					["SUP/1", "/web/merch/suppliers/SUP%2F1"],
					["STYLE-1", "/web/purchase/items/STYLE-1"],
					["PPO-9", "/web/sales/production-orders/PPO-9"],
				],
			)
			assert.ok(text(dataRow).includes("WH-MAIN"), "excluded Warehouse linked column still renders plain text")
			assert.ok(text(dataRow).includes("Alpha Stitching"))
			assert.equal(anchors(totalRow).length, 0, "total row cells must never be linked")
		} finally {
			root.__vue_app__.unmount()
		}
	})
})

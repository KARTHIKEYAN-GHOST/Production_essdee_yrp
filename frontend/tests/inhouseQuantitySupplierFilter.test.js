import assert from "node:assert/strict"
import test from "node:test"
import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"
import * as reportFilters from "../src/departments/planning/reports/productionReportFilters.js"
import * as blocks from "../src/departments/planning/reports/inhouseQuantityBlocks.js"

async function mountReport(query = {}) {
	const requests = []
	const empty = () => Vue.ref([])
	const component = loadComponent(new URL("../src/departments/planning/reports/InhouseQuantityReport.vue", import.meta.url).pathname, {
		"primevue/button": () => null,
		"vue-router": { useRoute: () => Vue.reactive({ query }) },
		"../../../components/reports/ReportShell.vue": Vue.defineComponent({ emits: ["generate", "reset"], setup: (_props, { slots, emit }) => () => Vue.h("report-shell", {
			onGenerate: () => emit("generate"), onReset: () => emit("reset"),
		}, slots.filters?.()) }),
		"../../../components/reports/ReportDocumentLink.vue": (props) => Vue.h("a", props, String(props.label ?? props.name ?? "")),
		"../../../components/reports/ReportRunStatus.vue": () => null,
		"../../../composables/useWebReport.js": { useWebReport: () => ({
			sourceColumns: empty(), sourceRows: empty(), activeFilters: Vue.ref(null), payload: Vue.ref(null),
			filtersChanged() {}, clear() {}, generate: async request => requests.push(request),
		}) },
		"./PlanningReportTable.vue": () => null,
		"./usePlanningQuantityColumns.js": { usePlanningQuantityColumns: () => ({ columns: empty(), rows: empty(), cellAlign() {}, formattedCell() {} }) },
		"../../../components/common/LinkField.vue": props => Vue.h("filter-link", props),
		"./productionReportFilters.js": reportFilters,
		"./inhouseQuantityBlocks.js": blocks,
	})
	const root = mountComponent(component, {})
	await Vue.nextTick()
	return { root, requests, field: label => findNodes(root, node => node.type === "filter-link" && node.props.label === label)[0] }
}

test("In-house Quantity offers an optional Supplier link filter", async () => {
	const { root, field } = await mountReport()
	try {
		const supplier = field("Supplier")
		assert.ok(supplier, "Supplier filter is missing")
		assert.equal(supplier.props.doctype, "Supplier")
		assert.ok(!supplier.props.required)
	} finally { root.__vue_app__.unmount() }
})

test("In-house Quantity sends the Supplier only when it is filled", async () => {
	const { root, requests, field } = await mountReport({ lot: "LOT-1", process: "Stitching" })
	try {
		assert.deepEqual(requests, [{ lot: "LOT-1", process: "Stitching" }])
		field("Supplier").props["onUpdate:modelValue"]("SUP-1")
		await Vue.nextTick()
		findNodes(root, node => node.type === "report-shell")[0].props.onGenerate()
		assert.deepEqual(requests.at(-1), { lot: "LOT-1", process: "Stitching", supplier: "SUP-1" })
		findNodes(root, node => node.type === "report-shell")[0].props.onReset()
		await Vue.nextTick()
		assert.equal(field("Supplier").props.modelValue, "")
	} finally { root.__vue_app__.unmount() }
})

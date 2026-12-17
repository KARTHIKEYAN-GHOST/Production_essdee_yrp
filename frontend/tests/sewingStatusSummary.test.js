import assert from "node:assert/strict"
import fs from "node:fs"
import { resolve } from "node:path"
import test from "node:test"
import { computed, ref } from "vue"
import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"

function setup(payload) {
	const source = fs.readFileSync(new URL("../src/departments/sewing/reports/SewingStatusSummary.vue", import.meta.url), "utf8")
		.split("<script setup>")[1].split("</script>")[0].replace(/^import .*$/gm, "")
	const filters = { lot: [], item: [], colour: [], part: [], fromDate: "", toDate: "", showClosed: false, deliveredFrom: "", deliveredTo: "" }
	return new Function("defineProps", "useSewingContext", "ref", "computed", "watch", "onBeforeUnmount", "getSewingStatusSummary",
		`${source}\ndata.value = arguments[7]; return { columns, visible, totals, options, filters: props.filters }`)(
		() => ({ filters }), () => ({ supplier: ref("S-0172"), beginRequest() {}, isCurrent() { return true } }),
		ref, computed, () => {}, () => {}, () => {}, payload,
	)
}

test("Status Summary resolves Work Order Status from the API field while keeping blank readiness", () => {
	const state = setup({
		header1: ["Item", "SD YRP Lot", "Colour", "Part"], header2: ["Order Qty"],
		header3: ["Ready for Checking", "Work Order Status"],
		data: [{ is_total: true }, { item: "Shirt", lot: "L1", colour: "Blue", part: "", "Order Qty": 10, "Ready for Checking": "", work_order_status: "Open" }],
	})
	const cells = Object.fromEntries(state.columns.value.map(column => [column.label, state.visible.value[0][column.key]]))
	assert.equal(cells["Work Order Status"], "Open")
	assert.equal(cells["Ready for Checking"], "")
	assert.equal(cells.Item, "Shirt")
	assert.equal(cells["SD YRP Lot"], "L1")
	assert.equal(cells["Order Qty"], 10)
})

test("Status Summary preserves readiness and authoritative quantities while filtering lots", () => {
	const state = setup({
		header1: ["Item", "SD YRP Lot"], header2: ["Order Qty"], header3: ["Ready for AQL", "Work Order Status"],
		data: [{ is_total: true },
			{ item: "Shirt", lot: "L1", "Order Qty": 10, "Ready for AQL": "", work_order_status: "Open" },
			{ item: "Shirt", lot: "L2", "Order Qty": 20, "Ready for AQL": "Under AQL", work_order_status: "Open" }],
	})
	state.filters.lot = ["L2"]
	assert.equal(state.visible.value.length, 1)
	assert.equal(state.visible.value[0]["Ready for AQL"], "Under AQL")
	assert.equal(state.totals.value["Order Qty"], 20)
})

test("Status Summary Lot filter options show the lot's item as a searchable description", () => {
	const state = setup({
		header1: ["Item", "SD YRP Lot"], header2: ["Order Qty"], header3: [],
		data: [{ item: "Maze Capri", lot: "F0325-65", "Order Qty": 1 }, { item: "Maze Capri", lot: "F0325-65", "Order Qty": 2 }, { item: "Tank Top", lot: "C0925-59", "Order Qty": 3 }],
	})
	assert.deepEqual(state.options("lot"), [
		{ label: "F0325-65", value: "F0325-65", description: "Maze Capri" },
		{ label: "C0925-59", value: "C0925-59", description: "Tank Top" },
	])
	assert.deepEqual(state.options("item"), [
		{ label: "Maze Capri", value: "Maze Capri", description: "" },
		{ label: "Tank Top", value: "Tank Top", description: "" },
	])
	const source = fs.readFileSync(new URL("../src/departments/sewing/reports/SewingStatusSummary.vue", import.meta.url), "utf8")
	assert.match(source, /<MultiSelectField v-for="field in identities"/)
})

test("Item Summary Lot filter renders lot options with item descriptions", () => {
	const source = fs.readFileSync(new URL("../src/departments/sewing/reports/SewingItemSummary.vue", import.meta.url), "utf8")
	assert.match(source, /<MultiSelectField input-id="item-summary-lots"[^>]*:options="lotOptions"/)
	assert.match(source, /description: options\.value\.lotItems\[lot\]/)
	assert.match(source, /lotItems: result\?\.lot_items \|\| \{\}/)
})

test("Status Summary marks FI, Input, Delivered and Last Sewing Output columns as dates", () => {
	const state = setup({ header1: ["Item", "FI Date", "Input Date", "Delivered Date", "Last Sewing Output", "Total Running Days"], header2: [], header3: [], data: [] })
	const types = Object.fromEntries(state.columns.value.map(column => [column.label, column.fieldtype]))
	assert.deepEqual(types, { Item: undefined, "FI Date": "Date", "Input Date": "Date", "Delivered Date": "Date", "Last Sewing Output": "Date", "Total Running Days": undefined })
	const deliveredCol = state.columns.value.find(column => column.label === "Delivered Date")
	assert.ok(deliveredCol.width > 0)
})

const tick = async () => {
	await new Promise((done) => setImmediate(done))
	await Vue.nextTick()
}

function mountStatusSummary(apiSpy) {
	const supplier = Vue.ref("S-0172")
	const generation = Vue.ref(0)
	const DateFieldStub = Vue.defineComponent({
		props: ["modelValue", "label", "inputId", "disabled"],
		emits: ["update:modelValue"],
		setup(p, { emit }) {
			return () => Vue.h("input", {
				type: "text",
				class: "date-field-stub",
				"data-label": p.label,
				id: p.inputId,
				value: p.modelValue,
				onInput: (e) => emit("update:modelValue", e.target.value),
			})
		},
	})
	const CheckboxStub = Vue.defineComponent({
		props: ["modelValue", "inputId", "binary", "disabled"],
		emits: ["update:modelValue"],
		setup(p, { emit }) {
			return () => Vue.h("input", {
				type: "checkbox",
				class: "checkbox-stub",
				id: p.inputId,
				checked: Boolean(p.modelValue),
				onChange: (e) => emit("update:modelValue", Boolean(e.target.checked)),
			})
		},
	})
	const ErrorStub = Vue.defineComponent({
		props: ["message"],
		setup: (p) => () => Vue.h("div", { class: "error-dialog-stub", "data-message": p.message || "" }, p.message || ""),
	})
	const ShellStub = Vue.defineComponent({
		props: ["title", "loading", "generated", "hasResults"],
		emits: ["generate", "reset"],
		setup(_, { slots, emit }) {
			return () => Vue.h("div", { class: "report-shell-stub" }, [
				Vue.h("div", { class: "filters-slot" }, slots.filters?.()),
				Vue.h("button", { type: "button", class: "generate-btn", onClick: () => emit("generate") }, "Generate"),
				Vue.h("button", { type: "button", class: "reset-btn", onClick: () => emit("reset") }, "Reset"),
				slots.default?.(),
			])
		},
	})
	const noopStub = (tag) => Vue.defineComponent({ setup: () => () => Vue.h(tag) })
	const Component = loadComponent(
		resolve("frontend/src/departments/sewing/reports/SewingStatusSummary.vue"),
		{
			"primevue/checkbox": CheckboxStub,
			"../../../api/sewing.js": { getSewingStatusSummary: apiSpy },
			"../../../components/common/DateField.vue": DateFieldStub,
			"../../../components/common/MultiSelectField.vue": noopStub("multi-select-field"),
			"../../../components/documents/DocumentErrorDialog.vue": ErrorStub,
			"../../../components/reports/ReportShell.vue": ShellStub,
			"../components/SewingReportMatrix.vue": noopStub("sewing-report-matrix"),
			"../useSewingContext.js": {
				useSewingContext: () => ({
					supplier,
					beginRequest: () => ++generation.value,
					isCurrent: (g) => g === generation.value,
				}),
			},
		},
	)
	const filters = Vue.reactive({
		lot: [], item: [], colour: [], part: [], fromDate: "", toDate: "",
		showClosed: false, deliveredFrom: "", deliveredTo: "",
	})
	const root = mountComponent(Component, { filters })
	return { root, filters }
}

test("Status Summary checkbox shows/hides Delivered Date pickers, passes closed params, and validates From > To", async () => {
	const calls = []
	const apiSpy = async (supplier, opts) => {
		calls.push({ supplier, opts })
		return { header1: ["Item"], header2: ["Order Qty"], header3: [], data: [] }
	}
	const { root, filters } = mountStatusSummary(apiSpy)
	await tick()

	// Initial unticked state: no Delivered From/To date pickers, default open request
	const dateLabels = () => findNodes(root, (n) => n.props?.class === "date-field-stub").map((n) => n.props["data-label"])
	assert.deepEqual(dateLabels(), ["Input From Date", "Input To Date"])
	assert.equal(calls.length, 1)
	assert.equal(calls[0].supplier, "S-0172")
	assert.ok(!calls[0].opts?.closed)

	// Tick "Show Closed Work Orders" -> date pickers appear and API called with closed=true
	filters.showClosed = true
	await tick()
	assert.deepEqual(dateLabels(), ["Input From Date", "Input To Date", "Delivered From Date", "Delivered To Date"])
	assert.equal(calls.length, 2)
	assert.deepEqual(calls[1], {
		supplier: "S-0172",
		opts: { closed: true, deliveredFrom: "", deliveredTo: "" },
	})

	// Set valid Delivered Date range -> API called with deliveredFrom & deliveredTo
	filters.deliveredFrom = "2026-05-01"
	filters.deliveredTo = "2026-05-31"
	await tick()
	assert.equal(calls.length, 3)
	assert.deepEqual(calls[2], {
		supplier: "S-0172",
		opts: { closed: true, deliveredFrom: "2026-05-01", deliveredTo: "2026-05-31" },
	})

	// Reversed range (From > To) -> error shown, API NOT called
	filters.deliveredFrom = "2026-06-10"
	filters.deliveredTo = "2026-06-01"
	await tick()
	assert.equal(calls.length, 3)
	const errorNode = findNodes(root, (n) => n.props?.class === "error-dialog-stub")[0]
	assert.match(errorNode.props["data-message"], /Delivered From Date cannot be after Delivered To Date/i)

	// Untick -> hides Delivered Date pickers, clears dates, reloads open WOs
	filters.showClosed = false
	await tick()
	assert.deepEqual(dateLabels(), ["Input From Date", "Input To Date"])
	assert.equal(filters.deliveredFrom, "")
	assert.equal(filters.deliveredTo, "")
	assert.equal(calls.length, 4)
	assert.ok(!calls[3].opts?.closed)

	root.__vue_app__.unmount()
})

test("Desk StatusSummaryTab wires Show Closed Work Orders checkbox and Delivered Date pickers", () => {
	const deskSource = fs.readFileSync(
		new URL("../../essdee_yrp/public/js/SewingPlan/components/StatusSummaryTab.vue", import.meta.url),
		"utf8",
	)
	assert.match(deskSource, /Show Closed Work Orders/)
	assert.match(deskSource, /Delivered From Date/)
	assert.match(deskSource, /Delivered To Date/)
	assert.match(deskSource, /closed/)
	assert.match(deskSource, /delivered_from/)
	assert.match(deskSource, /delivered_to/)
})

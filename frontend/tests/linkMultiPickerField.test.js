import assert from "node:assert/strict"
import test from "node:test"
import * as Vue from "vue"

import { findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"

const pickerPath = new URL("../src/components/common/LinkMultiPickerField.vue", import.meta.url).pathname

async function flush() {
	for (let i = 0; i < 6; i += 1) await Vue.nextTick()
	await new Promise((resolve) => setTimeout(resolve, 0))
	for (let i = 0; i < 4; i += 1) await Vue.nextTick()
}

test("LinkMultiPickerField searches, toggles multiple options, removes single chip and clears all", async () => {
	const searches = []
	const selected = Vue.ref([])
	const popoverOpen = Vue.ref(false)
	const supplierRows = [
		{ name: "SUP-1", label: "Knitting-1" },
		{ name: "SUP-2", label: "Dyeing-1" },
		{ name: "SUP-3", label: "Stentering-1" },
	]
	const PopoverStub = Vue.defineComponent({
		emits: ["show", "hide"],
		setup(_p, { slots, emit, expose }) {
			expose({
				toggle() {
					popoverOpen.value = !popoverOpen.value
					emit(popoverOpen.value ? "show" : "hide")
				},
				hide() {
					popoverOpen.value = false
					emit("hide")
				},
			})
			return () => popoverOpen.value ? Vue.h("pv-popover", slots.default?.()) : null
		},
	})

	const component = loadComponent(pickerPath, {
		"primevue/popover": PopoverStub,
		"../../api/frappe.js": {
			searchLink: async (_doctype, text) => {
				searches.push(text)
				const q = String(text || "").toLowerCase()
				return supplierRows.filter((row) => !q || row.label.toLowerCase().includes(q))
			},
		},
		"../../utils/dateFormat.js": { formatDatesInText: (v) => v },
	})

	const wrapper = Vue.defineComponent({
		setup() { return { selected } },
		render() {
			return Vue.h(component, {
				modelValue: this.selected,
				doctype: "Supplier",
				label: "Supplier",
				delay: 0,
				"onUpdate:modelValue": (next) => { selected.value = next },
			})
		},
	})

	const root = mountComponent(wrapper)
	try {
		const trigger = findNodes(root, (n) => n.type === "div" && n.props.role === "combobox")[0]
		assert.ok(trigger)
		trigger.props.onClick({})
		await flush()

		assert.deepEqual(searches, [""])
		const options = findNodes(root, (n) => n.type === "button" && n.props.role === "option")
		assert.equal(options.length, 3)

		// Toggle first two suppliers
		options[0].props.onClick()
		await flush()
		options[1].props.onClick()
		await flush()
		assert.deepEqual(selected.value, ["SUP-1", "SUP-2"])

		// Selected chips render directly inside the field itself
		const triggerChips = findNodes(root, (n) => n.type === "span" && n.props.class === "link-multi-picker__trigger-chip")
		assert.equal(triggerChips.length, 2)

		// Remove one supplier directly from the chip inside the field
		const triggerRemove = findNodes(root, (n) => n.type === "button" && n.props.class === "link-multi-picker__trigger-chip-remove")
		assert.equal(triggerRemove.length, 2)
		triggerRemove[0].props.onClick({ stopPropagation() {} })
		await flush()
		assert.deepEqual(selected.value, ["SUP-2"])

		// Clear all from trigger clear button
		const clearBtn = findNodes(root, (n) => n.type === "button" && n.props.class === "link-multi-picker__clear")[0]
		assert.ok(clearBtn)
		clearBtn.props.onClick({ stopPropagation() {} })
		await flush()
		assert.deepEqual(selected.value, [])
	} finally {
		root.__vue_app__.unmount()
	}
})

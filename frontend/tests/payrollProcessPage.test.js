import assert from "node:assert/strict"
import test from "node:test"
import { fileURLToPath } from "node:url"
import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"

const componentPath = (name) => fileURLToPath(new URL(`../src/departments/hr/payroll/components/${name}`, import.meta.url))
const rules = await import("../src/departments/hr/payroll/payrollRules.js")
const entryTable = await import("../src/components/common/childGrid/entryTable.js")
const stub = (tag) => (props, { slots }) => Vue.h(tag, props, slots?.default?.())
const textOf = (node) => (node == null ? "" : [node.text, ...(node.children || []).map(textOf)].join(" "))
const hasClass = (name) => (node) => String(node.props?.class || "").split(/\s+/).includes(name) || (typeof node.props?.class === "object" && node.props.class?.[name])

function mountStepper(props) {
	const component = loadComponent(componentPath("PayrollStepper.vue"), { "../payrollRules.js": rules })
	return mountComponent(component, props)
}

function mountBulkBar(props) {
	const component = loadComponent(componentPath("PayrollBulkBar.vue"), { "primevue/button": stub("button"), "../payrollRules.js": rules })
	return mountComponent(component, props)
}

test("stepper highlights the status step and opens only reachable steps", () => {
	for (const [status, active] of [["Draft", "wages"], ["PF Pending", "pf"], ["PF Approved", "deductions"], ["Review", "review"]]) {
		const root = mountStepper({ activeStep: rules.stepForStatus(status), status, reachable: rules.reachableSteps(status) })
		const steps = findNodes(root, (node) => node.type === "button")
		const activeIndex = rules.STEPS.findIndex((step) => step.key === active)
		assert.equal(steps[activeIndex].props["aria-current"], "step", `${status} highlights ${active}`)
		assert.equal(steps.filter((node) => node.props.disabled).length, rules.STEPS.length - rules.reachableSteps(status).length)
	}
	const submitted = mountStepper({ activeStep: "done", status: "Submitted", reachable: rules.reachableSteps("Submitted") })
	assert.match(textOf(submitted), /Submitted/)
})

test("bulk bar shows only with a selection and an action or hint", () => {
	assert.equal(findNodes(mountBulkBar({ count: 0, actions: ["canteen"] }), hasClass("payroll-bulk")).length, 0)
	assert.equal(findNodes(mountBulkBar({ count: 2, actions: [] }), hasClass("payroll-bulk")).length, 0)
	const hint = mountBulkBar({ count: 2, actions: [], hint: "Pick the Canteen filter to set amounts" })
	assert.match(textOf(hint), /Pick the Canteen filter/)
	const hostel = mountBulkBar({ count: 3, ...rules.bulkActionsFor("wages", "hostel", "Draft") })
	assert.match(textOf(hostel), /3 selected/)
	assert.match(textOf(hostel), /Canteen ₹/)
	assert.doesNotMatch(textOf(hostel), /Hostel ₹/)
	const migrant = mountBulkBar({ count: 3, ...rules.bulkActionsFor("wages", "migrant", "Draft") })
	assert.match(textOf(migrant), /Canteen ₹/)
	assert.doesNotMatch(textOf(migrant), /Hostel ₹/)
})

test("review summary leaves out skipped issue rows and says so", () => {
	const component = loadComponent(componentPath("PayrollReview.vue"), { "primevue/button": stub("button"), "../payrollRules.js": rules })
	const rows = [
		{ name: "r1", employee: "E1", salary_amount: 1000, net_amount: 900, total_deductions: 100, salary_mode: "Bank", issueList: [] },
		{ name: "r2", employee: "E2", salary_amount: 700, net_amount: 700, total_deductions: 0, salary_mode: "Cash", issueList: ["Bank account not approved"] },
	]
	const text = textOf(mountComponent(component, { doc: { total_net: 1600, total_salary: 1700 }, rows }))
	assert.match(text, /1 employee\(s\) with issues are skipped/)
	assert.ok(!text.includes("1,600") && !text.includes("1,700"), "server totals that include the skipped row are not shown")
	assert.ok(text.includes("900"))
})

test("employee dialog shows why a save failed in its own footer", () => {
	const slots = (tag) => (props, { slots: given }) => Vue.h(tag, props, Object.values(given || {}).map((slot) => slot?.()))
	const component = loadComponent(componentPath("PayrollEmployeeDialog.vue"), {
		"primevue/dialog": slots("dialog"), "primevue/button": stub("button"), "primevue/select": stub("select"),
		"primevue/tabs": slots("div"), "primevue/tablist": slots("div"), "primevue/tab": slots("div"), "primevue/tabpanels": slots("div"), "primevue/tabpanel": slots("div"),
		"../payrollRules.js": rules,
	})
	const row = { name: "r1", employee: "E1", employee_name: "Arun", issueList: [], salary_amount: 1000, net_amount: 1000 }
	const text = textOf(mountComponent(component, { visible: true, row, status: "PF Approved", error: "Document has been modified" }))
	assert.match(text, /Not saved: Document has been modified/)
})

function loadPayrollTable() {
	return loadComponent(componentPath("PayrollTable.vue"), {
		"primevue/button": stub("button"), "primevue/select": stub("select"), "primevue/inputtext": stub("input"), "primevue/checkbox": stub("input"),
		"primevue/iconfield": stub("span"), "primevue/inputicon": stub("span"), "primevue/multiselect": stub("select"),
		"../payrollRules.js": rules,
		"../../../../components/common/childGrid/entryTable.js": entryTable,
	})
}

function mountTable(props) {
	return mountComponent(loadPayrollTable(), props)
}

const tableRow = (extra = {}) => ({ name: "r1", employee: "E1", employee_name: "Arun", department: "Sewing", issueList: [], localFields: [],
	salary_amount: 1000, net_amount: 1000, canteen_amount: 0, ...extra })

test("table shows each employee's own unit, not the process filter", () => {
	const rows = [tableRow()]
	const profiles = new Map([["E1", { name: "E1", branch: "Unit 2" }]])
	const text = textOf(mountTable({ step: "deductions", rows, poolRows: rows, allRows: rows, status: "PF Approved", branch: "", profiles }))
	assert.match(text, /Unit 2 · Sewing/)
	assert.ok(!text.includes("All units"))
})

test("a negative typed into a cell already at 0 is reset to 0 in the cell", () => {
	const rows = [tableRow()]
	const edits = []
	const root = mountTable({ step: "deductions", rows, poolRows: rows, allRows: rows, status: "PF Approved", editable: true, onEdit: (...args) => edits.push(args) })
	const input = findNodes(root, (node) => node.type === "input" && node.props?.["data-key"] === "canteen_amount")[0]
	assert.ok(input, "canteen cell is editable")
	const target = { value: "-50", classList: { remove() {}, toggle() {} } }
	input.props.onChange({ target })
	assert.equal(target.value, 0)
	assert.deepEqual(edits.at(-1), ["r1", { canteen_amount: 0 }])
})

test("in-flight typed value survives a re-render and commits once when exiting the field", async () => {
	const rows = [tableRow({ shift_rate: 350, pf: 0, esi: 0 })]
	const edits = []
	const component = loadPayrollTable()
	const state = Vue.reactive({ rows, poolRows: rows, allRows: rows, profiles: new Map([["E1", { name: "E1", sd_uan: "1", sd_esic: "2" }]]) })
	const wrapper = Vue.defineComponent({
		setup() {
			return () => Vue.h(component, {
				step: "wages", rows: state.rows, poolRows: state.poolRows, allRows: state.allRows,
				status: "Draft", editable: true, profiles: state.profiles,
				onEdit: (...args) => edits.push(args),
			})
		},
	})
	const root = mountComponent(wrapper, {})
	const rateInput = () => findNodes(root, (node) => node.type === "input" && node.props?.["data-key"] === "shift_rate")[0]
	const pfInput = () => findNodes(root, (node) => node.type === "input" && node.props?.["data-key"] === "pf")[0]
	const target = { value: "420", title: "", classList: { remove() {}, toggle() {} } }
	// User types 420 without exiting yet
	rateInput().props.onInput({ target })
	// Simulate a background save or profile reload replacing rows/profiles before the user exits
	state.rows = [tableRow({ shift_rate: 350, pf: 0, esi: 0 })]
	state.profiles = new Map([["E1", { name: "E1", sd_uan: "1", sd_esic: "2", branch: "Unit - 2" }]])
	await Vue.nextTick()
	assert.equal(rateInput().props.value, "420", "re-render must not reset active cell back to old rate 350")
	// User exits field (blur commits even if change did not fire; subsequent change/blur does not double-emit)
	rateInput().props.onBlur({ target })
	await Vue.nextTick()
	assert.deepEqual(edits, [["r1", { shift_rate: 420 }]])
	// Simulate row updated after edit; a follow-up blur without new input is a no-op
	state.rows = [tableRow({ shift_rate: 420, pf: 0, esi: 0 })]
	await Vue.nextTick()
	rateInput().props.onBlur({ target: { value: "420", title: "", classList: { remove() {}, toggle() {} } } })
	assert.equal(edits.length, 1, "exiting without typing again must not double-emit")
	// Same for PF in the PF step while a previous cell's save completes
	const pfState = Vue.reactive({ rows: [tableRow({ shift_rate: 420, pf: 0, esi: 0 })], profiles: state.profiles })
	const pfWrapper = Vue.defineComponent({
		setup() {
			return () => Vue.h(component, {
				step: "pf", rows: pfState.rows, poolRows: pfState.rows, allRows: pfState.rows,
				status: "PF Pending", editContext: { isApprover: true }, editable: true, profiles: pfState.profiles,
				onEdit: (...args) => edits.push(args),
			})
		},
	})
	const pfRoot = mountComponent(pfWrapper, {})
	const pfCell = () => findNodes(pfRoot, (node) => node.type === "input" && node.props?.["data-key"] === "pf")[0]
	const pfTarget = { value: "180", title: "", classList: { remove() {}, toggle() {} } }
	pfCell().props.onInput({ target: pfTarget })
	pfState.rows = [tableRow({ shift_rate: 420, pf: 0, esi: 0 })]
	await Vue.nextTick()
	assert.equal(pfCell().props.value, "180", "re-render must not reset active PF cell back to 0")
	pfCell().props.onBlur({ target: pfTarget })
	assert.deepEqual(edits.at(-1), ["r1", { pf: 180 }])
})

test("employee dialog says OT shifts and shows the employee's unit", () => {
	const slots = (tag) => (props, { slots: given }) => Vue.h(tag, props, Object.values(given || {}).map((slot) => slot?.()))
	const component = loadComponent(componentPath("PayrollEmployeeDialog.vue"), {
		"primevue/dialog": slots("dialog"), "primevue/button": stub("button"), "primevue/select": stub("select"),
		"primevue/tabs": slots("div"), "primevue/tablist": slots("div"), "primevue/tab": slots("div"), "primevue/tabpanels": slots("div"), "primevue/tabpanel": slots("div"),
		"../payrollRules.js": rules,
	})
	const row = { name: "r1", employee: "E1", employee_name: "Arun", issueList: [], shift_count: 6, payable_days: 5 }
	const text = textOf(mountComponent(component, { visible: true, row, status: "Draft", profiles: new Map([["E1", { name: "E1", branch: "Unit 2", sd_minimum_wages: 450 }]]) }))
	assert.match(text, /OT shifts/)
	assert.ok(!text.includes("Other shifts"))
	assert.match(text, /Unit 2/)
	assert.match(text, /Minimum wages\s+₹450/)
})

test("employee popup keeps Canteen amount closed when Canteen is not ticked, like the table", () => {
	const slots = (tag) => (props, { slots: given }) => Vue.h(tag, props, Object.values(given || {}).map((slot) => slot?.()))
	const component = loadComponent(componentPath("PayrollEmployeeDialog.vue"), {
		"primevue/dialog": slots("dialog"), "primevue/button": stub("button"), "primevue/select": stub("select"),
		"primevue/tabs": slots("div"), "primevue/tablist": slots("div"), "primevue/tab": slots("div"), "primevue/tabpanels": slots("div"), "primevue/tabpanel": slots("div"),
		"../payrollRules.js": rules,
	})
	const canteenInput = (canteen) => {
		const row = { name: "r1", employee: "E1", employee_name: "Arun", canteen, canteen_amount: 100, salary_amount: 100, net_amount: -50, issueList: [] }
		const root = mountComponent(component, { visible: true, row, status: "Draft", profiles: new Map([["E1", { name: "E1" }]]) })
		const label = findNodes(root, (node) => node.type === "label" && textOf(node).includes("Canteen ₹"))[0]
		return label ? findNodes(label, (node) => node.type === "input") : []
	}
	const closed = canteenInput(0)
	assert.equal(closed.length, 1, "Canteen ₹ input found")
	assert.ok(closed[0].props.disabled, "closed when Canteen is not ticked")
	assert.ok(!canteenInput(1)[0].props.disabled, "open when Canteen is ticked")
})

function wireTableDom(root) {
	const wrap = findNodes(root, hasClass("payroll-table-wrap"))[0]
	const tbody = findNodes(root, (node) => node.type === "tbody")[0]
	const trs = findNodes(tbody, (node) => node.type === "tr")
	for (const tr of trs) {
		const rowInputs = findNodes(tr, (node) => node.type === "input")
		for (const input of rowInputs) {
			input.value = String(input.props.value ?? "")
			input.title = input.props.title || ""
			input.focused = 0
			input.selected = 0
			input.blurred = 0
			input.classList = {
				remove() {},
				toggle() {},
				contains: (name) => String(input.props?.class || "").split(/\s+/).includes(name),
			}
			input.focus = () => { input.focused += 1 }
			input.select = () => { input.selected += 1 }
			input.blur = () => { input.blurred += 1 }
			input.closest = (selector) => (selector === "tr" ? tr : null)
		}
		tr.querySelectorAll = (selector) => {
			if (selector === "input.payroll-cell-input:not(:disabled)") {
				return rowInputs.filter((input) => hasClass("payroll-cell-input")(input) && !input.props.disabled)
			}
			return []
		}
	}
	const allInputs = findNodes(wrap, (node) => node.type === "input")
	wrap.querySelectorAll = (selector) => {
		const match = /^input\[data-key="([^"]+)"\]:not\(:disabled\)$/.exec(selector)
		if (match) return allInputs.filter((input) => input.props?.["data-key"] === match[1] && !input.props.disabled)
		return []
	}
	return { wrap, trs, allInputs }
}

function keyEvent(key, target, extra = {}) {
	return {
		key,
		target,
		prevented: false,
		preventDefault() { this.prevented = true },
		...extra,
	}
}

test("ArrowDown and ArrowUp prevent default, commit the entered value, and focus+select the same column on the adjacent enabled row", () => {
	const rows = [
		tableRow({ name: "r1", employee: "E1", employee_name: "Arun", shift_count: 5, canteen: 1, canteen_amount: 100 }),
		tableRow({ name: "r2", employee: "E2", employee_name: "Bala", shift_count: 6, canteen: 0, canteen_amount: 0 }),
		tableRow({ name: "r3", employee: "E3", employee_name: "Charan", shift_count: 4, canteen: 1, canteen_amount: 120 }),
	]
	const edits = []
	const root = mountTable({ step: "wages", rows, poolRows: rows, allRows: rows, status: "Draft", editable: true, onEdit: (...args) => edits.push(args) })
	const { wrap, allInputs } = wireTableDom(root)
	assert.notEqual(wrap.props["data-arrow-nav"], undefined, "table wrapper opts out of global stopPropagation guard")

	const shiftInputs = allInputs.filter((input) => input.props?.["data-key"] === "shift_count")
	assert.equal(shiftInputs.length, 3)

	// ArrowDown on row 1 commits entered value and focuses+selects row 2 same column
	shiftInputs[0].value = "7.5"
	shiftInputs[0].props.onInput({ target: shiftInputs[0] })
	const down = keyEvent("ArrowDown", shiftInputs[0])
	shiftInputs[0].props.onKeydown(down)
	assert.equal(down.prevented, true, "ArrowDown prevents default number decrement")
	assert.deepEqual(edits.at(-1), ["r1", { shift_count: 7.5 }])
	assert.equal(shiftInputs[1].focused, 1)
	assert.equal(shiftInputs[1].selected, 1)

	// ArrowUp on row 2 commits entered value and focuses+selects row 1 same column
	shiftInputs[1].value = "8"
	shiftInputs[1].props.onInput({ target: shiftInputs[1] })
	const up = keyEvent("ArrowUp", shiftInputs[1])
	shiftInputs[1].props.onKeydown(up)
	assert.equal(up.prevented, true, "ArrowUp prevents default number increment")
	assert.deepEqual(edits.at(-1), ["r2", { shift_count: 8 }])
	assert.equal(shiftInputs[0].focused, 1)
	assert.equal(shiftInputs[0].selected, 1)

	// Boundary ArrowUp on first row still prevents default and commits without blurring
	shiftInputs[0].value = "9"
	shiftInputs[0].props.onInput({ target: shiftInputs[0] })
	const topUp = keyEvent("ArrowUp", shiftInputs[0])
	shiftInputs[0].props.onKeydown(topUp)
	assert.equal(topUp.prevented, true)
	assert.deepEqual(edits.at(-1), ["r1", { shift_count: 9 }])
	assert.equal(shiftInputs[0].blurred, 0)

	// Vertical navigation skips disabled cells in the same column (row 2 canteen_amount is disabled)
	const canteenInputs = allInputs.filter((input) => input.props?.["data-key"] === "canteen_amount")
	assert.ok(canteenInputs[1].props.disabled)
	canteenInputs[0].value = "150"
	canteenInputs[0].props.onInput({ target: canteenInputs[0] })
	const skipDown = keyEvent("ArrowDown", canteenInputs[0])
	canteenInputs[0].props.onKeydown(skipDown)
	assert.equal(skipDown.prevented, true)
	assert.deepEqual(edits.at(-1), ["r1", { canteen_amount: 150 }])
	assert.equal(canteenInputs[1].focused, 0)
	assert.equal(canteenInputs[2].focused, 1)
	assert.equal(canteenInputs[2].selected, 1)
})

test("typing a number in an editable cell keeps ArrowLeft and ArrowRight inside the input without committing or jumping", () => {
	const rows = [
		tableRow({ name: "r1", employee: "E1", employee_name: "Arun", canteen: 1, canteen_amount: 100, advance_balance: 2000, advance: 0, employee_via_cash: 0, via_cash: 0, other_deductions: 0 }),
	]
	const edits = []
	const root = mountTable({ step: "deductions", rows, poolRows: rows, allRows: rows, status: "PF Approved", editable: true, onEdit: (...args) => edits.push(args) })
	const { allInputs } = wireTableDom(root)
	const byKey = Object.fromEntries(allInputs.filter((input) => input.props?.["data-key"]).map((input) => [input.props["data-key"], input]))

	// Typing "1500" via onInput into a number cell (selectionStart is null/undefined): ArrowLeft/ArrowRight stay inside
	byKey.advance.value = "1500"
	byKey.advance.props.onInput({ target: byKey.advance })
	for (const key of ["ArrowLeft", "ArrowRight"]) {
		const evt = keyEvent(key, byKey.advance)
		byKey.advance.props.onKeydown(evt)
		assert.equal(evt.prevented, false, `${key} does not preventDefault while editing`)
		assert.equal(edits.length, 0, `${key} does not commit prematurely`)
		assert.equal(byKey.canteen_amount.focused, 0)
		assert.equal(byKey.other_deductions.focused, 0)
	}

	// Even when a cell was reached via keyboard focus+select, typing or pointerdown clears keyboardFocused so arrows edit inside
	byKey.canteen_amount.value = ""
	const enterAdvance = keyEvent("ArrowRight", byKey.canteen_amount)
	byKey.canteen_amount.props.onKeydown(enterAdvance)
	assert.equal(byKey.advance.focused, 1, "reached advance via keyboard")

	byKey.advance.props.onKeydown(keyEvent("1", byKey.advance))
	byKey.advance.value = "1500"
	byKey.advance.props.onInput({ target: byKey.advance })
	const afterTypeLeft = keyEvent("ArrowLeft", byKey.advance)
	byKey.advance.props.onKeydown(afterTypeLeft)
	assert.equal(afterTypeLeft.prevented, false)
	assert.equal(byKey.canteen_amount.focused, 0)

	// Pointerdown on a keyboard-focused cell also clears keyboardFocused
	byKey.canteen_amount.value = ""
	byKey.canteen_amount.props.onKeydown(keyEvent("ArrowRight", byKey.canteen_amount))
	assert.equal(byKey.advance.focused, 2)
	byKey.advance.props.onPointerdown({ target: byKey.advance })
	const afterClickRight = keyEvent("ArrowRight", byKey.advance)
	byKey.advance.props.onKeydown(afterClickRight)
	assert.equal(afterClickRight.prevented, false)
	assert.equal(byKey.other_deductions.focused, 0)
})

test("ArrowRight and ArrowLeft commit and jump across enabled editable cells when keyboard-selected, all-selected, at boundary, or empty", () => {
	const rows = [
		tableRow({ name: "r1", employee: "E1", employee_name: "Arun", canteen: 1, canteen_amount: 100, advance_balance: 500, advance: 200, employee_via_cash: 0, via_cash: 0, other_deductions: 50 }),
		tableRow({ name: "r2", employee: "E2", employee_name: "Bala", canteen: 1, canteen_amount: 80, advance_balance: 500, advance: 0, employee_via_cash: 0, via_cash: 0, other_deductions: 0 }),
	]
	const edits = []
	const root = mountTable({ step: "deductions", rows, poolRows: rows, allRows: rows, status: "PF Approved", editable: true, onEdit: (...args) => edits.push(args) })
	const { trs } = wireTableDom(root)
	const rowByKey = (tr) => Object.fromEntries(findNodes(tr, (node) => node.type === "input" && node.props?.["data-key"]).map((input) => [input.props["data-key"], input]))
	const r1 = rowByKey(trs[0])
	const r2 = rowByKey(trs[1])

	assert.ok(!r1.canteen_amount.props.disabled)
	assert.ok(!r1.advance.props.disabled)
	assert.ok(r1.via_cash.props.disabled, "via_cash is disabled when employee_via_cash is 0")
	assert.ok(!r1.other_deductions.props.disabled)

	// 1. All text selected (selectionStart === 0 && selectionEnd === length): commits and jumps over disabled via_cash
	r1.advance.value = "250"
	r1.advance.props.onInput({ target: r1.advance })
	r1.advance.selectionStart = 0
	r1.advance.selectionEnd = 3
	const rightAllSelected = keyEvent("ArrowRight", r1.advance)
	r1.advance.props.onKeydown(rightAllSelected)
	assert.equal(rightAllSelected.prevented, true)
	assert.deepEqual(edits.at(-1), ["r1", { advance: 250 }])
	assert.equal(r1.via_cash.focused, 0)
	assert.equal(r1.other_deductions.focused, 1)
	assert.equal(r1.other_deductions.selected, 1)

	// 2. Keyboard-focused cell (r1.other_deductions was just focused+selected by ArrowRight, even with selectionStart = null): jumps back over disabled via_cash
	r1.other_deductions.selectionStart = null
	r1.other_deductions.selectionEnd = null
	const leftKeyboardFocused = keyEvent("ArrowLeft", r1.other_deductions)
	r1.other_deductions.props.onKeydown(leftKeyboardFocused)
	assert.equal(leftKeyboardFocused.prevented, true)
	assert.equal(r1.via_cash.focused, 0)
	assert.equal(r1.advance.focused, 1)
	assert.equal(r1.advance.selected, 1)

	// 3. Caret at boundary (selectionStart === selectionEnd === length for ArrowRight; 0 for ArrowLeft)
	r1.other_deductions.value = "75"
	r1.other_deductions.props.onInput({ target: r1.other_deductions })
	r1.other_deductions.selectionStart = 0
	r1.other_deductions.selectionEnd = 0
	const leftAtStart = keyEvent("ArrowLeft", r1.other_deductions)
	r1.other_deductions.props.onKeydown(leftAtStart)
	assert.equal(leftAtStart.prevented, true)
	assert.deepEqual(edits.at(-1), ["r1", { other_deductions: 75 }])
	assert.equal(r1.advance.focused, 2)

	// ArrowLeft at the first editable cell (caret at 0) commits without throwing or preventing default
	r1.canteen_amount.value = "125"
	r1.canteen_amount.props.onInput({ target: r1.canteen_amount })
	r1.canteen_amount.selectionStart = 0
	r1.canteen_amount.selectionEnd = 0
	const firstLeft = keyEvent("ArrowLeft", r1.canteen_amount)
	r1.canteen_amount.props.onKeydown(firstLeft)
	assert.equal(firstLeft.prevented, false)
	assert.deepEqual(edits.at(-1), ["r1", { canteen_amount: 125 }])

	// 4. Empty input (value === "", selectionStart = null): commits and moves horizontally
	r2.advance.props.onPointerdown({ target: r2.advance })
	r2.advance.value = ""
	r2.advance.selectionStart = null
	r2.advance.selectionEnd = null
	const emptyRight = keyEvent("ArrowRight", r2.advance)
	r2.advance.props.onKeydown(emptyRight)
	assert.equal(emptyRight.prevented, true)
	assert.equal(r2.other_deductions.focused, 1)
	assert.equal(r2.other_deductions.selected, 1)
})

test("table renders sortable header buttons only on configured columns per step", () => {
	const rows = [tableRow()]
	const expected = {
		wages: ["canteen", "canteen_amount", "via_cash"],
		pf: ["pf", "esi"],
		deductions: ["advance_balance", "yrp_advance", "advance", "other_deductions"],
	}
	for (const [step, keys] of Object.entries(expected)) {
		const root = mountTable({ step, rows, poolRows: rows, allRows: rows, status: "Draft" })
		const buttons = findNodes(root, (node) => node.type === "button" && hasClass("payroll-sort-btn")(node))
		assert.deepEqual(buttons.map((button) => button.props["data-sort-key"]), keys, `${step} sortable buttons`)
		if (step === "deductions") {
			const otherButton = buttons.find((button) => button.props["data-sort-key"] === "other_deductions")
			assert.match(textOf(otherButton), /Other deduction/)
		}
	}
})

test("clicking a sortable header cycles sort state and updates aria-sort and sort icons", async () => {
	const rows = [tableRow({ pf: 100, esi: 20 })]
	const component = loadPayrollTable()
	const state = Vue.reactive({ sortField: "", sortOrder: 0 })
	const emitted = []
	const wrapper = Vue.defineComponent({
		setup() {
			return () => Vue.h(component, {
				step: "pf", rows, poolRows: rows, allRows: rows, status: "PF Pending",
				sortField: state.sortField, sortOrder: state.sortOrder,
				"onUpdate:sortField": (field) => { emitted.push(["field", field]); state.sortField = field },
				"onUpdate:sortOrder": (order) => { emitted.push(["order", order]); state.sortOrder = order },
			})
		},
	})
	const root = mountComponent(wrapper, {})
	const sortTh = (key) => findNodes(root, (node) => node.type === "th" && findNodes(node, (child) => child.type === "button" && child.props?.["data-sort-key"] === key).length > 0)[0]
	const sortBtn = (key) => findNodes(root, (node) => node.type === "button" && node.props?.["data-sort-key"] === key)[0]
	const sortIconNode = (key) => findNodes(sortBtn(key), (node) => node.type === "i")[0]

	assert.equal(sortTh("pf").props["aria-sort"], "none")
	assert.ok(hasClass("pi-sort-alt")(sortIconNode("pf")))
	assert.equal(sortTh("esi").props["aria-sort"], "none")
	assert.ok(hasClass("pi-sort-alt")(sortIconNode("esi")))

	// Click 1 -> ascending (1)
	sortBtn("pf").props.onClick()
	await Vue.nextTick()
	assert.deepEqual(emitted.slice(-2), [["field", "pf"], ["order", 1]])
	assert.equal(sortTh("pf").props["aria-sort"], "ascending")
	assert.ok(hasClass("pi-sort-amount-up-alt")(sortIconNode("pf")))
	assert.equal(sortTh("esi").props["aria-sort"], "none")
	assert.ok(hasClass("pi-sort-alt")(sortIconNode("esi")))

	// Click 2 -> descending (-1)
	sortBtn("pf").props.onClick()
	await Vue.nextTick()
	assert.deepEqual(emitted.slice(-2), [["field", "pf"], ["order", -1]])
	assert.equal(sortTh("pf").props["aria-sort"], "descending")
	assert.ok(hasClass("pi-sort-amount-down")(sortIconNode("pf")))

	// Click 3 -> reset ("", 0)
	sortBtn("pf").props.onClick()
	await Vue.nextTick()
	assert.deepEqual(emitted.slice(-2), [["field", ""], ["order", 0]])
	assert.equal(sortTh("pf").props["aria-sort"], "none")
	assert.ok(hasClass("pi-sort-alt")(sortIconNode("pf")))
})

test("bulk bar, review, and employee dialog use the Other deduction label", () => {
	const bulkRoot = mountBulkBar({ count: 2, ...rules.bulkActionsFor("deductions", "otherAmount", "PF Approved") })
	const bulkText = textOf(bulkRoot)
	assert.match(bulkText, /Other deduction ₹/)

	const reviewComponent = loadComponent(componentPath("PayrollReview.vue"), { "primevue/button": stub("button"), "../payrollRules.js": rules })
	const reviewRows = [{ name: "r1", employee: "E1", salary_amount: 1000, other_deductions: 50, total_deductions: 50, net_amount: 950, salary_mode: "Cash", issueList: [] }]
	const reviewRoot = mountComponent(reviewComponent, { doc: {}, rows: reviewRows })
	const statLabels = findNodes(reviewRoot, hasClass("payroll-stat")).map((stat) => textOf(findNodes(stat, (node) => node.type === "span")[0]).trim())
	assert.ok(statLabels.includes("Other deduction"))
	assert.ok(!statLabels.includes("Other"))

	const slots = (tag) => (props, { slots: given }) => Vue.h(tag, props, Object.values(given || {}).map((slot) => slot?.()))
	const dialogComponent = loadComponent(componentPath("PayrollEmployeeDialog.vue"), {
		"primevue/dialog": slots("dialog"), "primevue/button": stub("button"), "primevue/select": stub("select"),
		"primevue/tabs": slots("div"), "primevue/tablist": slots("div"), "primevue/tab": slots("div"), "primevue/tabpanels": slots("div"), "primevue/tabpanel": slots("div"),
		"../payrollRules.js": rules,
	})
	const row = { name: "r1", employee: "E1", employee_name: "Arun", salary_amount: 1000, other_deductions: 50, net_amount: 950, issueList: ["Net amount is 0 or less"] }
	const payDialogText = textOf(mountComponent(dialogComponent, { visible: true, row, status: "PF Approved" }))
	assert.match(payDialogText, /Other deduction ₹/)
	const fixDialogRoot = mountComponent(dialogComponent, { visible: true, row, status: "PF Approved", issue: "Net amount is 0 or less" })
	const fixFieldLabels = findNodes(fixDialogRoot, hasClass("payroll-fix-field")).map((field) => textOf(findNodes(field, (node) => node.type === "span")[0]).trim())
	assert.ok(fixFieldLabels.includes("Other deduction"))
	assert.ok(!fixFieldLabels.includes("Other deductions"))
})

test("employee dialog Pay & edit has editable Via cash checkbox that unlocks Via cash amount and clears it when unticked", async () => {
	const slots = (tag) => (props, { slots: given }) => Vue.h(tag, props, Object.values(given || {}).map((slot) => slot?.()))
	const dialogComponent = loadComponent(componentPath("PayrollEmployeeDialog.vue"), {
		"primevue/dialog": slots("dialog"), "primevue/button": stub("button"), "primevue/select": stub("select"),
		"primevue/tabs": slots("div"), "primevue/tablist": slots("div"), "primevue/tab": slots("div"), "primevue/tabpanels": slots("div"), "primevue/tabpanel": slots("div"),
		"../payrollRules.js": rules,
	})
	const saved = []
	const row = { name: "r1", employee: "E1", employee_name: "Arun", salary_amount: 1000, employee_via_cash: 0, via_cash: 0, net_amount: 1000, issueList: [] }
	const root = mountComponent(dialogComponent, {
		visible: true, row, status: "PF Approved", profiles: new Map([["E1", { name: "E1" }]]),
		onSave: (...args) => saved.push(args),
	})
	const fieldInput = (label) => {
		const lbl = findNodes(root, (node) => node.type === "label" && textOf(findNodes(node, (c) => c.type === "span")[0]).trim() === label)[0]
		return lbl ? findNodes(lbl, (node) => node.type === "input")[0] : null
	}
	const viaCheck = () => fieldInput("Via cash")
	const viaAmount = () => fieldInput("Via cash ₹")
	assert.ok(viaCheck(), "Via cash checkbox found")
	assert.ok(!viaCheck().props.disabled, "Via cash checkbox is editable in PF Approved")
	assert.ok(viaAmount().props.disabled, "Via cash ₹ starts disabled when Via cash is unticked")

	// Tick Via cash -> Via cash ₹ unlocks immediately so HR can enter an amount and Save
	viaCheck().props["onUpdate:modelValue"]?.(1)
	viaCheck().props.onChange?.({ target: { checked: true } })
	await Vue.nextTick()
	assert.ok(!viaAmount().props.disabled, "Via cash ₹ unlocks when Via cash is ticked")
	viaAmount().props.onInput({ target: { value: "250" } })
	await Vue.nextTick()
	const saveBtn = findNodes(root, (node) => node.type === "button" && node.props?.label === "Save")[0]
	saveBtn.props.onClick()
	assert.deepEqual(saved.at(-1), ["r1", { employee_via_cash: 1, via_cash: 250 }, {}, false])

	// Unticking Via cash clears an existing via_cash amount back to 0 on Save
	const row2 = { ...row, employee_via_cash: 1, via_cash: 250, net_amount: 750 }
	const saved2 = []
	const root2 = mountComponent(dialogComponent, {
		visible: true, row: row2, status: "PF Approved", profiles: new Map([["E1", { name: "E1" }]]),
		onSave: (...args) => saved2.push(args),
	})
	const fieldInput2 = (label) => {
		const lbl = findNodes(root2, (node) => node.type === "label" && textOf(findNodes(node, (c) => c.type === "span")[0]).trim() === label)[0]
		return lbl ? findNodes(lbl, (node) => node.type === "input")[0] : null
	}
	fieldInput2("Via cash").props["onUpdate:modelValue"]?.(0)
	fieldInput2("Via cash").props.onChange?.({ target: { checked: false } })
	await Vue.nextTick()
	assert.ok(fieldInput2("Via cash ₹").props.disabled, "Via cash ₹ locks when Via cash is unticked")
	const saveBtn2 = findNodes(root2, (node) => node.type === "button" && node.props?.label === "Save")[0]
	saveBtn2.props.onClick()
	assert.deepEqual(saved2.at(-1), ["r1", { employee_via_cash: 0, via_cash: 0 }, {}, false])
})

test("Issues view offers toolbar Delete button and per-row Delete button without a bulk popup Delete", () => {
	const bulkRoot = mountComponent(
		loadComponent(componentPath("PayrollBulkBar.vue"), { "primevue/button": stub("button"), "../payrollRules.js": rules }),
		{
			count: 3,
			...rules.bulkActionsFor("wages", "issues", "Draft"),
		},
	)
	assert.equal(findNodes(bulkRoot, hasClass("payroll-bulk")).length, 0, "No bulk popup appears for Delete in Issues view")

	const deletedRows = []
	const deletedToolbar = []
	const rows = [tableRow({ name: "r1", issueList: ["Net amount is 0 or less"], salary_amount: 0, net_amount: 0 })]
	const tableRoot = mountTable({
		step: "deductions",
		view: "issues",
		rows,
		poolRows: rows,
		allRows: rows,
		status: "PF Approved",
		selected: new Set(["r1"]),
		deleteCount: 1,
		canDeleteIssue: true,
		onDelete: () => deletedToolbar.push(true),
		"onDelete-row": (name) => deletedRows.push(name),
		onDeleteRow: (name) => deletedRows.push(name),
	})
	const toolbarDel = findNodes(tableRoot, (node) => node.type === "button" && node.props?.label === "Delete 1")[0]
	assert.ok(toolbarDel, "Toolbar Delete 1 button rendered in Issues view")
	toolbarDel.props.onClick()
	assert.equal(deletedToolbar.length, 1)

	const rowDel = findNodes(tableRoot, (node) => node.type === "button" && hasClass("payroll-delete-row-button")(node))[0]
	assert.ok(rowDel, "Per-row Delete button rendered beside Fix in Issues view")
	rowDel.props.onClick()
	assert.ok(deletedRows.includes("r1"))
})

test("PROFILE_FIELDS includes sd_esic_uan_date and employee dialog Profile tab renders ESIC/UAN date", async () => {
	const { PROFILE_FIELDS } = await import("../src/departments/hr/payroll/payrollApi.js")
	assert.ok(PROFILE_FIELDS.includes("sd_esic_uan_date"))
	assert.equal(PROFILE_FIELDS[PROFILE_FIELDS.indexOf("sd_esic") + 1], "sd_esic_uan_date")

	const slots = (tag) => (props, { slots: given }) => Vue.h(tag, props, Object.values(given || {}).map((slot) => slot?.()))
	const dialogComponent = loadComponent(componentPath("PayrollEmployeeDialog.vue"), {
		"primevue/dialog": slots("dialog"), "primevue/button": stub("button"), "primevue/select": stub("select"),
		"../payrollRules.js": rules,
	})
	const row = { name: "r1", employee: "E1", employee_name: "Arun", salary_amount: 1000, net_amount: 1000, issueList: [] }
	const readEsicUanDate = async (profileRow) => {
		const root = mountComponent(dialogComponent, {
			visible: true,
			row,
			status: "Draft",
			profiles: new Map([["E1", { name: "E1", ...profileRow }]]),
		})
		const profileTab = findNodes(root, (node) => node.type === "button" && node.props?.role === "tab" && textOf(node).trim() === "Profile")[0]
		assert.ok(profileTab, "Profile tab button found")
		profileTab.props.onClick()
		await Vue.nextTick()
		const paySection = findNodes(root, (node) => node.type === "section" && textOf(findNodes(node, (c) => c.type === "h4")[0]).trim() === "Pay & statutory")[0]
		assert.ok(paySection, "Pay & statutory section found")
		const kvRows = findNodes(paySection, (node) => node.type === "div" && node.children?.length === 2 && node.children[0].type === "span" && node.children[1].type === "b")
		const labels = kvRows.map((kv) => textOf(kv.children[0]).trim())
		assert.equal(labels[labels.indexOf("ESIC") + 1], "ESIC/UAN date")
		const entry = kvRows.find((kv) => textOf(kv.children[0]).trim() === "ESIC/UAN date")
		return entry?.children[1]
	}

	const withDate = await readEsicUanDate({ sd_esic_uan_date: "2026-12-21" })
	assert.equal(textOf(withDate).trim(), "21-12-2026")
	assert.ok(!hasClass("payroll-tone--dim")(withDate))

	const withoutDate = await readEsicUanDate({ sd_esic_uan_date: "" })
	assert.equal(textOf(withoutDate).trim(), "—")
	assert.ok(hasClass("payroll-tone--dim")(withoutDate))

	const unsetDate = await readEsicUanDate({})
	assert.equal(textOf(unsetDate).trim(), "—")
	assert.ok(hasClass("payroll-tone--dim")(unsetDate))
})

test("PF step table renders OT amount, PF salary, and Gross right after Piece ₹ in all and With PF views", () => {
	const row = tableRow({
		name: "r1",
		employee: "E1",
		employment_type: "Piece Rate",
		shift_count: 2.5,
		payable_days: 2,
		piece_amount: 1500,
		salary_amount: 1500,
		pf: 107,
		esi: 7,
		net_amount: 1386,
	})
	const profiles = new Map([["E1", { name: "E1", sd_minimum_wages: 444, sd_uan: "1001", sd_esic: "2001" }]])
	const thLabel = (th) => {
		const full = findNodes(th, hasClass("payroll-label-full"))[0]
		return (full ? textOf(full) : textOf(th)).trim()
	}

	for (const view of ["all", "pf"]) {
		const root = mountTable({ step: "pf", view, rows: [row], poolRows: [row], allRows: [row], status: "PF Pending", profiles })
		const thead = findNodes(root, (node) => node.type === "thead")[0]
		const ths = findNodes(thead, (node) => node.type === "th")
		const headers = ths.map(thLabel)
		const pieceIdx = headers.indexOf("Piece ₹")
		assert.ok(pieceIdx >= 0, `Piece ₹ header rendered in view=${view}`)
		assert.deepEqual(headers.slice(pieceIdx, pieceIdx + 5), ["Piece ₹", "OT amount", "PF salary", "Gross", "Salary"])

		const tbody = findNodes(root, (node) => node.type === "tbody")[0]
		const tds = findNodes(tbody, (node) => node.type === "td")
		assert.deepEqual(tds.slice(pieceIdx, pieceIdx + 5).map((td) => textOf(td).trim()), ["₹1,500", "₹56", "₹888", "₹944", "₹1,500"])
	}
})

test("bulk bar Full balance button shows combined balance tooltip and emits advanceFull", () => {
	const applied = []
	const root = mountBulkBar({
		count: 2,
		...rules.bulkActionsFor("deductions", "advanceBalance", "PF Approved"),
		onApply: (...args) => applied.push(args),
	})
	const fullBtn = findNodes(root, (node) => node.type === "button" && textOf(node).trim() === "Full balance")[0]
	assert.ok(fullBtn, "Full balance button rendered")
	assert.equal(fullBtn.props.title, "Deduct full balance (Advance balance + YRP Adv), capped at salary")
	fullBtn.props.onClick()
	assert.deepEqual(applied, [["advanceFull", 0]])
})

test("employee dialog shows Advance balance, YRP Adv, and Full balance and validates Advance ₹ against combined balance", async () => {
	const slots = (tag) => (props, { slots: given }) => Vue.h(tag, props, Object.values(given || {}).map((slot) => slot?.()))
	const dialogComponent = loadComponent(componentPath("PayrollEmployeeDialog.vue"), {
		"primevue/dialog": slots("dialog"), "primevue/button": stub("button"), "primevue/select": stub("select"),
		"../payrollRules.js": rules,
	})
	const row = {
		name: "r1",
		employee: "E1",
		employee_name: "Arun",
		salary_amount: 2000,
		advance_balance: 500,
		yrp_advance: 300,
		advance: 0,
		net_amount: 2000,
		method: "Wages",
		salary_mode: "Cash",
		issueList: [],
	}
	const root = mountComponent(dialogComponent, {
		visible: true,
		row,
		status: "PF Approved",
		profiles: new Map([["E1", { name: "E1" }]]),
	})

	const readonlyByLabel = (label) => {
		const field = findNodes(root, (node) => hasClass("payroll-edit-field")(node) && textOf(findNodes(node, (c) => c.type === "span")[0]).trim() === label)[0]
		return field ? findNodes(field, hasClass("payroll-readonly-value"))[0] : null
	}
	assert.equal(textOf(readonlyByLabel("Advance balance")).trim(), "₹500")
	const yrpNode = readonlyByLabel("YRP Adv")
	assert.equal(textOf(yrpNode).trim(), "₹300")
	assert.equal(yrpNode.props.title, "YRP Work Entry advance for this period (added to Advance Ledger on submit)")
	assert.equal(textOf(readonlyByLabel("Full balance")).trim(), "₹800")

	const advLabel = findNodes(root, (node) => node.type === "label" && textOf(findNodes(node, (c) => c.type === "span")[0]).trim() === "Advance ₹")[0]
	const advInput = findNodes(advLabel, (node) => node.type === "input")[0]
	const saveBtn = () => findNodes(root, (node) => node.type === "button" && node.props?.label === "Save")[0]

	advInput.props.onInput({ target: { value: "800" } })
	await Vue.nextTick()
	assert.equal(Boolean(saveBtn().props.disabled), false, "Advance up to combined 800 is valid")
	assert.match(textOf(root), /No issues/)

	advInput.props.onInput({ target: { value: "850" } })
	await Vue.nextTick()
	assert.equal(Boolean(saveBtn().props.disabled), true, "Advance above combined 800 is blocked")
	assert.match(textOf(root), /Advance: Can't be more than the balance ₹800/)

	const profileTab = findNodes(root, (node) => node.type === "button" && node.props?.role === "tab" && textOf(node).trim() === "Profile")[0]
	profileTab.props.onClick()
	await Vue.nextTick()
	const profileText = textOf(root)
	assert.match(profileText, /Advance balance\s+₹500/)
	assert.match(profileText, /YRP Adv\s+₹300/)
	assert.match(profileText, /Full balance\s+₹800/)
})

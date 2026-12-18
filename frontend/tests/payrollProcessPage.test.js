import assert from "node:assert/strict"
import test from "node:test"
import { fileURLToPath } from "node:url"
import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"

const componentPath = (name) => fileURLToPath(new URL(`../src/departments/hr/payroll/components/${name}`, import.meta.url))
const rules = await import("../src/departments/hr/payroll/payrollRules.js")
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
	const hint = mountBulkBar({ count: 2, actions: [], hint: "Pick the Canteen or Hostel filter to set amounts" })
	assert.match(textOf(hint), /Pick the Canteen or Hostel filter/)
	const hostel = mountBulkBar({ count: 3, ...rules.bulkActionsFor("wages", "hostel", "Draft") })
	assert.match(textOf(hostel), /3 selected/)
	assert.match(textOf(hostel), /Hostel ₹/)
	assert.doesNotMatch(textOf(hostel), /Canteen ₹/)
	const migrant = mountBulkBar({ count: 3, ...rules.bulkActionsFor("wages", "migrant", "Draft") })
	assert.match(textOf(migrant), /Hostel ₹/)
	assert.doesNotMatch(textOf(migrant), /Canteen ₹/)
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

function mountTable(props) {
	const component = loadComponent(componentPath("PayrollTable.vue"), {
		"primevue/button": stub("button"), "primevue/select": stub("select"), "primevue/inputtext": stub("input"), "primevue/checkbox": stub("input"),
		"primevue/iconfield": stub("span"), "primevue/inputicon": stub("span"), "primevue/multiselect": stub("select"),
		"../payrollRules.js": rules,
	})
	return mountComponent(component, props)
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

test("employee dialog says OT shifts and shows the employee's unit", () => {
	const slots = (tag) => (props, { slots: given }) => Vue.h(tag, props, Object.values(given || {}).map((slot) => slot?.()))
	const component = loadComponent(componentPath("PayrollEmployeeDialog.vue"), {
		"primevue/dialog": slots("dialog"), "primevue/button": stub("button"), "primevue/select": stub("select"),
		"primevue/tabs": slots("div"), "primevue/tablist": slots("div"), "primevue/tab": slots("div"), "primevue/tabpanels": slots("div"), "primevue/tabpanel": slots("div"),
		"../payrollRules.js": rules,
	})
	const row = { name: "r1", employee: "E1", employee_name: "Arun", issueList: [], shift_count: 6, payable_days: 5 }
	const text = textOf(mountComponent(component, { visible: true, row, status: "Draft", profiles: new Map([["E1", { name: "E1", branch: "Unit 2" }]]) }))
	assert.match(text, /OT shifts/)
	assert.ok(!text.includes("Other shifts"))
	assert.match(text, /Unit 2/)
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

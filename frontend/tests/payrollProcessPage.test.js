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

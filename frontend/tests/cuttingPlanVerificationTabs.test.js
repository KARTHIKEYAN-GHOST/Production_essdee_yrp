import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { dirname, resolve } from "node:path"
import test from "node:test"
import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"
import { listStatusFilters } from "../src/components/common/listStatusFilters.js"
import { CUTTING_PLAN_STATUS_OPTIONS, VERIFICATION_STATUS_OPTIONS, getCuttingPlanListTabs } from "../src/departments/cutting/plan/cuttingPlanListTabs.js"

globalThis.Document ??= class Document {}
globalThis.ShadowRoot ??= class ShadowRoot {}
const settle = async () => { for (let index = 0; index < 3; index++) { await new Promise(done => setImmediate(done)); await Vue.nextTick() } }
const stub = name => (props) => Vue.h(name, props)
const PAGE = resolve(dirname(new URL(import.meta.url).pathname), "../src/departments/CuttingPlans.vue")

async function mountCuttingPlans(capability) {
	const source = readFileSync(PAGE, "utf8")
	const modules = {
		"primevue/button": stub("button"),
		"vue-router": { useRouter: () => ({ push() {} }) },
	}
	for (const [, , specifier] of source.matchAll(/^import\s+([\s\S]*?)\s+from\s+["']([^"']+)["']/gm)) {
		if (specifier in modules || specifier === "vue") continue
		if (specifier.includes("/api/")) modules[specifier] = { getCuttingCapabilities: async () => ({ "cutting-plans": capability }) }
		else if (specifier.endsWith("ListView.vue")) modules[specifier] = (props) => Vue.h("list-view", props)
		else if (specifier.endsWith("DepartmentPage.vue")) modules[specifier] = (props, { slots }) => Vue.h("department-page", props, slots.default?.())
		else if (specifier.endsWith(".vue")) modules[specifier] = stub(specifier.split("/").pop())
		else if (specifier.endsWith("listDocumentNavigation.js")) modules[specifier] = { openListDocument() {} }
		else modules[specifier] = await import(resolve(dirname(PAGE), specifier))
	}
	const root = mountComponent(loadComponent(PAGE, modules), Vue.reactive({}))
	await settle()
	return findNodes(root, node => node.type === "list-view")[0].props
}

test("Merchandising Manager Role holders get Not Verified and Verified before every CP Status tab", () => {
	const tabs = getCuttingPlanListTabs({ can_read: true, has_verification_tabs: true })
	assert.deepEqual(tabs.statusOptions.slice(0, 2), VERIFICATION_STATUS_OPTIONS)
	assert.deepEqual(tabs.statusOptions.slice(2), CUTTING_PLAN_STATUS_OPTIONS)
	assert.deepEqual(tabs.excludedFilterFields, [])
})

test("mixed tabs resolve to their own filters in one row", () => {
	const { statusOptions } = getCuttingPlanListTabs({ has_verification_tabs: true })
	assert.deepEqual(listStatusFilters("cp_status", statusOptions, "Completed"), [["cp_status", "=", "Completed"]])
	assert.deepEqual(listStatusFilters("cp_status", statusOptions, "Not Verified"), [["verification_status", "!=", "Verified"], ["cp_status", "=", "Completed"]])
	assert.deepEqual(listStatusFilters("cp_status", statusOptions, "Verified"), [["verification_status", "=", "Verified"]])
})

test("Everyone else keeps exactly the CP Status tabs and no verification filter", () => {
	for (const capability of [{ can_read: true, has_verification_tabs: false }, { can_read: true }, null]) {
		const tabs = getCuttingPlanListTabs(capability)
		assert.deepEqual(tabs.statusOptions, CUTTING_PLAN_STATUS_OPTIONS)
		assert.deepEqual(tabs.excludedFilterFields, ["verification_status"])
	}
})

test("CuttingPlans.vue puts the verification tabs first for a role holder and keeps the default tab", async () => {
	const props = await mountCuttingPlans({ can_read: true, can_create: true, has_verification_tabs: true })
	assert.equal(props["status-field"], "cp_status")
	assert.equal(props["initial-status"], undefined)
	assert.deepEqual(props["status-options"].map(option => option.value ?? option), ["Not Verified", "Verified", ...CUTTING_PLAN_STATUS_OPTIONS])
})

test("CuttingPlans.vue keeps today's CP Status tabs for a user without the role", async () => {
	const props = await mountCuttingPlans({ can_read: true, can_create: true, has_verification_tabs: false })
	assert.equal(props["status-field"], "cp_status")
	assert.equal(props["initial-status"], undefined)
	assert.deepEqual(props["status-options"], CUTTING_PLAN_STATUS_OPTIONS)
	assert.deepEqual(props["excluded-filter-fields"], ["verification_status"])
})

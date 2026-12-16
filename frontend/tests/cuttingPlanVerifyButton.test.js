import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"

globalThis.Document ??= class Document {}
globalThis.ShadowRoot ??= class ShadowRoot {}
const settle = async () => { for (let index = 0; index < 3; index++) { await new Promise(done => setImmediate(done)); await Vue.nextTick() } }
const VERIFY_METHOD = "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.verify_cutting_plan"

function mountVerifyButton(props, callMethod) {
	const calls = []
	const events = []
	const modules = {
		"primevue/button": (buttonProps) => Vue.h("button", buttonProps),
		"primevue/textarea": (textareaProps) => Vue.h("textarea", textareaProps),
		"../../api/frappe.js": { callMethod: async (method, args) => { calls.push({ method, args }); return callMethod?.() } },
		"../../components/documents/DocumentConfirmationDialog.vue": (dialogProps, { slots }) => Vue.h("confirm-dialog", dialogProps, slots.default?.()),
		"../../components/documents/DocumentErrorDialog.vue": (dialogProps) => Vue.h("error-dialog", dialogProps),
	}
	const reactiveProps = Vue.reactive({ name: "CP-1", ...props, onVerified: () => events.push("verified") })
	const root = mountComponent(loadComponent("frontend/src/departments/cutting/CuttingPlanVerifyButton.vue", modules), reactiveProps)
	const one = (type) => findNodes(root, node => node.type === type)[0]
	return { calls, events, button: () => one("button"), confirm: () => one("confirm-dialog"), comments: () => one("textarea"), error: () => one("error-dialog") }
}

test("Verify is hidden unless the server allows it", async () => {
	const page = mountVerifyButton({ canVerify: false })
	await settle()
	assert.equal(page.button(), undefined)
})

test("Verify opens a Comments dialog with Verify and Cancel, then sends the comment", async () => {
	const page = mountVerifyButton({ canVerify: true })
	await settle()
	assert.equal(page.button().props.label, "Verify")
	assert.equal(page.confirm().props.visible, false)
	page.button().props.onClick()
	await settle()
	assert.equal(page.confirm().props.visible, true)
	assert.equal(page.confirm().props["confirm-label"] ?? page.confirm().props.confirmLabel, "Verify")
	assert.equal(page.confirm().props["cancel-label"] ?? page.confirm().props.cancelLabel, "Cancel")
	assert.deepEqual(page.calls, [], "nothing is sent before confirming")
	page.comments().props["onUpdate:modelValue"]("Checked against the CCR")
	await settle()
	page.confirm().props.onConfirm()
	await settle()
	assert.deepEqual(page.calls, [{ method: VERIFY_METHOD, args: { cutting_plan: "CP-1", comments: "Checked against the CCR" } }])
	assert.deepEqual(page.events, ["verified"])
	assert.equal(page.confirm().props.visible, false)
})

test("comments are optional: an empty comment still verifies", async () => {
	const page = mountVerifyButton({ canVerify: true })
	await settle()
	page.button().props.onClick()
	await settle()
	page.confirm().props.onConfirm()
	await settle()
	assert.deepEqual(page.calls, [{ method: VERIFY_METHOD, args: { cutting_plan: "CP-1", comments: "" } }])
	assert.deepEqual(page.events, ["verified"])
})

test("a server rejection shows its message and does not report success", async () => {
	const page = mountVerifyButton({ canVerify: true }, () => { throw new Error("Cutting Plan CP-1 is already Verified.") })
	await settle()
	page.button().props.onClick()
	await settle()
	page.confirm().props.onConfirm()
	await settle()
	assert.equal(page.error().props.message, "Cutting Plan CP-1 is already Verified.")
	assert.deepEqual(page.events, [])
})

test("the Cutting Plan page places Verify beside its actions from the workspace permission", () => {
	const source = readFileSync(new URL("../src/departments/CuttingPlan.vue", import.meta.url), "utf8")
	assert.match(source, /<CuttingPlanVerifyButton :name="doc\.name" :can-verify="Boolean\(workspaceData\.permissions\?\.can_verify\)"[^>]*@verified="refreshPage"/)
})

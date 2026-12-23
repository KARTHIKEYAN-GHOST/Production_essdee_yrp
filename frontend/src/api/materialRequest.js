import { callMethod, callRead } from "./frappe.js"

const API = "essdee_yrp.fabric_store.documents.material_request"

export function getMaterialRequestListCapabilities() {
	return callRead(`${API}.get_material_request_list_capabilities`)
}

export function getMaterialRequestDefaults({ against = "", againstId = "", workOrder = "" } = {}) {
	return callRead(`${API}.get_material_request_defaults`, {
		against: against || undefined,
		against_id: againstId || undefined,
		work_order: workOrder || undefined,
	})
}

export function getMaterialRequestWorkspace(name) {
	return callRead(`${API}.get_material_request_workspace`, { name })
}

export function saveMaterialRequest(values, { name = "", submit = false, expectedModified = "" } = {}) {
	return callMethod(`${API}.save_material_request`, {
		values,
		name: name || undefined,
		submit: submit ? 1 : 0,
		expected_modified: expectedModified || undefined,
	})
}

export function submitMaterialRequest(name, expectedModified = "") {
	return callMethod(`${API}.submit_material_request`, {
		name,
		expected_modified: expectedModified || undefined,
	})
}

export function cancelMaterialRequest(name, expectedModified = "") {
	return callMethod(`${API}.cancel_material_request`, {
		name,
		expected_modified: expectedModified || undefined,
	})
}

export function deleteMaterialRequest(name, expectedModified = "") {
	return callMethod(`${API}.delete_material_request`, {
		name,
		expected_modified: expectedModified || undefined,
	})
}

export function amendMaterialRequest(name, expectedModified = "") {
	return callMethod(`${API}.amend_material_request`, {
		name,
		expected_modified: expectedModified || undefined,
	})
}

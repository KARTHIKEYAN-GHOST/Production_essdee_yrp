import { callMethod } from "./frappe.js"

const METHOD = "essdee_yrp.merch_purchase.po_material_request_workspace"

export const getPoMaterialRequestListCapabilities = () => callMethod(`${METHOD}.get_po_material_request_list_capabilities`)
export const getPoMaterialRequestPurchaseOrders = (names) => callMethod(`${METHOD}.get_po_material_request_purchase_orders`, { names })
export const getPoMaterialRequestDefaults = () => callMethod(`${METHOD}.get_po_material_request_defaults`)
export const getPoMaterialRequestWorkspace = (name) => callMethod(`${METHOD}.get_po_material_request_workspace`, { name })
export const previewPoMaterialRequest = (values) => callMethod(`${METHOD}.preview_po_material_request`, { values })
export const fetchPoMaterialRequestYarns = (values) => callMethod(`${METHOD}.fetch_po_material_request_yarns`, { values })
export const savePoMaterialRequest = (values, name, expectedModified) => callMethod(`${METHOD}.save_po_material_request`, { values, name, expected_modified: expectedModified })
export const submitPoMaterialRequest = (name, expectedModified) => callMethod(`${METHOD}.submit_po_material_request`, { name, expected_modified: expectedModified })
export const cancelPoMaterialRequest = (name, expectedModified) => callMethod(`${METHOD}.cancel_po_material_request`, { name, expected_modified: expectedModified })
export const amendPoMaterialRequest = (name, expectedModified) => callMethod(`${METHOD}.amend_po_material_request`, { name, expected_modified: expectedModified })
export const deletePoMaterialRequest = (name, expectedModified) => callMethod(`${METHOD}.delete_po_material_request`, { name, expected_modified: expectedModified })

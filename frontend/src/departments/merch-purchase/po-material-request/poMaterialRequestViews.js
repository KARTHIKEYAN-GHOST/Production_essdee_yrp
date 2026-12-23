import { addWeightKey, previewAddWeightDrafts } from "../../../engine/lotClothProgram.js"
import { MERCH_ROUTES } from "../../merch/merchRoutes.js"
import { MERCH_PURCHASE_ROUTES } from "../merchPurchaseRoutes.js"
import { MERCH_PD_ROUTES } from "../../merch-pd/merchPdRoutes.js"
import { PURCHASE_ROUTES } from "../../purchase/purchaseRoutes.js"

export const PO_MATERIAL_REQUEST_DOCTYPE = "SD YRP PO Material Request"
export const PO_MATERIAL_REQUEST_COLUMNS = ["posting_date", "docstatus", "owner"]
export const SUMMARY_TAB = "__summary__"

export const MERCH_PO_MATERIAL_REQUEST_ROUTES = { department: "Merch", departmentPath: "/merch", listPath: "/merch/po-material-requests", list: MERCH_ROUTES.poMaterialRequests, new: MERCH_ROUTES.poMaterialRequestNew, view: MERCH_ROUTES.poMaterialRequest }
export const MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES = { department: "Merch & Purchase", departmentPath: "/merch-purchase", listPath: "/merch-purchase/po-material-requests", list: MERCH_PURCHASE_ROUTES.poMaterialRequests, new: MERCH_PURCHASE_ROUTES.poMaterialRequestNew, view: MERCH_PURCHASE_ROUTES.poMaterialRequest, purchaseOrderPath: "/purchase/purchase-orders/new", purchaseOrderViewPath: "/purchase/purchase-orders" }
export const PURCHASE_PO_MATERIAL_REQUEST_ROUTES = { department: "Purchase", departmentPath: "/purchase", listPath: "/purchase/po-material-requests", list: PURCHASE_ROUTES.poMaterialRequests, new: PURCHASE_ROUTES.poMaterialRequestNew, view: PURCHASE_ROUTES.poMaterialRequest, purchaseOrderPath: "/purchase/purchase-orders/new", purchaseOrderViewPath: "/purchase/purchase-orders" }
export const MERCH_PD_PO_MATERIAL_REQUEST_ROUTES = { department: "Merch PD", departmentPath: "/merch-pd", listPath: "/merch-pd/po-material-requests", list: MERCH_PD_ROUTES.poMaterialRequests, new: MERCH_PD_ROUTES.poMaterialRequestNew, view: MERCH_PD_ROUTES.poMaterialRequest, purchaseOrderViewPath: "/purchase/purchase-orders" }

export function draftValues(record = {}, lots = [], clothPrograms = []) {
	return {
		posting_date: record.posting_date || "",
		supplier: record.supplier || "",
		lots: lots.map(({ lot }) => ({ lot })),
		cloth_programs: clothPrograms.map((row) => ({
			selected: Number(row.selected ?? 1) ? 1 : 0, lot: row.lot, cloth_item: row.cloth_item, fabric_type: row.fabric_type,
			colour: row.colour || "", additional_weight: Number(row.additional_weight) || 0,
		})),
	}
}

export function previewDrafts(previews = {}) {
	return Object.fromEntries(Object.entries(previews).map(([lot, preview]) => [lot, previewAddWeightDrafts(preview)]))
}

export function summaryRows(yarns = [], lots = []) {
	const rows = new Map()
	for (const yarn of yarns) {
		const key = JSON.stringify([yarn.yarn_item, yarn.yarn_colour || ""])
		const row = rows.get(key) || { yarn_item: yarn.yarn_item, yarn_colour: yarn.yarn_colour || "", total: 0, lots: {} }
		row.total += Number(yarn.qty) || 0
		row.lots[yarn.lot] = (row.lots[yarn.lot] || 0) + (Number(yarn.qty) || 0)
		rows.set(key, row)
	}
	return [...rows.values()].sort((a, b) => a.yarn_item.localeCompare(b.yarn_item) || a.yarn_colour.localeCompare(b.yarn_colour))
}

export function yarnTotals(rows = [], lots = []) {
	const byLot = Object.fromEntries(lots.map((lot) => [lot.lot || lot, 0]))
	for (const row of rows) byLot[row.lot] = (byLot[row.lot] || 0) + (Number(row.qty) || 0)
	return { total: Object.values(byLot).reduce((sum, qty) => sum + qty, 0), byLot }
}

export function requestActions(workspace, state) {
	const { record = {}, permissions = {} } = workspace || {}
	const isDraft = Number(record.docstatus) === 0
	const isSubmitted = Number(record.docstatus) === 1
	const isCancelled = Number(record.docstatus) === 2
	if (isDraft) return [
		...((record.name ? permissions.can_write : permissions.can_create) ? [{ key: "save", label: "Save", icon: "pi pi-save", primary: state.dirty || !record.name || !permissions.can_submit, disabled: state.busy || !state.dirty, command: state.save }] : []),
		...(permissions.can_submit ? [{ key: "submit", label: "Submit", icon: "pi pi-check", primary: Boolean(record.name) && !state.dirty && Boolean(permissions.can_write), disabled: state.busy || state.dirty || !record.name, command: state.submit }] : []),
		...(permissions.can_delete && record.name ? [{ key: "delete", label: "Delete", icon: "pi pi-trash", severity: "danger", menuOnly: true, disabled: state.busy, command: state.remove }] : []),
	]
	if (isSubmitted) return [
		...(permissions.can_read && state.purchaseOrderPath ? [{ key: "purchase-order", label: "Create Purchase Order", icon: "pi pi-plus", primary: true, disabled: state.busy, command: state.purchaseOrder }] : []),
		...(permissions.can_cancel ? [{ key: "cancel", label: "Cancel", icon: "pi pi-ban", severity: "danger", menuOnly: true, disabled: state.busy, command: state.cancel }] : []),
	]
	if (isCancelled) return [
		...(permissions.can_amend ? [{ key: "amend", label: "Amend", icon: "pi pi-copy", primary: true, disabled: state.busy, command: state.amend }] : []),
	]
	return []
}

export function additionRows(values, lot) {
	return (values.cloth_programs || []).filter((row) => row.lot === lot && Number(row.additional_weight))
		.map((row) => ({ ...row, additional_weight: Number(row.additional_weight) || 0 }))
}

export function applyAddition(values, lot, clothItem, fabricType, colour, weight) {
	const key = addWeightKey(clothItem, fabricType, colour)
	const target = (values.cloth_programs || []).find((row) => row.lot === lot
		&& addWeightKey(row.cloth_item, row.fabric_type, row.colour) === key)
	if (target) target.additional_weight = Number(weight) || 0
}

const isClothRow = (row, lot, clothItem) => row.lot === lot && row.cloth_item === clothItem
const isColourRow = (row, lot, clothItem, colour) => isClothRow(row, lot, clothItem) && (row.colour || "") === rowColour(colour)

/** A colour column is ticked while any of its cloth program rows is selected. */
export function isColourSelected(clothPrograms, lot, clothItem, colour) {
	return (clothPrograms || []).some((row) => isColourRow(row, lot, clothItem, colour) && Number(row.selected))
}

export function setColourSelected(values, lot, clothItem, colour, checked) {
	for (const row of values.cloth_programs || []) if (isColourRow(row, lot, clothItem, colour)) row.selected = checked ? 1 : 0
}

/** "all", "some" or "none" of a fabric card's rows are selected. */
export function clothSelection(clothPrograms, lot, clothItem) {
	const rows = (clothPrograms || []).filter((row) => isClothRow(row, lot, clothItem))
	const selected = rows.filter((row) => Number(row.selected)).length
	return selected && selected === rows.length ? "all" : selected ? "some" : "none"
}

export function setClothSelected(values, lot, clothItem, checked) {
	for (const row of values.cloth_programs || []) if (isClothRow(row, lot, clothItem)) row.selected = checked ? 1 : 0
}

export const rowColour = (colour) => (colour === "No Colour" ? "" : colour || "")
export const formatKg = (value) => Math.round(Number(value) || 0).toLocaleString("en-IN")
export const formatKg3 = (value) => (Number(value) || 0).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 })
export function formatSignedKg(value) {
	const number = Number(value) || 0
	return number > 0 ? `+${formatKg(number)}` : number ? formatKg(number) : "—"
}
export const yarnKind = (colour) => (colour === "Greige" ? "non-dyed" : "dyed yarn")

/** Order-insensitive fingerprint of the editable values, for the unsaved-changes check. */
export function valuesSignature(values) {
	const rows = (values.cloth_programs || [])
		.map((row) => [row.lot, row.cloth_item, row.fabric_type, row.colour || "", Number(row.additional_weight) || 0, Number(row.selected ?? 1) ? 1 : 0])
		.sort((a, b) => JSON.stringify(a).localeCompare(JSON.stringify(b)))
	return JSON.stringify([values.posting_date || "", values.supplier || "", (values.lots || []).map((row) => row.lot), rows])
}

export function purchaseOrderStatus(po = {}) {
	if (po.status) return String(po.status)
	return { 0: "Draft", 1: "Submitted", 2: "Cancelled" }[Number(po.docstatus)] || ""
}

export function purchaseOrderLink(name, routes = {}) {
	if (!name || !routes?.purchaseOrderViewPath) return ""
	return `${routes.purchaseOrderViewPath}/${encodeURIComponent(name)}`
}

export function purchaseOrderDisplay(purchaseOrders = []) {
	const items = (purchaseOrders || []).map((po) => ({
		name: po.name,
		docstatus: Number(po.docstatus),
		status: purchaseOrderStatus(po),
		cancelled: Number(po.docstatus) === 2,
		transaction_date: po.transaction_date || "",
	}))
	return { created: items.some((po) => !po.cancelled), items }
}

export const MATERIAL_REQUEST_DOCTYPE = "SD YRP Material Request"
export const MATERIAL_REQUEST_COLUMNS = ["posting_date", "against", "against_id", "lot", "supplier", "docstatus"]

export const AGAINST_OPTIONS = [
	{ label: "Standalone", value: "" },
	{ label: "Work Order", value: "YRP Work Order" },
	{ label: "Production Order", value: "YRP Production Order" },
	{ label: "Lot", value: "SD YRP Lot" },
	{ label: "Bulk Work Order", value: "SD YRP Bulk Work Order" },
	{ label: "Cutting Plan", value: "SD YRP Cutting Plan" },
	{ label: "Sewing Plan", value: "SD YRP Sewing Plan" },
	{ label: "Finishing Plan", value: "SD YRP Finishing Plan" },
]

export const FABRIC_STORE_MATERIAL_REQUEST_ROUTES = {
	department: "Fabric Store",
	departmentPath: "/fabric-store",
	listPath: "/fabric-store/material-requests",
	list: "fabric-material-requests",
	new: "fabric-material-request-new",
	view: "fabric-material-request",
}

export const ACCESSORY_STORE_MATERIAL_REQUEST_ROUTES = {
	department: "Accessory Store",
	departmentPath: "/accessory-store",
	listPath: "/accessory-store/material-requests",
	list: "accessory-material-requests",
	new: "accessory-material-request-new",
	view: "accessory-material-request",
}

export function materialRequestFullPath(name, currentPath = "") {
	const encoded = encodeURIComponent(String(name || ""))
	if (currentPath.startsWith("/accessory-store") || currentPath.startsWith("/web/accessory-store")) {
		return `/accessory-store/material-requests/${encoded}`
	}
	return `/fabric-store/material-requests/${encoded}`
}

export function againstLabel(doctype) {
	return AGAINST_OPTIONS.find((opt) => opt.value === (doctype || ""))?.label || doctype || "Standalone"
}

export function formatQty(value) {
	return Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 3 })
}

export function rowQtyText(row) {
	if (typeof row?._qtyText === "string") return row._qtyText
	const qty = row?.requested_qty
	return qty == null ? "0" : String(qty)
}

export function applyRowQtyInput(row, rawValue) {
	const text = String(rawValue ?? "")
	row._qtyText = text
	const trimmed = text.trim()
	if (trimmed === "") {
		row.requested_qty = 0
		row.selected = false
		return
	}
	if (!/^\d*\.?\d*$/.test(trimmed) || trimmed === ".") return
	const num = Number(trimmed)
	if (!Number.isFinite(num) || num < 0) return
	row.requested_qty = Math.round(num * 1000) / 1000
	row.selected = row.requested_qty > 0
}

export function commitRowQtyInput(row) {
	if (typeof row?._qtyText !== "string") return
	const trimmed = row._qtyText.trim()
	delete row._qtyText
	if (trimmed === "" || trimmed === ".") {
		row.requested_qty = 0
		row.selected = false
		return
	}
	const num = Number(trimmed)
	if (Number.isFinite(num) && num >= 0) {
		row.requested_qty = Math.round(num * 1000) / 1000
		row.selected = row.requested_qty > 0
	}
}

export function cancelBlockedMessage(name, deliveryChallans = [], stockEntries = []) {
	const activeDcs = (deliveryChallans || []).filter((row) => Number(row.docstatus) !== 2).map((row) => row.name)
	const activeSes = (stockEntries || []).filter((row) => Number(row.docstatus) !== 2).map((row) => row.name)
	if (!activeDcs.length && !activeSes.length) return ""
	const parts = []
	if (activeDcs.length) {
		parts.push(`${activeDcs.length === 1 ? "Delivery Challan" : "Delivery Challans"} (${activeDcs.join(", ")})`)
	}
	if (activeSes.length) {
		parts.push(`${activeSes.length === 1 ? "Stock Entry" : "Stock Entries"} (${activeSes.join(", ")})`)
	}
	return `Cannot cancel Material Request ${name} because ${parts.join(" and ")} already created from it. Please cancel them first.`
}

export function normalizeEditableItems(items = []) {
	return (items || []).map((row) => {
		const qty = Number(row.requested_qty) || 0
		return {
			selected: qty > 0,
			ref_docname: row.ref_docname || "",
			item_variant: row.item_variant || "",
			lot: row.lot || "",
			uom: row.uom || "",
			received_type: row.received_type || "",
			pending_qty: Number(row.pending_qty) || 0,
			already_requested_qty: Number(row.already_requested_qty) || 0,
			requested_qty: qty,
			delivered_qty: Number(row.delivered_qty) || 0,
			remaining_qty: Number(row.remaining_qty) || 0,
			set_combination: row.set_combination || "",
		}
	})
}

export function selectedPayloadItems(rows = []) {
	return (rows || [])
		.filter((row) => row.selected && row.item_variant && Number(row.requested_qty) > 0)
		.map((row) => ({
			ref_docname: row.ref_docname || "",
			item_variant: row.item_variant,
			lot: row.lot || "",
			uom: row.uom || "",
			received_type: row.received_type || "",
			pending_qty: Number(row.pending_qty) || 0,
			requested_qty: Number(row.requested_qty) || 0,
			set_combination: row.set_combination || "",
		}))
}

export function valuesSignature(values) {
	const items = selectedPayloadItems(values.items).map((row) => [
		row.ref_docname || row.item_variant,
		row.item_variant,
		row.lot,
		Number(row.requested_qty) || 0,
	])
	return JSON.stringify([
		values.posting_date || "",
		values.against || "",
		values.against_id || "",
		values.comments || "",
		items,
	])
}

export function materialRequestActions(workspace, state) {
	const { record = {}, permissions = {} } = workspace || {}
	const isDraft = Number(record.docstatus) === 0
	const isSubmitted = Number(record.docstatus) === 1
	const isCancelled = Number(record.docstatus) === 2

	if (isDraft) {
		return [
			...((record.name ? permissions.can_write : permissions.can_create)
				? [{
					key: "save",
					label: "Save",
					icon: "pi pi-save",
					primary: state.dirty || !record.name || !permissions.can_submit,
					disabled: state.busy || (Boolean(record.name) && !state.dirty),
					command: state.save,
				}]
				: []),
			...(permissions.can_submit
				? [{
					key: "submit",
					label: "Submit",
					icon: "pi pi-check",
					primary: Boolean(record.name) && !state.dirty && Boolean(permissions.can_write),
					disabled: state.busy || state.dirty || !record.name,
					command: state.submit,
				}]
				: []),
			...(permissions.can_delete && record.name
				? [{
					key: "delete",
					label: "Delete",
					icon: "pi pi-trash",
					severity: "danger",
					menuOnly: true,
					disabled: state.busy,
					command: state.remove,
				}]
				: []),
		]
	}

	if (isSubmitted) {
		return [
			...(permissions.can_create_dc
				? [{
					key: "create-dc",
					label: "Create DC",
					icon: "pi pi-truck",
					primary: true,
					disabled: state.busy,
					command: state.createDc,
				}]
				: []),
			...(permissions.can_create_stock_entry
				? [{
					key: "create-stock-entry",
					label: "Create Stock Entry",
					icon: "pi pi-box",
					primary: !permissions.can_create_dc,
					disabled: state.busy,
					command: state.createStockEntry,
				}]
				: []),
			...(permissions.can_cancel
				? [{
					key: "cancel",
					label: "Cancel",
					icon: "pi pi-ban",
					severity: "danger",
					menuOnly: true,
					disabled: state.busy,
					command: state.cancel,
				}]
				: []),
		]
	}

	if (isCancelled) {
		return [
			...(permissions.can_amend
				? [{
					key: "amend",
					label: "Amend",
					icon: "pi pi-copy",
					primary: true,
					disabled: state.busy,
					command: state.amend,
				}]
				: []),
		]
	}

	return []
}

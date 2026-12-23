import {
	buildFabricPayload, canCalculateFabric, fabricColourError, fabricContractError, fabricContractItemText, fabricDeliverableReceivables, fabricSortedReceivables, hydrateFabricRows,
} from "../../../frontend/src/departments/fabric-store/fabricCalculate.js"

/** Knitting WOs whose fabric rows are all manual yarn/cloth contracts, as in /web. */
export function isKnittingContract(context) {
	const rows = context.rows || []
	return rows.length > 0 && rows.every((row) => row.manual_io)
}

function escapeHtml(value) {
	return String(value ?? "")
		.replaceAll("&", "&amp;")
		.replaceAll("<", "&lt;")
		.replaceAll(">", "&gt;")
		.replaceAll('"', "&quot;")
		.replaceAll("'", "&#39;")
}

function contractItemLabel(item) {
	return `${fabricContractItemText(item).title} (${item.uom || "Kg"})`
}

function receivableDescription(item) {
	const { subtitle } = fabricContractItemText(item)
	if (!subtitle) return ""
	if (!item.fabric_type) return escapeHtml(subtitle)
	return `<span class="yrp-knitting-contract-fabric-type" style="font-size: var(--text-md, 13px); font-weight: 600; color: var(--text-color);">${escapeHtml(subtitle)}</span>`
}

function contractFieldname(rowIndex, listIndex, itemIndex) {
	return `contract_${rowIndex}_${listIndex}_${itemIndex}`
}

function secondaryFieldname(rowIndex, itemIndex) {
	return `contract_sec_${rowIndex}_${itemIndex}`
}

function pickFieldname(rowIndex, itemIndex) {
	return `contract_pick_${rowIndex}_${itemIndex}`
}

/** Desk keeps every field; unticked rows are hidden by depends_on, as /web filters them. */
function contractLists(row) {
	return [
		{ title: "Yarn Deliverables", hint: "What you send", items: row.manualEntry.manualDeliverables },
		{ title: "Fabric Receivables", hint: "What you expect back", items: fabricSortedReceivables(row) },
	]
}

function headField(list) {
	return { fieldtype: "HTML", options: `<div class="yrp-knitting-contract-head"><b>${list.title}</b> <span class="text-muted small">${list.hint}</span></div>` }
}

function deliverableFields(row, rowIndex) {
	return row.manualEntry.manualDeliverables.flatMap((item, itemIndex) => [
		{ fieldtype: "Check", fieldname: pickFieldname(rowIndex, itemIndex), label: fabricContractItemText(item).title, description: fabricContractItemText(item).subtitle, default: item.selected ? 1 : 0 },
		{ fieldtype: "Float", fieldname: contractFieldname(rowIndex, 0, itemIndex), label: `Quantity (${item.uom || "Kg"})`, default: item.qty, depends_on: `eval:doc.${pickFieldname(rowIndex, itemIndex)}` },
	])
}

function receivableFields(row, rowIndex) {
	const deliverables = row.manualEntry.manualDeliverables
	return fabricSortedReceivables(row).flatMap((item, itemIndex) => {
		const picks = deliverables
			.map((deliverable, deliverableIndex) => (fabricDeliverableReceivables(row, deliverable).includes(item) ? `doc.${pickFieldname(rowIndex, deliverableIndex)}` : null))
			.filter(Boolean)
		const dependsOn = `eval:${picks.join(" || ") || "0"}`
		const fields = [{
			fieldtype: "Float",
			fieldname: contractFieldname(rowIndex, 1, itemIndex),
			label: contractItemLabel(item),
			description: receivableDescription(item),
			default: item.qty,
			depends_on: dependsOn,
		}]
		if (item.secondary_uom) {
			fields.push({
				fieldtype: "Float",
				fieldname: secondaryFieldname(rowIndex, itemIndex),
				label: `${fabricContractItemText(item).title} (${item.secondary_uom})`,
				default: item.secondary_qty || undefined,
				depends_on: dependsOn,
			})
		}
		return fields
	})
}

export function getKnittingContractFields(rows) {
	return rows.flatMap((row, rowIndex) => {
		const fields = [{ fieldtype: "Section Break", label: `${row.cloth_item} (${row.production_detail})` }]
		if (row.needs_colour) {
			fields.push({ fieldtype: "Autocomplete", label: "Cloth Colour", fieldname: `colour_${rowIndex}`, options: row.colour_options || [], default: row.colour || undefined })
		}
		const [deliverables, receivables] = contractLists(row)
		fields.push(headField(deliverables), ...deliverableFields(row, rowIndex), { fieldtype: "Column Break" })
		fields.push(headField(receivables), ...receivableFields(row, rowIndex))
		return fields
	})
}

function applyContractValues(rows, values) {
	rows.forEach((row, rowIndex) => {
		if (row.needs_colour) row.colour = values[`colour_${rowIndex}`] || ""
		row.manualEntry.manualDeliverables.forEach((item, itemIndex) => {
			item.selected = Boolean(values[pickFieldname(rowIndex, itemIndex)])
		})
		contractLists(row).forEach((list, listIndex) => {
			list.items.forEach((item, itemIndex) => {
				item.qty = Number(values[contractFieldname(rowIndex, listIndex, itemIndex)] || 0)
				if (listIndex === 1 && item.secondary_uom) {
					item.secondary_qty = Number(values[secondaryFieldname(rowIndex, itemIndex)] || 0) || null
				}
			})
		})
	})
}

/** Applies dialog values to the hydrated rows and returns the /web calculate payload. */
export function getKnittingContractPayload(context, rows, values) {
	applyContractValues(rows, values)
	const error = rows.map((row) => fabricColourError(row) || fabricContractError(row)).find(Boolean)
		|| (canCalculateFabric(rows) ? "" : "Enter a quantity for at least one row.")
	return { error, payload: error ? null : buildFabricPayload(context, rows) }
}

export function renderKnittingContractDialog(adapter, context) {
	const rows = hydrateFabricRows(context)
	const dialog = new frappe.ui.Dialog({
		title: __("Calculate Fabric Deliverables — {0}", [adapter.title]),
		size: "large",
		fields: [
			{ fieldtype: "HTML", options: `<div class="text-muted small">${__("Left: yarn you deliver. Tick a yarn to show the fabric you expect back from it on the right. Each IPD-valid physical variant appears once.")}</div>` },
			...getKnittingContractFields(rows),
		],
		primary_action_label: __("Calculate"),
		primary_action(values) {
			const { error, payload } = getKnittingContractPayload(context, rows, values)
			if (error) return frappe.msgprint(__(error))
			adapter.submit({ rows: payload.rows, source_process: payload.source_process }).then(() => dialog.hide())
		},
	})
	dialog.show()
	return dialog
}

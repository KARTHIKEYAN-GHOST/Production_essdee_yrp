/** Update Action dialog rules; the server (`steps.update_actions`) enforces the same ones. */

export function getLastDatedIndex(rows) {
	return rows.findLastIndex((row) => row.actual_date)
}

/** Insert slots: only after the last completed action; the top only when nothing is dated. */
export function getInsertSlots(rows) {
	const lastDated = getLastDatedIndex(rows)
	const slots = lastDated < 0 ? [{ value: null, label: "At the top" }] : []
	rows.forEach((row, index) => {
		if (index < lastDated) return
		slots.push({ value: row.action, label: `After ${row.action}${index === rows.length - 1 ? " (last)" : ""}` })
	})
	return slots
}

export function getRemovableActions(rows) {
	return rows.filter((row) => !row.actual_date).map((row) => row.action)
}

function getSlotIndex(rows, afterAction) {
	return afterAction ? rows.findIndex((row) => row.action === afterAction) + 1 : 0
}

/** A new action may depend on any action above its slot, completed ones included. */
export function getDependsOnOptions(rows, afterAction) {
	return rows.slice(0, getSlotIndex(rows, afterAction)).map((row) => row.action)
}

/** "Must finish before" lists only undated actions below the slot. */
export function getRequiredByOptions(rows, afterAction) {
	return rows.slice(getSlotIndex(rows, afterAction)).filter((row) => !row.actual_date).map((row) => row.action)
}

export function describeAdd(item) {
	const days = Number(item.lead_time) || 0
	let text = `Add ${item.action} (${days} ${days === 1 ? "day" : "days"})`
	if (item.depends_on?.length) text += ` after ${item.depends_on.join(", ")}`
	if (item.required_by?.length) text += `; before ${item.required_by.join(", ")}`
	return text
}

export function describeActionChanges(adds, removes, edits = []) {
	return [...removes.map((action) => `Remove ${action}`), ...adds.map(describeAdd), ...edits.flatMap(describeEditLines)]
}

export function describeEditLines(edit) {
	const lines = []
	if (edit.lead_time !== undefined) {
		const days = Number(edit.lead_time) || 0
		lines.push(`Change ${edit.action} lead time → ${days} ${days === 1 ? "day" : "days"}`)
	}
	if (edit.depends_on !== undefined) {
		lines.push(`Change ${edit.action} dependencies → ${edit.depends_on.join(", ") || "none"}`)
	}
	return lines
}

export function describeEdit(edit) {
	return describeEditLines(edit).join("; ")
}

/** Current depends-on list of a serialized row (`depends_on` maps action → actual date). */
export function getDependsOn(row) {
	return Object.keys(row?.depends_on || {})
}

/** An undated action may depend on any action above it. */
export function getEditDependsOnOptions(rows, action) {
	return rows.slice(0, Math.max(rows.findIndex((row) => row.action === action), 0)).map((row) => row.action)
}

/** Upsert the dependency edit for `action`; drop it when it matches the saved list in `originalRows`. */
export function setDependencyEdit(edits, originalRows, action, dependsOn) {
	const existing = edits.find((edit) => edit.action === action)
	const others = edits.filter((edit) => edit.action !== action)
	const original = getDependsOn(originalRows.find((row) => row.action === action))
	const isUnchanged = original.length === dependsOn.length && original.every((name) => dependsOn.includes(name))
	const next = { ...(existing || { action }) }
	if (isUnchanged) delete next.depends_on
	else next.depends_on = [...dependsOn]
	return next.depends_on !== undefined || next.lead_time !== undefined ? [...others, next] : others
}

/** Upsert the lead-time edit for `action`; drop it when it matches the saved lead time in `originalRows`. */
export function setLeadTimeEdit(edits, originalRows, action, leadTime) {
	const value = Math.trunc(Number(leadTime))
	if (!Number.isFinite(value) || value < 1) return edits
	const existing = edits.find((edit) => edit.action === action)
	const others = edits.filter((edit) => edit.action !== action)
	const original = Number(originalRows.find((row) => row.action === action)?.lead_time)
	const next = { ...(existing || { action }) }
	if (value === original) delete next.lead_time
	else next.lead_time = value
	return next.depends_on !== undefined || next.lead_time !== undefined ? [...others, next] : others
}

/** A removed action leaves the batch's edits, both as the edited action and as a dependency. */
export function pruneEditsForRemove(edits, action) {
	return edits
		.filter((edit) => edit.action !== action)
		.map((edit) => (
			edit.depends_on !== undefined
				? { ...edit, depends_on: edit.depends_on.filter((name) => name !== action) }
				: edit
		))
}

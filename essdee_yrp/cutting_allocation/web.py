"""/web Planning Cutting Allocation API: the T&A sheet and update editor autosave through here."""

import frappe
from frappe import _

from essdee_yrp.cutting_allocation.allocation import (
	CUTTING_FIELDS,
	TIME_AND_ACTION,
	check_allocation_edit_user,
	save_inputs,
)


@frappe.whitelist(methods=["POST"])
def save_cutting_allocation(time_and_action: str, values: dict | str) -> dict:
	"""Save cutting inputs of one T&A; `rows` are every rescheduled T&A of the affected cutting types. The Serial No is the
	Allocation Edit User's alone."""
	if not frappe.has_permission(TIME_AND_ACTION, "write", time_and_action):
		frappe.throw(
			_("Not permitted to update Time and Action {0}").format(time_and_action), frappe.PermissionError
		)
	values = frappe.parse_json(values) if isinstance(values, str) else values
	if "cutting_priority" in values:
		check_allocation_edit_user("Serial No")
	rows = save_inputs(time_and_action, values)
	return {
		"rows": [
			{
				"name": row.name,
				**{field: row.get(field) for field in CUTTING_FIELDS},
				"is_cutting_start": bool(row.get("is_cutting_start")),
			}
			for row in rows
		]
	}

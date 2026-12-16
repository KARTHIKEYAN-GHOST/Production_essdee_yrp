"""/web Planning Finishing Allocation API: every change saves on the server, which returns recomputed dates."""

import frappe
from frappe import _
from frappe.utils import getdate

from essdee_yrp.cutting_allocation.allocation import check_allocation_edit_user, is_allocation_edit_user
from essdee_yrp.finishing_allocation.allocation import (
	ALLOCATION,
	ALLOCATION_ROW,
	EDITABLE_FIELDS,
	get_allocation_view,
	get_other_rows,
	get_start_values,
	has_start_edits,
	is_reordered,
	merge_lot_rows,
	schedule_allocation,
)
from essdee_yrp.finishing_allocation.sources import get_lot_column_qty, get_row_facts, get_row_key
from essdee_yrp.time_and_action.create import TIME_AND_ACTION
from essdee_yrp.time_and_action.sheet import DETAIL, OPEN_STATUS, get_pending_counts, get_sheet_tab_rows

REMOVED_FIELD = "removed_from_finishing_allocation"


@frappe.whitelist()
def get_allocations() -> dict:
	"""Every unit's allocation with live-computed rows, the Machine and Manual tab T&As on no unit (not deleted), and the
	page's pending counts per tab."""
	names = frappe.get_list(ALLOCATION, pluck="name", order_by="unit_name asc")
	listed = get_listed_rows(get_sheet_tab_rows())
	return {
		"can_write": bool(frappe.has_permission(ALLOCATION, "write")),
		"can_create": bool(frappe.has_permission(ALLOCATION, "create")),
		"can_edit_allocation": is_allocation_edit_user(),
		"allocations": [get_allocation_view(frappe.get_doc(ALLOCATION, name)) for name in names],
		"unassigned": get_unassigned(listed),
		"pending_counts": get_pending_counts(listed),
	}


@frappe.whitelist()
def get_unassigned_lots() -> dict:
	"""Unassigned rows and the page's pending counts, refreshed after a row is deleted from a unit."""
	listed = get_listed_rows(get_sheet_tab_rows())
	return {"unassigned": get_unassigned(listed), "pending_counts": get_pending_counts(listed)}


@frappe.whitelist()
def get_pending_tab_counts() -> dict[str, int]:
	"""The page's pending counts alone, for the Finishing Allocation tab badge."""
	return get_pending_counts(get_listed_rows(get_sheet_tab_rows()))


def get_listed_rows(tab_rows) -> list:
	"""Machine and Manual tab T&As the page lists, one per Lot or Production Order: on a unit (`is_allocated`), or in
	Unassigned unless deleted."""
	keys = {row.lot or row.ppo: row for row in tab_rows}
	allocated = {get_row_key(row) for row in get_other_rows(None, keys)}
	removed = set(
		frappe.get_all(
			TIME_AND_ACTION,
			filters={"name": ["in", [row.name for row in tab_rows] or [""]], REMOVED_FIELD: 1},
			pluck="name",
		)
	)
	listed = []
	for key, row in keys.items():
		row.is_allocated = key in allocated
		if row.is_allocated or row.name not in removed:
			listed.append(row)
	return listed


def get_unassigned(listed) -> list[dict]:
	"""Listed T&As on no unit, with the Quantity column (get_lot_column_qty)."""
	rows = [row for row in listed if not row.is_allocated]
	facts = get_row_facts([frappe._dict(lot=row.lot, production_order=row.ppo) for row in rows])
	return [
		{
			"lot": row.lot,
			"production_order": row.ppo,
			"time_and_action": row.name,
			"style": row.item,
			"lot_qty": get_lot_column_qty(facts[row.lot or row.ppo]),
			"fp_status": facts[row.lot or row.ppo].fp_status,
			"is_pending": row.is_pending,
		}
		for row in rows
	]


@frappe.whitelist()
def get_allocation(name: str) -> dict:
	doc = frappe.get_doc(ALLOCATION, name)
	doc.check_permission("read")
	return get_allocation_view(doc)


@frappe.whitelist(methods=["POST"])
def create_allocation(unit: str, start_date: str | None = None, holiday_list: str | None = None) -> dict:
	doc = frappe.get_doc(
		{"doctype": ALLOCATION, "unit": unit, "start_date": start_date or None, "holiday_list": holiday_list}
	)
	doc.insert()
	return get_allocation_view(doc)


@frappe.whitelist(methods=["POST"])
def save_allocation(
	name: str,
	modified: str,
	rows: list | str | None = None,
	start_date: str | None = None,
	holiday_list: str | None = None,
) -> dict:
	"""Replace the rows (order = priority) and editable fields; rows left out are removed. Starts and the row order are
	the Allocation Edit User's alone."""
	doc = get_latest(name, modified)
	if start_date and (not doc.start_date or getdate(start_date) != getdate(doc.start_date)):
		check_allocation_edit_user("Start")
		doc.start_date = start_date
	if holiday_list is not None:
		doc.holiday_list = holiday_list or None
	if rows is not None:
		set_rows(doc, frappe.parse_json(rows) if isinstance(rows, str) else rows)
	doc.save()
	return get_allocation_view(doc)


@frappe.whitelist(methods=["POST"])
def move_row(
	source: str, row: str, target: str, index: int, source_modified: str, target_modified: str
) -> dict:
	"""Move one row to `index` of another unit's allocation; both units recompute in one transaction.
	The moved row's typed Start is dropped: it chains in its new unit. A drag, so the Allocation Edit User's alone."""
	check_allocation_edit_user("the row order")
	source_doc, target_doc = get_latest(source, source_modified), get_latest(target, target_modified)
	moving = next((item for item in source_doc.rows if item.name == row), None)
	if not moving:
		frappe.throw(
			_("Row {0} is not in {1}. Reload and try again.").format(row, source_doc.unit_name or source)
		)
	values = {field: moving.get(field) for field in (*EDITABLE_FIELDS, "frozen_dispatch_date")}
	source_doc.remove(moving)
	source_doc.save()
	insert_row(target_doc, values, int(index))
	target_doc.save()
	return {"source": get_allocation_view(source_doc), "target": get_allocation_view(target_doc)}


@frappe.whitelist(methods=["POST"])
def merge_back(
	name: str,
	modified: str,
	row: str,
	others: dict | str | None = None,
	rows: list | str | None = None,
) -> dict:
	"""Undo a split: every row of `row`'s Lot, in every unit, becomes the Lot's first row in this unit.
	`others` maps each other allocation to the `modified` the user saw; `rows` are pending edits saved with it."""
	doc = get_latest(name, modified)
	if rows is not None:
		set_rows(doc, frappe.parse_json(rows) if isinstance(rows, str) else rows)
	acting = next((item for item in doc.rows if item.name == row), None)
	if not acting:
		frappe.throw(_("Row {0} is not in {1}. Reload and try again.").format(row, doc.unit_name or name))
	others = (frappe.parse_json(others) if isinstance(others, str) else others) or {}
	updated = []
	key = get_row_key(acting)
	for other in {row.parent for row in get_other_rows(name, [key])}:
		other_doc = get_latest(other, others.get(other))
		merge_lot_rows(other_doc, key, keep_first=False)
		other_doc.save()
		updated.append(get_allocation_view(other_doc))
	merge_lot_rows(doc, key)
	doc.save()
	return {"allocation": get_allocation_view(doc), "others": updated}


@frappe.whitelist(methods=["POST"])
def delete_row(name: str, modified: str, row: str) -> dict:
	"""Remove one row. A T&A with every action dated is marked deleted for good; any other goes back to Unassigned
	once its Lot or Production Order is on no unit."""
	doc = get_latest(name, modified)
	deleting = next((item for item in doc.rows if item.name == row), None)
	if not deleting:
		frappe.throw(_("Row {0} is not in {1}. Reload and try again.").format(row, doc.unit_name or name))
	doc.remove(deleting)
	renumber(doc)
	doc.save()
	for time_and_action in frappe.get_all(
		TIME_AND_ACTION, filters={"against_id": get_row_key(deleting), "status": OPEN_STATUS}, pluck="name"
	):
		set_removed(time_and_action, is_every_action_dated(time_and_action))
	return get_allocation_view(doc)


@frappe.whitelist(methods=["POST"])
def delete_unassigned(time_and_action: str) -> None:
	"""Remove an Unassigned row: its T&A is marked deleted."""
	frappe.has_permission(ALLOCATION, "write", throw=True)
	set_removed(time_and_action, True)


def set_removed(time_and_action, is_removed):
	frappe.db.set_value(
		TIME_AND_ACTION, time_and_action, REMOVED_FIELD, int(is_removed), update_modified=False
	)


def is_every_action_dated(time_and_action) -> bool:
	return not frappe.db.exists(
		DETAIL,
		{
			"parenttype": TIME_AND_ACTION,
			"parentfield": "details",
			"parent": time_and_action,
			"actual_date": ["is", "not set"],
		},
	)


@frappe.whitelist(methods=["POST"])
def add_lots(name: str, modified: str, lots: list | str) -> dict:
	"""Append rows [{lot or production_order, target, quantity}] at the bottom of the unit."""
	doc = get_latest(name, modified)
	for values in frappe.parse_json(lots) if isinstance(lots, str) else lots:
		doc.append("rows", {field: values.get(field) for field in EDITABLE_FIELDS})
	doc.save()
	return get_allocation_view(doc)


@frappe.whitelist(methods=["POST"])
def freeze_dispatch_dates(name: str, modified: str) -> dict:
	"""Baseline: copy every row's Revised Dispatch Date (the T&A Dispatch date) into Frozen Dispatch Date."""
	doc = get_latest(name, modified)
	for row, values in zip(doc.rows, schedule_allocation(doc), strict=True):
		row.frozen_dispatch_date = values["revised_dispatch_date"]
	doc.save()
	return get_allocation_view(doc)


def get_latest(name, modified):
	"""The allocation for writing; refuses a save based on an older version."""
	doc = frappe.get_doc(ALLOCATION, name)
	doc.check_permission("write")
	if str(doc.modified) != str(modified):
		frappe.throw(
			_("{0} was changed by someone else. Reload to see the latest rows.").format(
				doc.unit_name or name
			),
			frappe.TimestampMismatchError,
		)
	return doc


def set_rows(doc, rows):
	"""Rows in the given order; existing rows keep their stored dates and frozen dispatch date. A row's typed Start
	(is_start_auto 0) is kept; a cleared one goes back to the chain."""
	if has_start_edits(doc, rows):
		check_allocation_edit_user("Start")
	if is_reordered(doc, rows):
		check_allocation_edit_user("the row order")
	existing = {row.name: row for row in doc.rows}
	doc.set("rows", [])
	for values in rows:
		editable = {field: values.get(field) for field in EDITABLE_FIELDS} | get_start_values(values)
		row = existing.get(values.get("name"))
		if row:
			row.update(editable)
		doc.append("rows", row or editable)
	renumber(doc)


def insert_row(doc, values, index):
	doc.append("rows", values, position=max(0, min(index, len(doc.rows))))
	renumber(doc)


def renumber(doc):
	for position, row in enumerate(doc.rows, start=1):
		row.idx = position

"""Convert a Production Order's Time and Action to its first Lot once that Lot has an IPD."""

import frappe
from frappe import _
from frappe.utils import flt

from essdee_yrp.cutting_allocation.allocation import schedule_cutting_type
from essdee_yrp.finishing_allocation.allocation import ALLOCATION, ALLOCATION_ROW
from essdee_yrp.finishing_allocation.time_and_action_dates import refresh_allocation_dates
from essdee_yrp.time_and_action.create import (
	LOT,
	PRODUCTION_ORDER,
	TIME_AND_ACTION,
	get_against_values,
)


def _get_non_cancelled_lots(production_order: str) -> list[dict]:
	return frappe.get_all(
		LOT,
		filters={"production_order": production_order, "docstatus": ["!=", 2]},
		fields=["name", "production_detail"],
		order_by="creation asc, name asc",
	)


def _get_non_cancelled_lot_ta(lot_name: str) -> str | None:
	return frappe.db.get_value(
		TIME_AND_ACTION,
		{"against": LOT, "against_id": lot_name, "docstatus": ["!=", 2]},
		"name",
	)


def _get_convertible_ppo_tas(production_order: str) -> list[dict]:
	return frappe.get_all(
		TIME_AND_ACTION,
		filters={
			"against": PRODUCTION_ORDER,
			"against_id": production_order,
			"docstatus": ["!=", 2],
			"status": ["!=", "Frozen"],
		},
		fields=["name", "against_id", "qty", "cutting_type"],
		order_by="creation asc, name asc",
	)


def _migrate_finishing_allocation_rows(production_order: str, lot_name: str) -> None:
	"""Move any Finishing Allocation rows of `production_order` onto `lot_name` if the Lot isn't allocated yet."""
	parents = frappe.get_all(
		ALLOCATION_ROW,
		filters={"parenttype": ALLOCATION, "production_order": production_order, "lot": ["in", ["", None]]},
		pluck="parent",
		distinct=True,
	)
	if not parents:
		return
	if frappe.db.exists(ALLOCATION_ROW, {"parenttype": ALLOCATION, "lot": lot_name}):
		return
	for unit in parents:
		allocation = frappe.get_doc(ALLOCATION, unit)
		changed = False
		for row in allocation.rows:
			if not row.lot and row.production_order == production_order:
				row.lot = lot_name
				row.production_order = None
				changed = True
		if changed:
			allocation.flags.ignore_permissions = True
			allocation.save()


def convert_ppo_ta_to_lot(ta_name: str, lot_doc) -> tuple[str, str, str, float, float]:
	"""Convert PPO T&A `ta_name` in-place to `lot_doc`, preserving details/dates/status/master/suppliers."""
	ta = frappe.db.get_value(
		TIME_AND_ACTION,
		ta_name,
		["against_id", "qty", "cutting_type"],
		as_dict=True,
	)
	ppo = ta.against_id
	old_qty = flt(ta.qty)
	values = get_against_values(lot_doc)
	new_qty = flt(values["qty"])

	frappe.db.set_value(
		TIME_AND_ACTION,
		ta_name,
		{
			"against": LOT,
			"against_id": lot_doc.name,
			"item": values["item"],
			"qty": new_qty,
			"sizes": values["sizes"],
		},
	)
	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Info",
			"reference_doctype": TIME_AND_ACTION,
			"reference_name": ta_name,
			"content": _(
				"Converted from Production Order {0} to Lot {1} (Qty {2} → {3})."
			).format(ppo, lot_doc.name, old_qty, new_qty),
		}
	).insert(ignore_permissions=True)

	if ta.cutting_type and old_qty != new_qty:
		schedule_cutting_type(ta.cutting_type)
	_migrate_finishing_allocation_rows(ppo, lot_doc.name)
	refresh_allocation_dates(frappe._dict(against=LOT, against_id=lot_doc.name))

	return (ta_name, ppo, lot_doc.name, old_qty, new_qty)


def convert_ppo_ta_on_lot_update(doc, method=None) -> str | None:
	"""SD YRP Lot on_update hook: convert the PPO's T&A when the first/only Lot has an IPD and no own T&A."""
	if doc.docstatus == 2 or not doc.production_order or not doc.production_detail:
		return None
	linked_lots = [row.name for row in _get_non_cancelled_lots(doc.production_order)]
	if linked_lots != [doc.name]:
		return None
	if _get_non_cancelled_lot_ta(doc.name):
		return None
	ppo_tas = _get_convertible_ppo_tas(doc.production_order)
	if not ppo_tas:
		return None
	convert_ppo_ta_to_lot(ppo_tas[0].name, doc)
	return ppo_tas[0].name


def convert_existing_ppo_tas(dry_run: bool = True) -> dict:
	"""Backfill: convert every non-cancelled PPO T&A whose PPO has exactly one non-cancelled Lot (with IPD, no own T&A).

	Not whitelisted; intended to be run from bench console / bench execute.
	Returns {"dry_run": bool, "converted": [(ta, ppo, lot, old_qty, new_qty)], "skipped": [(ta, ppo, reason)]}.
	"""
	ppo_tas = frappe.get_all(
		TIME_AND_ACTION,
		filters={"against": PRODUCTION_ORDER, "docstatus": ["!=", 2]},
		fields=["name", "against_id", "qty", "status"],
		order_by="creation asc, name asc",
	)
	converted = []
	skipped = []
	claimed_lots = {}

	for ta in ppo_tas:
		ppo = ta.against_id
		if ta.status == "Frozen":
			skipped.append((ta.name, ppo, "Frozen (already converted)"))
			continue
		if not ppo or not frappe.db.exists(PRODUCTION_ORDER, ppo):
			skipped.append((ta.name, ppo, "Production Order not found"))
			continue

		lots = _get_non_cancelled_lots(ppo)
		if not lots:
			skipped.append((ta.name, ppo, "No linked non-cancelled lot"))
			continue
		if len(lots) > 1:
			skipped.append((ta.name, ppo, f"Multiple linked lots ({len(lots)})"))
			continue

		lot = lots[0]
		if not lot.production_detail:
			skipped.append((ta.name, ppo, f"Lot {lot.name} has no IPD"))
			continue

		own_ta = _get_non_cancelled_lot_ta(lot.name)
		if own_ta:
			skipped.append((ta.name, ppo, f"Lot {lot.name} already has T&A {own_ta}"))
			continue
		if lot.name in claimed_lots:
			skipped.append((ta.name, ppo, f"Lot {lot.name} already matched by {claimed_lots[lot.name]}"))
			continue

		lot_doc = frappe.get_doc(LOT, lot.name)
		claimed_lots[lot.name] = ta.name
		if dry_run:
			new_qty = flt(get_against_values(lot_doc)["qty"])
			converted.append((ta.name, ppo, lot.name, flt(ta.qty), new_qty))
		else:
			converted.append(convert_ppo_ta_to_lot(ta.name, lot_doc))

	return {
		"dry_run": bool(dry_run),
		"converted": converted,
		"skipped": skipped,
	}

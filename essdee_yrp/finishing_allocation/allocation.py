"""Finishing Allocation rules: row validation, the one schedule computation, and the read shape."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from essdee_yrp.finishing_allocation.schedule import ScheduleRow, get_slip, schedule_rows
from essdee_yrp.finishing_allocation.sources import (
	add_mrp_statuses,
	get_lot_column_qty,
	get_row_facts,
	get_row_key,
)
from essdee_yrp.finishing_allocation.time_and_action_dates import get_time_and_action_dates
from essdee_yrp.leave_allocation.holidays import get_work_station_calendar
from essdee_yrp.time_and_action.holidays import get_company_holidays, get_holiday_calendar
from essdee_yrp.time_and_action.sheet import get_completed_lots, get_sheet_tab_rows

ALLOCATION = "SD YRP Finishing Allocation"
ALLOCATION_ROW = "SD YRP Finishing Allocation Row"
SNAPSHOT_FIELDS = ("planned_qty", "duration", "start_date", "end_date", "revised_dispatch_date")
EDITABLE_FIELDS = ("lot", "production_order", "quantity", "target", "accessory_details", "remarks")


def validate_rows(doc):
	for row in doc.rows:
		if bool(row.lot) == bool(row.production_order):
			frappe.throw(_("Row {0}: Set either a Lot or a Production Order.").format(row.idx))
		if flt(row.target) <= 0:
			frappe.throw(
				_("Row {0}: Target of Lot {1} must be greater than zero.").format(
					row.idx, frappe.bold(get_row_key(row))
				)
			)
		if row.quantity and row.quantity < 0:
			frappe.throw(_("Row {0}: Split Quantity cannot be negative.").format(row.idx))
	for lot, rows in get_lot_rows(doc).items():
		if sum(1 for row in rows if not row.quantity) > 1:
			frappe.throw(
				_("Lot {0} is on more than one row. Set a Split Quantity on every row but one.").format(
					frappe.bold(lot)
				)
			)


def get_lot_rows(doc) -> dict:
	"""{lot or production order: rows} across this allocation and every other allocation, for split checks."""
	by_lot = defaultdict(list)
	for row in doc.rows:
		by_lot[get_row_key(row)].append(row)
	for row in get_other_rows(doc.name, by_lot):
		by_lot[get_row_key(row)].append(row)
	return by_lot


def get_other_rows(name, keys) -> list:
	"""Rows of other allocations whose Lot or Production Order is in `keys`."""
	if not keys:
		return []
	return frappe.get_all(
		ALLOCATION_ROW,
		filters={"parenttype": ALLOCATION, "parent": ["!=", name or ""]},
		or_filters={"lot": ["in", list(keys)], "production_order": ["in", list(keys)]},
		fields=["parent", "lot", "production_order", "quantity"],
	)


def get_calendar(doc):
	if doc.get("work_station"):
		return get_work_station_calendar(doc.work_station)
	return get_holiday_calendar(doc.holiday_list) if doc.holiday_list else get_company_holidays()


def get_planned_quantities(doc, facts) -> tuple[list, set]:
	"""Quantity per row: its Split Quantity, else the Lot's qty (sources.get_lot_qty) less the other rows' split quantities.
	Also the Lots whose split quantities add up to more than the Lot's qty."""
	split_totals = {lot: sum(flt(row.quantity) for row in rows) for lot, rows in get_lot_rows(doc).items()}
	quantities, excess = [], set()
	for row in doc.rows:
		key = get_row_key(row)
		lot_qty = get_fact(facts, key, "lot_qty")
		if split_totals[key] > lot_qty:
			excess.add(key)
		quantities.append(flt(row.quantity) or max(lot_qty - split_totals[key], 0))
	return quantities, excess


def get_fact(facts, lot, field) -> float:
	return flt((facts.get(lot) or {}).get(field))


def get_previous_quantities(doc) -> dict:
	before = doc.get_doc_before_save()
	return {row.name: flt(row.quantity) for row in before.rows} if before else {}


def get_split_changed_rows(doc, previous) -> list:
	"""Rows whose Split Quantity was typed or changed in this save."""
	return [row for row in doc.rows if flt(row.quantity) and previous.get(row.name) != flt(row.quantity)]


def split_off_new_rows(doc, facts, previous):
	"""A Split Qty typed on a Lot's full or balance row keeps that qty on the typed row and appends a new blank-quantity
	balance row right after it, carrying the row's editable fields (1752, split 500 → 500 + new balance 1252)."""
	lot_rows = get_lot_rows(doc)
	for row in get_split_changed_rows(doc, previous):
		if row.name not in previous or previous[row.name]:
			continue
		key = get_row_key(row)
		if any(not item.quantity for item in lot_rows[key]):
			continue
		others = sum(flt(item.quantity) for item in lot_rows[key] if item is not row)
		if flt(row.quantity) >= get_fact(facts, key, "lot_qty") - others:
			continue
		values = {field: row.get(field) for field in EDITABLE_FIELDS} | {"quantity": 0}
		balance_row = doc.append("rows", values, position=doc.rows.index(row) + 1)
		lot_rows[key].append(balance_row)


def balance_split_rows(doc, facts):
	"""After a Split Quantity edit the Lot's rows keep adding up to its qty: a blank-quantity balance row,
	added right after the edited row, takes the rest and is removed once nothing is left; a lone row typed with the
	full qty becomes a plain unsplit row. The Lot is never changed."""
	previous = get_previous_quantities(doc)
	split_off_new_rows(doc, facts, previous)
	edited = {get_row_key(row): row for row in get_split_changed_rows(doc, previous)}
	lot_rows = get_lot_rows(doc)
	for lot, edited_row in edited.items():
		balance = get_fact(facts, lot, "lot_qty") - sum(flt(row.quantity) for row in lot_rows[lot])
		blank = [row for row in doc.rows if get_row_key(row) == lot and not row.quantity]
		has_blank = any(not row.quantity for row in lot_rows[lot])
		if balance > 0 and not has_blank:
			position = doc.rows.index(edited_row) + 1
			values = {"lot": edited_row.lot, "production_order": edited_row.production_order}
			doc.append("rows", {**values, "target": edited_row.target}, position=position)
		elif balance <= 0:
			for row in blank:
				doc.remove(row)
			other_blank = any(not row.quantity for row in lot_rows[lot] if row not in blank)
			if balance == 0 and sum(1 for row in lot_rows[lot] if row.quantity) == 1 and not other_blank:
				edited_row.quantity = 0
	for position, row in enumerate(doc.rows, start=1):
		row.idx = position


def has_manual_start(row) -> bool:
	"""The row's Start was typed: it keeps that date and is not chained."""
	return row.get("is_start_auto") is not None and not cint(row.is_start_auto) and bool(row.start_date)


def get_start_values(values) -> dict:
	"""Start fields of a /web row: a typed date is kept (is_start_auto 0); a blank one goes back to the chain."""
	if "is_start_auto" not in values:
		return {}
	if cint(values["is_start_auto"]) or not values.get("start_date"):
		return {"is_start_auto": 1}
	return {"is_start_auto": 0, "start_date": getdate(values["start_date"])}


def has_start_edits(doc, rows) -> bool:
	"""A /web save types, changes or clears a row's Start."""
	existing = {row.name: row for row in doc.rows}
	for values in rows:
		start = get_start_values(values)
		row = existing.get(values.get("name"))
		stored = (
			{"is_start_auto": 0, "start_date": getdate(row.start_date)}
			if row and has_manual_start(row)
			else {"is_start_auto": 1}
		)
		if start and start != stored:
			return True
	return False


def is_reordered(doc, rows) -> bool:
	"""A /web save puts the unit's existing rows in another order (a drag)."""
	sent = [values.get("name") for values in rows]
	stored = [row.name for row in doc.rows if row.name in sent]
	return [name for name in sent if name in stored] != stored


def merge_lot_rows(doc, lot, keep_first=True):
	"""Undo a split here: the Lot's first row (when `keep_first`) stays at its position as the full-lot row
	with a blank quantity; the Lot's other rows are removed."""
	rows = [row for row in doc.rows if get_row_key(row) == lot]
	if keep_first and rows:
		rows.pop(0).quantity = 0
	for row in rows:
		doc.remove(row)
	for position, row in enumerate(doc.rows, start=1):
		row.idx = position


def schedule_allocation(doc, facts=None) -> list[dict]:
	"""Every row's planned qty and dates from live Lot facts; End is Start + qty / target, Rev Dispatch the Lot's T&A Dispatch date."""
	facts = get_row_facts(doc.rows) if facts is None else facts
	quantities, excess = get_planned_quantities(doc, facts)
	calendar = get_calendar(doc)
	inputs = [
		ScheduleRow(
			quantity,
			flt(row.target),
			bool(facts.get(get_row_key(row), {}).get("is_done")),
			getdate(row.start_date) if row.start_date else None,
			getdate(row.end_date) if row.end_date else None,
			getdate(row.start_date) if has_manual_start(row) else None,
		)
		for row, quantity in zip(doc.rows, quantities, strict=True)
	]
	results = schedule_rows(inputs, doc.start_date, calendar)
	time_and_action_dates = get_time_and_action_dates({get_row_key(row) for row in doc.rows})
	scheduled = []
	for row, quantity, result, values in zip(doc.rows, quantities, results, inputs, strict=True):
		dates = time_and_action_dates.get(get_row_key(row), {})
		revised = dates.get("revised_dispatch_date") or (
			row.revised_dispatch_date if values.is_done else None
		)
		scheduled.append(
			{
				"planned_qty": quantity,
				"duration": result.duration,
				"start_date": result.start_date,
				"end_date": result.end_date,
				"revised_dispatch_date": revised,
				"slip": get_slip(revised, row.frozen_dispatch_date, calendar),
				"split_excess": get_row_key(row) in excess,
			}
		)
	return scheduled


def apply_schedule(doc):
	"""Balance edited splits, then write the computed snapshot onto every row; a row without a typed Start is auto.
	The /web tab flags splits that exceed the Lot's qty."""
	if not doc.rows:
		return
	facts = get_row_facts(doc.rows)
	balance_split_rows(doc, facts)
	for row, values in zip(doc.rows, schedule_allocation(doc, facts), strict=True):
		row.update({field: values[field] for field in SNAPSHOT_FIELDS})
		row.is_start_auto = 0 if has_manual_start(row) else 1


def get_pending_keys(keys) -> set:
	"""Lots and Production Orders pending on the Machine or Manual tab."""
	return {row.lot or row.ppo for row in get_sheet_tab_rows(keys) if row.is_pending}


def get_allocation_view(doc) -> dict:
	"""The allocation with live-computed rows, as the /web tab shows it; `is_pending` rows are the Lots and Production
	Orders pending on the Machine or Manual tab; `planned_qty` is each row's Quantity column and `lot_qty` is the Lot total."""
	facts = get_row_facts(doc.rows)
	add_mrp_statuses(facts)
	completed = get_completed_lots(list(facts))
	scheduled = schedule_allocation(doc, facts) if doc.rows else []
	pending = get_pending_keys(facts)
	split_lots = {get_row_key(row) for row in doc.rows if row.quantity}
	rows = []
	for row, values in zip(doc.rows, scheduled, strict=True):
		key = get_row_key(row)
		lot_facts = facts.get(key) or frappe._dict()
		rows.append(
			{
				"name": row.name,
				**{field: row.get(field) for field in EDITABLE_FIELDS},
				"quantity": row.quantity or None,
				"is_start_auto": not has_manual_start(row),
				"is_balance": not row.quantity and key in split_lots,
				**values,
				"lot_qty": get_lot_column_qty(lot_facts),
				"is_pending": key in pending,
				"frozen_dispatch_date": row.frozen_dispatch_date,
				"style": lot_facts.item,
				"is_done": bool(lot_facts.is_done),
				"is_cutting_completed": bool(lot_facts.is_cutting_completed),
				"is_completed": key in completed,
				"is_open": bool(lot_facts.is_open),
				"status": lot_facts.status,
				"fp_status": lot_facts.fp_status,
				"finishing_plan": lot_facts.finishing_plan,
				"work_order": lot_facts.work_order,
				"work_order_status": lot_facts.work_order_status,
				"work_order_unit": lot_facts.work_order_unit,
				"work_order_unit_name": lot_facts.work_order_unit_name,
				"mrp_status": lot_facts.mrp_status,
				"time_and_action": lot_facts.time_and_action,
				"next_action": lot_facts.next_action,
			}
		)
	return {
		"name": doc.name,
		"unit": doc.unit,
		"unit_name": doc.unit_name,
		"start_date": doc.start_date,
		"holiday_list": doc.holiday_list,
		"work_station": doc.get("work_station"),
		"modified": str(doc.modified),
		"rows": rows,
	}

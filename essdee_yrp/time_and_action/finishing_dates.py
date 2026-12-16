"""Auto actual dates for the Ironing + Packing and Dispatch actions from a Finishing Plan's GRNs and dispatches."""

from collections import defaultdict
from datetime import date

import frappe
from frappe.utils import flt, getdate
from yrp import attribute_links as attribute_db
from yrp.utils import get_variant_attr_details, update_if_string_instance

from essdee_yrp.finishing.packing import get_finishing_packing_summary
from essdee_yrp.finishing.status import get_finishing_plan_total_cutting, get_set_item_parts_count
from essdee_yrp.time_and_action.auto_date import (
	get_actual_date_percentage,
	get_process_actions,
	get_process_names,
	sync_auto_actual_dates,
)

DISPATCH_ACTION = "DISPATCH"
GOODS_RECEIVED_NOTE = "YRP Goods Received Note"
PLAN_DISPATCH = "SD YRP Finishing Plan Dispatch"


def apply_finishing_plan(finishing_doc, cancelled_on=None) -> None:
	"""Date the lot's Ironing + Packing and Dispatch actions at their first threshold crossing.

	Later GRNs and dispatches never move a date. Cancelling a document dated `cancelled_on` clears every
	automation date it contributed to and recomputes it from the remaining documents.
	"""
	percentage = get_actual_date_percentage()
	if not percentage or not finishing_doc.work_order or not finishing_doc.lot:
		return
	dates = get_finishing_actual_dates(finishing_doc, percentage)
	sync_auto_actual_dates(finishing_doc.lot, dates, get_keep_before(dates, cancelled_on))


def get_keep_before(dates: dict, cancelled_on) -> dict:
	"""{action: day before which its automation date stays}.

	A submit keeps every date. A cancel keeps Dispatch dates before the cancelled document; packing dates are
	recomputed, since the dispatch that made the plan Dispatched also decides them.
	"""
	if not cancelled_on:
		return dict.fromkeys(dates, date.max)
	return {DISPATCH_ACTION: getdate(cancelled_on)}


def get_finishing_actual_dates(finishing_doc, percentage: float) -> dict:
	"""{action: date or None}: packing actions from the GRN behind Dispatched, Dispatch from the dispatches."""
	logs = get_dispatch_logs(finishing_doc)
	dispatches = [(getdate(row.actual_date), flt(row.dispatch_pieces)) for row in logs]
	dispatched_on = get_threshold_date(
		dispatches, get_finishing_plan_total_cutting(finishing_doc), get_dispatched_percentage()
	)
	packing_date = get_packing_date(finishing_doc, dispatched_on)
	dispatch_date = get_dispatch_date(finishing_doc, logs, percentage)
	process_names = get_process_names(
		frappe.db.get_value("YRP Work Order", finishing_doc.work_order, "process_name")
	)
	return {
		**dict.fromkeys(get_process_actions(process_names), packing_date),
		DISPATCH_ACTION: dispatch_date,
	}


def get_dispatched_percentage() -> float:
	"""The Finishing Plan status rule's Dispatched threshold, as a percentage of cutting quantity."""
	return flt(frappe.db.get_single_value("SD YRP MRP Settings", "partially_dispatched_percentage"))


def get_dispatch_logs(finishing_doc) -> list:
	"""The plan's live dispatch logs, in actual date order."""
	logs = [
		row
		for row in finishing_doc.get("finishing_plan_dispatch_logs") or []
		if not row.cancelled and row.actual_date
	]
	logs.sort(key=lambda row: (getdate(row.actual_date), str(row.posting_time or ""), row.idx or 0))
	return logs


def get_dispatch_date(finishing_doc, logs: list, percentage: float):
	"""Date of the first dispatch after which every size has dispatched `percentage` % of its cut."""
	size_of = get_size_of(finishing_doc)
	parts_count = get_set_item_parts_count(finishing_doc)
	cut_by_size = defaultdict(float)
	for row in finishing_doc.get("finishing_plan_details") or []:
		cut_by_size[size_of(row.item_variant)] += flt(row.cutting_qty)
	size_dispatches = [
		(
			getdate(log.actual_date),
			{
				size: pieces * parts_count
				for size, pieces in get_dispatched_sizes(finishing_doc, log, size_of).items()
			},
		)
		for log in logs
	]
	return get_size_threshold_date(size_dispatches, cut_by_size, percentage)


def get_size_of(finishing_doc):
	"""Item variant → its primary (size) attribute value for the plan's production detail."""
	production_detail = finishing_doc.production_detail or frappe.db.get_value(
		"SD YRP Lot", finishing_doc.lot, "production_detail"
	)
	primary = attribute_db.get_value(
		"YRP Item Production Detail", production_detail, "primary_item_attribute"
	)
	return lambda item_variant: get_variant_attr_details(item_variant).get(primary, "")


def get_dispatched_sizes(finishing_doc, log, size_of) -> dict:
	"""{size: pieces} one dispatch log moved out of the plan, as the dispatch snapshot counts them.

	Packing batches carry pieces per size; legacy rows are boxes of `pieces_per_box`.
	"""
	batches = update_if_string_instance(
		frappe.db.get_value("YRP Stock Entry", log.stock_entry, "packing_batch_dispatch_json")
	)
	result = defaultdict(float)
	for batch in batches or []:
		if batch.get("finishing_plan", finishing_doc.name) != finishing_doc.name:
			continue
		for size, pieces in (update_if_string_instance(batch.get("size_pieces")) or {}).items():
			result[size] += flt(pieces)
	for item_variant, boxes in get_legacy_dispatch_rows(finishing_doc, log, has_batches=bool(batches)):
		result[size_of(item_variant)] += flt(boxes) * flt(finishing_doc.pieces_per_box)
	return dict(result)


def get_legacy_dispatch_rows(finishing_doc, log, has_batches: bool) -> list[tuple]:
	"""[(item variant, boxes)] the log dispatched outside packing batches."""
	if log.source_doctype == PLAN_DISPATCH:
		rows = frappe.get_all(
			"SD YRP Finishing Plan Dispatch Item",
			filters={
				"parenttype": PLAN_DISPATCH,
				"parent": log.source_name,
				"against_id": finishing_doc.name,
			},
			fields=["item_variant", "quantity", "packing_source"],
		)
		return [(row.item_variant, row.quantity) for row in rows if row.packing_source != "batch"]
	if has_batches:
		return []
	return frappe.get_all(
		"YRP Stock Entry Detail",
		filters={"parenttype": "YRP Stock Entry", "parent": log.stock_entry},
		fields=["item", "qty"],
		as_list=True,
	)


def get_threshold_date(dispatches: list[tuple], base_quantity: float, percentage: float):
	"""Date of the first dispatch at which the running total reaches `percentage` % of `base_quantity`."""
	if flt(base_quantity) <= 0:
		return None
	required = flt(base_quantity) * flt(percentage) / 100
	total = 0.0
	for posting_date, pieces in dispatches:
		total += pieces
		if total > 0 and total >= required - 1e-6:
			return posting_date
	return None


def get_size_threshold_date(size_dispatches: list[tuple], cut_by_size: dict, percentage: float):
	"""Date of the first dispatch at which every size with a cut has `percentage` % of it dispatched."""
	required = {size: flt(cut) * flt(percentage) / 100 for size, cut in cut_by_size.items() if flt(cut) > 0}
	if not required:
		return None
	totals = defaultdict(float)
	for posting_date, sizes in size_dispatches:
		for size, pieces in sizes.items():
			totals[size] += flt(pieces)
		if all(totals[size] > 0 and totals[size] >= needed - 1e-6 for size, needed in required.items()):
			return posting_date
	return None


def get_packing_date(finishing_doc, dispatched_on):
	"""Posting date of the last packing GRN on or before the dispatch that made the plan Dispatched."""
	if not dispatched_on:
		return None
	dates = frappe.get_all(
		GOODS_RECEIVED_NOTE,
		filters={
			"against": "YRP Work Order",
			"against_id": finishing_doc.work_order,
			"lot": finishing_doc.lot,
			"docstatus": 1,
			"is_return": 0,
			"includes_packing": 1,
			"from_finishing": 1,
			"posting_date": ["<=", dispatched_on],
		},
		pluck="posting_date",
	)
	return max(dates, default=None)


def get_packed_pieces(finishing_doc) -> float:
	"""Packed boxes converted to pieces, as the Finishing Plan dispatch totals convert dispatched boxes."""
	parts_count = get_set_item_parts_count(finishing_doc)
	summary = get_finishing_packing_summary(finishing_doc)
	if summary.dynamic_ratio_packing:
		return flt(summary.total_packed) * parts_count
	boxes = sum(flt(row.quantity) for row in finishing_doc.get("finishing_plan_grn_details") or [])
	return boxes * flt(finishing_doc.pieces_per_box) * parts_count

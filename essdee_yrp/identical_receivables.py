import json

import frappe
from frappe.utils import cint, flt
from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import (
	_wo_excess_percentage,
	get_receivable_allowance,
)

RECEIVABLE_DOCTYPE = "YRP Work Order Receivables"
IDENTITY_FIELDS = (
	"item_variant",
	"lot",
	"received_type",
	"uom",
	"process_cost",
	"fabric_reference_variant",
	"fabric_type",
	"secondary_uom",
)
SUMMED_FIELDS = (
	"quantity",
	"stock_qty",
	"amount",
	"pending_quantity",
	"secondary_qty",
	"freight_amount",
)
SPLIT_FIELDS = ("secondary_qty", "freight_amount")
SKIP_GRN_FIELDS = (
	"is_return",
	"is_rework",
	"additional_grn",
	"includes_packing",
	"cutting_laysheet",
	"cut_panel_movement",
	"from_closed_wo_sewing_details",
	"from_finishing",
)
QTY_TOLERANCE = 0.0001


def get_receivable_identity(receivable):
	"""Fields that make two Work Order receivables the same stock line."""
	combination = frappe.parse_json(receivable.get("set_combination") or "{}") or {}
	return (
		*(receivable.get(fieldname) or "" for fieldname in IDENTITY_FIELDS),
		json.dumps(combination, sort_keys=True, separators=(",", ":"), default=str),
		flt(receivable.get("cost")),
	)


def get_identical_receivable_groups(work_order):
	"""Map each receivable name to its ordered group, only for groups of more than one row."""
	groups = {}
	for receivable in work_order.get("receivables") or []:
		groups.setdefault(get_receivable_identity(receivable), []).append(receivable)
	return {receivable.name: group for group in groups.values() if len(group) > 1 for receivable in group}


def is_merged_receivable_work_order(work_order):
	"""Ordinary garment Work Order receipts; cloth and rework rows keep their own allocators."""
	if work_order.get("is_rework") or not work_order.get("production_detail"):
		return False
	return not cint(
		frappe.db.get_value("YRP Item Production Detail", work_order.production_detail, "is_cloth_item")
	)


def is_merged_receivable_grn(grn):
	if grn.get("against") != "YRP Work Order" or not grn.get("against_id"):
		return False
	if any(grn.get(fieldname) for fieldname in SKIP_GRN_FIELDS):
		return False
	if (getattr(grn, "flags", None) or {}).get("cloth_execution_locked_work_order"):
		return False
	return is_merged_receivable_work_order(frappe.get_cached_doc("YRP Work Order", grn.against_id))


def has_repeated_receivable_variants(rows):
	"""Whether two receivables share an item and received type, the only rows that can merge."""
	seen = {}
	for row in rows or []:
		if not row.get("ref_docname"):
			continue
		key = (row.get("item_variant"), row.get("received_type") or "")
		if seen.setdefault(key, row.get("ref_docname")) != row.get("ref_docname"):
			return True
	return False


def merge_grn_receivable_rows(grn, rows):
	"""GRN rows with identical receivables merged; ``rows`` itself when nothing merges."""
	if not has_repeated_receivable_variants(rows) or not is_merged_receivable_grn(grn):
		return rows
	return merge_identical_receivable_rows(rows, frappe.get_doc("YRP Work Order", grn.against_id))


def merge_work_order_receivable_rows(work_order_name, rows):
	"""New GRN rows of a Work Order with identical receivables merged."""
	if not has_repeated_receivable_variants(rows):
		return rows
	work_order = frappe.get_doc("YRP Work Order", work_order_name)
	if not is_merged_receivable_work_order(work_order):
		return rows
	return merge_identical_receivable_rows(rows, work_order)


def _bucket_key(leader, row):
	return (
		leader.name,
		row.get("item_variant"),
		row.get("received_type") or "",
		row.get("delivery_challan_item") or "",
	)


def merge_identical_receivable_rows(rows, work_order):
	"""Show identical receivables as one GRN row with summed quantities.

	Returns ``rows`` itself when the Work Order has no identical receivables.
	"""
	groups = get_identical_receivable_groups(work_order)
	if not groups or not any(row.get("ref_docname") in groups for row in rows or []):
		return rows
	merged = []
	buckets = {}
	for source in rows or []:
		group = groups.get(source.get("ref_docname"))
		if not group or source.get("ref_doctype") not in (None, "", RECEIVABLE_DOCTYPE):
			merged.append(source)
			continue
		key = _bucket_key(group[0], source)
		target = buckets.get(key)
		if target is None:
			target = frappe._dict(source if isinstance(source, dict) else source.as_dict())
			target.ref_docname = group[0].name
			target.max_receivable_quantity = flt(source.get("max_receivable_quantity"))
			buckets[key] = target
			merged.append(target)
			continue
		# Absent fields stay absent: the editor reads a present zero amount as the row value.
		for fieldname in SUMMED_FIELDS:
			if fieldname in target or fieldname in source:
				target[fieldname] = flt(target.get(fieldname)) + flt(source.get(fieldname))
		_add_max_receivable(target, source)
		if not target.get("comments") and source.get("comments"):
			target.comments = source.get("comments")
	for target in buckets.values():
		if flt(target.get("stock_qty")):
			target.rate = flt(target.get("amount")) / flt(target.get("stock_qty"))
	return merged


def _add_max_receivable(target, source):
	# A negative maximum is the "uncapped" sentinel; it wins over any cap.
	if flt(target.get("max_receivable_quantity")) < 0 or flt(source.get("max_receivable_quantity")) < 0:
		target.max_receivable_quantity = -1
		return
	target.max_receivable_quantity = flt(target.get("max_receivable_quantity")) + flt(
		source.get("max_receivable_quantity")
	)


def split_identical_receivable_rows(grn):
	"""Allocate each merged GRN row over its identical Work Order receivables.

	Pending quantity is filled in Work Order order, then each row's excess
	allowance; anything left goes on the last receivable for validation to judge.
	"""
	if not is_merged_receivable_grn(grn):
		return
	work_order = frappe.get_doc("YRP Work Order", grn.against_id)
	groups = get_identical_receivable_groups(work_order)
	if not groups or not any(row.get("ref_docname") in groups for row in grn.get("items") or []):
		return
	buckets = {}
	for row in grn.get("items") or []:
		group = groups.get(row.get("ref_docname"))
		if group and row.get("ref_doctype") in (None, "", RECEIVABLE_DOCTYPE):
			buckets.setdefault(_bucket_key(group[0], row), []).append(row)
	capacity = ReceivableCapacity(work_order)
	items = []
	emitted = set()
	for row in grn.get("items") or []:
		group = groups.get(row.get("ref_docname"))
		key = _bucket_key(group[0], row) if group else None
		if key not in buckets:
			items.append(row)
			continue
		if key in emitted:
			continue
		emitted.add(key)
		items.extend(_allocated_rows(buckets[key], group, capacity))
	grn.set("items", items)


class ReceivableCapacity:
	"""Remaining pending and excess room per receivable while one GRN is allocated."""

	def __init__(self, work_order):
		excess_pct = _wo_excess_percentage(work_order.name)
		self.pending = {}
		self.room = {}
		for receivable in work_order.get("receivables") or []:
			pending = max(flt(receivable.pending_quantity), 0)
			allowance = flt(get_receivable_allowance(receivable, work_order.get("deliverables"), excess_pct))
			self.pending[receivable.name] = pending
			self.room[receivable.name] = max(allowance - pending, 0)

	def allocate(self, group, quantity):
		shares = {receivable.name: 0 for receivable in group}
		for limits in (self.pending, self.room):
			for receivable in group:
				take = min(quantity, limits[receivable.name])
				if take <= 0:
					continue
				shares[receivable.name] += take
				limits[receivable.name] -= take
				quantity -= take
		if quantity > QTY_TOLERANCE:
			shares[group[-1].name] += quantity
		return [(receivable, shares[receivable.name]) for receivable in group if shares[receivable.name] > 0]


def _allocated_rows(rows, group, capacity):
	total = sum(flt(row.get("quantity")) for row in rows)
	if total <= 0:
		return rows
	current = [(row.get("ref_docname"), flt(row.get("quantity"))) for row in rows]
	shares = capacity.allocate(group, total)
	if current == [(receivable.name, quantity) for receivable, quantity in shares]:
		return rows
	template = dict(rows[0]) if isinstance(rows[0], dict) else rows[0].as_dict()
	for fieldname in ("name", "idx", "parent", "parentfield", "parenttype", "creation", "modified"):
		template.pop(fieldname, None)
	totals = {fieldname: sum(flt(row.get(fieldname)) for row in rows) for fieldname in SPLIT_FIELDS}
	comments = next((row.get("comments") for row in rows if row.get("comments")), "")
	result = []
	for index, (receivable, quantity) in enumerate(shares):
		row = {
			**template,
			"quantity": quantity,
			"ref_doctype": RECEIVABLE_DOCTYPE,
			"ref_docname": receivable.name,
			"pending_quantity": receivable.pending_quantity,
			"comments": comments if index == 0 else "",
		}
		for fieldname, value in totals.items():
			row[fieldname] = value * quantity / total
		result.append(row)
	return result

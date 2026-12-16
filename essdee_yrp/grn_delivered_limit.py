from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt
from yrp.attribute_links import value as attribute_value
from yrp.utils import get_variant_attr_details
from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import _wo_excess_percentage
from yrp.yrp.doctype.yrp_item.yrp_item import get_parent_item

from essdee_yrp.fabric_grn import QTY_TOLERANCE, get_supplier_input_shortages
from essdee_yrp.work_order_piece_tracking import _json_key


def validate_receipt_within_delivered(grn, calculate_plan):
	"""Reject a Work Order GRN that receives more of a Calculated Item than was delivered.

	A GRN row counts against the Calculated Item with the same item variant and
	set combination, the key piece tracking uses for ``received_qty``, when that
	variant is at the IPD's Stitching Out (piece) stage. Other rows (Cut panels,
	Loose Piece, Pack, accessories) are left to the stock check. On over-receipt the item's own input stock lines are replaced by one
	delivered line; other inputs keep their stock lines.
	"""
	work_order = frappe.get_doc("YRP Work Order", grn.against_id)
	lines, over_received_rows = get_over_receipt_lines(grn, work_order)
	if not lines:
		return
	grn.flags.skip_input_stock_check = True
	try:
		plan = calculate_plan()
	finally:
		grn.flags.skip_input_stock_check = False
	product = get_product_item(work_order)
	other_inputs = [
		row
		for row in plan
		if row.get("goods_received_note_item") not in over_received_rows
		or get_parent_item(row["item_variant"]) != product
	]
	lines.extend(get_supplier_input_shortages(work_order, grn, other_inputs, {}))
	frappe.throw("<br>".join(lines), title=_("Received more than delivered"))


def get_over_receipt_lines(grn, work_order):
	"""Return one line per over-received piece-stage Calculated Item and the GRN row names involved."""
	stage_attribute, piece_stage = get_piece_stage(work_order)
	if not piece_stage:
		return [], set()
	calculated = {
		(row.item_variant, _json_key(row.set_combination)): row
		for row in work_order.get("work_order_calculated_items") or []
		if get_variant_attr_details(row.item_variant).get(stage_attribute) == piece_stage
	}
	received = defaultdict(float)
	row_names = defaultdict(set)
	for row in grn.get("items") or []:
		identity = (row.item_variant, _json_key(row.get("set_combination")))
		if flt(row.get("quantity")) > 0 and identity in calculated:
			received[identity] += flt(row.quantity)
			row_names[identity].add(row.name)
	excess_percentage = _wo_excess_percentage(work_order.name)
	lines = []
	over_received_rows = set()
	for identity, quantity in received.items():
		line = get_over_receipt_line(calculated[identity], quantity, excess_percentage)
		if line:
			lines.append(line)
			over_received_rows.update(row_names[identity])
	return lines, over_received_rows


def get_over_receipt_line(calculated_item, quantity, excess_percentage):
	delivered = flt(calculated_item.delivered_quantity)
	received = flt(calculated_item.received_qty)
	allowed = flt(delivered * (1 + flt(excess_percentage) / 100) - received, 6)
	if quantity <= allowed + QTY_TOLERANCE:
		return None
	label = get_variant_label(calculated_item.item_variant)
	if received > QTY_TOLERANCE:
		return _(
			"{0}: {1} delivered, {2} already received, only {3} more can be received (this GRN: {4})"
		).format(label, _number(delivered), _number(received), _number(max(allowed, 0)), _number(quantity))
	return _("{0}: {1} delivered, only {2} can be received").format(
		label, _number(delivered), _number(max(allowed, 0))
	)


def get_variant_label(item_variant):
	"""``Item-Black-60 cm`` -> ``Black-60 cm``."""
	parent = get_parent_item(item_variant)
	if parent and item_variant.startswith(f"{parent}-"):
		return item_variant[len(parent) + 1 :]
	return item_variant


def get_piece_stage(work_order):
	"""``(dependent attribute, Stitching Out stage)`` from the Work Order's IPD."""
	if not work_order.get("production_detail"):
		return None, None
	ipd = frappe.get_cached_doc("YRP Item Production Detail", work_order.production_detail)
	return ipd.get("dependent_attribute"), attribute_value(ipd.get("stiching_out_stage"))


def get_product_item(work_order):
	if work_order.get("production_detail"):
		return frappe.get_cached_value("YRP Item Production Detail", work_order.production_detail, "item")
	return work_order.get("item")


def _number(value):
	return f"{flt(value, 6):g}"

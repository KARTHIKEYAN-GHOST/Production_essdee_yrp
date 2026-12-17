import frappe
from frappe import _
from frappe.utils import flt
from yrp.stock.dimensions import get_dimension_fieldnames

from essdee_yrp.secondary_uom.rule import (
	QUANTITIES_FIELD,
	get_stored_secondary_quantities,
	get_variant_secondary_uoms,
	read_secondary_quantities,
	set_secondary_quantities,
)

GOODS_RECEIVED_NOTE = "YRP Goods Received Note"
WORK_ORDER = "YRP Work Order"
DELIVERY_CHALLAN = "YRP Delivery Challan"


def get_sent_secondary_uoms(work_order, delivery_challan=None):
	"""Per item, the UOMs with a Secondary Qty on the Work Order's submitted Delivery Challans, or on the one given."""
	filters = {"docstatus": 1, "work_order": work_order}
	if delivery_challan:
		filters["name"] = delivery_challan
	challans = frappe.get_all(DELIVERY_CHALLAN, filters=filters, pluck="name")
	if not challans:
		return {}
	rows = frappe.get_all(
		"YRP Delivery Challan Item",
		filters={"parenttype": DELIVERY_CHALLAN, "parent": ("in", challans)},
		fields=["item_variant", "secondary_quantities"],
	)
	sent = {}
	for row in rows:
		uoms = {entry["uom"] for entry in get_stored_secondary_quantities(row) if flt(entry["qty"]) > 0}
		if uoms:
			sent.setdefault(get_item(row.get("item_variant")), set()).update(uoms)
	return sent


def get_item(item_variant):
	"""The template of a variant, or the item itself."""
	return frappe.get_cached_value("Item", item_variant, "variant_of") or item_variant


def get_grn_sent_secondary_uoms(grn):
	"""The sent UOMs per item for a Work Order GRN; empty for any other GRN."""
	if grn.get("against") != WORK_ORDER or not grn.get("against_id"):
		return {}
	return get_sent_secondary_uoms(grn.against_id, grn.get("delivery_challan"))


def limit_secondary_rule(rule, sent):
	"""The rule narrowed to the sent UOMs; unchanged when none of its UOMs were sent."""
	uoms = [uom for uom in (rule or {}).get("uoms") or [] if uom in sent]
	if not uoms:
		return rule
	mandatory = [uom for uom in rule.get("mandatory") or [] if uom in sent]
	return {**rule, "uoms": uoms, "mandatory": mandatory, "primary": uoms[0]}


def limit_item_details(item_details, sent):
	"""Show only the sent UOMs for the items the Delivery Challans sent, in a GRN editor matrix."""
	if not sent:
		return item_details
	for group in item_details or []:
		for item in group.get("items") or []:
			if item.get("name") not in sent:
				continue
			rule = limit_secondary_rule(item.get("secondary_uoms"), sent[item["name"]])
			if rule and rule is not item.get("secondary_uoms"):
				item["secondary_uoms"] = rule
				item["secondary_uom"] = rule["primary"]
	return item_details


def validate_sent_secondary_uoms(grn):
	"""A Work Order GRN receives a sent item back only in the UOMs its Delivery Challans sent."""
	sent_by_item = get_grn_sent_secondary_uoms(grn)
	if not sent_by_item:
		return
	for row in grn.get("items") or []:
		sent = sent_by_item.get(get_item(row.item_variant))
		if not sent or not sent.intersection(get_variant_secondary_uoms(row.item_variant).uoms):
			continue
		extra = [
			entry["uom"]
			for entry in get_stored_secondary_quantities(row)
			if flt(entry["qty"]) > 0 and entry["uom"] not in sent
		]
		if extra:
			frappe.throw(
				_("Row {0}: the Delivery Challans sent no {1}. Enter the Secondary Qty in {2}.").format(
					row.idx, _(", ").join(extra), _(" or ").join(sorted(sent))
				),
				title=_("Secondary UOM Not Sent"),
			)


def add_saved_secondary_quantities(item_details, saved_rows):
	"""yrp's GRN matrix with each cell's secondary quantities, summed from the saved rows of its source row and dimensions."""
	from essdee_yrp.secondary_uom.editor import add_secondary_rules, get_editor_config

	dimensions = get_dimension_fieldnames()

	def key(source, values):
		return (source, *(values.get(fieldname) or "" for fieldname in dimensions))

	saved = {}
	for row in saved_rows or []:
		source = row.get("ref_docname") or row.get("delivery_challan_item")
		if not source:
			continue
		totals = saved.setdefault(key(source, row), {})
		for entry in read_secondary_quantities(row):
			totals[entry["uom"]] = totals.get(entry["uom"], 0) + flt(entry["qty"])
	for group in item_details or []:
		for item in group.get("items") or []:
			for cell in (item.get("values") or {}).values():
				source = cell.get("ref_docname") or cell.get("delivery_challan_item")
				if source and (totals := saved.get(key(source, item.get("dimensions") or {}))):
					entries = [{"uom": uom, "qty": qty} for uom, qty in totals.items()]
					set_secondary_quantities(cell, entries)
					cell[QUANTITIES_FIELD] = entries
	return add_secondary_rules(item_details, get_editor_config(GOODS_RECEIVED_NOTE))


def add_saved_row_secondary_quantities(rows, saved_rows):
	"""Restore rebuilt GRN rows' multi-UOM secondary quantities from their saved rows."""
	dimensions = get_dimension_fieldnames()

	def key(source, row):
		return (source, row.get("item_variant") or "", *(row.get(fieldname) or "" for fieldname in dimensions))

	saved = {}
	for row in saved_rows or []:
		source = row.get("ref_docname") or row.get("delivery_challan_item")
		if not source:
			continue
		totals = saved.setdefault(key(source, row), {})
		for entry in read_secondary_quantities(row):
			totals[entry["uom"]] = totals.get(entry["uom"], 0) + flt(entry["qty"])
	for row in rows or []:
		source = row.get("ref_docname") or row.get("delivery_challan_item")
		if source and (totals := saved.get(key(source, row))):
			set_secondary_quantities(row, [{"uom": uom, "qty": qty} for uom, qty in totals.items()])
	return rows

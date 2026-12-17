import json

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from essdee_yrp.secondary_uom.ledger import get_secondary_balance
from essdee_yrp.secondary_uom.rule import (
	clean_secondary_quantities,
	get_variant_secondary_uoms,
	normalize_secondary_quantities,
	read_secondary_quantities,
	set_secondary_quantities,
)

TOLERANCE = 0.0005


def add_return_secondary_rules(context, delivery_challan):
	"""Give each returnable row its Item's secondary rule and the Secondary Qty still returnable."""
	rows = (context or {}).get("items") or []
	returnable = get_returnable_secondary_by_row(delivery_challan) if rows else {}
	for row in rows:
		row["secondary_uoms"] = get_variant_secondary_uoms(row.get("item_variant")).as_dict()
		row["returnable_secondary"] = returnable.get(row.get("delivery_challan_item"), [])
		row.setdefault("secondary_quantities", [])
	return context


def get_returnable_secondary_by_row(delivery_challan):
	"""{delivery_challan_item: [{uom, qty}]} per Manage Stock UOM: the supplier's balance, capped at
	what the row sent in that UOM less what earlier returns brought back."""
	from yrp.stock.job_worker_variant import get_job_worker_stock_variant
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _dc_item_dimension_values

	doc = frappe.get_doc("YRP Delivery Challan", delivery_challan)
	returned = get_returned_secondary(delivery_challan)
	result = {}
	for dc_item in doc.get("items") or []:
		bucket = frappe._dict(
			_dc_item_dimension_values(doc, dc_item),
			item=get_job_worker_stock_variant(doc, dc_item.item_variant),
			warehouse=doc.to_warehouse,
		)
		sent = sum_by_uom([dc_item])
		left = {uom: qty - returned.get(dc_item.name, {}).get(uom, 0) for uom, qty in sent.items()}
		result[dc_item.name] = []
		for uom in get_variant_secondary_uoms(dc_item.item_variant).mandatory:
			in_stock = get_secondary_balance(frappe._dict(bucket, secondary_uom=uom), now_datetime())
			qty = min(in_stock, left[uom]) if uom in left else in_stock
			result[dc_item.name].append({"uom": uom, "qty": flt(max(qty, 0), 3)})
	return result


def get_returned_secondary(delivery_challan):
	"""{delivery_challan_item: {uom: qty}} brought back on the submitted return GRNs."""
	grns = frappe.get_all(
		"YRP Goods Received Note",
		filters={"delivery_challan": delivery_challan, "is_return": 1, "docstatus": 1},
		pluck="name",
	)
	rows = frappe.get_all(
		"YRP Goods Received Note Item",
		filters={"parent": ("in", grns or [""])},
		fields=["delivery_challan_item", "secondary_quantities", "secondary_uom", "secondary_qty"],
	)
	returned = {}
	for row in rows:
		for uom, qty in sum_by_uom([row]).items():
			by_uom = returned.setdefault(row.delivery_challan_item, {})
			by_uom[uom] = by_uom.get(uom, 0) + qty
	return returned


def sum_by_uom(rows):
	totals = {}
	for row in rows:
		for entry in read_secondary_quantities(row):
			if entry["qty"] > 0:
				totals[entry["uom"]] = totals.get(entry["uom"], 0) + entry["qty"]
	return totals


def get_return_secondary_quantities(delivery_challan, items):
	"""{delivery_challan_item: [{uom, qty}]} for the selected return rows; Manage Stock UOMs are required."""
	variants = get_dc_item_variants(delivery_challan)
	if not variants:
		return {}
	returnable = None
	quantities = {}
	for selected in items or []:
		if flt(selected.get("return_quantity")) <= 0:
			continue
		item_variant = variants.get(selected.get("delivery_challan_item"))
		rule = get_variant_secondary_uoms(item_variant)
		given = json.loads(clean_secondary_quantities(selected.get("secondary_quantities") or []))
		entries = normalize_secondary_quantities(given, rule)
		if rule.has_mandatory and not any(entry["qty"] > 0 for entry in entries):
			frappe.throw(
				_("{0}: enter Secondary Qty in {1}.").format(item_variant, _(" or ").join(rule.mandatory)),
				title=_("Secondary Qty Required"),
			)
		if entries:
			if returnable is None:
				returnable = get_returnable_secondary_by_row(delivery_challan)
			limits = {
				entry["uom"]: entry["qty"]
				for entry in returnable.get(selected.get("delivery_challan_item"), [])
			}
			for entry in entries:
				if entry["uom"] in limits and entry["qty"] > limits[entry["uom"]] + TOLERANCE:
					frappe.throw(
						_("{0}: only {1} {2} can be returned.").format(
							item_variant, limits[entry["uom"]], entry["uom"]
						),
						title=_("Secondary Qty Too High"),
					)
			quantities[selected.get("delivery_challan_item")] = entries
	return quantities


def get_dc_item_variants(delivery_challan):
	return dict(
		frappe.get_all(
			"YRP Delivery Challan Item",
			filters={"parent": delivery_challan, "parenttype": "YRP Delivery Challan"},
			fields=["name", "item_variant"],
			as_list=True,
		)
	)


def set_return_secondary_quantities(grn, quantities):
	"""Copy the popup's secondary quantities onto the return GRN rows of the same Delivery Challan Item."""
	for row in grn.get("items") or []:
		entries = quantities.get(row.get("delivery_challan_item"))
		if entries:
			set_secondary_quantities(row, entries)

import json

import frappe
from frappe import _
from frappe.utils import flt

from essdee_yrp.secondary_uom.rule import (
	clean_secondary_quantities,
	get_variant_secondary_uoms,
	normalize_secondary_quantities,
	set_secondary_quantities,
)


def add_return_secondary_rules(context):
	"""Give each returnable Delivery Challan row its Item's secondary rule, for the return popup."""
	for row in (context or {}).get("items") or []:
		row["secondary_uoms"] = get_variant_secondary_uoms(row.get("item_variant")).as_dict()
		row.setdefault("secondary_quantities", [])
	return context


def get_return_secondary_quantities(delivery_challan, items):
	"""{delivery_challan_item: [{uom, qty}]} for the selected return rows; Manage Stock UOMs are required."""
	variants = get_dc_item_variants(delivery_challan)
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

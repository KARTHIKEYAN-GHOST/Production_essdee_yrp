import frappe
from frappe.utils import flt
from yrp.utils import get_variant_attr_details
from yrp.yrp.doctype.yrp_item.yrp_item import get_parent_item

from essdee_yrp.secondary_uom.item import get_attribute_details


def get_bulk_challan_print(doc):
	"""Jinja: one line per Delivery Challan item of every challan the bulk Work Order created."""
	lines = []
	challans = []
	for row in doc.lots:
		if not row.delivery_challan:
			continue
		challan = frappe.get_doc("YRP Delivery Challan", row.delivery_challan)
		challans.append(challan)
		lines.extend(get_challan_lines(challan, row))
	totals = {}
	for line in lines:
		totals[line.uom] = flt(totals.get(line.uom, 0) + line.qty, 3)
	return {
		"challans": challans,
		"lines": lines,
		"attributes": get_shown_attributes(lines),
		"has_secondary_qty": any(line.secondary_qty for line in lines),
		"totals": totals,
		"first": challans[0] if challans else None,
	}


def get_challan_lines(challan, row):
	lines = []
	for item in challan.items:
		parent_item = get_parent_item(item.item_variant) or item.item_variant
		details = get_attribute_details(parent_item)
		order = [*(details.get("attributes") or []), details.get("primary_attribute")]
		values = get_variant_attr_details(item.item_variant)
		lines.append(
			frappe._dict(
				lot=row.lot,
				item=parent_item,
				attribute_order=[name for name in order if name],
				attributes=values,
				qty=flt(item.delivered_quantity or item.qty, 3),
				uom=item.uom or "",
				secondary_qty=flt(item.get("secondary_qty"), 3),
				secondary_uom=item.get("secondary_uom") or "",
			)
		)
	return lines


def get_shown_attributes(lines):
	"""Item attribute names in item order, keeping only those with a value on some line."""
	names = []
	for line in lines:
		for name in line.attribute_order:
			if name not in names and any(other.attributes.get(name) for other in lines):
				names.append(name)
	return names

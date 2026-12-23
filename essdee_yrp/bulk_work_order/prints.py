from collections import OrderedDict

import frappe
from frappe.utils import flt
from yrp.utils import get_variant_attr_details
from yrp.yrp.doctype.yrp_item.yrp_item import get_parent_item

from essdee_yrp.fabric_requirement import get_fabric_type
from essdee_yrp.print_helpers import format_secondary_totals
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

	has_fabric_type = any(line.get("fabric_type") for line in lines)
	main_label = get_fabric_type("cloth")
	if has_fabric_type:
		lines = [
			line
			for _idx, line in sorted(
				enumerate(lines),
				key=lambda pair: (
					pair[1].get("fabric_type") != main_label,
					pair[1].get("fabric_type") == "",
					pair[1].get("fabric_type") or "",
					pair[0],
				),
			)
		]

	totals = OrderedDict()
	overall_secondary = OrderedDict()
	for line in lines:
		totals[line.uom] = flt(totals.get(line.uom, 0) + line.qty, 3)
		if line.secondary_qty and line.secondary_uom:
			overall_secondary[line.secondary_uom] = flt(
				overall_secondary.get(line.secondary_uom, 0) + line.secondary_qty, 3
			)

	fabric_sections = []
	if has_fabric_type:
		grouped = OrderedDict()
		for line in lines:
			grouped.setdefault(line.get("fabric_type") or "", []).append(line)
		for ft, sec_lines in grouped.items():
			sec_totals = OrderedDict()
			sec_secondary = OrderedDict()
			for line in sec_lines:
				sec_totals[line.uom] = flt(sec_totals.get(line.uom, 0) + line.qty, 3)
				if line.secondary_qty and line.secondary_uom:
					sec_secondary[line.secondary_uom] = flt(
						sec_secondary.get(line.secondary_uom, 0) + line.secondary_qty, 3
					)
			fabric_sections.append(
				{
					"fabric_type": ft,
					"total_label": f"{ft} Total" if ft else "Total",
					"lines": sec_lines,
					"totals": sec_totals,
					"secondary_totals": sec_secondary,
					"secondary_total_text": format_secondary_totals(sec_secondary),
				}
			)

	return {
		"challans": challans,
		"lines": lines,
		"has_fabric_type": has_fabric_type,
		"fabric_sections": fabric_sections,
		"attributes": get_shown_attributes(lines),
		"has_secondary_qty": any(line.secondary_qty for line in lines),
		"totals": totals,
		"secondary_totals": overall_secondary,
		"secondary_total_text": format_secondary_totals(overall_secondary),
		"first": challans[0] if challans else None,
	}


def get_challan_lines(challan, row):
	lines = []
	for item in challan.get("items") or []:
		parent_item = get_parent_item(item.item_variant) or item.item_variant
		details = get_attribute_details(parent_item)
		order = [*(details.get("attributes") or []), details.get("primary_attribute")]
		values = get_variant_attr_details(item.item_variant)
		lines.append(
			frappe._dict(
				lot=row.lot,
				item=parent_item,
				fabric_type=(item.get("fabric_type") or "").strip(),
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

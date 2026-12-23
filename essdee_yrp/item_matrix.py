"""Essdee item-matrix display normalization.

Stock and production documents keep one child row per exact Item Variant.
Their Vue editors use ``row_index`` separately to show every value of the
parent Item's primary attribute (normally Size) across one logical row.
"""

import json

import frappe
from frappe import _
from yrp.attribute_links import value as _attribute_value
from yrp.stock.dimensions import get_dimension_fieldnames


def normalize_item_matrix_row_indexes(rows, *, extra_group_fields=()):
	"""Return rows grouped by logical item, excluding the primary attribute.

	The function changes only copied display indexes. It does not mutate saved
	child rows, quantities, references, or Stock Dimensions. Consumers with
	non-standard stock buckets (for example Lot Transfer's ``from_lot`` and
	``to_lot`` fields) can add those fields as grouping boundaries without
	duplicating the item/attribute projection.
	"""
	dimension_fields = get_dimension_fieldnames()
	logical_indexes = {}
	normalized = []
	for position, source in enumerate(rows or []):
		row = frappe._dict(source if isinstance(source, dict) else source.as_dict())
		variant_name = row.get("item_variant") or row.get("item")
		if not variant_name:
			row.row_index = f"matrix-{position:04d}"
			normalized.append(row)
			continue

		variant = frappe.get_cached_doc("Item", variant_name)
		parent_item = frappe.get_cached_doc("Item", (variant.variant_of or variant.name))
		primary_attribute = parent_item.get("primary_attribute")
		attributes = tuple(
			sorted(
				(attribute.attribute, _attribute_value(attribute.attribute_value))
				for attribute in (variant.get("attributes") or [])
				if attribute.attribute != primary_attribute
			)
		)
		dimensions = tuple(
			(fieldname, row.get(fieldname)) for fieldname in dimension_fields if fieldname != "received_type"
		)
		key = (
			(variant.variant_of or variant.name),
			attributes,
			_canonical_json(row.get("set_combination")),
			dimensions,
			# Stock Reconciliation stores the stock bucket warehouse on its
			# child row rather than as a configured Stock Dimension.  Keep it
			# as a grouping boundary even though the current Desk editor normally
			# fills every row from the header default.
			row.get("warehouse") or "",
			row.get("received_type") or "",
			row.get("fabric_type") or "",
			tuple((fieldname, row.get(fieldname)) for fieldname in extra_group_fields),
		)
		if key not in logical_indexes:
			logical_indexes[key] = len(logical_indexes)
		row.row_index = f"matrix-{logical_indexes[key]:04d}"
		normalized.append(row)
	return normalized


def get_duplicate_row_message(details, row=None, first_row=None):
	"""Plain-language error naming a repeated item row; rows are display labels such as "Row 5"."""
	summary = ", ".join(str(part) for part in details if part)
	if row and first_row:
		return _("{0} is a duplicate of {1}: {2}. Remove one row or put the quantities in a single row.").format(
			row, first_row, summary
		)
	return _("This item is entered twice: {0}. Remove one row or put the quantities in a single row.").format(
		summary
	)


def _canonical_json(value):
	if not value:
		return "{}"
	if isinstance(value, str):
		value = frappe.parse_json(value)
	return json.dumps(value, sort_keys=True, separators=(",", ":"))

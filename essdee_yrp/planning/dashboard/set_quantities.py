import json
from collections import defaultdict
from functools import cached_property

import frappe
from frappe.utils import cint, flt

IPD_SETTINGS = "SD YRP IPD Settings"


def get_default_set_item_attribute():
	"""Default Set Item Attribute from SD YRP IPD Settings (e.g. 'Part')."""
	return frappe.db.get_single_value(IPD_SETTINGS, "default_set_item_attribute") or None


def _count_mapping_values(mappings):
	"""{mapping: distinct attribute value count} from YRP Item Item Attribute Mapping Value."""
	names = sorted({name for name in mappings if name})
	if not names:
		return {}
	rows = frappe.get_all(
		"YRP Item Item Attribute Mapping Value",
		filters={"parent": ["in", names], "parenttype": "YRP Item Item Attribute Mapping"},
		fields=["parent", "attribute_value"],
		limit_page_length=0,
	)
	values_by_mapping = defaultdict(set)
	for row in rows:
		value = row.get("attribute_value")
		if value:
			values_by_mapping[row["parent"]].add(value)
	return {mapping: len(values) for mapping, values in values_by_mapping.items() if values}


def _item_attribute_mapping_counts(items, attribute_by_item):
	"""{item: parts_count} from template Item's Item Variant Attribute mapping for its set attribute."""
	names = sorted({item for item in items if item and attribute_by_item.get(item)})
	if not names:
		return {}
	attributes = sorted({attribute_by_item[item] for item in names})
	rows = frappe.get_all(
		"Item Variant Attribute",
		filters={"parent": ["in", names], "parenttype": "Item", "attribute": ["in", attributes]},
		fields=["parent", "attribute", "mapping"],
		limit_page_length=0,
	)
	mapping_by_item = {}
	for row in rows:
		parent = row.get("parent")
		if row.get("attribute") == attribute_by_item.get(parent) and row.get("mapping"):
			mapping_by_item[parent] = row["mapping"]
	counts = _count_mapping_values(mapping_by_item.values())
	return {
		item: counts[mapping]
		for item, mapping in mapping_by_item.items()
		if counts.get(mapping, 0) > 0
	}


def get_set_ipd_info(production_details, default_set_attribute=None):
	"""{IPD: {part_attribute, size_attribute, parts_count}} for set-item IPDs among `production_details`.

	Resolves the set item attribute from IPD.set_item_attribute falling back to
	SD YRP IPD Settings.default_set_item_attribute, and counts its part values from:
	1. IPD's YRP IPD Item Attribute mapping values
	2. IPD's set_item_combination_details distinct set_item_attribute_value entries
	3. Template Item's Item Variant Attribute mapping values
	"""
	names = sorted({name for name in production_details if name})
	if not names:
		return {}
	rows = [
		row
		for row in frappe.get_all(
			"YRP Item Production Detail",
			filters={"name": ["in", names], "is_set_item": 1},
			fields=["name", "item", "set_item_attribute", "primary_item_attribute", "is_set_item"],
			limit_page_length=0,
		)
		if row.get("name") in names and cint(row.get("is_set_item"))
	]
	if not rows:
		return {}
	if default_set_attribute is None and any(not row.get("set_item_attribute") for row in rows):
		default_set_attribute = get_default_set_item_attribute()
	ipds = {
		row["name"]: {
			"item": row.get("item"),
			"part_attribute": row.get("set_item_attribute") or default_set_attribute,
			"size_attribute": row.get("primary_item_attribute"),
			"parts_count": 0,
		}
		for row in rows
	}

	# 1. Count part values from YRP IPD Item Attribute -> mapping values.
	ipd_names = list(ipds)
	ipd_attrs = frappe.get_all(
		"YRP IPD Item Attribute",
		filters={"parent": ["in", ipd_names], "parenttype": "YRP Item Production Detail"},
		fields=["parent", "attribute", "mapping"],
		limit_page_length=0,
	)
	mapping_by_ipd = {}
	for attr_row in ipd_attrs:
		parent = attr_row.get("parent")
		info = ipds.get(parent)
		if info and attr_row.get("attribute") == info["part_attribute"] and attr_row.get("mapping"):
			mapping_by_ipd[parent] = attr_row["mapping"]
	mapping_counts = _count_mapping_values(mapping_by_ipd.values())
	for ipd_name, mapping in mapping_by_ipd.items():
		if mapping_counts.get(mapping, 0) > 0:
			ipds[ipd_name]["parts_count"] = mapping_counts[mapping]

	# 2. Fallback: distinct set_item_attribute_value rows in set_item_combination_details.
	missing = [name for name, info in ipds.items() if not info["parts_count"]]
	if missing:
		comb_rows = frappe.get_all(
			"SD YRP Item Production Detail Set Item Combination",
			filters={
				"parent": ["in", missing],
				"parenttype": "YRP Item Production Detail",
				"parentfield": "set_item_combination_details",
			},
			fields=["parent", "set_item_attribute_value"],
			limit_page_length=0,
		)
		parts_by_ipd = defaultdict(set)
		for comb in comb_rows:
			val = comb.get("set_item_attribute_value")
			if val:
				parts_by_ipd[comb["parent"]].add(val)
		for ipd_name, parts in parts_by_ipd.items():
			if parts:
				ipds[ipd_name]["parts_count"] = len(parts)

	# 3. Fallback: template Item's Item Variant Attribute mapping values for part_attribute.
	missing = [name for name, info in ipds.items() if not info["parts_count"] and info.get("item")]
	if missing:
		attr_by_item = {
			ipds[name]["item"]: ipds[name]["part_attribute"]
			for name in missing
			if ipds[name].get("part_attribute")
		}
		item_counts = _item_attribute_mapping_counts(attr_by_item.keys(), attr_by_item)
		for ipd_name in missing:
			count = item_counts.get(ipds[ipd_name]["item"], 0)
			if count > 0:
				ipds[ipd_name]["parts_count"] = count

	return {
		name: {
			"part_attribute": info["part_attribute"],
			"size_attribute": info["size_attribute"],
			"parts_count": info["parts_count"],
		}
		for name, info in ipds.items()
	}


def get_item_set_parts_counts(item_codes, default_set_attribute=None):
	"""{item: parts_count} for set items (count > 1) resolved from approved IPDs, else template Item's default set attribute mapping."""
	codes = sorted({code for code in item_codes if code})
	if not codes:
		return {}
	has_approval = frappe.db.has_column("YRP Item Production Detail", "approval_status")
	ipd_filters = {"item": ["in", codes]}
	if has_approval:
		ipd_filters["approval_status"] = "Approved"
	ipd_fields = (
		["name", "item", "is_set_item", "approval_status"] if has_approval else ["name", "item", "is_set_item"]
	)
	ipd_rows = frappe.get_all(
		"YRP Item Production Detail",
		filters=ipd_filters,
		fields=ipd_fields,
		limit_page_length=0,
	)
	approved_by_item = defaultdict(list)
	for row in ipd_rows:
		if has_approval and row.get("approval_status") != "Approved":
			continue
		if row.get("item") in codes:
			approved_by_item[row["item"]].append(row)

	set_ipd_names = [
		row["name"]
		for rows in approved_by_item.values()
		for row in rows
		if cint(row.get("is_set_item"))
	]
	ipd_info = (
		get_set_ipd_info(set_ipd_names, default_set_attribute=default_set_attribute) if set_ipd_names else {}
	)

	result = {}
	unresolved_items = []
	for item in codes:
		rows = approved_by_item.get(item)
		if rows:
			counts = {
				(ipd_info.get(row["name"], {}).get("parts_count") or 1) if cint(row.get("is_set_item")) else 1
				for row in rows
			}
			if len(counts) == 1:
				count = next(iter(counts))
				if count > 1:
					result[item] = count
		else:
			unresolved_items.append(item)

	if unresolved_items:
		if default_set_attribute is None:
			default_set_attribute = get_default_set_item_attribute()
		if default_set_attribute:
			item_counts = _item_attribute_mapping_counts(
				unresolved_items, {item: default_set_attribute for item in unresolved_items}
			)
			for item, count in item_counts.items():
				if count > 1:
					result[item] = count
	return result


def get_order_set_parts_counts(orders, items_by_ppo, default_set_attribute=None):
	"""{PPO: parts_count} (>1) for set-item PPOs using explicit production_detail IPD, else item's IPD/default set attribute."""
	if not orders:
		return {}
	explicit_ipds = sorted({order.get("production_detail") for order in orders if order.get("production_detail")})
	resolved_explicit_ipds = set()
	explicit_set_ipds = []
	if explicit_ipds:
		explicit_rows = frappe.get_all(
			"YRP Item Production Detail",
			filters={"name": ["in", explicit_ipds]},
			fields=["name", "is_set_item"],
			limit_page_length=0,
		)
		for row in explicit_rows:
			ipd_name = row.get("name")
			if ipd_name not in explicit_ipds:
				continue
			resolved_explicit_ipds.add(ipd_name)
			if cint(row.get("is_set_item")):
				explicit_set_ipds.append(ipd_name)
	ipd_info = (
		get_set_ipd_info(explicit_set_ipds, default_set_attribute=default_set_attribute)
		if explicit_set_ipds
		else {}
	)
	single_items = sorted(
		{
			items_by_ppo[order["name"]]["item"]
			for order in orders
			if order["name"] in items_by_ppo
			and items_by_ppo[order["name"]].get("item")
			and "," not in items_by_ppo[order["name"]]["item"]
			and not (order.get("production_detail") and order["production_detail"] in resolved_explicit_ipds)
		}
	)
	item_counts = (
		get_item_set_parts_counts(single_items, default_set_attribute=default_set_attribute)
		if single_items
		else {}
	)
	result = {}
	for order in orders:
		name = order["name"]
		ipd_name = order.get("production_detail")
		if ipd_name and ipd_name in resolved_explicit_ipds:
			count = cint((ipd_info.get(ipd_name) or {}).get("parts_count"))
			if count > 1:
				result[name] = count
			continue
		item = (items_by_ppo.get(name) or {}).get("item")
		if item and "," not in item and item_counts.get(item, 1) > 1:
			result[name] = item_counts[item]
	return result


def get_set_attributes(production_details):
	"""{IPD: (part attribute, size attribute)} of the set-item IPDs among `production_details`."""
	info = get_set_ipd_info(production_details)
	return {name: (entry["part_attribute"], entry["size_attribute"]) for name, entry in info.items()}


def get_variant_attributes(variants):
	"""{variant: {attribute: value}}."""
	variants = list({variant for variant in variants if variant})
	if not variants:
		return {}
	rows = frappe.get_all(
		"Item Variant Attribute",
		filters={"parent": ["in", variants], "parenttype": "Item"},
		fields=["parent", "attribute", "attribute_value"],
		limit_page_length=0,
	)
	result = defaultdict(dict)
	for row in rows:
		result[row["parent"]][row["attribute"]] = row["attribute_value"]
	return result


def get_major_colour(set_combination):
	return (json.loads(set_combination) if set_combination else {}).get("major_colour") or ""


def count_sets(rows, attributes, part_attribute, size_attribute, parts):
	"""Complete sets in `rows` of (variant, set combination, quantity).

	Per major colour and size a set needs every one of `parts`, so it counts the fewest of them;
	a row whose variant has no part is already a whole set.
	"""
	whole = 0.0
	by_key = defaultdict(lambda: defaultdict(float))
	for variant, combination, quantity in rows:
		values = attributes.get(variant, {})
		part = values.get(part_attribute)
		if not part:
			whole += flt(quantity)
			continue
		by_key[(get_major_colour(combination), values.get(size_attribute))][part] += flt(quantity)
	parts = parts or sorted({part for quantities in by_key.values() for part in quantities})
	return whole + sum(min(quantities.get(part, 0.0) for part in parts) for quantities in by_key.values())


def count_pieces(rows, attributes, part_attribute, parts_count=1):
	"""Component pieces in `rows` of (variant, set combination, quantity).

	Variants with a value for `part_attribute` are already individual part pieces and are summed directly;
	variants without `part_attribute` represent whole sets (e.g. packed sets) and are multiplied by `parts_count`.
	"""
	multiplier = max(cint(parts_count), 1)
	total = 0.0
	for variant, _combination, quantity in rows:
		part = attributes.get(variant, {}).get(part_attribute) if part_attribute else None
		total += flt(quantity) if part else flt(quantity) * multiplier
	return total


class SetQuantities:
	"""Lot and Work Order quantities of set-item lots converted to component pieces; `lots` are SD YRP Lot rows."""

	def __init__(self, lots, orders):
		self.lots = lots
		self.orders = orders

	@cached_property
	def info_by_lot(self):
		by_ipd = get_set_ipd_info(row.get("production_detail") for row in self.lots.values())
		return {
			name: by_ipd[row["production_detail"]]
			for name, row in self.lots.items()
			if row.get("production_detail") in by_ipd
		}

	@cached_property
	def attributes_by_lot(self):
		return {
			name: (info["part_attribute"], info["size_attribute"])
			for name, info in self.info_by_lot.items()
		}

	def is_set(self, lot):
		return lot in self.info_by_lot

	@cached_property
	def order_rows(self):
		"""{lot: [(variant, set combination, pieces)]} of the set lots' Lot Order Details."""
		names = list(self.info_by_lot)
		if not names:
			return {}
		rows = frappe.get_all(
			"SD YRP Lot Order Detail",
			filters={"parent": ["in", names], "parenttype": "SD YRP Lot"},
			fields=["parent", "item_variant", "set_combination", "quantity"],
			limit_page_length=0,
		)
		result = defaultdict(list)
		for row in rows:
			result[row["parent"]].append((row["item_variant"], row["set_combination"], row["quantity"]))
		return result

	@cached_property
	def calculated_rows(self):
		"""{work order: [(variant, set combination, delivered, received)]} of the set lots' Work Orders."""
		names = [order["name"] for order in self.orders if self.is_set(order["lot"])]
		if not names:
			return {}
		rows = frappe.get_all(
			"YRP Work Order Calculated Item",
			filters={"parent": ["in", names], "parenttype": "YRP Work Order"},
			fields=["parent", "item_variant", "set_combination", "delivered_quantity", "received_qty"],
			limit_page_length=0,
		)
		result = defaultdict(list)
		for row in rows:
			result[row["parent"]].append(
				(row["item_variant"], row["set_combination"], row.get("delivered_quantity"), row.get("received_qty"))
			)
		return result

	@cached_property
	def received_rows(self):
		"""{work order: [(variant, set combination, received)]} of the set lots' Work Orders."""
		return {
			parent: [(variant, comb, received) for variant, comb, _delivered, received in rows]
			for parent, rows in self.calculated_rows.items()
		}

	@cached_property
	def delivered_rows(self):
		"""{work order: [(variant, set combination, delivered)]} of the set lots' Work Orders."""
		return {
			parent: [(variant, comb, delivered) for variant, comb, delivered, _received in rows]
			for parent, rows in self.calculated_rows.items()
		}

	@cached_property
	def variant_attributes(self):
		rows = [row for rows in self.order_rows.values() for row in rows]
		rows += [row for rows in self.received_rows.values() for row in rows]
		rows += [row for rows in self.delivered_rows.values() for row in rows]
		return get_variant_attributes(row[0] for row in rows)

	def get_parts(self, lot):
		info = self.info_by_lot.get(lot)
		if not info or not info.get("part_attribute"):
			return []
		part_attribute = info["part_attribute"]
		return sorted(
			{
				self.variant_attributes.get(row[0], {}).get(part_attribute)
				for row in self.order_rows.get(lot, [])
			}
			- {None}
		)

	def get_parts_count(self, lot):
		"""Number of garment parts per set for `lot` (1 for non-set lots)."""
		info = self.info_by_lot.get(lot)
		if not info:
			return 1
		if cint(info.get("parts_count")) > 0:
			return cint(info["parts_count"])
		return len(self.get_parts(lot)) or 1

	def count(self, lot, rows):
		part_attribute, size_attribute = self.attributes_by_lot[lot]
		return count_sets(rows, self.variant_attributes, part_attribute, size_attribute, self.get_parts(lot))

	def count_lot_pieces(self, lot, rows):
		part_attribute = self.info_by_lot[lot]["part_attribute"]
		return count_pieces(rows, self.variant_attributes, part_attribute, self.get_parts_count(lot))

	def get_lot_sets(self, lot):
		return self.count(lot, self.order_rows.get(lot, []))

	def get_lot_pieces(self, lot):
		rows = self.order_rows.get(lot, [])
		if rows:
			return self.count_lot_pieces(lot, rows)
		return flt(self.lots[lot].get("total_order_quantity"))

	def get_received_sets(self, lot, orders):
		return self.count(lot, [row for order in orders for row in self.received_rows.get(order["name"], [])])

	def get_received_pieces(self, lot, orders):
		return self.count_lot_pieces(
			lot, [row for order in orders for row in self.received_rows.get(order["name"], [])]
		)

	def get_delivered_pieces(self, lot, orders):
		return self.count_lot_pieces(
			lot, [row for order in orders for row in self.delivered_rows.get(order["name"], [])]
		)

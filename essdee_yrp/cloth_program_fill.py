from collections import OrderedDict

from frappe.utils import flt
from yrp.attribute_links import value as _attribute_value


def fill_from_cloth_program(
	qty_rows, program_rows, cloth_item, dia_attribute, colour_attribute, fabric_types=None
):
	"""Prefill dyeing rows with the Lot's saved Cloth Program kg, uncapped by stock.

	Each planned Dia × Colour (× Fabric Type) gets its program weight once: on the
	planned row, or on its actual-Dia substitute row when only the substitute has
	Knitting stock.
	"""
	from essdee_yrp.fabric_program import split_program_weight

	by_reference, by_attrs = _program_weights(program_rows, cloth_item)
	split_cache = {}
	for key, rows in _target_groups(qty_rows, dia_attribute, colour_attribute).items():
		reference, dia, colour, fabric_type = key
		total_weight = by_reference.get(reference) if reference else None
		if total_weight is None:
			total_weight = by_attrs.get((dia, colour), 0)
		weight = total_weight
		if fabric_type and fabric_types:
			route = (cloth_item, dia, colour or None)
			route_key = (reference, route, flt(total_weight))
			if route_key not in split_cache:
				route_types = fabric_types.get(route) or {}
				split_cache[route_key] = {
					share["fabric_type"]: flt(share["weight"])
					for share in split_program_weight(total_weight, route_types)
				}
			if fabric_type in split_cache[route_key]:
				weight = split_cache[route_key][fabric_type]
			else:
				weight = 0
		target = _target_row(rows, dia_attribute)
		for row in rows:
			row["prefill"] = flt(weight, 3) if row is target else 0


def _program_weights(program_rows, cloth_item):
	by_reference, by_attrs = {}, {}
	for program in program_rows:
		if program.cloth_item != cloth_item:
			continue
		weight = flt(program.weight)
		if program.get("reference_item_variant"):
			reference = program.reference_item_variant
			by_reference[reference] = by_reference.get(reference, 0) + weight
		key = (_attribute_value(program.dia), _attribute_value(program.colour))
		by_attrs[key] = by_attrs.get(key, 0) + weight
	return by_reference, by_attrs


def _target_groups(qty_rows, dia_attribute, colour_attribute):
	groups = OrderedDict()
	for row in qty_rows:
		target = row.get("target_attrs") or row.get("out_attrs") or {}
		key = (
			row.get("reference_item_variant") or "",
			target.get(dia_attribute),
			target.get(colour_attribute),
			row.get("fabric_type") or "",
		)
		groups.setdefault(key, []).append(row)
	return groups


def _is_planned_dia(row, dia_attribute):
	target_dia = (row.get("target_attrs") or {}).get(dia_attribute)
	return not target_dia or (row.get("out_attrs") or {}).get(dia_attribute) == target_dia


def _target_row(rows, dia_attribute):
	planned = next((row for row in rows if _is_planned_dia(row, dia_attribute)), rows[0])
	if flt(planned.get("source_available")) > 0:
		return planned
	stocked = (row for row in rows if row is not planned and flt(row.get("source_available")) > 0)
	return next(stocked, planned)

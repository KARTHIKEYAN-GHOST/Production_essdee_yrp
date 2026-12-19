# Copyright (c) 2026, anas@essdee.fit and contributors
# For license information, please see license.txt
"""SD Lot -> Cloth Program (CPD) auto-builder.

ONE whitelisted orchestrator (`build_cloth_programs`) runs Phases 2-4:
  2. find-or-create the cloth Item's CPD (Item Production Detail, is_cloth_item=1),
     stamp yarn + processes + cloth_per_kg_yarn, ADDITIVELY seed (union-merge —
     shared cloths keep sibling lots' rows) knitting_dia_details from the demanded
     dias and dyeing_colour_details {dia, greige->demanded colour} from the
     demanded (dia,colour) tuples, copy the garment IPD's synced compacting
     references for that cloth, and save() as Not Approved (matrices auto-rebuild
     via fabric_ipd.sync_fabric_process_matrices).
  3. attach a Lot Fabric Detail row (cloth_item + CPD) if absent.
  4. write the Lot's transient fabric_requirement_details JSON and lot.save() so
     save_fabric_requirement_details (before_validate) writes lot_fabric_requirements
     and rebuild_plans_after_save (on_update) runs the Phase-5 solver.

Reachability invariant: because the CPD's dyeing to_colours and knitting dias are
seeded from the SAME Phase-1 tuples, final_combos(CPD) contains every requirement
combo -> save_fabric_requirement_details never throws "No chain path produces".
Because compute_cloth_demand emits the finished panel/packing colour, each route
also declares the physical colour received from knitting. A Dyeing Process is
required only where those two colours differ. Direct AMEL/GMEL routes persist a
same-value routing row so their exact Dia/Colour recipe is retained, but matrix
generation and the backward planner bypass dyeing for that row.
"""

import math

import frappe
from frappe import _
from frappe.utils import cint, flt
from yrp import attribute_links as attribute_db
from yrp.attribute_links import value as _attribute_value

from essdee_yrp.api.work_order import _guard_not_modified
from essdee_yrp.cloth_program_access import require_cloth_program_role
from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import (
	get_colour_attribute,
	get_dia_attribute,
)
from essdee_yrp.fabric_ipd import (
	build_cloth_conversion_rule_mappings,
	synthesize_fabric_processes_from_tabs,
)
from essdee_yrp.fabric_program import (
	get_greige_colour,
	get_knitting_output_colour_map,
	get_program_addition_key,
	get_program_fabric_types,
	get_stored_program_additions,
	resolve_program_additions,
)
from essdee_yrp.fabric_requirement import compute_cloth_demand, get_fabric_type

# Build Cloth Programs asks two colour-level questions: whether the input is
# dyed yarn and whether Knitting outputs the Finished Colour. The physical
# non-dyed colour is configured in IPD Settings and shared by the yarn input
# and default knitting output so Desk, /web, stored IPDs, matrices and Work
# Orders cannot disagree.


def _normalize_yarns(selection, required=True):
	"""Return the popup yarn recipe as validated ``[{yarn_item, ratio}]``.

	``yarn_item`` remains accepted as the one-yarn legacy payload so older
	Desk assets and API callers keep working while both current UIs submit the
	full recipe.  A populated recipe is strict because the process matrix and
	Work Order calculation split the knitting input by these percentages.
	"""
	raw = selection.get("yarns") or []
	if not raw and selection.get("yarn_item"):
		raw = [{"yarn_item": selection.get("yarn_item"), "ratio": 100}]

	yarns, seen, total = [], set(), 0.0
	for index, row in enumerate(raw, 1):
		yarn_item = (row.get("yarn_item") or "").strip()
		ratio = flt(row.get("ratio"))
		if not yarn_item:
			frappe.throw(_("Yarn row {0}: select a Yarn Item.").format(index))
		if yarn_item in seen:
			frappe.throw(_("Yarn row {0}: duplicate Yarn Item {1}.").format(index, yarn_item))
		if ratio <= 0:
			frappe.throw(_("Yarn row {0}: Ratio must be greater than zero.").format(index))
		seen.add(yarn_item)
		total += ratio
		yarns.append({"yarn_item": yarn_item, "ratio": ratio})

	if not yarns and not required:
		return []
	if not yarns:
		frappe.throw(_("Add at least one yarn to the Yarn Recipe."))
	if abs(total - 100.0) > 0.001:
		frappe.throw(_("Yarn Ratio total must be exactly 100. Current total is {0}.").format(flt(total, 3)))
	return yarns


def _item_yarns_for_cloth(cloth_item, required=False):
	"""Return the reusable yarn recipe stored on the cloth Item master."""
	item = frappe.get_cached_doc("Item", cloth_item)
	if item.get("yarn_ratio_details") and not item.get("is_cloth_item"):
		frappe.throw(_("Enable 'Is Cloth Item' on Item {0} before using its Yarn Ratio.").format(cloth_item))
	rows = [
		{
			"yarn_item": row.get("yarn_item"),
			"ratio": flt(row.get("ratio")),
		}
		for row in (item.get("yarn_ratio_details") or [])
		if row.get("yarn_item")
	]
	if not rows:
		if required:
			frappe.throw(
				_(
					"Cloth Item {0} has no Yarn Ratio. Open the Item, enable "
					"'Is Cloth Item', and add a yarn recipe totalling 100%."
				).format(cloth_item)
			)
		return []
	return _normalize_yarns({"yarns": rows})


def _recipe_map(rows):
	"""Canonical recipe snapshot for safe CPD profile comparison and reuse."""
	result = {}
	for row in rows or []:
		colour = _attribute_value(row.get("colour"))
		yarn_item = row.get("yarn_item")
		if colour and yarn_item:
			result.setdefault(colour, {})[yarn_item] = (
				flt(row.get("ratio")),
				_attribute_value(row.get("yarn_colour")) or None,
			)
	return result


def _item_variant_attributes(item):
	return set(
		frappe.get_all(
			"Item Variant Attribute",
			filters={
				"parent": item,
				"parenttype": "Item",
			},
			pluck="attribute",
		)
	)


def _validate_yarn_colour(yarn_item, yarn_colour, row_label):
	"""Validate the physical Colour consumed from a variant-aware yarn Item.

	Legacy yarn templates without a Colour attribute remain valid with a blank
	value. Once a yarn declares Colour, every operational recipe must identify the
	exact input variant so the knitting matrix and Work Order consume the right
	stock item.
	"""
	attributes = _item_variant_attributes(yarn_item)
	unsupported = sorted(attributes - {get_colour_attribute()})
	if unsupported:
		frappe.throw(
			_("{0}: Yarn Item {1} may only use the Colour variant attribute; remove {2}.").format(
				row_label, yarn_item, ", ".join(unsupported)
			)
		)
	has_colour_attribute = get_colour_attribute() in attributes
	yarn_colour = (yarn_colour or "").strip()
	if has_colour_attribute and not yarn_colour:
		frappe.throw(_("{0}: select the Yarn Colour for {1}.").format(row_label, yarn_item))
	if not yarn_colour:
		return None
	if not has_colour_attribute:
		frappe.throw(
			_("{0}: Yarn Item {1} does not define the Colour attribute.").format(row_label, yarn_item)
		)
	if not has_attribute_value(get_colour_attribute(), yarn_colour):
		frappe.throw(_("{0}: {1} is not a Colour attribute value.").format(row_label, yarn_colour))
	return yarn_colour


def _normalize_colour_flags(selection, fieldname, label, required_colours):
	"""Validate a colour-level checkbox list submitted by current UIs."""
	required = list(dict.fromkeys(colour for colour in required_colours if colour))
	raw = selection.get(fieldname) or []
	normalised = []
	for index, row in enumerate(raw, 1):
		colour = (_attribute_value(row.get("colour")) if isinstance(row, dict) else row) or ""
		colour = colour.strip()
		if not colour:
			frappe.throw(_("{0} row {1}: select a Colour.").format(label, index))
		if colour not in required:
			frappe.throw(_("{0} row {1}: {2} is not required for this Lot.").format(label, index, colour))
		if colour in normalised:
			frappe.throw(_("Duplicate {0} Colour {1}.").format(label, colour))
		if not has_attribute_value(get_colour_attribute(), colour):
			frappe.throw(_("{0} is not a Colour attribute value.").format(colour))
		normalised.append(colour)
	return [colour for colour in required if colour in normalised]


def _normalize_dyed_yarn_colours(selection, required_colours):
	"""Validate the colour-level dyed-yarn choice submitted by current UIs."""
	return _normalize_colour_flags(selection, "dyed_yarn_colours", "Dyed yarn colour", required_colours)


def _derive_colour_yarn_recipes(item_yarns, required_colours, dyed_colours, source_colours=None):
	"""Expand the Item-master recipe using one yarn type choice per colour.

	Dyed-yarn colours consume the matching finished-colour yarn variant. Every
	non-dyed colour consumes the exact colour configured in IPD Settings. When
	a legacy caller explicitly supplies another physical source (for example
	Anthra Melange), that matching yarn variant is consumed. Attribute-less
	legacy yarn Items keep a blank colour so old profiles remain buildable.
	"""
	dyed = set(dyed_colours)
	sources = source_colours or {}
	non_dyed_colour = _attribute_value(_cloth_program_defaults().get("knitting_output_colour"))
	rows = []
	for colour in required_colours:
		for yarn in item_yarns:
			yarn_item = yarn["yarn_item"]
			attributes = _item_variant_attributes(yarn_item)
			yarn_colour = None
			if get_colour_attribute() in attributes:
				source_colour = sources.get(colour) or non_dyed_colour
				yarn_colour = colour if colour in dyed else source_colour
				if not yarn_colour:
					frappe.throw(
						_(
							"Set Default Non-Dyed Colour in IPD Settings before "
							"building a cloth program with non-dyed yarn."
						)
					)
			rows.append(
				{
					"colour": colour,
					"yarn_item": yarn_item,
					"yarn_colour": yarn_colour,
					"ratio": yarn["ratio"],
				}
			)
	return _normalize_colour_yarn_recipes({"colour_yarn_recipes": rows}, required_colours)


def _normalize_colour_yarn_recipes(selection, required_colours):
	"""Validate the Build Cloth Program colour recipes.

	The current popup's colour-level selection is expanded before reaching this
	validator. Legacy API callers may still submit explicit colour rows or one
	shared ``yarns`` recipe. The normalized rows are the immutable recipe
	snapshot stored on the generated cloth IPD.
	"""
	required_colours = list(dict.fromkeys(colour for colour in required_colours if colour))
	raw = selection.get("colour_yarn_recipes") or []
	if not raw:
		shared = _normalize_yarns(selection)
		raw = [
			{
				"colour": colour,
				"yarn_item": row["yarn_item"],
				"yarn_colour": _attribute_value(row.get("yarn_colour")),
				"ratio": row["ratio"],
			}
			for colour in required_colours
			for row in shared
		]

	groups = {}
	seen = set()
	for index, row in enumerate(raw, 1):
		colour = (_attribute_value(row.get("colour")) or "").strip()
		yarn_item = (row.get("yarn_item") or "").strip()
		yarn_colour = _attribute_value(row.get("yarn_colour"))
		ratio = flt(row.get("ratio"))
		if not colour:
			frappe.throw(_("Colour yarn row {0}: select a Colour.").format(index))
		if colour not in required_colours:
			frappe.throw(_("Colour yarn row {0}: {1} is not required for this Lot.").format(index, colour))
		if not yarn_item:
			frappe.throw(_("Colour yarn row {0}: select a Yarn Item.").format(index))
		key = (colour, yarn_item)
		if key in seen:
			frappe.throw(
				_("Colour yarn row {0}: duplicate Yarn Item {1} for {2}.").format(index, yarn_item, colour)
			)
		if ratio <= 0:
			frappe.throw(_("Colour yarn row {0}: Ratio must be greater than zero.").format(index))
		yarn_colour = _validate_yarn_colour(
			yarn_item,
			yarn_colour,
			_("Colour yarn row {0}").format(index),
		)
		seen.add(key)
		groups.setdefault(colour, []).append(
			{
				"colour": colour,
				"yarn_item": yarn_item,
				"yarn_colour": yarn_colour,
				"ratio": ratio,
			}
		)

	missing = [colour for colour in required_colours if colour not in groups]
	if missing:
		frappe.throw(
			_("Add a yarn recipe for every demanded colour. Missing: {0}.").format(", ".join(missing))
		)
	for colour, rows in groups.items():
		total = sum(flt(row["ratio"]) for row in rows)
		if abs(total - 100.0) > 0.001:
			frappe.throw(
				_("{0}: Yarn Ratio total must be exactly 100. Current total is {1}.").format(
					colour, flt(total, 3)
				)
			)
	return [row for colour in required_colours for row in groups[colour]]


def _normalize_knitting_output_colours(selection, required_colours):
	"""Return one knitting-output colour for every demanded finished colour.

	``greige_colour`` remains a supported legacy payload: it is expanded over
	all demanded colours.  Current callers submit explicit rows so one cloth
	can knit several physical output colours in the same production profile.
	"""
	required_colours = list(dict.fromkeys(colour for colour in required_colours if colour))
	raw = selection.get("knitting_output_colours") or []
	if isinstance(raw, dict):
		raw = [
			{
				"colour": colour,
				"knitting_output_colour": output_colour,
			}
			for colour, output_colour in raw.items()
		]

	legacy = (selection.get("greige_colour") or "").strip()
	if not raw and legacy:
		raw = [
			{
				"colour": colour,
				"knitting_output_colour": legacy,
			}
			for colour in required_colours
		]

	output_by_colour = {}
	for index, row in enumerate(raw, 1):
		colour = (
			_attribute_value(row.get("colour"))
			or row.get("target_colour")
			or _attribute_value(row.get("finished_colour"))
			or ""
		).strip()
		output_colour = (
			_attribute_value(row.get("knitting_output_colour")) or row.get("output_colour") or ""
		).strip()
		if not colour:
			frappe.throw(_("Knitting output row {0}: select the Finished Colour.").format(index))
		if colour not in required_colours:
			frappe.throw(
				_("Knitting output row {0}: {1} is not required for this Lot.").format(index, colour)
			)
		if not output_colour:
			frappe.throw(
				_("Knitting output row {0}: select the colour received after Knitting for {1}.").format(
					index, colour
				)
			)
		if colour in output_by_colour:
			frappe.throw(_("Knitting output row {0}: duplicate Finished Colour {1}.").format(index, colour))
		if not has_attribute_value(get_colour_attribute(), output_colour):
			frappe.throw(_("{0} is not a {1} attribute value.").format(output_colour, get_colour_attribute()))
		output_by_colour[colour] = output_colour

	missing = [colour for colour in required_colours if colour not in output_by_colour]
	if missing:
		frappe.throw(
			_("Select the Knitting Output Colour for every demanded colour. Missing: {0}.").format(
				", ".join(missing)
			)
		)
	return [
		{
			"colour": colour,
			"knitting_output_colour": output_by_colour[colour],
		}
		for colour in required_colours
	]


def _normalize_fabric_routes(selection, required_routes):
	"""Validate exact final -> knitting receipt routes.

	``required_routes`` is the Lot demand's ``[(finished_dia,
	finished_colour), ...]``. Current clients submit ``fabric_routes`` with
	both physical knitting attributes. Older clients submit one output colour
	per finished colour; that remains valid and defaults the knitting Dia to
	the finished Dia.
	"""
	required = list(dict.fromkeys((dia, colour) for dia, colour in required_routes if dia and colour))
	raw = selection.get("fabric_routes") or []
	if not raw:
		colour_rows = _normalize_knitting_output_colours(
			selection, list(dict.fromkeys(colour for _dia, colour in required))
		)
		output_by_colour = {
			_attribute_value(row["colour"]): _attribute_value(row["knitting_output_colour"])
			for row in colour_rows
		}
		raw = [
			{
				"finished_dia": dia,
				"finished_colour": colour,
				"knitting_output_dia": dia,
				"knitting_output_colour": output_by_colour[colour],
			}
			for dia, colour in required
		]

	normalised = []
	seen = set()
	for index, row in enumerate(raw, 1):
		final_dia = (
			_attribute_value(row.get("finished_dia")) or _attribute_value(row.get("dia")) or ""
		).strip()
		final_colour = (
			_attribute_value(row.get("finished_colour")) or _attribute_value(row.get("colour")) or ""
		).strip()
		knitting_dia = (
			_attribute_value(row.get("knitting_output_dia")) or row.get("knitting_dia") or final_dia
		).strip()
		knitting_colour = (
			_attribute_value(row.get("knitting_output_colour")) or row.get("output_colour") or ""
		).strip()
		key = (final_dia, final_colour)
		if key not in required:
			frappe.throw(
				_("Fabric route row {0}: {1} / {2} is not required for this Lot.").format(
					index, final_colour or "?", final_dia or "?"
				)
			)
		if key in seen:
			frappe.throw(
				_("Fabric route row {0}: duplicate Finished Colour / Dia {1} / {2}.").format(
					index, final_colour, final_dia
				)
			)
		if not knitting_dia or not knitting_colour:
			frappe.throw(_("Fabric route row {0}: select both Knitting Output Dia and Colour.").format(index))
		for value, attribute in (
			(final_dia, get_dia_attribute()),
			(knitting_dia, get_dia_attribute()),
			(final_colour, get_colour_attribute()),
			(knitting_colour, get_colour_attribute()),
		):
			if not has_attribute_value(attribute, value):
				frappe.throw(_("{0} is not a {1} attribute value.").format(value, attribute))
		seen.add(key)
		normalised.append(
			{
				"finished_dia": final_dia,
				"finished_colour": final_colour,
				"knitting_output_dia": knitting_dia,
				"knitting_output_colour": knitting_colour,
				"use_dyed_yarn": cint(row.get("use_dyed_yarn")),
			}
		)

	missing = [f"{colour} / {dia}" for dia, colour in required if (dia, colour) not in seen]
	if missing:
		frappe.throw(
			_("Add a fabric route for every demanded Colour / Dia. Missing: {0}.").format(", ".join(missing))
		)
	return normalised


def _derive_fabric_routes(selection, required_routes, dyed_colours):
	"""Dyed-yarn colours knit in their finished colour; all others knit in the non-dyed colour."""
	dyed = set(dyed_colours)
	non_dyed_colour = _attribute_value(_cloth_program_defaults().get("knitting_output_colour"))
	raw = selection.get("fabric_routes") or [
		{
			"finished_dia": dia,
			"finished_colour": colour,
			"knitting_output_dia": dia,
		}
		for dia, colour in required_routes
		if dia and colour
	]
	derived = []
	for row in raw:
		final_colour = (
			_attribute_value(row.get("finished_colour")) or _attribute_value(row.get("colour")) or ""
		).strip()
		derived.append(
			{
				**row,
				"knitting_output_colour": final_colour if final_colour in dyed else non_dyed_colour,
				"use_dyed_yarn": 1 if final_colour in dyed else 0,
			}
		)
	if any(not _attribute_value(row.get("knitting_output_colour")) for row in derived):
		frappe.throw(
			_(
				"Set Default Non-Dyed Colour in IPD Settings before building "
				"cloth routes that do not leave Knitting in the finished colour."
			)
		)
	return _normalize_fabric_routes({**selection, "fabric_routes": derived}, required_routes)


def _fabric_route_map(selection):
	"""Canonical exact route map keyed by final ``(Dia, Colour)``."""
	return {
		(_attribute_value(row.get("finished_dia")), _attribute_value(row.get("finished_colour"))): {
			"knitting_output_dia": _attribute_value(row.get("knitting_output_dia")),
			"knitting_output_colour": _attribute_value(row.get("knitting_output_colour")),
			"use_dyed_yarn": cint(row.get("use_dyed_yarn")),
		}
		for row in selection.get("fabric_routes") or []
		if _attribute_value(row.get("finished_dia")) and _attribute_value(row.get("finished_colour"))
	}


def _knitting_output_map(selection):
	"""Canonical ``{finished_colour: knitting_output_colour}``."""
	return {
		_attribute_value(row.get("colour")): _attribute_value(row.get("knitting_output_colour"))
		for row in selection.get("knitting_output_colours") or []
		if _attribute_value(row.get("colour")) and _attribute_value(row.get("knitting_output_colour"))
	}


def _compacting_reference_set(rows):
	"""Canonical data-only compacting snapshot for CPD profile comparison."""
	return frozenset(
		(
			_attribute_value(row.get("colour")) or None,
			_attribute_value(row.get("input_dia")),
			_attribute_value(row.get("compacting_dia")),
		)
		for row in rows or []
		if _attribute_value(row.get("input_dia")) and _attribute_value(row.get("compacting_dia"))
	)


def _compacting_references_compatible(cpd, selection):
	"""Whether requested compacting mappings can safely extend an unused CPD.

	Referenced CPDs still require an exact snapshot match in
	``_profile_matches_exactly``. This looser check only permits an unreferenced
	legacy CPD to be adopted when it has no contradictory output for the same
	Colour + Input Dia.
	"""
	if "compacting_references" not in selection:
		return True

	existing_by_input = {}
	for colour, input_dia, compacting_dia in _compacting_reference_set(
		cpd.get("compacting_reference_details") or []
	):
		existing_by_input.setdefault((colour, input_dia), set()).add(compacting_dia)
	for colour, input_dia, compacting_dia in _compacting_reference_set(
		selection.get("compacting_references") or []
	):
		existing_outputs = existing_by_input.get((colour, input_dia))
		if existing_outputs and compacting_dia not in existing_outputs:
			return False
	return True


def _get_compacting_references_by_cloth(item_production_detail):
	"""Return synced MRP compacting rows grouped by Cloth Item.

	``None`` means the garment IPD has no synced IPD Compacting document, so
	Build Cloth Program preserves the previous/manual CPD behaviour. An empty
	dictionary means a synced document exists but has no completed rows.
	"""
	if not item_production_detail:
		return None
	source_name = frappe.db.get_value(
		"SD YRP IPD Compacting",
		{"item_production_detail": item_production_detail},
		"name",
	)
	if not source_name:
		return None

	source = frappe.get_doc("SD YRP IPD Compacting", source_name)
	if source.get("packing_attribute") != get_colour_attribute():
		frappe.throw(
			_(
				"IPD Compacting {0} uses packing attribute {1}. Cloth IPD "
				"Compacting Details currently support Colour mappings."
			).format(source_name, source.get("packing_attribute") or "(blank)")
		)

	by_cloth = {}
	seen = set()
	for row in source.get("compacting_details") or []:
		cloth_item = row.get("cloth_item")
		input_dia = _attribute_value(row.get("input_dia"))
		compacting_dia = _attribute_value(row.get("compacting_dia"))
		if not (cloth_item and input_dia and compacting_dia):
			continue
		reference = {
			"colour": _attribute_value(row.get("packing_attribute_value")) or None,
			"input_dia": input_dia,
			"compacting_dia": compacting_dia,
			"notes": "",
		}
		key = (
			cloth_item,
			_attribute_value(reference["colour"]),
			input_dia,
			compacting_dia,
		)
		if key in seen:
			continue
		seen.add(key)
		by_cloth.setdefault(cloth_item, []).append(reference)
	return by_cloth


def _profile_matches(cpd, selection):
	"""Whether a CPD can safely be reused for this operational profile."""
	comparisons = (
		("knitting_process", selection.get("knitting_process")),
		("dyeing_process", selection.get("dyeing_process")),
		("compacting_process", selection.get("compacting_process")),
	)
	for fieldname, requested in comparisons:
		existing = cpd.get(fieldname)
		if existing and requested and existing != requested:
			return False
	existing_ratio = flt(cpd.get("cloth_per_kg_yarn"))
	requested_ratio = flt(selection.get("cloth_per_kg_yarn"))
	if existing_ratio and requested_ratio and abs(existing_ratio - requested_ratio) > 0.000001:
		return False
	if not _compacting_references_compatible(cpd, selection):
		return False

	requested_outputs = _knitting_output_map(selection)
	existing_outputs = get_knitting_output_colour_map(cpd)
	if not all(
		not existing_outputs.get(colour) or existing_outputs[colour] == output_colour
		for colour, output_colour in requested_outputs.items()
	):
		return False
	requested_routes = _fabric_route_map(selection)
	existing_routes = {
		(_attribute_value(row.finished_dia), _attribute_value(row.finished_colour)): {
			"knitting_output_dia": _attribute_value(row.knitting_output_dia),
			"knitting_output_colour": _attribute_value(row.knitting_output_colour),
			"use_dyed_yarn": cint(row.get("use_dyed_yarn")),
		}
		for row in cpd.get("fabric_routes") or []
	}
	if not all(
		not existing_routes.get(key) or existing_routes[key] == physical
		for key, physical in requested_routes.items()
	):
		return False
	legacy_greige = selection.get("greige_colour")
	existing_greige = get_greige_colour(cpd)
	return not (
		not requested_outputs and legacy_greige and existing_greige and legacy_greige != existing_greige
	)


def _requested_yarns(selection):
	colour_recipes = selection.get("colour_yarn_recipes") or []
	yarns = _normalize_yarns(selection, required=False)
	if not yarns and colour_recipes:
		first_colour = _attribute_value(colour_recipes[0]["colour"])
		yarns = [
			{"yarn_item": row["yarn_item"], "ratio": row["ratio"]}
			for row in colour_recipes
			if _attribute_value(row["colour"]) == first_colour
		]
	return yarns


def _yarn_ratio_signature(rows, fallback_yarn_item=None):
	parsed = sorted(
		(row.get("yarn_item"), round(flt(row.get("ratio")), 4))
		for row in (rows or [])
		if row.get("yarn_item")
	)
	if parsed:
		return parsed
	return [(fallback_yarn_item, 100.0)] if fallback_yarn_item else []


def _expected_route_map(selection, tuples):
	route_map = _fabric_route_map(selection)
	if route_map:
		return route_map
	output_by_colour = _knitting_output_map(selection)
	legacy_greige = selection.get("greige_colour")
	return {
		(_attribute_value(dia), _attribute_value(colour)): {
			"knitting_output_dia": _attribute_value(dia),
			"knitting_output_colour": (
				output_by_colour.get(_attribute_value(colour)) or _attribute_value(legacy_greige)
			),
		}
		for dia, colour in (tuples or {})
		if dia and colour
	}


def _cpd_has_custom_fabric_processes(cpd):
	"""True when persisted ``fabric_processes`` contains steps outside the
	builder-managed Knitting/Dyeing/Compacting links."""
	managed = {
		p
		for p in (
			cpd.get("knitting_process"),
			cpd.get("dyeing_process"),
			cpd.get("compacting_process"),
		)
		if p
	}
	return any(row.fabric_process not in managed for row in (cpd.get("fabric_processes") or []))


def _profile_matches_exactly(cpd, selection, tuples=None):
	"""Whether ``cpd`` is 100% identical to the requested profile, yarn recipe,
	processes, routes, and tab rows so sharing requires ZERO writes."""
	if _recipe_map(cpd.get("colour_yarn_recipes") or []) != _recipe_map(
		selection.get("colour_yarn_recipes") or []
	):
		return False

	requested_yarns = _requested_yarns(selection)
	if _yarn_ratio_signature(cpd.get("yarn_ratio_details"), cpd.get("yarn_item")) != _yarn_ratio_signature(
		requested_yarns
	):
		return False

	for fieldname in (
		"knitting_process",
		"dyeing_process",
		"compacting_process",
	):
		if (cpd.get(fieldname) or None) != (selection.get(fieldname) or None):
			return False
	if abs(flt(cpd.get("cloth_per_kg_yarn")) - flt(selection.get("cloth_per_kg_yarn"))) > 0.000001:
		return False
	if "compacting_references" in selection and _compacting_reference_set(
		cpd.get("compacting_reference_details") or []
	) != _compacting_reference_set(selection.get("compacting_references") or []):
		return False

	expected_processes = [
		p
		for p in (
			selection.get("knitting_process"),
			selection.get("dyeing_process"),
			selection.get("compacting_process"),
		)
		if p
	]
	actual_processes = [
		row.fabric_process
		for row in sorted(
			cpd.get("fabric_processes") or [],
			key=lambda r: (cint(r.sequence), cint(r.idx)),
		)
	]
	if requested_yarns and expected_processes:
		if actual_processes != expected_processes:
			return False
	elif actual_processes:
		return False

	route_map = _expected_route_map(selection, tuples)
	persist_exact_routes = bool(selection.get("fabric_routes") or selection.get("colour_yarn_recipes"))
	existing_routes = {
		(_attribute_value(row.finished_dia), _attribute_value(row.finished_colour)): {
			"knitting_output_dia": _attribute_value(row.knitting_output_dia),
			"knitting_output_colour": _attribute_value(row.knitting_output_colour),
			"use_dyed_yarn": cint(row.get("use_dyed_yarn")),
		}
		for row in cpd.get("fabric_routes") or []
	}
	if persist_exact_routes:
		requested_routes = {
			key: {
				"knitting_output_dia": _attribute_value(val.get("knitting_output_dia")),
				"knitting_output_colour": _attribute_value(val.get("knitting_output_colour")),
				"use_dyed_yarn": cint(val.get("use_dyed_yarn")),
			}
			for key, val in route_map.items()
		}
		if existing_routes != requested_routes:
			return False
	else:
		if existing_routes:
			return False
		requested_outputs = _knitting_output_map(selection)
		if requested_outputs:
			if get_knitting_output_colour_map(cpd) != requested_outputs:
				return False
		else:
			legacy_greige = selection.get("greige_colour")
			if legacy_greige:
				if get_greige_colour(cpd) != legacy_greige:
					return False
			elif get_knitting_output_colour_map(cpd) or get_greige_colour(cpd):
				return False

	if tuples is not None:
		expected_dias = {
			_attribute_value(route.get("knitting_output_dia"))
			for route in route_map.values()
			if _attribute_value(route.get("knitting_output_dia"))
		}
		existing_dias = {_attribute_value(r.dia) for r in (cpd.get("knitting_dia_details") or [])}
		if existing_dias != expected_dias:
			return False

		if selection.get("dyeing_process"):
			expected_dye = {
				(
					_attribute_value(route.get("knitting_output_dia")),
					_attribute_value(route.get("knitting_output_colour")),
					final_colour,
				)
				for (_final_dia, final_colour), route in route_map.items()
				if _attribute_value(route.get("knitting_output_dia"))
				and _attribute_value(route.get("knitting_output_colour"))
			}
			existing_dye = {
				(_attribute_value(r.dia), _attribute_value(r.from_colour), _attribute_value(r.to_colour))
				for r in (cpd.get("dyeing_colour_details") or [])
			}
			if existing_dye != expected_dye:
				return False
		elif cpd.get("dyeing_colour_details"):
			return False

		if selection.get("compacting_process"):
			expected_compact = {
				(final_colour, _attribute_value(route.get("knitting_output_dia")), final_dia)
				for (final_dia, final_colour), route in route_map.items()
				if _attribute_value(route.get("knitting_output_dia"))
				and _attribute_value(route.get("knitting_output_dia")) != final_dia
			}
			existing_compact = {
				(_attribute_value(r.colour), _attribute_value(r.from_dia), _attribute_value(r.to_dia))
				for r in (cpd.get("compacting_dia_details") or [])
			}
			if existing_compact != expected_compact:
				return False
		elif cpd.get("compacting_dia_details"):
			return False

	if expected_processes and route_map and not frappe.db.exists("YRP IPD Process Matrix", {"ipd": cpd.name}):
		return False

	return True


def _cpd_is_operationally_referenced(cpd_name, excluding_lot=None):
	"""True once any operational document (other than ``excluding_lot``'s own
	Lot Fabric Detail row) has taken a snapshot dependency on ``cpd_name``.

	Matrix rows are intentionally excluded: they are regenerated as part of
	the CPD itself. Lots and execution documents must keep their exact route
	profile, so a changed requirement creates a new CPD version instead.
	"""
	lot_detail_filters = {"production_detail": cpd_name, "parenttype": "SD YRP Lot"}
	lot_filters = {"production_detail": cpd_name}
	if excluding_lot:
		lot_detail_filters["parent"] = ["!=", excluding_lot]
		lot_filters["name"] = ["!=", excluding_lot]

	references = (
		("SD YRP Lot Fabric Detail", lot_detail_filters),
		("SD YRP Lot", lot_filters),
		("YRP Work Order", {"production_detail": cpd_name}),
		("YRP Delivery Challan", {"production_detail": cpd_name}),
		("YRP Goods Received Note", {"production_detail": cpd_name}),
		("YRP Work Order Correction", {"production_detail": cpd_name}),
		("YRP Production Order", {"production_detail": cpd_name}),
		("SD YRP Lot Fabric Conversion", {"production_detail": cpd_name}),
		("SD YRP Bulk Work Order Lot", {"production_detail": cpd_name}),
		("SD YRP Work Order Assignment Item", {"production_detail": cpd_name}),
		("SD YRP Work Order Assignment Lot", {"production_detail": cpd_name}),
		("SD YRP Cutting Plan", {"production_detail": cpd_name}),
		("SD YRP Finishing Plan", {"production_detail": cpd_name}),
	)
	return any(
		frappe.db.table_exists(doctype) and frappe.db.exists(doctype, filters)
		for doctype, filters in references
	)


def _lot_owns_unshared_cpd(cpd_name, rebuilding_lot):
	"""True when ``cpd_name`` is linked to ``rebuilding_lot`` and NO other lot
	or operational document references it."""
	if not (rebuilding_lot and cpd_name):
		return False
	if not frappe.db.exists(
		"SD YRP Lot Fabric Detail",
		{
			"parent": rebuilding_lot,
			"parenttype": "SD YRP Lot",
			"production_detail": cpd_name,
		},
	):
		return False
	return not _cpd_is_operationally_referenced(cpd_name, excluding_lot=rebuilding_lot)


def _find_reusable_cpd(cloth_item, selection, tuples=None, rebuilding_lot=None):
	"""Return ``(cpd_doc, mode)`` where ``mode`` is:
	  - ``"exact"``: an existing CPD matches the requested profile+recipe+routes
	    100% identically — share read-only (nothing is written to it).
	  - ``"edit_own"``: ``rebuilding_lot``'s own CPD has NO other lot or
	    document referencing it — safe to edit in-place.
	  - ``"create"``: ``cpd_doc`` is ``None`` — create a new CPD version.

	An unreferenced old CPD version that does not match exactly is NEVER
	adopted or overwritten.
	"""
	names = attribute_db.get_all(
		"YRP Item Production Detail",
		filters={"item": cloth_item, "is_cloth_item": 1},
		pluck="name",
		order_by="version desc, modified desc",
	)
	preferred = selection.get("production_detail")
	own_unshared = (
		preferred
		if (preferred and preferred in names and _lot_owns_unshared_cpd(preferred, rebuilding_lot))
		else None
	)

	# Check the lot's current CPD first.
	if preferred and preferred in names:
		preferred_doc = frappe.get_cached_doc("YRP Item Production Detail", preferred)
		if _profile_matches_exactly(preferred_doc, selection, tuples=tuples):
			return preferred_doc, "exact"
		if own_unshared and _cpd_has_custom_fabric_processes(preferred_doc):
			return frappe.get_doc("YRP Item Production Detail", preferred), "edit_own"

	# Check all other cloth CPDs for an exact read-only match.
	for name in names:
		if name == preferred:
			continue
		cpd = frappe.get_cached_doc("YRP Item Production Detail", name)
		if _profile_matches_exactly(cpd, selection, tuples=tuples):
			return cpd, "exact"

	# No exact match: allow in-place edit ONLY on this lot's own unshared CPD.
	if own_unshared:
		return frappe.get_doc("YRP Item Production Detail", own_unshared), "edit_own"

	return None, "create"


def _find_or_create_cpd(cloth_item, selection, tuples, rebuilding_lot=None):
	"""Phase 2. selection: {yarns, yarn_item, knitting_process, dyeing_process,
	compacting_process, cloth_per_kg_yarn,
	knitting_output_colours:[{colour, knitting_output_colour}]}.
	tuples: {(dia,colour): kg}.
	Returns the CPD (Item Production Detail) name.

	Sharing is strictly read-only for exact profile+recipe+route+process
	matches (nothing is written to a shared CPD so sibling lots' flows,
	matrices, and Work Orders can never drift). Rebuilding the same lot edits
	only its own CPD when no other lot or document references it; otherwise a
	new CPD version is created."""
	cpd, mode = _find_reusable_cpd(cloth_item, selection, tuples=tuples, rebuilding_lot=rebuilding_lot)
	if mode == "exact":
		return cpd.name

	if cpd is None:
		cpd = frappe.new_doc("YRP Item Production Detail")
	previous_managed_processes = {
		p
		for p in (
			cpd.get("knitting_process"),
			cpd.get("dyeing_process"),
			cpd.get("compacting_process"),
		)
		if p
	}
	# The Lot popup selection is already the authoritative, fully-normalised
	# process profile.  Do not let the new-document defaults hook silently
	# replace an explicit blank (notably compacting_process=None) with the
	# singleton setting while this generated CPD is being saved.
	cpd.flags.skip_ipd_settings_defaults = True
	cpd.item = cloth_item
	# Item Production Detail.is_cloth_item is `fetch_from: item.is_cloth_item`
	# with fetch_if_empty=0 -> Document._validate_links() (which runs BEFORE the
	# doctype's validate hook, see frappe/model/document.py insert()/save())
	# unconditionally re-pulls it from the linked Item on every save, silently
	# discarding the `cpd.is_cloth_item = 1` set below. Live data: only 3 dummy
	# test Items (TT-CLOTH/TT-CLOTH-CC/FT-CLOTH) carry Item.is_cloth_item=1 on
	# essdee_yrp.site — every real cloth Item (e.g. Polyester Velour Fabric) is
	# 0, which would flip the freshly-created CPD back to a GARMENT IPD and
	# crash in ipd_validations.validate_garment_ipd (e.g. "Enter stiching
	# attribute details"). The Item master is the source of truth the fetch
	# reads from, so it must be stamped here too, not just the CPD field.
	if not frappe.db.get_value("Item", cloth_item, "is_cloth_item"):
		frappe.db.set_value("Item", cloth_item, "is_cloth_item", 1)
	cpd.is_cloth_item = 1
	colour_recipes = selection.get("colour_yarn_recipes") or []
	cpd.set(
		"colour_yarn_recipes",
		[
			{
				"cloth_item": cloth_item,
				"colour": _attribute_value(row["colour"]),
				"yarn_item": row["yarn_item"],
				"yarn_colour": _attribute_value(row.get("yarn_colour")),
				"ratio": flt(row["ratio"]),
			}
			for row in colour_recipes
		],
	)
	route_map = _expected_route_map(selection, tuples)
	# Direct legacy callers do not have route-aware downstream matrices. Keep
	# their generated CPD in the legacy shape, while every UI/orchestrated
	# colour recipe persists the exact final-to-knitting route.
	persist_exact_routes = bool(selection.get("fabric_routes") or colour_recipes)
	if persist_exact_routes:
		cpd.set(
			"fabric_routes",
			[
				{
					"finished_dia": final_dia,
					"finished_colour": final_colour,
					**physical,
				}
				for (final_dia, final_colour), physical in route_map.items()
			],
		)
	else:
		cpd.set("fabric_routes", [])

	yarns = _requested_yarns(selection)
	cpd.set("yarn_ratio_details", yarns)
	# Legacy readers still use yarn_item as the primary/first yarn.  The child
	# table is the recipe source of truth and the matrix builder emits every
	# yarn with its percentage.
	cpd.yarn_item = yarns[0]["yarn_item"] if yarns else None
	cpd.cloth_per_kg_yarn = flt(selection.get("cloth_per_kg_yarn"))
	cpd.knitting_process = selection.get("knitting_process")
	cpd.dyeing_process = selection.get("dyeing_process")
	cpd.compacting_process = selection.get("compacting_process")
	if "compacting_references" in selection:
		cpd.set(
			"compacting_reference_details",
			selection.get("compacting_references") or [],
		)

	dias = list(
		dict.fromkeys(
			_attribute_value(route["knitting_output_dia"])
			for route in route_map.values()
			if _attribute_value(route.get("knitting_output_dia"))
		)
	)
	cpd.set("knitting_dia_details", [{"dia": d} for d in dias])

	dye_rows = []
	if cpd.dyeing_process:
		seen_dye = set()
		for (final_dia, colour), route in route_map.items():
			knitting_output = _attribute_value(route.get("knitting_output_colour"))
			knitting_dia = _attribute_value(route.get("knitting_output_dia"))
			if not knitting_output or not knitting_dia:
				frappe.throw(
					_("Select the Knitting Output Colour and Dia for {0} / {1} / {2}.").format(
						cloth_item, colour, final_dia
					)
				)
			key = (knitting_dia, knitting_output, colour)
			if key in seen_dye:
				continue
			seen_dye.add(key)
			dye_rows.append(
				{
					"dia": knitting_dia,
					"from_colour": knitting_output,
					"to_colour": colour,
				}
			)
	cpd.set("dyeing_colour_details", dye_rows)

	compact_rows = []
	if cpd.compacting_process:
		seen_compact = set()
		for (final_dia, colour), route in route_map.items():
			knitting_dia = _attribute_value(route.get("knitting_output_dia"))
			if not knitting_dia or knitting_dia == final_dia:
				continue
			key = (colour, knitting_dia, final_dia)
			if key in seen_compact:
				continue
			seen_compact.add(key)
			compact_rows.append(
				{
					"colour": colour,
					"from_dia": knitting_dia,
					"to_dia": final_dia,
				}
			)
	cpd.set("compacting_dia_details", compact_rows)

	_persist_generic_fabric_rows(cpd, previous_managed_processes=previous_managed_processes)
	# The building Lot's own save rebuilds its plan after the program is reset.
	cpd.flags.rebuilding_lot = rebuilding_lot
	_save_generated_cpd(cpd)
	return cpd.name


def _save_generated_cpd(cpd):
	"""Save a builder-owned cloth IPD without weakening Approved-IPD locking."""
	from essdee_yrp.ipd_validations import (
		allow_generated_cloth_ipd_insert,
		allow_generated_cloth_ipd_update,
	)

	with allow_generated_cloth_ipd_insert(), allow_generated_cloth_ipd_update(cpd):
		cpd.save(ignore_permissions=True)


def _persist_generic_fabric_rows(cpd, previous_managed_processes=None):
	"""Materialize the generic Fabric Processes rows (`fabric_processes` +
	`fabric_value_mappings`) from the just-seeded tab fields — the SAME rows
	manual authoring writes.

	The legacy Knitting/Dyeing/Compacting tabs were REMOVED from the IPD form
	(patches/remove_cloth_ipd_fabric_tabs.py): the generic Fabric Processes tab
	is the only authoring/inspection UI, and it reads the persisted tables. A
	tabs-only CPD renders that tab EMPTY (owner bug, lot F0426-79/3) and is one
	UI-added step away from chain corruption — get_fabric_process_rows prefers
	the persisted table the moment it has ANY row, silently dropping the
	synthesized knitting/dyeing steps.

	Persisting the adapter's own output (synthesize_fabric_processes_from_tabs)
	verbatim guarantees the persisted path rebuilds byte-identical matrices —
	_attach_persisted_mappings reconstitutes exactly these rows. Idempotent:
	managed rows are identified by Process link, not by the old 10/20/30
	sequence slots. A later Build therefore cannot mistake a manually moved
	Washing row for Dyeing and delete it. Existing managed rows retain their
	operator-authored positions while their generated details are refreshed.

	All-or-nothing guard: input_item/output_item are REQD on IPD Fabric
	Process, and the knitting input (yarn_item) may legitimately be blank. A
	PARTIAL persist would disable the tab adapter and drop the unpersistable
	step from the chain — so with any unpersistable row nothing NEW is
	persisted. Previously-persisted managed rows cannot be left behind either
	(they would serve a STALE chain: old yarn input, freshly-seeded dias
	missing from the Introduce mappings -> opaque reachability failure), so
	they are cleared when that empties the table (the adapter then serves the
	fresh tabs, pre-fix behavior exactly) and the build refuses loudly when
	custom unmanaged steps would make the leftover table partial."""
	synthesized = synthesize_fabric_processes_from_tabs(cpd)
	for row in synthesized:
		conversion_rules = build_cloth_conversion_rule_mappings(cpd, row)
		if conversion_rules is not None:
			row.value_mappings = conversion_rules
	managed_processes = {
		process
		for process in (
			cpd.get("knitting_process"),
			cpd.get("dyeing_process"),
			cpd.get("compacting_process"),
		)
		if process
	} | set(previous_managed_processes or ())
	existing_managed_sequences = {
		row.fabric_process: cint(row.sequence)
		for row in cpd.get("fabric_processes") or []
		if row.fabric_process in managed_processes
	}
	managed_sequences = set(existing_managed_sequences.values())
	keep_fp = [
		row for row in cpd.get("fabric_processes") or [] if row.fabric_process not in managed_processes
	]
	keep_vm = [
		row for row in cpd.get("fabric_value_mappings") or [] if cint(row.sequence) not in managed_sequences
	]

	occupied = {cint(row.sequence) for row in keep_fp}
	for row in synthesized:
		process = row.get("fabric_process")
		sequence = existing_managed_sequences.get(process, cint(row.get("sequence")))
		while sequence in occupied:
			sequence += 10
		row.sequence = sequence
		occupied.add(sequence)

	if any(not (row.get("input_item") and row.get("output_item")) for row in synthesized):
		if not (cpd.get("fabric_processes") or cpd.get("fabric_value_mappings")):
			return  # never persisted -> the tab adapter keeps serving the chain
		if keep_fp or keep_vm:
			frappe.throw(
				_(
					"Cloth {0}: select a Yarn — its production detail carries custom fabric "
					"steps, so the persisted knitting/dyeing steps cannot be refreshed "
					"without the knitting input item."
				).format(cpd.item)
			)
		cpd.set("fabric_processes", [])
		cpd.set("fabric_value_mappings", [])
		return

	cpd.set("fabric_processes", keep_fp)
	cpd.set("fabric_value_mappings", keep_vm)
	for row in synthesized:
		cpd.append(
			"fabric_processes",
			{
				"sequence": row.get("sequence"),
				"fabric_process": row.get("fabric_process"),
				"input_item": row.get("input_item"),
				"output_item": row.get("output_item"),
				"quantity_ratio": row.get("quantity_ratio"),
			},
		)
		for m in row.get("value_mappings") or []:
			cpd.append(
				"fabric_value_mappings",
				{
					"sequence": row.get("sequence"),
					"mapping_index": m.get("mapping_index"),
					"attribute": m.get("attribute"),
					"role": m.get("role"),
					"from_value": m.get("from_value"),
					"to_value": m.get("to_value"),
				},
			)

	# Renumber idx sequence-ordered: kept rows RETAIN their old idx while
	# appended rows get idx=len(table) (BaseDocument.append), so a
	# preserve-rebuild would persist DUPLICATE idx values and the Desk grid
	# (ordered by idx) could render the chain out of order. The sort is
	# stable, so within one sequence the synthesized order (Change before
	# Pin per mapping group) is untouched.
	for table in ("fabric_processes", "fabric_value_mappings"):
		rows = sorted(cpd.get(table) or [], key=lambda r: cint(r.sequence))
		for i, r in enumerate(rows, 1):
			r.idx = i
		cpd.set(table, rows)


def _ensure_lot_fabric_detail(lot_doc, cloth_item, cpd_name):
	"""Phase 3. One row per cloth (validate_unique_fabric_cloths); find-or-append."""
	for row in lot_doc.get("lot_fabric_details") or []:
		if row.cloth_item == cloth_item:
			row.production_detail = cpd_name
			return
	lot_doc.append("lot_fabric_details", {"cloth_item": cloth_item, "production_detail": cpd_name})


def _requirement_payload(by_cloth):
	"""Phase 4 payload: the shape save_fabric_requirement_details parses -
	[{cloth_item, requirement:[{dia, colour, weight}]}]."""
	entries = []
	for cloth, tuples in by_cloth.items():
		req = [
			{"dia": dia, "colour": colour or None, "weight": flt(kg)} for (dia, colour), kg in tuples.items()
		]
		entries.append({"cloth_item": cloth, "requirement": req})
	return entries


def _program_final_route(row):
	"""Return the stable final cloth/Dia/Colour identity for a program row."""
	final_dia = _attribute_value(row.get("dia"))
	final_colour = _attribute_value(row.get("colour")) or None
	reference = row.get("reference_item_variant")
	if reference:
		variant = frappe.get_cached_doc("Item", reference)
		attrs = {
			value.attribute: _attribute_value(value.attribute_value)
			for value in variant.get("attributes") or []
		}
		final_dia = attrs.get(get_dia_attribute()) or final_dia
		final_colour = attrs.get(get_colour_attribute()) or final_colour
	return row.get("cloth_item"), final_dia, final_colour


def _exact_program_base_weight(row, raw_demand):
	"""Recover the exact final-route kg before the requirement table rounds it.

	Lot Fabric Requirement intentionally stores three decimals. The plan uses
	those persisted rows, so multiplying its pre-seeded program by a popup
	excess causes a second rounding step. A program row's reference variant
	identifies the exact final Dia/Colour route; use the original demand for
	that route and round only after applying the popup percentage.
	"""
	cloth_item, final_dia, final_colour = _program_final_route(row)

	routes = raw_demand.get(cloth_item) or {}
	for key in (
		(final_dia, final_colour),
		(final_dia, final_colour or ""),
		(final_dia, None),
	):
		if key in routes:
			return flt(routes[key])
	return flt(row.get("weight"))


def _round_program_weight(value):
	"""Match MRP's whole-kilogram cloth-program rounding rule."""
	value = flt(value)
	floor = math.floor(value)
	return math.ceil(value) if value - floor > 0.5 else floor


def _synced_program_route_additions(value, by_fabric_type=False):
	"""Return the resolved per-route whole-kg additions (negative = reduction) keyed for this Lot.

	``by_fabric_type`` adds MRP's Main/accessory fabric type to each key."""
	if not value:
		return {}
	if isinstance(value, str):
		try:
			value = frappe.parse_json(value)
		except TypeError, ValueError:
			frappe.throw(_("Synced Cloth Program Additions are not valid JSON."))
	routes = (value.get("routes") or []) if isinstance(value, dict) else []
	additions = {}
	for row in routes:
		weight = flt(row.get("additional_weight"))
		key = (
			row.get("cloth_item"),
			_attribute_value(row.get("dia")),
			_attribute_value(row.get("colour")) or None,
		)
		if not all(key[:2]) or not weight:
			continue
		if by_fabric_type:
			key = (
				*key,
				row.get("fabric_type")
				or get_fabric_type(row.get("requirement_type"), row.get("accessory_name")),
			)
		additions[key] = additions.get(key, 0) + _round_program_weight(weight)
	return additions


@frappe.whitelist()
def build_cloth_programs(lot, selections, modified=None, excess_percentage=0):
	"""Orchestrator entrypoint (Desk button + /web modal). selections:
	[{cloth_item, yarns:[{yarn_item,ratio}], yarn_item, knitting_process,
	dyeing_process, cloth_per_kg_yarn,
	knitting_output_colours:[{colour,knitting_output_colour}]}].
	``greige_colour`` remains accepted as the legacy one-colour shortcut.
	Synced compacting references are copied from the Lot's garment IPD into
	each generated cloth IPD; they remain data-only and are not calculated."""
	selections = frappe.parse_json(selections) if isinstance(selections, str) else selections
	lot_doc = frappe.get_doc("SD YRP Lot", lot)
	lot_doc.check_permission("write")
	require_cloth_program_role()
	_guard_not_modified(lot_doc, modified)
	excess_percentage = flt(excess_percentage)
	if excess_percentage < 0:
		frappe.throw(_("Knitting program excess percentage cannot be negative."))

	# Popup excess is authoritative for this build. Start from the exact
	# garment demand so MRP Settings cloth allowance is not silently stacked
	# before the operator-entered percentage.
	demand = compute_cloth_demand(lot_doc.name, apply_allowance=False)
	if not demand:
		frappe.throw(_("This lot has no cloth demand. Run 'Calculate Order Items' first, then retry."))

	by_cloth = {}
	for (cloth, dia, colour), kg in demand.items():
		by_cloth.setdefault(cloth, {})[(dia, colour)] = flt(kg)

	sel_by_cloth = {s.get("cloth_item"): s for s in (selections or []) if s.get("cloth_item")}
	current_cpd = {
		row.cloth_item: row.production_detail
		for row in lot_doc.get("lot_fabric_details") or []
		if row.cloth_item and row.production_detail
	}
	compacting_by_cloth = _get_compacting_references_by_cloth(lot_doc.get("production_detail"))
	built, payload = [], {}
	for cloth, tuples in by_cloth.items():
		selection = sel_by_cloth.get(cloth)
		if not selection:
			continue
		# The synced garment-IPD mapping is authoritative. Do not accept this
		# profile data from either frontend; both Desk and Vue call this same
		# server method and receive the saved CPD after the normal reload.
		selection.pop("compacting_references", None)
		if compacting_by_cloth is not None:
			selection["compacting_references"] = compacting_by_cloth.get(cloth, [])
		# The Item master is the source of truth for yarn composition. Legacy
		# callers may still submit a recipe only while an old cloth Item has not
		# yet been configured; current Desk and /web callers submit none.
		item_yarns = _item_yarns_for_cloth(cloth)
		required_colours = list(dict.fromkeys(colour for (_dia, colour) in tuples if colour))
		if required_colours:
			uses_colour_level_contract = "dyed_yarn_colours" in selection
			if uses_colour_level_contract:
				if not item_yarns:
					frappe.throw(
						_(
							"Cloth Item {0} has no Yarn Ratio. Configure its Yarn "
							"Items and ratios before building Cloth Programs."
						).format(cloth)
					)
				dyed_colours = _normalize_dyed_yarn_colours(selection, required_colours)
				selection.pop("same_finished_colours", None)
				selection["fabric_routes"] = _derive_fabric_routes(selection, list(tuples), dyed_colours)
				colour_recipes = _derive_colour_yarn_recipes(item_yarns, required_colours, dyed_colours)
				selection["dyed_yarn_colours"] = dyed_colours
			else:
				recipe_selection = selection
				if item_yarns and not selection.get("colour_yarn_recipes"):
					# Legacy API callers did not submit colour rows.
					recipe_selection = {
						**selection,
						"yarns": item_yarns,
						"yarn_item": None,
					}
				colour_recipes = _normalize_colour_yarn_recipes(recipe_selection, required_colours)
				selection["fabric_routes"] = _normalize_fabric_routes(selection, list(tuples))
			if item_yarns:
				expected = sorted((row["yarn_item"], flt(row["ratio"], 3)) for row in item_yarns)
				for colour in required_colours:
					submitted = sorted(
						(row["yarn_item"], flt(row["ratio"], 3))
						for row in colour_recipes
						if _attribute_value(row["colour"]) == colour
					)
					if submitted != expected:
						frappe.throw(
							_(
								"Cloth Item {0}'s Yarn Ratio changed. Reopen Build "
								"Cloth Programs to use the current Item recipe."
							).format(cloth)
						)
			selection["colour_yarn_recipes"] = colour_recipes
			# Keep the colour-only compatibility view for older profile readers.
			selection["knitting_output_colours"] = [
				{
					"colour": colour,
					"knitting_output_colour": next(
						_attribute_value(route["knitting_output_colour"])
						for route in selection["fabric_routes"]
						if _attribute_value(route["finished_colour"]) == colour
					),
				}
				for colour in required_colours
			]
			first_colour = required_colours[0]
			selection["yarns"] = [
				{
					"yarn_item": row["yarn_item"],
					"ratio": row["ratio"],
				}
				for row in colour_recipes
				if _attribute_value(row["colour"]) == first_colour
			]
			selection["yarn_item"] = selection["yarns"][0]["yarn_item"]
		else:
			selection["colour_yarn_recipes"] = []
			selection["knitting_output_colours"] = []
			selection["fabric_routes"] = []
			selection["yarns"] = item_yarns or _normalize_yarns(selection)
			selection["yarn_item"] = selection["yarns"][0]["yarn_item"]
		selection["production_detail"] = current_cpd.get(cloth)
		route_map = _fabric_route_map(selection)
		needs_dyeing = any(
			final_colour and _attribute_value(route.get("knitting_output_colour")) != final_colour
			for (_final_dia, final_colour), route in route_map.items()
		)
		if needs_dyeing and not selection.get("dyeing_process"):
			frappe.throw(
				_(
					"Cloth {0} has routes whose Knitting Output Colour differs "
					"from the Finished Colour — select a Dyeing Process."
				).format(cloth)
			)
		needs_compacting = any(
			_attribute_value(route.get("knitting_output_dia")) != final_dia
			for (final_dia, _final_colour), route in route_map.items()
		)
		if needs_compacting and not selection.get("compacting_process"):
			frappe.throw(
				_(
					"Cloth {0} has routes whose Knitting Output Dia differs from "
					"the Finished Dia — select a Compacting/Dia-changing Process."
				).format(cloth)
			)
		cpd_name = _find_or_create_cpd(cloth, selection, tuples, rebuilding_lot=lot_doc.name)
		_ensure_lot_fabric_detail(lot_doc, cloth, cpd_name)
		payload[cloth] = tuples
		built.append({"cloth_item": cloth, "cpd": cpd_name})

	if not built:
		frappe.throw(_("No selected cloth matches the lot's cloth demand."))

	drop_unused_fabrics(lot_doc, by_cloth)
	lot_doc.cloth_excess_percentage = excess_percentage
	route_additions = _store_program_additions(lot_doc, excess_percentage)
	_update_cloth_program_quantities(lot_doc, payload, excess_percentage, route_additions)
	return {
		"cloths_built": len(built),
		"programs": built,
		"excess_percentage": excess_percentage,
		"manual_additional_weight": sum(route_additions.values()),
	}


def _set_program_inputs(lot_doc, excess_percentage=None, additions=None):
	"""Apply the Build Cloth Program popup's percentage and Add Weight totals in memory.

	``additions``: {totals: [{cloth_item, fabric_type, colour, additional_weight}], cells: [... dia]}.
	A bare totals list keeps the Lot's per-Dia cells of each colour whose total is unchanged."""
	if excess_percentage is not None:
		if flt(excess_percentage) < 0:
			frappe.throw(_("Cloth Excess Percentage cannot be negative."))
		lot_doc.cloth_excess_percentage = flt(excess_percentage)
	if additions is None:
		return
	additions = frappe.parse_json(additions) or []
	if isinstance(additions, dict):
		totals, cells = additions.get("totals") or [], additions.get("cells") or []
	else:
		totals, cells = additions, _unchanged_colour_cells(lot_doc, additions)
	lot_doc.cloth_program_additions = frappe.as_json(
		{"version": 1, "totals": totals, "cells": cells, "routes": []}
	)


def _unchanged_colour_cells(lot_doc, totals):
	"""Saved per-Dia cells of the colours whose Add Weight total ``totals`` leaves as saved."""
	stored = get_stored_program_additions(lot_doc)
	saved = {
		get_program_addition_key(row): flt(row.get("additional_weight")) for row in stored.get("totals") or []
	}
	incoming = {get_program_addition_key(row): flt(row.get("additional_weight")) for row in totals}
	return [
		row
		for row in stored.get("cells") or []
		if (key := get_program_addition_key(row)) in incoming and incoming[key] == saved.get(key)
	]


@frappe.whitelist()
def get_cloth_program_preview(lot, excess_percentage=None, additions=None):
	"""Build Cloth Program popup: the matrix Save would store. Writes nothing."""
	from essdee_yrp.print_helpers import get_cloth_program_matrix

	lot_doc = frappe.get_doc("SD YRP Lot", lot)
	lot_doc.check_permission("read")
	rows, fabric_types = get_program_preview_rows(lot_doc, excess_percentage, additions)
	return get_cloth_program_matrix(lot_doc, rows, fabric_types)


def get_program_preview_rows(lot_doc, excess_percentage=None, additions=None):
	"""Final-route rows {cloth_item, dia, colour, weight} Save would store, plus their fabric types.

	Applies the inputs to ``lot_doc`` in memory only."""
	_set_program_inputs(lot_doc, excess_percentage, additions)
	_store_program_additions(lot_doc, flt(lot_doc.cloth_excess_percentage))
	fabric_types = get_program_fabric_types(lot_doc)
	if not fabric_types:
		frappe.throw(_("This lot has no cloth demand. Run Calculate Order Items first."))
	rows = [
		frappe._dict(
			cloth_item=cloth,
			dia=dia,
			colour=colour,
			weight=sum(values["weight"] for values in types.values()),
		)
		for (cloth, dia, colour), types in fabric_types.items()
	]
	return rows, fabric_types


@frappe.whitelist()
def recalculate_cloth_program(lot, modified=None, additions=None, excess_percentage=None):
	"""Save the Lot's Cloth Program without creating or modifying cloth IPDs.

	``excess_percentage`` and ``additions`` (Add Weight totals) replace the saved ones."""
	attribute_db.get_value("SD YRP Lot", lot, "name", for_update=True)
	lot_doc = frappe.get_doc("SD YRP Lot", lot)
	lot_doc.check_permission("write")
	require_cloth_program_role()
	_guard_not_modified(lot_doc, modified)
	_set_program_inputs(lot_doc, excess_percentage, additions)
	if lot_doc.is_transferred or lot_doc.docstatus == 2:
		frappe.throw(_("Cannot recalculate a transferred or cancelled Lot."))
	demand = compute_cloth_demand(lot_doc.name, apply_allowance=False)
	if not demand:
		frappe.throw(_("This lot has no cloth demand. Run Calculate Order Items first."))
	linked = {r.cloth_item: r.production_detail for r in lot_doc.get("lot_fabric_details") or []}
	payload = {}
	for (cloth, dia, colour), kg in demand.items():
		if not linked.get(cloth):
			frappe.throw(
				_("Cloth {0} has no linked IPD. Use Setup in Build Cloth Program first.").format(cloth)
			)
		ipd = frappe.get_doc("YRP Item Production Detail", linked[cloth])
		if ipd.item != cloth or not ipd.is_cloth_item:
			frappe.throw(
				_("Cloth {0} requires its existing cloth IPD before recalculation.").format(cloth)
			)
		payload.setdefault(cloth, {})[(dia, colour)] = flt(kg)
	drop_unused_fabrics(lot_doc, payload)
	excess = flt(lot_doc.get("cloth_excess_percentage"))
	route_additions = _store_program_additions(lot_doc, excess)
	_update_cloth_program_quantities(lot_doc, payload, excess, route_additions)
	lot_doc.reload()
	errors = [
		r.cloth_item
		for r in lot_doc.lot_fabric_details
		if r.cloth_item in payload and r.plan_status != "Built"
	]
	if errors:
		frappe.throw(_("Cloth Program could not be recalculated for: {0}").format(", ".join(errors)))
	return {"cloths_recalculated": len(payload)}


UNUSED_FABRIC_LEDGERS = (
	("lot_fabric_step_ledger", "SD YRP Lot Fabric Step Ledger"),
	("lot_colour_programs", "SD YRP Lot Fabric Colour Program"),
)


def drop_unused_fabrics(lot_doc, demanded_cloths):
	"""Remove fabrics the garment IPD no longer uses, unless receipts are tracked on them."""
	tables = ("lot_fabric_programs", *(table for table, _doctype in UNUSED_FABRIC_LEDGERS))
	received = {
		row.cloth_item
		for table in tables
		for row in lot_doc.get(table) or []
		if flt(row.get("received_weight")) or flt(row.get("compacted_weight"))
	}
	unused = {
		row.cloth_item
		for row in lot_doc.get("lot_fabric_details") or []
		if row.cloth_item not in demanded_cloths and row.cloth_item not in received
	}
	if not unused:
		return
	# Ledgers are reloaded from the DB on save, so delete their rows there.
	for table, doctype in UNUSED_FABRIC_LEDGERS:
		for row in lot_doc.get(table) or []:
			if row.cloth_item in unused:
				frappe.delete_doc(doctype, row.name, ignore_permissions=True, force=True)
	for table in ("lot_fabric_details", *tables):
		lot_doc.set(table, [row for row in lot_doc.get(table) or [] if row.cloth_item not in unused])


def _store_program_additions(lot_doc, excess_percentage):
	"""Re-spread the Lot's Add Weight totals over its current Dias; return the route kg."""
	if resolved := resolve_program_additions(lot_doc, excess_percentage):
		lot_doc.cloth_program_additions = frappe.as_json(resolved)
	return _synced_program_route_additions(lot_doc.get("cloth_program_additions"))


def _update_cloth_program_quantities(lot_doc, payload, excess_percentage, route_additions):
	"""Shared quantity update; receipt tracking remains owned by GRNs."""
	excess_factor = 1 + excess_percentage / 100
	# Build is authoritative for the calculated knitting program. Drop old
	# unreceived rows and zero received rows so the plan pre-seed replaces their
	# quantity without ever losing receipt tracking.
	lot_doc.set(
		"lot_fabric_programs",
		[
			row
			for row in lot_doc.get("lot_fabric_programs") or []
			if row.cloth_item not in payload or flt(row.received_weight)
		],
	)
	for row in lot_doc.get("lot_fabric_programs") or []:
		if row.cloth_item in payload:
			row.weight = 0
	lot_doc.flags.force_fabric_plan_rebuild = True
	lot_doc.fabric_requirement_details = frappe.as_json(_requirement_payload(payload))
	lot_doc.save(ignore_permissions=True)
	fabric_types = get_program_fabric_types(lot_doc)
	for row in attribute_db.get_all(
		"SD YRP Lot Fabric Program",
		filters={"parent": lot_doc.name, "parenttype": "SD YRP Lot"},
		fields=[
			"name",
			"cloth_item",
			"dia",
			"colour",
			"reference_item_variant",
			"weight",
		],
	):
		if row.cloth_item in payload:
			route_key = _program_final_route(row)
			if (
				row.reference_item_variant
				and _attribute_value(row.dia) != _attribute_value(route_key[1])
				and not flt(row.weight)
			):
				continue
			# MRP rounds each fabric type (Main, accessory) of a route on its own.
			if route_fabric_types := fabric_types.get(route_key):
				weight = sum(values["weight"] for values in route_fabric_types.values())
			else:
				base_weight = _exact_program_base_weight(row, payload)
				weight = _round_program_weight(base_weight * excess_factor) + route_additions.get(
					route_key, 0
				)
			attribute_db.set_value(
				"SD YRP Lot Fabric Program",
				row.name,
				"weight",
				weight,
				update_modified=False,
			)


def _cloth_rows_from_ipd(ipd):
	"""The popup cloth list: exactly ONE row per cloth Item. Multiple cloth_detail
	labels mapping to the same cloth Item (live: CS-34606/34605 Half Sleeve
	Polo-1's 'Main Fabric' + 'Foam Fabric' -> one Tencel fabric; Casual Designer
	Vest - 4-1) are MERGED into one card ('label / label', first required_gsm
	kept) — kills sel_by_cloth's last-card-wins ambiguity. Rows without a cloth
	Item link are dropped; is_bom_item is deliberately ignored (include-all)."""
	by_item = {}
	rows = []
	for c in ipd.get("cloth_detail") or []:
		if not c.cloth:
			continue
		if c.cloth in by_item:
			by_item[c.cloth]["label"] += " / " + c.name1
			continue
		row = {
			"cloth_item": c.cloth,
			"label": c.name1,
			"required_gsm": flt(c.get("required_gsm")),
		}
		by_item[c.cloth] = row
		rows.append(row)
	return rows


def _default_yarn_for_cloth(cloth_item):
	"""The cloth's own existing CPD yarn, used ONLY as the popup's starting yarn
	(re-open convenience). Returns '' when the cloth has no CPD yet. The process /
	ratio / greige PREFILL is NOT taken from here — it is derived from the picked
	yarn via _yarn_profile (spec: reverse-query by yarn)."""
	yarns = _default_yarns_for_cloth(cloth_item)
	return yarns[0]["yarn_item"] if yarns else ""


def _default_yarns_for_cloth(cloth_item, cpd_name=None):
	"""The cloth's complete persisted yarn recipe for the popup.

	Existing pre-ratio CPDs still appear as one yarn at 100%, so users never
	see a blank recipe merely because the document predates the child table.
	"""
	name = cpd_name or attribute_db.get_value(
		"YRP Item Production Detail",
		{"item": cloth_item, "is_cloth_item": 1},
		"name",
		order_by="version desc, modified desc",
	)
	if not name:
		return []
	cpd = frappe.get_cached_doc("YRP Item Production Detail", name)
	rows = [
		{"yarn_item": row.yarn_item, "ratio": flt(row.ratio)}
		for row in (cpd.get("yarn_ratio_details") or [])
		if row.yarn_item
	]
	if rows:
		return rows
	return [{"yarn_item": cpd.yarn_item, "ratio": 100.0}] if cpd.yarn_item else []


def _profile_from_cpd(cpd):
	return {
		"knitting_process": cpd.get("knitting_process"),
		"dyeing_process": cpd.get("dyeing_process"),
		"compacting_process": cpd.get("compacting_process"),
		"cloth_per_kg_yarn": flt(cpd.get("cloth_per_kg_yarn")),
		"greige_colour": get_greige_colour(cpd),
		"knitting_output_colours": get_knitting_output_colour_map(cpd),
		"fabric_routes": [
			{
				"finished_colour": _attribute_value(row.finished_colour),
				"finished_dia": _attribute_value(row.finished_dia),
				"knitting_output_colour": _attribute_value(row.knitting_output_colour),
				"knitting_output_dia": _attribute_value(row.knitting_output_dia),
				"use_dyed_yarn": cint(row.get("use_dyed_yarn")),
			}
			for row in cpd.get("fabric_routes") or []
		],
	}


def _cloth_program_defaults():
	"""Configurable first-entry defaults shared by Desk and frontend popups."""
	defaults = {
		"knitting_process": "",
		"dyeing_process": "",
		"knitting_output_colour": "",
		"compacting_process": "",
		"cloth_per_kg_yarn": 1.0,
	}
	if not frappe.db.exists("DocType", "SD YRP IPD Settings"):
		return defaults

	from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import get_knitting_colour

	settings = frappe.get_single("SD YRP IPD Settings")
	defaults.update(
		{
			"knitting_process": settings.get("default_knitting_process") or "",
			"dyeing_process": settings.get("default_dyeing_process") or "",
			"knitting_output_colour": (get_knitting_colour(settings.get("default_knitting_output_colour"))),
			"compacting_process": settings.get("default_compacting_process") or "",
			"cloth_per_kg_yarn": (flt(settings.get("default_cloth_per_kg_yarn")) or 1.0),
		}
	)
	return defaults


def _yarn_profile(yarn_item):
	"""Reverse-query a cloth IPD containing the picked yarn.

	Search the ratio child table first so a secondary yarn in a blend resolves
	the same process profile as the primary yarn; fall back to the legacy
	``yarn_item`` field for pre-ratio documents.
	"""
	if not yarn_item:
		return {}
	parents = frappe.get_all(
		"SD YRP IPD Yarn Ratio",
		filters={"yarn_item": yarn_item, "parenttype": "YRP Item Production Detail"},
		pluck="parent",
	)
	name = None
	if parents:
		name = attribute_db.get_value(
			"YRP Item Production Detail",
			{"name": ["in", parents], "is_cloth_item": 1},
			"name",
			order_by="modified desc",
		)
	if not name:
		name = attribute_db.get_value(
			"YRP Item Production Detail",
			{"yarn_item": yarn_item, "is_cloth_item": 1},
			"name",
			order_by="modified desc",
		)
	if not name:
		return {}
	cpd = frappe.get_cached_doc("YRP Item Production Detail", name)
	return _profile_from_cpd(cpd)


@frappe.whitelist()
def get_cloth_program_context(lot):
	"""Popup context: the garment's cloth list + each cloth's default (own-CPD) yarn.
	Filtered to DEMANDED cloths only — never-mapped zero-demand cloth_detail rows
	(22 live IPDs, incl. 437765's 'Piping Fabric') would otherwise render
	all-required cards that block submission and are then silently discarded.
	Calling compute_cloth_demand here also surfaces the incomplete-IPD /
	unmapped-label errors at popup-OPEN in both UIs. The per-field profile
	prefill is fetched by the UI via get_yarn_profile once a yarn is known (on
	open and on every yarn change)."""
	lot_doc = frappe.get_doc("SD YRP Lot", lot)
	lot_doc.check_permission("read")
	if not lot_doc.production_detail:
		return {
			"cloths": [],
			"defaults": _cloth_program_defaults(),
			"excess_percentage": flt(lot_doc.cloth_excess_percentage),
		}
	ipd = frappe.get_cached_doc("YRP Item Production Detail", lot_doc.production_detail)
	cloths = _cloth_rows_from_ipd(ipd)
	demand = compute_cloth_demand(lot_doc.name, apply_allowance=False)
	route_additions = _synced_program_route_additions(lot_doc.get("cloth_program_additions"))
	demanded = {cloth for (cloth, _dia, _colour) in demand}
	demanded_colours = {}
	demanded_routes = {}
	for (cloth, dia, colour), weight in demand.items():
		demanded_routes.setdefault(cloth, []).append(
			{
				"dia": dia,
				"colour": colour,
				"weight": flt(weight),
				"additional_weight": route_additions.get((cloth, dia, colour or None), 0),
			}
		)
		if colour:
			demanded_colours.setdefault(cloth, [])
			if colour not in demanded_colours[cloth]:
				demanded_colours[cloth].append(colour)
	cloths = [c for c in cloths if c["cloth_item"] in demanded]
	lot_cpds = {
		row.cloth_item: row.production_detail
		for row in lot_doc.get("lot_fabric_details") or []
		if row.cloth_item and row.production_detail
	}
	for c in cloths:
		cpd_name = lot_cpds.get(c["cloth_item"]) or attribute_db.get_value(
			"YRP Item Production Detail",
			{"item": c["cloth_item"], "is_cloth_item": 1},
			"name",
			order_by="version desc, modified desc",
		)
		c["production_detail"] = cpd_name
		c["required_colours"] = demanded_colours.get(c["cloth_item"], [])
		c["required_routes"] = demanded_routes.get(c["cloth_item"], [])
		c["item_yarns"] = _item_yarns_for_cloth(c["cloth_item"])
		c["default_yarns"] = _default_yarns_for_cloth(c["cloth_item"], cpd_name)
		c["default_yarn"] = c["default_yarns"][0]["yarn_item"] if c["default_yarns"] else ""
		cpd = frappe.get_cached_doc("YRP Item Production Detail", cpd_name) if cpd_name else None
		c["profile"] = (
			_profile_from_cpd(cpd)
			if cpd
			else (_yarn_profile(c["item_yarns"][0]["yarn_item"]) if c["item_yarns"] else {})
		)
		c["colour_yarn_recipes"] = [
			{
				"colour": _attribute_value(row.colour),
				"yarn_item": row.yarn_item,
				"yarn_colour": _attribute_value(row.get("yarn_colour")),
				"ratio": flt(row.ratio),
			}
			for row in ((cpd.get("colour_yarn_recipes") or []) if cpd else [])
			if _attribute_value(row.colour) in c["required_colours"]
		]
		c["dyed_yarn_colours"] = [
			colour
			for colour in c["required_colours"]
			if (
				(
					rows := [
						row
						for row in c["profile"].get("fabric_routes", [])
						if _attribute_value(row["finished_colour"]) == colour
					]
				)
				and all(cint(row.get("use_dyed_yarn")) for row in rows)
			)
		]
	return {
		"cloths": cloths,
		"defaults": _cloth_program_defaults(),
		"excess_percentage": flt(lot_doc.cloth_excess_percentage),
	}


@frappe.whitelist()
def get_yarn_profile(yarn_item):
	"""Reverse-query the profile (processes / ratio / greige) for a picked yarn.
	Called by the Desk dialog + /web modal on yarn selection to prefill fields."""
	if not frappe.has_permission("YRP Item Production Detail", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return _yarn_profile(yarn_item)


from yrp.yrp.doctype.yrp_item.yrp_item import has_attribute_value

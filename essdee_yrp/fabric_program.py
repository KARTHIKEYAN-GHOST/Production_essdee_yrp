# Copyright (c) 2026, anas@essdee.fit and contributors
# For license information, please see license.txt

"""Lot Fabric Program: dia-wise program quantity + the production ledger.

Two child tables per Lot fabric (cloth):
  - Lot Fabric Program:        dia + weight -> what knitting must produce
                               (user-entered; received_weight = knitting GRNs)
  - Lot Fabric Colour Program: pure LEDGER, fully server-owned — rows appear as
                               GRNs land: received_weight = dyed kgs,
                               compacted_weight = compacted kgs (user decision
                               2026-07-04: no planned "dyeing split" entry).

Tracking columns are written only by essdee_yrp.fabric_tracking — client
payloads never touch them.

Spec: apps/essdee_yrp/docs/design/2026-07-04-lot-fabric-program-design.md
"""

import math

import frappe
from frappe import _
from frappe.utils import escape_html, flt
from yrp import attribute_links as attribute_db
from yrp.attribute_links import value as _attribute_value

from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import (
	get_colour_attribute,
	get_dia_attribute,
)
from essdee_yrp.fabric_requirement import compute_cloth_demand, get_fabric_type
from essdee_yrp.ipd_validations import get_ipd_attribute_values
from essdee_yrp.panel_wise_consumption import natural_key


def fetch_fabric_program_details(lot_doc):
	"""Onload payload for the FabricProgram Vue island: one entry per Lot fabric."""
	entries = []
	program_rows = lot_doc.get("lot_fabric_programs") or []
	requirement_rows = lot_doc.get("lot_fabric_requirements") or []
	ledger_rows = lot_doc.get("lot_fabric_step_ledger") or []
	fabric_types = get_program_fabric_types(lot_doc) if program_rows else {}
	additions = get_program_addition_totals(lot_doc)
	for fabric in lot_doc.get("lot_fabric_details") or []:
		if not fabric.production_detail:
			continue
		ipd = frappe.get_cached_doc("YRP Item Production Detail", fabric.production_detail)
		fabric_routes = get_fabric_routes(ipd)
		current_program = _current_program_payloads(
			ipd,
			[r for r in program_rows if r.cloth_item == fabric.cloth_item],
		)
		for payload in current_program:
			route = (fabric.cloth_item, payload["finished_dia"], payload["finished_colour"] or None)
			payload["fabric_split"] = split_program_weight(payload["weight"], fabric_types.get(route, {}))
		entries.append(
			{
				"cloth_item": fabric.cloth_item,
				"production_detail": fabric.production_detail,
				"dias": _ipd_dias(ipd),
				"colours": _ipd_target_colours(ipd),
				"greige_colour": get_greige_colour(ipd),
				"knitting_output_colours": get_knitting_output_colour_map(ipd),
				"fabric_routes": fabric_routes,
				"dyed_yarn_colours": sorted(
					{
						route["finished_colour"]
						for route in fabric_routes
						if route.get("use_dyed_yarn") and route.get("finished_colour")
					}
				),
				"plan_status": fabric.get("plan_status") or "",
				"plan_built_on": str(fabric.get("plan_built_on") or ""),
				"ipd_approved": (ipd.get("approval_status") == "Approved"),
				"final_options": _final_options(ipd),
				"requirement": [
					{
						"dia": _attribute_value(r.dia),
						"colour": _attribute_value(r.colour),
						"weight": flt(r.weight),
					}
					for r in requirement_rows
					if r.cloth_item == fabric.cloth_item
				],
				"steps": _ledger_steps(ipd, fabric.cloth_item, ledger_rows),
				"program": current_program,
				"additions": additions.get(fabric.cloth_item, {}),
			}
		)
	return entries


@frappe.whitelist()
def get_fabric_program_details(lot):
	"""Return the persisted Cloth Program for an open Lot form.

	The form still receives the same payload through ``onload`` for its first
	paint. This explicit reader lets the Cloth Program tab refresh from the
	database after a build, receipt, schema/layout refresh, or an onload payload
	omitted by a cached client.
	"""
	lot_doc = frappe.get_doc("SD YRP Lot", lot)
	lot_doc.check_permission("read")
	return fetch_fabric_program_details(lot_doc)


def _program_row_payload(ipd, row):
	"""Display/persistence payload for one exact knitting route.

	The child row stores the physical output Dia/Colour plus a stable final
	reference. Resolve both sides server-side so Desk and /web never have to
	guess that a physical 18 Dia AMEL row belongs to finished 22 Dia AMEL.
	"""
	reference = row.get("reference_item_variant")
	final_attrs = {}
	if reference:
		variant = frappe.get_cached_doc("Item", reference)
		final_attrs = {
			value.attribute: _attribute_value(value.attribute_value)
			for value in variant.get("attributes") or []
		}
	final_dia = final_attrs.get(get_dia_attribute()) or _attribute_value(row.dia)
	final_colour = final_attrs.get(get_colour_attribute()) or _attribute_value(row.get("colour"))
	route = next(
		(
			candidate
			for candidate in get_fabric_routes(ipd)
			if _attribute_value(candidate["finished_dia"]) == final_dia
			and _attribute_value(candidate["finished_colour"]) == final_colour
		),
		None,
	)
	return {
		"dia": _attribute_value(row.dia),
		"colour": _attribute_value(row.get("colour"))
		or (route and _attribute_value(route["knitting_output_colour"])),
		"reference_item_variant": reference,
		"finished_dia": final_dia,
		"finished_colour": final_colour,
		"knitting_output_dia": (route and _attribute_value(route["knitting_output_dia"]))
		or _attribute_value(row.dia),
		"knitting_output_colour": (route and _attribute_value(route["knitting_output_colour"]))
		or _attribute_value(row.get("colour")),
		"weight": flt(row.weight),
		"received_weight": flt(row.received_weight),
	}


def _current_program_payloads(ipd, rows):
	"""Return only rows belonging to the IPD's current finished routes.

	Received rows from older IPD revisions remain stored for traceability. They
	must not add obsolete Dias or Colours to the current Cloth Program matrix.
	"""
	options = _final_options(ipd)
	valid_dias = set(options.get("dias") or [])
	valid_colours = set(options.get("colours") or [])
	payloads = []
	for row in rows:
		payload = _program_row_payload(ipd, row)
		if valid_dias and payload["finished_dia"] not in valid_dias:
			continue
		if valid_colours and payload["finished_colour"] not in valid_colours:
			continue
		payloads.append(payload)
	return sorted(
		payloads, key=lambda payload: (natural_key(payload["finished_dia"]), payload["finished_colour"] or "")
	)


def get_program_fabric_types(lot_doc):
	"""MRP's expected kg per fabric type for each final program route.

	Returns {(cloth, dia, colour): {fabric type: {required_weight, weight, addition}}}.
	A Lot whose demand cannot be computed shows its program unsplit.
	"""
	from essdee_yrp.api.cloth_program import _round_program_weight, _synced_program_route_additions

	muted = frappe.flags.mute_messages
	frappe.flags.mute_messages = True
	try:
		demand = compute_cloth_demand(lot_doc.name, apply_allowance=False, by_fabric_type=True)
	except frappe.ValidationError, frappe.DoesNotExistError:
		return {}
	finally:
		frappe.flags.mute_messages = muted
	excess_factor = 1 + flt(lot_doc.get("cloth_excess_percentage")) / 100
	additions = _synced_program_route_additions(lot_doc.get("cloth_program_additions"), by_fabric_type=True)
	routes = {}
	for (cloth, dia, colour, fabric_type), kg in demand.items():
		route = (cloth, dia, colour or None)
		addition = additions.get((*route, fabric_type), 0)
		routes.setdefault(route, {})[fabric_type] = {
			"required_weight": flt(kg),
			"weight": _round_program_weight(flt(kg) * excess_factor) + addition,
			"addition": addition,
		}
	return routes


def get_stored_program_additions(lot_doc):
	"""The Lot's saved ``cloth_program_additions`` as a dict."""
	stored = lot_doc.get("cloth_program_additions") or {}
	return frappe.parse_json(stored) if isinstance(stored, str) else stored


def get_program_addition_key(row):
	"""(cloth, fabric type, colour) of one stored Add Weight row."""
	return (
		row.get("cloth_item"),
		row.get("fabric_type") or get_fabric_type(row.get("requirement_type"), row.get("accessory_name")),
		_attribute_value(row.get("colour")) or None,
	)


def _stored_addition_totals(lot_doc):
	"""The Lot's saved Add Weight totals as [((cloth, fabric type, colour), kg)]."""
	stored = get_stored_program_additions(lot_doc)
	return [
		(get_program_addition_key(row), flt(row.get("additional_weight")))
		for row in stored.get("totals") or []
	]


def get_program_addition_cells(lot_doc):
	"""Per-Dia Add Weight the user set, as {(cloth, fabric type, colour): {dia: kg}}.

	A colour listed here keeps these kg instead of spreading its total."""
	cells = {}
	for row in get_stored_program_additions(lot_doc).get("cells") or []:
		dias = cells.setdefault(get_program_addition_key(row), {})
		dia = _attribute_value(row.get("dia"))
		dias[dia] = dias.get(dia, 0) + flt(row.get("additional_weight"))
	return cells


def get_program_addition_totals(lot_doc):
	"""Saved Add Weight kg as {cloth: {fabric type: {colour: kg}}}."""
	result = {}
	for (cloth, fabric_type, colour), weight in _stored_addition_totals(lot_doc):
		colours = result.setdefault(cloth, {}).setdefault(fabric_type, {})
		colours[colour or ""] = colours.get(colour or "", 0) + weight
	return result


def allocate_added_weight(total_weight, eligible_rows):
	"""Spread whole kg over ``(key, base kg)`` rows by their share, like MRP.

	Largest remainders take the leftover kg (ties: heavier, then earlier row), so
	the parts add back to the entered total. A negative total takes kg off the same way.
	"""
	sign = -1 if total_weight < 0 else 1
	total_weight = abs(int(total_weight))
	base_total = sum(base for _key, base in eligible_rows)
	if not total_weight or base_total <= 0:
		return {}
	shares, allocated = [], {}
	for position, (key, base) in enumerate(eligible_rows):
		exact = total_weight * base / base_total
		allocated[key] = math.floor(exact)
		shares.append((exact - allocated[key], base, -position, key))
	remainder = total_weight - sum(allocated.values())
	for *_order, key in sorted(shares, reverse=True)[:remainder]:
		allocated[key] += 1
	return {key: sign * kg for key, kg in allocated.items()}


def resolve_program_additions(lot_doc, excess_percentage):
	"""Spread the Lot's Add Weight totals (cloth, fabric type, colour) over its Dias.

	A colour with per-Dia ``cells`` keeps those kg and its total becomes their sum.
	Returns the additions payload with fresh per-Dia ``routes``, or None when the
	Lot has no totals or cells, so routes synced without totals stay as they are.
	"""
	from essdee_yrp.api.cloth_program import _round_program_weight

	totals = _stored_addition_totals(lot_doc)
	cells = get_program_addition_cells(lot_doc)
	if not totals and not cells:
		return None
	demand = compute_cloth_demand(lot_doc.name, apply_allowance=False, by_fabric_type=True)
	excess_factor = 1 + flt(excess_percentage) / 100
	bases, eligible = {}, {}
	for (cloth, dia, colour, fabric_type), kg in sorted(demand.items(), key=lambda item: str(item[0][1])):
		key = (cloth, fabric_type, colour or None)
		base = _round_program_weight(flt(kg) * excess_factor)
		bases.setdefault(key, {})[_attribute_value(dia)] = base
		if base > 0:
			eligible.setdefault(key, []).append((dia, base))
	requested = {}
	for key, weight in totals:
		requested[key] = requested.get(key, 0) + weight
	resolved = {"version": 1, "totals": [], "cells": [], "routes": []}
	for key, dias in cells.items():
		_add_cell_routes(resolved, key, dias, bases.get(key) or {})
	for key, weight in requested.items():
		weight = int(math.copysign(_round_program_weight(abs(weight)), weight))
		# A cloth/colour the Lot no longer demands has nothing to add to or take from.
		if key not in cells and weight and key in bases and (weight < 0 or eligible.get(key)):
			_add_resolved_routes(resolved, key, weight, eligible.get(key) or [])
	return resolved


def _add_cell_routes(resolved, key, dias, bases):
	"""Keep the user's per-Dia kg for the Dias still in demand."""
	from essdee_yrp.api.cloth_program import _round_program_weight

	allocation = {
		dia: int(math.copysign(_round_program_weight(abs(kg)), kg))
		for dia, kg in dias.items()
		if dia in bases
	}
	_check_not_below_zero(key, None, allocation, bases)
	cloth, fabric_type, colour = key
	route = {"cloth_item": cloth, "fabric_type": fabric_type, "colour": colour}
	resolved["totals"].append({**route, "additional_weight": sum(allocation.values())})
	resolved["cells"].extend({**route, "dia": dia, "additional_weight": kg} for dia, kg in allocation.items())
	resolved["routes"].extend(
		{**route, "dia": dia, "additional_weight": kg} for dia, kg in allocation.items() if kg
	)


def _check_not_below_zero(key, weight, allocation, bases):
	"""``weight`` names the colour total in the error; None names each Dia's own kg."""
	cloth, fabric_type, colour = key
	for dia, kg in allocation.items():
		if bases.get(dia, 0) + kg < 0:
			frappe.throw(
				_("Add Weight {0} Kg for {1} {2} of {3} takes {4} below 0 Kg.").format(
					kg if weight is None else weight,
					colour or _("No Colour"),
					fabric_type,
					cloth,
					dia or _("every Dia"),
				)
			)


def _add_resolved_routes(resolved, key, weight, eligible_rows):
	cloth, fabric_type, colour = key
	route = {"cloth_item": cloth, "fabric_type": fabric_type, "colour": colour}
	allocation = allocate_added_weight(weight, eligible_rows) or {None: weight}
	_check_not_below_zero(key, weight, allocation, dict(eligible_rows))
	resolved["totals"].append({**route, "additional_weight": weight})
	resolved["routes"].extend(
		{**route, "dia": dia, "additional_weight": kg} for dia, kg in allocation.items() if kg
	)


def split_program_weight(weight, fabric_types):
	"""Split one saved route's kg into MRP's fabric-type rows, Main Fabric first.

	Accessory rows keep their expected kg; Main Fabric takes the rest, so manual
	program edits stay on it. A route below its accessory demand splits pro rata.
	"""
	main = get_fabric_type("cloth")
	ordered = sorted(fabric_types.items(), key=lambda item: (item[0] != main, item[0]))
	shares = [
		{"fabric_type": fabric_type, "weight": flt(values["weight"]), "addition": flt(values["addition"])}
		for fabric_type, values in ordered
	] or [{"fabric_type": main, "weight": 0, "addition": 0}]
	others = sum(share["weight"] for share in shares[1:])
	if others <= flt(weight):
		shares[0]["weight"] = flt(weight) - others
		return shares
	expected = others + shares[0]["weight"]
	for share in shares:
		share["weight"] = flt(flt(weight) * share["weight"] / expected, 3)
	return shares


def _final_options(ipd):
	"""Reachable finished-cloth choices for the Requirement grid — only what the
	chain can actually produce is offered (fast-entry rule)."""
	from essdee_yrp.fabric_chain import final_combos

	dias, colours = [], []
	for combo in final_combos(ipd):
		attrs = dict(combo)
		if attrs.get(get_dia_attribute()):
			dias.append(attrs[get_dia_attribute()])
		if attrs.get(get_colour_attribute()):
			colours.append(attrs[get_colour_attribute()])
	return {
		"dias": sorted(set(dias)),
		"colours": sorted(set(colours)),
	}


def _ledger_steps(ipd, cloth_item, ledger_rows):
	"""Ordered per-step ledger sections for the island: each step's Output rows
	(planned / received / balance) + the first step's Input (yarn/procurement)."""
	from essdee_yrp.fabric_chain import get_fabric_steps

	sections = []
	for step in get_fabric_steps(ipd):
		rows = [
			{
				"side": r.side or "Output",
				"dia": _attribute_value(r.dia),
				"colour": _attribute_value(r.colour),
				"planned_weight": flt(r.planned_weight),
				"received_weight": flt(r.received_weight),
			}
			for r in ledger_rows
			if r.cloth_item == cloth_item
			and r.process_name == step["process_name"]
			and (flt(r.planned_weight) or flt(r.received_weight))
		]
		sections.append(
			{
				"process_name": step["process_name"],
				"shape": step["shape"],
				"rows": rows,
			}
		)
	return sections


def _ipd_dias(ipd):
	dias = [_attribute_value(r.dia) for r in ipd.get("knitting_dia_details") or [] if _attribute_value(r.dia)]
	if not dias:
		dias = get_ipd_attribute_values(ipd, get_dia_attribute())
	return list(dict.fromkeys(dias))


def _ipd_target_colours(ipd):
	colours = [
		_attribute_value(r.to_colour)
		for r in ipd.get("dyeing_colour_details") or []
		if _attribute_value(r.to_colour)
	]
	if not colours:
		colours = get_ipd_attribute_values(ipd, get_colour_attribute())
	return list(dict.fromkeys(colours))


def get_greige_colour(ipd):
	"""The knitted (undyed) colour. Generic-aware: the distinct Colour value(s)
	flowing INTO the first Colour-swap (dyeing) step — a single value is the greige,
	several are ambiguous (None -> user picks in the popup). Works for BOTH generic
	fabric_processes IPDs and legacy tab IPDs (the adapter feeds get_fabric_steps /
	values_entering the same rows). No dyeing step -> None."""
	colours = _greige_colour_options(ipd)
	if len(colours) == 1:
		return colours[0]
	return None


def _first_colour_change_rows(ipd):
	"""Return ``(has_colour_change, rows)`` for the first Colour-changing step.

	Each row is ``{from_colour, to_colour, dia}``.  It is read from the generic
	Fabric Process mappings, so manually-authored F16 cloth IPDs and CPDs created
	by Build Cloth Program use the same source of truth.
	"""
	from essdee_yrp.fabric_ipd import get_fabric_process_rows

	for process_row in get_fabric_process_rows(ipd):
		grouped = {}
		for mapping in process_row.get("value_mappings") or []:
			grouped.setdefault(mapping.get("mapping_index"), []).append(mapping)
		has_colour_change = any(
			mapping.get("role") == "Change" and mapping.get("attribute") == get_colour_attribute()
			for mappings in grouped.values()
			for mapping in mappings
		)
		if not has_colour_change:
			continue

		rows = []
		for mappings in grouped.values():
			change = next(
				(
					mapping
					for mapping in mappings
					if mapping.get("role") == "Change" and mapping.get("attribute") == get_colour_attribute()
				),
				None,
			)
			if not change:
				continue
			dia = next(
				(
					mapping.get("from_value")
					for mapping in mappings
					if mapping.get("role") == "Pin"
					and mapping.get("attribute") == get_dia_attribute()
					and mapping.get("from_value")
				),
				None,
			)
			rows.append(
				{
					"from_colour": change.get("from_value"),
					"to_colour": change.get("to_value"),
					"dia": dia,
				}
			)
		return True, rows
	return False, []


def get_knitting_output_colour_map(ipd):
	"""``{finished_colour: knitting_output_colour}`` where unambiguous.

	The first Colour-changing process owns this relationship: its ``from`` value
	is what Knitting returns and its ``to`` value is the finished/required colour.
	When no Colour-changing process exists, a cloth is already knitted in its
	finished colour.
	"""
	exact_routes = get_fabric_routes(ipd)
	if exact_routes:
		sources = {}
		for route in exact_routes:
			sources.setdefault(_attribute_value(route["finished_colour"]), set()).add(
				_attribute_value(route["knitting_output_colour"])
			)
		return {colour: next(iter(values)) for colour, values in sources.items() if len(values) == 1}

	has_colour_change, rows = _first_colour_change_rows(ipd)
	sources = {}
	for row in rows:
		if _attribute_value(row["from_colour"]) and _attribute_value(row["to_colour"]):
			sources.setdefault(_attribute_value(row["to_colour"]), set()).add(
				_attribute_value(row["from_colour"])
			)
	result = {
		to_colour: next(iter(from_colours))
		for to_colour, from_colours in sources.items()
		if len(from_colours) == 1
	}
	# A recipe colour with no Colour-change route is already final when it
	# leaves knitting.  This also covers an all-direct CPD with no dyeing
	# process.  Auto-built mixed CPDs persist explicit AMEL -> AMEL / GMEL ->
	# GMEL rows, but the fallback keeps manually-authored profiles concise.
	recipe_colours = {
		_attribute_value(row.colour)
		for row in ipd.get("colour_yarn_recipes") or []
		if row.cloth_item == ipd.item and _attribute_value(row.colour)
	}
	mapped_targets = {
		_attribute_value(row["to_colour"]) for row in rows if _attribute_value(row["to_colour"])
	}
	for colour in recipe_colours - mapped_targets:
		result[colour] = colour
	if result or has_colour_change:
		return result
	return {
		_attribute_value(row.colour): _attribute_value(row.colour)
		for row in ipd.get("colour_yarn_recipes") or []
		if row.cloth_item == ipd.item and _attribute_value(row.colour)
	}


def get_knitting_output_colour(ipd, finished_colour, dia=None):
	"""Resolve the colour physically received from Knitting for one route."""
	if dia:
		route = next(
			(
				row
				for row in get_fabric_routes(ipd)
				if _attribute_value(row["finished_colour"]) == finished_colour
				and _attribute_value(row["finished_dia"]) == dia
			),
			None,
		)
		if route:
			return _attribute_value(route["knitting_output_colour"])
	has_colour_change, rows = _first_colour_change_rows(ipd)
	target_rows = [row for row in rows if _attribute_value(row["to_colour"]) == finished_colour]
	if dia:
		exact = [row for row in target_rows if _attribute_value(row["dia"]) == dia]
		wildcard = [row for row in target_rows if not _attribute_value(row["dia"])]
		target_rows = exact or wildcard
	sources = {
		_attribute_value(row["from_colour"]) for row in target_rows if _attribute_value(row["from_colour"])
	}
	if len(sources) == 1:
		return next(iter(sources))
	recipe_colours = {
		_attribute_value(row.colour)
		for row in ipd.get("colour_yarn_recipes") or []
		if row.cloth_item == ipd.item and _attribute_value(row.colour)
	}
	if not target_rows and finished_colour in recipe_colours:
		return finished_colour
	if not has_colour_change:
		return finished_colour
	# Backward compatibility for old one-greige profiles whose first swap can be
	# represented only as one global incoming colour.
	return get_greige_colour(ipd) if len(sources) == 0 else None


def get_knitting_output_dia(ipd, finished_colour, finished_dia):
	"""Physical Dia received from knitting for one exact finished route."""
	route = next(
		(
			row
			for row in get_fabric_routes(ipd)
			if _attribute_value(row["finished_colour"]) == finished_colour
			and _attribute_value(row["finished_dia"]) == finished_dia
		),
		None,
	)
	return _attribute_value(route["knitting_output_dia"]) if route else finished_dia


def get_fabric_routes(ipd):
	"""Serialisable exact route rows stored on a cloth IPD."""
	return [
		{
			"finished_colour": _attribute_value(row.finished_colour),
			"finished_dia": _attribute_value(row.finished_dia),
			"knitting_output_colour": _attribute_value(row.knitting_output_colour),
			"knitting_output_dia": _attribute_value(row.knitting_output_dia),
			"use_dyed_yarn": bool(row.get("use_dyed_yarn")),
		}
		for row in ipd.get("fabric_routes") or []
		if _attribute_value(row.finished_colour)
		and _attribute_value(row.finished_dia)
		and _attribute_value(row.knitting_output_colour)
		and _attribute_value(row.knitting_output_dia)
	]


def _greige_colour_options(ipd):
	"""Distinct greige (pre-dye) Colour values the chain can knit — the colours
	entering the first Colour-swap step. Empty when the IPD has no dyeing step."""
	from essdee_yrp.fabric_chain import get_fabric_steps
	from essdee_yrp.fabric_ipd import values_entering

	dye_pos = _first_colour_swap_position(get_fabric_steps(ipd))
	if dye_pos is None:
		return []
	# dye_pos is a filtered-step index (identity steps excluded); values_entering
	# slices the FULL row list [:dye_pos]. Safe because every step before the first
	# Colour swap is a Colour no-op in the walk (identity/knitting/dia-swap all pass
	# Colour through unchanged), so the short slice yields the same seed set.
	return list(dict.fromkeys(values_entering(ipd, dye_pos, get_colour_attribute())))


def _first_colour_swap_position(steps):
	for step in steps:
		if step["shape"] in ("swap", "multi_swap"):
			attrs = step["attribute"]
			attrs = attrs if isinstance(attrs, (list, tuple)) else [attrs]
			if get_colour_attribute() in attrs:
				return step["position"]
	return None


def validate_unique_fabric_cloths(lot_doc):
	"""Program rows are keyed by cloth_item, so one fabric row per cloth. A cloth
	with received kgs on record cannot be removed — that would orphan tracking."""
	seen = set()
	for fabric in lot_doc.get("lot_fabric_details") or []:
		if fabric.cloth_item in seen:
			frappe.throw(
				_("Cloth {0} appears twice in Fabric Details — one row per cloth.").format(fabric.cloth_item)
			)
		seen.add(fabric.cloth_item)

	if lot_doc.is_new():
		return
	tracked = attribute_db.get_all(
		"SD YRP Lot Fabric Program",
		filters={"parent": lot_doc.name, "parenttype": "SD YRP Lot", "received_weight": ["!=", 0]},
		pluck="cloth_item",
	)
	tracked += attribute_db.get_all(
		"SD YRP Lot Fabric Colour Program",
		filters={"parent": lot_doc.name, "parenttype": "SD YRP Lot"},
		or_filters={"received_weight": ["!=", 0], "compacted_weight": ["!=", 0]},
		pluck="cloth_item",
	)
	removed = set(tracked) - seen
	if removed:
		frappe.throw(
			_("Cannot remove fabric {0} — fabric receipts are already tracked against it.").format(
				", ".join(sorted(removed))
			)
		)


def save_fabric_program_details(lot_doc):
	"""before_validate: rebuild the PROGRAM table from the Vue island's transient
	JSON (`fabric_program_details`), carrying received_weight forward. The colour
	ledger (`lot_colour_programs`) is never client-writable — GRN tracking owns it.

	Rows the user removed but that already have received kgs are re-added with
	weight 0 — tracking data is never silently dropped."""
	raw = lot_doc.get("fabric_program_details")
	if not raw:
		return
	data = frappe.parse_json(raw) if isinstance(raw, str) else raw

	fabric_cloths = {f.cloth_item for f in lot_doc.get("lot_fabric_details") or []}
	# received_weight carry-forward reads the DB, NOT the incoming doc: the GRN
	# hook writes rows at the DB level without bumping Lot.modified, so a form
	# that was open across a receipt would otherwise save stale (or missing) rows.
	# The per-lot lock serializes this rebuild against a GRN submit in flight.
	if not lot_doc.is_new():
		attribute_db.get_value("SD YRP Lot", lot_doc.name, "name", for_update=True)
	prev_program = _db_received(lot_doc.name, "SD YRP Lot Fabric Program")

	attr_cache = {}
	program_rows = []
	seen_program = set()

	for entry in data or []:
		cloth = entry.get("cloth_item")
		if cloth not in fabric_cloths:
			# Fabric row removed after the island loaded — its program dies with it
			# (received-bearing resurrection below is likewise gated on fabric_cloths).
			continue

		for row in entry.get("program") or []:
			dia = _attribute_value(row.get("dia"))
			colour = _attribute_value(row.get("colour")) or None
			reference_item_variant = row.get("reference_item_variant") or None
			weight = flt(row.get("weight"))
			if not dia:
				continue
			if weight < 0:
				frappe.throw(_("Fabric program: negative weight for {0} / {1}.").format(cloth, dia))
			_validate_attribute_value(attr_cache, dia, get_dia_attribute())
			if not reference_item_variant and colour:
				from yrp.yrp.doctype.yrp_item.yrp_item import get_or_create_variant

				reference_item_variant = get_or_create_variant(
					cloth,
					{get_dia_attribute(): dia, get_colour_attribute(): colour},
				)
			key = (cloth, dia, reference_item_variant or "")
			if key in seen_program:
				frappe.throw(_("Fabric program: duplicate dia {0} for {1}.").format(dia, cloth))
			seen_program.add(key)
			received = prev_program.get(key, 0)
			if weight <= 0 and not received:
				continue
			program_rows.append(
				{
					"cloth_item": cloth,
					"dia": dia,
					"colour": colour,
					"reference_item_variant": reference_item_variant,
					"weight": weight,
					"received_weight": received,
				}
			)

	# Tracking survives row removal: resurrect received-bearing rows at weight 0.
	for (cloth, dia, reference_item_variant), received in prev_program.items():
		if received and (cloth, dia, reference_item_variant) not in seen_program and cloth in fabric_cloths:
			colour = None
			if reference_item_variant:
				ref = frappe.get_cached_doc("Item", reference_item_variant)
				colour = next(
					(
						_attribute_value(a.attribute_value)
						for a in ref.get("attributes") or []
						if a.attribute == get_colour_attribute()
					),
					None,
				)
			program_rows.append(
				{
					"cloth_item": cloth,
					"dia": dia,
					"colour": colour,
					"reference_item_variant": reference_item_variant or None,
					"weight": 0,
					"received_weight": received,
				}
			)

	lot_doc.set("lot_fabric_programs", program_rows)
	_drop_orphan_ledger_rows(lot_doc, fabric_cloths)
	_warn_program_below_ordered(lot_doc)


def save_fabric_requirement_details(lot_doc):
	"""before_validate: rebuild `lot_fabric_requirements` from the island's
	transient JSON (`fabric_requirement_details`). Unreachable combos hard-block
	(data error, not a balance). The plan rebuilds in the same save."""
	raw = lot_doc.get("fabric_requirement_details")
	if raw is None or raw == "":
		return
	data = frappe.parse_json(raw) if isinstance(raw, str) else raw

	from essdee_yrp.fabric_chain import final_combos

	fabric_by_cloth = {
		f.cloth_item: f for f in lot_doc.get("lot_fabric_details") or [] if f.production_detail
	}
	attr_cache = {}
	rows, seen, unreachable = [], set(), []

	for entry in data or []:
		cloth = entry.get("cloth_item")
		fabric = fabric_by_cloth.get(cloth)
		if not fabric:
			continue
		ipd = frappe.get_cached_doc("YRP Item Production Detail", fabric.production_detail)
		reachable = final_combos(ipd)
		for row in entry.get("requirement") or []:
			dia = _attribute_value(row.get("dia"))
			colour = _attribute_value(row.get("colour")) or None
			weight = flt(row.get("weight"))
			if not dia or weight <= 0:
				continue
			if weight < 0:
				frappe.throw(_("Requirement: negative weight for {0} / {1}.").format(cloth, dia))
			_validate_attribute_value(attr_cache, dia, get_dia_attribute())
			if colour:
				_validate_attribute_value(attr_cache, colour, get_colour_attribute())
			key = (cloth, dia, colour or "")
			if key in seen:
				frappe.throw(
					_("Requirement: duplicate row {0} / {1} / {2}.").format(cloth, dia, colour or "")
				)
			seen.add(key)
			attrs = {get_dia_attribute(): dia}
			if colour:
				attrs[get_colour_attribute()] = colour
			if reachable and frozenset(attrs.items()) not in reachable:
				unreachable.append(f"{escape_html(cloth)}: {escape_html(colour or '')} / {escape_html(dia)}")
				continue
			rows.append(
				{
					"cloth_item": cloth,
					"dia": dia,
					"colour": colour,
					"weight": weight,
				}
			)

	if unreachable:
		frappe.throw(
			_("No chain path produces:")
			+ "<br>"
			+ "<br>".join(unreachable[:8])
			+ "<br>"
			+ _("Add mapping rows on the cloth IPD or correct the requirement."),
		)

	existing = [
		{
			"cloth_item": r.cloth_item,
			"dia": _attribute_value(r.dia),
			"colour": _attribute_value(r.colour) or None,
			"weight": flt(r.weight),
		}
		for r in lot_doc.get("lot_fabric_requirements") or []
	]
	lot_doc.set("lot_fabric_requirements", rows)
	# rebuild only when the requirement actually changed (or a plan is missing/
	# stale) — an unrelated Lot save must never re-run or re-warn the solver
	changed = sorted(existing, key=str) != sorted([{**r, "weight": flt(r["weight"])} for r in rows], key=str)
	needs_build = any(
		(f.get("plan_status") or "") in ("", "Stale", "Pending Approval")
		for f in lot_doc.get("lot_fabric_details") or []
	) and bool(rows)
	lot_doc.flags.rebuild_fabric_plans = (
		changed or needs_build or lot_doc.flags.get("force_fabric_plan_rebuild")
	)


def rebuild_plans_after_save(lot_doc):
	"""on_update companion for save_fabric_requirement_details: fabric rows now
	have names, ledger writes can attach. Cloth IPDs need no approval to plan."""
	if not lot_doc.flags.get("rebuild_fabric_plans"):
		return
	from essdee_yrp.fabric_plan import build_fabric_plan

	for fabric in lot_doc.get("lot_fabric_details") or []:
		if fabric.production_detail:
			# never hard-block the Lot save on solver trouble — reachability was
			# already gated at requirement entry; residual failures surface as
			# plan_status Error on the fabric row
			build_fabric_plan(lot_doc, fabric, raise_on_unreachable=False)

	# the plan/pre-seed wrote rows at the DB level — refresh the in-memory doc so
	# the save RESPONSE carries them (else the open form's next save deletes them)
	refresh_server_owned_tables(lot_doc)
	program_rows = attribute_db.get_all(
		"SD YRP Lot Fabric Program",
		filters={"parent": lot_doc.name, "parenttype": "SD YRP Lot"},
		fields=["*"],
		order_by="idx asc, creation asc",
	)
	lot_doc.set("lot_fabric_programs", [])
	for r in program_rows:
		row = lot_doc.append("lot_fabric_programs", {})
		row.update(r)


SERVER_OWNED_TABLES = (
	("lot_fabric_step_ledger", "SD YRP Lot Fabric Step Ledger"),
	("lot_fabric_conversions", "SD YRP Lot Fabric Conversion"),
	("lot_colour_programs", "SD YRP Lot Fabric Colour Program"),  # legacy, frozen
)


def refresh_server_owned_tables(lot_doc):
	"""Reload the server-owned child tables from the DB (before_validate).

	Frappe's child-table sync DELETES rows missing from the incoming doc — and
	GRN tracking / the plan builder insert ledger rows at the DB level without
	bumping Lot.modified, so a form opened before a receipt would silently
	revert them on save. The client can never write these tables, so the DB is
	always the truth."""
	if lot_doc.is_new():
		return
	# Serialize a normal Lot save with GRN/Inspection conversion rebuilds before
	# reading DB-owned children. Without this parent lock, a save could read the
	# old snapshot, wait while a rebuild commits, then child-sync the old rows
	# back over the new projection.
	if not lot_doc.flags.get("essdee_server_owned_tables_locked"):
		frappe.db.sql(
			"SELECT name FROM `tabSD YRP Lot` WHERE name = %s FOR UPDATE",
			(lot_doc.name,),
		)
		lot_doc.flags.essdee_server_owned_tables_locked = True
	for parentfield, doctype in SERVER_OWNED_TABLES:
		rows = frappe.db.get_values(
			doctype,
			filters={"parent": lot_doc.name, "parenttype": "SD YRP Lot"},
			fieldname="*",
			as_dict=True,
			order_by="idx asc, creation asc",
			for_update=True,
		)
		lot_doc.set(parentfield, [])
		for r in rows:
			row = lot_doc.append(parentfield, {})
			row.update(r)


def _drop_orphan_ledger_rows(lot_doc, fabric_cloths):
	"""Ledger rows of a removed cloth with NO receipts are dead — delete them.
	(Receipt-bearing rows can't get here: validate_unique_fabric_cloths throws.)"""
	if lot_doc.is_new():
		return
	orphans = [
		r
		for r in lot_doc.get("lot_colour_programs") or []
		if r.cloth_item not in fabric_cloths
		and not flt(r.received_weight)
		and not flt(r.get("compacted_weight"))
	]
	for row in orphans:
		frappe.delete_doc("SD YRP Lot Fabric Colour Program", row.name, ignore_permissions=True, force=True)
	if orphans:
		lot_doc.set(
			"lot_colour_programs",
			[r for r in lot_doc.get("lot_colour_programs") or [] if r.cloth_item in fabric_cloths],
		)


def _db_received(lot_name, child_doctype):
	"""Stored received_weight keyed by (cloth, dia[, colour]) — fresh from the DB."""
	if not lot_name or not frappe.db.exists("SD YRP Lot", lot_name):
		return {}
	fields = ["cloth_item", "dia", "received_weight"]
	if child_doctype == "SD YRP Lot Fabric Colour Program":
		fields.insert(2, "colour")
	else:
		fields.insert(2, "reference_item_variant")
	result = {}
	for r in frappe.get_all(
		child_doctype,
		filters={"parent": lot_name, "parenttype": "SD YRP Lot"},
		fields=fields,
	):
		key = (
			(r.cloth_item, _attribute_value(r.dia), r.get("reference_item_variant") or "")
			if child_doctype == "SD YRP Lot Fabric Program"
			else (r.cloth_item, _attribute_value(r.dia), _attribute_value(r.colour))
		)
		result[key] = flt(r.received_weight)
	return result


def _validate_attribute_value(cache, value, attribute):
	from yrp.yrp.doctype.yrp_item.yrp_item import has_attribute_value

	key = (attribute, value)
	if key not in cache:
		cache[key] = has_attribute_value(attribute, value)
	if not cache[key]:
		frappe.throw(_("{0} is not a value of the {1} attribute.").format(value, attribute))


def _warn_program_below_ordered(lot_doc):
	"""Non-blocking: shrinking the program below what knitting WOs already ordered
	strands the over-order — surface it, don't block."""
	if lot_doc.is_new():
		return
	from essdee_yrp.fabric_tracking import get_produced_by_reference

	ipd_by_cloth = {
		f.cloth_item: f.production_detail
		for f in lot_doc.get("lot_fabric_details") or []
		if f.production_detail
	}
	warnings = []
	for cloth, ipd_name in ipd_by_cloth.items():
		ipd = frappe.get_cached_doc("YRP Item Production Detail", ipd_name)
		if not ipd.get("knitting_process"):
			continue
		ordered = get_produced_by_reference(lot_doc.name, ipd.knitting_process, cloth)
		if not ordered:
			continue
		for row in lot_doc.get("lot_fabric_programs") or []:
			if row.cloth_item != cloth:
				continue
			already = flt(ordered.get(row.get("reference_item_variant") or ""))
			if already and flt(row.weight) < already - 0.001:
				warnings.append(
					_("{0} · {1}: program {2} kg is below the {3} kg already on knitting Work Orders").format(
						escape_html(cloth), escape_html(_attribute_value(row.dia)), flt(row.weight), already
					)
				)
	if warnings:
		frappe.msgprint(
			"<br>".join(warnings),
			title=_("Program below ordered quantity"),
			indicator="orange",
		)

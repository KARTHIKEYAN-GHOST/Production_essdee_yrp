# Copyright (c) 2026, anas@essdee.fit and contributors
# For license information, please see license.txt

"""GRN-driven received tracking for the Lot fabric chain + the balance queries
the fabric WO popup uses.

Every chain step's receipts land on `Lot Fabric Step Ledger` Output rows keyed
(process, dia, colour) — plan (planned_weight, solver-owned) and actuals
(received_weight, owned here) live side by side. The knitting/conversion step
ADDITIONALLY updates `Lot Fabric Program.received_weight` per dia: the program
stays the WO driver and the knitting popup's balance source.
(`Lot Fabric Colour Program` is legacy — frozen, no longer written.)

Rework GRNs are skipped — a rework re-receives kgs that were already counted.

Balance semantics:
  - production against the program/plan -> WO RECEIVABLES (outputs)
  - consumption of available cloth      -> WO DELIVERABLES (inputs, is_calculated=1)
"""

import frappe
from frappe.utils import flt
from yrp import attribute_links as attribute_db
from yrp.attribute_links import value as _attribute_value

from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import (
	get_colour_attribute,
	get_dia_attribute,
)
from essdee_yrp.fabric_reference import (
	get_reference_allocations,
	scale_reference_allocations,
)


def on_grn_submit(doc, method=None):
	_apply_grn(doc, 1)


def on_grn_cancel(doc, method=None):
	_apply_grn(doc, -1)


def _apply_grn(grn, sign):
	if grn.get("against") != "YRP Work Order" or not grn.get("against_id"):
		return
	if grn.get("is_return") or grn.get("is_rework"):
		return
	wo = frappe.get_cached_doc("YRP Work Order", grn.against_id)
	if not wo.get("lot"):
		return
	# Serialize per lot: two GRNs of the same lot submitting concurrently would
	# otherwise race the read-modify-write below (lost kgs / duplicate key rows).
	attribute_db.get_value("SD YRP Lot", wo.lot, "name", for_update=True)
	lot = frappe.get_doc("SD YRP Lot", wo.lot)
	from essdee_yrp.fabric_chain import get_fabric_step

	for fabric in lot.get("lot_fabric_details") or []:
		if not fabric.production_detail:
			continue
		ipd = frappe.get_cached_doc("YRP Item Production Detail", fabric.production_detail)
		step = get_fabric_step(ipd, wo.process_name)
		if not step:
			continue
		# every chain step's receipts land on the step ledger (dia + colour)
		deltas = _grn_deltas_for_cloth(grn, fabric.cloth_item, with_colour=True, with_reference=True)
		if not deltas:
			continue
		_bump_ledger_rows(lot, fabric.cloth_item, step["process_name"], deltas, sign)
		if step["shape"] == "conversion":
			# the knitting program keeps its own dia-level received figure —
			# it is the WO driver and the knitting popup's balance source
			per_dia = {}
			for key, kg in deltas.items():
				per_dia[(key[0], key[2] if len(key) > 2 else "")] = (
					per_dia.get((key[0], key[2] if len(key) > 2 else ""), 0) + kg
				)
			_bump_program_rows(
				lot,
				"lot_fabric_programs",
				"SD YRP Lot Fabric Program",
				fabric.cloth_item,
				per_dia,
				sign,
				"received_weight",
			)


def _bump_ledger_rows(lot, cloth_item, process_name, deltas, sign):
	"""Add sign×kg to the step ledger's Output received_weight per (dia, colour);
	missing rows are created at planned 0 so no receipt is silently dropped."""
	rows = {}
	for r in lot.get("lot_fabric_step_ledger") or []:
		if r.cloth_item != cloth_item or r.process_name != process_name:
			continue
		if (r.side or "Output") != "Output":
			continue
		rows[
			(
				_attribute_value(r.dia) or "",
				_attribute_value(r.colour) or "",
				r.get("reference_item_variant") or "",
			)
		] = r

	inserted = 0
	for key, kg in deltas.items():
		dia = key[0] or ""
		colour = (key[1] if len(key) > 1 else "") or ""
		reference_item_variant = (key[2] if len(key) > 2 else "") or ""
		row = rows.get((dia, colour, reference_item_variant))
		if row:
			frappe.db.sql(
				"UPDATE `tabSD YRP Lot Fabric Step Ledger` "
				"SET received_weight = ROUND(IFNULL(received_weight, 0) + %s, 3) WHERE name = %s",
				(sign * kg, row.name),
			)
		else:
			new_row = frappe.new_doc("SD YRP Lot Fabric Step Ledger")
			new_row.parenttype = "SD YRP Lot"
			new_row.parent = lot.name
			new_row.parentfield = "lot_fabric_step_ledger"
			new_row.idx = len(lot.get("lot_fabric_step_ledger") or []) + 1 + inserted
			new_row.cloth_item = cloth_item
			new_row.process_name = process_name
			new_row.side = "Output"
			new_row.dia = dia or None
			new_row.colour = colour or None
			new_row.reference_item_variant = reference_item_variant or None
			new_row.planned_weight = 0
			new_row.received_weight = flt(sign * kg, 3)
			new_row.save(ignore_permissions=True)
			inserted += 1


def get_step_received(lot, cloth_item, process_name, reference_item_variant=None):
	"""{(dia, colour): kg} received on a step's ledger Output rows — the popup's
	'previous stage produced' figure.

	When an exact finished-route reference is supplied, only that route is
	counted. This prevents two final routes that temporarily share the same
	physical Dia/Colour from borrowing each other's receipts.
	"""
	filters = {
		"parent": lot,
		"parenttype": "SD YRP Lot",
		"cloth_item": cloth_item,
		"process_name": process_name,
		"side": "Output",
	}
	if reference_item_variant is not None:
		filters["reference_item_variant"] = reference_item_variant or ""
	result = {}
	for r in attribute_db.get_all(
		"SD YRP Lot Fabric Step Ledger",
		filters=filters,
		fields=["dia", "colour", "received_weight"],
	):
		key = (_attribute_value(r.dia) or "", _attribute_value(r.colour) or "")
		result[key] = result.get(key, 0) + flt(r.received_weight)
	return result


def get_step_planned(lot, cloth_item, process_name, reference_item_variant=None):
	"""{(dia, colour): kg} planned on a step's ledger Output rows."""
	filters = {
		"parent": lot,
		"parenttype": "SD YRP Lot",
		"cloth_item": cloth_item,
		"process_name": process_name,
		"side": "Output",
	}
	if reference_item_variant is not None:
		filters["reference_item_variant"] = reference_item_variant or ""
	result = {}
	for r in attribute_db.get_all(
		"SD YRP Lot Fabric Step Ledger",
		filters=filters,
		fields=["dia", "colour", "planned_weight"],
	):
		key = (_attribute_value(r.dia) or "", _attribute_value(r.colour) or "")
		result[key] = result.get(key, 0) + flt(r.planned_weight)
	return result


def _grn_deltas_for_cloth(grn, cloth_item, with_colour, with_reference=False):
	"""{(dia,) | (dia, colour): kg} summed over the GRN's rows of this cloth's variants."""
	variant_names = list({r.item_variant for r in grn.get("items") or [] if r.item_variant})
	if not variant_names:
		return {}
	attrs = _variant_attribute_map(variant_names, cloth_item)
	reference_allocations = {}
	if with_reference and frappe.db.has_column("YRP Work Order Receivables", "fabric_reference_variant"):
		ref_names = [
			row.ref_docname
			for row in grn.get("items") or []
			if row.get("ref_doctype") == "YRP Work Order Receivables" and row.get("ref_docname")
		]
		if ref_names:
			fields = ["name", "qty", "fabric_reference_variant"]
			if frappe.db.has_column("YRP Work Order Receivables", "fabric_reference_allocations"):
				fields.append("fabric_reference_allocations")
			for source in frappe.get_all(
				"YRP Work Order Receivables",
				filters={"name": ["in", ref_names]},
				fields=fields,
			):
				reference_allocations[source.name] = get_reference_allocations(source, source.qty)
	deltas = {}
	for row in grn.get("items") or []:
		info = attrs.get(row.item_variant)
		if not info or not info.get(get_dia_attribute()):
			continue
		if with_colour:
			# Colour is OPTIONAL — a dia-only cloth (no Colour attribute) must
			# still track; its ledger rows just carry a blank colour
			key = (info[get_dia_attribute()], info.get(get_colour_attribute()) or "")
		else:
			key = (info[get_dia_attribute()],)
		# stock_qty = quantity × conversion_factor in the stock UOM (kg for cloth).
		actual_qty = flt(row.stock_qty) or flt(row.quantity)
		if with_reference:
			allocations = scale_reference_allocations(
				reference_allocations.get(row.get("ref_docname")) or {},
				actual_qty,
			)
			if allocations:
				for reference, qty in allocations.items():
					route_key = (*key, reference)
					deltas[route_key] = deltas.get(route_key, 0) + qty
				continue
			key += ("",)
		deltas[key] = deltas.get(key, 0) + actual_qty
	return deltas


def _variant_attribute_map(variant_names, cloth_item):
	"""{variant: {attribute: value}} restricted to the cloth's variants, Dia/Colour only."""
	rows = frappe.db.sql(
		"""
		SELECT iv.name AS variant, iva.attribute, iva.attribute_value
		FROM `tabItem` iv
		JOIN `tabItem Variant Attribute` iva ON iva.parent = iv.name
		WHERE iv.name IN %(variants)s AND COALESCE(NULLIF(iv.variant_of, ''), iv.name) = %(item)s
			AND iva.attribute IN (%(dia)s, %(colour)s)
		""",
		{
			"variants": variant_names,
			"item": cloth_item,
			"dia": get_dia_attribute(),
			"colour": get_colour_attribute(),
		},
		as_dict=True,
	)
	result = {}
	for r in rows:
		result.setdefault(r.variant, {})[r.attribute] = _attribute_value(r.attribute_value)
	return result


def _bump_program_rows(lot, parentfield, child_doctype, cloth_item, deltas, sign, value_field):
	"""Add sign×kg to `value_field` per key; missing rows are created at weight 0
	so no receipt is silently dropped. Direct row-level writes — a full lot.save()
	from inside GRN submit would re-run Lot's order/PPO machinery."""
	rows = {}
	for r in lot.get(parentfield) or []:
		if r.cloth_item != cloth_item:
			continue
		key = (
			(_attribute_value(r.dia), r.get("reference_item_variant") or "")
			if child_doctype == "SD YRP Lot Fabric Program"
			else (_attribute_value(r.dia), _attribute_value(r.colour))
		)
		rows[key] = r

	# table + column come from the hardcoded call sites, never from user input
	table = (
		"tabSD YRP Lot Fabric Program"
		if child_doctype == "SD YRP Lot Fabric Program"
		else "tabSD YRP Lot Fabric Colour Program"
	)
	column = "received_weight" if value_field == "received_weight" else "compacted_weight"
	inserted = 0
	for key, kg in deltas.items():
		row = rows.get(key)
		if row:
			# atomic increment — safe even without the per-lot lock
			frappe.db.sql(
				f"UPDATE `{table}` SET {column} = ROUND(IFNULL({column}, 0) + %s, 3) WHERE name = %s",
				(sign * kg, row.name),
			)
		else:
			new_row = frappe.new_doc(child_doctype)
			new_row.parenttype = "SD YRP Lot"
			new_row.parent = lot.name
			new_row.parentfield = parentfield
			new_row.idx = len(lot.get(parentfield) or []) + 1 + inserted
			new_row.cloth_item = cloth_item
			new_row.dia = key[0]
			if child_doctype == "SD YRP Lot Fabric Program":
				new_row.reference_item_variant = key[1] or None
				if key[1]:
					ref = frappe.get_cached_doc("Item", key[1])
					new_row.colour = next(
						(
							_attribute_value(a.attribute_value)
							for a in ref.get("attributes") or []
							if a.attribute == get_colour_attribute()
						),
						None,
					)
			if child_doctype == "SD YRP Lot Fabric Colour Program":
				new_row.colour = key[1]
			new_row.weight = 0
			new_row.set(column, flt(sign * kg, 3))
			new_row.save(ignore_permissions=True)
			inserted += 1


@frappe.whitelist()
def rebuild_fabric_tracking(lot):
	"""Zero both received columns and replay every submitted fabric GRN of this lot.
	Recovery path for any drift — same idea as production_api's Calculate Pieces."""
	from frappe import _

	if not frappe.db.has_column("YRP Work Order", "lot"):
		frappe.throw(_("Configure the 'lot' stock dimension (YRP Stock Settings) first."))
	lot_doc = frappe.get_doc("SD YRP Lot", lot)
	lot_doc.check_permission("write")
	attribute_db.get_value("SD YRP Lot", lot, "name", for_update=True)

	for row in lot_doc.get("lot_fabric_programs") or []:
		attribute_db.set_value(
			"SD YRP Lot Fabric Program", row.name, "received_weight", 0, update_modified=False
		)
	for row in lot_doc.get("lot_fabric_step_ledger") or []:
		attribute_db.set_value(
			"SD YRP Lot Fabric Step Ledger", row.name, "received_weight", 0, update_modified=False
		)

	grn_names = frappe.db.sql(
		"""
		SELECT grn.name
		FROM `tabYRP Goods Received Note` grn
		JOIN `tabYRP Work Order` wo ON wo.name = grn.against_id
		WHERE grn.against = 'YRP Work Order' AND grn.docstatus = 1
			AND IFNULL(grn.is_rework, 0) = 0 AND wo.lot = %(lot)s
		ORDER BY grn.posting_date, grn.posting_time
		""",
		{"lot": lot},
		pluck="name",
	)
	for name in grn_names:
		_apply_grn(frappe.get_doc("YRP Goods Received Note", name), 1)

	from essdee_yrp.fabric_program import fetch_fabric_program_details

	return fetch_fabric_program_details(frappe.get_doc("SD YRP Lot", lot))


# ---------------------------------------------------------------------------
# Balance queries for the WO Calculate popup (consumed by essdee_yrp.api.work_order)
# ---------------------------------------------------------------------------


def get_produced_by_dia(lot, process_name, cloth_item, exclude_wo=None):
	"""{dia: kg} of RECEIVABLES on other non-cancelled WOs of this lot+process —
	how much of the program is already ordered to be produced (knitting)."""
	return _sum_by_attributes(
		"tabYRP Work Order Receivables",
		lot,
		process_name,
		cloth_item,
		exclude_wo,
		attributes=(get_dia_attribute(),),
	)


def get_produced_by_reference(lot, process_name, cloth_item, exclude_wo=None, by_fabric_type=False):
	"""{reference_item_variant: kg} (or {(reference, fabric_type): kg}) already ordered on knitting WOs."""
	if not (
		frappe.db.has_column("YRP Work Order", "lot")
		and frappe.db.has_column("YRP Work Order Receivables", "fabric_reference_variant")
	):
		return {}
	conditions = ""
	params = {
		"lot": lot,
		"process_name": process_name,
		"cloth_item": cloth_item,
		"exclude_wo": exclude_wo,
	}
	if exclude_wo:
		conditions = " AND wo.name != %(exclude_wo)s"
	allocation_select = (
		"child.fabric_reference_allocations"
		if frappe.db.has_column("YRP Work Order Receivables", "fabric_reference_allocations")
		else "NULL AS fabric_reference_allocations"
	)
	fabric_type_select = (
		"IFNULL(child.fabric_type, '') AS fabric_type"
		if frappe.db.has_column("YRP Work Order Receivables", "fabric_type")
		else "'' AS fabric_type"
	)
	rows = frappe.db.sql(
		f"""
		SELECT child.qty,
			IFNULL(child.fabric_reference_variant, '') AS fabric_reference_variant,
			{allocation_select},
			{fabric_type_select}
		FROM `tabYRP Work Order Receivables` child
		JOIN `tabYRP Work Order` wo ON child.parent = wo.name
		JOIN `tabItem` iv ON child.item_variant = iv.name
		WHERE wo.docstatus < 2 AND wo.lot = %(lot)s
			AND wo.process_name = %(process_name)s
			AND COALESCE(NULLIF(iv.variant_of, ''), iv.name) = %(cloth_item)s
			AND IFNULL(wo.is_rework, 0) = 0
			{conditions}
		""",
		params,
		as_dict=True,
	)
	result = {}
	for row in rows:
		fabric_type = row.get("fabric_type") or ""
		for reference, qty in get_reference_allocations(row, row.qty).items():
			key = (reference, fabric_type) if by_fabric_type else reference
			result[key] = result.get(key, 0) + flt(qty)
	return result


def get_produced_by_dia_colour(
	lot,
	process_name,
	cloth_item,
	exclude_wo=None,
	reference_item_variant=None,
	by_fabric_type=False,
):
	"""{(dia, colour): kg} (or {(dia, colour, fabric_type): kg}) of RECEIVABLES — dyed output already ordered."""
	return _sum_by_attributes(
		"tabYRP Work Order Receivables",
		lot,
		process_name,
		cloth_item,
		exclude_wo,
		attributes=(get_dia_attribute(), get_colour_attribute()),
		reference_item_variant=reference_item_variant,
		by_fabric_type=by_fabric_type,
	)


def get_submitted_receivables_by_reference(lot, process_name, cloth_item, by_fabric_type=False):
	"""{(final reference or "", dia, colour[, fabric_type]): kg} of submitted Work Orders' RECEIVABLES."""
	return _sum_by_attributes(
		"tabYRP Work Order Receivables",
		lot,
		process_name,
		cloth_item,
		None,
		attributes=(get_dia_attribute(), get_colour_attribute()),
		submitted_only=True,
		split_by_reference=True,
		by_fabric_type=by_fabric_type,
	)


def get_consumed_by_dia(lot, process_name, cloth_item, exclude_wo=None):
	"""{dia: kg} of calculated DELIVERABLES — greige already consumed (dyeing input)."""
	return _sum_by_attributes(
		"tabYRP Work Order Deliverables",
		lot,
		process_name,
		cloth_item,
		exclude_wo,
		attributes=(get_dia_attribute(),),
		calculated_only=True,
	)


def get_consumed_by_dia_colour(
	lot,
	process_name,
	cloth_item,
	exclude_wo=None,
	reference_item_variant=None,
):
	"""{(dia, colour): kg} of calculated DELIVERABLES — dyed cloth already consumed
	(compacting input)."""
	return _sum_by_attributes(
		"tabYRP Work Order Deliverables",
		lot,
		process_name,
		cloth_item,
		exclude_wo,
		attributes=(get_dia_attribute(), get_colour_attribute()),
		calculated_only=True,
		reference_item_variant=reference_item_variant,
	)


def _sum_by_attributes(
	child_table,
	lot,
	process_name,
	cloth_item,
	exclude_wo,
	attributes,
	calculated_only=False,
	reference_item_variant=None,
	submitted_only=False,
	split_by_reference=False,
	by_fabric_type=False,
):
	# WO.lot is the site-configured stock-dimension Custom Field (created by
	# yrp.stock.dimensions, never shipped as a fixture) — degrade gracefully
	# on a site that hasn't configured the lot dimension yet.
	if not frappe.db.has_column("YRP Work Order", "lot"):
		return {}
	attr_joins, attr_selects = [], []
	for i in range(len(attributes)):
		alias = f"a{i}"
		attr_joins.append(
			f"JOIN `tabItem Variant Attribute` {alias} "
			f"ON {alias}.parent = iv.name AND {alias}.attribute = %(attr{i})s"
		)
		attr_selects.append(f"{alias}.attribute_value AS v{i}")

	# Rework WOs re-handle already-counted kgs — never part of ordered/consumed.
	conditions = " AND IFNULL(wo.is_rework, 0) = 0"
	if exclude_wo:
		conditions += " AND wo.name != %(exclude_wo)s"
	if calculated_only:
		conditions += " AND IFNULL(child.is_calculated, 0) = 1"
	if submitted_only:
		conditions += " AND wo.docstatus = 1"
	params = {
		"lot": lot,
		"process_name": process_name,
		"cloth_item": cloth_item,
		"exclude_wo": exclude_wo,
	}
	for i, attribute in enumerate(attributes):
		params[f"attr{i}"] = attribute

	child_doctype = child_table.removeprefix("tab")
	reference_select = (
		"IFNULL(child.fabric_reference_variant, '') AS fabric_reference_variant"
		if frappe.db.has_column(child_doctype, "fabric_reference_variant")
		else "'' AS fabric_reference_variant"
	)
	allocation_select = (
		"child.fabric_reference_allocations"
		if frappe.db.has_column(child_doctype, "fabric_reference_allocations")
		else "NULL AS fabric_reference_allocations"
	)
	fabric_type_select = (
		"IFNULL(child.fabric_type, '') AS fabric_type"
		if frappe.db.has_column(child_doctype, "fabric_type")
		else "'' AS fabric_type"
	)
	rows = frappe.db.sql(
		f"""
		SELECT {", ".join(attr_selects)}, child.qty,
			{reference_select}, {allocation_select}, {fabric_type_select}
		FROM `{child_table}` child
		JOIN `tabYRP Work Order` wo ON child.parent = wo.name
		JOIN `tabItem` iv ON child.item_variant = iv.name
		{" ".join(attr_joins)}
		WHERE wo.docstatus < 2 AND wo.lot = %(lot)s
			AND wo.process_name = %(process_name)s AND COALESCE(NULLIF(iv.variant_of, ''), iv.name) = %(cloth_item)s
			{conditions}
		""",
		params,
		as_dict=True,
	)
	result = {}
	for row in rows:
		fabric_type = row.get("fabric_type") or ""
		if split_by_reference:
			for reference, qty in (get_reference_allocations(row, row.qty) or {"": row.qty}).items():
				key = (
					(reference or "", row.v0, row.v1, fabric_type)
					if by_fabric_type
					else (reference or "", row.v0, row.v1)
				)
				result[key] = result.get(key, 0) + flt(qty)
			continue
		if reference_item_variant is None:
			qty = flt(row.qty)
		else:
			qty = flt(get_reference_allocations(row, row.qty).get(reference_item_variant))
		if not qty:
			continue
		key = tuple(row.get(f"v{i}") for i in range(len(attributes)))
		if by_fabric_type:
			key = (*key, fabric_type)
		result[key] = result.get(key, 0) + qty
	if len(attributes) == 1 and not by_fabric_type:
		return {key[0]: flt(total) for key, total in result.items()}
	return {key: flt(total) for key, total in result.items()}

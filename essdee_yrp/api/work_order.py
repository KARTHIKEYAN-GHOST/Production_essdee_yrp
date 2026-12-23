# Copyright (c) 2026, anas@essdee.fit and contributors
# For license information, please see license.txt

"""Fabric Work Order Calculate: popup context + calculation.

The popup derives EVERYTHING from the IPD's auto-generated matrices; the user
only enters quantities — one row per matrix group (user-locked 2026-07-03).
Entered rows become `output_demand` for the base engine (`get_process_io`):
deliverables are the engine's scaled inputs; receivables are the entered rows
themselves (1:1 v1 — the Process master's waste/excess applies later)."""

import hashlib
import json
import re
from itertools import groupby

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt
from yrp.attribute_links import value as _attribute_value

from essdee_yrp.cloth_execution import get_supported_execution_route
from essdee_yrp.cloth_program_fill import fill_from_cloth_program
from essdee_yrp.dyeing_receivable_fill import fill_from_dyeing_receivables
from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import (
	get_colour_attribute,
	get_dia_attribute,
)
from essdee_yrp.fabric_chain import get_fabric_step, get_fabric_steps
from essdee_yrp.fabric_ipd import (
	get_fabric_process_rows,
	get_identity_process_row,
	get_yarn_ratio_inputs,
	is_cloth_recipe_conversion,
)
from essdee_yrp.fabric_program import (
	get_greige_colour,
	get_knitting_output_colour,
	get_program_fabric_types,
	split_program_weight,
)
from essdee_yrp.fabric_reference import (
	get_reference_allocations,
	serialise_reference_allocations,
)
from essdee_yrp.fabric_tracking import get_submitted_receivables_by_reference
from essdee_yrp.folding_lot import is_folding_lot
from essdee_yrp.ipd_validations import get_attribute_mapping, get_ipd_attribute_values


def _guard_not_modified(doc, modified):
	"""Reject a stale write, mirroring the standard REST PUT's check_if_latest().

	These whitelisted methods load a FRESH doc (`frappe.get_doc`) then `.save()`,
	which bypasses Frappe's built-in stale-write guard — a freshly-loaded
	`modified` always equals the DB value, so check_if_latest() never fires. The
	`/web` client passes the `modified` it originally loaded; if the document has
	changed since, raise the same error the REST path would (TimestampMismatchError,
	HTTP 417) so the SPA shows its "Refresh" conflict banner instead of clobbering.
	"""
	if modified and cstr(doc.modified) != cstr(modified):
		frappe.throw(
			_("{0} was modified after you opened it. Please refresh and try again.").format(doc.name),
			frappe.TimestampMismatchError,
		)


def _step_kind(ipd, step):
	"""Legacy kind alias for a chain step — keeps every existing popup branch
	(labels, colour columns, yarn field, overshoot rules) working for NEW
	processes: any Colour swap renders like dyeing, any Dia swap (Re-Compacting)
	like compacting. A multi_swap (Dye-Compact: Colour AND Dia change together)
	renders as dyeing when it touches Colour — the matrix already carries the
	full combo transition so the labels/qty rows stay correct.

	Conversions split in two (2026-07-08): the cloth IPD's configured material
	recipe remains kind "knitting" even when its physical yarn inputs now carry
	Consume-role attributes.  That stage is planned by the Lot's final-cloth
	program/reference routes while its matrices still resolve the real physical
	inputs and outputs.  Other conversions whose rows consume attributes (for
	example Printing TT-CLOTH-CC -> TT-CLOTH) remain kind "conversion": each
	matrix group is one in->out rule, with no yarn aggregation or cloth-program
	planning.  The distinction comes from the IPD/Process configuration, never a
	Process name."""
	if not step:
		return None
	if step["shape"] == "conversion":
		row = _conversion_process_row(ipd, step["process_name"])
		if row and is_cloth_recipe_conversion(ipd, row):
			return "knitting"
		return "conversion" if _conversion_consumes(ipd, step["process_name"]) else "knitting"
	if step["shape"] in ("swap", "multi_swap"):
		attrs = step["attribute"]
		attrs = attrs if isinstance(attrs, (list, tuple)) else [attrs]
		return "dyeing" if get_colour_attribute() in attrs else "compacting"
	if step["shape"] == "identity":
		return "identity"
	return None


def _apply_cloth_program_fill(qty_rows, row_kind, source_context, lot, cloth_item, fabric_types=None):
	"""Dyeing Fill from Knitting: greige stock is shared by every colour, so the
	needed kg comes from the Lot's saved Cloth Program instead."""
	if row_kind != "dyeing":
		return
	if not _is_default_knitting_process((source_context or {}).get("process_name")):
		return
	fill_from_cloth_program(
		qty_rows,
		lot.get("lot_fabric_programs") or [],
		cloth_item,
		dia_attribute=get_dia_attribute(),
		colour_attribute=get_colour_attribute(),
		fabric_types=fabric_types,
	)


def _source_step_kind(ipd, process_name):
	return _step_kind(ipd, get_fabric_step(ipd, process_name))


def _dyeing_source_process(ipd, row_kind, source_options, source_step):
	"""The Dyeing process a post-dyeing Fill reads from, or None."""
	option = next((option for option in source_options or [] if option["value"] == source_step), None)
	if row_kind == "dyeing" or not option:
		return None
	return option["process_name"] if _source_step_kind(ipd, option["process_name"]) == "dyeing" else None


def _apply_dyeing_receivable_fill(qty_rows, dyeing_process, lot, cloth_item):
	"""Fill after Dyeing: each input Dia × Colour takes the full receivable kg of the
	Lot's submitted Dyeing Work Orders, not the GRN stock left."""
	dia_attribute, colour_attribute = get_dia_attribute(), get_colour_attribute()
	if any(qr.get("fabric_type") for qr in qty_rows or []):
		receivables = get_submitted_receivables_by_reference(
			lot, dyeing_process, cloth_item, by_fabric_type=True
		)
	else:
		receivables = get_submitted_receivables_by_reference(lot, dyeing_process, cloth_item)
	fill_from_dyeing_receivables(
		qty_rows,
		receivables,
		_variant_dia_colours({key[0] for key in receivables if key[0]}),
		dia_attribute=dia_attribute,
		colour_attribute=colour_attribute,
	)


def _variant_dia_colours(variants):
	"""{item variant: (dia, colour)}."""
	if not variants:
		return {}
	dia_attribute, colour_attribute = get_dia_attribute(), get_colour_attribute()
	values = {}
	for row in frappe.get_all(
		"Item Variant Attribute",
		filters={"parent": ["in", list(variants)], "attribute": ["in", [dia_attribute, colour_attribute]]},
		fields=["parent", "attribute", "attribute_value"],
	):
		values.setdefault(row.parent, {})[row.attribute] = _attribute_value(row.attribute_value)
	return {
		variant: (attrs.get(dia_attribute), attrs.get(colour_attribute)) for variant, attrs in values.items()
	}


def _is_default_knitting_process(process_name):
	return bool(
		process_name
		and process_name
		== frappe.db.get_single_value(
			"SD YRP IPD Settings", "default_knitting_process"
		)
	)


def _conversion_process_row(ipd, process_name):
	"""Return the configured IPD row responsible for a conversion step."""
	return next(
		(row for row in get_fabric_process_rows(ipd) if row.get("fabric_process") == process_name),
		None,
	)


def _conversion_consumes(ipd, process_name):
	"""True when the conversion's generic fabric row carries Consume entries —
	its matrix INPUT side is attributed (rule-based), unlike knitting's attr-less
	yarn. The row is the source of truth; the matrix merely mirrors it."""
	row = _conversion_process_row(ipd, process_name)
	if row:
		return any(m.get("role") == "Consume" for m in row.get("value_mappings") or [])
	return False


def _selected_lot_fabrics(wo, lot):
	"""Return only the Lot fabric selected on this Work Order.

	`production_detail` identifies the exact Lot Fabric Detail selection. Item is
	only a fallback for legacy Work Orders that predate that field; an entirely
	unselected legacy Work Order retains the old all-fabrics behaviour.
	"""
	fabrics = list(lot.get("lot_fabric_details") or [])
	if wo.get("production_detail"):
		selected = [
			fabric for fabric in fabrics if fabric.get("production_detail") == wo.get("production_detail")
		]
		if len(selected) > 1:
			frappe.throw(
				_("Lot {0} contains Production Detail {1} more than once. Keep one cloth row per Production Detail before calculating this Work Order.").format(lot.name, wo.production_detail)
			)
		return selected
	if wo.get("item"):
		return [fabric for fabric in fabrics if fabric.get("cloth_item") == wo.get("item")]
	return fabrics


_CHILD_SYSTEM_FIELDS = {
	"doctype",
	"name",
	"owner",
	"creation",
	"modified",
	"modified_by",
	"docstatus",
	"idx",
	"parent",
	"parentfield",
	"parenttype",
	"table_index",
	"row_index",
}
_CHILD_ADDITIVE_FIELDS = {
	"qty",
	"pending_quantity",
	"secondary_qty",
	"stock_update",
	"cancelled_quantity",
	"total_cost",
}


@frappe.whitelist()
def get_work_order_summary(work_order):
	"""Return the additive Desk movement, debit and posted-value read model."""
	wo = frappe.get_doc("YRP Work Order", work_order)
	wo.check_permission("read")
	deliverables = _summarise_work_order_movements(
		wo.get("deliverables") or [],
		include_source=True,
	)
	receivables = _summarise_work_order_movements(wo.get("receivables") or [])
	debits = _get_work_order_debit_summary(wo.name)
	return {
		"work_order": wo.name,
		"deliverables": deliverables,
		"receivables": receivables,
		"debits": debits,
		"debit_total": flt(
			sum(
				flt(row.get("debit_value"))
				for row in debits
				if cint(row.get("docstatus")) == 1 and row.get("status") == "Approved"
			),
			6,
		),
		"planned_process_cost": receivables["planned_process_cost"],
		"valuation": _get_work_order_valuation_summary(wo.name),
	}


def _summarise_work_order_movements(source_rows, *, include_source=False):
	"""Summarise saved WO child balances without combining unlike sources/UOMs."""
	rows = [
		row.as_dict() if callable(getattr(row, "as_dict", None)) else dict(row)
		for row in source_rows
	]
	variants = sorted(
		{row.get("item_variant") for row in rows if row.get("item_variant")}
	)
	item_meta = {}
	attrs_by_variant = {}
	if variants:
		for item in frappe.get_all(
			"Item",
			filters={"name": ["in", variants]},
			fields=["name", "item_name", "variant_of"],
		):
			item_meta[item.name] = item
		for attr in frappe.get_all(
			"Item Variant Attribute",
			filters={"parent": ["in", variants], "parenttype": "Item"},
			fields=["parent", "attribute", "attribute_value", "idx"],
			order_by="parent asc, idx asc",
		):
			attrs_by_variant.setdefault(attr.parent, []).append(
				{
					"attribute": attr.attribute,
					"value": _attribute_value(attr.attribute_value),
				}
			)

	grouped = {}
	for source in rows:
		variant = source.get("item_variant")
		uom = source.get("uom") or ""
		source_identity = (
			(
				source.get("source_grn") or "",
				source.get("source_grn_item") or "",
				source.get("received_type") or "",
			)
			if include_source
			else ()
		)
		key = (variant, uom, source.get("fabric_type") or "", *source_identity)
		item = item_meta.get(variant) or frappe._dict()
		row = grouped.setdefault(
			key,
			{
				"item": item.get("variant_of") or item.get("item_name") or variant,
				"item_name": item.get("item_name") or variant,
				"item_variant": variant,
				"fabric_type": source.get("fabric_type") or "",
				"attributes": attrs_by_variant.get(variant, []),
				"uom": uom,
				"source_grn": source.get("source_grn") if include_source else None,
				"source_grn_item": (
					source.get("source_grn_item") if include_source else None
				),
				"received_type": source.get("received_type") if include_source else None,
				"planned_qty": 0.0,
				"actual_qty": 0.0,
				"pending_qty": 0.0,
				"planned_process_cost": 0.0,
			},
		)
		planned = flt(source.get("qty"))
		pending = max(flt(source.get("pending_quantity")), 0)
		row["planned_qty"] += planned
		row["actual_qty"] += max(planned - pending, 0)
		row["pending_qty"] += pending
		row["planned_process_cost"] += flt(source.get("total_cost"))

	result_rows = []
	totals_by_uom = {}
	planned_process_cost = 0.0
	for row in grouped.values():
		for fieldname in ("planned_qty", "actual_qty", "pending_qty"):
			row[fieldname] = flt(row[fieldname], 3)
		row["planned_process_cost"] = flt(row["planned_process_cost"], 6)
		planned_process_cost += row["planned_process_cost"]
		result_rows.append(row)
		totals = totals_by_uom.setdefault(
			row["uom"],
			{
				"uom": row["uom"],
				"planned_qty": 0.0,
				"actual_qty": 0.0,
				"pending_qty": 0.0,
			},
		)
		for fieldname in ("planned_qty", "actual_qty", "pending_qty"):
			totals[fieldname] += row[fieldname]

	for totals in totals_by_uom.values():
		for fieldname in ("planned_qty", "actual_qty", "pending_qty"):
			totals[fieldname] = flt(totals[fieldname], 3)
	result_rows.sort(
		key=lambda row: (
			row["item"] or "",
			row["item_variant"] or "",
			row["uom"] or "",
			row.get("source_grn") or "",
			row.get("source_grn_item") or "",
			row.get("received_type") or "",
		)
	)
	return {
		"rows": result_rows,
		"totals": sorted(
			totals_by_uom.values(),
			key=lambda row: row["uom"] or "",
		),
		"planned_process_cost": flt(planned_process_cost, 6),
	}


def _get_work_order_debit_summary(work_order):
	if not frappe.db.exists("DocType", "YRP Debit") or not frappe.has_permission(
		"YRP Debit", "read"
	):
		return []
	rows = frappe.get_list(
		"YRP Debit",
		filters={"work_order": work_order},
		fields=[
			"name",
			"debit_no",
			"debit_type",
			"debit_value",
			"reason",
			"status",
			"docstatus",
		],
		order_by="creation asc",
		limit_page_length=0,
	)
	for row in rows:
		if row.docstatus == 2:
			row.status = "Cancelled"
		elif row.docstatus == 0:
			row.status = "Draft"
	return rows


def _get_work_order_valuation_summary(work_order):
	rows = frappe.db.sql(
		"""
		SELECT
			SUM(
				CASE WHEN sle.stock_value_difference < 0
				THEN ABS(sle.stock_value_difference) ELSE 0 END
			) AS input_value,
			SUM(
				CASE WHEN sle.stock_value_difference > 0
				THEN sle.stock_value_difference ELSE 0 END
			) AS output_value
		FROM `tabYRP Stock Ledger Entry` sle
		JOIN `tabYRP Goods Received Note` grn ON grn.name = sle.voucher_no
		WHERE sle.voucher_type = 'YRP Goods Received Note'
			AND IFNULL(sle.is_cancelled, 0) = 0
			AND grn.docstatus = 1
			AND grn.against = 'YRP Work Order'
			AND grn.against_id = %(work_order)s
		""",
		{"work_order": work_order},
		as_dict=True,
	)
	row = rows[0] if rows else frappe._dict()
	input_value = flt(row.get("input_value"), 6)
	output_value = flt(row.get("output_value"), 6)
	return {
		"input_value": input_value,
		"process_value": flt(output_value - input_value, 6),
		"output_value": output_value,
	}


def _consolidate_fabric_rows(rows, child_doctype, supports_allocations=None):
	"""Persist one row per physical Item Variant while retaining route splits.

	The popup has one line per finished-colour route, but several routes can
	consume/produce the same physical variant (all colours knit as the same
	Greige Dia, or all routes consume the same yarn). Store that physical row
	once and keep the finished-route quantities in hidden JSON metadata.
	"""
	if not rows:
		return []
	if supports_allocations is None:
		supports_allocations = frappe.db.has_column(child_doctype, "fabric_reference_allocations")
	if not supports_allocations:
		# A pre-migrate site cannot safely collapse rows because the legacy Link
		# can represent only one route.
		return [row.as_dict() if hasattr(row, "as_dict") else dict(row) for row in rows]

	grouped = []
	by_identity = {}
	allocations_by_identity = {}

	for row in rows:
		source = row.as_dict() if hasattr(row, "as_dict") else dict(row)
		payload = {key: value for key, value in source.items() if key not in _CHILD_SYSTEM_FIELDS}
		allocations = get_reference_allocations(payload, payload.get("qty"))
		payload.pop("fabric_reference_variant", None)
		payload.pop("fabric_reference_allocations", None)

		identity_payload = {
			key: value
			for key, value in payload.items()
			if key not in _CHILD_ADDITIVE_FIELDS and key != "secondary_uom"
		}
		identity = json.dumps(identity_payload, sort_keys=True, default=str, separators=(",", ":"))
		target = by_identity.get(identity)
		if target is None:
			target = payload
			by_identity[identity] = target
			allocations_by_identity[identity] = {}
			grouped.append(target)
		else:
			for fieldname in _CHILD_ADDITIVE_FIELDS:
				if fieldname in target or fieldname in payload:
					target[fieldname] = flt(target.get(fieldname)) + flt(payload.get(fieldname))
			if not target.get("secondary_uom") and payload.get("secondary_uom"):
				target["secondary_uom"] = payload.get("secondary_uom")

		target_allocations = allocations_by_identity[identity]
		for reference, qty in allocations.items():
			target_allocations[reference] = target_allocations.get(reference, 0) + flt(qty)

	for identity, target in by_identity.items():
		for fieldname in ("qty", "pending_quantity", "secondary_qty", "stock_update", "cancelled_quantity"):
			if fieldname in target:
				target[fieldname] = round(flt(target.get(fieldname)), 3)
		allocations = allocations_by_identity[identity]
		target["fabric_reference_allocations"] = serialise_reference_allocations(
			allocations, target.get("qty")
		)
		target["fabric_reference_variant"] = next(iter(allocations)) if len(allocations) == 1 else None
	return grouped


def _consolidate_default_knitting_rows(rows, child_doctype, supports_allocations=None):
	"""Collapse route-only knitting rows into one physical stock contract.

	The per-route keys used while calculating must not split an otherwise
	identical yarn or Greige-cloth row. Route weights remain in the existing
	allocation JSON, then the consolidated physical row receives one stable key.
	"""
	if not rows:
		return []
	if supports_allocations is None:
		supports_allocations = frappe.db.has_column(
			child_doctype, "fabric_reference_allocations"
		)
	if not supports_allocations:
		return [row.as_dict() if hasattr(row, "as_dict") else dict(row) for row in rows]

	physical_rows = []
	for row in rows:
		payload = row.as_dict() if hasattr(row, "as_dict") else dict(row)
		payload = dict(payload)
		payload.pop("additional_parameters", None)
		physical_rows.append(payload)

	grouped = _consolidate_fabric_rows(
		physical_rows,
		child_doctype,
		supports_allocations=True,
	)
	for row in grouped:
		references = sorted(get_reference_allocations(row, row.get("qty")))
		execution_key = _fabric_execution_key(
			"default-knitting",
			row.get("item_variant"),
			row.get("uom"),
			row.get("received_type"),
			row.get("set_combination"),
			row.get("fabric_type"),
			*references,
		)
		row["additional_parameters"] = _execution_parameters(
			execution_key,
			_fabric_execution_key("default-knitting-route", *references),
		)
	return grouped


def _fabric_execution_key(*parts):
	"""Return a stable opaque identity for one generated execution row."""
	raw = "|".join(cstr(part or "") for part in parts)
	return f"fabric-{hashlib.sha1(raw.encode()).hexdigest()[:24]}"


def _compact_matrix_key(matrix_key):
	"""Fit an arbitrary matrix/group name inside the inherited Data field."""
	value = cstr(matrix_key or "")
	if value.startswith("matrix-") and len(value) == 31:
		return value
	return f"matrix-{hashlib.sha1(value.encode()).hexdigest()[:24]}"


def _execution_parameters(execution_key, matrix_key):
	"""Serialize execution metadata within ``additional_parameters`` (Data 140)."""
	values = {"f": cstr(execution_key), "m": _compact_matrix_key(matrix_key)}
	encoded = json.dumps(values, separators=(",", ":"))
	if len(encoded) > 140:
		frappe.throw(_("Fabric execution metadata exceeds the Work Order field limit."))
	return encoded


def _guard_untransacted_fabric_calculation(wo):
	"""Prevent replacement after any calculated input/output has moved."""
	for row in wo.get("deliverables") or []:
		if not row.get("is_calculated"):
			continue
		if (
			flt(row.get("stock_update")) > 0.000001
			or flt(row.get("qty")) - flt(row.get("pending_quantity")) > 0.000001
		):
			frappe.throw(
				_(
					"Calculated fabric inputs have already moved on a Delivery Challan or "
					"Goods Received Note. Cancel those transactions before recalculating."
				)
			)
	for row in wo.get("receivables") or []:
		if flt(row.get("qty")) - flt(row.get("pending_quantity")) > 0.000001:
			frappe.throw(
				_(
					"Fabric outputs have already been received. Cancel those Goods Received "
					"Notes before recalculating."
				)
			)


def _lock_calculation_target(work_order):
	"""Lock a versioned calculation in the shared Lot -> Work Order order."""
	version_expression = (
		"IFNULL(cloth_execution_version, 0)"
		if frappe.db.has_column("YRP Work Order", "cloth_execution_version")
		else "0"
	)
	rows = frappe.db.sql(
		f"""
		SELECT lot, {version_expression}
		FROM `tabYRP Work Order`
		WHERE name = %s
		""",
		(work_order,),
	)
	if not rows:
		frappe.throw(_("Work Order {0} does not exist.").format(work_order))
	lot, version = rows[0]
	if int(version or 0) == 1 and lot:
		frappe.db.sql(
			"SELECT name FROM `tabSD YRP Lot` WHERE name = %s FOR UPDATE",
			(lot,),
		)
	locked = frappe.db.sql(
		f"""
		SELECT lot, {version_expression}
		FROM `tabYRP Work Order`
		WHERE name = %s
		FOR UPDATE
		""",
		(work_order,),
	)
	if not locked:
		frappe.throw(_("Work Order {0} no longer exists.").format(work_order))
	locked_lot, locked_version = locked[0]
	if int(version or 0) == 1 and (locked_lot != lot or int(locked_version or 0) != 1):
		frappe.throw(_("Work Order changed while Calculate was starting. Reopen it and try again."))
	return locked_lot, int(locked_version or 0)


@frappe.whitelist()
def get_fabric_deliverable_context(work_order, source_process=None):
	"""Popup context for this WO's selected Lot fabric and process.

	Passing ``source_process`` uses the same endpoint to replace planned defaults
	with net quantities from that earlier process's submitted GRNs.
	"""
	wo = frappe.get_doc("YRP Work Order", work_order)
	wo.check_permission("read")
	return get_fabric_calculate_context(wo, source_process)


def _item_secondary_uom(item):
	if not item or not frappe.db.exists("Item", item):
		return ""
	from essdee_yrp.secondary_uom.rule import get_item_secondary_uoms

	return get_item_secondary_uoms(item).primary or ""


def _route_fabric_types(qr, cloth_item, fabric_types_map):
	if not fabric_types_map:
		return {}
	dia_attr, colour_attr = get_dia_attribute(), get_colour_attribute()
	for source in (qr.get("target_attrs"), qr.get("out_attrs"), qr.get("in_attrs")):
		attrs = source or {}
		dia = attrs.get(dia_attr)
		if not dia:
			continue
		colour = attrs.get(colour_attr) or None
		matched = fabric_types_map.get((cloth_item, dia, colour))
		if matched:
			return matched
		if colour is not None:
			matched = fabric_types_map.get((cloth_item, dia, None))
			if matched:
				return matched
	return {}


def _expand_qty_rows_by_fabric_type(qty_rows, cloth_item, fabric_types_map):
	"""Split each popup route into Main Fabric + one row per cloth accessory."""
	from copy import deepcopy

	expanded = []
	for qr in qty_rows:
		base_key = qr.get("matrix_key") or qr.get("key")
		route_types = _route_fabric_types(qr, cloth_item, fabric_types_map)
		if not route_types:
			qr["matrix_key"] = base_key
			qr.setdefault("fabric_type", "")
			expanded.append(qr)
			continue
		shares = split_program_weight(1, route_types)
		if len(shares) == 1:
			qr["matrix_key"] = base_key
			qr["fabric_type"] = shares[0]["fabric_type"]
			expanded.append(qr)
			continue
		for share in shares:
			clone = deepcopy(qr)
			fabric_type = share["fabric_type"]
			clone["matrix_key"] = base_key
			clone["key"] = f"{base_key}::{fabric_type}"
			clone["fabric_type"] = fabric_type
			expanded.append(clone)
	qty_rows[:] = expanded


def get_fabric_calculate_context(wo, source_process=None):
	"""Fabric Calculate popup context for a Work Order doc; an unsaved doc excludes no Work Order."""
	manual_knitting_process = _is_default_knitting_process(wo.process_name)
	lot = _get_lot(wo)
	fabric_types_map = get_program_fabric_types(lot)

	rows = []
	warnings = []
	kind = None
	source_options = []
	source_option_signature = None
	selected_source = None
	for fabric in _selected_lot_fabrics(wo, lot):
		if not fabric.production_detail:
			continue
		ipd = frappe.get_cached_doc("YRP Item Production Detail", fabric.production_detail)
		step = get_fabric_step(ipd, wo.process_name)
		row_kind = _step_kind(ipd, step)
		identity_row = get_identity_process_row(ipd, wo.process_name) if row_kind == "identity" else None
		if not row_kind:
			identity_row = get_identity_process_row(ipd, wo.process_name)
			if identity_row:
				row_kind = "identity"
		if not row_kind:
			continue
		kind = row_kind
		treated_item = (identity_row.process_item if identity_row else None) or fabric.cloth_item
		try:
			if row_kind == "identity":
				qty_rows = _identity_qty_rows(ipd, treated_item, identity_row)
			else:
				qty_rows = _matrix_qty_rows(ipd, wo.process_name, row_kind)
		except frappe.ValidationError as e:
			# One stale IPD must not block the other fabrics' calculation.
			warnings.append(str(e))
			continue
		_expand_qty_rows_by_fabric_type(qty_rows, fabric.cloth_item, fabric_types_map)
		default_secondary_uom = _item_secondary_uom(treated_item)
		for qr in qty_rows:
			out_item = qr.get("output_item") or treated_item
			qr["output_secondary_uom"] = (
				default_secondary_uom if out_item == treated_item else _item_secondary_uom(out_item)
			)
			qr.setdefault("secondary_prefill", 0)
		has_colour = _item_has_attribute(fabric.cloth_item, get_colour_attribute())
		if step:
			_add_planning_data(
				qty_rows, row_kind, lot, wo, fabric, ipd, step, fabric_types_map=fabric_types_map
			)
			from essdee_yrp.fabric_source import (
				fill_from_source_grns,
				get_source_process_options,
			)

			row_source_options = get_source_process_options(ipd, wo.process_name)
			row_signature = tuple((option["value"], option["process_name"]) for option in row_source_options)
			if source_option_signature is None:
				source_option_signature = row_signature
				source_options = row_source_options
			elif row_signature != source_option_signature:
				frappe.throw(_("The selected Lot fabrics do not have the same earlier-process chain. Create separate Work Orders for those fabrics."))
			selected_source_step = source_process
			if not selected_source_step and row_source_options:
				saved_step = wo.get("fabric_source_process_step")
				selected_source_step = (
					saved_step
					if any(option["value"] == saved_step for option in row_source_options)
					else row_source_options[0]["value"]
				)
			dyeing_source = _dyeing_source_process(ipd, row_kind, row_source_options, selected_source_step)
			if selected_source_step:
				filled_source = fill_from_source_grns(
					qty_rows,
					lot=lot.name,
					ipd=ipd,
					current_process=wo.process_name,
					current_work_order=wo.name or "",
					source_process=selected_source_step,
				)
				selected_source = _merge_source_context(selected_source, filled_source)
				_apply_cloth_program_fill(
					qty_rows,
					row_kind,
					filled_source,
					lot,
					fabric.cloth_item,
					fabric_types=fabric_types_map,
				)
				if dyeing_source:
					_apply_dyeing_receivable_fill(qty_rows, dyeing_source, lot.name, fabric.cloth_item)
				if filled_source.get("unmatched"):
					warnings.append(
						_("{0} GRN receipt(s) do not enter this process and were ignored: {1}").format(
							filled_source["process_name"],
							", ".join(filled_source["unmatched"]),
						)
					)
		reference_routed = row_kind == "knitting" and any(
			row.get("reference_item_variant") for row in qty_rows
		)
		if reference_routed:
			for qty_row in qty_rows:
				target_attrs = qty_row.get("target_attrs") or {}
				target_colour = target_attrs.get(get_colour_attribute())
				target_dia = target_attrs.get(get_dia_attribute())
				# Knitting output colour is route-specific: the first Colour
				# change's input for this final (Colour, Dia).  No colour-changing
				# process means the helper returns the target colour itself.
				qty_row["knit_colour"] = get_knitting_output_colour(ipd, target_colour, target_dia)
				qty_row["knit_dia"] = (qty_row.get("out_attrs") or {}).get(get_dia_attribute())
		if row_kind == "knitting" and manual_knitting_process:
			_hydrate_knitting_execution_defaults(qty_rows, wo)
		# Knitting yarn + cloth-per-kg-yarn come from the matched generic row (its
		# input_item / quantity_ratio) so a generic IPD with blank tab yarn_item /
		# cloth_per_kg_yarn still resolves. The adapter fills the same values from
		# the tabs for legacy IPDs, so this is behaviour-preserving. A "conversion"
		# row reuses the same lookup only to tell the popup which item is consumed.
		kn_row = _knitting_row(ipd, wo.process_name) if row_kind in ("knitting", "conversion") else None
		rows.append(
			{
				"input_item": (kn_row and kn_row.get("input_item")) if row_kind == "conversion" else None,
				"fabric_row": fabric.name,
				"yarn_item": (kn_row and kn_row.get("input_item")) or ipd.get("yarn_item"),
				"yarns": []
				if reference_routed
				else [
					{"yarn_item": yarn.item, "ratio": flt(yarn.ratio)} for yarn in get_yarn_ratio_inputs(ipd)
				]
				if row_kind == "knitting"
				else [],
				"cloth_item": fabric.cloth_item,
				"treated_item": treated_item,
				"secondary_uom": default_secondary_uom,
				"production_detail": fabric.production_detail,
				"kind": row_kind,
				"manual_io": row_kind == "knitting" and manual_knitting_process,
				"reference_routed": reference_routed,
				"ratio": (flt(kn_row.get("quantity_ratio")) if kn_row else flt(ipd.get("cloth_per_kg_yarn")))
				or 1,
				"has_colour": has_colour,
				"greige_colour": get_greige_colour(ipd) if row_kind == "knitting" else None,
				"colour_options": _knit_colour_options(ipd)
				if (row_kind == "knitting" and has_colour)
				else [],
				"colour_mapping": (
					get_attribute_mapping(ipd, get_colour_attribute())
					if (row_kind == "knitting" and has_colour)
					else None
				),
				"qty_rows": qty_rows,
			}
		)

	return {
		"is_fabric_process": bool(rows) or bool(warnings),
		"kind": kind,
		"rows": rows,
		"warnings": warnings,
		"source_process_options": source_options,
		"source_process": selected_source,
		"attributes": {"colour": get_colour_attribute(), "dia": get_dia_attribute()} if rows else {},
	}


def _merge_source_context(current, incoming):
	"""Combine compatible per-fabric source summaries for one Work Order popup."""
	if not current:
		return incoming
	if not incoming:
		return current
	if current.get("value") != incoming.get("value"):
		frappe.throw(_(
			"The selected Lot fabrics resolve to different source-process steps. "
			"Create separate Work Orders for those fabrics."
		))
	merged = dict(current)
	# A Work Order can contain more than one fabric/IPD row.  The popup is a
	# single transaction, so it must remain blocked when *any* selected fabric
	# has no predecessor stock.  Carrying only the first context made that
	# decision depend on the Lot child-row order.
	merged["unavailable"] = bool(
		current.get("unavailable") or incoming.get("unavailable")
	)
	for fieldname in ("received", "reserved", "available"):
		merged[fieldname] = flt(
			flt(current.get(fieldname)) + flt(incoming.get(fieldname)), 3
		)
	merged["unmatched"] = list(dict.fromkeys([
		*(current.get("unmatched") or []),
		*(incoming.get("unmatched") or []),
	]))
	return merged


def _add_planning_data(qty_rows, kind, lot, wo, fabric, ipd, step, *, fabric_types_map=None):
	"""Stamp program/plan/ordered/available/prefill onto each popup qty row.

	Calculate prefills the full program like stitching prefills the full Lot
	quantity: knitting from the saved Lot Fabric Program, other steps from the
	back-computed PLAN (0 for alternatives). Existing Work Orders are shown as
	`ordered` info only and never subtracted; ordering beyond the balance stays a
	non-blocking popup warning. Actual availability is deliberately not read from
	the Lot: the Fill Quantity action derives it live from submitted GRNs."""
	from essdee_yrp.fabric_tracking import (
		get_produced_by_dia_colour,
		get_produced_by_reference,
		get_step_planned,
	)

	cloth = fabric.cloth_item

	if kind == "knitting":
		program_rows = {
			(_attribute_value(r.dia), r.get("reference_item_variant") or ""): r
			for r in lot.get("lot_fabric_programs") or []
			if r.cloth_item == cloth
		}
		ordered_by_type = get_produced_by_reference(
			lot.name, wo.process_name, cloth, exclude_wo=wo.name, by_fabric_type=True
		)
		ordered_total = {}
		for (ref, _ft), qty in ordered_by_type.items():
			ordered_total[ref] = ordered_total.get(ref, 0) + flt(qty)
		for qr in qty_rows:
			dia = (qr.get("out_attrs") or {}).get(get_dia_attribute())
			reference = qr.get("reference_item_variant") or ""
			fabric_type = qr.get("fabric_type") or ""
			row = program_rows.get((dia, reference))
			if not row and not reference:
				row = next(
					(r for (row_dia, _ref), r in program_rows.items() if row_dia == dia),
					None,
				)
			total_program = flt(row.weight) if row else 0
			route_types = _route_fabric_types(qr, cloth, fabric_types_map) if fabric_type else {}
			if fabric_type and route_types:
				shares = {
					share["fabric_type"]: flt(share["weight"])
					for share in split_program_weight(total_program, route_types)
				}
				program = flt(shares.get(fabric_type))
				if (reference, fabric_type) in ordered_by_type:
					already = flt(ordered_by_type[(reference, fabric_type)])
				elif len(shares) == 1:
					already = flt(ordered_total.get(reference))
				else:
					already = 0.0
			else:
				program = total_program
				already = flt(ordered_total.get(reference))
			balance = max(program - already, 0)
			qr.update(
				{
					"program": program,
					"ordered": already,
					"balance": balance,
					"prefill": program,
				}
			)
		return

	# any swap/identity step, at any chain depth (dyeing, compacting,
	# re-compacting, in-chain washing)
	# A Consume-rule conversion consumes/produces NON-cloth items whose attrs may
	# not be Dia/Colour — the cloth-keyed ledger would over-report via the
	# blank-matches-any rule. Show no `available` until tracking is item-aware.
	reference_aware = any(qr.get("reference_item_variant") for qr in qty_rows)
	alternative_counts = {}
	for qr in qty_rows:
		alternative_key = (
			qr.get("reference_item_variant") or "",
			qr.get("fabric_type") or "",
			frozenset((qr.get("out_attrs") or {}).items()),
		)
		alternative_counts[alternative_key] = alternative_counts.get(alternative_key, 0) + 1
	planned_cache = {}
	ordered_cache = {}

	for qr in qty_rows:
		out_attrs = qr.get("out_attrs") or {}
		reference = qr.get("reference_item_variant") or ""
		fabric_type = qr.get("fabric_type") or ""
		reference_filter = reference if reference_aware else None
		if reference_filter not in planned_cache:
			planned_cache[reference_filter] = get_step_planned(
				lot.name, cloth, wo.process_name, reference_filter
			)
			ordered_cache[reference_filter] = get_produced_by_dia_colour(
				lot.name,
				wo.process_name,
				cloth,
				exclude_wo=wo.name,
				reference_item_variant=reference_filter,
				by_fabric_type=True,
			)
		planned = planned_cache[reference_filter]
		ordered_out = ordered_cache[reference_filter]

		out_key = (out_attrs.get(get_dia_attribute()) or "", out_attrs.get(get_colour_attribute()) or "")
		total_plan = flt(planned.get(out_key))
		route_types = _route_fabric_types(qr, cloth, fabric_types_map) if fabric_type else {}
		if fabric_type and route_types:
			shares = {
				share["fabric_type"]: flt(share["weight"])
				for share in split_program_weight(total_plan, route_types)
			}
			plan = flt(shares.get(fabric_type))
			already = flt(
				ordered_out.get((out_key[0] or None, out_key[1] or None, fabric_type))
				or ordered_out.get((out_key[0], out_key[1], fabric_type))
			)
			if not already and len(shares) == 1:
				already = flt(
					ordered_out.get((out_key[0] or None, out_key[1] or None, ""))
					or ordered_out.get((out_key[0], out_key[1], ""))
				)
		else:
			plan = total_plan
			already = flt(
				sum(
					qty
					for (d, c, _ft), qty in ordered_out.items()
					if (d or "") == out_key[0] and (c or "") == out_key[1]
				)
			)
		is_alternative = (
			alternative_counts.get(
				(
					reference,
					fabric_type,
					frozenset(out_attrs.items()),
				),
				0,
			)
			> 1
		)
		qr.update(
			{
				"plan": plan,
				"ordered": already,
				"available": None,
				# A many-to-one process (Red -> White and Bleached -> White) is
				# intentionally chosen by the operator. Never prefill every alternative
				# with the same plan and accidentally double the required quantity.
				"prefill": 0 if is_alternative else plan,
				"is_alternative": is_alternative,
			}
		)


def _matrix_qty_rows(ipd, process_name, kind):
	"""One qty row per matrix group: {key, label, out_attrs}. The matrices are
	fully concrete (wildcards expanded at build time), so out_attrs is complete
	for every route. Legacy knitting matrices may still receive their Colour from
	the route-specific calculation fallback."""
	matrix_names = frappe.get_all(
		"YRP IPD Process Matrix",
		filters={"ipd": ipd.name, "process_name": process_name, "docstatus": ["<", 2]},
		pluck="name",
	)
	if not matrix_names:
		frappe.throw(
			_("No IPD Process Matrix found for IPD {0} / process {1}. Save the IPD to regenerate it.").format(
				ipd.name, process_name
			)
		)

	qty_rows = []
	for name in matrix_names:
		matrix = frappe.get_doc("YRP IPD Process Matrix", name)
		reference_attrs = {}
		if matrix.reference_item_variant:
			reference = frappe.get_cached_doc("Item", matrix.reference_item_variant)
			reference_attrs = {
				row.attribute: _attribute_value(row.attribute_value)
				for row in reference.get("attributes") or []
			}
		for group_index, group in sorted(matrix.get_combinations_grouped().items()):
			out = (group.get("output") or [{}])[0]
			inp = (group.get("input") or [{}])[0]
			out_attrs = out.get("attrs") or {}
			in_attrs = inp.get("attrs") or {}
			label = _group_label(kind, in_attrs, out_attrs)
			section, row_label = _section_and_row_label(in_attrs, out_attrs, label)
			if kind == "knitting" and reference_attrs:
				section = reference_attrs.get(get_colour_attribute())
				row_label = reference_attrs.get(get_dia_attribute()) or label
				label = " · ".join(value for value in (section, row_label) if value)
			inputs = group.get("input") or []
			input_total = sum(flt(row.get("qty")) for row in inputs) or 1
			qty_rows.append(
				{
					"key": f"{name}:{group_index}",
					"label": label,
					"output_item": matrix.output_item or ipd.item,
					"output_uom": out.get("uom")
					or frappe.db.get_value("Item", matrix.output_item or ipd.item, "stock_uom"),
					# section/row_label split the label for the popup's colour-section
					# layout; `label` itself stays untouched (server API compat).
					"section": section,
					"row_label": row_label,
					"out_attrs": out_attrs,
					# input-side attrs carry (from_dia, colour) for compacting and
					# (dia, from_colour) for dyeing — availability is keyed on them.
					"in_attrs": in_attrs,
					"reference_item_variant": matrix.reference_item_variant,
					"target_attrs": reference_attrs,
					"output_qty": flt(out.get("qty")) or 1,
					"input_specs": [
						{
							"item": row.get("item") or matrix.input_item or ipd.item,
							"attrs": row.get("attrs") or {},
							"qty": flt(row.get("qty")),
							"uom": row.get("uom"),
							"wastage_pct": flt(row.get("wastage_pct")),
						}
						for row in inputs
					],
					"knitting_inputs": (
						_knitting_input_options(matrix, group, ipd, flt(out.get("qty")) or 1)
						if kind == "knitting"
						else []
					),
					"yarns": [
						{
							"yarn_item": row.get("item") or matrix.input_item,
							"ratio": flt(row.get("qty")) / input_total * 100,
						}
						for row in inputs
					]
					if kind == "knitting"
					else [],
				}
			)
	return qty_rows


def _knitting_input_options(matrix, group, ipd, output_qty):
	"""Expose each matrix-valid physical yarn once for operator quantities."""
	output_qty = flt(output_qty)
	if output_qty <= 0:
		return []
	options = []
	by_identity = {}
	for row in group.get("input") or []:
		item = row.get("item") or matrix.input_item or ipd.item
		attrs = dict(row.get("attrs") or {})
		uom = row.get("uom") or frappe.db.get_value("Item", item, "stock_uom")
		identity = (item, tuple(sorted(attrs.items())), uom)
		option = by_identity.get(identity)
		if option is None:
			option = {
				"key": f"input:{len(options)}",
				"item": item,
				"attrs": attrs,
				"uom": uom,
				"qty_per_output": 0.0,
			}
			by_identity[identity] = option
			options.append(option)
		option["qty_per_output"] += (
			flt(row.get("qty"))
			* (1 + flt(row.get("wastage_pct")) / 100.0)
			/ output_qty
		)
	for option in options:
		option["qty_per_output"] = flt(option["qty_per_output"], 6)
	return options


def _hydrate_knitting_execution_defaults(qty_rows, wo):
	"""Restore an untransacted Work Order's saved manual yarn/cloth contract."""
	output_by_reference = {}
	secondary_by_reference = {}
	for row in wo.get("receivables") or []:
		fabric_type = row.get("fabric_type") or ""
		total_qty = flt(row.get("qty"))
		total_secondary = flt(row.get("secondary_qty"))
		for reference, qty in get_reference_allocations(row, total_qty).items():
			key = (reference, fabric_type)
			output_by_reference[key] = output_by_reference.get(key, 0) + flt(qty)
			if total_secondary and total_qty:
				secondary_by_reference[key] = secondary_by_reference.get(key, 0) + flt(
					total_secondary * flt(qty) / total_qty
				)

	input_by_reference_and_variant = {}
	input_references = set()
	item_templates = {}
	for row in wo.get("deliverables") or []:
		if not row.get("is_calculated") or not row.get("item_variant"):
			continue
		item = item_templates.get(row.item_variant)
		if item is None:
			item = (
				frappe.db.get_value("Item", row.item_variant, "variant_of")
				or row.item_variant
			)
			item_templates[row.item_variant] = item
		attrs = frozenset(_variant_attrs(row.item_variant).items())
		for reference, qty in get_reference_allocations(row, row.get("qty")).items():
			input_references.add(reference)
			key = (reference, item, attrs)
			input_by_reference_and_variant[key] = (
				input_by_reference_and_variant.get(key, 0) + flt(qty)
			)

	rows_per_reference = {}
	for qty_row in qty_rows:
		ref = qty_row.get("reference_item_variant")
		if ref:
			rows_per_reference[ref] = rows_per_reference.get(ref, 0) + 1

	for qty_row in qty_rows:
		reference = qty_row.get("reference_item_variant")
		fabric_type = qty_row.get("fabric_type") or ""
		exact_key = (reference, fabric_type)
		legacy_key = (reference, "")
		if reference and exact_key in output_by_reference:
			matched_key = exact_key
		elif reference and legacy_key in output_by_reference and rows_per_reference.get(reference, 1) == 1:
			matched_key = legacy_key
		else:
			matched_key = None
		qty_row["is_saved"] = bool(matched_key)
		if matched_key:
			qty_row["prefill"] = flt(output_by_reference[matched_key], 3)
			qty_row["secondary_prefill"] = flt(secondary_by_reference.get(matched_key), 3)
		for option in qty_row.get("knitting_inputs") or []:
			declared = set(_item_attribute_names(option["item"]))
			attrs = frozenset(
				(key, value)
				for key, value in (option.get("attrs") or {}).items()
				if key in declared and value
			)
			saved_key = (reference, option["item"], attrs)
			if reference in input_references and rows_per_reference.get(reference, 1) == 1:
				option["prefill"] = flt(input_by_reference_and_variant.get(saved_key), 3)
			else:
				option["prefill"] = flt(
					flt(qty_row.get("prefill")) * flt(option.get("qty_per_output")),
					3,
				)


def _validated_manual_knitting_inputs(line, matrix, group, ipd):
	"""Accept quantities only for opaque input options derived from the matrix."""
	submitted = line.get("inputs")
	if not isinstance(submitted, list):
		frappe.throw(_("Knitting yarn inputs must be a list."))
	out = (group.get("output") or [{}])[0]
	allowed = {
		row["key"]: row
		for row in _knitting_input_options(
			matrix, group, ipd, flt(out.get("qty")) or 1
		)
	}
	result = []
	seen = set()
	for row in submitted:
		key = row.get("key")
		if key in seen:
			frappe.throw(_("Duplicate knitting yarn input {0}.").format(key or ""))
		seen.add(key)
		option = allowed.get(key)
		if not option:
			frappe.throw(
				_("Yarn input {0} is not generated by this IPD matrix — reopen Calculate.").format(
					key or ""
				)
			)
		qty = flt(row.get("qty"))
		if qty < 0:
			frappe.throw(_("Knitting yarn quantity cannot be negative."))
		if qty <= 0:
			continue
		result.append(
			{
				**option,
				"item_variant": _resolve_variant(option["item"], option.get("attrs") or {}),
				"qty": qty,
			}
		)
	if not result:
		frappe.throw(
			_("Enter at least one yarn deliverable quantity for every knitting receivable.")
		)
	return result


def _identity_qty_rows(ipd, treated_item, identity_row=None):
	"""No-conversion process (e.g. Washing): one qty row per variant combo of
	the treated item. Deliverable = receivable, so out_attrs is the full
	variant spec.

	PRIMARY derivation: the actual state of every finished route at this step,
	including routes that bypass a preceding transformation. Without exact
	routes, use the last transforming step's distinct output combinations.
	FALLBACK to the IPD-wide union when the position is
	unknowable (legacy tab row without a sequence), there is no prior
	transforming step / matrix, or the prior step's output doesn't line up with
	the treated item. Both the popup and calculate's allowed-set validation call
	this same function, so entry and acceptance always agree."""
	declared = _item_attribute_names(treated_item)

	# An identity process on a NON-IPD item (e.g. the yarn) can only be 1:1 on
	# the item itself — the IPD's dia/colour values describe the CLOTH, and
	# stamping them onto another item would mint wrong variants.
	if treated_item != ipd.item and declared:
		frappe.throw(
			_(
				"IPD {0}: identity process on {1} needs an attribute-less item — its attributes "
				"({2}) cannot be derived from this IPD."
			).format(ipd.name, treated_item, ", ".join(declared))
		)
	unsupported = [a for a in declared if a not in (get_dia_attribute(), get_colour_attribute())]
	if unsupported:
		frappe.throw(
			_(
				"IPD {0}: cannot derive values for attribute(s) {1} of {2} — identity processes "
				"support Dia/Colour items only."
			).format(ipd.name, ", ".join(unsupported), treated_item)
		)

	combo_rows = _identity_combos_from_prev_step(ipd, treated_item, identity_row, declared)
	if combo_rows is None:
		has_dia = get_dia_attribute() in declared
		has_colour = get_colour_attribute() in declared
		# UNION derivation: without a chain position, offer every dia/colour the
		# IPD knows (extra rows are harmless blanks; missing rows are a hard stop).
		dias = _identity_attr_values(ipd, get_dia_attribute()) if has_dia else []
		colours = _identity_attr_values(ipd, get_colour_attribute()) if has_colour else []
		if (has_dia and not dias) or (has_colour and not colours):
			frappe.throw(
				_(
					"IPD {0}: cannot derive the {1} values for {2} — maintain the fabric tabs or "
					"the IPD's attribute mapping values."
				).format(
					ipd.name,
					get_dia_attribute() if (has_dia and not dias) else get_colour_attribute(),
					treated_item,
				)
			)

		if dias and colours:
			combos = [{get_dia_attribute(): d, get_colour_attribute(): c} for d in dias for c in colours]
		elif dias:
			combos = [{get_dia_attribute(): d} for d in dias]
		elif colours:
			combos = [{get_colour_attribute(): c} for c in colours]
		else:
			combos = [{}]
		combo_rows = [{"attrs": combo, "reference_item_variant": None} for combo in combos]

	# Floor-friendly order: colour groups together, dias numerically inside.
	combo_rows.sort(
		key=lambda row: (
			(row.get("attrs") or {}).get(get_colour_attribute()) or "",
			_dia_sort_key((row.get("attrs") or {}).get(get_dia_attribute())),
			row.get("reference_item_variant") or "",
		)
	)

	rows = []
	for i, combo_row in enumerate(combo_rows):
		combo = _ordered_combo(combo_row.get("attrs") or {})
		reference = combo_row.get("reference_item_variant")
		target_attrs = _variant_attrs(reference) if reference else dict(combo)
		label = " · ".join(v or "?" for v in combo.values()) or treated_item
		section, row_label = _section_and_row_label(combo, combo, label)
		if reference and target_attrs != combo:
			physical_colour = combo.get(get_colour_attribute()) or "?"
			target_colour = target_attrs.get(get_colour_attribute()) or "?"
			section = _("{0} · for finished {1}").format(physical_colour, target_colour)
			physical_dia = combo.get(get_dia_attribute())
			target_dia = target_attrs.get(get_dia_attribute())
			if physical_dia and target_dia and physical_dia != target_dia:
				row_label = _("{0} · finished {1}").format(physical_dia, target_dia)
		rows.append(
			{
				"key": f"identity:{i}",
				"label": label,
				"section": section,
				"row_label": row_label,
				"out_attrs": combo,
				"in_attrs": combo,
				"reference_item_variant": reference,
				"target_attrs": target_attrs,
				"output_qty": 1,
				"input_specs": [
					{
						"item": treated_item,
						"attrs": combo,
						"qty": 1,
						"uom": frappe.db.get_value("Item", treated_item, "stock_uom"),
					}
				],
			}
		)
	return rows


def _identity_combos_from_prev_step(ipd, treated_item, identity_row, declared):
	"""Route states at this step, or legacy predecessor matrix combinations.

	Looking only at the previous matrix loses routes that bypass that process
	(e.g. already-coloured knitting output skips Dyeing but still needs Washing).
	Transforming = the row changes something (a Change /
	Introduce / Consume mapping, or an item-changing conversion) — a Pin-only
	or mapping-less identity sibling is transparent and never wins the slot."""
	from essdee_yrp.fabric_ipd import (
		_solve_authored_fabric_routes,
		get_fabric_process_rows,
	)

	sequence = identity_row.get("sequence") if identity_row is not None else None
	if sequence is None:
		return None  # legacy ipd_processes row — no chain position

	process_rows = get_fabric_process_rows(ipd)
	if ipd.get("fabric_routes") and treated_item == ipd.item:
		combos, seen = [], set()
		for route in ipd.fabric_routes:
			for path in _solve_authored_fabric_routes(ipd, process_rows, route, managed={}):
				for part in path:
					row = part["row"]
					if flt(row.get("sequence")) != flt(sequence) or row.get(
						"fabric_process"
					) != identity_row.get("fabric_process"):
						continue
					state = part["before"]
					attrs = state.get("attrs") or {}
					if state.get("item") != treated_item or set(attrs) != set(declared):
						continue
					reference = _resolve_variant(
						ipd.item,
						{
							get_dia_attribute(): _attribute_value(route.finished_dia),
							get_colour_attribute(): _attribute_value(route.finished_colour),
						},
					)
					key = (reference, frozenset(attrs.items()))
					if key not in seen:
						seen.add(key)
						combos.append({"attrs": dict(attrs), "reference_item_variant": reference})
		return combos

	prior = [
		row
		for row in process_rows  # already sequence-ordered
		if flt(row.get("sequence")) < flt(sequence) and _is_transforming_row(row)
	]
	if not prior:
		return None
	prev = prior[-1]

	matrix_names = frappe.get_all(
		"YRP IPD Process Matrix",
		filters={"ipd": ipd.name, "process_name": prev.get("fabric_process"), "docstatus": ["<", 2]},
		pluck="name",
	)
	combos, seen = [], set()
	for name in matrix_names:
		matrix = frappe.get_doc("YRP IPD Process Matrix", name)
		if (matrix.output_item or ipd.item) != treated_item:
			continue  # the prior step produces a different item — not our input
		for _group_index, group in sorted(matrix.get_combinations_grouped().items()):
			for out in group.get("output") or []:
				attrs = out.get("attrs") or {}
				if set(attrs) != set(declared):
					# e.g. Washing straight after Knitting: knitting outputs carry
					# Dia only (Colour merged at calc) — the combos would mint
					# colour-less variants. Union fallback is the safe answer.
					return None
				key = (matrix.reference_item_variant or "", frozenset(attrs.items()))
				if key not in seen:
					seen.add(key)
					combos.append(
						{
							"attrs": dict(attrs),
							"reference_item_variant": matrix.reference_item_variant,
						}
					)
	return combos or None


def _is_transforming_row(row):
	if any(m.get("role") in ("Change", "Introduce", "Consume") for m in row.get("value_mappings") or []):
		return True
	in_item, out_item = row.get("input_item"), row.get("output_item")
	return bool(in_item and out_item and in_item != out_item)


def _dia_sort_key(value):
	"""Numeric-first Dia ordering: parse the leading float ("16.25 Dia" -> 16.25);
	non-numeric values sort last, by string."""
	match = re.match(r"\s*(\d+(?:\.\d+)?)", str(value or ""))
	if match:
		return (0, float(match.group(1)), str(value))
	return (1, 0.0, str(value or ""))


def _ordered_combo(attrs):
	"""Stable display order for a variant combo: Dia, then Colour, then the rest
	alphabetically — keeps identity labels ("14 Dia · Black") byte-identical to
	the pre-fix union derivation."""
	rank = {get_dia_attribute(): 0, get_colour_attribute(): 1}
	return {a: attrs[a] for a in sorted(attrs, key=lambda a: (rank.get(a, 2), a))}


def _identity_attr_values(ipd, attribute):
	"""Union of every value the IPD's fabric processes mention for `attribute`
	(the generic mappings' from/to values, which the adapter also synthesizes from
	the legacy tabs), falling back to the IPD's attribute-mapping values. Generic
	and tab IPDs both flow through get_fabric_process_rows so the derivation is
	identical for either source."""
	from essdee_yrp.fabric_ipd import get_fabric_process_rows

	values = []
	for row in get_fabric_process_rows(ipd):
		for mapping in row.get("value_mappings") or []:
			if mapping.get("attribute") != attribute:
				continue
			for value in (mapping.get("from_value"), mapping.get("to_value")):
				if value:
					values.append(value)
	if not values:
		values = get_ipd_attribute_values(ipd, attribute)
	return list(dict.fromkeys(values))


def _group_label(kind, in_attrs, out_attrs):
	if kind == "knitting":
		return out_attrs.get(get_dia_attribute()) or "?"
	if kind == "conversion":
		# One rule per group: consumed combo -> produced combo (the two sides carry
		# different attribute vocabularies — Consume/Introduce). A pair identical
		# on BOTH sides is noise for the floor user and drops off the LEFT:
		# knitting's "Navy → Navy · 14 Dia" reads as "Navy · 14 Dia"; a rule that
		# actually changes the pair ("Greige → Navy") is untouched.
		left_attrs = {a: v for a, v in in_attrs.items() if out_attrs.get(a) != v}
		left = " · ".join(left_attrs.get(a) or "?" for a in sorted(left_attrs))
		right = " · ".join(out_attrs.get(a) or "?" for a in sorted(out_attrs))
		if not right:
			# Consume-only rule (attribute dropped, nothing introduced): the
			# consumed combo alone reads better than a dangling "→ ?".
			return left or "?"
		return f"{left} → {right}" if left else right
	if in_attrs == out_attrs:
		# in-chain identity step: nothing changes — plain variant label
		return " · ".join(v or "?" for v in out_attrs.values()) or "?"
	changed = [a for a in out_attrs if in_attrs.get(a) != out_attrs.get(a)]
	if len(changed) > 1:
		# multi_swap (Dye-Compact): show the full combo transition
		return (
			" · ".join(in_attrs.get(a) or "?" for a in sorted(in_attrs))
			+ " → "
			+ " · ".join(out_attrs.get(a) or "?" for a in sorted(out_attrs))
		)
	if kind == "dyeing":
		dia = out_attrs.get(get_dia_attribute())
		swap = f"{in_attrs.get(get_colour_attribute())} → {out_attrs.get(get_colour_attribute())}"
		return f"{dia}: {swap}" if dia else swap
	colour = out_attrs.get(get_colour_attribute())
	swap = f"{in_attrs.get(get_dia_attribute())} → {out_attrs.get(get_dia_attribute())}"
	return f"{colour}: {swap}" if colour else swap


def _sided_label(in_attrs, out_attrs, attributes):
	"""'<in side> → <out side>' across `attributes` (values joined ' · ' per
	side, attribute names sorted like _group_label). Applies the fix-3 collapse:
	a pair identical on both sides drops off the LEFT so an unchanged value
	shows once. One side empty -> the other side alone; both empty -> None."""
	attributes = sorted(attributes)
	left = " · ".join(
		in_attrs[a] or "?" for a in attributes if a in in_attrs and in_attrs.get(a) != out_attrs.get(a)
	)
	right = " · ".join(out_attrs[a] or "?" for a in attributes if a in out_attrs)
	if left and right:
		return f"{left} → {right}"
	return right or left or None


def _section_and_row_label(in_attrs, out_attrs, label):
	"""Generic Colour/rest split of a qty row's transition for the popup's
	sectioned layout. section = the Colour part (None when neither side carries
	Colour); row_label = the remaining attributes' part (typically Dia), falling
	back to the full label when nothing remains. Derived purely from the attr
	dicts — no process names involved."""
	names = set(in_attrs) | set(out_attrs)
	section = (
		_sided_label(in_attrs, out_attrs, [get_colour_attribute()])
		if get_colour_attribute() in names
		else None
	)
	row_label = _sided_label(in_attrs, out_attrs, names - {get_colour_attribute()})
	return section, row_label or label


def _knit_colour_options(ipd):
	"""Valid physical knitting-output colour choices.

	Generic-aware: these are the Colour values entering the first dyeing
	(Colour-swap) step.  They can differ route by route (Greige, Anthracite
	Melange, ...).  Derived from the generic fabric_processes rows; fall back to
	the recipe colours, then the IPD Colour mapping and finally all Colour values.
	"""
	from essdee_yrp.fabric_program import _greige_colour_options

	options = _greige_colour_options(ipd)
	if options:
		return options
	recipe_colours = [
		_attribute_value(row.colour)
		for row in ipd.get("colour_yarn_recipes") or []
		if row.cloth_item == ipd.item and _attribute_value(row.colour)
	]
	if recipe_colours:
		return list(dict.fromkeys(recipe_colours))
	values = get_ipd_attribute_values(ipd, get_colour_attribute())
	if values:
		return values
	from yrp.yrp.doctype.yrp_item.yrp_item import get_global_attribute_values

	return get_global_attribute_values(get_colour_attribute())


@frappe.whitelist()
def get_lot_fabric_items(lot):
	"""Cloth items on the Lot's fabric table — used by the WO form to filter
	the Item link for cloth processes (client get_list can't query child tables)."""
	lot_doc = frappe.get_doc("SD YRP Lot", lot)
	lot_doc.check_permission("read")
	return sorted({f.cloth_item for f in lot_doc.get("lot_fabric_details") or [] if f.cloth_item})


@frappe.whitelist()
def get_work_order_selection_context(lot, process_name):
	"""Return the only valid Item/IPD choices for a Work Order header.

	For a cloth process, a Lot fabric row is selectable only when its linked
	cloth IPD actually contains ``process_name``.  For every other process the
	Lot's garment Item/IPD is the single choice. Desk, /web and server-side
	validation all use this response so filtering and derivation cannot drift.
	"""
	return _get_work_order_selection_context(lot, process_name, check_permission=True)


def _get_work_order_selection_context(lot, process_name, check_permission=False):
	if not lot or not process_name:
		return {
			"is_cloth_process": False,
			"process_is_cloth_process": False,
			"options": [],
			"item_options": [],
			"auto_item": None,
			"auto_production_detail": None,
			"is_folding_lot": is_folding_lot(lot),
		}

	lot_doc = frappe.get_doc("SD YRP Lot", lot)
	if check_permission:
		lot_doc.check_permission("read")

	configured_cloth_process = bool(frappe.db.get_value("YRP Process", process_name, "is_cloth_process"))
	cloth_options = []
	for fabric in lot_doc.get("lot_fabric_details") or []:
		if not fabric.cloth_item or not fabric.production_detail:
			continue
		try:
			ipd = frappe.get_cached_doc("YRP Item Production Detail", fabric.production_detail)
			matches_process = bool(
				get_fabric_step(ipd, process_name) or get_identity_process_row(ipd, process_name)
			)
		except frappe.DoesNotExistError:
			# A stale Lot/IPD link (including a Process removed from an older IPD
			# chain) must not break the entire Work Order selector. Skip only that
			# invalid fabric row; valid rows can still be selected and the empty-result
			# warning tells the operator when none remain.
			continue
		if not matches_process:
			continue
		cloth_options.append(
			{
				"item": fabric.cloth_item,
				"production_detail": fabric.production_detail,
				"fabric_row": fabric.name,
			}
		)

	# The IPD chain is authoritative. The Process flag still says that a
	# configured cloth process with no matching IPD must NOT fall through to the
	# garment Item, while older valid IPDs keep working if their flag is stale.
	is_cloth_process = configured_cloth_process or bool(cloth_options)
	options = cloth_options
	if not is_cloth_process:
		if lot_doc.get("item") and lot_doc.get("production_detail"):
			options.append(
				{
					"item": lot_doc.item,
					"production_detail": lot_doc.production_detail,
					"fabric_row": None,
				}
			)

	# Preserve Lot row order while removing accidental duplicate pairs.
	unique_options = []
	seen = set()
	for option in options:
		key = (option["item"], option["production_detail"])
		if key in seen:
			continue
		seen.add(key)
		unique_options.append(option)
	options = unique_options
	item_options = list(dict.fromkeys(option["item"] for option in options))

	return {
		"is_cloth_process": is_cloth_process,
		"process_is_cloth_process": configured_cloth_process,
		"options": options,
		"item_options": item_options,
		# Item selection is always explicit. Production Detail is derived only
		# after the user selects one of the filtered Item options.
		"auto_item": None,
		"auto_production_detail": None,
		"is_folding_lot": bool(lot_doc.get("is_folding_lot")),
	}


def _source_principal(group, matrix, ipd, item_variant):
	"""Resolve the one matrix input represented by an actual source receipt."""
	from essdee_yrp.fabric_source import _matches_input

	variant = {
		"item": frappe.get_cached_value("Item", item_variant, "variant_of") or item_variant,
		"attrs": _variant_attrs(item_variant),
	}
	matches = []
	for index, inp in enumerate(group.get("input") or []):
		spec = {
			"item": inp.get("item") or matrix.input_item or ipd.item,
			"attrs": inp.get("attrs") or {},
		}
		if _matches_input(variant, spec, allow_dia_variance=True):
			matches.append((index, inp))
	if len(matches) != 1:
		frappe.throw(
			_("Source item {0} does not resolve to one matrix input. Reopen Calculate.").format(
				item_variant
			)
		)
	return matches[0]


def _source_variant(line):
	"""Received Item of an actual-Dia line; older clients send it only in the row key."""
	if line.get("source_item_variant"):
		return line["source_item_variant"]
	key, matrix_key = line.get("key") or "", line.get("matrix_key") or ""
	if matrix_key and key.startswith(f"{matrix_key}|"):
		return key[len(matrix_key) + 1 :]
	if "|" in key:
		return key.rsplit("|", 1)[1]
	return None


def _base_matrix_key(line):
	raw = line.get("matrix_key") or line.get("key") or ""
	return str(raw).split("::", 1)[0].split("|", 1)[0]


def _project_actual_dia(group, matrix, ipd, source_variant, out_combo):
	"""Return the matrix input index and output attrs for an actual-Dia source."""
	from essdee_yrp.fabric_source import project_output_attributes

	index, source_input = _source_principal(group, matrix, ipd, source_variant)
	out_attrs = project_output_attributes(
		_variant_attrs(source_variant),
		source_input.get("attrs") or {},
		out_combo.get("attrs") or {},
	)
	return index, out_attrs


@frappe.whitelist()
def calculate_fabric_deliverables(work_order, rows, modified=None, source_process=None):
	"""rows = [{fabric_row, colour?, yarn_qty?, entries: [{out_attrs, qty}]}].

	knitting:   entries = cloth kgs per dia; yarn deliverable computed by the
	            engine via cloth_per_kg_yarn, overridable with yarn_qty.
	dyeing:     entries = kgs per (dia, from->to colour) group, 1:1.
	compacting: entries = kgs per (colour, from->to dia) group, 1:1.
	Each entry carries the matrix group `key` ("<matrix>:<group_index>") the
	popup row came from — group resolution is BY KEY, never by attrs: two legal
	mappings can share identical output attrs (White→Black and Ecru→Black at
	the same dia), and an attrs-based first-match would misroute the quantity
	through the wrong group.

	The entered qty is the OUTPUT program demand. Knitting program excess is already
	included when Build Cloth Programs creates that qty, so Knitting ignores the
	Process default_excess here. Other processes scale RECEIVABLE by their Process
	wastage/excess. The DELIVERABLE (consumed input) is untouched by these values.

	Receivables are minted on the STEP's real output item (matrix.output_item,
	falling back to the Lot's cloth item) in that item's default UOM — a mid-chain
	conversion (grey yarn -> dyed yarn) must receive the DYED YARN, not the cloth.
	For knitting/dyeing/compacting the matrix output_item IS the cloth item, so
	their behaviour is unchanged."""
	rows = frappe.parse_json(rows) if isinstance(rows, str) else rows
	permission_doc = frappe.get_doc("YRP Work Order", work_order)
	permission_doc.check_permission("write")
	_lock_calculation_target(work_order)
	wo = frappe.get_doc("YRP Work Order", work_order)
	wo.check_permission("write")
	_guard_not_modified(wo, modified)
	if wo.docstatus != 0:
		frappe.throw(_("Calculate can only update a draft Work Order."))
	if wo.get("is_rework"):
		frappe.throw(
			_(
				"Rework Work Orders keep the source receipt and return contract created "
				"by Rework. Calculate Fabric Deliverables is not available for rework."
			)
		)
	from essdee_yrp.cloth_execution import is_versioned_cloth_work_order

	versioned_execution = is_versioned_cloth_work_order(wo)
	manual_knitting_process = _is_default_knitting_process(wo.process_name)
	if versioned_execution or manual_knitting_process:
		_guard_untransacted_fabric_calculation(wo)

	lot = _get_lot(wo)
	fabric_rows = {f.name: f for f in _selected_lot_fabrics(wo, lot)}
	all_fabric_rows = {f.name for f in lot.get("lot_fabric_details") or []}
	default_received_type = frappe.db.get_single_value("YRP Stock Settings", "default_received_type")
	if not default_received_type:
		frappe.throw(_("Set Default Received Type in YRP Stock Settings first."))

	# Knitting excess is already baked into the Lot program. Ignore the Process
	# default_excess for that step so it is never added twice. Other processes
	# retain their existing receivable wastage/excess calculation.
	proc = (
		frappe.get_cached_value(
			"YRP Process", wo.process_name, ["default_wastage", "default_excess"], as_dict=True
		)
		or {}
	)
	recv_wastage = flt(proc.get("default_wastage"))
	process_excess = flt(proc.get("default_excess"))

	deliverables, receivables = [], []
	selected_source = None
	matrix_cache = {}
	uom_cache = {}

	def _default_uom(item):
		if item not in uom_cache:
			uom_cache[item] = frappe.db.get_value("Item", item, "stock_uom")
		return uom_cache[item]

	for entry in rows:
		fabric = fabric_rows.get(entry.get("fabric_row"))
		if not fabric:
			if entry.get("fabric_row") in all_fabric_rows:
				frappe.throw(
					_("Lot fabric row {0} is not selected on this Work Order.").format(
						entry.get("fabric_row")
					)
				)
			frappe.throw(_("Unknown Lot fabric row {0}.").format(entry.get("fabric_row")))
		ipd = frappe.get_cached_doc("YRP Item Production Detail", fabric.production_detail)
		from essdee_yrp.fabric_source import get_source_process_options, resolve_source_process

		source_options = get_source_process_options(ipd, wo.process_name)
		if source_options and not source_process:
			frappe.throw(
				_(
					"Process {0} must use submitted stock from an earlier fabric process. "
					"Reopen Calculate to refresh its source GRNs."
				).format(wo.process_name)
			)
		keyed_contract = versioned_execution and not source_process
		if source_process:
			selected_source = resolve_source_process(ipd, wo.process_name, source_process)
			route = get_supported_execution_route(ipd)
			keyed_contract = bool(
				route and wo.process_name in {step["process_name"] for step in route.values()}
			)
		kind = _step_kind(ipd, get_fabric_step(ipd, wo.process_name))
		identity_row = get_identity_process_row(ipd, wo.process_name) if kind == "identity" else None
		if not kind:
			identity_row = get_identity_process_row(ipd, wo.process_name)
			if identity_row:
				kind = "identity"
		if not kind:
			frappe.throw(_("{0} is not a fabric process on IPD {1}.").format(wo.process_name, ipd.name))
		recv_excess = 0 if kind == "knitting" else process_excess
		recv_factor = 1 - recv_wastage / 100.0 + recv_excess / 100.0
		if recv_factor <= 0:
			frappe.throw(
				_(
					"Process {0}: wastage {1}% / excess {2}% give a non-positive "
					"receivable factor ({3}). Check the Process percentages."
				).format(wo.process_name, recv_wastage, recv_excess, flt(recv_factor, 4))
			)

		if kind == "identity":
			# No conversion: deliverable = receivable, same variant, same qty.
			# out_attrs are client-sent: accept only combos this IPD derives.
			treated_item = (identity_row.get("process_item") if identity_row else None) or fabric.cloth_item
			treated_uom = frappe.db.get_value("Item", treated_item, "stock_uom")
			treated_secondary_uom = _item_secondary_uom(treated_item)
			identity_rows = _identity_qty_rows(ipd, treated_item, identity_row)
			allowed_by_key = {row["key"]: row for row in identity_rows}
			allowed_by_attrs = {}
			for row in identity_rows:
				allowed_by_attrs.setdefault(frozenset((row.get("out_attrs") or {}).items()), []).append(row)
			identity_bom_demands = []
			for line in entry.get("entries") or []:
				qty = flt(line.get("qty"))
				if qty < 0:
					frappe.throw(_("Receivable quantity cannot be negative."))
				if qty <= 0:
					continue
				secondary_qty = flt(line.get("secondary_qty"))
				if secondary_qty < 0:
					frappe.throw(_("Secondary quantity cannot be negative."))
				fabric_type = cstr(line.get("fabric_type") or "").strip() or None
				matrix_key = _base_matrix_key(line)
				out_attrs = dict(line.get("out_attrs") or {})
				identity_qty_row = allowed_by_key.get(matrix_key)
				if not identity_qty_row:
					matches = allowed_by_attrs.get(frozenset(out_attrs.items())) or []
					identity_qty_row = matches[0] if len(matches) == 1 else None
				if not identity_qty_row:
					frappe.throw(
						_("Combination {0} is not derived from IPD {1} — reopen the Calculate popup.").format(
							out_attrs or treated_item, ipd.name
						)
					)
				reference = identity_qty_row.get("reference_item_variant")
				source_variant = _source_variant(line) if source_process else None
				if source_variant:
					input_variant = source_variant
					out_attrs = _variant_attrs(source_variant)
				else:
					input_variant = _resolve_variant(treated_item, out_attrs)
				output_variant = input_variant
				principal = {
					"item_variant": input_variant,
					"qty": qty,
					"uom": treated_uom,
					"pending_quantity": qty,
					"received_type": default_received_type,
					"is_calculated": 1,
					"fabric_reference_variant": reference,
				}
				if fabric_type:
					principal["fabric_type"] = fabric_type
				if secondary_qty > 0 and treated_secondary_uom:
					principal["secondary_qty"] = flt(secondary_qty, 3)
					principal["secondary_uom"] = treated_secondary_uom
				deliverables.append(principal)
				recv_qty = flt(qty * recv_factor, 3)
				receivable = {
					"item_variant": output_variant,
					"qty": recv_qty,
					"uom": treated_uom,
					"pending_quantity": recv_qty,
					"fabric_reference_variant": reference,
				}
				if fabric_type:
					receivable["fabric_type"] = fabric_type
				if secondary_qty > 0 and treated_secondary_uom:
					receivable["secondary_qty"] = flt(secondary_qty, 3)
					receivable["secondary_uom"] = treated_secondary_uom
				receivables.append(receivable)
				identity_bom_demands.append(
					{
						"attrs": out_attrs,
						"qty": qty,
						"reference_item_variant": reference or output_variant,
					}
				)
			_append_bom_deliverables(
				deliverables,
				ipd,
				wo.process_name,
				identity_bom_demands,
				default_received_type,
			)
			continue

		has_colour = _item_has_attribute(fabric.cloth_item, get_colour_attribute())
		colour = _attribute_value(entry.get("colour"))
		valid_colours = None
		if kind == "knitting":
			if not ((_knitting_row(ipd, wo.process_name) or {}).get("input_item") or ipd.get("yarn_item")):
				frappe.throw(_("Set the Yarn (Knitting input item) on IPD {0} first.").format(ipd.name))
			# colours are client-sent (entry-level for old payloads, line-level
			# for multi-colour knitting) — enforce the same restriction the UI
			# shows (greige = dyeing from-colours), else a crafted call could
			# mint variants that poison the (dia, colour) tracking keys
			valid_colours = set(_knit_colour_options(ipd))

		# Aggregate scaled inputs by variant; receivables per entered row.
		aggregated = {}
		fabric_receivables = []
		bom_demands = []
		entry_uses_manual_inputs = False
		for line in entry.get("entries") or []:
			qty = flt(line.get("qty"))
			if qty < 0:
				frappe.throw(_("Receivable quantity cannot be negative."))
			if qty <= 0:
				if any(flt(row.get("qty")) > 0 for row in line.get("inputs") or []):
					frappe.throw(
						_("Enter the expected knitting receivable quantity for every yarn delivery.")
					)
				continue
			line_colour = _attribute_value(line.get("colour")) or colour
			fabric_type = cstr(line.get("fabric_type") or "").strip() or None
			secondary_qty = flt(line.get("secondary_qty"))
			if secondary_qty < 0:
				frappe.throw(_("Secondary quantity cannot be negative."))
			matrix_key = _base_matrix_key(line)
			matrix, group = _resolve_matrix_group(matrix_cache, matrix_key, ipd, wo.process_name)
			if kind == "knitting" and has_colour:
				if matrix.reference_item_variant:
					reference = frappe.get_cached_doc("Item", matrix.reference_item_variant)
					target_attrs = {
						row.attribute: _attribute_value(row.attribute_value)
						for row in reference.get("attributes") or []
					}
					expected_colour = get_knitting_output_colour(
						ipd,
						target_attrs.get(get_colour_attribute()),
						target_attrs.get(get_dia_attribute()),
					)
					if line_colour and line_colour != expected_colour:
						frappe.throw(
							_(
								"Knitting route {0} / {1} must receive colour {2}, "
								"not {3}. Reopen the Calculate popup."
							).format(
								target_attrs.get(get_colour_attribute()),
								target_attrs.get(get_dia_attribute()),
								expected_colour,
								line_colour,
							)
						)
					line_colour = expected_colour
				if not line_colour:
					frappe.throw(_("Select the cloth Colour for {0}.").format(fabric.cloth_item))
				if line_colour not in valid_colours:
					frappe.throw(
						_("{0} is not a valid knitting-output colour for IPD {1}.").format(
							line_colour, ipd.name
						)
					)
			reference_item_variant = matrix.reference_item_variant
			out_combo = (group.get("output") or [{}])[0]
			out_qty = flt(out_combo.get("qty"))
			if out_qty <= 0:
				frappe.throw(_("Matrix group {0} has no positive output quantity.").format(line.get("key")))
			scale = qty / out_qty
			out_attrs = dict(out_combo.get("attrs") or {})
			if kind == "knitting" and line_colour and has_colour:
				out_attrs[get_colour_attribute()] = line_colour
			recv_item = matrix.output_item or fabric.cloth_item
			# Route ownership follows the planned matrix/Cloth Program Item. Exact
			# source projection may replace Dia in ``out_attrs`` with the physical
			# Actual Dia, but that must not rewrite the route reference itself.
			if not reference_item_variant:
				reference_item_variant = _resolve_variant(recv_item, out_attrs)
			source_input_index = None
			source_variant = None
			execution_key = None
			parameters = None
			if source_process and _source_variant(line):
				source_variant = _source_variant(line)
				source_input_index, out_attrs = _project_actual_dia(
					group, matrix, ipd, source_variant, out_combo
				)
			if keyed_contract:
				execution_key = _fabric_execution_key(
					fabric.name,
					matrix_key,
					reference_item_variant,
					line_colour,
					*([fabric_type] if fabric_type else []),
					*([source_variant] if source_variant else []),
				)
				parameters = _execution_parameters(execution_key, matrix_key)
			reference_attrs = _variant_attrs(reference_item_variant) if reference_item_variant else out_attrs
			bom_demands.append(
				{
					"attrs": reference_attrs,
					"qty": qty,
					"reference_item_variant": reference_item_variant,
					"additional_parameters": (
						_execution_parameters(execution_key, matrix_key)
						if parameters
						else None
					),
				}
			)

			manual_inputs = None
			if manual_knitting_process and "inputs" in line:
				manual_inputs = _validated_manual_knitting_inputs(line, matrix, group, ipd)
				entry_uses_manual_inputs = True

			if manual_inputs is not None:
				for inp in manual_inputs:
					key = (
						inp["item_variant"],
						inp.get("uom"),
						reference_item_variant or "",
						execution_key or "",
						"",
					)
					aggregated.setdefault(
						key,
						{
							"item": inp["item"],
							"qty": 0.0,
							"secondary_qty": 0.0,
							"secondary_uom": None,
							"additional_parameters": parameters,
						},
					)
					aggregated[key]["qty"] += flt(inp["qty"])
			else:
				for input_index, inp in enumerate(group.get("input") or []):
					input_item = inp.get("item") or matrix.input_item or ipd.item
					inp_qty = flt(inp.get("qty")) * scale * (
						1 + flt(inp.get("wastage_pct")) / 100.0
					)
					if source_variant and input_index == source_input_index:
						variant = source_variant
					else:
						variant = _resolve_variant(input_item, inp.get("attrs") or {})
					is_cloth_input = input_item == fabric.cloth_item and kind != "knitting"
					input_fabric_type = (fabric_type or "") if is_cloth_input else ""
					input_secondary_uom = _item_secondary_uom(input_item) if is_cloth_input else ""
					key = (
						variant,
						inp.get("uom"),
						reference_item_variant or "",
						execution_key or "",
						input_fabric_type,
					)
					aggregated.setdefault(
						key,
						{
							"item": input_item,
							"qty": 0.0,
							"secondary_qty": 0.0,
							"secondary_uom": input_secondary_uom or None,
							"additional_parameters": parameters,
						},
					)
					aggregated[key]["qty"] += inp_qty
					if is_cloth_input and secondary_qty > 0 and input_secondary_uom:
						aggregated[key]["secondary_qty"] += secondary_qty

			# The receivable is the STEP's output item (a mid-chain conversion —
			# grey yarn -> dyed yarn — produces the dyed yarn, NOT the Lot's cloth).
			# For knitting/dyeing/compacting matrices output_item IS the cloth item.
			recv_qty = flt(qty * recv_factor, 3)
			recv_secondary_uom = _item_secondary_uom(recv_item)
			receivable = {
				"item_variant": _resolve_variant(recv_item, out_attrs),
				"qty": recv_qty,
				"uom": _default_uom(recv_item),
				"pending_quantity": recv_qty,
				"fabric_reference_variant": reference_item_variant,
			}
			if fabric_type:
				receivable["fabric_type"] = fabric_type
			if secondary_qty > 0 and recv_secondary_uom:
				receivable["secondary_qty"] = flt(secondary_qty, 3)
				receivable["secondary_uom"] = recv_secondary_uom
			if parameters:
				receivable["additional_parameters"] = parameters
			fabric_receivables.append(receivable)
		if not fabric_receivables:
			continue

		# Knitting: the popup's editable yarn figure overrides the computed
		# input. Valid while knitting matrices have exactly ONE resolved input
		# variant; with more inputs the override is ignored.
		yarn_override = flt(entry.get("yarn_qty"))
		if (
			kind == "knitting"
			and not entry_uses_manual_inputs
			and yarn_override > 0
			and len(aggregated) == 1
		):
			next(iter(aggregated.values()))["qty"] = yarn_override

		for (
			variant,
			uom,
			reference_item_variant,
			_execution_key_value,
			input_fabric_type,
		), data in aggregated.items():
			qty = flt(data["qty"], 3)
			principal = {
				"item_variant": variant,
				"qty": qty,
				"uom": uom or _default_uom(data["item"]),
				"pending_quantity": qty,
				"received_type": default_received_type,
				"is_calculated": 1,
				"fabric_reference_variant": reference_item_variant or None,
			}
			if input_fabric_type:
				principal["fabric_type"] = input_fabric_type
			if flt(data.get("secondary_qty")) > 0 and data.get("secondary_uom"):
				principal["secondary_qty"] = flt(data["secondary_qty"], 3)
				principal["secondary_uom"] = data["secondary_uom"]
			if data.get("additional_parameters"):
				principal["additional_parameters"] = data["additional_parameters"]
			deliverables.append(principal)

		# Item BOM rows are process consumables in addition to the matrix's
		# principal input. Calculate them per finished-route demand so hidden
		# allocation metadata remains available when several routes consolidate
		# into one physical Work Order Deliverable row.
		_append_bom_deliverables(
			deliverables,
			ipd,
			wo.process_name,
			bom_demands,
			default_received_type,
		)
		receivables.extend(fabric_receivables)

	if not deliverables:
		frappe.throw(_("Enter a quantity greater than zero for at least one row."))

	return _save_calculated_fabric_rows(wo, deliverables, receivables, selected_source=selected_source)


def _save_calculated_fabric_rows(wo, deliverables, receivables, *, selected_source):
	"""Normalize, consolidate, and persist calculated Work Order rows."""
	# Base YRP now treats transaction UOM as Item master data. Preserve the
	# engine's physical stock quantity before Work Order validation overwrites
	# each row's UOM (for example, 20 Pieces -> 2 Boxes at factor 10).
	_normalize_generated_uom_rows(deliverables)
	_normalize_generated_uom_rows(receivables)
	if selected_source:
		wo.cloth_execution_version = 0

	from essdee_yrp.cloth_execution import is_versioned_cloth_work_order

	consolidate_rows = (
		_consolidate_default_knitting_rows
		if is_versioned_cloth_work_order(wo) and _is_default_knitting_process(wo.process_name)
		else _consolidate_fabric_rows
	)
	deliverables = consolidate_rows(deliverables, "YRP Work Order Deliverables")
	receivables = consolidate_rows(receivables, "YRP Work Order Receivables")

	# Every calculated row is its OWN logical row for the Vue item editors —
	# group_items_for_ui buckets by row_index, and rows without one collapse
	# into a single rendered entry (the "only one dia shows" bug). The "fc-"
	# prefix keeps them clear of manual rows' numeric indices.
	for i, row in enumerate(deliverables):
		row["table_index"] = 0
		row["row_index"] = f"fc-{i}"
	for i, row in enumerate(receivables):
		row["table_index"] = 0
		row["row_index"] = f"fc-{i}"

	# Idempotent rewrite: drop prior calculated deliverables,
	# replace receivables wholesale, clear the grouped-JSON so sync_vue_item_details
	# doesn't resurrect stale rows.
	kept = [d for d in wo.get("deliverables") or [] if not d.get("is_calculated")]
	wo.set("deliverables", kept)
	for d in deliverables:
		wo.append("deliverables", d)
	wo.set("receivables", [])
	for r in receivables:
		wo.append("receivables", r)
	wo.deliverable_details = ""
	wo.receivable_details = ""
	if wo.meta.get_field("fabric_source_process"):
		wo.fabric_source_process = selected_source["process_name"] if selected_source else None
	if wo.meta.get_field("fabric_source_process_step"):
		wo.fabric_source_process_step = selected_source["value"] if selected_source else None
	wo.flags.essdee_fabric_calculate = True
	wo.save()

	return {"deliverables": len(deliverables), "receivables": len(receivables)}


def _normalize_generated_uom_rows(rows):
	from yrp.stock.uom import resolve_item_uom
	from yrp.stock.utils import get_conversion_factor

	for row in rows or []:
		item_variant = row.get("item_variant")
		if not item_variant:
			continue
		authoritative = resolve_item_uom(item_variant)
		source_uom = row.get("uom") or authoritative.stock_uom
		source = get_conversion_factor(item_variant, source_uom)
		source_factor = flt(source.get("conversion_factor")) or 1
		target_factor = flt(authoritative.conversion_factor) or 1
		for fieldname in (
			"qty",
			"pending_quantity",
			"stock_update",
			"cancelled_quantity",
		):
			if fieldname in row:
				row[fieldname] = flt(
					flt(row.get(fieldname)) * source_factor / target_factor,
					6,
				)
		row["uom"] = authoritative.uom


def _append_bom_deliverables(
	deliverables,
	ipd,
	process_name,
	demands,
	default_received_type,
):
	"""Append Item BOM requirements using the same per-route demand contract."""
	from yrp.yrp.utils.ipd_engine import get_consumables

	for demand in demands:
		for bom_row in get_consumables(
			ipd.name,
			demand["qty"],
			variants=[{"attrs": demand["attrs"], "qty": demand["qty"]}],
			process_name=process_name,
		):
			bom_item = bom_row.get("item")
			if not bom_item or flt(bom_row.get("qty")) <= 0:
				continue
			deliverables.append(
				{
					"item_variant": _resolve_variant(bom_item, bom_row.get("attrs") or {}),
					"qty": flt(bom_row.get("qty"), 3),
					"uom": bom_row.get("uom") or frappe.db.get_value("Item", bom_item, "stock_uom"),
					"pending_quantity": flt(bom_row.get("qty"), 3),
					"received_type": default_received_type,
					"is_calculated": 1,
					"fabric_reference_variant": (demand.get("reference_item_variant") or None),
					"additional_parameters": demand.get("additional_parameters"),
				}
			)


def _resolve_matrix_group(matrix_cache, key, ipd, process_name):
	"""Resolve "<matrix>:<group_index>" and verify the matrix really belongs to
	this IPD + process — the key comes from the client."""
	if not key or ":" not in str(key):
		frappe.throw(_("Missing matrix group key on a calculation row."))
	if str(key).startswith("identity:"):
		# The IPD changed between popup open and Calculate (identity -> tab).
		frappe.throw(_("The IPD's processes changed — reopen the Calculate popup."))
	matrix_name, group_index = str(key).rsplit(":", 1)
	if not group_index.isdigit():
		frappe.throw(_("Malformed matrix group key {0} — reopen the Calculate popup.").format(key))
	if matrix_name not in matrix_cache:
		try:
			matrix = frappe.get_doc("YRP IPD Process Matrix", matrix_name)
		except frappe.DoesNotExistError:
			# the IPD was re-saved between popup open and Calculate — matrices
			# are wiped and rebuilt under new names on every IPD save
			frappe.throw(_("The IPD's matrices changed — reopen the Calculate popup."))
		matrix_cache[matrix_name] = (matrix, matrix.get_combinations_grouped())
	matrix, groups = matrix_cache[matrix_name]
	if matrix.ipd != ipd.name or matrix.process_name != process_name:
		frappe.throw(
			_("Matrix {0} does not belong to IPD {1} / process {2}.").format(
				matrix_name, ipd.name, process_name
			)
		)
	group = groups.get(int(group_index))
	if group is None:
		frappe.throw(_("Matrix group {0} no longer exists — reopen the Calculate popup.").format(key))
	return matrix, group


def _resolve_variant(item, attrs):
	"""Resolve the Item Variant for a minted deliverable/receivable, stamping
	ONLY the attributes the target Item actually declares.

	The IPD matrix combo defines each minted row's intended attribute set. New
	colour-wise yarn recipes provide the exact Yarn Colour and therefore take the
	full variant path. Older matrices may omit attributes even when the Item master
	declares them, so the partial-set fallback remains for compatibility. Relative
	to the base resolver:

	- attrs the Item does NOT declare are dropped — create_variant would
	  silently ignore them anyway, but they poison the tuple lookup (the args
	  tuple never matches any stored variant tuple), which routes to a
	  create whose autoname collides with the existing variant;
	- attrs the Item DOES declare are always kept, never dropped;
	- declared attributes ABSENT from attrs are simply not stamped: the
	  variant is looked up / created with the partial set (an attr-less yarn
	  resolves to the bare item-named variant) instead of throwing.

	Items with a dependent attribute (garment stages) keep the base resolver
	untouched — the stage machinery owns which attributes apply there."""
	from yrp.yrp.doctype.yrp_item.yrp_item import (
		_copy_template_fields,
		_variant_code,
		get_or_create_variant,
	)

	attrs = {k: v for k, v in (attrs or {}).items() if v}
	item_doc = frappe.get_cached_doc("Item", item)
	if item_doc.get("dependent_attribute"):
		return get_or_create_variant(item, attrs)

	declared = _item_attribute_names(item)
	filtered = {k: v for k, v in attrs.items() if k in declared}
	if all(a in filtered for a in declared):
		return get_or_create_variant(item, filtered)

	# Partial set: base create_variant would throw "Please mention <attr>".
	# Mirror its shape (display_name = value, sorted tuple hash) so the base
	# tuple lookup finds this variant on later full-machinery passes too.
	variant = frappe.new_doc("Item")
	_copy_template_fields(item_doc, variant)
	variant.variant_of = item_doc.name
	variant.variant_based_on = "Item Attribute"
	rows = [
		{"attribute": a, "attribute_value": filtered[a], "display_name": filtered[a]}
		for a in declared
		if a in filtered
	]
	variant.set("attributes", rows)
	if filtered:
		variant.item_tuple_attribute = str(tuple(sorted(filtered.items())))
	variant.item_code = _variant_code(item_doc, rows)
	variant.item_name = variant.item_code
	# Dedupe scoped to THIS item: variant names are hyphen-joins (item +
	# values) and live items are themselves hyphen-named (TT-YARN + "GREY"
	# aliases item TT-YARN-GREY), so a name-only lookup could silently link
	# ANOTHER item's variant. A cross-item name collision instead fails
	# loudly at insert (review follow-up).
	existing = frappe.db.exists("Item", {"name": variant.item_code, "variant_of": item_doc.name})
	if existing:
		return existing
	variant.insert()
	return variant.name


def _item_has_attribute(item, attribute):
	return attribute in _item_attribute_names(item)


def _variant_attrs(item_variant):
	return {
		row.attribute: _attribute_value(row.attribute_value)
		for row in frappe.get_all(
			"Item Variant Attribute",
			filters={
				"parent": item_variant,
				"parenttype": "Item",
			},
			fields=["attribute", "attribute_value"],
		)
	}


def _item_attribute_names(item):
	item_doc = frappe.get_cached_doc("Item", item)
	return [row.attribute for row in item_doc.get("attributes") or []]


def _get_lot(wo):
	if not wo.get("lot"):
		frappe.throw(_("Select a Lot on the Work Order first."))
	lot = frappe.get_doc("SD YRP Lot", wo.lot)
	lot.check_permission("read")
	return lot


def _knitting_row(ipd, process_name):
	"""The generic fabric-process row for this knitting (conversion) step — the
	source of the consumed yarn (input_item) and cloth-per-kg-yarn (quantity_ratio).
	Works for BOTH generic and tab IPDs (the adapter synthesizes the tab knitting
	row with input_item = yarn_item and quantity_ratio = cloth_per_kg_yarn). Called
	only for knitting-kind steps, so the matched row is the conversion. None when no
	row matches (blank tab yarn_item on a tab IPD -> callers fall back to it)."""
	from essdee_yrp.fabric_ipd import get_fabric_process_rows

	for row in get_fabric_process_rows(ipd):
		if row.get("fabric_process") == process_name:
			return row
	return None


@frappe.whitelist()
def fetch_summary_details(doc_name, production_detail=None):
	"""Return the production_api Work Order summary used by Cutting Plan.

	The Work Order is the authority for the IPD; the optional argument is kept
	for the legacy Desk call signature but cannot redirect the query to another
	production definition.
	"""
	work_order = frappe.get_doc("YRP Work Order", doc_name)
	work_order.check_permission("read")
	if production_detail and production_detail != work_order.production_detail:
		frappe.throw(_("Production Detail does not match Work Order {0}.").format(doc_name))
	ipd = frappe.get_cached_doc("YRP Item Production Detail", work_order.production_detail)

	item_details = _planned_summary_rows(work_order, ipd)
	deliverables = _summary_item_details(work_order.deliverables, ipd)
	return {
		"item_detail": item_details,
		"deliverables": deliverables,
		"work_order_docstatus": work_order.docstatus,
	}


def _planned_summary_rows(work_order, ipd):
	from yrp.utils import update_if_string_instance
	from yrp.yrp.doctype.yrp_item.yrp_item import get_attribute_details
	from yrp.yrp.doctype.yrp_purchase_order.yrp_purchase_order import get_item_group_index

	rows = sorted(
		work_order.get("work_order_calculated_items") or [],
		key=lambda row: row.row_index if row.row_index not in (None, "") else row.idx,
	)
	item_details = []
	for _key, variants_iter in groupby(
		rows,
		lambda row: row.row_index if row.row_index not in (None, "") else row.idx,
	):
		variants = list(variants_iter)
		variant_doc = frappe.get_cached_doc("Item", variants[0].item_variant)
		attribute_details = get_attribute_details(variant_doc.variant_of or variant_doc.name)
		item = {
			"name": (variant_doc.variant_of or variant_doc.name),
			"attributes": _summary_variant_attributes(variant_doc, attribute_details),
			"item_keys": {},
			"is_set_item": ipd.is_set_item,
			"set_attr": ipd.set_item_attribute,
			"pack_attr": ipd.packing_attribute,
			"major_attr_value": _attribute_value(ipd.major_attribute_value),
			"primary_attribute": attribute_details["primary_attribute"],
			"dependent_attribute": attribute_details["dependent_attribute"],
			"dependent_attribute_details": attribute_details["dependent_attribute_details"],
			"values": {},
		}
		primary_values = attribute_details["primary_attribute_values"]
		if item["primary_attribute"]:
			item["values"] = {value: {"qty": 0} for value in primary_values}
			for variant in variants:
				combination = update_if_string_instance(variant.set_combination) or {}
				for key in ("major_part", "major_colour"):
					if combination.get(key):
						item["item_keys"][key] = combination[key]
				current = frappe.get_cached_doc("Item", variant.item_variant)
				primary_value = next(
					(
						_attribute_value(attr.attribute_value)
						for attr in current.attributes
						if attr.attribute == item["primary_attribute"]
					),
					None,
				)
				if primary_value:
					item["values"][primary_value] = {
						"qty": flt(variant.quantity),
						"delivered": flt(variant.delivered_quantity),
						"received": flt(variant.received_qty),
					}
		else:
			variant = variants[0]
			item["values"]["default"] = {
				"qty": flt(variant.quantity),
				"delivered": flt(variant.delivered_quantity),
				"received": flt(variant.received_qty),
			}

		index = get_item_group_index(item_details, attribute_details)
		if index == -1:
			item_details.append(
				{
					"attributes": attribute_details["attributes"],
					"primary_attribute": attribute_details["primary_attribute"],
					"primary_attribute_values": primary_values,
					"dependent_attribute": attribute_details["dependent_attribute"],
					"dependent_attribute_details": attribute_details["dependent_attribute_details"],
					"additional_parameters": attribute_details["additional_parameters"],
					"is_set_item": ipd.is_set_item,
					"set_attr": ipd.set_item_attribute,
					"pack_attr": ipd.packing_attribute,
					"major_attr_value": _attribute_value(ipd.major_attribute_value),
					"items": [item],
				}
			)
		else:
			item_details[index]["items"].append(item)

	for group in item_details:
		group["overall_planned"] = 0
		group["overall_delivered"] = 0
		group["overall_received"] = 0
		group["total_details"] = {
			value: {"planned": 0, "delivered": 0, "received": 0}
			for value in group["primary_attribute_values"]
		}
		for item in group["items"]:
			item["total_qty"] = 0
			item["total_delivered"] = 0
			item["total_received"] = 0
			for value, quantities in item["values"].items():
				if value not in group["total_details"]:
					continue
				planned = flt(quantities.get("qty"))
				delivered = flt(quantities.get("delivered"))
				received = flt(quantities.get("received"))
				group["total_details"][value]["planned"] += planned
				group["total_details"][value]["delivered"] += delivered
				group["total_details"][value]["received"] += received
				item["total_qty"] += planned
				item["total_delivered"] += delivered
				item["total_received"] += received
			group["overall_planned"] += item["total_qty"]
			group["overall_delivered"] += item["total_delivered"]
			group["overall_received"] += item["total_received"]
	return item_details


def _summary_item_details(rows, ipd):
	from yrp.utils import update_if_string_instance
	from yrp.yrp.doctype.yrp_item.yrp_item import get_attribute_details
	from yrp.yrp.doctype.yrp_purchase_order.yrp_purchase_order import get_item_group_index

	rows = sorted(
		rows or [],
		key=lambda row: row.row_index if row.row_index not in (None, "") else row.idx,
	)
	groups = []
	for _key, variants_iter in groupby(
		rows,
		lambda row: row.row_index if row.row_index not in (None, "") else row.idx,
	):
		variants = list(variants_iter)
		variant_doc = frappe.get_cached_doc("Item", variants[0].item_variant)
		attribute_details = get_attribute_details(variant_doc.variant_of or variant_doc.name)
		item = {
			"name": (variant_doc.variant_of or variant_doc.name),
			"lot": variants[0].get("lot"),
			"attributes": _summary_variant_attributes(variant_doc, attribute_details),
			"item_keys": {},
			"is_set_item": ipd.is_set_item,
			"set_attr": ipd.set_item_attribute,
			"pack_attr": ipd.packing_attribute,
			"major_attr_value": _attribute_value(ipd.major_attribute_value),
			"primary_attribute": attribute_details["primary_attribute"],
			"values": {},
			"default_uom": variants[0].uom or attribute_details["default_uom"],
		}
		primary_values = attribute_details["primary_attribute_values"]
		if item["primary_attribute"]:
			item["values"] = {value: {"qty": 0, "pending_qty": 0} for value in primary_values}
			for variant in variants:
				combination = update_if_string_instance(variant.set_combination) or {}
				for key in ("major_part", "major_colour"):
					if combination.get(key):
						item["item_keys"][key] = combination[key]
				current = frappe.get_cached_doc("Item", variant.item_variant)
				primary_value = next(
					(
						_attribute_value(attr.attribute_value)
						for attr in current.attributes
						if attr.attribute == item["primary_attribute"]
					),
					None,
				)
				if primary_value:
					item["values"][primary_value] = {
						"qty": flt(variant.qty),
						"pending_qty": flt(variant.pending_quantity),
					}
		else:
			variant = variants[0]
			item["values"]["default"] = {
				"qty": flt(variant.qty),
				"pending_qty": flt(variant.pending_quantity),
			}

		index = get_item_group_index(groups, attribute_details)
		if index == -1:
			groups.append(
				{
					"attributes": attribute_details["attributes"],
					"primary_attribute": attribute_details["primary_attribute"],
					"primary_attribute_values": primary_values,
					"dependent_attribute": attribute_details["dependent_attribute"],
					"dependent_attribute_details": attribute_details["dependent_attribute_details"],
					"additional_parameters": attribute_details["additional_parameters"],
					"items": [item],
				}
			)
		else:
			groups[index]["items"].append(item)
	return groups


def _summary_variant_attributes(variant, attribute_details):
	return {
		row.attribute: _attribute_value(row.attribute_value)
		for row in variant.attributes
		if row.attribute in attribute_details["attributes"]
	}

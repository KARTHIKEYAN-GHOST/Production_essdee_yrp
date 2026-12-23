"""Transaction-backed quantity filling for fabric Work Orders.

The Lot owns only the cloth program.  Actual availability is derived on demand
from submitted GRNs of an earlier IPD process and reservations are the
calculated deliverables of other live Work Orders.  Nothing in this module
writes receipt totals back to the Lot.
"""

import hashlib
import json
from collections import Counter, defaultdict
from copy import deepcopy

import frappe
from frappe import _
from frappe.utils import cint, flt
from yrp.attribute_links import value as _attribute_value

from essdee_yrp.cloth_execution import (
	get_row_execution_parameters,
	has_fabric_execution_key,
	is_versioned_cloth_work_order,
)
from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import get_dia_attribute
from essdee_yrp.fabric_chain import get_fabric_steps
from essdee_yrp.fabric_reference import (
	get_reference_allocations,
	scale_reference_allocations,
)

QTY_TOLERANCE = 0.001
ZERO_QTY_EPSILON = 1e-9


def _exceeds_available(requested, available):
	return flt(requested) - flt(available) > ZERO_QTY_EPSILON


def process_step_key(step):
	return f"{int(step['position'])}::{step['process_name']}"


def get_source_process_options(ipd, current_process):
	"""Earlier configured steps, immediate predecessor first."""
	steps = get_fabric_steps(ipd)
	current = next((step for step in steps if step["process_name"] == current_process), None)
	if not current:
		return []
	name_counts = Counter(step["process_name"] for step in steps)
	return [
		{
			"value": process_step_key(step),
			"label": (
				_("{0} (Step {1})").format(step["process_name"], step["position"] + 1)
				if name_counts[step["process_name"]] > 1
				else step["process_name"]
			),
			"process_name": step["process_name"],
			"position": step["position"],
		}
		for step in reversed(steps[: current["position"]])
	]


def resolve_source_process(ipd, current_process, source_process):
	options = get_source_process_options(ipd, current_process)
	match = next((option for option in options if option["value"] == source_process), None)
	# Process-name fallback keeps API callers created before step keys working,
	# but only when the name identifies exactly one eligible earlier step.
	if not match:
		by_name = [option for option in options if option["process_name"] == source_process]
		match = by_name[0] if len(by_name) == 1 else None
	if not match:
		frappe.throw(
			_("{0} is not an earlier process of {1} on IPD {2}.").format(
				source_process, current_process, ipd.name
			)
		)
	return match


def fill_from_source_grns(
	qty_rows, *, lot, ipd, current_process, current_work_order, source_process
):
	"""Mutate popup rows with fillable output quantities from source GRNs.

	One physical source variant can feed several output rules (Greige -> Red and
	Greige -> Navy).  Those rows receive the same shared availability but stay at
	zero so the operator explicitly allocates the pool.
	"""
	selected = resolve_source_process(ipd, current_process, source_process)
	availability = get_source_availability(
		lot=lot,
		ipd=ipd.name,
		cloth_item=ipd.item,
		source_process=selected["process_name"],
		source_step=selected["value"],
		current_process=current_process,
		current_work_order=current_work_order,
	)
	net_by_type = availability.get("net_by_type")
	if net_by_type is None:
		net_by_type = {(variant, ""): qty for variant, qty in (availability.get("net") or {}).items()}
	positive_entries = {
		entry: qty for entry, qty in net_by_type.items() if qty > QTY_TOLERANCE
	}
	summary = {
		"value": selected["value"],
		"process_name": selected["process_name"],
		"label": selected["label"],
		"received": flt(sum(availability["received"].values()), 3),
		"reserved": flt(sum(availability["reserved"].values()), 3),
		"available": flt(sum(positive_entries.values()), 3),
	}
	if not positive_entries:
		for qty_row in qty_rows:
			qty_row["prefill"] = 0
			qty_row["source_available"] = 0
		return {**summary, "unavailable": True, "unmatched": []}
	planned_dias_by_type = availability.get("planned_dias_by_type")
	if planned_dias_by_type is None:
		planned_dias_by_type = {
			(variant, ""): dias for variant, dias in (availability.get("planned_dias") or {}).items()
		}
	variants = {variant for variant, _fabric_type in positive_entries}
	unmatched = _fill_variant_rows(
		qty_rows,
		positive_entries,
		_variant_info(variants),
		current_process,
		selected,
		planned_dias=planned_dias_by_type,
	)
	return {**summary, "unmatched": unmatched}


def _fabric_type_matches(source_fabric_type, row_fabric_type):
	source_ft = source_fabric_type or ""
	row_ft = row_fabric_type or ""
	return not source_ft or not row_ft or source_ft == row_ft


def _source_pool_token(variant, fabric_type):
	return f"{variant}|{fabric_type}" if fabric_type else variant


def _normalise_positive_entries(positive):
	result = {}
	for key, qty in (positive or {}).items():
		entry = key if isinstance(key, tuple) else (key, "")
		result[entry] = flt(result.get(entry)) + flt(qty)
	return result


def _normalise_planned_dias(planned_dias):
	result = {}
	for key, dias in (planned_dias or {}).items():
		entry = key if isinstance(key, tuple) else (key, "")
		result[entry] = dias
	return result


def _entry_label(entry, variant_info):
	variant, fabric_type = entry
	label = _variant_label(variant, variant_info[variant])
	return f"{label} [{fabric_type}]" if fabric_type else label


def _fill_variant_rows(
	qty_rows,
	positive,
	variant_info,
	current_process,
	selected,
	*,
	planned_dias=None,
):
	positive_entries = _normalise_positive_entries(positive)
	planned_entries = _normalise_planned_dias(planned_dias)
	row_matches = []
	match_counts = Counter()
	all_matched = set()
	for qty_row in qty_rows:
		output_qty = flt(qty_row.get("output_qty")) or 1
		row_fabric_type = qty_row.get("fabric_type") or ""
		capacities = []
		matched = set()
		for spec in qty_row.get("input_specs") or []:
			required = flt(spec.get("qty"))
			if required <= 0 or not spec.get("item"):
				continue
			spec_matches = {
				(variant, source_ft)
				for (variant, source_ft) in positive_entries
				if _fabric_type_matches(source_ft, row_fabric_type)
				and _matches_input(variant_info[variant], spec)
			}
			matched.update(spec_matches)
			available = sum(positive_entries[entry] for entry in spec_matches)
			capacities.append(available * output_qty / required)
		capacity = min(capacities) if capacities else 0
		row_matches.append((qty_row, matched, capacity))
		all_matched.update(matched)
		match_counts.update(matched)

	actual_dia_matches = _match_actual_dia_receipts(
		qty_rows, set(positive_entries) - all_matched, variant_info, planned_entries
	)
	all_matched.update(entry for entry, _qty_row, _spec in actual_dia_matches)

	if not all_matched:
		labels = ", ".join(
			_entry_label(entry, variant_info) for entry in sorted(positive_entries)
		)
		frappe.throw(
			_(
				"Process {0} received {1}, but the current {2} popup has no compatible input row. "
				"Check the IPD process mapping or select another source process."
			).format(selected["process_name"], labels, current_process)
		)

	for qty_row, matched, capacity in row_matches:
		shared = any(match_counts[entry] > 1 for entry in matched)
		qty_row.update(
			{
				"source_process": selected["process_name"],
				"source_process_step": selected["value"],
				"source_available": flt(capacity, 3),
				"source_shared": shared,
				"source_pool_key": "|".join(
					sorted(_source_pool_token(variant, ft) for variant, ft in matched)
				),
				# Never guess a split when several target rules consume the same
				# physical GRN variant. Unique matches can be filled completely.
				"prefill": 0 if shared else flt(capacity, 3),
			}
		)

	_insert_actual_dia_rows(qty_rows, actual_dia_matches, positive_entries, variant_info)
	return [
		_entry_label(entry, variant_info)
		for entry in sorted(set(positive_entries) - all_matched)
	]


def _match_actual_dia_receipts(qty_rows, entries, variant_info, planned_dias):
	"""Match receipts a GRN recorded at an actual Dia to the rows of their planned Dia."""
	dia = get_dia_attribute()
	matches = []
	for entry in sorted(entries):
		variant, source_ft = entry if isinstance(entry, tuple) else (entry, "")
		allowed_dias = planned_dias.get((variant, source_ft)) or planned_dias.get((variant, ""))
		for qty_row in qty_rows:
			if not _fabric_type_matches(source_ft, qty_row.get("fabric_type")):
				continue
			for spec in qty_row.get("input_specs") or []:
				if flt(spec.get("qty")) <= 0 or not _matches_input(
					variant_info[variant], spec, allow_dia_variance=True
				):
					continue
				if not allowed_dias or (spec.get("attrs") or {}).get(dia) in allowed_dias:
					matches.append(((variant, source_ft), qty_row, spec))
	return matches


def _insert_actual_dia_rows(qty_rows, matches, positive_entries, variant_info):
	"""Add one popup row per actual-Dia receipt, right after its planned row."""
	counts = Counter(entry for entry, _qty_row, _spec in matches)
	added = defaultdict(list)
	for entry, qty_row, spec in matches:
		variant, source_ft = entry
		added[id(qty_row)].append(
			_actual_dia_row(
				variant,
				qty_row,
				spec,
				positive_entries[entry],
				variant_info[variant],
				counts[entry] > 1,
				fabric_type=source_ft,
			)
		)
	qty_rows[:] = [row for qty_row in qty_rows for row in (qty_row, *added[id(qty_row)])]


def _actual_dia_row(variant, qty_row, spec, available, info, shared, *, fabric_type=""):
	actual_attrs = dict(info.get("attrs") or {})
	capacity = flt(available * (flt(qty_row.get("output_qty")) or 1) / flt(spec.get("qty")), 3)
	effective_fabric_type = fabric_type or qty_row.get("fabric_type") or ""
	row = deepcopy(qty_row)
	row.update(
		{
			"key": f"{qty_row.get('key')}|{variant}",
			"matrix_key": qty_row.get("matrix_key") or qty_row.get("key"),
			"fabric_type": effective_fabric_type,
			"source_item_variant": variant,
			"in_attrs": actual_attrs,
			"out_attrs": project_output_attributes(
				actual_attrs, spec.get("attrs") or {}, qty_row.get("out_attrs") or {}
			),
			"source_available": capacity,
			"source_shared": shared,
			"source_pool_key": _source_pool_token(variant, effective_fabric_type),
			"prefill": 0 if shared else capacity,
		}
	)
	dia = get_dia_attribute()
	_label_actual_dia(row, (spec.get("attrs") or {}).get(dia), actual_attrs.get(dia))
	return row


def _row_source_bucket_key(row):
	return row.get("source_bucket_key") or get_row_execution_parameters(row).get(
		"source_bucket_key"
	)


def _accepted_inspection_adjustments(received_rows, *, for_update=False):
	"""Return the active Accepted-bin SLE delta keyed by exact GRN child row."""
	source_items = sorted(
		{
			row.get("source_grn_item")
			for row in received_rows or []
			if row.get("source_grn_item")
		}
	)
	if not source_items:
		return {}
	default_received_type = frappe.db.get_single_value(
		"YRP Stock Settings", "default_received_type"
	)
	if not default_received_type:
		return {}
	locking = "FOR UPDATE" if for_update else ""
	rows = frappe.db.sql(
		f"""
		SELECT iei.ref_docname AS source_grn_item,
			SUM(sle.qty) AS accepted_delta
		FROM `tabYRP Stock Ledger Entry` sle
		JOIN `tabYRP Inspection Entry Item` iei
			ON iei.name = sle.voucher_detail_no
		JOIN `tabYRP Inspection Entry` ie
			ON ie.name = iei.parent
			AND ie.name = sle.voucher_no
		WHERE sle.voucher_type = 'YRP Inspection Entry'
			AND IFNULL(sle.is_cancelled, 0) = 0
			AND sle.received_type = %(default_received_type)s
			AND sle.item = iei.item_variant
			AND sle.warehouse = iei.warehouse
			AND ie.docstatus = 1
			AND IFNULL(ie.is_converted, 0) = 1
			AND iei.parenttype = 'YRP Inspection Entry'
			AND iei.ref_doctype = 'YRP Goods Received Note Item'
			AND iei.ref_docname IN %(source_items)s
		GROUP BY iei.ref_docname
		{locking}
		""",
		{
			"default_received_type": default_received_type,
			"source_items": tuple(source_items),
		},
		as_dict=True,
	)
	return {
		row.source_grn_item: flt(row.accepted_delta, 6)
		for row in rows
	}


def _normalise_accepted_receipts(
	received_rows,
	inspection_adjustments,
	*,
	default_received_type,
):
	"""Project original receipt rows into their current effective Accepted qty."""
	normalised = []
	for row in received_rows or []:
		received_type = row.get("received_type") or default_received_type
		original_stock_qty = flt(row.get("stock_qty"), 6)
		if original_stock_qty <= ZERO_QTY_EPSILON:
			original_stock_qty = flt(row.get("quantity"), 6) * (
				flt(row.get("conversion_factor"), 6)
				or _conversion_factor(row.get("item_variant") or row.get("actual_item"), row.get("uom"))
			)
		accepted_stock_qty = (
			original_stock_qty if received_type == default_received_type else 0
		)
		accepted_stock_qty = flt(
			max(
				accepted_stock_qty
				+ flt(inspection_adjustments.get(row.get("source_grn_item")), 6),
				0,
			),
			6,
		)
		if accepted_stock_qty <= ZERO_QTY_EPSILON:
			continue
		effective = frappe._dict(dict(row))
		effective.stock_qty = accepted_stock_qty
		effective.received_type = default_received_type
		normalised.append(effective)
	return normalised


def prepare_source_pool(
	lot,
	production_detail,
	source_process,
	*,
	for_update=False,
	exclude_work_order=None,
):
	"""Return exact keyed receipt buckets, optionally under current row locks."""
	from yrp.stock.dimensions import assert_safe_fieldname, get_dimension_fieldnames

	dimension_fields = get_dimension_fieldnames()
	for fieldname in dimension_fields:
		assert_safe_fieldname(fieldname)
	default_received_type = frappe.db.get_single_value(
		"YRP Stock Settings", "default_received_type"
	)
	if not default_received_type:
		frappe.throw(_("Set Default Received Type in YRP Stock Settings."))
	default_knitting = frappe.db.get_single_value(
		"SD YRP IPD Settings", "default_knitting_process"
	)
	physical_knitting_source = bool(
		default_knitting and source_process == default_knitting
	)

	locking = "FOR UPDATE" if for_update else ""
	if for_update:
		frappe.db.sql(
			"SELECT name FROM `tabSD YRP Lot` WHERE name = %s FOR UPDATE",
			(lot,),
		)

	grn_names = frappe.db.sql(
		f"""
		SELECT grn.name
		FROM `tabYRP Goods Received Note` grn
		JOIN `tabYRP Work Order` source_wo ON source_wo.name = grn.against_id
		WHERE grn.docstatus = 1
			AND grn.against = 'YRP Work Order'
			AND IFNULL(grn.is_return, 0) = 0
			AND IFNULL(grn.is_rework, 0) = 0
			AND IFNULL(grn.includes_packing, 0) = 0
			AND source_wo.lot = %(lot)s
			AND source_wo.production_detail = %(production_detail)s
			AND source_wo.process_name = %(source_process)s
		ORDER BY grn.name
		{locking}
		""",
		{
			"lot": lot,
			"production_detail": production_detail,
			"source_process": source_process,
		},
		pluck=True,
	)
	if not grn_names:
		return {
			"lot": lot,
			"production_detail": production_detail,
			"source_process": source_process,
			"default_received_type": default_received_type,
			"dimension_fields": dimension_fields,
			"physical_knitting_source": physical_knitting_source,
			"rows": [],
			"buckets": {},
		}

	has_grn_ft = frappe.db.has_column("YRP Goods Received Note Item", "fabric_type")
	has_recv_ft = frappe.db.has_column("YRP Work Order Receivables", "fabric_type")
	if has_grn_ft and has_recv_ft:
		receipt_ft_select = ", COALESCE(NULLIF(item.fabric_type, ''), NULLIF(receivable.fabric_type, ''), '') AS fabric_type"
	elif has_grn_ft:
		receipt_ft_select = ", IFNULL(item.fabric_type, '') AS fabric_type"
	elif has_recv_ft:
		receipt_ft_select = ", IFNULL(receivable.fabric_type, '') AS fabric_type"
	else:
		receipt_ft_select = ", '' AS fabric_type"
	dimension_select = "".join(
		f", item.`{fieldname}` AS `{fieldname}`" for fieldname in dimension_fields
	)
	receipt_rows = frappe.db.sql(
		f"""
		SELECT grn.name AS source_grn,
			item.name AS source_grn_item,
			item.idx AS source_grn_row,
			item.item_variant,
			item.stock_qty,
			item.quantity,
			item.uom,
			item.stock_uom,
			item.conversion_factor,
			item.set_combination,
			grn.posting_date,
			grn.posting_time,
			grn.creation,
			grn.supplier,
			grn.to_warehouse AS source_warehouse,
			wo.name AS source_work_order,
			wo.process_name AS source_process,
			wo.cloth_execution_version,
			receivable.qty AS planned_qty,
			receivable.fabric_reference_variant AS reference_item_variant,
			receivable.fabric_reference_allocations,
			receivable.additional_parameters
			{receipt_ft_select}
			{dimension_select}
		FROM `tabYRP Goods Received Note Item` item
		JOIN `tabYRP Goods Received Note` grn ON grn.name = item.parent
		JOIN `tabYRP Work Order` wo ON wo.name = grn.against_id
		JOIN `tabYRP Work Order Receivables` receivable
			ON receivable.name = item.ref_docname
			AND receivable.parent = wo.name
		WHERE grn.name IN %(grn_names)s
			AND item.parenttype = 'YRP Goods Received Note'
			AND item.ref_doctype = 'YRP Work Order Receivables'
		ORDER BY grn.name, item.idx, item.name
		{locking}
		""",
		{"grn_names": tuple(grn_names)},
		as_dict=True,
	)
	candidate_receipts = [
		row
		for row in receipt_rows
		if _is_versioned_keyed_receipt(row)
	]
	keyed_receipts = _normalise_accepted_receipts(
		candidate_receipts,
		_accepted_inspection_adjustments(
			candidate_receipts,
			for_update=for_update,
		),
		default_received_type=default_received_type,
	)
	source_items = sorted(
		{
			row.source_grn_item
			for row in keyed_receipts
			if row.get("source_grn_item")
		}
	)
	consumption_rows = []
	if source_items:
		exclude_condition = "AND item.parent != %(exclude_work_order)s" if exclude_work_order else ""
		consumption_rows = frappe.db.sql(
			f"""
			SELECT item.name,
				item.parent,
				item.source_grn_item,
				item.item_variant,
				item.qty,
				item.pending_quantity,
				item.stock_update,
				item.uom,
				item.additional_parameters,
				item.fabric_reference_variant,
				item.fabric_reference_allocations,
				item.docstatus
			FROM `tabYRP Work Order Deliverables` item
			WHERE item.parenttype = 'YRP Work Order'
				AND item.source_grn_item IN %(source_items)s
				{exclude_condition}
			ORDER BY item.parent, item.idx, item.name
			{locking}
			""",
			{
				"source_items": tuple(source_items),
				"exclude_work_order": exclude_work_order,
			},
			as_dict=True,
		)
		_mark_rework_consumption_rows(consumption_rows, for_update=for_update)

	bucket_rows = _build_source_buckets(
		keyed_receipts,
		consumption_rows,
		default_received_type=default_received_type,
		dimension_fields=dimension_fields,
		physical_knitting_source=physical_knitting_source,
	)
	return {
		"lot": lot,
		"production_detail": production_detail,
		"source_process": source_process,
		"default_received_type": default_received_type,
		"dimension_fields": dimension_fields,
		"physical_knitting_source": physical_knitting_source,
		"rows": keyed_receipts,
		"buckets": {
			row["key"]: {
				**row,
				"remaining_stock_qty": flt(row["available_stock_qty"], 6),
			}
			for row in bucket_rows
		},
	}


def _is_versioned_keyed_receipt(row):
	return bool(
		cint(row.get("cloth_execution_version")) == 1
		and has_fabric_execution_key(row)
	)


def _mark_rework_consumption_rows(consumption_rows, *, for_update=False):
	parents = {
		row.get("parent")
		for row in consumption_rows or []
		if (
			row.get("parent")
			and int(row.get("docstatus") or 0) == 1
			and not _row_source_bucket_key(row)
			and max(
				flt(row.get("qty")) - flt(row.get("pending_quantity")),
				flt(row.get("stock_update")),
			) > ZERO_QTY_EPSILON
		)
	}
	if not parents:
		return
	if for_update:
		rows = frappe.db.sql(
			"""
			SELECT name, is_rework
			FROM `tabYRP Work Order`
			WHERE name IN %(parents)s
			ORDER BY name
			FOR UPDATE
			""",
			{"parents": tuple(sorted(parents))},
			as_dict=True,
		)
		rework_parents = {row.name for row in rows if row.get("is_rework")}
	else:
		rework_parents = set(
			frappe.get_all(
				"YRP Work Order",
				filters={"name": ["in", sorted(parents)], "is_rework": 1},
				pluck="name",
			)
		)
	for row in consumption_rows or []:
		row["is_rework"] = row.get("parent") in rework_parents


def get_source_availability(
	*,
	lot,
	ipd,
	cloth_item,
	source_process,
	source_step,
	current_process,
	current_work_order,
):
	"""Physical Item Variant quantities: submitted source GRNs minus reservations."""
	has_grn_ft = frappe.db.has_column("YRP Goods Received Note Item", "fabric_type")
	has_recv_ft = frappe.db.has_column("YRP Work Order Receivables", "fabric_type")
	if has_grn_ft and has_recv_ft:
		received_ft_select = "COALESCE(NULLIF(item.fabric_type, ''), NULLIF(receivable.fabric_type, ''), '') AS fabric_type"
	elif has_grn_ft:
		received_ft_select = "IFNULL(item.fabric_type, '') AS fabric_type"
	elif has_recv_ft:
		received_ft_select = "IFNULL(receivable.fabric_type, '') AS fabric_type"
	else:
		received_ft_select = "'' AS fabric_type"
	received_rows = frappe.db.sql(
		f"""
		SELECT item.item_variant, item.stock_qty, item.quantity, item.uom,
			receivable.item_variant AS planned_item,
			receivable.fabric_reference_variant AS route_item,
			{received_ft_select}
		FROM `tabYRP Goods Received Note Item` item
		JOIN `tabYRP Goods Received Note` grn ON grn.name = item.parent
		JOIN `tabYRP Work Order` source_wo ON source_wo.name = grn.against_id
		LEFT JOIN `tabYRP Work Order Receivables` receivable ON receivable.name = item.ref_docname
		WHERE item.parenttype = 'YRP Goods Received Note'
			AND grn.docstatus = 1
			AND grn.against = 'YRP Work Order'
			AND IFNULL(grn.is_return, 0) = 0
			AND item.ref_doctype = 'YRP Work Order Receivables'
			AND source_wo.lot = %(lot)s
			AND source_wo.item = %(cloth_item)s
			AND source_wo.process_name = %(source_process)s
		""",
		{
			"lot": lot,
			"ipd": ipd,
			"cloth_item": cloth_item,
			"source_process": source_process,
		},
		as_dict=True,
	)
	received = _rows_in_stock_uom(received_rows, quantity_field="quantity")
	received_by_type = _rows_in_stock_uom_by_type(received_rows, quantity_field="quantity")

	params = {
		"lot": lot,
		"ipd": ipd,
		"cloth_item": cloth_item,
		"current_process": current_process,
		"current_work_order": current_work_order,
		"source_process": source_process,
		"source_step": source_step,
	}
	has_source_process = frappe.db.has_column("YRP Work Order", "fabric_source_process")
	has_source_step = frappe.db.has_column("YRP Work Order", "fabric_source_process_step")
	if has_source_process and has_source_step:
		# New Work Orders reserve a physical source pool regardless of which later
		# process consumes it.  Legacy rows have no lineage, so count only the same
		# target process as a conservative compatibility fallback.
		source_filter = """
			AND (
				(
					target_wo.fabric_source_process = %(source_process)s
					AND target_wo.fabric_source_process_step = %(source_step)s
				)
				OR (
					IFNULL(target_wo.fabric_source_process, '') = ''
					AND IFNULL(target_wo.fabric_source_process_step, '') = ''
					AND target_wo.process_name = %(current_process)s
				)
			)
		"""
	elif has_source_process:
		source_filter = """
			AND (
				target_wo.fabric_source_process = %(source_process)s
				OR (
					IFNULL(target_wo.fabric_source_process, '') = ''
					AND target_wo.process_name = %(current_process)s
				)
			)
		"""
	else:
		source_filter = "AND target_wo.process_name = %(current_process)s"
	reserved_ft_select = (
		"IFNULL(item.fabric_type, '') AS fabric_type"
		if frappe.db.has_column("YRP Work Order Deliverables", "fabric_type")
		else "'' AS fabric_type"
	)
	reserved_rows = frappe.db.sql(
		f"""
		SELECT item.item_variant, item.qty, item.uom, {reserved_ft_select}
		FROM `tabYRP Work Order Deliverables` item
		JOIN `tabYRP Work Order` target_wo ON target_wo.name = item.parent
		WHERE item.parenttype = 'YRP Work Order'
			AND target_wo.docstatus < 2
			AND target_wo.name != %(current_work_order)s
			AND target_wo.lot = %(lot)s
			AND target_wo.item = %(cloth_item)s
			AND IFNULL(item.is_calculated, 0) = 1
			{source_filter}
		""",
		params,
		as_dict=True,
	)
	reserved_rows += frappe.db.sql(
		f"""
		SELECT item.item_variant, item.qty, item.uom, {reserved_ft_select}
		FROM `tabYRP Work Order Deliverables` item
		JOIN `tabYRP Work Order Correction` correction ON correction.name = item.parent
		JOIN `tabYRP Work Order` target_wo ON target_wo.name = correction.work_order
		WHERE item.parenttype = 'YRP Work Order Correction'
			AND correction.docstatus = 1
			AND target_wo.docstatus < 2
			AND target_wo.name != %(current_work_order)s
			AND target_wo.lot = %(lot)s
			AND target_wo.item = %(cloth_item)s
			{source_filter}
		""",
		params,
		as_dict=True,
	)
	reserved = _rows_in_stock_uom(reserved_rows)
	reserved_by_type = _rows_in_stock_uom_by_type(reserved_rows)
	variants = set(received) | set(reserved)
	type_keys = set(received_by_type) | set(reserved_by_type)
	return {
		"received": received,
		"reserved": reserved,
		"net": {
			variant: flt(flt(received.get(variant)) - flt(reserved.get(variant)), 3) for variant in variants
		},
		"received_by_type": received_by_type,
		"reserved_by_type": reserved_by_type,
		"net_by_type": {
			key: flt(flt(received_by_type.get(key)) - flt(reserved_by_type.get(key)), 3) for key in type_keys
		},
		"planned_dias": get_planned_dias(received_rows),
		"planned_dias_by_type": get_planned_dias(received_rows, by_fabric_type=True),
	}


def get_planned_dias(receipt_rows, *, by_fabric_type=False):
	"""Planned Dias per received Item (or (Item, fabric_type)) whose GRN recorded a different actual Dia."""
	planned_fields = ("planned_item", "route_item")
	candidates = [
		row
		for row in receipt_rows
		if any(row.get(field) and row.get(field) != row.get("item_variant") for field in planned_fields)
	]
	if not candidates:
		return {}
	info = _variant_info(
		{row.get(field) for row in candidates for field in ("item_variant", *planned_fields) if row.get(field)}
	)
	dia = get_dia_attribute()

	def dia_of(item):
		return ((info.get(item) or {}).get("attrs") or {}).get(dia)

	result = defaultdict(set)
	for row in candidates:
		actual = dia_of(row.get("item_variant"))
		key = (
			(row.get("item_variant"), row.get("fabric_type") or "")
			if by_fabric_type
			else row.get("item_variant")
		)
		for field in planned_fields:
			planned = dia_of(row.get(field))
			if actual and planned and planned != actual:
				result[key].add(planned)
	return {item: sorted(dias) for item, dias in result.items()}


def _rows_in_stock_uom(rows, quantity_field="qty"):
	from yrp.stock.utils import get_conversion_factor

	result = {}
	for row in rows or []:
		variant = row.get("item_variant")
		if not variant:
			continue
		stock_qty = flt(row.get("stock_qty"))
		if not stock_qty:
			qty = flt(row.get(quantity_field))
			factor = flt((get_conversion_factor(variant, row.get("uom")) or {}).get("conversion_factor")) or 1
			stock_qty = qty * factor
		result[variant] = result.get(variant, 0) + stock_qty
	return {variant: flt(qty, 6) for variant, qty in result.items()}


def _rows_in_stock_uom_by_type(rows, quantity_field="qty"):
	from yrp.stock.utils import get_conversion_factor

	result = {}
	for row in rows or []:
		variant = row.get("item_variant")
		if not variant:
			continue
		stock_qty = flt(row.get("stock_qty"))
		if not stock_qty:
			qty = flt(row.get(quantity_field))
			factor = flt((get_conversion_factor(variant, row.get("uom")) or {}).get("conversion_factor")) or 1
			stock_qty = qty * factor
		key = (variant, row.get("fabric_type") or "")
		result[key] = result.get(key, 0) + stock_qty
	return {key: flt(qty, 6) for key, qty in result.items()}


def _variant_info(variants):
	variants = list(variants)
	if not variants:
		return {}
	result = {
		row.name: {"item": row.variant_of or row.name, "attrs": {}}
		for row in frappe.get_all(
			"Item",
			filters={"name": ["in", variants]},
			fields=["name", "variant_of"],
		)
	}
	for row in frappe.get_all(
		"Item Variant Attribute",
		filters={"parent": ["in", variants], "parenttype": "Item"},
		fields=["parent", "attribute", "attribute_value"],
	):
		if row.parent in result:
			result[row.parent]["attrs"][row.attribute] = _attribute_value(row.attribute_value)
	return result


def _matches_input(variant, spec, allow_dia_variance=False):
	if variant.get("item") != spec.get("item"):
		return False
	expected = {key: value for key, value in (spec.get("attrs") or {}).items() if value}
	actual = variant.get("attrs") or {}
	if allow_dia_variance:
		expected.pop(get_dia_attribute(), None)
	return all(actual.get(key) == value for key, value in expected.items())


def _variant_label(name, info):
	attrs = info.get("attrs") or {}
	details = " · ".join(attrs[key] for key in sorted(attrs))
	return f"{name} ({details})" if details else name


def project_output_attributes(actual_attrs, planned_input_attrs, planned_output_attrs):
	"""Project an exact physical Item through one authored matrix transform."""
	result = {}
	keys = set(actual_attrs or {}) | set(planned_input_attrs or {}) | set(planned_output_attrs or {})
	for attribute in keys:
		actual = (actual_attrs or {}).get(attribute)
		planned_input = (planned_input_attrs or {}).get(attribute)
		planned_output = (planned_output_attrs or {}).get(attribute)
		if planned_output:
			if planned_input and planned_input == planned_output and actual:
				result[attribute] = actual
			else:
				result[attribute] = planned_output
		elif actual:
			result[attribute] = actual
	return result


def _normalise_json(value):
	if isinstance(value, dict):
		return value
	try:
		return frappe.parse_json(value or "{}") or {}
	except (TypeError, ValueError):
		return {}


def _bucket_key(
	source_grn_item,
	reference=None,
	*,
	item_variant=None,
	received_type=None,
	warehouse=None,
	set_combination=None,
	dimensions=None,
):
	payload = {
		"source_grn_item": source_grn_item,
		"reference": reference or None,
		"item_variant": item_variant,
		"received_type": received_type,
		"warehouse": warehouse,
		"set_combination": _normalise_json(set_combination),
		"dimensions": {
			fieldname: value or None
			for fieldname, value in sorted((dimensions or {}).items())
		},
	}
	raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
	return f"fabric-source-{hashlib.sha1(raw.encode()).hexdigest()[:24]}"


def _conversion_factor(item_variant, uom):
	from yrp.stock.utils import get_conversion_factor

	return flt(
		(get_conversion_factor(item_variant, uom) or {}).get("conversion_factor")
	) or 1


def _build_source_buckets(
	receipt_rows,
	consumption_rows,
	*,
	default_received_type,
	dimension_fields,
	physical_knitting_source,
):
	"""Build exact request-local buckets from current receipt/dispatch rows."""
	buckets = []
	buckets_by_key = {}
	for row in receipt_rows or []:
		received_type = row.get("received_type") or default_received_type
		if received_type != default_received_type:
			continue
		stock_qty = flt(row.get("stock_qty"), 6)
		if stock_qty <= ZERO_QTY_EPSILON:
			stock_qty = flt(row.get("quantity"), 6) * _conversion_factor(
				row.get("item_variant"), row.get("uom")
			)
		if stock_qty <= ZERO_QTY_EPSILON:
			continue
		dimensions = {
			fieldname: (
				received_type
				if fieldname == "received_type"
				else row.get(fieldname)
			)
			for fieldname in dimension_fields
		}
		if physical_knitting_source:
			references = {None: stock_qty}
		else:
			allocations = get_reference_allocations(
				row, row.get("planned_qty") or stock_qty
			)
			references = scale_reference_allocations(allocations, stock_qty)
			if not references:
				references = {row.get("reference_item_variant") or None: stock_qty}
		for reference, reference_qty in references.items():
			if flt(reference_qty, 6) <= ZERO_QTY_EPSILON:
				continue
			key = _bucket_key(
				row.get("source_grn_item"),
				reference,
				item_variant=row.get("item_variant"),
				received_type=received_type,
				warehouse=row.get("source_warehouse"),
				set_combination=row.get("set_combination"),
				dimensions=dimensions,
			)
			bucket = {
				"key": key,
				"source_grn": row.get("source_grn"),
				"source_grn_item": row.get("source_grn_item"),
				"source_grn_row": row.get("source_grn_row"),
				"source_work_order": row.get("source_work_order"),
				"source_process": row.get("source_process"),
				"supplier": row.get("supplier"),
				"source_warehouse": row.get("source_warehouse"),
				"posting_date": row.get("posting_date"),
				"posting_time": row.get("posting_time"),
				"item_variant": row.get("item_variant"),
				"fabric_type": row.get("fabric_type") or "",
				"uom": row.get("uom") or row.get("stock_uom"),
				"received_type": received_type,
				"set_combination": row.get("set_combination"),
				"stock_dimensions": dimensions,
				"reference_item_variant": reference,
				"received_stock_qty": flt(reference_qty, 6),
				"reserved_stock_qty": 0.0,
				"available_stock_qty": flt(reference_qty, 6),
			}
			buckets.append(bucket)
			buckets_by_key[key] = bucket

	for row in consumption_rows or []:
		if int(row.get("docstatus") or 0) in (0, 2):
			continue
		planned_qty = max(flt(row.get("qty")), 0)
		delivered_qty = max(planned_qty - flt(row.get("pending_quantity")), 0)
		consumed_qty = max(flt(row.get("stock_update")), 0)
		executed_qty = max(delivered_qty, consumed_qty)
		if executed_qty <= ZERO_QTY_EPSILON:
			continue
		bucket_key = get_row_execution_parameters(row).get("source_bucket_key")
		if not bucket_key:
			if row.get("is_rework"):
				# Base-YRP inspection rework points back to the original GRN row but
				# intentionally owns a separate Received-Type/rework contract.
				continue
			frappe.throw(
				_("Submitted cloth usage is missing its exact source bucket identity.")
			)
		bucket = buckets_by_key.get(bucket_key)
		if not bucket:
			frappe.throw(
				_("Submitted cloth usage references an unavailable source bucket identity.")
			)
		if (
			row.get("source_grn_item") != bucket.get("source_grn_item")
			or row.get("item_variant") != bucket.get("item_variant")
		):
			frappe.throw(
				_("Submitted cloth usage changed its exact source bucket identity.")
			)
		stock_qty = executed_qty * _conversion_factor(
			row.get("item_variant"), row.get("uom")
		)
		bucket["reserved_stock_qty"] += flt(stock_qty, 6)

	result = []
	for bucket in buckets:
		available = flt(
			bucket["received_stock_qty"] - bucket["reserved_stock_qty"], 6
		)
		bucket["available_stock_qty"] = 0 if abs(available) < ZERO_QTY_EPSILON else max(available, 0)
		if bucket["available_stock_qty"] > ZERO_QTY_EPSILON:
			result.append(bucket)
	return result


def consume_source_bucket(pool, bucket_key, required_stock_qty, *, check_available=True):
	bucket = (pool.get("buckets") or {}).get(bucket_key)
	if not bucket:
		frappe.throw(_("The selected source GRN row is no longer available. Reopen Calculate."))
	required_stock_qty = flt(required_stock_qty, 6)
	available = flt(bucket.get("remaining_stock_qty"), 6)
	if check_available and _exceeds_available(required_stock_qty, available):
		frappe.throw(
			_(
				"The exact source GRN row {0} / {1} has only {2} Kg available; "
				"{3} Kg was requested. Reopen Calculate."
			).format(
				bucket.get("source_grn") or _("(unknown GRN)"),
				bucket.get("source_grn_item") or bucket_key,
				flt(available, 3),
				flt(required_stock_qty, 3),
			)
		)
	bucket["remaining_stock_qty"] = flt(available - required_stock_qty, 6)
	return bucket


def _validate_source_bucket_identity(row, bucket, dimension_fields):
	if row.get("source_grn") != bucket.get("source_grn") or row.get(
		"source_grn_item"
	) != bucket.get("source_grn_item"):
		frappe.throw(_("The exact source GRN lineage changed. Reopen Calculate."))
	if row.get("item_variant") != bucket.get("item_variant"):
		frappe.throw(_("The exact source Item changed. Reopen Calculate."))
	if _normalise_json(row.get("set_combination")) != _normalise_json(
		bucket.get("set_combination")
	):
		frappe.throw(_("The exact source set combination changed. Reopen Calculate."))
	for fieldname in dimension_fields:
		expected = (bucket.get("stock_dimensions") or {}).get(fieldname)
		if (row.get(fieldname) or None) != (expected or None):
			frappe.throw(
				_("The exact source stock dimension {0} changed. Reopen Calculate.").format(
					fieldname
				)
			)


def _label_actual_dia(row, planned_dia, actual_dia):
	if not planned_dia or not actual_dia or planned_dia == actual_dia:
		return
	actual = _("{0} (actual, for {1})").format(actual_dia, planned_dia)
	for field in ("label", "row_label"):
		if row.get(field):
			row[field] = row[field].replace(planned_dia, actual, 1)


def validate_execution_keys(work_order):
	"""Keep execution keys off Rework and source-bucket keys on versioned Work Orders."""
	rows = list(work_order.get("deliverables") or []) + list(work_order.get("receivables") or [])
	if work_order.get("is_rework") and any(
		get_row_execution_parameters(row).get("fabric_execution_key") or _row_source_bucket_key(row)
		for row in rows
	):
		frappe.throw(_("A versioned fabric execution contract cannot be converted to Rework."))
	if not is_versioned_cloth_work_order(work_order) and any(
		_row_source_bucket_key(row) for row in rows
	):
		frappe.throw(_("A legacy Work Order cannot consume keyed cloth stock."))

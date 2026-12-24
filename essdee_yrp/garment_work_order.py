"""Desk Work Order calculation for Essdee garment processes.

The F15 ``production_api`` Work Order exposed ``Calculate Items`` for every
draft, non-rework garment Work Order.  Cloth processes use the separate fabric
calculator in :mod:`essdee_yrp.api.work_order`; this module restores the
garment path over the migrated F16 data model.
"""

import math

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt
from yrp import attribute_links as attribute_db
from yrp.attribute_links import value as _attribute_value
from yrp.stock.uom import resolve_item_uom
from yrp.utils import get_variant_attr_details, update_if_string_instance
from yrp.yrp.doctype.yrp_item.yrp_item import build_variant_attributes, get_or_create_variant, get_parent_item
from yrp.yrp.utils.ipd_engine import calculate_major_deliverables

from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import get_dia_attribute
from essdee_yrp.essdee_yrp.doctype.sd_yrp_lot.sd_yrp_lot import get_panel_colour_combination
from essdee_yrp.fabric_requirement import (
	calculate_accessory,
	calculate_cloth,
	get_cloth_combination,
	get_fabric_type,
	get_stich_details,
	get_stitching_combination,
)
from essdee_yrp.garment_bom import calculate_essdee_accessory_bom
from essdee_yrp.garment_bom_matrix import (
	_delete_generated_matrices,
	_get_variant_cloth_rows,
	ensure_garment_bom_matrices,
	get_unbuildable_variants,
	is_on_demand_garment_ipd,
	regenerate_garment_bom_matrices,
)
from essdee_yrp.item_matrix import normalize_item_matrix_row_indexes


def _regenerate_garment_ipd_matrices(ipd, *, throw_on_no_variants=True):
	variants = _garment_reference_variants(ipd)
	if not variants:
		if throw_on_no_variants:
			frappe.throw(
				_("No {0} Item Variants are available for IPD {1}.").format(
					_attribute_value(ipd.get("pack_in_stage")) or "finished-stage", ipd.name
				)
			)
		return {"count": 0, "processes": [], "skipped": []}
	if not ipd.cutting_process:
		return {"count": 0, "processes": [], "skipped": []}
	skipped = get_unbuildable_variants(ipd, variants)
	skipped_variants = {row["item_variant"] for row in skipped}
	valid_variants = [variant for variant in variants if variant not in skipped_variants]
	_delete_generated_matrices(ipd.name, ipd.cutting_process, variants)
	if valid_variants:
		regenerate_garment_bom_matrices(ipd.name, valid_variants)
	matrices = frappe.get_all(
		"YRP IPD Process Matrix",
		filters={
			"ipd": ipd.name,
			"process_name": ipd.cutting_process,
			"docstatus": ["<", 2],
		},
		fields=["name", "process_name"],
		order_by="process_name asc, name asc",
	)
	return {
		"count": len(matrices),
		"processes": list(dict.fromkeys(row.process_name for row in matrices)),
		"skipped": skipped,
	}


def regenerate_approved_ipd_matrices_on_update(doc, method=None):
	"""IPD on_update: automatically rebuild garment process matrices after saving an Approved IPD edit."""
	if any(frappe.flags.get(flag) for flag in ("in_patch", "in_migrate", "in_install")):
		return
	if doc.approval_status != "Approved" or _is_cloth_ipd(doc):
		return
	before = doc.get_doc_before_save()
	if not before or before.approval_status != "Approved":
		return
	frappe.clear_document_cache("YRP Item Production Detail", doc.name)
	doc.flags.approved_matrix_regeneration = _regenerate_garment_ipd_matrices(
		doc, throw_on_no_variants=False
	)


@frappe.whitelist()
def regenerate_ipd_process_matrices(ipd_name):
	"""Rebuild derived matrices without editing the source IPD.

	This is intentionally available for approved migrated IPDs: their authored
	configuration remains immutable while missing generated child documents are
	backfilled from that approved configuration.
	"""
	ipd = frappe.get_doc("YRP Item Production Detail", ipd_name, for_update=True)
	ipd.check_permission("write")

	if _is_cloth_ipd(ipd):
		from essdee_yrp.fabric_ipd import sync_fabric_process_matrices

		sync_fabric_process_matrices(ipd)
		matrices = frappe.get_all(
			"YRP IPD Process Matrix",
			filters={"ipd": ipd.name, "docstatus": ["<", 2]},
			fields=["name", "process_name"],
			order_by="process_name asc, name asc",
		)
		return {
			"count": len(matrices),
			"processes": list(dict.fromkeys(row.process_name for row in matrices)),
			"skipped": [],
		}

	return _regenerate_garment_ipd_matrices(ipd, throw_on_no_variants=True)


@frappe.whitelist()
def get_garment_work_order_context(work_order):
	"""Return the editable Lot quantities for the legacy ``Calculate Items`` dialog."""
	wo = frappe.get_doc("YRP Work Order", work_order)
	wo.check_permission("read")
	return get_garment_calculate_context(wo)


def get_garment_calculate_context(wo):
	"""Calculate Items context for a Work Order doc; an unsaved doc works too."""
	_validate_garment_work_order(wo)
	lot = frappe.get_doc("SD YRP Lot", wo.lot)
	ipd = frappe.get_cached_doc("YRP Item Production Detail", wo.production_detail)
	quantity_field = _quantity_field(ipd, wo.process_name, wo.get("includes_packing"))

	rows = []
	matrix_rows = []
	matrix_rows_by_key = {}
	display_attributes = []
	from yrp.yrp.doctype.yrp_item_production_detail.yrp_item_production_detail import (
		get_ipd_primary_values,
	)

	primary_values = list(get_ipd_primary_values(ipd.name) or [])
	for source in lot.get("lot_order_details") or []:
		quantity = flt(source.get(quantity_field))
		attrs = get_variant_attr_details(source.item_variant)
		visible_attrs = {key: value for key, value in attrs.items() if key != ipd.dependent_attribute}
		row = {
			"source_row": source.name,
			"item_variant": source.item_variant,
			"attributes": visible_attrs,
			"available_qty": quantity,
			"qty": quantity,
			"table_index": source.get("table_index"),
			"row_index": source.get("row_index"),
		}
		rows.append(row)

		for attribute in visible_attrs:
			if attribute != ipd.primary_item_attribute and attribute not in display_attributes:
				display_attributes.append(attribute)

		# F15's WorkOrderItemView groups the variants belonging to the same
		# Lot-order row and renders the primary attribute (normally Size) as
		# editable columns.  Keep the flat ``rows`` contract for the calculator,
		# but expose this presentation model so Desk preserves that operator UI.
		group_key = (
			cstr(source.get("table_index")),
			cstr(source.get("row_index")),
		)
		matrix_row = matrix_rows_by_key.get(group_key)
		if matrix_row is None:
			matrix_row = {
				"attributes": {
					key: value for key, value in visible_attrs.items() if key != ipd.primary_item_attribute
				},
				"values": {},
			}
			matrix_rows_by_key[group_key] = matrix_row
			matrix_rows.append(matrix_row)

		primary_value = visible_attrs.get(ipd.primary_item_attribute) or "default"
		if primary_value not in primary_values:
			primary_values.append(primary_value)
		matrix_row["values"][primary_value] = {
			"source_row": source.name,
			"item_variant": source.item_variant,
			"available_qty": quantity,
			"qty": quantity,
		}

	missing_matrix_variants = _missing_matrix_variants(ipd, wo.process_name, rows)
	return {
		"ipd": ipd.name,
		"process": wo.process_name,
		"quantity_field": quantity_field,
		"primary_attribute": ipd.primary_item_attribute,
		"primary_values": primary_values,
		"display_attributes": display_attributes,
		"matrix_rows": matrix_rows,
		"rows": rows,
		"matrix_ready": not missing_matrix_variants,
		"missing_matrix_variants": missing_matrix_variants,
	}


@frappe.whitelist()
def calculate_garment_work_order(work_order, rows, modified=None):
	"""Calculate garment deliverables/receivables from selected Lot quantities."""
	rows = frappe.parse_json(rows) if isinstance(rows, str) else rows
	wo = frappe.get_doc("YRP Work Order", work_order)
	wo.check_permission("write")
	_validate_garment_work_order(wo)
	if wo.docstatus != 0:
		frappe.throw(_("Calculate can only update a draft Work Order."))
	if modified and cstr(wo.modified) != cstr(modified):
		frappe.throw(
			_("{0} was modified after you opened it. Please refresh and try again.").format(wo.name),
			frappe.TimestampMismatchError,
		)

	lot = frappe.get_doc("SD YRP Lot", wo.lot)
	ipd = frappe.get_cached_doc("YRP Item Production Detail", wo.production_detail)
	demands = _validated_demands(lot, ipd, rows)
	if not demands:
		frappe.throw(_("Enter a quantity greater than zero for at least one row."))

	deliverables, receivables = calculate_garment_process_rows(ipd, lot, wo.process_name, demands)
	processes = _processes(wo.process_name)
	if processes[:1] == [ipd.stiching_process]:
		# Production API delivers cloth accessories to Stitching but its GRN
		# never consumes them, so they stay out of the shared process rows.
		deliverables += _stitching_cloth_accessory_deliverables(ipd, demands)
	deliverables = normalize_item_matrix_row_indexes(deliverables)
	receivables = normalize_item_matrix_row_indexes(receivables)
	if not deliverables:
		frappe.throw(_("The IPD calculation did not produce any deliverables."))
	if not receivables and not wo.get("no_receivables"):
		frappe.throw(_("The IPD calculation did not produce any receivables."))

	default_received_type = frappe.db.get_single_value("YRP Stock Settings", "default_received_type")
	if not default_received_type:
		frappe.throw(_("Set Default Received Type in YRP Stock Settings first."))

	wo.set("deliverables", [])
	for index, row in enumerate(deliverables):
		wo.append("deliverables", get_deliverable_row_values(row, index, lot.name, default_received_type))

	wo.set("receivables", [])
	for index, row in enumerate(receivables):
		qty = flt(row["qty"], 3)
		wo.append(
			"receivables",
			_filter_child_fields(
				"YRP Work Order Receivables",
				{
					**row,
					"qty": qty,
					"pending_quantity": qty,
					"lot": lot.name,
					"table_index": row.get("table_index", index),
					"row_index": cstr(row.get("row_index", index)),
				},
			),
		)

	wo.set("work_order_calculated_items", [])
	for index, demand in enumerate(demands):
		wo.append(
			"work_order_calculated_items",
			{
				"item_variant": demand["item_variant"],
				"quantity": demand["qty"],
				"table_index": demand["table_index"],
				"row_index": demand["row_index"] if demand["row_index"] is not None else index,
				"set_combination": demand["set_combination"],
			},
		)
	wo.deliverable_details = ""
	wo.receivable_details = ""
	wo.wo_colours = _colour_summary(ipd, demands)
	wo.planned_quantity = sum(flt(demand["qty"]) for demand in demands)
	wo.save()
	_update_cutting_tracking_json(wo, ipd, processes)

	if wo.get("includes_packing"):
		from essdee_yrp.finishing.box_sticker import get_missing_box_sticker_prices

		missing_prices = get_missing_box_sticker_prices(wo)
		if missing_prices:
			frappe.msgprint(
				_(
					"Lot-wise price is not set for Lot {0} in sizes: {1}. "
					"Set the price for this Lot in the Production Order before submitting."
				).format(wo.lot, ", ".join(missing_prices)),
				title=_("Work Order Calculation"),
				indicator="orange",
			)

	return {
		"deliverables": len(deliverables),
		"receivables": len(receivables),
		"calculated_items": len(demands),
	}


def get_deliverable_row_values(row, index, lot_name, received_type):
	"""Return a calculated Work Order Deliverables row for one IPD output row."""
	qty = flt(row["qty"], 3)
	return _filter_child_fields(
		"YRP Work Order Deliverables",
		{
			**row,
			"qty": qty,
			"pending_quantity": qty,
			"received_type": received_type,
			"is_calculated": 1,
			"lot": lot_name,
			"table_index": row.get("table_index", index),
			"row_index": cstr(row.get("row_index", index)),
		},
	)


def calculate_garment_process_rows(ipd, lot, process_name, demands):
	"""Return the authoritative input/output rows for garment demands.

	The same pure process calculation is used when a draft Work Order is built
	and when a Stitching GRN consumes a partial set of those saved inputs. Keeping
	that calculation in one place prevents the receipt from drifting to a second
	BOM or panel interpretation.
	"""
	processes = _processes(process_name)
	first_inputs, first_outputs = _process_rows(ipd, lot, processes[0], demands)
	last_inputs, last_outputs = _process_rows(ipd, lot, processes[-1], demands)
	deliverables = first_inputs + _accessory_rows(ipd, lot, demands, processes)
	receivables = last_outputs
	core_processes = {ipd.cutting_process, ipd.stiching_process, ipd.packing_process}
	if len(processes) > 1 and not core_processes.intersection((processes[0], processes[-1])):
		# Preserve Production API's group rule when both boundaries are IPD
		# extra processes: both boundary inputs are deliverable and both boundary
		# outputs are receivable. Main-process groups keep only the outside edges.
		deliverables += last_inputs
		receivables += first_outputs
	return _aggregate_rows(deliverables), _aggregate_rows(receivables)


def _is_cloth_ipd(ipd):
	return bool(ipd.get("is_cloth_item") or frappe.db.get_value("Item", ipd.item, "is_cloth_item"))


def _validate_garment_work_order(wo):
	if wo.get("is_rework"):
		frappe.throw(_("Use the rework item editor for a Rework Work Order."))
	if not wo.lot or not wo.process_name or not wo.production_detail:
		frappe.throw(_("Set Process, Lot, Item, and Item Production Detail first."))
	if frappe.db.get_value("YRP Process", wo.process_name, "is_cloth_process"):
		frappe.throw(_("Use Calculate Fabric Deliverables for a cloth process."))
	lot_ipd = attribute_db.get_value("SD YRP Lot", wo.lot, "production_detail")
	if lot_ipd != wo.production_detail:
		frappe.throw(_("Work Order Item Production Detail must match Lot {0}.").format(wo.lot))


def _garment_reference_variants(ipd):
	filters = {"variant_of": ipd.item}
	if ipd.dependent_attribute and _attribute_value(ipd.get("pack_in_stage")):
		parents = frappe.get_all(
			"Item Variant Attribute",
			filters={
				"parenttype": "Item",
				"attribute": ipd.dependent_attribute,
				"attribute_value": _attribute_value(ipd.pack_in_stage),
			},
			pluck="parent",
		)
		if not parents:
			return []
		filters["name"] = ["in", parents]
	return frappe.get_all("Item", filters=filters, pluck="name", order_by="name asc", limit_page_length=0)


def _processes(process_name):
	process = frappe.get_cached_doc("YRP Process", process_name)
	if not process.get("is_group"):
		return [process_name]
	processes = [row.process_name for row in process.get("process_details") or [] if row.process_name]
	if not processes:
		frappe.throw(_("Process group {0} has no sub-processes.").format(process_name))
	return processes


def _quantity_field(ipd, process_name, includes_packing=False):
	process = _processes(process_name)[0]
	if includes_packing:
		return "cut_qty"
	if process == ipd.cutting_process:
		return "quantity"
	if process == ipd.stiching_process:
		return "cut_qty"
	if process == ipd.packing_process:
		return "stich_qty"
	row = next((row for row in ipd.get("ipd_processes") or [] if row.process_name == process), None)
	if not row:
		frappe.throw(_("Mention process {0} in Item Production Detail {1}.").format(process, ipd.name))
	stage = _attribute_value(row.get("in_stage")) or row.get("stage")
	if stage == _attribute_value(ipd.stiching_in_stage):
		return "cut_qty"
	if stage == _attribute_value(ipd.pack_in_stage):
		return "stich_qty"
	if stage == _attribute_value(ipd.pack_out_stage):
		return "pack_qty"
	frappe.throw(
		_("Process {0} has no supported input stage on Item Production Detail {1}.").format(process, ipd.name)
	)


def _validated_demands(lot, ipd, rows):
	rows = rows or []
	by_name = {row.name: row for row in lot.get("lot_order_details") or []}
	demands = []
	seen = set()
	for incoming in rows:
		source_name = incoming.get("source_row")
		if not source_name or source_name in seen:
			frappe.throw(_("Each Lot row may be selected only once."))
		seen.add(source_name)
		source = by_name.get(source_name)
		if not source:
			frappe.throw(_("Unknown Lot Order Detail row {0}.").format(source_name))
		qty = flt(incoming.get("qty"))
		if qty <= 0:
			continue
		attrs = get_variant_attr_details(source.item_variant)
		if get_parent_item(source.item_variant) != ipd.item:
			frappe.throw(
				_("Item Variant {0} does not belong to IPD {1}.").format(source.item_variant, ipd.name)
			)
		demands.append(
			{
				"item_variant": source.item_variant,
				"qty": qty,
				"attrs": attrs,
				"table_index": cint(source.table_index),
				"row_index": cint(source.row_index),
				"set_combination": source.set_combination or "{}",
			}
		)
	return demands


def _missing_matrix_variants(ipd, process_name, rows):
	if ipd.cutting_process not in _processes(process_name):
		return []
	references = {row["item_variant"] for row in rows if flt(row.get("qty")) > 0}
	if not references:
		return []
	found = set(
		frappe.get_all(
			"YRP IPD Process Matrix",
			filters={
				"ipd": ipd.name,
				"process_name": ipd.cutting_process,
				"reference_item_variant": ["in", list(references)],
				"docstatus": ["<", 2],
			},
			pluck="reference_item_variant",
		)
	)
	missing = sorted(references.difference(found))
	if missing and is_on_demand_garment_ipd(ipd.name):
		return [row["item_variant"] for row in get_unbuildable_variants(ipd, missing)]
	return missing


def _process_rows(ipd, lot, process_name, demands):
	if process_name == ipd.cutting_process:
		return _cutting_inputs(ipd, process_name, demands), (
			_panel_rows(ipd, demands, _attribute_value(ipd.stiching_in_stage))
			+ _cutting_accessory_outputs(ipd, demands)
		)
	if process_name == ipd.stiching_process:
		return (
			_panel_rows(ipd, demands, _attribute_value(ipd.stiching_in_stage)),
			_stage_rows(ipd, demands, _attribute_value(ipd.pack_in_stage)),
		)
	if process_name == ipd.packing_process:
		return (
			_stage_rows(ipd, demands, _attribute_value(ipd.pack_in_stage)),
			_packing_rows(ipd, lot, demands),
		)

	process_row = next(
		(row for row in ipd.get("ipd_processes") or [] if row.process_name == process_name),
		None,
	)
	if not process_row:
		frappe.throw(_("Mention process {0} in Item Production Detail {1}.").format(process_name, ipd.name))
	in_stage = _attribute_value(process_row.get("in_stage")) or process_row.get("stage")
	out_stage = _attribute_value(process_row.get("out_stage")) or in_stage
	inputs = (
		_panel_rows(ipd, demands, in_stage, process_name=process_name)
		if in_stage == _attribute_value(ipd.stiching_in_stage)
		else _stage_rows(ipd, demands, in_stage)
	)
	outputs = (
		_panel_rows(ipd, demands, out_stage, process_name=process_name)
		if out_stage == _attribute_value(ipd.stiching_in_stage)
		else _stage_rows(ipd, demands, out_stage)
	)
	return inputs, outputs


def _cutting_inputs(ipd, process_name, demands):
	ensure_garment_bom_matrices(ipd.name, [demand["item_variant"] for demand in demands])
	missing = [
		demand["item_variant"]
		for demand in demands
		if not frappe.db.exists(
			"YRP IPD Process Matrix",
			{
				"ipd": ipd.name,
				"process_name": process_name,
				"reference_item_variant": demand["item_variant"],
				"docstatus": ["<", 2],
			},
		)
	]
	if missing:
		frappe.throw(
			_(
				"IPD {0} has no generated Cutting matrix for {1}. Open the IPD and click "
				"Generate / Regenerate IPD Process Matrix."
			).format(ipd.name, ", ".join(missing[:5]))
		)
	calculated = calculate_major_deliverables(
		ipd.name,
		[{"item_variant": row["item_variant"], "qty": row["qty"]} for row in demands],
		process_names=[process_name],
	)
	cloth_splits = _cutting_cloth_fabric_type_splits(ipd, demands)
	main_label = get_fabric_type("cloth")
	rows = []
	for row in calculated:
		required_qty = flt(row.get("required_qty"), 3)
		if required_qty <= 0:
			continue
		variant = row["item_variant"]
		splits = cloth_splits.get(variant)
		if not splits:
			rows.append(
				{
					"item_variant": variant,
					"qty": required_qty,
					"uom": row.get("uom"),
					"set_combination": "{}",
				}
			)
			continue
		ordered_types = sorted(splits.items(), key=lambda item: (item[0] != main_label, item[0]))
		total_weight = sum(flt(w) for _ft, w in ordered_types)
		if len(ordered_types) == 1 or total_weight <= 0:
			rows.append(
				{
					"item_variant": variant,
					"qty": required_qty,
					"uom": row.get("uom"),
					"set_combination": "{}",
					"fabric_type": ordered_types[0][0],
				}
			)
			continue
		remaining = required_qty
		for idx, (fabric_type, weight) in enumerate(ordered_types):
			if idx == len(ordered_types) - 1:
				share = flt(remaining, 3)
			else:
				share = flt(required_qty * flt(weight) / total_weight, 3)
				remaining = flt(remaining - share, 3)
			if share <= 0:
				continue
			rows.append(
				{
					"item_variant": variant,
					"qty": share,
					"uom": row.get("uom"),
					"set_combination": "{}",
					"fabric_type": fabric_type,
				}
			)
	return rows


def _cutting_cloth_fabric_type_splits(ipd, demands):
	"""Return {cloth_variant: {fabric_type: weight}} for Cutting deliverables."""
	if not (ipd.get("cutting_items_json") and ipd.get("cloth_detail")):
		return {}
	if not all(demand.get("attrs") for demand in demands):
		return {}
	cloth_items = {row.name1: row.cloth for row in ipd.get("cloth_detail") or [] if row.name1 and row.cloth}
	if not cloth_items:
		return {}
	try:
		cloth_combination = get_cloth_combination(ipd)
		stitching_combination = get_stitching_combination(ipd)
	except Exception:
		return {}
	splits = {}
	for demand in demands:
		attrs = {key: value for key, value in demand["attrs"].items() if key != ipd.dependent_attribute}
		qty = flt(demand.get("qty"))
		if qty <= 0:
			continue
		try:
			cloth_rows = calculate_cloth(ipd, attrs, qty, cloth_combination, stitching_combination)
			accessory_rows = calculate_accessory(ipd, cloth_combination, stitching_combination, attrs, qty)
		except Exception:
			return {}
		for req in (*cloth_rows, *accessory_rows):
			cloth_item = cloth_items.get(req.get("cloth_type"))
			if not cloth_item or flt(req.get("quantity")) <= 0:
				continue
			variant = get_or_create_variant(
				cloth_item,
				{
					ipd.packing_attribute: _attribute_value(req["colour"]),
					get_dia_attribute(): _attribute_value(req["dia"]),
				},
			)
			fabric_type = get_fabric_type(req.get("requirement_type"), req.get("accessory_name"))
			by_type = splits.setdefault(variant, {})
			by_type[fabric_type] = by_type.get(fabric_type, 0.0) + flt(req["quantity"])
	return splits


def _cutting_accessory_outputs(ipd, demands, precision=3):
	"""Return the legacy Cutting receivable rows for cut cloth accessories."""
	accessory_types = update_if_string_instance(ipd.get("accessory_clothtype_json")) or {}
	if not accessory_types:
		return []
	cloth_combination = get_cloth_combination(ipd)
	stitching_combination = get_stitching_combination(ipd)
	cloth_items = {row.name1: row.cloth for row in ipd.get("cloth_detail") or [] if row.name1 and row.cloth}
	rows = []
	for demand in demands:
		attrs = {key: value for key, value in demand["attrs"].items() if key != ipd.dependent_attribute}
		for requirement in calculate_accessory(
			ipd,
			cloth_combination,
			stitching_combination,
			attrs,
			demand["qty"],
		):
			cloth_item = cloth_items.get(requirement["cloth_type"])
			if not cloth_item:
				frappe.throw(
					_("Accessory cloth type {0} is not mapped in Cloth Detail.").format(
						requirement["cloth_type"]
					)
				)
			variant = get_or_create_variant(
				cloth_item,
				{
					ipd.packing_attribute: _attribute_value(requirement["colour"]),
					get_dia_attribute(): _attribute_value(requirement["dia"]),
				},
			)
			rows.append(
				{
					"item_variant": variant,
					"qty": flt(requirement["quantity"], precision),
					"uom": frappe.db.get_value("Item", cloth_item, "stock_uom"),
					"set_combination": "{}",
					"table_index": demand["table_index"],
					"row_index": demand["row_index"],
					"is_accessory": 1,
					"fabric_type": get_fabric_type("accessory", requirement.get("accessory_name")),
				}
			)
	return rows


def _stitching_cloth_accessory_deliverables(ipd, demands):
	"""Return one cloth accessory row per (variant, fabric_type), like Production API's Stitching calculation."""
	totals = {}
	for row in _cutting_accessory_outputs(ipd, demands, precision=None):
		key = (row["item_variant"], row.get("fabric_type") or "")
		total = totals.setdefault(key, {**row, "qty": 0})
		total["qty"] += flt(row["qty"])
	return [{**row, "qty": flt(row["qty"], 3)} for row in totals.values()]


def _panel_rows(ipd, demands, stage, process_name=None):
	combination = get_stitching_combination(ipd)
	panel_counts = combination.get("stitching_attribute_count") or {}
	panel_colours = combination.get("stitching_combination") or {}
	allowed_panels = None
	if process_name:
		embellishments = update_if_string_instance(ipd.get("emblishment_details_json")) or {}
		if embellishments.get(process_name):
			allowed_panels = set(embellishments[process_name])
	rows = []
	set_parts = get_stich_details(ipd) if ipd.get("is_set_item") else {}
	set_panel_colours = get_panel_colour_combination(ipd) if ipd.get("is_set_item") else {}
	for demand in demands:
		attrs = dict(demand["attrs"])
		major_colour = attrs.get(ipd.packing_attribute)
		if ipd.get("is_set_item"):
			set_combination = update_if_string_instance(demand["set_combination"])
			mapped = set_panel_colours[set_combination["major_colour"]]
		else:
			mapped = panel_colours.get(major_colour) or {}
		for panel, count in panel_counts.items():
			if allowed_panels is not None and panel not in allowed_panels:
				continue
			if ipd.get("is_set_item") and set_parts.get(panel) != attrs.get(ipd.set_item_attribute):
				continue
			panel_attrs = dict(attrs)
			panel_attrs[ipd.stiching_attribute] = panel
			panel_attrs[ipd.packing_attribute] = mapped.get(panel) or major_colour
			variant = get_or_create_variant(
				ipd.item,
				build_variant_attributes(panel_attrs, stage, ipd.name),
				dependent_attr=ipd.dependent_attribute_mapping,
			)
			rows.append(
				{
					"item_variant": variant,
					"qty": flt(demand["qty"] * flt(count), 3),
					"set_combination": demand["set_combination"],
					"table_index": demand["table_index"],
					"row_index": f"{demand['table_index']}{demand['row_index']}{len(rows)}",
				}
			)
	return rows


def _stage_rows(ipd, demands, stage):
	rows = []
	for demand in demands:
		variant = get_or_create_variant(
			ipd.item,
			build_variant_attributes(demand["attrs"], stage, ipd.name),
			dependent_attr=ipd.dependent_attribute_mapping,
		)
		rows.append(
			{
				"item_variant": variant,
				"qty": demand["qty"],
				"set_combination": demand["set_combination"],
				"table_index": demand["table_index"],
				"row_index": demand["row_index"],
			}
		)
	return rows


def _packing_rows(ipd, lot, demands):
	dynamic_ratio = bool(
		ipd.get("based_on_other_attribute_mapping") and ipd.get("packing_mode") == "Size Ratio Packing"
	)
	mapped_size_wise = bool(
		ipd.get("based_on_other_attribute_mapping") and ipd.get("packing_mode") == "Size Wise Packing"
	)
	parts_count = (
		len(
			{
				_attribute_value(row.set_item_attribute_value)
				for row in ipd.get("stiching_item_details") or []
				if _attribute_value(row.set_item_attribute_value)
			}
		)
		or 1
	)
	rows = []
	for demand in demands:
		attrs = dict(demand["attrs"])
		size = attrs.get(ipd.primary_item_attribute)
		if not size:
			continue
		quantity = flt(demand["qty"])
		if not (dynamic_ratio or mapped_size_wise):
			quantity /= parts_count
			input_uom = resolve_item_uom(demand["item_variant"]).uom
			output_variant = get_or_create_variant(
				ipd.item,
				build_variant_attributes(
					{ipd.primary_item_attribute: size}, _attribute_value(ipd.pack_out_stage), ipd.name
				),
				dependent_attr=ipd.dependent_attribute_mapping,
			)
			output_uom = resolve_item_uom(output_variant).uom
			quantity = math.ceil(quantity * _uom_factor(ipd.item, input_uom, output_uom))
		else:
			output_variant = get_or_create_variant(
				ipd.item,
				build_variant_attributes(
					{ipd.primary_item_attribute: size}, _attribute_value(ipd.pack_out_stage), ipd.name
				),
				dependent_attr=ipd.dependent_attribute_mapping,
			)
		rows.append(
			{
				"item_variant": output_variant,
				"qty": quantity,
				"set_combination": "{}",
				"table_index": 0,
				# Packed output has no colour, so every colour's share of a size is one receivable.
				"row_index": 0,
			}
		)
	return rows


def _uom_factor(item_name, from_uom, to_uom):
	if from_uom == to_uom:
		return 1
	item = frappe.get_cached_doc("Item", item_name)
	factors = {row.uom: flt(row.conversion_factor) for row in item.get("uoms") or [] if row.uom}
	from_factor = factors.get(from_uom)
	to_factor = factors.get(to_uom)
	if not from_factor or not to_factor:
		frappe.throw(
			_("Missing UOM conversion from {0} to {1} on Item {2}.").format(from_uom, to_uom, item_name)
		)
	return from_factor / to_factor


def _accessory_rows(ipd, lot, demands, processes):
	calculated = calculate_essdee_accessory_bom(
		ipd.name,
		[{"item_variant": row["item_variant"], "qty": row["qty"]} for row in demands],
		lot,
		process_names=processes,
	)
	process_set = set(processes)
	return [
		{
			"item_variant": row["item_variant"],
			"qty": flt(row["required_qty"], 3),
			"uom": row.get("uom"),
			"set_combination": "{}",
		}
		for row in calculated
		if row.get("process_name") in process_set and flt(row.get("required_qty")) > 0
	]


def _aggregate_rows(rows):
	aggregated = {}
	for row in rows:
		qty = flt(row.get("qty"))
		if qty <= 0:
			continue
		combination = update_if_string_instance(row.get("set_combination")) or {}
		key = (
			row.get("item_variant"),
			tuple(sorted(combination.items())),
			row.get("uom"),
			row.get("table_index"),
			cstr(row.get("row_index")),
			row.get("fabric_type") or "",
		)
		if key not in aggregated:
			aggregated[key] = {
				**row,
				"qty": 0,
				"set_combination": frappe.as_json(combination),
			}
		aggregated[key]["qty"] += qty
	return list(aggregated.values())


def _filter_child_fields(doctype, values):
	meta = frappe.get_meta(doctype)
	return {key: value for key, value in values.items() if meta.get_field(key)}


def _colour_summary(ipd, demands):
	colours = list(
		dict.fromkeys(
			row["attrs"].get(ipd.packing_attribute)
			for row in demands
			if row["attrs"].get(ipd.packing_attribute)
		)
	)
	return ", ".join(colours) if colours else "All"


def _update_cutting_tracking_json(work_order, ipd, processes):
	cut_stage_processes = {
		row.process_name
		for row in ipd.get("ipd_processes") or []
		if (_attribute_value(row.get("in_stage")) or row.get("stage"))
		== _attribute_value(ipd.stiching_in_stage)
	}
	sets_received = ipd.cutting_process in processes or bool(cut_stage_processes.intersection(processes))
	sets_delivered = ipd.stiching_process in processes or bool(cut_stage_processes.intersection(processes))
	if not (sets_received or sets_delivered):
		work_order.completed_items_json = "{}"
		work_order.incompleted_items_json = "{}"
		work_order.wo_delivered_completed_json = "{}"
		work_order.wo_delivered_incompleted_json = "{}"
		work_order.save()
		return

	from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan import (
		get_complete_incomplete_structure,
	)
	from essdee_yrp.essdee_yrp.doctype.sd_yrp_lot.sd_yrp_lot import fetch_order_item_details

	items = fetch_order_item_details(work_order.get("work_order_calculated_items") or [], ipd.name)
	complete, incomplete = get_complete_incomplete_structure(ipd.name, items)
	if sets_received:
		work_order.completed_items_json = complete
		work_order.incompleted_items_json = incomplete
	if sets_delivered:
		work_order.wo_delivered_completed_json = complete
		work_order.wo_delivered_incompleted_json = incomplete
	work_order.save()

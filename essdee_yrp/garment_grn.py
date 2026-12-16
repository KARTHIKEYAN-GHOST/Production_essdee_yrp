"""Garment-process GRN consumption rows.

Production API treated an ordinary, non-group embellishment process (for
example Printing: Cut -> Cut) as a one-to-one conversion: every received panel
also consumes the same panel variant from the supplier warehouse.  Base YRP
owns the stock posting; this Essdee hook supplies that company-specific
``grn_deliverables`` calculation before submission.
"""

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt
from yrp.yrp.doctype.yrp_item.yrp_item import get_parent_item

from essdee_yrp.fabric_grn import QTY_TOLERANCE, populate_grn_deliverables


@frappe.whitelist()
def get_grn_calculation_context(goods_received_note):
	"""Return the saved Work Order demand as an editable GRN matrix.

	Production API's Calculate button did not calculate from the current stock
	balance or from arbitrary Lot rows. It replayed the exact
	``work_order_calculated_items`` saved when the Work Order was built. Keep that
	lineage here and use the F16 garment calculator for the resulting outputs.
	"""
	grn = frappe.get_doc("YRP Goods Received Note", goods_received_note)
	grn.check_permission("read")
	work_order, ipd = _validate_grn_calculation(grn)
	context = _calculated_item_context(work_order, ipd)
	context.update(
		{
			"default_received_type": frappe.db.get_single_value(
				"YRP Stock Settings", "default_received_type"
			),
			"modified": cstr(grn.modified),
		}
	)
	return context


@frappe.whitelist()
def calculate_grn_receivables(
	goods_received_note,
	rows,
	received_type,
	modified=None,
):
	"""Replace one Received-Type split with outputs for selected WO demand.

	Other Received-Type quantities already entered on the draft are retained.
	The saved draft is rebuilt from authoritative Work Order Receivable rows so
	item/UOM/reference/dimension metadata cannot be supplied by the browser.
	"""
	rows = frappe.parse_json(rows) if isinstance(rows, str) else rows
	grn = frappe.get_doc("YRP Goods Received Note", goods_received_note)
	grn.check_permission("write")
	work_order, ipd = _validate_grn_calculation(grn)
	if modified and cstr(grn.modified) != cstr(modified):
		frappe.throw(
			_("{0} was modified after the Calculate dialog opened. Reload and try again.").format(grn.name),
			frappe.TimestampMismatchError,
		)
	if not received_type or not frappe.db.exists("YRP Received Type", received_type):
		frappe.throw(_("Select a valid Received Type."))

	demands = _validated_grn_demands(work_order, ipd, rows)
	if not demands:
		frappe.throw(_("Enter a quantity greater than zero for at least one row."))
	from essdee_yrp.garment_work_order import calculate_garment_process_rows

	lot = frappe.get_cached_doc("SD YRP Lot", work_order.lot)
	_inputs, outputs = calculate_garment_process_rows(ipd, lot, work_order.process_name, demands)
	if not outputs:
		frappe.throw(_("The Work Order calculation did not produce any receivables."))

	desired_by_receivable = {}
	for output in outputs:
		quantity = flt(output.get("qty"))
		if quantity <= 0:
			continue
		allocations = _allocate_calculated_receivables(
			work_order, output, capped=not grn.get("additional_grn")
		)
		for target, allocated_quantity in allocations:
			desired_by_receivable[target.name] = (
				flt(desired_by_receivable.get(target.name)) + allocated_quantity
			)

	from yrp.stock.dimensions import apply_dimension_defaults
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import (
		_apply_dimension_values_to_rows,
		_get_production_group_dimensions,
	)

	from essdee_yrp.secondary_uom.editor import group_items_for_ui

	canonical_rows = get_calculation_base_rows(grn, work_order, desired_by_receivable, received_type)
	canonical_rows = _apply_calculated_receivable_quantities(
		canonical_rows,
		desired_by_receivable,
		received_type,
	)
	_apply_dimension_values_to_rows(canonical_rows, _get_production_group_dimensions(work_order))
	apply_dimension_defaults(canonical_rows)

	# Keep the same one-logical-SKU/size layout used when a GRN is first opened.
	from essdee_yrp.overrides.goods_received_note import (
		normalize_cutting_grn_row_indexes,
	)

	canonical_rows = normalize_cutting_grn_row_indexes(canonical_rows)
	item_details = group_items_for_ui(canonical_rows, "YRP Goods Received Note")
	grn.item_details = frappe.as_json(item_details)
	grn.save()
	return {
		"name": grn.name,
		"received_type": received_type,
		"received_rows": len(canonical_rows),
		"total_quantity": sum(flt(row.get("quantity")) for row in canonical_rows),
	}


def _validate_grn_calculation(grn):
	if grn.docstatus != 0:
		frappe.throw(_("Calculate can update only a draft Goods Received Note."))
	if grn.get("against") != "YRP Work Order" or not grn.get("against_id"):
		frappe.throw(_("Calculate is available only for a Work Order Goods Received Note."))
	if any(
		grn.get(fieldname)
		for fieldname in (
			"is_return",
			"is_rework",
			"includes_packing",
			"cutting_laysheet",
			"cut_panel_movement",
			"from_closed_wo_sewing_details",
		)
	):
		frappe.throw(_("Calculate is not available for this Goods Received Note mode."))

	work_order = frappe.get_doc("YRP Work Order", grn.against_id)
	if work_order.docstatus != 1 or work_order.get("open_status") == "Close":
		frappe.throw(_("Work Order {0} must be submitted and open.").format(work_order.name))
	if not work_order.get("work_order_calculated_items"):
		frappe.throw(_("Work Order {0} has no saved calculated items.").format(work_order.name))
	if not work_order.get("production_detail") or not work_order.get("lot"):
		frappe.throw(
			_("Work Order {0} is missing its Lot or Item Production Detail.").format(work_order.name)
		)
	ipd = frappe.get_cached_doc("YRP Item Production Detail", work_order.production_detail)
	if ipd.get("is_cloth_item"):
		frappe.throw(_("Use the fabric receipt flow for a cloth Work Order."))
	return work_order, ipd


def _calculated_item_context(work_order, ipd):
	from yrp.utils import get_variant_attr_details
	from yrp.yrp.doctype.yrp_item_production_detail.yrp_item_production_detail import (
		get_ipd_primary_values,
	)

	primary_values = list(get_ipd_primary_values(ipd.name) or [])
	display_attributes = []
	matrix_rows = []
	matrix_rows_by_key = {}
	flat_rows = []
	for index, source in enumerate(work_order.get("work_order_calculated_items") or []):
		quantity = flt(source.get("quantity"))
		if not source.get("item_variant") or quantity <= 0:
			continue
		attributes = get_variant_attr_details(source.item_variant)
		visible_attributes = {
			key: value for key, value in attributes.items() if key != ipd.get("dependent_attribute")
		}
		flat_rows.append(
			{
				"source_row": source.name,
				"item_variant": source.item_variant,
				"attributes": visible_attributes,
				"available_qty": quantity,
				"qty": quantity,
				"table_index": source.get("table_index"),
				"row_index": source.get("row_index"),
			}
		)
		for attribute in visible_attributes:
			if attribute != ipd.get("primary_item_attribute") and attribute not in display_attributes:
				display_attributes.append(attribute)

		group_key = (
			cstr(source.get("table_index")),
			cstr(source.get("row_index") if source.get("row_index") not in (None, "") else index),
		)
		matrix_row = matrix_rows_by_key.get(group_key)
		if matrix_row is None:
			matrix_row = {
				"attributes": {
					key: value
					for key, value in visible_attributes.items()
					if key != ipd.get("primary_item_attribute")
				},
				"values": {},
			}
			matrix_rows_by_key[group_key] = matrix_row
			matrix_rows.append(matrix_row)

		primary_value = visible_attributes.get(ipd.get("primary_item_attribute")) or "default"
		if primary_value not in primary_values:
			primary_values.append(primary_value)
		matrix_row["values"][primary_value] = {
			"source_row": source.name,
			"item_variant": source.item_variant,
			"available_qty": quantity,
			"qty": quantity,
		}

	return {
		"primary_attribute": ipd.get("primary_item_attribute"),
		"primary_values": primary_values,
		"display_attributes": display_attributes,
		"matrix_rows": matrix_rows,
		"rows": flat_rows,
	}


def _validated_grn_demands(work_order, ipd, rows):
	from yrp.utils import get_variant_attr_details

	calculated = {row.name: row for row in work_order.get("work_order_calculated_items") or []}
	demands = []
	seen = set()
	for incoming in rows or []:
		source_name = incoming.get("source_row")
		if not source_name or source_name in seen:
			frappe.throw(_("Each calculated Work Order row may be selected only once."))
		seen.add(source_name)
		source = calculated.get(source_name)
		if not source:
			frappe.throw(_("Unknown Work Order Calculated Item row {0}.").format(source_name))
		quantity = flt(incoming.get("qty"))
		if quantity <= 0:
			continue
		if get_parent_item(source.item_variant) != ipd.item:
			frappe.throw(
				_("Item Variant {0} does not belong to IPD {1}.").format(source.item_variant, ipd.name)
			)
		demands.append(
			{
				"item_variant": source.item_variant,
				"qty": quantity,
				"attrs": get_variant_attr_details(source.item_variant),
				"table_index": cint(source.get("table_index")),
				"row_index": cint(source.get("row_index")),
				"set_combination": source.get("set_combination") or "{}",
			}
		)
	return demands


def _matching_calculated_receivables(work_order, output):
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _normal_json

	candidates = [
		row
		for row in work_order.get("receivables") or []
		if row.item_variant == output.get("item_variant")
		and _normal_json(row.get("set_combination")) == _normal_json(output.get("set_combination"))
	]
	for fieldname in ("table_index", "row_index"):
		value = output.get(fieldname)
		if value in (None, ""):
			continue
		exact = [row for row in candidates if cstr(row.get(fieldname)) == cstr(value)]
		if exact:
			candidates = exact
	return sorted(
		candidates,
		key=lambda row: (cint(row.get("idx")), cstr(row.get("name"))),
	)


def get_calculation_base_rows(grn, work_order, desired_by_receivable, received_type):
	"""Return the draft rows Calculate fills: pending rows, or every receivable for an Additional GRN."""
	if grn.get("additional_grn"):
		from essdee_yrp.additional_grn import get_receivable_rows

		return get_receivable_rows(work_order, grn.get("items") or [])
	from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import (
		_pending_receivable_rows,
	)

	delivery_challan = (
		frappe.get_doc("YRP Delivery Challan", grn.delivery_challan) if grn.delivery_challan else None
	)
	rows = _pending_receivable_rows(
		work_order,
		existing_rows=grn.get("items") or [],
		delivery_challan=delivery_challan,
	)
	return _include_calculated_receivable_rows(rows, work_order, desired_by_receivable, received_type)


def _allocate_calculated_receivables(work_order, output, *, capped=True):
	"""Allocate one calculated SKU output across matching WO receivable rows.

	A Work Order can legitimately contain multiple logical rows with the same
	variant and dimensions (for example repeated panel requirements).  Desk
	calculation fills those rows in document order up to each row's live pending
	quantity.  Calculate never refuses a quantity: any excess goes to the first
	matching row and Submit applies the delivered-based receipt check.
	"""
	candidates = _matching_calculated_receivables(work_order, output)
	if not candidates:
		frappe.throw(
			_("No pending Work Order receivable matches calculated item {0}.").format(
				output.get("item_variant")
			)
		)

	requested = flt(output.get("qty"))
	if not capped:
		# Like production_api, an Additional GRN takes the whole output on the first match.
		return [(candidates[0], requested)]

	remaining = requested
	allocated = {}
	for target in candidates:
		quantity = round(min(remaining, max(flt(target.get("pending_quantity")), 0)), 6)
		if quantity > QTY_TOLERANCE:
			allocated[target.name] = quantity
			remaining = round(remaining - quantity, 6)
		if remaining <= QTY_TOLERANCE:
			break
	if remaining > QTY_TOLERANCE:
		first = candidates[0].name
		allocated[first] = round(flt(allocated.get(first)) + remaining, 6)
	return [(target, allocated[target.name]) for target in candidates if target.name in allocated]


def _apply_calculated_receivable_quantities(rows, desired_by_receivable, received_type):
	result = []
	for source in rows or []:
		row = frappe._dict(source)
		if (row.get("received_type") or "") == (received_type or ""):
			row.quantity = flt(desired_by_receivable.get(row.get("ref_docname")))
			row.stock_qty = row.quantity * (flt(row.get("conversion_factor")) or 1)
		if flt(row.get("quantity")) > 0:
			result.append(row)
	return result


def _include_calculated_receivable_rows(rows, work_order, desired_by_receivable, received_type):
	"""Add selected output rows even when their current WO pending is zero.

	Calculate is a draft-entry aid, not a submit gate.  The base pending-row
	builder deliberately omits fully received outputs, but the owner may still
	recalculate the draft and let the authoritative Work Order/pending/input
	checks report at Submit.  All row identity and item metadata still come from
	the saved Work Order Receivable, never from the browser.
	"""
	result = [frappe._dict(row) for row in rows or []]
	existing = {(row.get("ref_docname"), row.get("received_type") or "") for row in result}
	selected_type = received_type or ""
	for target in work_order.get("receivables") or []:
		if target.name not in desired_by_receivable:
			continue
		if (target.name, selected_type) in existing:
			continue
		base_row_index = target.row_index if target.row_index not in (None, "") else target.idx - 1
		row = frappe._dict(
			item_variant=target.item_variant,
			quantity=0,
			uom=target.uom,
			pending_quantity=flt(target.pending_quantity),
			max_receivable_quantity=max(flt(target.pending_quantity), 0),
			ref_doctype="YRP Work Order Receivables",
			ref_docname=target.name,
			table_index=target.table_index,
			row_index=(f"{base_row_index}::{received_type}" if received_type else base_row_index),
			set_combination=target.set_combination,
			rate=target.cost,
		)
		if received_type:
			row.received_type = received_type
		result.append(row)
		existing.add((target.name, selected_type))
	return result


def before_validate(doc, method=None):
	if _is_stitching_garment_grn(doc):
		populate_grn_deliverables(doc, calculate_stitching_consumption_plan(doc))
	elif _is_identity_garment_grn(doc):
		populate_grn_deliverables(doc, calculate_identity_consumption_plan(doc))


def calculate_stitching_consumption_plan(doc):
	"""Calculate exact panel/accessory inputs for each received Stitching row."""
	if not _is_stitching_garment_grn(doc):
		return []

	from essdee_yrp.fabric_grn import _allocate_to_work_order_deliverables
	from essdee_yrp.garment_work_order import calculate_garment_process_rows

	work_order = frappe.get_doc("YRP Work Order", doc.against_id)
	ipd = frappe.get_cached_doc("YRP Item Production Detail", work_order.production_detail)
	lot = frappe.get_cached_doc("SD YRP Lot", work_order.lot)
	receivables = {row.name: row for row in work_order.get("receivables") or []}
	required_rows = []
	for received in doc.get("items") or []:
		quantity = flt(received.get("quantity"))
		if quantity <= 0:
			continue
		source = _find_receivable(receivables, received, work_order.name)
		demands = [_garment_demand(source, quantity)]
		inputs, _outputs = calculate_garment_process_rows(ipd, lot, work_order.process_name, demands)
		for row in inputs:
			required_rows.append(
				{
					**row,
					"goods_received_note_item": received.name,
					"received_item_variant": received.item_variant,
				}
			)

	return _allocate_to_work_order_deliverables(required_rows, work_order, doc, exact_business_key=True)


def calculate_stitching_packing_consumption_plan(doc):
	"""Calculate panel/accessory inputs for boxes received on a Stitching-to-Packing Work Order.

	Packed pieces are split over the Work Order garment rows like a Packing
	receipt, then each garment consumes the group's IPD inputs like Stitching.
	"""
	if not _is_stitching_packing_grn(doc):
		return []

	from essdee_yrp.fabric_grn import _allocate_to_work_order_deliverables
	from essdee_yrp.finishing.packing_grn import get_packed_garment_allocations
	from essdee_yrp.garment_work_order import calculate_garment_process_rows

	work_order = frappe.get_doc("YRP Work Order", doc.against_id)
	ipd = frappe.get_cached_doc("YRP Item Production Detail", work_order.production_detail)
	lot = frappe.get_cached_doc("SD YRP Lot", work_order.lot)
	unconsumed = get_unconsumed_garments_by_row(work_order, ipd, lot)
	required_rows = []
	for output, garments in get_packed_garment_allocations(doc, work_order, ipd, unconsumed):
		demands = [_garment_demand(garment, quantity) for garment, quantity in garments]
		inputs, _outputs = calculate_garment_process_rows(ipd, lot, work_order.process_name, demands)
		required_rows.extend(
			{**row, "goods_received_note_item": output.name, "received_item_variant": output.item_variant}
			for row in inputs
		)
	return _allocate_to_work_order_deliverables(required_rows, work_order, doc, exact_business_key=True)


def get_unconsumed_garments_by_row(work_order, ipd, lot):
	"""Garments each calculated row can still make from its delivered, not yet consumed panels."""
	from essdee_yrp.fabric_grn import _matching_input_sources, _work_order_input_sources
	from essdee_yrp.garment_work_order import calculate_garment_process_rows

	sources = _work_order_input_sources(work_order)
	unconsumed = {}
	for row in work_order.get("work_order_calculated_items") or []:
		planned = flt(row.quantity)
		capacities = []
		if planned > 0:
			demand = _garment_demand(row, planned)
			inputs, _outputs = calculate_garment_process_rows(ipd, lot, work_order.process_name, [demand])
			for required in inputs:
				if flt(required.get("qty")) <= 0 or get_parent_item(required["item_variant"]) != ipd.item:
					continue
				source = _matching_input_sources(sources, required, work_order, True)[0]
				available = source["available_stock_qty"] / source["factor"]
				capacities.append(available * planned / flt(required["qty"]))
		unconsumed[row.name] = max(min(capacities), 0) if capacities else 0
	return unconsumed


def _garment_demand(garment, quantity):
	from yrp.utils import get_variant_attr_details

	return {
		"item_variant": garment.item_variant,
		"qty": quantity,
		"attrs": get_variant_attr_details(garment.item_variant),
		"table_index": garment.get("table_index"),
		"row_index": garment.get("row_index"),
		"set_combination": garment.get("set_combination") or "{}",
	}


def get_stitching_delivered_quantity(work_order, receivable):
	"""Garments the delivered panels of one Stitching receivable can make; None when no panel matches.

	Accessories are other items and do not cap the receipt; the supplier stock
	check at Submit still gates their consumption.
	"""
	from essdee_yrp.fabric_grn import _matching_input_sources, _work_order_input_sources
	from essdee_yrp.garment_work_order import calculate_garment_process_rows

	ordered = flt(receivable.get("qty"))
	if ordered <= 0:
		return None
	ipd = frappe.get_cached_doc("YRP Item Production Detail", work_order.production_detail)
	lot = frappe.get_cached_doc("SD YRP Lot", work_order.lot)
	demand = _garment_demand(receivable, ordered)
	inputs, _outputs = calculate_garment_process_rows(ipd, lot, work_order.process_name, [demand])
	sources = _work_order_input_sources(work_order)
	capacities = []
	for required in inputs:
		if flt(required.get("qty")) <= 0 or get_parent_item(required["item_variant"]) != ipd.item:
			continue
		source = _matching_input_sources(sources, required, work_order, True)[0]["row"]
		delivered = flt(source.qty) - flt(source.pending_quantity)
		capacities.append(delivered * ordered / flt(required["qty"]))
	return flt(min(capacities), 6) if capacities else None


def validate_stitching_receivable_allowance(doc, work_order):
	"""Cap each received Stitching output by its delivered panels, not its ordered qty.

	Returns the remaining allowance per Work Order Receivable name.
	"""
	from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import (
		_remaining_receivable_allowance,
		_wo_excess_percentage,
	)

	receivables = {row.name: row for row in work_order.get("receivables") or []}
	totals = {}
	for received in doc.get("items") or []:
		quantity = flt(received.get("quantity"))
		if quantity > 0:
			source = _find_receivable(receivables, received, work_order.name)
			totals[source.name] = flt(totals.get(source.name)) + quantity

	excess_pct = _wo_excess_percentage(work_order.name)
	allowances = {}
	for name, total in totals.items():
		target = receivables[name]
		delivered = get_stitching_delivered_quantity(work_order, target)
		allowance = flt(
			_remaining_receivable_allowance(target.qty, target.pending_quantity, excess_pct, delivered), 6
		)
		if total > allowance + QTY_TOLERANCE:
			base_label = (
				_("delivered {0}").format(delivered)
				if delivered is not None
				else _("ordered {0}").format(flt(target.qty))
			)
			frappe.throw(
				_("Work Order {0} can receive only {1} more of {2} ({3}), but the GRN requires {4}.").format(
					work_order.name, allowance, target.item_variant, base_label, flt(total, 6)
				)
			)
		allowances[name] = allowance
	return allowances


def calculate_identity_consumption_plan(doc):
	"""Map each received embellishment row to its exact inputs and WO rows.

	The panel itself is an identity input, but garment Work Orders can also carry
	process-owned accessories (for example a fusing sticker).  Those accessories
	are calculated from the same saved Work Order demand and apportioned across
	that demand's outputs, so partial receipts consume a deterministic fraction
	without counting the accessory once per panel.
	"""
	if not _is_identity_garment_grn(doc):
		return []

	from yrp.stock.utils import get_conversion_factor, get_stock_balance
	from yrp.yrp.doctype.yrp_work_order.yrp_work_order import _stock_dimension_values

	work_order = frappe.get_doc("YRP Work Order", doc.against_id)
	# ``is_calculated`` describes how a Work Order row was populated; it does
	# not change whether the submitted row is a valid stock source.  Migrated
	# and manually-added deliverables can legitimately have it unset, and an
	# identity garment GRN must still consume the exact matching panel row.
	deliverables = list(work_order.get("deliverables") or [])
	remaining_by_deliverable = {
		row.name: max(flt(row.qty) - flt(row.pending_quantity) - flt(row.stock_update), 0)
		for row in deliverables
	}
	rows = []
	for received in doc.get("items") or []:
		quantity = flt(received.get("quantity"))
		if quantity <= 0:
			continue
		source = _find_deliverable(deliverables, received, work_order.name)
		available = flt(remaining_by_deliverable.get(source.name))
		if quantity > available + QTY_TOLERANCE:
			frappe.throw(
				_(
					"Work Order {0} has only {1} available for identity input {2}, "
					"but received row {3} requires {4}."
				).format(
					work_order.name,
					flt(max(available, 0), 6),
					received.item_variant,
					received.idx,
					flt(quantity, 6),
				)
			)
		conversion = get_conversion_factor(source.item_variant, source.uom)
		factor = flt(conversion.get("conversion_factor")) or 1
		dimensions = _stock_dimension_values(work_order, source)
		_balance, balance_rate = get_stock_balance(
			source.item_variant,
			doc.from_warehouse,
			posting_date=doc.posting_date,
			posting_time=doc.posting_time,
			with_valuation_rate=True,
			**dimensions,
		)
		rows.append(
			{
				"goods_received_note_item": received.name,
				"received_item_variant": received.item_variant,
				"item_variant": source.item_variant,
				"quantity": quantity,
				"stock_qty": flt(quantity * factor, 6),
				"uom": source.uom,
				"stock_uom": conversion.get("stock_uom") or source.uom,
				"conversion_factor": factor,
				"work_order_deliverable": source.name,
				"valuation_rate": flt(source.get("valuation_rate") or source.get("rate") or balance_rate),
				"dimensions": dimensions,
				"set_combination": received.get("set_combination") or {},
			}
		)
		remaining_by_deliverable[source.name] = available - quantity

	rows.extend(_calculate_identity_accessory_plan(doc, work_order))
	return rows


def _calculate_identity_accessory_plan(doc, work_order):
	"""Return mapped non-garment inputs for an identity garment receipt.

	The saved Work Order remains the stock authority.  Its calculated demand is
	replayed one row at a time only to recover the output-to-accessory route that
	was used when the Work Order was built.  Replaying one demand at a time also
	keeps size/colour-specific accessories separate.
	"""
	from yrp.utils import get_variant_attr_details
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _normal_json

	from essdee_yrp.fabric_grn import _allocate_to_work_order_deliverables
	from essdee_yrp.garment_work_order import calculate_garment_process_rows

	calculated = [
		row
		for row in work_order.get("work_order_calculated_items") or []
		if row.item_variant and flt(row.quantity) > 0
	]
	receivables = {row.name: row for row in work_order.get("receivables") or []}
	if not calculated or not receivables:
		return []

	variant_parent = {}

	def get_cached_parent_item(item_variant):
		if item_variant not in variant_parent:
			variant_parent[item_variant] = get_parent_item(item_variant)
		return variant_parent[item_variant]

	accessory_variants = {
		row.item_variant
		for row in work_order.get("deliverables") or []
		if row.item_variant
		and row.get("is_calculated")
		and get_cached_parent_item(row.item_variant) != work_order.item
	}
	if not accessory_variants:
		return []

	ipd = frappe.get_cached_doc("YRP Item Production Detail", work_order.production_detail)
	lot = frappe.get_cached_doc("SD YRP Lot", work_order.lot)
	routes = []
	for source in calculated:
		demand = {
			"item_variant": source.item_variant,
			"qty": flt(source.quantity),
			"attrs": get_variant_attr_details(source.item_variant),
			"table_index": source.get("table_index"),
			"row_index": source.get("row_index"),
			"set_combination": source.get("set_combination") or "{}",
		}
		inputs, outputs = calculate_garment_process_rows(ipd, lot, work_order.process_name, [demand])
		accessories = [row for row in inputs if row.get("item_variant") in accessory_variants]
		positive_outputs = [row for row in outputs if flt(row.get("qty")) > 0]
		# Keep routes that legitimately require no accessory too. Another size or
		# colour in the same Work Order may own the accessory variant; receiving
		# this output must resolve to its empty route instead of being rejected as
		# unmapped.
		if positive_outputs:
			routes.append(
				{
					"accessories": accessories,
					"outputs": positive_outputs,
					"total_output_qty": sum(flt(row.get("qty")) for row in positive_outputs),
				}
			)

	def output_matches(receivable, output):
		if receivable.item_variant != output.get("item_variant"):
			return False
		if _normal_json(receivable.get("set_combination")) != _normal_json(output.get("set_combination")):
			return False
		receivable_index = receivable.get("table_index")
		output_index = output.get("table_index")
		return bool(
			receivable_index in (None, "")
			or output_index in (None, "")
			or str(receivable_index) == str(output_index)
		)

	required = []
	for received in doc.get("items") or []:
		quantity = flt(received.get("quantity"))
		if quantity <= 0:
			continue
		receivable = _find_receivable(receivables, received, work_order.name)
		variant_routes = [
			route
			for route in routes
			if any(receivable.item_variant == output.get("item_variant") for output in route["outputs"])
		]
		# Migrated/manual Work Orders may carry an exact identity panel row that
		# was not generated from a calculated garment demand. The panel remains a
		# valid stock input, but there is no authoritative accessory route to
		# infer. Calculated variants still fail closed below on an ambiguous or
		# mismatched combination/index.
		if not variant_routes:
			continue
		matching_routes = [
			route
			for route in variant_routes
			if any(output_matches(receivable, output) for output in route["outputs"])
		]
		if len(matching_routes) != 1:
			frappe.throw(
				_(
					"Received embellishment row {0} matches {1} calculated accessory routes in Work Order {2}; expected exactly one."
				).format(received.idx, len(matching_routes), work_order.name)
			)
		route = matching_routes[0]
		share = quantity / flt(route["total_output_qty"])
		for accessory in route["accessories"]:
			accessory_qty = flt(accessory.get("qty")) * share
			if accessory_qty <= QTY_TOLERANCE:
				continue
			required.append(
				{
					"goods_received_note_item": received.name,
					"received_item_variant": received.item_variant,
					"item_variant": accessory["item_variant"],
					"qty": flt(accessory_qty, 6),
					"uom": accessory.get("uom"),
					"set_combination": accessory.get("set_combination") or "{}",
				}
			)

	if not required:
		return []
	return _allocate_to_work_order_deliverables(required, work_order, doc, exact_business_key=True)


def _is_identity_garment_grn(grn):
	if grn.get("against") != "YRP Work Order" or not grn.get("against_id"):
		return False
	if (
		grn.get("is_return")
		or grn.get("is_rework")
		or grn.get("additional_grn")
		or grn.get("includes_packing")
		or grn.get("cutting_laysheet")
	):
		return False

	work_order = frappe.get_cached_doc("YRP Work Order", grn.against_id)
	if not work_order.get("production_detail") or not work_order.get("process_name"):
		return False
	ipd = frappe.get_cached_doc("YRP Item Production Detail", work_order.production_detail)
	if ipd.get("is_cloth_item"):
		return False
	if work_order.process_name in {
		ipd.get("cutting_process"),
		ipd.get("stiching_process"),
		ipd.get("packing_process"),
	}:
		return False
	if frappe.db.get_value("YRP Process", work_order.process_name, "is_group"):
		return False

	process_row = next(
		(
			row
			for row in (ipd.get("ipd_processes") or [])
			if row.get("process_name") == work_order.process_name
		),
		None,
	)
	return bool(process_row)


def _get_regular_garment_receipt(grn):
	"""Return ``(work_order, ipd)`` for a regular garment Work Order receipt, else None."""
	if grn.get("against") != "YRP Work Order" or not grn.get("against_id"):
		return None
	if (
		grn.get("is_return")
		or grn.get("is_rework")
		or grn.get("additional_grn")
		or grn.get("includes_packing")
		or grn.get("cutting_laysheet")
		or grn.get("from_closed_wo_sewing_details")
	):
		return None

	work_order = frappe.get_cached_doc("YRP Work Order", grn.against_id)
	if not work_order.get("production_detail") or not work_order.get("process_name"):
		return None
	ipd = frappe.get_cached_doc("YRP Item Production Detail", work_order.production_detail)
	if ipd.get("is_cloth_item"):
		return None
	return work_order, ipd


def _is_stitching_garment_grn(grn):
	"""Return whether this is the regular configured Stitching receipt route."""
	receipt = _get_regular_garment_receipt(grn)
	if not receipt:
		return False
	work_order, ipd = receipt
	return bool(ipd.get("stiching_process") and work_order.process_name == ipd.stiching_process)


def _is_stitching_packing_grn(grn):
	"""Return whether this receipt packs boxes for a Stitching-to-Packing group Work Order."""
	from essdee_yrp.garment_work_order import _processes

	receipt = _get_regular_garment_receipt(grn)
	if not receipt:
		return False
	work_order, ipd = receipt
	if not ipd.get("stiching_process") or not ipd.get("packing_process"):
		return False
	processes = _processes(work_order.process_name)
	return (
		len(processes) > 1 and processes[0] == ipd.stiching_process and processes[-1] == ipd.packing_process
	)


def _find_receivable(receivables, received, work_order_name):
	"""Resolve and validate the exact Work Order output owned by a GRN row."""
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _normal_json

	if received.get("ref_doctype") not in (None, "", "YRP Work Order Receivables"):
		frappe.throw(_("Received row {0} is not linked to a Work Order Receivable.").format(received.idx))
	source = receivables.get(received.get("ref_docname"))
	if not source:
		frappe.throw(
			_("Received row {0} is not owned by Work Order {1}. Reload the GRN from that Work Order.").format(
				received.idx, work_order_name
			)
		)
	if (
		source.item_variant != received.item_variant
		or (received.get("uom") and source.get("uom") != received.get("uom"))
		or _normal_json(source.get("set_combination")) != _normal_json(received.get("set_combination"))
	):
		frappe.throw(
			_("Received row {0} does not match Work Order Receivable {1}.").format(received.idx, source.name)
		)
	# A Work Order receivable owns one pending output quantity, while the GRN
	# editor may split that quantity into any configured Received Type.  The
	# selected output bucket therefore must not be forced back to the receivable
	# template's default type.  Lot remains part of the production identity.
	for fieldname in ("lot",):
		value = received.get(fieldname)
		if value and source.get(fieldname) != value:
			frappe.throw(
				_("Received row {0} {1} does not match Work Order Receivable {2}.").format(
					received.idx, fieldname, source.name
				)
			)
	return source


def _find_deliverable(deliverables, received, work_order_name):
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _normal_json

	candidates = [
		row
		for row in deliverables
		if row.item_variant == received.item_variant
		and (not received.get("uom") or row.get("uom") == received.get("uom"))
	]
	received_combination = _normal_json(received.get("set_combination"))
	candidates = [
		row for row in candidates if _normal_json(row.get("set_combination")) == received_combination
	]

	lot = received.get("lot")
	if lot:
		candidates = [row for row in candidates if row.get("lot") == lot]
	# The received row's type grades the output (e.g. Printing Mistake); like
	# production_api, the consumed input is the panel sent in the default type.
	if len(candidates) > 1:
		default_type = frappe.db.get_single_value("YRP Stock Settings", "default_received_type")
		candidates = [row for row in candidates if (row.get("received_type") or default_type) == default_type]

	if len(candidates) == 1:
		return candidates[0]
	if len(candidates) > 1:
		frappe.throw(
			_("Received panel {0} matches multiple Deliverables in Work Order {1}.").format(
				received.item_variant, work_order_name
			)
		)
	frappe.throw(
		_("Received panel {0} is not a Deliverable in Work Order {1}.").format(
			received.item_variant, work_order_name
		)
	)

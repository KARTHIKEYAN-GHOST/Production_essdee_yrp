"""Consume only the inputs a user enters on a manual-entry Work Order GRN.

A YRP Process with ``is_manual_entry_in_grn`` is never calculated. The user's
``grn_deliverables`` rows (Consumed Materials) are the whole consumption: each
entry is matched to its Work Order input row and, at submit, spread over the
received rows in proportion to their quantity so base YRP values every output.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt


def is_manual_entry_grn(grn):
	process = grn.get("process_name")
	if not process and grn.get("against") == "YRP Work Order" and grn.get("against_id"):
		process = frappe.db.get_value("YRP Work Order", grn.against_id, "process_name")
	return bool(process and cint(frappe.get_cached_value("YRP Process", process, "is_manual_entry_in_grn")))


def is_auto_calculated_row(row):
	"""A draft entry never carries an output link; only a calculated plan row does."""
	return bool(row.get("goods_received_note_item"))


def get_manual_entries(grn, work_order):
	"""Return ``(row, source)`` for every positive entered row."""
	from essdee_yrp.fabric_grn import _work_order_input_sources

	sources = _work_order_input_sources(work_order)
	entries = []
	for row in grn.get("grn_deliverables") or []:
		if is_auto_calculated_row(row) or not row.get("item_variant") or flt(row.get("quantity")) <= 0:
			continue
		entries.append((row, get_entry_source(row, sources, work_order)))
	return entries


def get_entry_source(row, sources, work_order):
	candidates = [
		source
		for source in sources
		if source["row"].item_variant == row.item_variant
		and (not row.get("work_order_deliverable") or source["row"].name == row.work_order_deliverable)
	]
	for fieldname in ("lot", "received_type"):
		if row.get(fieldname):
			candidates = [
				source for source in candidates if source["dimensions"].get(fieldname) == row.get(fieldname)
			]
	if not candidates:
		frappe.throw(
			_("Consumed Materials row {0}: {1} is not an input of Work Order {2}.").format(
				row.idx, row.item_variant, work_order.name
			),
			title=_("Input Not On Work Order"),
		)
	return candidates[0]


def prepare_manual_entries(grn):
	"""Draft save: keep only entered rows and fill their Work Order input details."""
	grn.is_manual_entry = 1
	rows = grn.get("grn_deliverables") or []
	entered = [row for row in rows if not is_auto_calculated_row(row)]
	if len(entered) != len(rows):
		frappe.msgprint(
			_(
				"Auto-calculated Consumed Materials were removed. This process consumes only the inputs you enter."
			),
			indicator="orange",
			alert=True,
		)
	grn.set("grn_deliverables", entered)
	if not entered:
		return
	work_order = frappe.get_doc("YRP Work Order", grn.against_id)
	kept = []
	for row, source in get_manual_entries(grn, work_order):
		set_entry_details(row, source)
		kept.append(row)
	grn.set("grn_deliverables", kept)


def set_entry_details(row, source):
	deliverable = source["row"]
	dimensions = source["dimensions"]
	row.work_order_deliverable = deliverable.name
	row.uom = deliverable.uom
	row.stock_uom = source["stock_uom"]
	row.conversion_factor = source["factor"]
	row.stock_qty = flt(flt(row.quantity) * source["factor"], 6)
	row.lot = dimensions.get("lot")
	row.received_type = dimensions.get("received_type")
	row.stock_dimensions = frappe.as_json(dimensions)
	row.set_combination = deliverable.get("set_combination") or {}


def calculate_manual_consumption_plan(grn, work_order_doc=None):
	"""Spread each entry over the positive outputs; stock is checked strictly."""
	from essdee_yrp.fabric_grn import _allocate_to_work_order_deliverables

	work_order = work_order_doc or frappe.get_doc("YRP Work Order", grn.against_id)
	entries = get_manual_entries(grn, work_order)
	outputs = [row for row in grn.get("items") or [] if flt(row.get("stock_qty") or row.get("quantity")) > 0]
	if not entries or not outputs:
		return []
	demands = []
	for row, source in entries:
		demands.extend(split_entry_over_outputs(row, source["row"], outputs))
	return _allocate_to_work_order_deliverables(demands, work_order, grn)


def split_entry_over_outputs(row, deliverable, outputs):
	total = sum(flt(output.get("stock_qty") or output.get("quantity")) for output in outputs)
	remaining = flt(row.quantity, 6)
	demands = []
	for position, output in enumerate(outputs):
		is_last = position == len(outputs) - 1
		weight = flt(output.get("stock_qty") or output.get("quantity"))
		qty = remaining if is_last else flt(flt(row.quantity) * weight / total, 6)
		remaining = flt(remaining - qty, 6)
		demands.append(
			{
				"goods_received_note_item": output.name,
				"received_item_variant": output.item_variant,
				"item_variant": deliverable.item_variant,
				"qty": qty,
				"uom": deliverable.uom,
				"work_order_deliverable": deliverable.name,
			}
		)
	return demands


@frappe.whitelist()
def get_manual_consumption_options(work_order: str) -> dict:
	"""Return the Work Order input rows a manual-entry GRN may consume."""
	from essdee_yrp.fabric_grn import _work_order_input_sources

	doc = frappe.get_doc("YRP Work Order", work_order)
	doc.check_permission("read")
	if not is_manual_entry_grn(frappe._dict(process_name=doc.process_name)):
		return {"is_manual_entry": False, "options": []}
	return {
		"is_manual_entry": True,
		"options": [source_option(source) for source in _work_order_input_sources(doc)],
	}


def source_option(source):
	row = source["row"]
	return {
		"work_order_deliverable": row.name,
		"item_variant": row.item_variant,
		"uom": row.uom,
		"lot": source["dimensions"].get("lot"),
		"received_type": source["dimensions"].get("received_type"),
		"delivered_qty": flt(row.qty) - flt(row.pending_quantity),
		"consumed_qty": flt(row.stock_update),
	}


def uses_manual_planner(grn):
	from essdee_yrp.overrides.goods_received_note import _new_consumption_plan_kind

	return is_manual_entry_grn(grn) and _new_consumption_plan_kind(grn) == "manual"


def get_manual_consumption_context(grn) -> dict:
	"""The /web Consumed Materials editor: one quantity per Work Order input row."""
	if not uses_manual_planner(grn):
		return {"enabled": False}
	from essdee_yrp.fabric_grn import _supplier_stock, _work_order_input_sources

	entered = {}
	for row in grn.get("grn_deliverables") or []:
		if cint(grn.docstatus) == 0 and is_auto_calculated_row(row):
			continue
		key = row.get("work_order_deliverable")
		entered[key] = flt(entered.get(key, 0) + flt(row.quantity), 6)
	stock_cache = {}
	options = []
	for source in _work_order_input_sources(frappe.get_doc("YRP Work Order", grn.against_id)):
		option = source_option(source)
		option["quantity"] = entered.get(option["work_order_deliverable"], 0)
		if grn.get("from_warehouse"):
			option["supplier_stock"] = flt(
				_supplier_stock(option["item_variant"], source["dimensions"], grn, stock_cache)[0]
			)
		options.append(option)
	return {"enabled": True, "editable": cint(grn.docstatus) == 0, "options": options}


def set_entered_quantities(grn, quantities):
	"""Replace the entered rows from /web ``[{work_order_deliverable, quantity}]``."""
	if not uses_manual_planner(grn):
		return
	from essdee_yrp.fabric_grn import _work_order_input_sources

	sources = {
		source["row"].name: source
		for source in _work_order_input_sources(frappe.get_doc("YRP Work Order", grn.against_id))
	}
	grn.set("grn_deliverables", [])
	for entry in quantities or []:
		quantity = flt(entry.get("quantity"))
		if quantity <= 0:
			continue
		source = sources.get(entry.get("work_order_deliverable"))
		if not source:
			frappe.throw(
				_("Consumed Materials must be an input row of Work Order {0}.").format(grn.against_id)
			)
		row = grn.append(
			"grn_deliverables", {"item_variant": source["row"].item_variant, "quantity": quantity}
		)
		set_entry_details(row, source)

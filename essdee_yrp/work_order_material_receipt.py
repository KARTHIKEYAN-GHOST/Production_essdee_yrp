import json

import frappe
from frappe import _
from frappe.utils import flt
from yrp.stock.dimensions import get_dimension_fieldnames
from yrp.stock.shortage import get_stock_qty_precision
from yrp.stock.utils import get_last_sle_rate
from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _get_warehouse_for_supplier

from essdee_yrp.cutting.movement import get_location_address
from essdee_yrp.secondary_uom.rule import read_secondary_quantities

TARGET_DOCTYPES = ("YRP Stock Entry", "YRP Delivery Challan")


def can_create_material_receipt() -> bool:
	return all(frappe.has_permission(doctype, ptype="create") for doctype in TARGET_DOCTYPES)


def get_open_work_order(work_order, for_update=False):
	doc = frappe.get_doc("YRP Work Order", work_order, for_update=for_update)
	doc.check_permission("read")
	if doc.docstatus != 1 or doc.open_status != "Open":
		frappe.throw(_("Work Order {0} must be submitted and open.").format(frappe.bold(doc.name)))
	for doctype in TARGET_DOCTYPES:
		frappe.has_permission(doctype, ptype="create", throw=True)
	return doc


def get_supplier_warehouse(doc):
	warehouse = _get_warehouse_for_supplier(doc.supplier)
	if not warehouse:
		frappe.throw(
			_("Supplier {0} needs exactly one enabled Warehouse to receive stock.").format(
				frappe.bold(doc.supplier)
			)
		)
	return warehouse


def get_row_dimensions(doc, deliverable):
	return {
		fieldname: deliverable.get(fieldname) or doc.get(fieldname)
		for fieldname in get_dimension_fieldnames()
		if deliverable.get(fieldname) or doc.get(fieldname)
	}


@frappe.whitelist()
def get_material_receipt_rows(work_order: str) -> dict:
	"""Deliverables prefilled with pending quantity (deliverable quantity when none is pending)."""
	doc = get_open_work_order(work_order)
	warehouse = get_supplier_warehouse(doc)
	rows = []
	for deliverable in doc.get("deliverables") or []:
		dimensions = get_row_dimensions(doc, deliverable)
		pending = flt(deliverable.pending_quantity)
		rate, _matched = get_last_sle_rate(deliverable.item_variant, warehouse=warehouse, **dimensions)
		rows.append(
			{
				"deliverable": deliverable.name,
				"item_variant": deliverable.item_variant,
				"uom": deliverable.uom,
				"deliverable_qty": flt(deliverable.qty),
				"pending_quantity": pending,
				"qty": pending if pending > 0 else flt(deliverable.qty),
				"rate": flt(rate),
				**dimensions,
			}
		)
	return {"work_order": doc.name, "supplier": doc.supplier, "warehouse": warehouse, "rows": rows}


def get_validated_rows(doc, rows):
	rows = frappe.parse_json(rows) if isinstance(rows, str) else rows
	if not rows:
		frappe.throw(_("Keep at least one row to receive."))
	deliverables = {row.name: row for row in doc.get("deliverables") or []}
	precision = get_stock_qty_precision()
	selected = []
	seen = set()
	for index, row in enumerate(rows, start=1):
		deliverable = deliverables.get(row.get("deliverable"))
		if not deliverable:
			frappe.throw(_("Row {0}: not a deliverable of Work Order {1}.").format(index, doc.name))
		if deliverable.name in seen:
			frappe.throw(_("Row {0}: {1} is listed twice.").format(index, deliverable.item_variant))
		seen.add(deliverable.name)
		qty = flt(row.get("qty"), precision)
		rate = flt(row.get("rate"))
		if qty <= 0:
			frappe.throw(_("Row {0}: Quantity must be greater than zero.").format(index))
		if rate < 0:
			frappe.throw(_("Row {0}: Rate cannot be negative.").format(index))
		selected.append((deliverable, qty, rate))
	return selected


def get_secondary_quantities(deliverable, qty):
	"""Each of the deliverable's secondary quantities, for the share of it being received."""
	if not flt(deliverable.qty):
		return "[]"
	share = qty / flt(deliverable.qty)
	return json.dumps(
		[
			{"uom": entry["uom"], "qty": flt(entry["qty"] * share, 3)}
			for entry in read_secondary_quantities(deliverable)
		]
	)


def build_receipt(doc, warehouse, selected):
	receipt = frappe.new_doc("YRP Stock Entry")
	receipt.update(
		{
			"purpose": "Material Receipt",
			"to_warehouse": warehouse,
			"to_supplier": doc.supplier,
			"against": "YRP Work Order",
			"against_id": doc.name,
		}
	)
	for index, (deliverable, qty, rate) in enumerate(selected):
		receipt.append(
			"items",
			{
				"item": deliverable.item_variant,
				"qty": qty,
				"uom": deliverable.uom,
				"rate": rate,
				"allow_zero_valuation_rate": int(not rate),
				"secondary_quantities": get_secondary_quantities(deliverable, qty),
				"against": "YRP Work Order Deliverables",
				"against_id_detail": deliverable.name,
				"table_index": 0,
				"row_index": index,
				**get_row_dimensions(doc, deliverable),
			},
		)
	return receipt


def build_delivery_challan(doc, warehouse, selected):
	address = get_location_address(doc.supplier, doc.get("supplier_address"))
	challan = frappe.new_doc("YRP Delivery Challan")
	challan.update(
		{
			"work_order": doc.name,
			"supplier": doc.supplier,
			"from_location": doc.supplier,
			"from_warehouse": warehouse,
			"to_warehouse": warehouse,
			"from_address": address,
			"supplier_address": address,
			# Received stock carries no cut bundles, even on a bundle-tracked Lot.
			"allow_non_bundle": 1,
		}
	)
	for deliverable, qty, _rate in selected:
		challan.append(
			"items",
			{
				"item_variant": deliverable.item_variant,
				"qty": qty,
				"delivered_quantity": qty,
				"uom": deliverable.uom,
				"secondary_quantities": get_secondary_quantities(deliverable, qty),
				"ref_doctype": "YRP Work Order Deliverables",
				"ref_docname": deliverable.name,
				"table_index": deliverable.table_index,
				"row_index": deliverable.row_index,
				"set_combination": deliverable.set_combination,
				**get_row_dimensions(doc, deliverable),
			},
		)
	return challan


@frappe.whitelist(methods=["POST"])
def create_material_receipt(work_order: str, rows) -> dict:
	"""Receive the rows at the WO supplier, then deliver them against the WO from and to that supplier."""
	doc = get_open_work_order(work_order, for_update=True)
	selected = get_validated_rows(doc, rows)
	warehouse = get_supplier_warehouse(doc)

	receipt = build_receipt(doc, warehouse, selected)
	challan = build_delivery_challan(doc, warehouse, selected)
	receipt.comments = _("Material Receipt for Work Order {0}").format(doc.name)
	receipt.insert()
	challan.comments = _("Material Receipt {0} received at {1}").format(receipt.name, doc.supplier)
	challan.insert()
	receipt.comments = _("Material Receipt for Work Order {0}; delivered by Delivery Challan {1}").format(
		doc.name, challan.name
	)
	receipt.save()
	receipt.submit()
	challan.submit()
	return {"stock_entry": receipt.name, "delivery_challan": challan.name}

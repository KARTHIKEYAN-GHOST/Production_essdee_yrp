import json

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, nowdate, nowtime

from essdee_yrp.secondary_uom.ledger import (
	CLOSE_QTY_TOLERANCE,
	CLOSE_QUANTITIES_FIELD,
	DOCTYPE,
	WORK_ORDER_CLOSE,
	get_bucket_filters,
	get_outgoing_movements,
	get_secondary_balance,
)
from essdee_yrp.secondary_uom.rule import get_variant_secondary_uoms


@frappe.whitelist()
def get_close_secondary_rows(work_order):
	"""Each Deliverable leftover a close writes off that has Manage Stock UOMs, with the Secondary Qty
	this Work Order still has at the supplier and the qty to write off: the one entered earlier, else
	the estimate. UOMs the Work Order has none of are left out."""
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _get_warehouse_for_supplier

	from essdee_yrp.work_order_close import get_close_write_offs

	doc = frappe.get_doc(WORK_ORDER_CLOSE, work_order)
	doc.check_permission("read")
	warehouse = _get_warehouse_for_supplier(doc.supplier)
	if doc.docstatus != 1 or doc.open_status == "Close" or not warehouse:
		return []
	posting_date, posting_time = nowdate(), nowtime()
	entered = get_entered_quantities(doc)
	vouchers = get_work_order_vouchers(doc.name)
	at = get_datetime(f"{posting_date} {posting_time}")
	rows = []
	for plan in get_close_write_offs(doc, warehouse, posting_date, posting_time):
		row = get_close_secondary_row(doc, warehouse, plan, at, vouchers)
		if row["quantities"]:
			apply_entered_quantities(row, entered.get(row["deliverable"]))
			rows.append(row)
	return rows


def get_close_secondary_row(doc, warehouse, plan, at, vouchers):
	item = plan["deliverable"].item_variant
	uoms = get_variant_secondary_uoms(item).mandatory
	sle = frappe._dict(
		plan["dimensions"],
		item=item,
		warehouse=warehouse,
		voucher_type=WORK_ORDER_CLOSE,
		voucher_no=doc.name,
		qty=-plan["stock_quantity"],
		qty_after_transaction=plan["balance_after"],
		posting_datetime=at,
	)
	estimate = {movement.uom: -flt(movement.qty) for movement in get_outgoing_movements(sle, uoms)}
	quantities = []
	for uom in uoms:
		bucket = frappe._dict(sle, secondary_uom=uom)
		held = min(get_work_order_secondary(bucket, vouchers), get_secondary_balance(bucket, at))
		if flt(held, 3) > 0:
			quantities.append(
				{
					"uom": uom,
					"work_order_qty": flt(held, 3),
					"qty": min(flt(estimate.get(uom), 3), flt(held, 3)),
				}
			)
	return {
		"deliverable": plan["deliverable"].name,
		"item_variant": item,
		"qty": flt(plan["stock_quantity"], 3),
		"uom": plan["stock_uom"],
		"quantities": quantities,
	}


def get_work_order_vouchers(work_order):
	"""The Work Order, its submitted Delivery Challans and GRNs (returns included), and their Stock Entries."""
	challans = frappe.get_all(
		"YRP Delivery Challan", filters={"work_order": work_order, "docstatus": 1}, pluck="name"
	)
	grns = frappe.get_all(
		"YRP Goods Received Note",
		filters={"against": WORK_ORDER_CLOSE, "against_id": work_order, "docstatus": 1},
		pluck="name",
	)
	if challans:
		grns += frappe.get_all(
			"YRP Goods Received Note",
			filters={"delivery_challan": ("in", challans), "docstatus": 1},
			pluck="name",
		)
	sources = [work_order, *challans, *grns]
	entries = frappe.get_all(
		"YRP Stock Entry", filters={"against_id": ("in", sources), "docstatus": 1}, pluck="name"
	)
	return list({*sources, *entries})


def get_work_order_secondary(bucket, vouchers):
	"""Secondary Qty the Work Order's own vouchers moved into and out of this supplier bucket."""
	filters = {**get_bucket_filters(bucket, with_uom=True), "voucher_no": ("in", vouchers)}
	return max(sum(frappe.get_all(DOCTYPE, filters=filters, pluck="qty")), 0)


def apply_entered_quantities(row, entered):
	if not entered or abs(flt(entered.get("qty")) - row["qty"]) > CLOSE_QTY_TOLERANCE:
		return
	given = {entry["uom"]: flt(entry["qty"]) for entry in entered.get("quantities") or []}
	for quantity in row["quantities"]:
		quantity["qty"] = given.get(quantity["uom"], 0)


def get_entered_quantities(doc):
	return frappe.parse_json(doc.get(CLOSE_QUANTITIES_FIELD) or "{}") or {}


@frappe.whitelist()
def save_close_secondary_quantities(work_order, quantities):
	"""Keep the Secondary Qty left at the supplier, entered before closing from Desk."""
	doc = frappe.get_doc(WORK_ORDER_CLOSE, work_order)
	doc.check_permission("write")
	set_close_secondary_quantities(doc, quantities)


def set_close_secondary_quantities(doc, quantities):
	"""Store {deliverable: [{uom, qty}]} for the close, each within what the supplier holds."""
	quantities = frappe.parse_json(quantities) if isinstance(quantities, str) else quantities
	if not quantities:
		return
	stored = {}
	for row in get_close_secondary_rows(doc.name):
		given = {entry["uom"]: flt(entry.get("qty")) for entry in quantities.get(row["deliverable"]) or []}
		for quantity in row["quantities"]:
			validate_entered_qty(row, quantity, given.get(quantity["uom"], 0))
		entries = [{"uom": q["uom"], "qty": given.get(q["uom"], 0)} for q in row["quantities"]]
		stored[row["deliverable"]] = {"qty": row["qty"], "quantities": entries}
	value = json.dumps(stored) if stored else None
	frappe.db.set_value(WORK_ORDER_CLOSE, doc.name, CLOSE_QUANTITIES_FIELD, value, update_modified=False)
	doc.set(CLOSE_QUANTITIES_FIELD, value)


def validate_entered_qty(row, quantity, qty):
	if qty < 0:
		frappe.throw(_("{0}: {1} left cannot be negative.").format(row["item_variant"], quantity["uom"]))
	if qty > quantity["work_order_qty"] + CLOSE_QTY_TOLERANCE:
		frappe.throw(
			_("{0}: this Work Order has only {1} {2} at the supplier.").format(
				row["item_variant"], quantity["work_order_qty"], quantity["uom"]
			),
			title=_("Secondary Qty Too High"),
		)

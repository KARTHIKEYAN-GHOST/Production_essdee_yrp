"""SD YRP Material Request workspace service for Fabric Store, Accessory Store, and Work Orders."""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate

from essdee_yrp.essdee_yrp.doctype.sd_yrp_material_request.sd_yrp_material_request import (
	ALLOWED_AGAINST_DOCTYPES,
	resolve_against_context,
)
from essdee_yrp.web_common import assert_expected_modified, parse_mapping, permission_flags

DOCTYPE = "SD YRP Material Request"
PERMISSIONS = ("read", "write", "create", "submit", "cancel", "delete", "amend")


def _load_locked(name: str, permission: str, expected_modified: str | None = None):
	doc = frappe.get_doc(DOCTYPE, name)
	doc.check_permission(permission)
	if expected_modified:
		assert_expected_modified(doc, expected_modified)
	return doc


def _linked_delivery_challans(mr_names: list[str]) -> dict[str, list[dict]]:
	"""{mr_name: [dc summary dicts]} for readable non-deleted DCs created against each Material Request."""
	names = list(dict.fromkeys(name for name in mr_names if name))
	if not names or not frappe.db.has_column("YRP Delivery Challan", "material_request"):
		return {}
	if not frappe.has_permission("YRP Delivery Challan", ptype="read"):
		return {}
	rows = frappe.get_list(
		"YRP Delivery Challan",
		filters={"material_request": ["in", names]},
		fields=[
			"name",
			"material_request",
			"docstatus",
			"posting_date",
			"total_delivered_qty",
			"from_warehouse",
			"to_warehouse",
			"supplier",
			"supplier_name",
			"modified",
		],
		order_by="creation desc",
		limit_page_length=0,
	)
	grouped: dict[str, list[dict]] = defaultdict(list)
	for row in rows:
		mr = row.get("material_request")
		if mr:
			grouped[mr].append(
				{
					"name": row["name"],
					"docstatus": cint(row.get("docstatus")),
					"posting_date": str(row.get("posting_date")) if row.get("posting_date") else None,
					"total_delivered_qty": flt(row.get("total_delivered_qty"), 3),
					"from_warehouse": row.get("from_warehouse") or "",
					"to_warehouse": row.get("to_warehouse") or "",
					"supplier": row.get("supplier_name") or row.get("supplier") or "",
					"modified": str(row.get("modified")) if row.get("modified") else None,
				}
			)
	return dict(grouped)


def _linked_stock_entries(mr_names: list[str]) -> dict[str, list[dict]]:
	"""{mr_name: [stock entry summary dicts]} for readable Stock Entries created against each Material Request."""
	names = list(dict.fromkeys(name for name in mr_names if name))
	if not names or not frappe.db.has_column("YRP Stock Entry", "material_request"):
		return {}
	if not frappe.has_permission("YRP Stock Entry", ptype="read"):
		return {}
	rows = frappe.get_list(
		"YRP Stock Entry",
		filters={"material_request": ["in", names]},
		fields=[
			"name",
			"material_request",
			"docstatus",
			"purpose",
			"posting_date",
			"from_warehouse",
			"to_warehouse",
			"from_supplier",
			"to_supplier",
			"modified",
		],
		order_by="creation desc",
		limit_page_length=0,
	)
	if not rows:
		return {}
	se_names = [row["name"] for row in rows]
	qty_by_se: dict[str, float] = defaultdict(float)
	for detail in frappe.get_all(
		"YRP Stock Entry Detail",
		filters={"parent": ["in", se_names], "parenttype": "YRP Stock Entry"},
		fields=["parent", "qty"],
		limit_page_length=0,
	):
		qty_by_se[detail["parent"]] += flt(detail.get("qty"))

	grouped: dict[str, list[dict]] = defaultdict(list)
	for row in rows:
		mr = row.get("material_request")
		if mr:
			grouped[mr].append(
				{
					"name": row["name"],
					"docstatus": cint(row.get("docstatus")),
					"purpose": row.get("purpose") or "",
					"posting_date": str(row.get("posting_date")) if row.get("posting_date") else None,
					"total_qty": flt(qty_by_se.get(row["name"]), 3),
					"from_warehouse": row.get("from_warehouse") or "",
					"to_warehouse": row.get("to_warehouse") or "",
					"from_supplier": row.get("from_supplier") or "",
					"to_supplier": row.get("to_supplier") or "",
					"modified": str(row.get("modified")) if row.get("modified") else None,
				}
			)
	return dict(grouped)


def get_delivered_quantities_for_mr(
	mr_name: str,
	*,
	include_draft: bool = False,
	exclude_dc: str | None = None,
	exclude_se: str | None = None,
) -> tuple[dict[str, float], dict[tuple[str, str], float], dict[str, float]]:
	"""DC + Stock Entry quantities against `mr_name`, keyed by ref_docname, (item, lot), and item.

	When `include_draft=True`, counts both Draft and Submitted documents (`docstatus in (0, 1)`)
	so creating a DC or Stock Entry immediately reserves/consumes the requested material.
	"""
	if not mr_name:
		return {}, {}, {}
	by_ref: dict[str, float] = defaultdict(float)
	by_key: dict[tuple[str, str], float] = defaultdict(float)
	by_item: dict[str, float] = defaultdict(float)
	docstatus_filter = ["in", [0, 1]] if include_draft else 1

	if frappe.db.has_column("YRP Delivery Challan", "material_request"):
		dc_filters: dict = {"material_request": mr_name, "docstatus": docstatus_filter}
		if exclude_dc:
			dc_filters["name"] = ["!=", exclude_dc]
		dc_names = frappe.get_all("YRP Delivery Challan", filters=dc_filters, pluck="name")
		if dc_names:
			for row in frappe.get_all(
				"YRP Delivery Challan Item",
				filters={"parent": ["in", dc_names], "parenttype": "YRP Delivery Challan"},
				fields=["ref_docname", "item_variant", "lot", "delivered_quantity", "qty"],
				limit_page_length=0,
			):
				qty = flt(row.get("delivered_quantity") or row.get("qty"))
				if qty <= 0:
					continue
				if row.get("ref_docname"):
					by_ref[row["ref_docname"]] += qty
				if row.get("item_variant"):
					by_key[(row["item_variant"], row.get("lot") or "")] += qty
					by_item[row["item_variant"]] += qty

	if frappe.db.has_column("YRP Stock Entry", "material_request"):
		se_filters: dict = {"material_request": mr_name, "docstatus": docstatus_filter}
		if exclude_se:
			se_filters["name"] = ["!=", exclude_se]
		se_names = frappe.get_all("YRP Stock Entry", filters=se_filters, pluck="name")
		if se_names:
			for row in frappe.get_all(
				"YRP Stock Entry Detail",
				filters={"parent": ["in", se_names], "parenttype": "YRP Stock Entry"},
				fields=["against_id_detail", "item", "lot", "qty"],
				limit_page_length=0,
			):
				qty = flt(row.get("qty"))
				if qty <= 0:
					continue
				if row.get("against_id_detail"):
					by_ref[row["against_id_detail"]] += qty
				if row.get("item"):
					by_key[(row["item"], row.get("lot") or "")] += qty
					by_item[row["item"]] += qty

	return dict(by_ref), dict(by_key), dict(by_item)


def _lookup_qty(
	ref_docname: str | None,
	item_variant: str | None,
	lot: str | None,
	by_ref: dict[str, float],
	by_key: dict[tuple[str, str], float],
	by_item: dict[str, float],
) -> float:
	if ref_docname and ref_docname in by_ref:
		return flt(by_ref[ref_docname], 3)
	if item_variant and (item_variant, lot or "") in by_key:
		return flt(by_key[(item_variant, lot or "")], 3)
	if item_variant and item_variant in by_item:
		return flt(by_item[item_variant], 3)
	return 0.0


def get_mr_remaining_summary(
	mr_name: str, *, exclude_dc: str | None = None, exclude_se: str | None = None
) -> dict:
	"""Return per-item requested, allocated (draft+submitted), delivered (submitted), and remaining qty."""
	mr_lot = frappe.db.get_value(DOCTYPE, mr_name, "lot") or ""
	mr_items = frappe.get_all(
		"SD YRP Material Request Item",
		filters={"parent": mr_name, "parenttype": DOCTYPE},
		fields=["name", "ref_docname", "item_variant", "lot", "uom", "received_type", "set_combination", "requested_qty"],
		order_by="idx asc",
		limit_page_length=0,
	)
	alloc_ref, alloc_key, alloc_item = get_delivered_quantities_for_mr(
		mr_name, include_draft=True, exclude_dc=exclude_dc, exclude_se=exclude_se
	)
	sub_ref, sub_key, sub_item = get_delivered_quantities_for_mr(
		mr_name, include_draft=False, exclude_dc=exclude_dc, exclude_se=exclude_se
	)
	rows = []
	rem_by_ref: dict[str, float] = {}
	rem_by_key: dict[tuple[str, str], float] = {}
	rem_by_item: dict[str, float] = {}
	total_requested = 0.0
	total_allocated = 0.0
	total_delivered = 0.0
	total_remaining = 0.0
	for row in mr_items:
		req = flt(row.get("requested_qty"), 3)
		row_lot = row.get("lot") or mr_lot
		allocated = _lookup_qty(row.get("ref_docname"), row.get("item_variant"), row_lot, alloc_ref, alloc_key, alloc_item)
		delivered = _lookup_qty(row.get("ref_docname"), row.get("item_variant"), row_lot, sub_ref, sub_key, sub_item)
		remaining = max(flt(req - allocated, 3), 0.0)
		total_requested += req
		total_allocated += allocated
		total_delivered += delivered
		total_remaining += remaining
		if row.get("ref_docname"):
			rem_by_ref[row["ref_docname"]] = rem_by_ref.get(row["ref_docname"], 0.0) + remaining
		if row.get("item_variant"):
			rem_by_key[(row["item_variant"], row_lot)] = rem_by_key.get((row["item_variant"], row_lot), 0.0) + remaining
			rem_by_item[row["item_variant"]] = rem_by_item.get(row["item_variant"], 0.0) + remaining
		rows.append(
			{
				"name": row.get("name"),
				"ref_docname": row.get("ref_docname") or "",
				"item_variant": row.get("item_variant") or "",
				"lot": row_lot,
				"uom": row.get("uom") or "",
				"received_type": row.get("received_type") or "",
				"set_combination": row.get("set_combination") or "",
				"requested_qty": req,
				"allocated_qty": allocated,
				"delivered_qty": delivered,
				"remaining_qty": remaining,
			}
		)
	has_remaining = any(r["remaining_qty"] > 0.0005 for r in rows)
	return {
		"items": rows,
		"rem_by_ref": rem_by_ref,
		"rem_by_key": rem_by_key,
		"rem_by_item": rem_by_item,
		"total_requested": flt(total_requested, 3),
		"total_allocated": flt(total_allocated, 3),
		"total_delivered": flt(total_delivered, 3),
		"total_remaining": flt(total_remaining, 3),
		"has_remaining": has_remaining,
		"is_fulfilled": bool(rows) and not has_remaining,
	}


def validate_dc_against_material_request(dc_doc) -> None:
	"""Ensure a Delivery Challan linked to an SD YRP Material Request targets a submitted WO MR."""
	mr_name = (dc_doc.get("material_request") or "").strip()
	if not mr_name or cint(dc_doc.get("docstatus")) == 2:
		return
	mr = frappe.db.get_value(DOCTYPE, mr_name, ["name", "docstatus", "against", "against_id"], as_dict=True)
	if not mr:
		frappe.throw(_("Material Request {0} does not exist.").format(mr_name))
	if cint(mr.docstatus) != 1:
		frappe.throw(_("Material Request {0} must be submitted before creating a Delivery Challan.").format(mr_name))
	if mr.against != "YRP Work Order" or (dc_doc.get("work_order") and mr.against_id != dc_doc.get("work_order")):
		frappe.throw(
			_("Material Request {0} does not belong to Work Order {1}.").format(
				frappe.bold(mr_name), frappe.bold(dc_doc.get("work_order") or "")
			)
		)


def validate_stock_entry_against_material_request(se_doc) -> None:
	"""Ensure a Stock Entry linked to an SD YRP Material Request targets a submitted WO MR."""
	mr_name = (se_doc.get("material_request") or "").strip()
	if not mr_name or cint(se_doc.get("docstatus")) == 2:
		return
	mr = frappe.db.get_value(DOCTYPE, mr_name, ["name", "docstatus", "against", "against_id"], as_dict=True)
	if not mr:
		frappe.throw(_("Material Request {0} does not exist.").format(mr_name))
	if cint(mr.docstatus) != 1:
		frappe.throw(_("Material Request {0} must be submitted before creating a Stock Entry.").format(mr_name))
	if mr.against != "YRP Work Order":
		frappe.throw(
			_("Stock Entry creation from Material Request is only supported for Work Order Material Requests.")
		)
	if se_doc.get("against") == "YRP Work Order" and se_doc.get("against_id") and mr.against_id != se_doc.get("against_id"):
		frappe.throw(
			_("Material Request {0} does not belong to Work Order {1}.").format(
				frappe.bold(mr_name), frappe.bold(se_doc.get("against_id") or "")
			)
		)


def get_stock_entry_prefill_for_material_request(
	mr_name: str, *, source_context: dict | None = None
) -> tuple[dict, list, dict]:
	"""Return `(defaults, item_groups, default_dimensions)` to pre-fill a new YRP Stock Entry from a submitted WO Material Request.

	Lot is fetched from the Material Request and Received Type is set to `Accepted` for all items.
	"""
	from essdee_yrp.secondary_uom.editor import group_items_for_ui

	mr = frappe.get_doc(DOCTYPE, mr_name)
	mr.check_permission("read")
	if cint(mr.docstatus) != 1:
		frappe.throw(_("Material Request {0} must be submitted before creating a Stock Entry.").format(mr.name))
	if mr.against != "YRP Work Order" or not mr.against_id:
		frappe.throw(_("Material Request {0} is not linked to a Work Order.").format(mr.name))
	summary = get_mr_remaining_summary(mr.name)

	wo_info = frappe.db.get_value(
		"YRP Work Order", mr.against_id, ["supplier", "lot", "docstatus", "open_status"], as_dict=True
	) or {}
	if cint(wo_info.get("docstatus")) != 1 or wo_info.get("open_status") == "Close":
		frappe.throw(_("Work Order {0} must be submitted and open.").format(mr.against_id))

	to_supplier = (source_context or {}).get("to_supplier") or wo_info.get("supplier") or mr.supplier or ""
	to_warehouse = (source_context or {}).get("to_warehouse") or ""
	if to_supplier and not to_warehouse:
		supplier_warehouses = frappe.get_all(
			"Warehouse",
			filters={"supplier": to_supplier, "disabled": 0},
			pluck="name",
			limit=2,
		)
		if len(supplier_warehouses) == 1:
			to_warehouse = supplier_warehouses[0]

	defaults = {
		"purpose": (source_context or {}).get("purpose") or "Send to Warehouse",
		"against": "YRP Work Order",
		"against_id": mr.against_id,
		"material_request": mr.name,
		"to_supplier": to_supplier,
		"to_warehouse": to_warehouse,
	}
	if (source_context or {}).get("from_supplier"):
		defaults["from_supplier"] = source_context["from_supplier"]
	if (source_context or {}).get("from_warehouse"):
		defaults["from_warehouse"] = source_context["from_warehouse"]

	default_received_type = "Accepted"
	mr_lot = mr.lot or wo_info.get("lot") or ""
	default_dimensions = {"received_type": default_received_type}
	if mr_lot:
		default_dimensions["lot"] = mr_lot

	source_items = (
		[row for row in summary["items"] if row["remaining_qty"] > 0.0005 and row.get("item_variant")]
		or [row for row in summary["items"] if row["requested_qty"] > 0.0005 and row.get("item_variant")]
	)
	item_variants = [row["item_variant"] for row in source_items]
	stock_uom_by_item = {}
	if item_variants:
		for item_row in frappe.get_all(
			"Item",
			filters={"name": ["in", list(dict.fromkeys(item_variants))]},
			fields=["name", "stock_uom"],
			limit_page_length=0,
		):
			stock_uom_by_item[item_row["name"]] = item_row.get("stock_uom") or ""

	prefill_rows = []
	for row in source_items:
		qty = flt(row["remaining_qty"], 3) if row["remaining_qty"] > 0.0005 else flt(row["requested_qty"], 3)
		if qty <= 0.0005 or not row.get("item_variant"):
			continue
		stock_uom = stock_uom_by_item.get(row["item_variant"]) or row.get("uom") or ""
		prefill_rows.append(
			{
				"item": row["item_variant"],
				"lot": row.get("lot") or mr_lot,
				"received_type": default_received_type,
				"qty": qty,
				"uom": row.get("uom") or stock_uom,
				"stock_uom": stock_uom,
				"rate": 0,
				"set_combination": row.get("set_combination") or None,
			}
		)

	item_groups = group_items_for_ui(prefill_rows, "YRP Stock Entry") if prefill_rows else []
	return defaults, item_groups, default_dimensions


def _already_requested_by_work_order(work_order: str, exclude_name: str | None = None) -> dict[str, float]:
	"""{ref_docname or item_variant: sum(requested_qty)} over submitted MRs of `work_order`."""
	if not work_order or not frappe.db.exists("DocType", DOCTYPE):
		return {}
	filters: dict = {"against": "YRP Work Order", "against_id": work_order, "docstatus": 1}
	if exclude_name:
		filters["name"] = ["!=", exclude_name]
	mr_names = frappe.get_all(DOCTYPE, filters=filters, pluck="name")
	if not mr_names:
		return {}
	rows = frappe.get_all(
		"SD YRP Material Request Item",
		filters={"parent": ["in", mr_names], "parenttype": DOCTYPE},
		fields=["ref_docname", "item_variant", "requested_qty"],
		limit_page_length=0,
	)
	totals: dict[str, float] = defaultdict(float)
	for row in rows:
		key = row.get("ref_docname") or row.get("item_variant")
		if key:
			totals[key] += flt(row.get("requested_qty"))
	return dict(totals)


def _work_order_deliverable_rows(work_order: str, exclude_mr: str | None = None) -> tuple[dict, list[dict]]:
	wo = frappe.get_doc("YRP Work Order", work_order)
	wo.check_permission("read")
	if cint(wo.docstatus) == 2:
		frappe.throw(_("Work Order {0} is cancelled.").format(wo.name))
	if wo.open_status == "Close":
		frappe.throw(_("Work Order {0} is closed.").format(wo.name))
	already_requested = _already_requested_by_work_order(wo.name, exclude_name=exclude_mr)
	items = []
	for row in wo.get("deliverables") or []:
		pending = flt(row.get("pending_quantity"), 3)
		key = row.name or row.item_variant
		prev_req = flt(already_requested.get(key), 3)
		suggested = max(flt(pending - prev_req, 3), 0.0) if pending > 0 else 0.0
		if suggested <= 0 and pending > 0:
			suggested = pending
		items.append(
			{
				"ref_docname": row.name,
				"item_variant": row.item_variant,
				"lot": row.get("lot") or wo.lot or "",
				"uom": row.get("uom") or "",
				"received_type": row.get("received_type") or "",
				"pending_qty": pending,
				"already_requested_qty": prev_req,
				"requested_qty": suggested,
				"set_combination": row.get("set_combination") or "",
			}
		)
	header = {
		"against": "YRP Work Order",
		"against_id": wo.name,
		"lot": wo.lot or "",
		"item": wo.item or "",
		"process_name": wo.process_name or "",
		"supplier": wo.supplier or "",
		"supplier_name": wo.supplier_name or wo.supplier or "",
		"work_order_docstatus": cint(wo.docstatus),
		"open_status": wo.open_status or "",
	}
	return header, items


def _workspace(doc) -> dict:
	is_work_order = doc.against == "YRP Work Order" and bool(doc.against_id)
	dcs = _linked_delivery_challans([doc.name]).get(doc.name, []) if is_work_order else []
	stock_entries = _linked_stock_entries([doc.name]).get(doc.name, []) if is_work_order else []
	alloc_ref, alloc_key, alloc_item = (
		get_delivered_quantities_for_mr(doc.name, include_draft=True) if is_work_order else ({}, {}, {})
	)
	sub_ref, sub_key, sub_item = (
		get_delivered_quantities_for_mr(doc.name, include_draft=False) if is_work_order else ({}, {}, {})
	)
	items = []
	total_requested = 0.0
	total_allocated = 0.0
	total_delivered = 0.0
	total_remaining = 0.0
	for row in doc.get("items") or []:
		req = flt(row.requested_qty, 3)
		row_lot = row.lot or doc.lot or ""
		allocated = _lookup_qty(row.ref_docname, row.item_variant, row_lot, alloc_ref, alloc_key, alloc_item)
		delivered = _lookup_qty(row.ref_docname, row.item_variant, row_lot, sub_ref, sub_key, sub_item)
		remaining = max(flt(req - allocated, 3), 0.0)
		total_requested += req
		total_allocated += allocated
		total_delivered += delivered
		total_remaining += remaining
		items.append(
			{
				"name": row.name,
				"ref_docname": row.ref_docname or "",
				"item_variant": row.item_variant,
				"lot": row_lot,
				"uom": row.uom or "",
				"received_type": row.received_type or "",
				"pending_qty": flt(row.pending_qty, 3),
				"requested_qty": req,
				"allocated_qty": allocated,
				"delivered_qty": delivered,
				"remaining_qty": remaining,
				"set_combination": row.set_combination or "",
			}
		)

	has_remaining = any(item["remaining_qty"] > 0.0005 for item in items)
	is_fulfilled = bool(items) and not has_remaining
	wo_open = False
	if is_work_order:
		wo_info = frappe.db.get_value(
			"YRP Work Order", doc.against_id, ["docstatus", "open_status"], as_dict=True
		)
		wo_open = bool(wo_info and cint(wo_info.docstatus) == 1 and wo_info.open_status != "Close")
	perms = permission_flags(DOCTYPE, PERMISSIONS, doc)
	perms["can_create_dc"] = bool(
		is_work_order
		and cint(doc.docstatus) == 1
		and wo_open
		and frappe.has_permission("YRP Delivery Challan", ptype="create")
	)
	perms["can_create_stock_entry"] = bool(
		is_work_order
		and cint(doc.docstatus) == 1
		and wo_open
		and frappe.has_permission("YRP Stock Entry", ptype="create")
	)
	submitted_dcs = [dc for dc in dcs if cint(dc["docstatus"]) == 1]
	submitted_ses = [se for se in stock_entries if cint(se["docstatus"]) == 1]
	return {
		"record": {
			"name": doc.name,
			"posting_date": str(doc.posting_date) if doc.posting_date else "",
			"against": doc.against or "",
			"against_id": doc.against_id or "",
			"lot": doc.lot or "",
			"item": doc.item or "",
			"process_name": doc.process_name or "",
			"supplier": doc.supplier or "",
			"supplier_name": doc.supplier_name or doc.supplier or "",
			"comments": doc.comments or "",
			"docstatus": cint(doc.docstatus),
			"modified": str(doc.modified) if doc.modified else "",
			"owner": doc.owner or "",
			"amended_from": doc.amended_from or "",
			"total_requested_qty": flt(total_requested, 3),
			"total_allocated_qty": flt(total_allocated, 3),
			"total_delivered_qty": flt(total_delivered, 3),
			"remaining_qty": flt(total_remaining, 3),
			"has_remaining": has_remaining,
			"is_fulfilled": is_fulfilled,
			"dc_count": len(dcs),
			"submitted_dc_count": len(submitted_dcs),
			"stock_entry_count": len(stock_entries),
			"submitted_stock_entry_count": len(submitted_ses),
		},
		"items": items,
		"delivery_challans": dcs,
		"stock_entries": stock_entries,
		"against_options": list(ALLOWED_AGAINST_DOCTYPES),
		"permissions": perms,
	}


def get_work_order_material_requests(work_order: str) -> list[dict]:
	"""Return all readable SD YRP Material Requests raised against `work_order` with item totals and linked DCs."""
	if not work_order or not frappe.db.exists("DocType", DOCTYPE):
		return []
	if not frappe.has_permission(DOCTYPE, ptype="read"):
		return []
	headers = frappe.get_list(
		DOCTYPE,
		filters={"against": "YRP Work Order", "against_id": work_order},
		fields=[
			"name",
			"posting_date",
			"against",
			"against_id",
			"docstatus",
			"comments",
			"owner",
			"modified",
			"creation",
		],
		order_by="creation desc",
		limit_page_length=0,
	)
	if not headers:
		return []
	mr_names = [row["name"] for row in headers]
	item_rows = frappe.get_all(
		"SD YRP Material Request Item",
		filters={"parent": ["in", mr_names], "parenttype": DOCTYPE},
		fields=["parent", "item_variant", "requested_qty", "uom"],
		order_by="idx asc",
		limit_page_length=0,
	)
	items_by_mr: dict[str, list[dict]] = defaultdict(list)
	for row in item_rows:
		items_by_mr[row["parent"]].append(row)
	dcs_by_mr = _linked_delivery_challans(mr_names)
	ses_by_mr = _linked_stock_entries(mr_names)
	result = []
	for row in headers:
		name = row["name"]
		mr_items = items_by_mr.get(name, [])
		dcs = dcs_by_mr.get(name, [])
		ses = ses_by_mr.get(name, [])
		summary = get_mr_remaining_summary(name)
		uoms = sorted({it.get("uom") for it in mr_items if it.get("uom")})
		result.append(
			{
				"name": name,
				"posting_date": str(row.get("posting_date")) if row.get("posting_date") else None,
				"against": row.get("against") or "",
				"against_id": row.get("against_id") or "",
				"docstatus": cint(row.get("docstatus")),
				"comments": row.get("comments") or "",
				"owner": row.get("owner") or "",
				"modified": str(row.get("modified")) if row.get("modified") else None,
				"item_count": len(mr_items),
				"total_requested_qty": summary["total_requested"],
				"total_allocated_qty": summary["total_allocated"],
				"total_delivered_qty": summary["total_delivered"],
				"remaining_qty": summary["total_remaining"],
				"has_remaining": summary["has_remaining"],
				"is_fulfilled": summary["is_fulfilled"],
				"uom": uoms[0] if len(uoms) == 1 else "",
				"delivery_challans": dcs,
				"dc_count": len(dcs),
				"stock_entries": ses,
				"stock_entry_count": len(ses),
			}
		)
	return result


@frappe.whitelist()
def get_material_request_list_capabilities() -> dict:
	return permission_flags(DOCTYPE, ("read", "create"))


@frappe.whitelist()
def get_material_request_defaults(
	against: str | None = None,
	against_id: str | None = None,
	work_order: str | None = None,
) -> dict:
	frappe.has_permission(DOCTYPE, ptype="create", throw=True)
	perms = permission_flags(DOCTYPE, PERMISSIONS)
	if work_order and not against_id:
		against = "YRP Work Order"
		against_id = work_order
	against = (against or "").strip()
	against_id = (against_id or "").strip()

	if against == "YRP Work Order" and against_id:
		header, items = _work_order_deliverable_rows(against_id)
		return {
			"posting_date": nowdate(),
			"record": {**header, "comments": ""},
			"items": items,
			"against_options": list(ALLOWED_AGAINST_DOCTYPES),
			"permissions": perms,
		}

	context = resolve_against_context(against, against_id) if against and against_id else {
		"lot": "",
		"item": "",
		"process_name": "",
		"supplier": "",
		"supplier_name": "",
	}
	return {
		"posting_date": nowdate(),
		"record": {
			"against": against,
			"against_id": against_id,
			"lot": context.get("lot") or "",
			"item": context.get("item") or "",
			"process_name": context.get("process_name") or "",
			"supplier": context.get("supplier") or "",
			"supplier_name": context.get("supplier_name") or "",
			"comments": "",
		},
		"items": [],
		"against_options": list(ALLOWED_AGAINST_DOCTYPES),
		"permissions": perms,
	}


@frappe.whitelist()
def get_material_request_workspace(name: str) -> dict:
	doc = frappe.get_doc(DOCTYPE, name)
	doc.check_permission("read")
	return _workspace(doc)


def _normalize_items(raw_items) -> list[dict]:
	rows = []
	for item in raw_items or []:
		qty = flt(item.get("requested_qty"))
		if qty <= 0 or not item.get("item_variant"):
			continue
		rows.append(
			{
				"ref_docname": item.get("ref_docname") or None,
				"item_variant": item.get("item_variant"),
				"lot": item.get("lot") or None,
				"uom": item.get("uom") or None,
				"received_type": item.get("received_type") or None,
				"pending_qty": flt(item.get("pending_qty")),
				"requested_qty": qty,
				"set_combination": item.get("set_combination") or None,
			}
		)
	return rows


@frappe.whitelist(methods=["POST"])
def save_material_request(
	values,
	name: str | None = None,
	submit: int | bool = False,
	expected_modified: str | None = None,
) -> dict:
	payload = parse_mapping(values, _("Material Request values"))
	items = _normalize_items(payload.get("items"))
	against = (payload.get("against") or "").strip()
	against_id = (payload.get("against_id") or "").strip() if against else None
	if payload.get("work_order") and not against:
		against = "YRP Work Order"
		against_id = str(payload.get("work_order")).strip()

	if name:
		doc = _load_locked(name, "write", expected_modified)
		if cint(doc.docstatus) != 0:
			frappe.throw(_("Only Draft Material Requests can be edited."), frappe.PermissionError)
		if payload.get("posting_date"):
			doc.posting_date = payload["posting_date"]
		if "against" in payload:
			doc.against = against
			doc.against_id = against_id
		if "comments" in payload:
			doc.comments = payload.get("comments") or ""
		if "items" in payload:
			doc.set("items", items)
		doc.save()
	else:
		frappe.has_permission(DOCTYPE, ptype="create", throw=True)
		doc = frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"naming_series": frappe.get_meta(DOCTYPE).get_field("naming_series").default,
				"posting_date": payload.get("posting_date") or nowdate(),
				"against": against,
				"against_id": against_id,
				"comments": payload.get("comments") or "",
				"items": items,
			}
		)
		doc.insert()

	if cint(submit):
		doc.check_permission("submit")
		doc.submit()
	return _workspace(doc)


@frappe.whitelist(methods=["POST"])
def submit_material_request(name: str, expected_modified: str | None = None) -> dict:
	doc = _load_locked(name, "submit", expected_modified)
	if cint(doc.docstatus) != 0:
		frappe.throw(_("Only Draft Material Requests can be submitted."), frappe.PermissionError)
	doc.submit()
	return _workspace(doc)


@frappe.whitelist(methods=["POST"])
def cancel_material_request(name: str, expected_modified: str | None = None) -> dict:
	doc = _load_locked(name, "cancel", expected_modified)
	if cint(doc.docstatus) != 1:
		frappe.throw(_("Only Submitted Material Requests can be cancelled."), frappe.PermissionError)
	doc.cancel()
	return _workspace(doc)


@frappe.whitelist(methods=["POST"])
def delete_material_request(name: str, expected_modified: str | None = None) -> dict:
	doc = _load_locked(name, "delete", expected_modified)
	if cint(doc.docstatus) != 0:
		frappe.throw(_("Only Draft Material Requests can be deleted."), frappe.PermissionError)
	frappe.delete_doc(DOCTYPE, name)
	return {"deleted": True, "name": name}


@frappe.whitelist(methods=["POST"])
def amend_material_request(name: str, expected_modified: str | None = None) -> dict:
	doc = _load_locked(name, "amend", expected_modified)
	if cint(doc.docstatus) != 2:
		frappe.throw(_("Only Cancelled Material Requests can be amended."), frappe.PermissionError)
	amended = frappe.copy_doc(doc)
	amended.docstatus = 0
	amended.amended_from = doc.name
	amended.insert()
	return _workspace(amended)

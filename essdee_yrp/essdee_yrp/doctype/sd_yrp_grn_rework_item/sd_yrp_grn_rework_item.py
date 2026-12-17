# Copyright (c) 2026, Essdee and contributors
# For license information, please see license.txt

"""Clearing Rework workflow migrated from Production API.

The legacy page wrote zero-rate ledger entries directly. This implementation
keeps the same operator workflow while routing every Received Type conversion
through YRP's dimension-aware stock engine at the source bucket's live rate.
"""

from __future__ import annotations

import json
from io import BytesIO

import frappe
import openpyxl
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, now_datetime, nowdate, nowtime
from yrp import attribute_links as attribute_db
from yrp.utils import get_variant_attr_details
from yrp.yrp.doctype.yrp_item.yrp_item import get_parent_item

from essdee_yrp.finishing.views import order_item_sizes

QTY_TOLERANCE = 0.0001


class SDYRPGRNReworkItem(Document):
	def on_trash(self):
		if self.get("grn_reworked_item_details") or self.get("grn_rejected_item_details"):
			frappe.throw(
				_("GRN Rework Item {0} has stock conversions and cannot be deleted.").format(self.name)
			)


def _json(value):
	if isinstance(value, str):
		try:
			return json.loads(value or "{}")
		except TypeError, ValueError:
			return {}
	return value or {}


def _received_type_defaults():
	return (
		frappe.db.get_single_value("YRP Stock Settings", "default_received_type"),
		frappe.db.get_single_value("YRP Stock Settings", "default_rejected_received_type"),
	)


def sync_grn_rework(doc, method=None):
	"""Create one idempotent rework source per GRN logical matrix row."""
	del method
	if isinstance(doc, str):
		doc = frappe.get_doc("YRP Goods Received Note", doc)
	# Returns are included: Frappe 15 opens rework for a Finishing "Return Item" too.
	if doc.docstatus != 1 or doc.get("is_rework"):
		return []

	accepted, rejected = _received_type_defaults()
	if not accepted or not rejected:
		frappe.throw(_("Configure default Accepted and Rejected Received Types in YRP Stock Settings."))

	rework_rows = []
	for row in doc.get("items") or []:
		quantity = flt(row.get("quantity"))
		received_type = row.get("received_type") or accepted
		if quantity <= QTY_TOLERANCE or received_type in {accepted, rejected}:
			continue
		if frappe.db.exists("SD YRP GRN Rework Item Detail", {"source_grn_item": row.name}):
			continue
		rework_rows.append(row)

	created = []
	for rows in group_logical_rows(doc.get("lot"), rework_rows):
		rework = frappe.new_doc("SD YRP GRN Rework Item")
		rework.update(
			{
				"naming_series": "RW-",
				"grn_number": doc.name,
				"lot": doc.get("lot"),
				"item": doc.get("item"),
				# Clearing waits for Complete Transfer of internal-unit receipts out of Transit.
				"warehouse": doc.to_warehouse,
			}
		)
		for row in rows:
			rework.append(
				"grn_rework_item_details",
				{
					"source_grn_item": row.name,
					"item_variant": row.item_variant,
					"received_type": row.get("received_type"),
					"quantity": flt(row.quantity),
					"rejection": 0,
					"reworked": 0,
					"completed": 0,
					"uom": row.uom,
					"set_combination": frappe.as_json(_json(row.get("set_combination"))),
				},
			)
		rework.insert(ignore_permissions=True)
		created.append(rework.name)
	return created


def group_logical_rows(lot, rows):
	"""Group GRN rows by colour (and set part) so every mistake type of one colour shares a Rework Item.

	YRP GRNs give each Received Type its own row_index, so row_index alone splits one colour row.
	"""
	ipd_fields = _lot_ipd_fields(lot) if lot else None
	groups = {}
	for row in rows:
		if ipd_fields:
			key = get_colour_key(get_variant_attr_details(row.item_variant), ipd_fields)
		else:
			key = row.get("row_index") or row.name
		buckets = groups.setdefault(key, [])
		bucket = next((bucket for bucket in buckets if not _has_variant_row(bucket, row)), None)
		if bucket is None:
			bucket = []
			buckets.append(bucket)
		bucket.append(row)
	return [bucket for buckets in groups.values() for bucket in buckets]


def _has_variant_row(rows, row):
	return any(
		(other.item_variant, other.get("received_type")) == (row.item_variant, row.get("received_type"))
		for other in rows
	)


def get_colour_key(attrs, ipd_fields):
	pack_attr, _primary_attr, is_set_item, set_attr = ipd_fields
	parts = [attrs.get(pack_attr, "")]
	if is_set_item:
		parts.append(attrs.get(set_attr, ""))
	return "-".join(str(value or "") for value in parts)


@frappe.whitelist()
def sync_grn_rework_for_name(grn_number):
	"""Permission-checked backfill for an already submitted GRN."""
	grn = frappe.get_doc("YRP Goods Received Note", grn_number)
	grn.check_permission("read")
	if not frappe.has_permission("SD YRP GRN Rework Item", "create"):
		frappe.throw(_("Not permitted to create GRN Rework Items."), frappe.PermissionError)
	return sync_grn_rework(grn)


def before_grn_cancel(doc, method=None):
	del method
	for name in frappe.get_all("SD YRP GRN Rework Item", filters={"grn_number": doc.name}, pluck="name"):
		rework = frappe.get_doc("SD YRP GRN Rework Item", name)
		has_conversions = rework.get("grn_reworked_item_details") or rework.get("grn_rejected_item_details")
		if has_conversions or get_conversion_entries(name):
			frappe.throw(
				_(
					"Goods Received Note {0} has cleared rework in {1}; "
					"reverse that rework before cancelling."
				).format(doc.name, name)
			)


def on_grn_cancel(doc, method=None):
	del method
	for name in frappe.get_all("SD YRP GRN Rework Item", filters={"grn_number": doc.name}, pluck="name"):
		# before_grn_cancel proved no active conversion remains; only cancelled
		# (reverted) ledger rows still reference the Rework Item, so skip link checks.
		frappe.delete_doc("SD YRP GRN Rework Item", name, ignore_permissions=True, force=True)


def _page_permissions():
	return {
		"can_read": bool(frappe.has_permission("SD YRP GRN Rework Item", "read")),
		"can_write": bool(frappe.has_permission("SD YRP GRN Rework Item", "write")),
	}


@frappe.whitelist()
def get_rework_items(
	lot=None,
	item=None,
	colour=None,
	grn_number=None,
	show_reworked=0,
	received_type=None,
	from_date=None,
	to_date=None,
):
	"""Rework report rows; with `grn_number` (the GRN prints) also returns the first series."""
	permissions = _page_permissions()
	if not permissions["can_read"]:
		frappe.throw(_("Not permitted to read GRN Rework Items."), frappe.PermissionError)

	data = {
		"report_detail": {},
		"types": [],
		"total_detail": {},
		"total_sum": 0,
		"total_rejection": 0,
		"total_rejection_detail": {},
		"total_reworked": 0,
		"total_reworked_detail": {},
		"permissions": permissions,
	}
	filters = get_rework_filters(lot, item, grn_number, from_date, to_date)
	sources = get_rework_sources(filters) if filters is not None else []
	options = frappe._dict(colour=colour, received_type=received_type, show_reworked=cint(show_reworked))
	ipd_fields_by_lot = {}
	details = []
	for doc in sources:
		if doc.lot not in ipd_fields_by_lot:
			ipd_fields_by_lot[doc.lot] = _lot_ipd_fields(doc.lot)
		if not ipd_fields_by_lot[doc.lot]:
			continue
		detail = get_source_detail(data, doc, ipd_fields_by_lot[doc.lot], options)
		if detail["rework_detail"]:
			details.append((doc.name, detail))
	data["report_detail"] = merge_logical_rows(details)

	if grn_number:
		return data, next(iter(data["report_detail"]), None)
	return data


def get_rework_print_series(data) -> list:
	"""Series a GRN rework print shows: the one asked for in `?rework=`, else every series of the GRN."""
	chosen = frappe.form_dict.get("rework")
	return [chosen] if chosen in data["report_detail"] else list(data["report_detail"])


def get_rework_filters(lot, item, grn_number, from_date, to_date):
	"""Rework Item filters; None when the GRN date range matches no GRN."""
	filters = [
		[fieldname, "=", value]
		for fieldname, value in (("lot", lot), ("item", item), ("grn_number", grn_number))
		if value
	]
	if from_date or to_date:
		date_filter = (
			["between", [from_date, to_date]]
			if from_date and to_date
			else [">=" if from_date else "<=", from_date or to_date]
		)
		grns = frappe.get_all("YRP Goods Received Note", filters={"posting_date": date_filter}, pluck="name")
		if not grns:
			return None
		filters.append(["grn_number", "in", grns])
	return filters


def get_source_detail(data, doc, ipd_fields, options):
	"""One Rework Item's report row; adds its quantities to the report totals."""
	pack_attr, primary_attr, _is_set_item, _set_attr = ipd_fields
	detail = {
		"grn_number": doc.grn_number,
		"date": doc.creation,
		"lot": doc.lot,
		"item": doc.item,
		"warehouse": doc.warehouse,
		"rework_detail": {},
		"size": primary_attr,
		"types": {},
		"total": 0,
		"rejection_detail": {},
		"total_rejection": 0,
		"reworked_detail": {},
		"total_reworked": 0,
	}
	for row in doc.get("grn_rework_item_details") or []:
		if bool(row.completed or doc.completed) != bool(options.show_reworked):
			continue
		if options.received_type and row.received_type != options.received_type:
			continue
		attrs = get_variant_attr_details(row.item_variant)
		if options.colour and options.colour.lower() not in str(attrs.get(pack_attr, "")).lower():
			continue
		key = f"{row.received_type}-{get_colour_key(attrs, ipd_fields)}"
		qty = flt(row.quantity) if options.show_reworked else flt(row.quantity) - flt(row.reworked)
		detail["rework_detail"].setdefault(key, {"changed": 0, "items": []})
		detail["rework_detail"][key]["items"].append(
			{
				primary_attr: attrs.get(primary_attr, ""),
				"rework_qty": qty,
				"reworked_qty": flt(row.reworked),
				"rejected": flt(row.rejection),
				"saved_rejected": flt(row.rejection),
				"rework": 0,
				"set_combination": _json(row.set_combination),
				"row_name": row.name,
				"variant": row.item_variant,
				"received_type": row.received_type,
				"uom": row.uom,
			}
		)
		if row.received_type not in data["types"]:
			data["types"].append(row.received_type)
		add_quantity(data, detail, row, qty)
		add_reworked(data, detail, row)
	for group in detail["rework_detail"].values():
		sizes = order_item_sizes(doc.item, [row.get(primary_attr) for row in group["items"]])
		group["items"].sort(key=lambda row: sizes.index(row.get(primary_attr)))
	return detail


def add_quantity(data, detail, row, qty):
	rejection = flt(row.rejection)
	for totals, rejections in (
		(data["total_detail"], data["total_rejection_detail"]),
		(detail["types"], detail["rejection_detail"]),
	):
		totals[row.received_type] = totals.get(row.received_type, 0) + qty
		rejections[row.received_type] = rejections.get(row.received_type, 0) + rejection
	data["total_sum"] += qty
	data["total_rejection"] += rejection
	detail["total"] += qty
	detail["total_rejection"] += rejection


def merge_logical_rows(details):
	"""One row per GRN colour: Rework Items split by mistake type merge under their lowest series."""
	groups = {}
	for name, detail in details:
		groups.setdefault(logical_row_key(detail), []).append((name, detail))
	order = {name: index for index, (name, _detail) in enumerate(details)}
	report_detail = {}
	for members in groups.values():
		rows = []
		for name, detail in sorted(members):
			# A repeated mistake-colour key stays a separate row: clearing acts on one Rework Item.
			keys = detail["rework_detail"].keys()
			target = next((row for row in rows if not row["rework_detail"].keys() & keys), None)
			if target is None:
				rows.append(detail)
				report_detail[name] = detail
			else:
				merge_detail(target, detail)
	return dict(sorted(report_detail.items(), key=lambda row: order[row[0]]))


def logical_row_key(detail):
	colours = {
		key[len(group["items"][0]["received_type"]) + 1 :] for key, group in detail["rework_detail"].items()
	}
	return detail["grn_number"], detail["warehouse"], tuple(sorted(colours))


def merge_detail(target, source):
	target["rework_detail"].update(source["rework_detail"])
	for fieldname in ("types", "rejection_detail", "reworked_detail"):
		for received_type, qty in source[fieldname].items():
			target[fieldname][received_type] = target[fieldname].get(received_type, 0) + qty
	for fieldname in ("total", "total_rejection", "total_reworked"):
		target[fieldname] += source[fieldname]


def get_rework_sources(filters, order_by="creation desc"):
	"""Readable Rework Items with their detail rows loaded in one query."""
	docs = frappe.get_list(
		"SD YRP GRN Rework Item",
		filters=filters,
		fields=["name", "grn_number", "creation", "lot", "item", "warehouse", "completed"],
		order_by=order_by,
		limit_page_length=0,
	)
	rows_by_parent = {}
	if docs:
		for row in frappe.get_all(
			"SD YRP GRN Rework Item Detail",
			filters={"parenttype": "SD YRP GRN Rework Item", "parent": ["in", [doc.name for doc in docs]]},
			fields=[
				"name",
				"parent",
				"item_variant",
				"received_type",
				"quantity",
				"reworked",
				"rejection",
				"completed",
				"uom",
				"set_combination",
			],
			order_by="parent asc, idx asc",
			limit_page_length=0,
		):
			rows_by_parent.setdefault(row.parent, []).append(row)
	for doc in docs:
		doc.grn_rework_item_details = rows_by_parent.get(doc.name, [])
	return docs


def _lot_ipd_fields(lot):
	ipd = attribute_db.get_cached_value("SD YRP Lot", lot, "production_detail")
	if not ipd:
		return None
	return attribute_db.get_cached_value(
		"YRP Item Production Detail",
		ipd,
		["packing_attribute", "primary_item_attribute", "is_set_item", "set_item_attribute"],
	)


def add_reworked(data, detail, row):
	"""Track reworked pieces per Received Type, as the Frappe 15 Reworked Print reads them."""
	qty = flt(row.reworked)
	for totals in (data["total_reworked_detail"], detail["reworked_detail"]):
		totals[row.received_type] = totals.get(row.received_type, 0) + qty
	data["total_reworked"] += qty
	detail["total_reworked"] += qty


def _load_action_rows(payload):
	rows = _json(payload)
	if not isinstance(rows, list) or not rows:
		frappe.throw(_("Select at least one Rework row."))
	row_names = [row.get("row_name") for row in rows if row.get("row_name")]
	parents = set(
		frappe.get_all(
			"SD YRP GRN Rework Item Detail",
			filters={"name": ("in", row_names)},
			pluck="parent",
		)
	)
	if len(row_names) != len(rows) or len(parents) != 1:
		frappe.throw(_("All selected Rework rows must belong to one source document."))
	parent = frappe.get_doc("SD YRP GRN Rework Item", parents.pop(), for_update=True)
	parent.check_permission("write")
	by_name = {row.name: row for row in parent.grn_rework_item_details}
	if any(name not in by_name for name in row_names):
		frappe.throw(_("One or more Rework rows no longer exist. Refresh and try again."))
	return rows, parent, by_name


@frappe.whitelist()
def update_partial_quantity(data, lot=None):
	rows, parent, by_name = _load_action_rows(data)
	if lot and lot != parent.lot:
		frappe.throw(_("Lot does not match the Rework source."))
	accepted, _rejected = _received_type_defaults()
	conversions = []
	for posted in rows:
		source = by_name[posted["row_name"]]
		if source.completed:
			frappe.throw(_("Rework row {0} is already completed.").format(source.name))
		qty = flt(posted.get("rework"))
		remaining = flt(source.quantity) - flt(source.reworked)
		if qty < -QTY_TOLERANCE or qty > remaining + QTY_TOLERANCE:
			frappe.throw(
				_("Reworked quantity for {0} must be between 0 and {1}.").format(
					source.item_variant, remaining
				)
			)
		if qty + flt(source.rejection) > remaining + QTY_TOLERANCE:
			frappe.throw(
				_(
					"Reworked ({0:g}) + Rejection ({1:g}) for {2} cannot exceed pending {3:g}. "
					"Lower the Rejection and click Update Rejection Qty first."
				).format(qty, flt(source.rejection), source.item_variant, remaining)
			)
		if qty <= QTY_TOLERANCE:
			continue
		conversions.append((source, accepted, qty))
		source.reworked = flt(source.reworked) + qty
		parent.append(
			"grn_reworked_item_details",
			{
				"item_variant": source.item_variant,
				"quantity": qty,
				"received_type": source.received_type,
				"uom": source.uom,
				"reworked_time": now_datetime(),
				"set_combination": source.set_combination or {},
			},
		)
	if not conversions:
		frappe.throw(_("Enter a Reworked quantity greater than zero."))
	parent.save()
	_post_conversions(parent, conversions)
	_rebuild_finishing(parent.lot)
	return {
		"name": parent.name,
		"converted": sum(qty for _row, _target, qty in conversions),
	}


@frappe.whitelist()
def update_rejected_quantity(rejection_data, completed=0, lot=None):
	rows, parent, by_name = _load_action_rows(rejection_data)
	if lot and lot != parent.lot:
		frappe.throw(_("Lot does not match the Rework source."))
	completed = cint(completed)
	accepted, rejected = _received_type_defaults()
	conversions = []
	for posted in rows:
		source = by_name[posted["row_name"]]
		if source.completed:
			frappe.throw(_("Rework row {0} is already completed.").format(source.name))
		remaining = flt(source.quantity) - flt(source.reworked)
		rejected_qty = flt(posted.get("rejected"))
		if rejected_qty < -QTY_TOLERANCE or rejected_qty > remaining + QTY_TOLERANCE:
			frappe.throw(
				_("Rejected quantity for {0} must be between 0 and {1}.").format(
					source.item_variant, remaining
				)
			)
		source.rejection = rejected_qty
		if not completed:
			continue
		accepted_qty = remaining - rejected_qty
		if accepted_qty > QTY_TOLERANCE:
			conversions.append((source, accepted, accepted_qty))
			parent.append(
				"grn_reworked_item_details",
				{
					"item_variant": source.item_variant,
					"quantity": accepted_qty,
					"received_type": source.received_type,
					"uom": source.uom,
					"reworked_time": now_datetime(),
					"set_combination": source.set_combination or {},
				},
			)
		if rejected_qty > QTY_TOLERANCE:
			conversions.append((source, rejected, rejected_qty))
			parent.append(
				"grn_rejected_item_details",
				{
					"item_variant": source.item_variant,
					"quantity": rejected_qty,
					"received_type": source.received_type,
					"uom": source.uom,
					"rejected_time": now_datetime(),
					"set_combination": source.set_combination or {},
				},
			)
		source.completed = 1
	if completed:
		parent.completed = int(all(row.completed for row in parent.grn_rework_item_details))
	parent.save()
	if conversions:
		_post_conversions(parent, conversions)
		_rebuild_finishing(parent.lot)
	return {"name": parent.name, "completed": parent.completed}


@frappe.whitelist()
def revert_reworked_item(docname):
	"""Cancel every Received Type conversion of this Rework Item and reopen its rows."""
	from essdee_yrp.secondary_uom.ledger import make_sl_entries

	parent = frappe.get_doc("SD YRP GRN Rework Item", docname, for_update=True)
	parent.check_permission("write")
	entries = get_conversion_entries(parent.name)
	if not entries:
		frappe.throw(_("GRN Rework Item {0} has no rework entries to revert.").format(parent.name))
	make_sl_entries(entries, cancel=True, force_inline=True)
	for row in parent.grn_rework_item_details:
		row.reworked = 0
		if row.completed:
			row.completed = 0
			row.rejection = 0
	parent.completed = 0
	parent.set("grn_reworked_item_details", [])
	parent.set("grn_rejected_item_details", [])
	parent.save()
	_rebuild_finishing(parent.lot)
	return {"name": parent.name, "reverted_entries": len(entries)}


def get_conversion_entries(docname):
	"""Active ledger rows posted by this Rework Item, shaped for cancellation."""
	from yrp.stock.dimensions import get_dimension_fieldnames

	fields = ["item", "warehouse", "uom", "voucher_type", "voucher_no", "voucher_detail_no"]
	fields += ["posting_date", "posting_time", "qty", "rate", *get_dimension_fieldnames()]
	return frappe.get_all(
		"YRP Stock Ledger Entry",
		filters={"voucher_type": "SD YRP GRN Rework Item", "voucher_no": docname, "is_cancelled": 0},
		fields=fields,
		order_by="posting_datetime asc, creation asc",
	)


def _post_conversions(parent, conversions):
	from yrp.stock.dimensions import get_dimension_fieldnames
	from yrp.stock.utils import get_last_sle_rate, get_stock_balance

	from essdee_yrp.secondary_uom.ledger import make_sl_entries

	entries = []
	for sequence, (row, target_type, qty) in enumerate(conversions, start=1):
		dimensions = _source_dimensions(parent, row, get_dimension_fieldnames())
		warehouse = _source_warehouse(parent, row, dimensions, qty, get_stock_balance)
		rate, _matched = get_last_sle_rate(row.item_variant, warehouse=warehouse, **dimensions)
		stock_uom = frappe.get_cached_value("Item", get_parent_item(row.item_variant), "stock_uom") or row.uom
		base = {
			"item": row.item_variant,
			"warehouse": warehouse,
			"uom": stock_uom,
			"voucher_type": "SD YRP GRN Rework Item",
			"voucher_no": parent.name,
			"voucher_detail_no": row.name,
			"posting_date": nowdate(),
			"posting_time": nowtime(),
			"is_cancelled": 0,
		}
		for fieldname in get_dimension_fieldnames():
			base[fieldname] = dimensions.get(fieldname)
		transfer_key = f"GRN Rework Item:{parent.name}:{row.name}:{sequence}"
		entries.append(
			{
				**base,
				"qty": -flt(qty),
				"rate": 0,
				"outgoing_rate": flt(rate),
				"_transfer_key": transfer_key,
				"_transfer_role": "outgoing",
			}
		)
		incoming = dict(base)
		incoming["received_type"] = target_type
		entries.append(
			{
				**incoming,
				"qty": flt(qty),
				# The paired outgoing FIFO result is authoritative. This zero is
				# replaced by the stock engine before the incoming SLE is posted.
				"rate": 0,
				"_transfer_key": transfer_key,
				"_transfer_role": "incoming",
			}
		)
	make_sl_entries(entries, force_inline=True)


def _source_dimensions(parent, row, dimension_fieldnames):
	values = {}
	if row.get("source_grn_item") and frappe.db.exists("YRP Goods Received Note Item", row.source_grn_item):
		source = frappe.get_doc("YRP Goods Received Note Item", row.source_grn_item)
		values.update({fieldname: source.get(fieldname) for fieldname in dimension_fieldnames})
	if "lot" in dimension_fieldnames:
		values["lot"] = values.get("lot") or parent.lot
	if "received_type" in dimension_fieldnames:
		values["received_type"] = row.received_type
	return values


def _source_warehouse(parent, row, dimensions, qty, get_stock_balance):
	balance = get_stock_balance(row.item_variant, parent.warehouse, **dimensions)
	if isinstance(balance, tuple):
		balance = balance[0]
	if flt(balance) + QTY_TOLERANCE < flt(qty):
		frappe.throw(
			_(
				"Cannot clear {0} {1}: only {2} is in {3}. "
				"Complete Transfer for GRN {4} first if it is still in transit."
			).format(flt(qty), row.item_variant, flt(balance), parent.warehouse, parent.grn_number)
		)
	return parent.warehouse


def _rebuild_finishing(lot):
	from essdee_yrp.finishing.rebuild import rebuild_finishing_plan

	for name in frappe.get_all("SD YRP Finishing Plan", filters={"lot": lot}, pluck="name"):
		rebuild_finishing_plan(name, check_permission=False)


@frappe.whitelist()
def download_xl(data):
	if not frappe.has_permission("SD YRP GRN Rework Item", "read"):
		frappe.throw(_("Not permitted to export GRN Rework Items."), frappe.PermissionError)
	data = _json(data)
	workbook = openpyxl.Workbook(write_only=True)
	sheet = workbook.create_sheet("Rework Details", 0)
	types = data.get("types") or []
	sheet.append(["Series No", "Date", "GRN Number", "SD YRP Lot", "Item", "Colour", *types, "Total"])
	for series, detail in (data.get("report_detail") or {}).items():
		first_key = next(iter(detail.get("rework_detail") or {}), "")
		colour = "-".join(first_key.split("-")[1:])
		row = [
			series,
			str(detail.get("date") or "")[:10],
			detail.get("grn_number"),
			detail.get("lot"),
			detail.get("item"),
			colour,
		]
		for received_type in types:
			row.append(
				flt(detail.get("types", {}).get(received_type))
				- flt(detail.get("rejection_detail", {}).get(received_type))
			)
		row.append(flt(detail.get("total")) - flt(detail.get("total_rejection")))
		sheet.append(row)
	output = BytesIO()
	workbook.save(output)
	frappe.local.response.filename = "rework_details.xlsx"
	frappe.local.response.filecontent = output.getvalue()
	frappe.local.response.type = "binary"


GRNReworkItem = SDYRPGRNReworkItem

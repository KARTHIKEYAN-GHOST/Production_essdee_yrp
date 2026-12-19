# Copyright (c) 2024, Essdee and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, cstr, flt
from yrp.stock.dimensions import apply_dimension_defaults, get_dimension_fieldnames
from yrp.stock.uom import apply_item_uom


class SDYRPFGStockEntry(Document):
	def before_validate(self):
		if not self.items:
			frappe.throw(_("Add at least one item."))
		if not frappe.db.exists("Warehouse", self.warehouse):
			frappe.throw(_("Location {0} is not a Warehouse.").format(frappe.bold(self.warehouse)))
		apply_dimension_defaults(self.items)
		for row in self.items:
			self._prepare_row(row)

	def _prepare_row(self, row):
		if flt(row.qty) <= 0:
			frappe.throw(_("Row {0}: Quantity must be greater than zero.").format(row.idx))
		apply_item_uom(row, item_field="item_variant")
		row.stock_qty = flt(row.qty) * flt(row.conversion_factor)
		if not flt(row.rate):
			fg_lot = get_default_fg_lot()
			sle_rate = get_last_sle_valuation_rate(row.item_variant, self.warehouse, fg_lot)
			row.rate = flt(sle_rate) * (flt(row.conversion_factor) or 1)
		if not self.consumed and flt(row.rate) <= 0 and not row.allow_zero_valuation_rate:
			frappe.throw(
				_("Row {0}: A positive valuation rate is required for stock receipt.").format(row.idx)
			)

	def before_submit(self):
		_validate_warehouse_user(self.warehouse)

	def on_submit(self):
		if self.yrp_stock_entry:
			linked = frappe.get_doc("YRP Stock Entry", self.yrp_stock_entry)
			if linked.docstatus == 1 and linked.against_id == self.name:
				return
			frappe.throw(_("The linked YRP Stock Entry is not valid for this document."))

		stock_entry = self._make_yrp_stock_entry()
		stock_entry.insert()
		stock_entry.submit()
		self.db_set("yrp_stock_entry", stock_entry.name, update_modified=False)

	def before_cancel(self):
		self.ignore_linked_doctypes = (
			"YRP Stock Entry",
			"YRP Stock Ledger Entry",
			"YRP Repost Item Valuation",
		)
		if self.yrp_stock_entry:
			stock_entry = frappe.get_doc("YRP Stock Entry", self.yrp_stock_entry)
			if stock_entry.docstatus == 1:
				if stock_entry.against != self.doctype or stock_entry.against_id != self.name:
					frappe.throw(_("The linked YRP Stock Entry belongs to another document."))
				# The child Stock Entry is generated and owned by this FG voucher. Its
				# backlink must not prevent the parent-controlled cancellation.
				stock_entry.ignore_linked_doctypes = (self.doctype,)
				stock_entry.cancel()
			return

		# Migrated F15 vouchers have direct SLEs and no generated Stock Entry.
		# Cancel those through the F16 engine without restoring the legacy engine.
		if frappe.db.exists(
			"YRP Stock Ledger Entry",
			{
				"voucher_type": self.doctype,
				"voucher_no": self.name,
				"is_cancelled": 0,
			},
		):
			self._cancel_migrated_ledger_entries()

	def _make_yrp_stock_entry(self):
		frappe.has_permission("YRP Stock Entry", "create", throw=True)
		doc = frappe.new_doc("YRP Stock Entry")
		doc.purpose = "Material Consumed" if self.consumed else "Material Receipt"
		doc.edit_posting_date_and_time = 1
		doc.posting_date = self.posting_date
		doc.posting_time = self.posting_time
		doc.against = self.doctype
		doc.against_id = self.name
		doc.comments = self.comments
		if self.consumed:
			doc.from_warehouse = self.warehouse
		else:
			doc.to_warehouse = self.warehouse

		detail_meta = frappe.get_meta("YRP Stock Entry Detail")
		fg_lot = get_default_fg_lot()
		for source in self.items:
			rate = flt(source.rate) / (flt(source.conversion_factor) or 1)
			values = {
				"item": source.item_variant,
				"qty": source.qty,
				"uom": source.uom,
				"rate": rate,
				"allow_zero_valuation_rate": 0 if rate > 0 else source.allow_zero_valuation_rate,
			}
			for fieldname, value in get_stock_dimensions(source, fg_lot).items():
				if detail_meta.get_field(fieldname):
					values[fieldname] = value
			doc.append("items", values)
		return doc

	def _cancel_migrated_ledger_entries(self):
		from essdee_yrp.secondary_uom.ledger import make_sl_entries

		entries = []
		fg_lot = get_default_fg_lot()
		for row in self.items:
			effective_rate = flt(row.rate) / (flt(row.conversion_factor) or 1)
			entry = frappe._dict(
				item=row.item_variant,
				warehouse=self.warehouse,
				posting_date=self.posting_date,
				posting_time=self.posting_time,
				voucher_type=self.doctype,
				voucher_no=self.name,
				voucher_detail_no=row.name,
				uom=row.stock_uom,
				qty=flt(row.stock_qty) * (-1 if self.consumed else 1),
				rate=effective_rate if not self.consumed else 0,
				outgoing_rate=effective_rate if self.consumed else 0,
			)
			entry.update(get_stock_dimensions(row, fg_lot))
			entries.append(entry)
		entries.reverse()
		make_sl_entries(entries, cancel=True)


def get_last_sle_valuation_rate(item_variant: str, warehouse: str | None, fg_lot: str) -> float:
	"""Return the latest non-zero valuation_rate (per stock UOM) from YRP Stock Ledger Entry.

	Lookup priority:
	  1. Exact (item_variant, warehouse, fg_lot)
	  2. Exact (item_variant, fg_lot) across any warehouse
	  3. Exact item_variant across any warehouse / lot
	  4. Any sibling variant of the same Item template in fg_lot
	Returns 0.0 when no positive valuation rate exists in the stock ledger.
	"""
	if not item_variant:
		return 0.0

	def _latest(where_sql: str, params: dict) -> float:
		row = frappe.db.sql(
			f"""
			SELECT valuation_rate
			FROM `tabYRP Stock Ledger Entry`
			WHERE is_cancelled = 0
			  AND IFNULL(valuation_rate, 0) > 0
			  AND {where_sql}
			ORDER BY posting_datetime DESC, creation DESC
			LIMIT 1
			""",
			params,
		)
		return flt(row[0][0]) if row else 0.0

	if warehouse and fg_lot:
		rate = _latest("item = %(item)s AND warehouse = %(warehouse)s AND lot = %(lot)s", {
			"item": item_variant,
			"warehouse": warehouse,
			"lot": fg_lot,
		})
		if rate > 0:
			return rate

	if fg_lot:
		rate = _latest("item = %(item)s AND lot = %(lot)s", {"item": item_variant, "lot": fg_lot})
		if rate > 0:
			return rate

	rate = _latest("item = %(item)s", {"item": item_variant})
	if rate > 0:
		return rate

	template = frappe.db.get_value("Item", item_variant, "variant_of")
	if template and fg_lot:
		row = frappe.db.sql(
			"""
			SELECT sle.valuation_rate
			FROM `tabYRP Stock Ledger Entry` sle
			INNER JOIN `tabItem` i ON i.name = sle.item
			WHERE sle.is_cancelled = 0
			  AND sle.lot = %(lot)s
			  AND i.variant_of = %(template)s
			  AND IFNULL(sle.valuation_rate, 0) > 0
			ORDER BY sle.posting_datetime DESC, sle.creation DESC
			LIMIT 1
			""",
			{"lot": fg_lot, "template": template},
		)
		if row and flt(row[0][0]) > 0:
			return flt(row[0][0])

	return 0.0


def get_default_fg_lot() -> str:
	"""All FG stock moves on the Default FG Lot of YRP Stock Settings, as in the old MRP."""
	fg_lot = frappe.db.get_single_value("YRP Stock Settings", "default_fg_lot")
	if not fg_lot:
		frappe.throw(_("Set Default FG Lot in YRP Stock Settings."))
	return fg_lot


def get_stock_dimensions(row, fg_lot: str) -> dict:
	"""The row's stock dimensions with the lot replaced by the FG lot; the row keeps its own lot."""
	return {fieldname: row.get(fieldname) for fieldname in get_dimension_fieldnames()} | {"lot": fg_lot}


def _validate_warehouse_user(warehouse: str):
	frappe.get_doc("Warehouse", warehouse).check_user_permission()


def _parse_list(value):
	if isinstance(value, str):
		value = frappe.parse_json(value)
	return value or []


@frappe.whitelist()
def create_FG_ste(
	received_by,
	dc_number,
	warehouse,
	posting_date,
	posting_time,
	items_list,
	comments,
	created_user,
	consumed=False,
	customer=None,
	supplier=None,
	stock_entry=None,
):
	frappe.has_permission("SD YRP FG Stock Entry", "create", throw=True)
	doc = frappe.new_doc("SD YRP FG Stock Entry")
	doc.update(
		{
			"received_by": received_by,
			"dc_number": dc_number,
			"supplier": supplier,
			"warehouse": warehouse,
			"customer": customer,
			"consumed": cint(consumed),
			"stock_entry": stock_entry,
			"posting_date": posting_date,
			"posting_time": posting_time,
			"created_sms_user": created_user,
			"comments": comments,
		}
	)
	detail_meta = frappe.get_meta("SD YRP FG Stock Entry Detail")
	for source in _parse_list(items_list):
		row = {
			"item_variant": source.get("item_variant"),
			"qty": source.get("qty"),
			"uom": source.get("uom"),
			"rate": source.get("rate") or 0,
			"stock_entry_quantity": flt(source.get("stock_entry_quantity")),
			"row": source.get("row"),
			"col": source.get("col"),
		}
		for fieldname in get_dimension_fieldnames():
			if detail_meta.get_field(fieldname):
				row[fieldname] = source.get(fieldname)
		doc.append("items", row)
	doc.insert()
	doc.submit()
	return doc.name


@frappe.whitelist()
def get_stock_entry_detail(stock_entry: str):
	doc = frappe.get_doc("SD YRP FG Stock Entry", stock_entry)
	doc.check_permission("read")
	items = []
	groups = {}
	for row in doc.items:
		item = {
			"item_variant": row.item_variant,
			"qty": row.qty,
			"row": row.row,
			"col": row.col,
			"uom": row.uom,
		}
		for fieldname in get_dimension_fieldnames():
			item[fieldname] = row.get(fieldname)
		groups.setdefault((row.row, row.col), []).append(item)
	items.extend(groups.values())
	return {
		"stock_entry_name": doc.name,
		"supplier": doc.supplier,
		"warehouse": doc.warehouse,
		"received_by": doc.received_by,
		"comments": doc.comments,
		"posting_date": doc.posting_date,
		"posting_time": doc.posting_time,
		"user": doc.created_sms_user,
		"dc_number": doc.dc_number,
		"items": items,
		"created_at": doc.creation,
		"docstatus": doc.docstatus,
		"consumed": bool(doc.consumed),
		"customer": doc.customer,
		"stock_entry": doc.stock_entry,
		"yrp_stock_entry": doc.yrp_stock_entry,
	}


@frappe.whitelist()
def fg_stock_entry_cancel(stock_entry: str):
	doc = frappe.get_doc("SD YRP FG Stock Entry", stock_entry)
	doc.check_permission("cancel")
	doc.cancel()
	return doc.name


@frappe.whitelist()
def get_inward_stock(item, warehouselist=None, start_date=None, end_date=None):
	return get_inward_outward_entry(item, warehouselist, start_date, end_date, is_inward=True)


@frappe.whitelist()
def get_outward_stock(item, warehouselist=None, start_date=None, end_date=None):
	return get_inward_outward_entry(item, warehouselist, start_date, end_date, is_inward=False)


def get_inward_outward_entry(item, warehouselist=None, start_date=None, end_date=None, is_inward=True):
	frappe.has_permission("SD YRP FG Stock Entry", "read", throw=True)
	warehouses = _parse_list(warehouselist)
	filters = {"docstatus": 1, "consumed": 0 if is_inward else 1}
	if warehouses:
		filters["warehouse"] = ["in", warehouses]
	if start_date and end_date:
		filters["creation"] = [
			"between",
			[f"{cstr(start_date)} 00:00:00", f"{cstr(end_date)} 23:59:59"],
		]
	parents = frappe.get_list("SD YRP FG Stock Entry", filters=filters, pluck="name")
	if not parents:
		return []
	return frappe.db.sql(
		"""
		SELECT d.qty AS pending_qty, d.`row`, d.col,
			p.creation AS st_entry_date, p.posting_date, p.posting_time,
			p.customer, p.supplier, p.warehouse, p.received_by,
			d.lot, p.dc_number, d.item_variant, d.uom,
			COALESCE(NULLIF(iv.variant_of, ''), iv.name) AS item_name, p.name AS stock_entry,
			d.received_type
		FROM `tabSD YRP FG Stock Entry Detail` d
		INNER JOIN `tabSD YRP FG Stock Entry` p ON p.name = d.parent
		INNER JOIN `tabItem` iv ON iv.name = d.item_variant
		WHERE p.name IN %(parents)s AND COALESCE(NULLIF(iv.variant_of, ''), iv.name) = %(item)s
		ORDER BY p.posting_date DESC, p.posting_time DESC, p.creation DESC
		""",
		{"parents": parents, "item": item},
		as_dict=True,
	)


FGStockEntry = SDYRPFGStockEntry

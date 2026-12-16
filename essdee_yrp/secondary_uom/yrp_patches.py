from functools import wraps

import frappe
from frappe import _
from frappe.utils import flt

from essdee_yrp.secondary_uom.ledger import (
	cancel_secondary_entries,
	format_secondary_balance,
	get_secondary_balances,
	make_secondary_entries,
)
from essdee_yrp.secondary_uom.rule import (
	get_item_secondary_uoms,
	scale_secondary_quantities,
	set_secondary_quantities,
)

SECONDARY_LEDGER = "YRP Secondary Stock Ledger Entry"
QUANTITIES_FIELD = "secondary_quantities"


def apply():
	"""Extend base YRP with Essdee's multi-UOM secondary quantities; safe to call repeatedly."""
	from yrp.stock import dimensions

	if getattr(dimensions, "_essdee_secondary_uom", False):
		return
	dimensions._essdee_secondary_uom = True
	patch_stock_balance()


# Completion purpose: (source row doctype, source row quantity field).
COMPLETION_SOURCES = {
	"GRN Completion": ("YRP Goods Received Note Item", "quantity"),
	"DC Completion": ("YRP Delivery Challan Item", "delivered_quantity"),
}


def set_linked_secondary_quantities(doc, method=None):
	"""Stock Entry rows made from another record carry its secondary quantities.

	DC and GRN Completion rows take the pending share of the source row's quantities; a row
	restoring a Stock Ledger Entry (Work Order reopen) takes back what that entry wrote off.
	"""
	source = COMPLETION_SOURCES.get(doc.get("purpose"))
	for row in doc.get("items") or []:
		if row.get(QUANTITIES_FIELD):
			continue
		if row.get("against") == "YRP Stock Ledger Entry":
			entries = get_restored_secondary_quantities(row.against_id_detail)
		elif source and row.get("against") == source[0]:
			source_row = frappe.get_doc(source[0], row.against_id_detail)
			share = flt(row.qty) / (flt(source_row.get(source[1])) or 1)
			entries = scale_secondary_quantities(source_row, share)
		else:
			continue
		if entries:
			set_secondary_quantities(row, entries)


def get_restored_secondary_quantities(stock_ledger_entry):
	"""The secondary quantities a Stock Ledger Entry moved, with the sign reversed."""
	moved = frappe.get_all(
		SECONDARY_LEDGER,
		filters={"stock_ledger_entry": stock_ledger_entry, "is_cancelled": 0},
		fields=["secondary_uom", "qty"],
	)
	return [{"uom": entry.secondary_uom, "qty": -flt(entry.qty)} for entry in moved]


def patch_stock_balance():
	from yrp.yrp_stock import web_reports
	from yrp.yrp_stock.report.yrp_stock_balance import yrp_stock_balance

	yrp_stock_balance.get_columns = with_secondary_column(yrp_stock_balance.get_columns)
	yrp_stock_balance.execute = with_secondary_balance(yrp_stock_balance.execute)
	web_reports.STATIC_COLUMNS.update(
		insert_after(web_reports.STATIC_COLUMNS, "bal_qty", "secondary_qty", "Secondary Qty")
	)
	web_reports.stock_balance_dependency_doctypes = with_secondary_ledger(
		web_reports.stock_balance_dependency_doctypes
	)


def insert_after(columns, after, fieldname, label):
	"""A copy of an ordered column dict with fieldname placed right after another column."""
	result = {}
	for key, value in columns.items():
		if key != fieldname:
			result[key] = value
		if key == after:
			result[fieldname] = label
	columns.clear()
	return result


def with_secondary_column(get_columns):
	@wraps(get_columns)
	def wrapper(filters, dims):
		columns = get_columns(filters, dims)
		position = next((i for i, column in enumerate(columns) if column.get("fieldname") == "bal_qty"), None)
		if position is not None:
			column = {
				"label": _("Secondary Qty"),
				"fieldname": "secondary_qty",
				"fieldtype": "Data",
				"width": 140,
			}
			columns.insert(position + 1, column)
		return columns

	return wrapper


def with_secondary_balance(execute):
	@wraps(execute)
	def wrapper(filters=None):
		from yrp.stock.dimensions import get_dimension_fieldnames

		columns, data = execute(filters)
		dimensions = get_dimension_fieldnames()
		to_date = frappe._dict(filters or {}).get("to_date")
		balances = get_secondary_balances({row["item"] for row in data}, to_date)
		for row in data:
			key = (row["item"], row["warehouse"], *(row.get(fieldname) or "" for fieldname in dimensions))
			row["secondary_qty"] = format_secondary_balance(row["item"], balances.get(key) or {})
		return columns, data

	return wrapper


def with_secondary_ledger(dependency_doctypes):
	@wraps(dependency_doctypes)
	def wrapper(filters=None):
		return sorted({*dependency_doctypes(filters), SECONDARY_LEDGER})

	return wrapper

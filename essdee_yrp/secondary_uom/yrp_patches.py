from functools import wraps

import frappe
from frappe import _

from essdee_yrp.secondary_uom.ledger import DOCTYPE as SECONDARY_LEDGER
from essdee_yrp.secondary_uom.ledger import (
	format_secondary_balance,
	get_secondary_balances,
)


def apply():
	"""Extend base YRP with Essdee's multi-UOM secondary quantities; safe to call repeatedly."""
	from yrp.stock import dimensions

	if getattr(dimensions, "_essdee_secondary_uom", False):
		return
	dimensions._essdee_secondary_uom = True
	patch_stock_balance()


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

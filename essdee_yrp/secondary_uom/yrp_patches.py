from contextvars import ContextVar
from functools import wraps

import frappe
from frappe import _
from frappe.utils import flt

from essdee_yrp.secondary_uom import yrp_functions
from essdee_yrp.secondary_uom.ledger import (
	cancel_secondary_entries,
	format_secondary_balance,
	get_secondary_balances,
	make_secondary_entries,
)
from essdee_yrp.secondary_uom.rule import (
	get_item_secondary_uoms,
	get_variant_stage,
	scale_secondary_quantities,
	set_secondary_quantities,
)

SECONDARY_LEDGER = "YRP Secondary Stock Ledger Entry"
QUANTITIES_FIELD = "secondary_quantities"
_created_sles = ContextVar("essdee_secondary_created_sles", default=None)


def apply():
	"""Extend base YRP with Essdee's multi-UOM secondary quantities; safe to call repeatedly."""
	from yrp.stock import dimensions

	if getattr(dimensions, "_essdee_secondary_uom", False):
		return
	dimensions._essdee_secondary_uom = True
	patch_dimensions(dimensions)
	patch_uom()
	patch_stock_ledger()
	patch_save_stock_items()
	patch_goods_received_note()
	patch_item()
	patch_item_master_template()
	patch_stock_balance()


def patch_dimensions(dimensions):
	dimensions.STOCK_DOCTYPES.extend([SECONDARY_LEDGER, "YRP Secondary Stock Reconciliation Item"])
	dimensions.OPERATIONAL_DOCTYPES.append("YRP Secondary Stock Reconciliation")
	# Only narrows Get Items; each row carries its own Lot.
	dimensions.OPERATIONAL_DIMENSION_FIELD_OVERRIDES["YRP Secondary Stock Reconciliation"] = {"reqd": 0}
	# Counted rows copy the dimensions of the ledger bucket, blank values included.
	dimensions.OPTIONAL_DIMENSION_DOCTYPES.add("YRP Secondary Stock Reconciliation Item")


def patch_uom():
	from yrp.stock import uom

	uom.resolve_item_uom = with_secondary_rule(uom.resolve_item_uom)
	uom.apply_item_uom = yrp_functions.apply_item_uom


def with_secondary_rule(resolve_item_uom):
	@wraps(resolve_item_uom)
	def wrapper(item_variant):
		details = resolve_item_uom(item_variant)
		if not details:
			return details
		item = frappe.get_cached_doc("Item", details.item)
		secondary = get_item_secondary_uoms(item, get_variant_stage(item, item_variant))
		details.update(
			secondary_uom=secondary.primary,
			secondary_uoms=secondary.uoms,
			mandatory_secondary_uoms=secondary.mandatory,
			default_secondary_uom=secondary.default,
			secondary_rule=secondary,
		)
		return details

	return wrapper


def patch_stock_ledger():
	from yrp.stock import stock_ledger

	stock_ledger._create_sle_document = recording_created_sles(stock_ledger._create_sle_document)
	stock_ledger.make_sl_entries = with_secondary_entries(stock_ledger.make_sl_entries)


def recording_created_sles(create_sle_document):
	@wraps(create_sle_document)
	def wrapper(args):
		doc = create_sle_document(args)
		created = _created_sles.get()
		if created is not None:
			created.append(doc.name)
		return doc

	return wrapper


def with_secondary_entries(make_sl_entries):
	@wraps(make_sl_entries)
	def wrapper(
		sl_entries, cancel=False, allow_negative_stock=False, return_details=False, force_inline=False
	):
		args = (sl_entries, cancel, allow_negative_stock, return_details, force_inline)
		if not sl_entries:
			return make_sl_entries(*args)
		if cancel:
			result = make_sl_entries(*args)
			first = sl_entries[0]
			cancel_secondary_entries(
				first["voucher_type"], first["voucher_no"], allow_negative=allow_negative_stock
			)
			return result
		created = []
		token = _created_sles.set(created)
		try:
			result = make_sl_entries(*args)
		finally:
			_created_sles.reset(token)
		post_secondary_entries(created, allow_negative_stock)
		return result

	return wrapper


def post_secondary_entries(sle_names, allow_negative_stock):
	"""Write secondary entries per posted SLE; an incoming transfer leg reuses its outgoing leg's entries."""
	written = {}
	for sle_name in sle_names:
		sle = frappe.db.get_value(
			"YRP Stock Ledger Entry", sle_name, ["qty", "paired_stock_ledger_entry"], as_dict=True
		)
		paired = written.get(sle.paired_stock_ledger_entry) if flt(sle.qty) > 0 else None
		written[sle_name] = make_secondary_entries(
			sle_name, paired=paired, allow_negative=allow_negative_stock
		)


def patch_save_stock_items():
	from yrp.stock import save_stock_items

	for config in save_stock_items.PARENT_CHILD_MAP.values():
		fields = config.get("value_fields") or []
		if "secondary_uom" in fields and QUANTITIES_FIELD not in fields:
			fields.append(QUANTITIES_FIELD)
	save_stock_items.PARENT_CHILD_MAP["YRP Stock Reconciliation"]["allow_secondary_qty"] = True
	save_stock_items.get_stage_secondary_rule = yrp_functions.get_stage_secondary_rule
	save_stock_items._set_cell_secondary_uom = yrp_functions._set_cell_secondary_uom
	save_stock_items.group_items_for_ui = yrp_functions.group_items_for_ui


def patch_goods_received_note():
	from yrp.yrp.doctype.yrp_goods_received_note import yrp_goods_received_note as grn

	grn._carry_saved_secondary_quantities = yrp_functions._carry_saved_secondary_quantities
	grn._pending_receivable_rows = carrying_saved_secondary(grn._pending_receivable_rows)
	grn._purchase_receipt_splits = yrp_functions._purchase_receipt_splits
	grn._existing_purchase_receipt_rows = yrp_functions._existing_purchase_receipt_rows


def carrying_saved_secondary(pending_receivable_rows):
	@wraps(pending_receivable_rows)
	def wrapper(wo, existing_rows=None, delivery_challan=None):
		rows = pending_receivable_rows(wo, existing_rows=existing_rows, delivery_challan=delivery_challan)
		yrp_functions._carry_saved_secondary_quantities(rows, existing_rows)
		return rows

	return wrapper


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


def patch_item():
	from yrp.yrp.doctype.yrp_item import yrp_item

	yrp_item._add_stage_secondary_uoms = yrp_functions._add_stage_secondary_uoms
	yrp_item._set_variant_secondary_uoms = yrp_functions._set_variant_secondary_uoms
	yrp_item._build_attribute_details = with_attribute_secondary_uoms(yrp_item._build_attribute_details)
	yrp_item._copy_template_fields = copying_secondary_uoms(yrp_item._copy_template_fields)
	yrp_item._create_variant = with_variant_secondary_uoms(yrp_item._create_variant)


def with_attribute_secondary_uoms(build_attribute_details):
	@wraps(build_attribute_details)
	def wrapper(item, dependent_attr_mapping):
		details = build_attribute_details(item, dependent_attr_mapping)
		parent = frappe.get_cached_doc("Item", item.variant_of) if item.variant_of else item
		secondary = get_item_secondary_uoms(parent)
		dependent_details = details.get("dependent_attribute_details")
		if dependent_details and dependent_details.get("attr_list"):
			secondary = yrp_functions._add_stage_secondary_uoms(parent, dependent_details)
		details["secondary_uom"] = secondary.primary
		details["secondary_uoms"] = secondary.as_dict()
		return details

	return wrapper


def copying_secondary_uoms(copy_template_fields):
	@wraps(copy_template_fields)
	def wrapper(template, variant):
		legacy = variant.get("secondary_unit_of_measure")
		copy_template_fields(template, variant)
		if variant.meta.get_field("secondary_unit_of_measure"):
			variant.secondary_unit_of_measure = legacy
		if variant.meta.get_field("secondary_uoms"):
			variant.set("secondary_uoms", [])
			for row in template.get("secondary_uoms") or []:
				data = row.as_dict(no_default_fields=True)
				variant.append("secondary_uoms", data)

	return wrapper


def with_variant_secondary_uoms(create_variant):
	@wraps(create_variant)
	def wrapper(template_doc, args, dependent_attr=None):
		variant = create_variant(template_doc, args, dependent_attr=dependent_attr)
		yrp_functions._set_variant_secondary_uoms(template_doc, variant)
		return variant

	return wrapper


def patch_item_master_template():
	from yrp.yrp.doctype.yrp_item_master_template import yrp_item_master_template as template

	template.PREFILL_FIELDS.pop("secondary_unit_of_measure", None)
	template.PREFILL_TABLES["secondary_uoms"] = "secondary_uoms"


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

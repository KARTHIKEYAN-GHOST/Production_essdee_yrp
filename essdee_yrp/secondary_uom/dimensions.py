import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

LEDGER_DOCTYPES = ("YRP Secondary Stock Ledger Entry", "YRP Secondary Stock Reconciliation Item")
# Counted rows copy the dimensions of the ledger bucket, blank values included.
OPTIONAL_DOCTYPES = {"YRP Secondary Stock Reconciliation Item"}
# Only narrows Get Items; each row carries its own Lot.
HEADER_DOCTYPE = "YRP Secondary Stock Reconciliation"


def create_secondary_dimension_fields(doc=None, method=None):
	"""Give Essdee's secondary ledger DocTypes the stock dimension fields yrp gives its own."""
	from yrp.stock.dimensions import MANAGED_DIMENSION_FIELD_MARKER, get_stock_dimensions

	dimensions = get_stock_dimensions()
	custom_fields = {}
	for dimension in dimensions:
		field = {
			"fieldname": dimension["fieldname"],
			"fieldtype": "Link",
			"options": dimension["dimension_doctype"],
			"label": dimension["label"],
			"reqd": 1,
			"module": "YRP Stock",
			"description": MANAGED_DIMENSION_FIELD_MARKER,
			"insert_after": "item",
		}
		if dimension["is_production_group"]:
			field["search_index"] = 1
			custom_fields.setdefault(HEADER_DOCTYPE, []).append({**field, "reqd": 0})
		for doctype in LEDGER_DOCTYPES:
			custom_fields.setdefault(doctype, []).append(
				{**field, "reqd": 0} if doctype in OPTIONAL_DOCTYPES else field
			)
	if custom_fields:
		create_custom_fields(custom_fields, update=True)
	delete_removed_dimension_fields({dimension["fieldname"] for dimension in dimensions})


def delete_removed_dimension_fields(fieldnames):
	from yrp.stock.dimensions import MANAGED_DIMENSION_FIELD_MARKER

	for row in frappe.get_all(
		"Custom Field",
		filters={"dt": ("in", [*LEDGER_DOCTYPES, HEADER_DOCTYPE]), "fieldtype": "Link"},
		fields=["name", "fieldname", "description"],
	):
		if row.fieldname not in fieldnames and MANAGED_DIMENSION_FIELD_MARKER in (row.description or ""):
			frappe.db.delete("Custom Field", {"name": row.name})

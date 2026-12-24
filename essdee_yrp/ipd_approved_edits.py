import frappe
from frappe.model import no_value_fields, table_fields
from frappe.utils import cint, cstr, flt

PROCESS_TABLE = "ipd_processes"
EMBELLISHMENT_FIELD = "emblishment_details_json"
PACKING_ATTRIBUTE_TABLE = "packing_attribute_details"
# On Approved garment IPDs only IPD Processes, Packing ("Based on Other
# Attribute Mapping" & its table, Packing Attribute Details quantities, and
# Packing Combo), and Embellishment stay editable.
PACKING_FIELDS = (
	"based_on_other_attribute_mapping",
	"packing_mode",
	"packing_size_details",
	"packing_assortment_attributes",
	"packing_assortment_json",
	"packing_combo",
)
APPROVED_EDIT_FIELDS = (
	PROCESS_TABLE,
	EMBELLISHMENT_FIELD,
	PACKING_ATTRIBUTE_TABLE,
	*PACKING_FIELDS,
)
NUMERIC_FIELDTYPES = ("Float", "Currency", "Percent")
INTEGER_FIELDTYPES = ("Int", "Check")


def get_approved_edit_changes(doc, before) -> tuple[list[str], bool]:
	"""Compare a save of an Approved IPD with its stored copy.

	Returns the labels of locked fields that changed, and whether an allowed edit
	(IPD Processes, Packing mapping/combo/quantities, or Embellishment) is present.
	"""
	locked = []
	allowed = False
	for df in doc.meta.fields:
		if df.fieldname == PROCESS_TABLE:
			allowed = allowed or has_changed(doc, before, df)
		elif df.fieldname == EMBELLISHMENT_FIELD:
			changed, valid = get_embellishment_change(doc, before)
			allowed = allowed or changed
			if not valid:
				locked.append(df.label or df.fieldname)
		elif df.fieldname == PACKING_ATTRIBUTE_TABLE:
			changed, valid = get_packing_attribute_quantity_change(doc, before)
			allowed = allowed or changed
			if not valid:
				locked.append(df.label or df.fieldname)
		elif df.fieldtype in no_value_fields and df.fieldtype not in table_fields:
			continue
		elif df.fieldname in PACKING_FIELDS:
			allowed = allowed or has_changed(doc, before, df)
		elif has_changed(doc, before, df):
			locked.append(df.label or df.fieldname)
	return locked, allowed


def has_changed(doc, before, df) -> bool:
	if df.fieldtype in table_fields:
		return get_rows(doc, df) != get_rows(before, df)
	return normalize(df, doc.get(df.fieldname)) != normalize(df, before.get(df.fieldname))


def get_packing_attribute_quantity_change(doc, before) -> tuple[bool, bool]:
	"""Return (quantities changed, attribute values & row set are unchanged)."""
	stored = before.get(PACKING_ATTRIBUTE_TABLE) or []
	incoming = doc.get(PACKING_ATTRIBUTE_TABLE) or []
	stored_keys = [(row.name, cstr(row.get("attribute_value"))) for row in stored]
	incoming_keys = [(row.name, cstr(row.get("attribute_value"))) for row in incoming]
	if incoming_keys != stored_keys:
		return False, False
	changed = [flt(row.get("quantity")) for row in incoming] != [flt(row.get("quantity")) for row in stored]
	if changed and cint(doc.get("auto_calculate")):
		return False, False
	return changed, True


def get_embellishment_change(doc, before) -> tuple[bool, bool]:
	"""Return (embellishment table changed, incoming value is a valid process->panels map)."""
	incoming = frappe.parse_json(doc.get(EMBELLISHMENT_FIELD)) or {}
	stored = frappe.parse_json(before.get(EMBELLISHMENT_FIELD)) or {}
	if not isinstance(incoming, dict):
		return False, False
	if not all(isinstance(panels, list) for panels in incoming.values()):
		return False, False
	return incoming != stored, True


def get_rows(doc, df) -> list[tuple]:
	child_fields = [
		child for child in frappe.get_meta(df.options).fields if child.fieldtype not in no_value_fields
	]
	return [
		(row.name, *(normalize(child, row.get(child.fieldname)) for child in child_fields))
		for row in doc.get(df.fieldname) or []
	]


def normalize(df, value):
	if df.fieldtype in NUMERIC_FIELDTYPES:
		return flt(value)
	if df.fieldtype in INTEGER_FIELDTYPES:
		return cint(value)
	if value in (None, ""):
		return None
	if df.fieldtype == "JSON":
		return frappe.parse_json(value)
	return cstr(value)

import copy
import json

import frappe
from frappe import _
from frappe.utils import flt
from yrp.stock import save_stock_items

from essdee_yrp.secondary_uom.item import get_attribute_details
from essdee_yrp.secondary_uom.rule import (
	QUANTITIES_FIELD,
	apply_secondary_quantities,
	get_stored_secondary_quantities,
	get_variant_secondary_uoms,
	is_secondary_pair_edited,
	read_secondary_quantities,
	set_secondary_quantities,
)


def get_editor_config(parent_doctype, config=None):
	"""yrp's editor config for the parent, with every Secondary UOM cell also carrying secondary_quantities."""
	config = copy.deepcopy(config or save_stock_items._get_map_config(parent_doctype))
	fields = config.setdefault("value_fields", [])
	if "secondary_uom" in fields and QUANTITIES_FIELD not in fields:
		fields.append(QUANTITIES_FIELD)
	if parent_doctype == "YRP Stock Reconciliation":
		config["allow_secondary_qty"] = True
	return config


def group_items_for_ui(child_rows, parent_doctype, *, config=None):
	"""yrp's grouped editor matrix with each item's secondary rule and each cell's secondary quantities."""
	config = get_editor_config(parent_doctype, config)
	grouped = save_stock_items.group_items_for_ui(child_rows, parent_doctype, config=config)
	return add_secondary_rules(grouped, config)


def ungroup_items_from_ui(item_details, parent_doctype, keep_zero=False, *, config=None):
	config = get_editor_config(parent_doctype, config)
	return save_stock_items.ungroup_items_from_ui(item_details, parent_doctype, keep_zero, config=config)


def group_correction_items_for_ui(child_rows, parent_doctype):
	blocks = save_stock_items.group_correction_items_for_ui(child_rows, parent_doctype)
	rows = [dict(row) if isinstance(row, dict) else row.as_dict() for row in child_rows or []]
	for block in blocks:
		own = [row for row in rows if row.get("work_order_correction") == block["work_order_correction"]]
		block["item_details"] = group_items_for_ui(own, parent_doctype)
	return blocks


def ungroup_correction_items_from_ui(correction_details, parent_doctype, keep_zero=False):
	rows = save_stock_items.ungroup_correction_items_from_ui(correction_details, parent_doctype, keep_zero)
	if isinstance(correction_details, str):
		correction_details = json.loads(correction_details or "[]")
	quantities = [
		row.get(QUANTITIES_FIELD)
		for block in correction_details or []
		for row in ungroup_items_from_ui(block.get("item_details") or [], parent_doctype, keep_zero)
	]
	for row, entries in zip(rows, quantities, strict=True):
		row[QUANTITIES_FIELD] = entries
	return rows


def get_stage_secondary_rule(attr_details, variant_attributes):
	"""The Item's secondary rule, or its stage's rule when the Item has a Dependent Attribute."""
	dependent_attribute = attr_details.get("dependent_attribute")
	if not dependent_attribute:
		return attr_details.get("secondary_uoms")
	stages = (attr_details.get("dependent_attribute_details") or {}).get("attr_list") or {}
	return (stages.get(variant_attributes.get(dependent_attribute)) or {}).get("secondary_uoms")


def add_stage_secondary_rules(group, details, config, entry):
	"""Copy each stage's secondary rule onto the group's dependent_attribute_details for Desk editing."""
	group_dep = group.get("dependent_attribute_details")
	detail_stages = (details.get("dependent_attribute_details") or {}).get("attr_list")
	if not group_dep or not detail_stages:
		return
	group_stages = group_dep.get("attr_list")
	if not group_stages:
		return
	copied_stages = {stage: dict(stage_details) for stage, stage_details in group_stages.items()}
	for stage, stage_details in detail_stages.items():
		if stage not in copied_stages or "secondary_uoms" in copied_stages[stage]:
			continue
		stage_rule = stage_details.get("secondary_uoms")
		offered = save_stock_items.get_offered_secondary_uom(
			config, entry, stage_rule.get("primary") if stage_rule else None
		)
		copied_stages[stage]["secondary_uoms"] = stage_rule if offered else None
	group["dependent_attribute_details"] = {**group_dep, "attr_list": copied_stages}


def add_secondary_rules(grouped, config):
	has_cell_secondary_uom = "secondary_uom" in (config.get("value_fields") or [])
	details_by_item = {}
	for group in grouped or []:
		for entry in group.get("items") or []:
			if entry["name"] not in details_by_item:
				details_by_item[entry["name"]] = get_attribute_details(entry["name"])
			details = details_by_item[entry["name"]]
			if group.get("dependent_attribute"):
				add_stage_secondary_rules(group, details, config, entry)
			rule = get_stage_secondary_rule(details, entry.get("attributes") or {})
			primary = rule.get("primary") if rule else details.get("secondary_uom")
			offered = save_stock_items.get_offered_secondary_uom(config, entry, primary)
			entry["secondary_uom"] = entry.get("secondary_uom") or offered
			entry["secondary_uoms"] = rule if offered else None
			if has_cell_secondary_uom:
				for cell in (entry.get("values") or {}).values():
					set_cell_secondary_quantities(cell, offered)
	return grouped


def set_cell_secondary_quantities(cell, offered_uom):
	shown_uom = cell.get("secondary_uom") or offered_uom
	if shown_uom:
		cell["secondary_uom"] = shown_uom
		cell[QUANTITIES_FIELD] = read_secondary_quantities(frappe._dict(cell))
	else:
		cell.pop("secondary_uom", None)
		cell.pop(QUANTITIES_FIELD, None)


# Parent doctype: (onload / editor field, child table, editor config doctype, keep_zero)
EDITORS = {
	"YRP Stock Entry": [("item_details", "items", "YRP Stock Entry", False)],
	"YRP Stock Update": [("item_details", "stock_update_details", "YRP Stock Update", False)],
	"YRP Stock Reconciliation": [("item_details", "items", "YRP Stock Reconciliation", False)],
	"Purchase Order": [("item_details", "items", "Purchase Order", False)],
	"YRP Work Order": [
		("deliverable_details", "deliverables", "YRP Work Order Deliverables", False),
		("receivable_details", "receivables", "YRP Work Order Receivables", False),
	],
	"YRP Work Order Correction": [
		("deliverable_details", "deliverables", "YRP Work Order Deliverables", False),
		("receivable_details", "receivables", "YRP Work Order Receivables", False),
	],
	"YRP Delivery Challan": [("item_details", "items", "YRP Delivery Challan", True)],
	"YRP Goods Received Note": [("item_details", "items", "YRP Goods Received Note", False)],
}
CORRECTION_EDITORS = {"YRP Delivery Challan": True, "YRP Goods Received Note": False}


def _needs_regroup_for_secondary_quantities(rows):
	"""True only when a row holds multi-UOM quantities that yrp's single-pair grouping cannot reconstruct."""
	for row in rows or []:
		stored = get_stored_secondary_quantities(row)
		if not stored:
			continue
		non_zero = [entry for entry in stored if flt(entry["qty"])]
		if len(non_zero) > 1:
			return True
		if non_zero and (
			non_zero[0]["uom"] != row.get("secondary_uom")
			or abs(non_zero[0]["qty"] - flt(row.get("secondary_qty"))) >= 1e-9
		):
			return True
	return False


def set_onload_secondary_quantities(doc, method=None):
	"""Enrich the editor matrices yrp put on onload in place; regroup only when multi-UOM rows require it."""
	if doc.doctype == "YRP Work Order" and doc.get("production_detail"):
		return
	onload = doc.get("__onload") or {}
	for field, table, parent_doctype, _keep_zero in EDITORS.get(doc.doctype, []):
		if field not in onload or (field == "item_details" and doc.doctype in CORRECTION_EDITORS):
			continue
		existing = onload.get(field)
		if not existing:
			continue
		rows = doc.get(table) or []
		if _needs_regroup_for_secondary_quantities(rows):
			doc.set_onload(field, group_items_for_ui(rows, parent_doctype))
		else:
			doc.set_onload(field, add_secondary_rules(existing, get_editor_config(parent_doctype)))
	if doc.doctype in CORRECTION_EDITORS and onload.get("correction_item_details"):
		correction_rows = doc.get("correction_items") or []
		if _needs_regroup_for_secondary_quantities(correction_rows):
			blocks = group_correction_items_for_ui(correction_rows, doc.doctype)
		else:
			config = get_editor_config(doc.doctype)
			blocks = onload["correction_item_details"]
			for block in blocks:
				block["item_details"] = add_secondary_rules(block.get("item_details") or [], config)
		if doc.doctype == "YRP Goods Received Note" and doc.get("docstatus") == 0:
			from essdee_yrp.secondary_uom.grn import get_grn_sent_secondary_uoms, limit_item_details

			sent = get_grn_sent_secondary_uoms(doc)
			for block in blocks:
				block["item_details"] = limit_item_details(block.get("item_details") or [], sent)
		doc.set_onload("correction_item_details", blocks)


def get_editor_snapshot(doc):
	"""The editor input and current row objects, taken before yrp rebuilds the rows from the editor."""
	fields = [field for field, *_rest in EDITORS.get(doc.doctype, [])]
	if doc.doctype in CORRECTION_EDITORS:
		fields.append("correction_item_details")
	existing = [row for table in get_editor_tables(doc) for row in doc.get(table) or []]
	return frappe._dict(
		input={field: copy.deepcopy(doc.get(field)) for field in fields if doc.get(field)},
		existing=existing,
		rows={id(row) for row in existing},
		synced=set(),
	)


def get_editor_tables(doc):
	tables = [table for _field, table, *_rest in EDITORS.get(doc.doctype, [])]
	return [*tables, "correction_items"] if doc.doctype in CORRECTION_EDITORS else tables


def sync_editor_secondary_quantities(doc, snapshot):
	"""Copy each rebuilt row's secondary quantities from the same editor input yrp just flattened."""
	for field, table, parent_doctype, keep_zero in EDITORS.get(doc.doctype, []):
		if field in snapshot.input and is_rebuilt(doc, table, snapshot):
			rows = ungroup_items_from_ui(snapshot.input[field], parent_doctype, keep_zero)
			copy_secondary_quantities(doc, table, rows)
			snapshot.synced.add(table)
	field = "correction_item_details"
	if field in snapshot.input and is_rebuilt(doc, "correction_items", snapshot):
		keep_zero = CORRECTION_EDITORS[doc.doctype]
		rows = ungroup_correction_items_from_ui(snapshot.input[field], doc.doctype, keep_zero)
		copy_secondary_quantities(doc, "correction_items", rows)
		snapshot.synced.add("correction_items")


def is_rebuilt(doc, table, snapshot):
	rows = doc.get(table) or []
	return table not in snapshot.synced and rows and not any(id(row) in snapshot.rows for row in rows)


def copy_secondary_quantities(doc, table, rows):
	targets = doc.get(table) or []
	if len(targets) != len(rows):
		frappe.throw(
			_("Could not match the Secondary Qty to the {0} rows. Please reload and try again.").format(table)
		)
	for target, row in zip(targets, rows, strict=True):
		if target.meta.get_field(QUANTITIES_FIELD):
			target.set(QUANTITIES_FIELD, row.get(QUANTITIES_FIELD))
			stored = get_stored_secondary_quantities(target)
			entries = stored if stored else read_secondary_quantities(target)
			set_secondary_quantities(target, entries)


def keep_entered_secondary_pairs(doc):
	"""Fold a pair-only edit into secondary_quantities before yrp resets the pair from the Item."""
	for table in get_stock_row_tables(doc):
		for row in doc.get(table) or []:
			if row.meta.get_field(QUANTITIES_FIELD) and is_secondary_pair_edited(row):
				set_secondary_quantities(row, read_secondary_quantities(row))
			elif not row.meta.get_field(QUANTITIES_FIELD):
				row._entered_secondary_pair = (
					(row.get("secondary_uom"), flt(row.get("secondary_qty")))
					if row.get("secondary_uom")
					else None
				)


def apply_row_secondary_quantities(doc):
	"""Normalize every row to its Item's secondary rule and derive the pair; on submit, require mandatory UOMs."""
	for table in get_stock_row_tables(doc):
		for row in doc.get(table) or []:
			item_variant = row.get("item_variant") or row.get("item") or row.get("item_code")
			if item_variant and row.meta.get_field("secondary_uom"):
				if not row.meta.get_field(QUANTITIES_FIELD):
					entered = getattr(row, "_entered_secondary_pair", None)
					row._entered_secondary_pair = None
					if entered is not None:
						row.secondary_uom, row.secondary_qty = entered
				apply_secondary_quantities(
					row,
					get_variant_secondary_uoms(item_variant),
					read_pair=not row.meta.get_field(QUANTITIES_FIELD),
				)


def get_stock_row_tables(doc):
	return [
		field.fieldname
		for field in doc.meta.get_table_fields()
		if frappe.get_meta(field.options).has_field("secondary_uom")
	]


class SecondaryQuantitiesEditorMixin:
	"""Keep multi-UOM secondary quantities through yrp's editor flatten and UOM reset."""

	def before_validate(self):
		keep_entered_secondary_pairs(self)
		self._secondary_editor = get_editor_snapshot(self)
		if base := getattr(super(), "before_validate", None):
			base()
		self.sync_secondary_editors()

	def sync_vue_item_details(self):
		if base := getattr(super(), "sync_vue_item_details", None):
			base()
		self.sync_secondary_editors()

	def sync_vue_correction_item_details(self):
		if base := getattr(super(), "sync_vue_correction_item_details", None):
			base()
		self.sync_secondary_editors()

	def validate(self):
		if base := getattr(super(), "validate", None):
			base()
		self.sync_secondary_editors()
		apply_row_secondary_quantities(self)

	def sync_secondary_editors(self):
		"""Copy secondary quantities onto rows yrp has just rebuilt from the editor, once per table."""
		if snapshot := getattr(self, "_secondary_editor", None):
			sync_editor_secondary_quantities(self, snapshot)


def apply_reservation_secondary_quantities(doc, method=None):
	"""A reservation keeps its own secondary quantities after yrp resets the pair from the Item."""
	if doc.get("item_code"):
		apply_secondary_quantities(
			doc,
			get_variant_secondary_uoms(doc.item_code),
			read_pair=not bool(doc.get(QUANTITIES_FIELD)),
		)


@frappe.whitelist()
def make_stock_in_entry(source_name, target_doc=None):
	from yrp.yrp_stock.doctype.yrp_stock_entry.yrp_stock_entry import make_stock_in_entry as make_base

	doclist = make_base(source_name, target_doc)
	doclist.set_onload("item_details", group_items_for_ui(doclist.get("items") or [], "YRP Stock Entry"))
	return doclist


@frappe.whitelist()
def get_purchase_order_defaults(purchase_order):
	from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import (
		get_purchase_order_defaults as get_base_defaults,
	)

	defaults = get_base_defaults(purchase_order)
	defaults["item_details"] = group_items_for_ui(defaults["items"], "YRP Goods Received Note")
	return defaults

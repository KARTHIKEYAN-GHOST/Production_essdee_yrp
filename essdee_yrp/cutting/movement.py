"""Essdee cut-panel movement adapters for generic YRP transactions.

The bundle/panel selection and bundle ledger are Essdee business concepts.
Stock Entry, Delivery Challan, and Goods Received Note remain base-YRP
documents: this module only builds their generic item payloads and mirrors the
selected bundle movement into the Essdee bundle ledger on submit/cancel.
"""

import json
from collections import defaultdict

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_address_display, get_default_address
from frappe.utils import cint, flt
from yrp import attribute_links as attribute_db
from yrp.attribute_links import value as _attribute_value
from yrp.stock.dimensions import apply_dimension_defaults, get_dimension_fieldnames
from yrp.utils import get_variant_attr_details
from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import (
	_get_warehouse_for_supplier,
)
from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import (
	get_work_order_defaults as get_dc_work_order_defaults,
)
from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import (
	get_work_order_defaults as get_grn_work_order_defaults,
)
from yrp.yrp.doctype.yrp_item.yrp_item import get_or_create_variant
from yrp.yrp.doctype.yrp_item_dependent_attribute_mapping.yrp_item_dependent_attribute_mapping import (
	get_dependent_attribute_details,
)

from essdee_yrp.essdee_yrp.doctype.sd_yrp_cut_bundle_movement_ledger.sd_yrp_cut_bundle_movement_ledger import (
	_collapsed_set_combination_key,
	validate_exact_bundles_not_collapsed,
)
from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import get_dia_attribute
from essdee_yrp.item_matrix import normalize_item_matrix_row_indexes
from essdee_yrp.secondary_uom.editor import group_correction_items_for_ui, group_items_for_ui

_COMPLETION_PURPOSES = {"DC Completion", "GRN Completion", "Receive at Warehouse"}
_ROOT_TRANSACTION_DOCTYPES = (
	"YRP Stock Entry",
	"YRP Delivery Challan",
	"YRP Goods Received Note",
)


def _json_dict(value):
	if not value:
		return {}
	if isinstance(value, dict):
		return value
	try:
		data = json.loads(value)
	except TypeError, ValueError, json.JSONDecodeError:
		frappe.throw(_("Invalid Set Combination data in the cut-panel movement."))
	if not isinstance(data, dict):
		frappe.throw(_("Set Combination must be a JSON object."))
	return data


def _json_key(value):
	return json.dumps(_json_dict(value), sort_keys=True, separators=(",", ":"))


def _movement_uses_collapsed(movement):
	return any(
		cint(row.get("moved")) and flt(row.get("move_qty")) > 0
		for row in (movement.get("collapsed_details") or [])
	)


def _require_create_permission(doctype):
	frappe.has_permission(doctype, "create", throw=True)


def get_submitted_root_transactions(cpm_name, *, exclude_doctype=None, exclude_name=None):
	"""Return submitted root transactions that moved a CPM.

	Drafts never claim a CPM: they stay for analysis and any one of them may be submitted.
	Completion Stock Entries are follow-up legs of a DC/GRN and intentionally
	share its Cut Panel Movement. They do not compete for root ownership.
	"""
	owners = []
	for doctype in _ROOT_TRANSACTION_DOCTYPES:
		filters = {
			"cut_panel_movement": cpm_name,
			"docstatus": 1,
		}
		if doctype == exclude_doctype and exclude_name:
			filters["name"] = ["!=", exclude_name]
		if doctype == "YRP Stock Entry":
			filters["purpose"] = ["not in", tuple(_COMPLETION_PURPOSES)]
		for row in frappe.get_all(
			doctype,
			filters=filters,
			fields=["name", "docstatus", "creation"],
		):
			owners.append(
				frappe._dict(
					doctype=doctype,
					name=row.name,
					docstatus=row.docstatus,
					creation=row.creation,
				)
			)
	return sorted(owners, key=lambda row: row.creation)


def get_submitted_root_transactions_by_movement(cpm_names):
	"""`get_submitted_root_transactions` for many CPMs with one query per root doctype.

	A CPM with two same-doctype roots tied on creation and modified has no deterministic order, so it keeps the per-CPM read.
	"""
	owners = {name: [] for name in cpm_names}
	if not owners:
		return owners
	ambiguous = set()
	for doctype in _ROOT_TRANSACTION_DOCTYPES:
		filters = {"cut_panel_movement": ["in", list(owners)], "docstatus": 1}
		if doctype == "YRP Stock Entry":
			filters["purpose"] = ["not in", tuple(_COMPLETION_PURPOSES)]
		seen = set()
		for row in frappe.get_all(
			doctype,
			filters=filters,
			fields=["name", "docstatus", "creation", "modified", "cut_panel_movement"],
		):
			if row.cut_panel_movement not in owners:
				# The collation matched a differently spelled link; keep the exact per-CPM answer.
				return {name: get_submitted_root_transactions(name) for name in owners}
			key = (row.cut_panel_movement, row.creation, row.modified)
			if key in seen:
				ambiguous.add(row.cut_panel_movement)
			seen.add(key)
			owners[row.cut_panel_movement].append(
				frappe._dict(
					doctype=doctype,
					name=row.name,
					docstatus=row.docstatus,
					creation=row.creation,
				)
			)
	return {
		name: get_submitted_root_transactions(name)
		if name in ambiguous
		else sorted(rows, key=lambda row: row.creation)
		for name, rows in owners.items()
	}


def _get_submitted_root_transaction(cpm_name, *, exclude_doctype=None, exclude_name=None):
	owners = get_submitted_root_transactions(
		cpm_name,
		exclude_doctype=exclude_doctype,
		exclude_name=exclude_name,
	)
	return (owners[0].doctype, owners[0].name) if owners else None


def get_already_moved_message(cpm_name, doctype, name):
	return _(
		"Cut Panel Movement {0} is already moved by submitted {1} {2}. "
		"Cancel it before submitting or creating another transaction."
	).format(cpm_name, doctype, name)


def validate_transaction_link(doc, method=None):
	"""Enforce one submitted root Stock Entry/DC/GRN per submitted CPM; drafts never block."""
	del method
	cpm_name = doc.get("cut_panel_movement")
	if not cpm_name or (doc.doctype == "YRP Stock Entry" and doc.purpose in _COMPLETION_PURPOSES):
		return

	cpm = frappe.db.get_value(
		"SD YRP Cut Panel Movement",
		cpm_name,
		["docstatus", "against", "against_id", "cut_panel_movement_json"],
		as_dict=True,
		for_update=True,
	)
	if not cpm or cpm.docstatus != 1:
		frappe.throw(_("Cut Panel Movement {0} must be submitted.").format(cpm_name))
	if doc.doctype != "YRP Stock Entry":
		# The CPM owns the stock type: collapsed quantities move as Allow Non Bundle.
		doc.allow_non_bundle = cint(_movement_uses_collapsed(_json_dict(cpm.cut_panel_movement_json)))
	if cpm.against_id and (cpm.against != doc.doctype or cpm.against_id != doc.name):
		frappe.throw(get_already_moved_message(cpm_name, cpm.against, cpm.against_id))

	owner = _get_submitted_root_transaction(
		cpm_name,
		exclude_doctype=doc.doctype,
		exclude_name=doc.name,
	)
	if owner:
		frappe.throw(get_already_moved_message(cpm_name, *owner))


def _load_movement(doc_name, *, allow_linked=False):
	doc = frappe.get_doc("SD YRP Cut Panel Movement", doc_name)
	doc.check_permission("read")
	if doc.docstatus != 1:
		frappe.throw(_("Cut Panel Movement {0} must be submitted.").format(doc.name))
	if doc.against_id and not allow_linked:
		frappe.throw(get_already_moved_message(doc.name, doc.against, doc.against_id))
	if not allow_linked:
		owner = _get_submitted_root_transaction(doc.name)
		if owner:
			frappe.throw(get_already_moved_message(doc.name, *owner))
	if not doc.cut_panel_movement_json:
		frappe.throw(_("Cut Panel Movement {0} has no selected bundles.").format(doc.name))
	return doc


def _get_uom(ipd_doc):
	details = get_dependent_attribute_details(ipd_doc.dependent_attribute_mapping)
	stage = (details.get("attr_list") or {}).get(_attribute_value(ipd_doc.stiching_in_stage)) or {}
	uom = stage.get("uom")
	if not uom:
		frappe.throw(
			_("UOM is not configured for stitching stage {0} in {1}.").format(
				_attribute_value(ipd_doc.stiching_in_stage), ipd_doc.dependent_attribute_mapping
			)
		)
	return uom


def get_grouped_movement_rows(doc_name, target_doctype, *, allow_linked=False):
	"""Return the selected CPM panels/accessories as flat target item rows."""
	if target_doctype not in {"YRP Stock Entry", "YRP Delivery Challan", "YRP Goods Received Note"}:
		frappe.throw(_("Unsupported Cut Panel Movement target {0}.").format(target_doctype))

	doc = _load_movement(doc_name, allow_linked=allow_linked)
	ipd_name, item_name = attribute_db.get_value("SD YRP Lot", doc.lot, ["production_detail", "item"]) or (
		None,
		None,
	)
	if not ipd_name or not item_name:
		frappe.throw(_("Lot {0} is missing its Item Production Detail or Item.").format(doc.lot))
	ipd_doc = frappe.get_cached_doc("YRP Item Production Detail", ipd_name)
	uom = _get_uom(ipd_doc)

	panel_qty = {
		_attribute_value(row.stiching_attribute_value): flt(row.quantity)
		for row in ipd_doc.get("stiching_item_details") or []
	}
	movement = frappe.parse_json(doc.cut_panel_movement_json)
	if not isinstance(movement, dict):
		frappe.throw(_("Cut Panel Movement data must be a JSON object."))

	variant_totals = defaultdict(float)
	variant_group = {}
	selected_exact = False
	for colour, colour_data in (movement.get("data") or {}).items():
		part = _attribute_value(colour_data.get("part"))
		panels = (
			(movement.get("panels") or {}).get(part, [])
			if ipd_doc.is_set_item
			else (movement.get("panels") or [])
		)
		for data in colour_data.get("data") or []:
			combination = _json_dict(data.get("set_combination"))
			for grouped_panel in panels:
				if not data.get(grouped_panel) or not data.get(f"{grouped_panel}_moved"):
					continue
				selected_exact = True
				for panel in (p.strip() for p in grouped_panel.split(",") if p.strip()):
					if panel not in panel_qty:
						frappe.throw(_("Panel {0} is not configured in {1}.").format(panel, ipd_name))
					attributes = {
						ipd_doc.primary_item_attribute: _attribute_value(data.get("size")),
						ipd_doc.packing_attribute: data.get(f"{grouped_panel}_colour"),
						ipd_doc.dependent_attribute: _attribute_value(ipd_doc.stiching_in_stage),
						ipd_doc.stiching_attribute: panel,
					}
					variant = get_or_create_variant(item_name, attributes)
					key = (variant, _json_key(combination))
					variant_totals[key] += flt(data.get(grouped_panel)) * panel_qty[panel]
					variant_group[key] = (panel, colour, combination)

	selected_collapsed = _movement_uses_collapsed(movement)
	if selected_exact and selected_collapsed:
		frappe.throw(
			_(
				"Exact bundles and collapsed quantities cannot be mixed in one Cut Panel Movement. "
				"Create separate movements for the two stock types."
			)
		)
	if selected_exact:
		validate_exact_bundles_not_collapsed(doc)
	for collapsed in movement.get("collapsed_details") or []:
		if not cint(collapsed.get("moved")):
			continue
		quantity = flt(collapsed.get("move_qty"), 3)
		available = flt(collapsed.get("quantity"), 3)
		if quantity <= 0:
			continue
		if quantity > available:
			frappe.throw(_("Collapsed move qty {0} exceeds available qty {1}.").format(quantity, available))
		panel = _attribute_value(collapsed.get("panel"))
		if panel not in panel_qty:
			frappe.throw(_("Panel {0} is not configured in {1}.").format(panel, ipd_name))
		combination = _json_dict(collapsed.get("set_combination"))
		attributes = {
			ipd_doc.primary_item_attribute: _attribute_value(collapsed.get("size")),
			ipd_doc.packing_attribute: _attribute_value(collapsed.get("colour")),
			ipd_doc.dependent_attribute: _attribute_value(ipd_doc.stiching_in_stage),
			ipd_doc.stiching_attribute: panel,
		}
		variant = get_or_create_variant(item_name, attributes)
		key = (variant, _json_key(combination))
		# Collapsed CBML quantities are already stored as physical panel pieces,
		# including the IPD per-garment panel multiplier.
		variant_totals[key] += quantity
		variant_group[key] = (panel, _attribute_value(collapsed.get("colour")), combination)

	default_received_type = frappe.db.get_single_value("YRP Stock Settings", "default_received_type")
	rows = []
	row_index = -1
	table_index = -1
	current_group = None
	for key in sorted(
		variant_totals,
		key=lambda value: (
			variant_group[value][0],
			variant_group[value][1],
			value[1],
			value[0],
		),
	):
		variant, combination_key = key
		combined_panel, colour, combination = variant_group[key]
		group_key = (combined_panel, colour, combination_key)
		if group_key != current_group:
			current_group = group_key
			row_index += 1
			table_index += 1
		row = {
			("item" if target_doctype == "YRP Stock Entry" else "item_variant"): variant,
			("qty" if target_doctype != "YRP Goods Received Note" else "quantity"): flt(variant_totals[key]),
			"uom": uom,
			"table_index": table_index,
			"row_index": row_index,
			"set_combination": combination,
			"lot": doc.lot,
			"received_type": default_received_type,
		}
		rows.append(row)

	table_index += 1
	row_index += 1
	for accessory in movement.get("accessory_data") or []:
		qty = flt(accessory.get("moved_weight"))
		if qty <= 0:
			continue
		cloth_item = accessory.get("cloth_name")
		if not cloth_item:
			frappe.throw(_("A moved accessory is missing its cloth Item."))
		variant = get_or_create_variant(
			cloth_item,
			{
				ipd_doc.packing_attribute: _attribute_value(accessory.get("colour")),
				get_dia_attribute(): _attribute_value(accessory.get("dia")),
			},
		)
		accessory_uom = frappe.db.get_value("Item", cloth_item, "stock_uom")
		row = {
			("item" if target_doctype == "YRP Stock Entry" else "item_variant"): variant,
			("qty" if target_doctype != "YRP Goods Received Note" else "quantity"): qty,
			"uom": accessory_uom,
			"table_index": table_index,
			"row_index": row_index,
			"set_combination": {},
			"lot": doc.lot,
			"received_type": default_received_type,
		}
		rows.append(row)
		row_index += 1

	if not rows:
		frappe.throw(_("No moved panel or accessory quantity was selected."))
	apply_dimension_defaults(rows)
	return doc, ipd_doc, rows


def new_transaction_from_defaults(doctype, defaults):
	"""Unsaved transaction from CPM defaults; grouped editor payloads are stored as JSON text."""
	doc = frappe.new_doc(doctype)
	table_fields = {df.fieldname for df in doc.meta.get_table_fields()}
	doc.update(
		{
			key: frappe.as_json(value)
			if isinstance(value, (list, dict)) and key not in table_fields
			else value
			for key, value in defaults.items()
		}
	)
	return doc


def build_stock_entry_defaults(doc_name):
	_require_create_permission("YRP Stock Entry")
	doc, _ipd, rows = get_grouped_movement_rows(doc_name, "YRP Stock Entry")
	from_warehouse = _get_warehouse_for_supplier(doc.from_warehouse)
	if not from_warehouse:
		frappe.throw(
			_("Exactly one enabled Warehouse must be linked to Supplier {0}.").format(doc.from_warehouse)
		)
	defaults = {
		"purpose": "Send to Warehouse",
		"from_warehouse": from_warehouse,
		"from_supplier": doc.from_warehouse,
		"cut_panel_movement": doc.name,
		"items": rows,
		"item_details": group_items_for_ui(rows, "YRP Stock Entry"),
	}
	if _movement_uses_collapsed(frappe.parse_json(doc.cut_panel_movement_json)):
		defaults["allow_non_bundle"] = 1
	return defaults


def _movement_details(rows, qty_field):
	details = {}
	for row in rows:
		key = (row.get("item_variant"), _json_key(row.get("set_combination")))
		if key not in details:
			details[key] = frappe._dict(
				qty=0,
				table_index=row.get("table_index"),
				row_index=row.get("row_index"),
			)
		details[key].qty += flt(row.get(qty_field))
	return details


def _allocate_movement_qty(rows, qty, *, split_by_pending):
	"""Split a moved quantity over same-variant rows; a DC fills each received-type row up to its pending first."""
	allocation = [0.0] * len(rows)
	if split_by_pending:
		for index, row in enumerate(rows):
			take = min(qty, max(flt(row.get("pending_quantity")), 0))
			allocation[index] = take
			qty = flt(qty - take, 9)
	allocation[0] += qty
	return allocation


def _overlay_source_rows(source_rows, movement_rows, *, target_doctype, keep_unmatched=False):
	qty_field = "quantity" if target_doctype == "YRP Goods Received Note" else "qty"
	details = _movement_details(movement_rows, qty_field)
	rows = []
	rows_by_key = defaultdict(list)
	for source in source_rows or []:
		as_dict = getattr(source, "as_dict", None)
		row = frappe._dict(as_dict() if callable(as_dict) else dict(source))
		rows.append(row)
		rows_by_key[(row.get("item_variant"), _json_key(row.get("set_combination")))].append(row)

	quantities = {}
	matched_keys = set()
	for key, movement in list(details.items()):
		matching = rows_by_key.get(key)
		if not matching:
			continue
		details.pop(key)
		matched_keys.add(key)
		split = target_doctype == "YRP Delivery Challan"
		allocation = _allocate_movement_qty(matching, flt(movement.qty), split_by_pending=split)
		for row, qty in zip(matching, allocation, strict=True):
			quantities[id(row)] = (qty, movement)

	output = []
	matched_output = 0
	for row in rows:
		qty, movement = quantities.get(id(row), (0, None))
		if not qty:
			if not keep_unmatched:
				continue
			row_key = (row.get("item_variant"), _json_key(row.get("set_combination")))
			if row_key in matched_keys:
				continue
			row.qty = 0
			row.delivered_quantity = 0
			row.stock_qty = 0
			row.amount = 0
			if row.get("row_index") not in (None, ""):
				row.row_index = f"wo-{row.row_index}"
			output.append(row)
			continue
		# Work Order source rows may use a different row_index for every
		# size. Preserve the CPM's panel/colour grouping for the generated
		# transaction instead of inheriting those source display indexes.
		row.table_index = movement.table_index
		row.row_index = movement.row_index
		conversion = flt(row.get("conversion_factor")) or 1
		if target_doctype == "YRP Goods Received Note":
			row.quantity = qty
			row.received_quantity = qty
		else:
			row.qty = qty
			row.delivered_quantity = qty
		row.stock_qty = qty * conversion
		row.amount = flt(row.stock_qty) * flt(row.get("valuation_rate") or row.get("rate"))
		output.append(row)
		matched_output += 1
	if not matched_output:
		frappe.throw(_("The selected panels do not match any row in the selected Work Order."))
	if details:
		frappe.throw(_("Some selected panels do not match any row in the selected Work Order."))
	return output


def get_cpm_locked_quantities(cpm_name):
	"""Return {(item_variant, _json_key(set_combination)): qty} for every row filled by the CPM."""
	_cpm, _ipd, movement_rows = get_grouped_movement_rows(
		cpm_name, "YRP Delivery Challan", allow_linked=True
	)
	return {
		key: flt(detail.qty, 3)
		for key, detail in _movement_details(movement_rows, "qty").items()
	}


def mark_cpm_locked_cells(item_details, cpm_name):
	"""Annotate only the UI matrix cells filled from ``cpm_name`` with ``cpm_locked = 1``."""
	if not cpm_name or not item_details:
		return item_details
	if not frappe.db.exists("SD YRP Cut Panel Movement", cpm_name):
		return item_details
	locked_quantities = get_cpm_locked_quantities(cpm_name)
	locked_cells = set()
	for variant, combo_key in locked_quantities:
		if not variant or not frappe.db.exists("Item", variant):
			continue
		variant_doc = frappe.get_cached_doc("Item", variant)
		parent_name = variant_doc.variant_of or variant_doc.name
		attrs = tuple(
			sorted(
				(row.attribute, _attribute_value(row.attribute_value))
				for row in (variant_doc.get("attributes") or [])
				if row.attribute and row.attribute_value not in (None, "")
			)
		)
		locked_cells.add((parent_name, attrs, combo_key))

	for group in item_details:
		group_primary = group.get("primary_attribute") or ""
		for entry in group.get("items") or []:
			primary = group_primary or entry.get("primary_attribute") or ""
			combo_key = _json_key(entry.get("set_combination"))
			base_attrs = {
				k: v
				for k, v in (entry.get("attributes") or {}).items()
				if k and v not in (None, "")
			}
			for pv, cell in (entry.get("values") or {}).items():
				if not isinstance(cell, dict):
					continue
				cell_attrs = dict(base_attrs)
				if primary and pv != "default":
					cell_attrs[primary] = pv
				if (entry.get("name"), tuple(sorted(cell_attrs.items())), combo_key) in locked_cells:
					cell["cpm_locked"] = 1
	return item_details


def with_missing_work_order_deliverables(doc, rows=None):
	"""Include any non-CPM Work Order deliverables missing from a draft CPM DC at qty 0."""
	current = list(doc.get("items") or []) if rows is None else list(rows or [])
	if (
		cint(doc.get("docstatus")) != 0
		or not doc.get("cut_panel_movement")
		or not doc.get("work_order")
		or not frappe.db.exists("YRP Work Order", doc.work_order)
	):
		return current

	existing_refs = {row.get("ref_docname") for row in current if row.get("ref_docname")}
	existing_keys = {
		(row.get("item_variant"), _json_key(row.get("set_combination")), row.get("received_type") or "")
		for row in current
	}
	locked_keys = (
		set(get_cpm_locked_quantities(doc.cut_panel_movement))
		if frappe.db.exists("SD YRP Cut Panel Movement", doc.cut_panel_movement)
		else set()
	)
	wo_defaults = get_dc_work_order_defaults(
		doc.work_order,
		posting_date=doc.get("posting_date"),
		posting_time=doc.get("posting_time"),
	)
	for source in wo_defaults.get("items") or []:
		row = frappe._dict(source)
		if row.get("ref_docname") and row.get("ref_docname") in existing_refs:
			continue
		variant_combo = (row.get("item_variant"), _json_key(row.get("set_combination")))
		if variant_combo in locked_keys:
			continue
		if (*variant_combo, row.get("received_type") or "") in existing_keys:
			continue
		row.qty = 0
		row.delivered_quantity = 0
		row.stock_qty = 0
		row.amount = 0
		if row.get("row_index") not in (None, ""):
			row.row_index = f"wo-{row.row_index}"
		current.append(row)
	return current


def validate_cpm_delivery_challan_items(doc, method=None):
	"""Keep CPM-prepared DC rows equal to the CPM while accepting extra non-CPM deliverables."""
	del method
	cpm_name = doc.get("cut_panel_movement")
	if doc.doctype != "YRP Delivery Challan" or not cpm_name or cint(doc.get("docstatus")) == 2:
		return
	expected = get_cpm_locked_quantities(cpm_name)
	actual = defaultdict(float)
	for row in doc.get("items") or []:
		key = (row.get("item_variant"), _json_key(row.get("set_combination")))
		actual[key] += flt(row.get("delivered_quantity") or row.get("qty"), 3)
	mismatches = [
		_("{0}: Cut Panel Movement {1}, Delivery Challan {2}").format(
			key[0], flt(expected_qty, 3), flt(actual.get(key, 0), 3)
		)
		for key, expected_qty in sorted(expected.items())
		if flt(actual.get(key, 0), 3) != flt(expected_qty, 3)
	]
	if mismatches:
		frappe.throw(
			_(
				"Items prepared from Cut Panel Movement {0} cannot be changed or removed.<br>{1}"
			).format(cpm_name, "<br>".join(mismatches)),
			title=_("Cut Panel Movement quantity mismatch"),
		)


def _copy_existing_fields(target, source, target_doctype):
	field_map = {
		"supplier_name": "supplier_name",
		"delivery_location_name": "delivery_location_name",
	}
	if target_doctype == "YRP Delivery Challan":
		field_map.update(
			{
				"supplier_address": "supplier_address",
				"supplier_address_details": "supplier_address_details",
				"from_address": "delivery_address",
				"from_address_details": "delivery_address_details",
			}
		)
	else:
		field_map.update(
			{
				"supplier_address": "supplier_address",
				"supplier_address_display": "supplier_address_details",
				"delivery_address": "delivery_address",
				"delivery_address_display": "delivery_address_details",
			}
		)
	for target_field, source_field in field_map.items():
		if source.meta.get_field(source_field) and source.get(source_field) is not None:
			target[target_field] = source.get(source_field)


def build_delivery_challan_defaults(doc_name, work_order):
	_require_create_permission("YRP Delivery Challan")
	cpm, _ipd, movement_rows = get_grouped_movement_rows(doc_name, "YRP Delivery Challan")
	wo = frappe.get_doc("YRP Work Order", work_order)
	wo.check_permission("read")
	if wo.docstatus != 1 or wo.open_status == "Close" or wo.lot != cpm.lot:
		frappe.throw(_("Select an open, submitted Work Order for Lot {0}.").format(cpm.lot))
	defaults = get_dc_work_order_defaults(
		work_order, posting_date=cpm.posting_date, posting_time=cpm.posting_time
	)
	items = _overlay_source_rows(
		defaults.get("items"),
		movement_rows,
		target_doctype="YRP Delivery Challan",
		keep_unmatched=True,
	)
	defaults["items"] = items
	defaults["item_details"] = mark_cpm_locked_cells(
		group_items_for_ui(normalize_item_matrix_row_indexes(items), "YRP Delivery Challan"),
		cpm.name,
	)
	correction_items = []
	for source in defaults.get("correction_items") or []:
		row = frappe._dict(source)
		row.qty = 0
		row.delivered_quantity = 0
		row.stock_qty = 0
		row.amount = 0
		correction_items.append(row)
	defaults["correction_items"] = correction_items
	defaults["correction_item_details"] = group_correction_items_for_ui(
		correction_items, "YRP Delivery Challan"
	)
	defaults["cut_panel_movement"] = cpm.name
	if _movement_uses_collapsed(frappe.parse_json(cpm.cut_panel_movement_json)):
		defaults["allow_non_bundle"] = 1
	defaults["work_order"] = wo.name
	_copy_existing_fields(defaults, wo, "YRP Delivery Challan")
	# The CPM is the authoritative source of this physical dispatch.
	defaults["from_location"] = cpm.from_warehouse
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _get_warehouse_for_supplier

	defaults["from_warehouse"] = _get_warehouse_for_supplier(cpm.from_warehouse)
	from_address = get_location_address(cpm.from_warehouse, defaults.get("from_address"))
	if from_address != defaults.get("from_address"):
		defaults["from_address"] = from_address
		defaults["from_address_details"] = get_address_display(from_address) if from_address else ""
	return defaults


def get_location_address(location, preferred=None):
	"""Return ``preferred`` when it is linked to ``location``, else the location's default address."""
	if preferred and frappe.db.exists(
		"Dynamic Link",
		{"parenttype": "Address", "parent": preferred, "link_doctype": "Supplier", "link_name": location},
	):
		return preferred
	return get_default_address("Supplier", location)


def build_goods_received_note_defaults(doc_name, work_order, return_items=False, delivery_challan=None):
	_require_create_permission("YRP Goods Received Note")
	cpm, _ipd, movement_rows = get_grouped_movement_rows(
		doc_name, "YRP Goods Received Note", allow_linked=cint(return_items)
	)
	wo = frappe.get_doc("YRP Work Order", work_order)
	wo.check_permission("read")
	if wo.docstatus != 1 or wo.open_status == "Close" or wo.lot != cpm.lot:
		frappe.throw(_("Select an open, submitted Work Order for Lot {0}.").format(cpm.lot))

	if not cint(return_items) and wo.supplier != cpm.from_warehouse:
		frappe.throw(
			_("Work Order {0} is with {1}, but this Cut Panel Movement is from {2}.").format(
				wo.name, wo.supplier, cpm.from_warehouse
			)
		)

	if cint(return_items):
		source_rows = []
		for row in wo.get("deliverables") or []:
			values = row.as_dict()
			values["quantity"] = values.get("qty")
			values["ref_doctype"] = "YRP Work Order Deliverables"
			values["ref_docname"] = row.name
			source_rows.append(values)
		return _overlay_source_rows(source_rows, movement_rows, target_doctype="YRP Goods Received Note")

	delivery_challan_doc = None
	if delivery_challan:
		delivery_challan_doc = frappe.get_doc("YRP Delivery Challan", delivery_challan)
		delivery_challan_doc.check_permission("read")
		if delivery_challan_doc.docstatus != 1:
			frappe.throw(_("Delivery Challan {0} must be submitted.").format(delivery_challan))
		if delivery_challan_doc.work_order != wo.name:
			frappe.throw(
				_("Delivery Challan {0} does not belong to Work Order {1}.").format(delivery_challan, wo.name)
			)

	defaults = get_grn_work_order_defaults(work_order, delivery_challan)
	items = _overlay_source_rows(
		defaults.get("items"), movement_rows, target_doctype="YRP Goods Received Note"
	)
	defaults["items"] = items
	defaults["item_details"] = group_items_for_ui(items, "YRP Goods Received Note")
	defaults["cut_panel_movement"] = cpm.name
	if delivery_challan_doc:
		defaults["delivery_challan"] = delivery_challan_doc.name
	if _movement_uses_collapsed(frappe.parse_json(cpm.cut_panel_movement_json)):
		defaults["allow_non_bundle"] = 1
	defaults["against"] = "YRP Work Order"
	defaults["against_id"] = wo.name
	_copy_existing_fields(defaults, wo, "YRP Goods Received Note")
	return defaults


def set_completion_cut_panel_movement(stock_entry):
	"""Carry authoritative bundle context into an internal completion leg."""
	if stock_entry.purpose not in _COMPLETION_PURPOSES:
		return
	if stock_entry.purpose == "Receive at Warehouse":
		source_doctype, source_name = "YRP Stock Entry", stock_entry.get("outgoing_stock_entry")
	else:
		source_doctype, source_name = stock_entry.against, stock_entry.against_id
	if not source_doctype or not source_name:
		return
	source_meta = frappe.get_meta(source_doctype)
	if source_meta.get_field("cut_panel_movement"):
		stock_entry.cut_panel_movement = frappe.db.get_value(source_doctype, source_name, "cut_panel_movement")
	if stock_entry.meta.get_field("allow_non_bundle") and source_meta.get_field("allow_non_bundle"):
		# A completion is the second leg of the referenced transaction, so its
		# exact-vs-collapsed mode is never client-selectable.  Reapply this even
		# when the CPM link is already present to repair saved drafts created
		# before this inheritance was added and to reject client flag spoofing.
		stock_entry.allow_non_bundle = cint(frappe.db.get_value(source_doctype, source_name, "allow_non_bundle"))


def add_cancel_link_exemptions(doc):
	has_bundle_entries = frappe.db.exists(
		"SD YRP Cut Bundle Movement Ledger",
		{
			"voucher_type": doc.doctype,
			"voucher_no": doc.name,
			"is_cancelled": 0,
		},
	)
	if not doc.get("cut_panel_movement") and not doc.get("allow_non_bundle") and not has_bundle_entries:
		return
	exemptions = list(doc.get("ignore_linked_doctypes") or ())
	for doctype in ("SD YRP Cut Bundle Movement Ledger", "SD YRP Cut Panel Movement"):
		if doctype not in exemptions:
			exemptions.append(doctype)
	doc.ignore_linked_doctypes = tuple(exemptions)


def _bundle_tracking_disabled(lot):
	value = frappe.db.get_single_value("SD YRP MRP Settings", "cut_bundle_cancelled_lot") or ""
	return lot in {entry.strip() for entry in value.split(",") if entry.strip()}


def _is_implicit_collapsed_return(doc, lot):
	if doc.doctype != "YRP Goods Received Note" or not doc.get("is_return") or not lot:
		return False
	return has_cut_stage_items(doc.get("items") or [], lot)


def is_stitching_consumption_grn(doc, lot):
	"""Return True for a Stitching GRN whose consumed panels leave the job worker's bundles."""
	if (
		doc.doctype != "YRP Goods Received Note"
		or doc.get("against") != "YRP Work Order"
		or doc.get("is_return")
		or doc.get("additional_grn")
	):
		return False
	production_detail = attribute_db.get_value("SD YRP Lot", lot, "production_detail")
	stitching_process = frappe.db.get_value("YRP Item Production Detail", production_detail, "stiching_process")
	if not stitching_process or not doc.get("process_name"):
		return False
	if doc.process_name == stitching_process:
		return True
	return cint(frappe.db.get_value("YRP Process", doc.process_name, "is_group")) and bool(
		frappe.db.exists(
			"YRP Process Details",
			{"parent": doc.process_name, "parenttype": "YRP Process", "process_name": stitching_process},
		)
	)


def has_cut_stage_items(rows, lot):
	"""Return True when a row's variant is in the Lot IPD's stitching-in (cut panel) stage."""
	production_detail = attribute_db.get_value("SD YRP Lot", lot, "production_detail")
	if not production_detail:
		return False
	stage, dependent_attribute = attribute_db.get_value(
		"YRP Item Production Detail",
		production_detail,
		["stiching_in_stage", "dependent_attribute"],
	) or (None, None)
	if not stage or not dependent_attribute:
		return False
	for row in rows:
		variant = row.get("item_variant")
		if variant and frappe.db.exists(
			"Item Variant Attribute",
			{
				"parent": variant,
				"attribute": dependent_attribute,
				"attribute_value": stage,
			},
		):
			return True
	return False


def _skips_movement_requirement(doc):
	if doc.get("cut_panel_movement") or cint(doc.get("allow_non_bundle")):
		return True
	if doc.doctype != "YRP Goods Received Note":
		return False
	return bool(doc.get("cutting_laysheet") or doc.get("is_return") or doc.get("includes_packing"))


def validate_movement_required(doc, method=None):
	"""Block cut panels of a bundle-tracked Lot moving without a Cut Panel Movement, like production_api."""
	del method
	lot = doc.get("lot")
	if _skips_movement_requirement(doc) or not lot or _bundle_tracking_disabled(lot):
		return
	rows = [
		row
		for row in [*(doc.get("items") or []), *(doc.get("correction_items") or [])]
		if flt(row.get("delivered_quantity") or row.get("qty") or row.get("quantity")) > 0
	]
	if has_cut_stage_items(rows, lot):
		source = doc.get("from_location") if doc.doctype == "YRP Delivery Challan" else doc.get("supplier")
		if get_collapsed_panels(lot, source):
			frappe.throw(
				_(
					"Lot {0} cut panels at {1} are collapsed stock. Tick Allow Non Bundle to move them "
					"by quantity, or create this {2} from a Cut Panel Movement using collapsed quantity."
				).format(lot, source, _(doc.doctype.replace("YRP ", ""))),
				title=_("Collapsed stock"),
			)
		frappe.throw(
			_(
				"Lot {0} tracks cut bundles, so its cut panels must move through a Cut Panel Movement. "
				"Create this {1} from a Cut Panel Movement, or tick Allow Non Bundle."
			).format(lot, _(doc.doctype.replace("YRP ", ""))),
			title=_("Use Cut Panel Movement"),
		)


def get_panel_key(row, ipd_doc):
	"""Return (variant, collapsed set combination) for a cut-panel row, else None."""
	variant = row.get("item_variant")
	if not variant or not get_variant_attr_details(variant).get(ipd_doc.stiching_attribute):
		return None
	return variant, _collapsed_set_combination_key(row.get("set_combination"))


def get_panel_quantities(rows, ipd_doc, quantity_field):
	quantities = defaultdict(float)
	for row in rows:
		quantity = flt(row.get(quantity_field), 3)
		key = get_panel_key(row, ipd_doc) if quantity > 0 else None
		if key:
			quantities[key] += quantity
	return quantities


def validate_return_movement(doc, method=None):
	"""Require a return GRN built from a CPM to return every panel of that CPM in full."""
	del method
	cpm_name = doc.get("cut_panel_movement")
	if doc.doctype != "YRP Goods Received Note" or not cpm_name or not cint(doc.get("is_return")):
		return
	cpm, ipd_doc, movement_rows = get_grouped_movement_rows(cpm_name, doc.doctype, allow_linked=True)
	selected = get_panel_quantities(movement_rows, ipd_doc, "quantity")
	returned = get_panel_quantities(doc.get("items") or [], ipd_doc, "quantity")
	mismatches = [
		_("{0}: Cut Panel Movement {1}, return {2}").format(
			key[0], selected.get(key, 0), returned.get(key, 0)
		)
		for key in sorted(set(selected) | set(returned))
		if flt(selected.get(key), 3) != flt(returned.get(key), 3)
	]
	if mismatches:
		frappe.throw(
			_(
				"A return made from Cut Panel Movement {0} must return every panel and bundle in it, "
				"in full, and nothing else.<br>{1}"
			).format(cpm.name, "<br>".join(mismatches)),
			title=_("Return the whole Cut Panel Movement"),
		)


def get_collapsed_panels(lot, location):
	"""Return the cut panels of a Lot held as collapsed stock at a location."""
	from essdee_yrp.essdee_yrp.doctype.sd_yrp_cut_panel_movement.sd_yrp_cut_panel_movement import (
		_get_latest_available_bundle_rows,
	)

	if not lot or not location:
		return []
	rows = _get_latest_available_bundle_rows(
		{
			"is_cancelled": 0,
			"collapsed_bundle": 1,
			"transformed": 0,
			"supplier": _as_supplier(location),
			"lot": lot,
		}
	)
	names = [row.name for row in rows]
	if not names:
		return []
	details = attribute_db.get_all(
		"SD YRP Cut Bundle Movement Ledger",
		filters={"name": ["in", names]},
		fields=["item_variant", "panel", "colour", "size", "quantity_after_transaction"],
		order_by="panel asc, colour asc, size asc",
	)
	return [
		{
			"item_variant": row.item_variant,
			"panel": _attribute_value(row.panel),
			"colour": _attribute_value(row.colour),
			"size": _attribute_value(row.size),
			"quantity": flt(row.quantity_after_transaction),
		}
		for row in details
	]


def _as_supplier(location):
	if not location:
		return None
	if frappe.db.exists("Supplier", location):
		return location
	supplier = frappe.db.get_value("Warehouse", location, "supplier")
	if not supplier:
		frappe.throw(_("Warehouse {0} is not linked to a Supplier.").format(location))
	return supplier


def _movement_locations(doc):
	transit = frappe.db.get_single_value("YRP Stock Settings", "transit_warehouse")
	if doc.doctype == "YRP Delivery Challan":
		source = doc.from_location or doc.from_warehouse
		target = transit if doc.is_internal_unit else (doc.supplier or doc.to_warehouse)
	elif doc.doctype == "YRP Goods Received Note":
		source = doc.supplier or doc.from_warehouse
		target = transit if doc.is_internal_unit else (doc.delivery_location or doc.to_warehouse)
	elif doc.doctype == "YRP Stock Entry":
		if doc.purpose == "Send to Warehouse":
			source = doc.from_warehouse
			target = doc.to_warehouse if doc.skip_transit else transit
		elif doc.purpose in {"Receive at Warehouse", "DC Completion", "GRN Completion"}:
			source = transit
			target = doc.to_warehouse
		else:
			frappe.throw(_("Purpose {0} cannot move cut bundles.").format(doc.purpose))
	else:
		frappe.throw(_("{0} cannot move cut bundles.").format(doc.doctype))
	return _as_supplier(source), _as_supplier(target)


def _cancel_exact_bundle_entries(doc):
	rows = attribute_db.get_all(
		"SD YRP Cut Bundle Movement Ledger",
		filters={
			"voucher_type": doc.doctype,
			"voucher_no": doc.name,
			"is_cancelled": 0,
		},
		fields=["name", "cbm_key", "posting_datetime", "creation", "set_combination"],
	)
	for row in rows:
		future = None
		for candidate in attribute_db.get_all(
			"SD YRP Cut Bundle Movement Ledger",
			filters={
				"cbm_key": row.cbm_key,
				"is_cancelled": 0,
				"transformed": 0,
				"collapsed_bundle": 0,
				"is_collapsed": 0,
			},
			fields=["name", "posting_datetime", "creation", "set_combination", "voucher_type", "voucher_no"],
		):
			# A same-location voucher writes its own later + row for the same bundle.
			if (candidate.voucher_type, candidate.voucher_no) == (doc.doctype, doc.name):
				continue
			if (candidate.posting_datetime, candidate.creation, candidate.name) > (
				row.posting_datetime,
				row.creation,
				row.name,
			) and _collapsed_set_combination_key(candidate.set_combination) == _collapsed_set_combination_key(
				row.set_combination
			):
				future = candidate.name
				break
		if future:
			frappe.throw(_("Cancel the later cut-bundle movement {0} first.").format(future))
	for row in rows:
		attribute_db.set_value(
			"SD YRP Cut Bundle Movement Ledger",
			row.name,
			"is_cancelled",
			1,
			update_modified=False,
		)


def apply_transaction(doc, *, cancelled=False):
	"""Apply/reverse only the Essdee bundle trace for a base transaction."""
	cpm_name = doc.get("cut_panel_movement")
	allow_non_bundle = cint(doc.get("allow_non_bundle"))
	# Stock Entries participate in bundle tracking only when the movement was
	# explicitly linked or the caller opted into collapsed-bundle handling.
	# Finishing/dispatch Stock Entries can point at DocTypes that do not expose a
	# Lot field and must remain completely outside the cutting lifecycle.
	if doc.doctype == "YRP Stock Entry" and not cpm_name and not allow_non_bundle:
		return

	lot = doc.get("lot")
	if not lot and doc.doctype == "YRP Stock Entry" and doc.against and doc.against_id:
		against_meta = frappe.get_meta(doc.against)
		if against_meta.get_field("lot"):
			lot = frappe.db.get_value(doc.against, doc.against_id, "lot")
	if not lot and cpm_name:
		lot = frappe.db.get_value("SD YRP Cut Panel Movement", cpm_name, "lot")
	if not lot or _bundle_tracking_disabled(lot):
		return
	implicit_collapsed_return = _is_implicit_collapsed_return(doc, lot)
	# Stitched outputs are not cut panels: Allow Non Bundle must not skip consuming the panels.
	stitching_consumption = not cpm_name and is_stitching_consumption_grn(doc, lot)
	if not cpm_name and not allow_non_bundle and not implicit_collapsed_return and not stitching_consumption:
		return

	# Document hooks can be retried by the client or worker after an uncertain
	# response. Serialize every bundle side effect on the authoritative voucher
	# row, then treat the active ledger as the durable completion marker. This
	# check intentionally precedes the collapsed path as well as the exact path.
	locked_voucher = frappe.db.get_value(doc.doctype, doc.name, "name", for_update=True)
	# Direct in-memory callers used by report/compatibility code do not yet have
	# a database transaction root. Normal submit/cancel hooks always do.
	if locked_voucher:
		active_ledger = frappe.db.exists(
			"SD YRP Cut Bundle Movement Ledger",
			{"voucher_type": doc.doctype, "voucher_no": doc.name, "is_cancelled": 0},
		)
		if (not cancelled and active_ledger) or (cancelled and not active_ledger):
			return

	if not cpm_name:
		if stitching_consumption:
			from essdee_yrp.essdee_yrp.doctype.sd_yrp_cut_bundle_movement_ledger.sd_yrp_cut_bundle_movement_ledger import (
				update_collapsed_bundle,
			)

			update_collapsed_bundle(
				doc.doctype,
				doc.name,
				"on_cancel" if cancelled else "on_submit",
				consume_grn_deliverables=True,
			)
			return
		if allow_non_bundle or implicit_collapsed_return:
			from essdee_yrp.essdee_yrp.doctype.sd_yrp_cut_bundle_movement_ledger.sd_yrp_cut_bundle_movement_ledger import (
				update_collapsed_bundle,
			)

			update_collapsed_bundle(
				doc.doctype,
				doc.name,
				"on_cancel" if cancelled else "on_submit",
				non_stich_process=doc.doctype == "YRP Goods Received Note",
			)
		return

	cpm = frappe.get_doc("SD YRP Cut Panel Movement", cpm_name)
	if cpm.docstatus != 1:
		frappe.throw(_("Cut Panel Movement {0} must be submitted.").format(cpm.name))

	if cancelled:
		if allow_non_bundle:
			from essdee_yrp.essdee_yrp.doctype.sd_yrp_cut_bundle_movement_ledger.sd_yrp_cut_bundle_movement_ledger import (
				update_collapsed_bundle,
			)

			update_collapsed_bundle(doc.doctype, doc.name, "on_cancel")
		else:
			_cancel_exact_bundle_entries(doc)
		if cpm.against == doc.doctype and cpm.against_id == doc.name:
			cpm.db_set({"against": None, "against_id": None}, update_modified=False)
		return

	is_completion = doc.doctype == "YRP Stock Entry" and doc.purpose in _COMPLETION_PURPOSES
	if not is_completion:
		if cpm.against_id and (cpm.against != doc.doctype or cpm.against_id != doc.name):
			frappe.throw(get_already_moved_message(cpm.name, cpm.against, cpm.against_id))
		cpm.db_set({"against": doc.doctype, "against_id": doc.name}, update_modified=False)

	if allow_non_bundle:
		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cut_bundle_movement_ledger.sd_yrp_cut_bundle_movement_ledger import (
			update_collapsed_bundle,
		)

		update_collapsed_bundle(doc.doctype, doc.name, "on_submit")
		return

	from essdee_yrp.essdee_yrp.doctype.sd_yrp_cut_bundle_movement_ledger.sd_yrp_cut_bundle_movement_ledger import (
		get_cut_bundle_entry,
		make_cut_bundle_ledger,
	)

	source, target = _movement_locations(doc)
	for location, multiplier in ((source, -1), (target, 1)):
		entries, collapsed = get_cut_bundle_entry(cpm, doc, location, multiplier)
		make_cut_bundle_ledger(entries, collapsed)


def before_cancel(doc, method=None):
	del method
	add_cancel_link_exemptions(doc)


def on_submit(doc, method=None):
	del method
	apply_transaction(doc, cancelled=False)


def on_cancel(doc, method=None):
	del method
	apply_transaction(doc, cancelled=True)

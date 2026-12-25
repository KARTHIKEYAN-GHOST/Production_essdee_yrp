import json
import re
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import frappe
from frappe.model.naming import make_autoname
from frappe.tests.utils import FrappeTestCase
from frappe.utils import cint, flt, now_datetime, nowtime
from yrp import attribute_links as attribute_db
from yrp.attribute_read_context import attribute_read_scope

from essdee_yrp import hooks, setup
from essdee_yrp.cutting import web_capabilities as cutting_web_capabilities
from essdee_yrp.cutting.reports import build_daily_production_report
from essdee_yrp.essdee_yrp.doctype.sd_yrp_work_entry.sd_yrp_work_entry import (
	get_lot_set_parts_map,
	get_uom_factor,
)
from essdee_yrp.finishing import web_workspace as finishing_web_workspace
from essdee_yrp.hr import payroll, web_workspace, work_entry
from essdee_yrp.www import web as web_www

TEST_ITEM_CODE = "_TEST-WE-ITEM-001"
TEST_ITEM_CODE_2 = "_TEST-WE-ITEM-002"
TEST_LOT_1 = "_TEST-WE-LOT-001"
TEST_LOT_2 = "_TEST-WE-LOT-002"
TEST_EMP_1 = "EMP-WE-TEST-001"
TEST_EMP_2 = "EMP-WE-TEST-002"
TEST_HR_USER = "we.hr.user@example.com"
TEST_HR_MANAGER = "we.hr.mgr@example.com"
TEST_FACTORY_MGR = "we.factory.mgr@example.com"
TEST_SYS_MGR = "we.sys.mgr@example.com"
TEST_FINISHING_USER = "we.finishing@example.com"
TEST_CUTTING_USER = "we.cutting@example.com"
TEST_SALES_USER = "we.sales@example.com"


def _ensure_test_user(email: str, first_name: str) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": first_name,
				"enabled": 1,
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
	return email


def _ensure_test_item(item_code: str) -> str:
	if not frappe.db.exists("Item", item_code):
		item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
		uom = frappe.db.exists("UOM", "Nos") or frappe.db.get_value("UOM", {}, "name") or "Nos"
		hsn = (
			frappe.db.get_value("GST HSN Code", {}, "name")
			if frappe.db.exists("DocType", "GST HSN Code")
			else None
		) or "61091000"
		doc_values = {
			"doctype": "Item",
			"item_code": item_code,
			"item_name": item_code,
			"item_group": item_group,
			"stock_uom": uom,
			"is_stock_item": 0,
		}
		if frappe.get_meta("Item").has_field("gst_hsn_code"):
			doc_values["gst_hsn_code"] = hsn
		frappe.get_doc(doc_values).insert(ignore_permissions=True)
	return item_code


def _ensure_test_lot(lot_name: str, item_code: str, production_detail: str = "") -> str:
	if not frappe.db.exists("SD YRP Lot", lot_name):
		doc = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": lot_name,
				"item": item_code,
				"production_detail": production_detail,
				"status": "Open",
			}
		)
		doc.name = lot_name
		doc.flags.ignore_validate = True
		doc.db_insert()
	elif production_detail:
		frappe.db.set_value("SD YRP Lot", lot_name, "production_detail", production_detail)
	return lot_name


def _ensure_test_employee(
	emp_id: str,
	emp_name: str,
	designation: str = "",
	employment_type: str = "",
	status: str = "Active",
) -> str:
	if not frappe.db.exists("DocType", "Employee"):
		return emp_id
	has_emp_type = frappe.get_meta("Employee").has_field("employment_type")
	if not frappe.db.exists("Employee", emp_id):
		values = {
			"doctype": "Employee",
			"employee": emp_id,
			"first_name": emp_name,
			"employee_name": emp_name,
			"designation": designation,
			"status": status,
		}
		if employment_type and has_emp_type:
			values["employment_type"] = employment_type
		doc = frappe.get_doc(values)
		doc.name = emp_id
		doc.owner = "Administrator"
		doc.modified_by = "Administrator"
		doc.creation = now_datetime()
		doc.modified = now_datetime()
		doc.db_insert()
	else:
		updates = {"status": status}
		if employment_type and has_emp_type:
			updates["employment_type"] = employment_type
		frappe.db.set_value("Employee", emp_id, updates)
	return emp_id


def _create_test_set_ipd(ipd_name: str, item_code: str, attr_name: str, parts: list[str]) -> tuple[str, list[str]]:
	resolved_parts: list[str] = []
	if not frappe.db.exists("Item Attribute", attr_name):
		frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": attr_name,
				"item_attribute_values": [
					{"attribute_value": val, "abbr": f"WET{idx}"}
					for idx, val in enumerate(parts, start=1)
				],
			}
		).insert(ignore_permissions=True)
		resolved_parts = list(parts)
	else:
		attr_doc = frappe.get_doc("Item Attribute", attr_name)
		existing_by_lower = {
			(row.attribute_value or "").strip().lower(): row.attribute_value
			for row in (attr_doc.item_attribute_values or [])
			if (row.attribute_value or "").strip()
		}
		used_abbrs = {
			(row.abbr or "").strip().lower()
			for row in (attr_doc.item_attribute_values or [])
			if (row.abbr or "").strip()
		}
		added = False
		for idx, val in enumerate(parts, start=1):
			low = val.strip().lower()
			if low in existing_by_lower:
				resolved_parts.append(existing_by_lower[low])
			else:
				candidate_abbr = f"WET{idx}"
				suffix = idx
				while candidate_abbr.lower() in used_abbrs:
					suffix += 1
					candidate_abbr = f"WET{suffix}"
				used_abbrs.add(candidate_abbr.lower())
				attr_doc.append(
					"item_attribute_values",
					{"attribute_value": val, "abbr": candidate_abbr},
				)
				resolved_parts.append(val)
				added = True
		if added:
			attr_doc.save(ignore_permissions=True)

	from yrp.attribute_values import ensure_value_master

	for val in resolved_parts:
		ensure_value_master(attr_name, val)

	mapping = frappe.get_doc(
		{
			"doctype": "YRP Item Item Attribute Mapping",
			"attribute_name": attr_name,
			"values": [{"attribute_value": val} for val in resolved_parts],
		}
	).insert(ignore_permissions=True)

	if not frappe.db.exists("YRP Item Production Detail", ipd_name):
		ipd = frappe.get_doc(
			{
				"doctype": "YRP Item Production Detail",
				"item": item_code,
				"is_set_item": 1,
				"set_item_attribute": attr_name,
			}
		)
		ipd.name = ipd_name
		ipd.owner = "Administrator"
		ipd.modified_by = "Administrator"
		ipd.creation = now_datetime()
		ipd.modified = now_datetime()
		ipd.db_insert()

		attr_row = frappe.get_doc(
			{
				"doctype": "YRP IPD Item Attribute",
				"parent": ipd_name,
				"parenttype": "YRP Item Production Detail",
				"parentfield": "item_attributes",
				"idx": 1,
				"attribute": attr_name,
				"mapping": mapping.name,
			}
		)
		attr_row.name = make_autoname("hash")
		attr_row.owner = "Administrator"
		attr_row.modified_by = "Administrator"
		attr_row.creation = now_datetime()
		attr_row.modified = now_datetime()
		attr_row.db_insert()
	return ipd_name, resolved_parts


def _ensure_test_process(process_name: str) -> str:
	if not frappe.db.exists("YRP Process", process_name):
		frappe.get_doc({"doctype": "YRP Process", "process_name": process_name}).insert(ignore_permissions=True)
	return process_name


def _create_test_work_order(
	lot: str,
	item: str,
	process_name: str = "Ironing and Packing",
	open_status: str = "Open",
	includes_packing: int = 1,
	docstatus: int = 1,
) -> str:
	_ensure_test_process(process_name)
	wo_name = make_autoname("WO-.#####")
	wo = frappe.get_doc(
		{
			"doctype": "YRP Work Order",
			"naming_series": "WO-",
			"wo_date": "2031-08-01",
			"planned_start_date": "2031-08-01",
			"planned_end_date": "2031-08-10",
			"expected_delivery_date": "2031-08-10",
			"supplier": "Test Supplier",
			"supplier_address": "Test Addr",
			"delivery_address": "Test Addr",
			"process_name": process_name,
			"item": item,
			"lot": lot,
			"open_status": open_status,
			"includes_packing": includes_packing,
			"status": "Submitted" if docstatus == 1 else "Draft",
			"docstatus": docstatus,
		}
	)
	wo.name = wo_name
	wo.owner = "Administrator"
	wo.modified_by = "Administrator"
	wo.creation = now_datetime()
	wo.modified = now_datetime()
	wo.db_insert()
	return wo_name


def _create_submitted_test_grn(lot: str, item: str, process_name: str, qty: float) -> str:
	_ensure_test_process(process_name)
	grn_name = make_autoname("YRP-GRN-.YYYY.-.#####")
	grn = frappe.get_doc(
		{
			"doctype": "YRP Goods Received Note",
			"naming_series": "YRP-GRN-.YYYY.-",
			"against": "YRP Work Order",
			"against_id": "TEST-WO-001",
			"posting_date": "2031-08-01",
			"posting_time": nowtime(),
			"delivery_date": "2031-08-01",
			"process_name": process_name,
			"item": item,
			"lot": lot,
			"supplier": "Test Supplier",
			"to_warehouse": "Test WH",
			"supplier_address": "Test Addr",
			"delivery_address": "Test Addr",
			"total_received_quantity": qty,
			"docstatus": 1,
		}
	)
	grn.name = grn_name
	grn.owner = "Administrator"
	grn.modified_by = "Administrator"
	grn.creation = now_datetime()
	grn.modified = now_datetime()
	grn.db_insert()
	return grn_name


def _clear_attribute_caches() -> None:
	attribute_db.clear_cache()
	for key in ("attribute_link_values", "attribute_link_names"):
		if hasattr(frappe.local, key):
			delattr(frappe.local, key)


def _ensure_test_attribute_values(attr_name: str, values: list[str]) -> list[str]:
	resolved: list[str] = []
	if not frappe.db.exists("Item Attribute", attr_name):
		frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": attr_name,
				"item_attribute_values": [
					{"attribute_value": val, "abbr": f"WEC{idx}"}
					for idx, val in enumerate(values, start=1)
				],
			}
		).insert(ignore_permissions=True)
		resolved = list(values)
	else:
		attr_doc = frappe.get_doc("Item Attribute", attr_name)
		if cint(attr_doc.numeric_values) == 1:
			start = flt(attr_doc.from_range)
			inc = flt(attr_doc.increment) or 1.0
			for idx in range(len(values)):
				v = start + idx * inc
				resolved.append(str(int(v)) if float(v).is_integer() else str(v))
		else:
			existing_by_lower = {
				(row.attribute_value or "").strip().lower(): row.attribute_value
				for row in (attr_doc.item_attribute_values or [])
				if (row.attribute_value or "").strip()
			}
			used_abbrs = {
				(row.abbr or "").strip().lower()
				for row in (attr_doc.item_attribute_values or [])
				if (row.abbr or "").strip()
			}
			added = False
			for idx, val in enumerate(values, start=1):
				low = val.strip().lower()
				if low in existing_by_lower:
					resolved.append(existing_by_lower[low])
				else:
					candidate_abbr = f"WEC{idx}"
					suffix = idx
					while candidate_abbr.lower() in used_abbrs:
						suffix += 1
						candidate_abbr = f"WEC{suffix}"
					used_abbrs.add(candidate_abbr.lower())
					attr_doc.append(
						"item_attribute_values",
						{"attribute_value": val, "abbr": candidate_abbr},
					)
					resolved.append(val)
					added = True
			if added:
				attr_doc.save(ignore_permissions=True)

	frappe.clear_document_cache("Item Attribute", attr_name)
	from yrp.attribute_values import ensure_value_master

	for val in resolved:
		ensure_value_master(attr_name, val)
	return resolved


def _create_test_attr_mapping(attr_name: str, values: list[str]) -> str:
	mapping = frappe.get_doc(
		{
			"doctype": "YRP Item Item Attribute Mapping",
			"attribute_name": attr_name,
			"values": [{"attribute_value": val} for val in values],
		}
	).insert(ignore_permissions=True)
	frappe.clear_document_cache("YRP Item Item Attribute Mapping", mapping.name)
	return mapping.name


def _ensure_test_cutting_plan(
	lot: str,
	item: str,
	panels_tuple: tuple[str, ...],
	cutting_location: str,
) -> tuple[str, str, str, list[str]]:
	_ensure_test_item(item)
	if lot:
		_ensure_test_lot(lot, item)

	colour_attr = (
		frappe.db.get_single_value("SD YRP IPD Settings", "default_packing_attribute")
		if frappe.db.exists("DocType", "SD YRP IPD Settings")
		else None
	) or "Colour"
	size_attr = "Size"
	panel_attr = "Panel"

	colour_val = _ensure_test_attribute_values(colour_attr, ["Red"])[0]
	size_val = _ensure_test_attribute_values(size_attr, ["M"])[0]
	resolved_panels = _ensure_test_attribute_values(panel_attr, list(panels_tuple))

	tmpl_code = f"{item}-TWE-TMPL"[:130]
	var_code = f"{item}-TWE-VAR"[:130]
	item_meta = frappe.get_meta("Item")
	iva_meta = frappe.get_meta("Item Variant Attribute")
	item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
	uom = frappe.db.exists("UOM", "Nos") or frappe.db.get_value("UOM", {}, "name") or "Nos"
	hsn = (
		frappe.db.get_value("GST HSN Code", {}, "name")
		if frappe.db.exists("DocType", "GST HSN Code")
		else None
	) or "61091000"

	if not frappe.db.exists("Item", tmpl_code):
		c_map = _create_test_attr_mapping(colour_attr, [colour_val])
		s_map = _create_test_attr_mapping(size_attr, [size_val])
		tmpl_vals = {
			"doctype": "Item",
			"item_code": tmpl_code,
			"item_name": tmpl_code,
			"item_group": item_group,
			"stock_uom": uom,
			"is_stock_item": 0,
			"has_variants": 1,
			"variant_based_on": "Item Attribute",
		}
		if item_meta.has_field("primary_attribute"):
			tmpl_vals["primary_attribute"] = size_attr
		if item_meta.has_field("gst_hsn_code"):
			tmpl_vals["gst_hsn_code"] = hsn
		tmpl_doc = frappe.get_doc(tmpl_vals)
		tmpl_doc.name = tmpl_code
		tmpl_doc.owner = "Administrator"
		tmpl_doc.modified_by = "Administrator"
		tmpl_doc.creation = now_datetime()
		tmpl_doc.modified = now_datetime()
		tmpl_doc.db_insert()

		for idx, (a_name, m_name) in enumerate(((colour_attr, c_map), (size_attr, s_map)), start=1):
			iva_vals = {
				"doctype": "Item Variant Attribute",
				"parent": tmpl_code,
				"parenttype": "Item",
				"parentfield": "attributes",
				"idx": idx,
				"attribute": a_name,
			}
			if iva_meta.has_field("mapping"):
				iva_vals["mapping"] = m_name
			iva_doc = frappe.get_doc(iva_vals)
			iva_doc.name = make_autoname("hash")
			iva_doc.owner = "Administrator"
			iva_doc.modified_by = "Administrator"
			iva_doc.creation = now_datetime()
			iva_doc.modified = now_datetime()
			iva_doc.db_insert()
		frappe.clear_document_cache("Item", tmpl_code)

	if not frappe.db.exists("Item", var_code):
		var_vals = {
			"doctype": "Item",
			"item_code": var_code,
			"item_name": var_code,
			"item_group": item_group,
			"stock_uom": uom,
			"is_stock_item": 0,
			"has_variants": 0,
			"variant_of": tmpl_code,
			"variant_based_on": "Item Attribute",
		}
		if item_meta.has_field("gst_hsn_code"):
			var_vals["gst_hsn_code"] = hsn
		var_doc = frappe.get_doc(var_vals)
		var_doc.name = var_code
		var_doc.owner = "Administrator"
		var_doc.modified_by = "Administrator"
		var_doc.creation = now_datetime()
		var_doc.modified = now_datetime()
		var_doc.db_insert()

		for idx, (a_name, a_val) in enumerate(((colour_attr, colour_val), (size_attr, size_val)), start=1):
			iva_doc = frappe.get_doc(
				{
					"doctype": "Item Variant Attribute",
					"parent": var_code,
					"parenttype": "Item",
					"parentfield": "attributes",
					"idx": idx,
					"attribute": a_name,
					"attribute_value": a_val,
				}
			)
			iva_doc.name = make_autoname("hash")
			iva_doc.owner = "Administrator"
			iva_doc.modified_by = "Administrator"
			iva_doc.creation = now_datetime()
			iva_doc.modified = now_datetime()
			iva_doc.db_insert()
		frappe.clear_document_cache("Item", var_code)

	panel_slug = "-".join(re.sub(r"[^A-Za-z0-9]+", "", p) for p in resolved_panels)[:40] or "P"
	ipd_name = f"_TWE-CIPD-{item}-{panel_slug}"[:130]
	if not frappe.db.exists("YRP Item Production Detail", ipd_name):
		ipd_c_map = _create_test_attr_mapping(colour_attr, [colour_val])
		ipd_s_map = _create_test_attr_mapping(size_attr, [size_val])
		ipd_meta = frappe.get_meta("YRP Item Production Detail")
		ipd_vals = {
			"doctype": "YRP Item Production Detail",
			"item": item,
			"is_set_item": 0,
			"primary_item_attribute": size_attr,
			"packing_attribute": colour_attr,
			"stiching_attribute": panel_attr,
			"stiching_major_attribute_value": resolved_panels[0],
		}
		if ipd_meta.has_field("primary_attribute"):
			ipd_vals["primary_attribute"] = size_attr
		ipd_doc = frappe.get_doc(ipd_vals)
		ipd_doc.name = ipd_name
		ipd_doc.owner = "Administrator"
		ipd_doc.modified_by = "Administrator"
		ipd_doc.creation = now_datetime()
		ipd_doc.modified = now_datetime()
		ipd_doc.db_insert()

		for idx, (a_name, m_name) in enumerate(((colour_attr, ipd_c_map), (size_attr, ipd_s_map)), start=1):
			attr_row = frappe.get_doc(
				{
					"doctype": "YRP IPD Item Attribute",
					"parent": ipd_name,
					"parenttype": "YRP Item Production Detail",
					"parentfield": "item_attributes",
					"idx": idx,
					"attribute": a_name,
					"mapping": m_name,
				}
			)
			attr_row.name = make_autoname("hash")
			attr_row.owner = "Administrator"
			attr_row.modified_by = "Administrator"
			attr_row.creation = now_datetime()
			attr_row.modified = now_datetime()
			attr_row.db_insert()

		for idx, p_val in enumerate(resolved_panels, start=1):
			stich_row = frappe.get_doc(
				{
					"doctype": "SD YRP Stiching Item Detail",
					"parent": ipd_name,
					"parenttype": "YRP Item Production Detail",
					"parentfield": "stiching_item_details",
					"idx": idx,
					"stiching_attribute_value": p_val,
					"quantity": 1,
					"category": "Main Panel",
					"is_default": 1 if idx == 1 else 0,
				}
			)
			stich_row.name = make_autoname("hash")
			stich_row.owner = "Administrator"
			stich_row.modified_by = "Administrator"
			stich_row.creation = now_datetime()
			stich_row.modified = now_datetime()
			stich_row.db_insert()

		frappe.clear_document_cache("YRP Item Production Detail", ipd_name)

	if lot and frappe.db.exists("SD YRP Lot", lot) and not frappe.db.get_value("SD YRP Lot", lot, "production_detail"):
		frappe.db.set_value("SD YRP Lot", lot, "production_detail", ipd_name, update_modified=False)

	cp_name = frappe.db.get_value(
		"SD YRP Cutting Plan",
		{
			"lot": lot,
			"item": item,
			"production_detail": ipd_name,
			"cutting_location": cutting_location,
			"docstatus": 1,
		},
		"name",
	)
	if not cp_name:
		cp_name = f"CP-TWE-{make_autoname('hash')}"
		cp_doc = frappe.get_doc(
			{
				"doctype": "SD YRP Cutting Plan",
				"naming_series": "CP-.YY..MM.-.{#####}.",
				"lot": lot,
				"item": item,
				"production_detail": ipd_name,
				"ipd_cutting_attribute": panel_attr,
				"cutting_location": cutting_location,
				"version": "V3",
				"cp_status": "Cutting In Progress",
				"maximum_no_of_plys": 100,
				"docstatus": 1,
			}
		)
		cp_doc.name = cp_name
		cp_doc.owner = "Administrator"
		cp_doc.modified_by = "Administrator"
		cp_doc.creation = now_datetime()
		cp_doc.modified = now_datetime()
		cp_doc.db_insert()

		cp_item_row = frappe.get_doc(
			{
				"doctype": "SD YRP Lot Order Detail",
				"parent": cp_name,
				"parenttype": "SD YRP Cutting Plan",
				"parentfield": "items",
				"idx": 1,
				"docstatus": 1,
				"item_variant": var_code,
				"quantity": 1000,
				"cut_qty": 0,
				"stich_qty": 0,
				"pack_qty": 0,
				"row_index": 0,
				"table_index": 0,
				"set_combination": json.dumps({"major_colour": colour_val}),
			}
		)
		cp_item_row.name = make_autoname("hash")
		cp_item_row.owner = "Administrator"
		cp_item_row.modified_by = "Administrator"
		cp_item_row.creation = now_datetime()
		cp_item_row.modified = now_datetime()
		cp_item_row.db_insert()
		frappe.clear_document_cache("SD YRP Cutting Plan", cp_name)

	return cp_name, colour_val, size_val, resolved_panels


def _create_test_laysheet(
	date_str: str,
	cutter: str,
	lot: str,
	item: str,
	qty: int,
	piece_rate: int = 1,
	panels: tuple[str, ...] | list[str] = ("Front",),
	posting_date: str | None = None,
	cutting_location: str = "Manual Cutting",
	status: str = "Label Printed",
) -> str:
	_clear_attribute_caches()
	if not frappe.db.exists("SD YRP Cutter", cutter):
		frappe.get_doc(
			{"doctype": "SD YRP Cutter", "cutter": cutter, "piece_rate": piece_rate}
		).insert(ignore_permissions=True)

	panels_tuple = tuple(str(p).strip() for p in (panels or ("Front",)) if str(p).strip()) or ("Front",)
	cp_name, colour_val, size_val, resolved_panels = _ensure_test_cutting_plan(
		lot=lot,
		item=item,
		panels_tuple=panels_tuple,
		cutting_location=cutting_location,
	)

	eff_posting_date = str(posting_date or date_str).strip()
	total_pieces = int(qty) * len(resolved_panels)
	ls_name = f"CLS-TWE-{make_autoname('hash')}"
	ls = frappe.get_doc(
		{
			"doctype": "SD YRP Cutting LaySheet",
			"naming_series": "CLS-.YY..MM.-.{#####}.",
			"cutting_plan": cp_name,
			"is_manual_entry": 1,
			"cutting_spreader": "Test Spreader",
			"cutting_marker": "Test Marker",
			"cutter": cutter,
			"lot": lot,
			"item": item,
			"lay_no": 1,
			"status": status,
			"selected_type": "Machine" if cutting_location == "Machine Cutting" else "Manual",
			"posting_date": eff_posting_date,
			"posting_time": nowtime(),
			"bundle_generated_date": date_str,
			"total_no_of_pieces": total_pieces,
			"docstatus": 0,
		}
	)
	ls.name = ls_name
	ls.owner = "Administrator"
	ls.modified_by = "Administrator"
	ls.creation = now_datetime()
	ls.modified = now_datetime()
	ls.db_insert()

	for b_idx, panel_name in enumerate(resolved_panels, start=1):
		bundle = frappe.get_doc(
			{
				"doctype": "SD YRP Cutting LaySheet Bundle",
				"parent": ls_name,
				"parenttype": "SD YRP Cutting LaySheet",
				"parentfield": "cutting_laysheet_bundles",
				"idx": b_idx,
				"size": size_val,
				"colour": colour_val,
				"shade": "A",
				"bundle_no": b_idx,
				"part": panel_name,
				"quantity": int(qty),
				"set_combination": json.dumps({"major_colour": colour_val}),
				"is_moved": 0,
			}
		)
		bundle.name = make_autoname("hash")
		bundle.owner = "Administrator"
		bundle.modified_by = "Administrator"
		bundle.creation = now_datetime()
		bundle.modified = now_datetime()
		bundle.db_insert()

	frappe.clear_document_cache("SD YRP Cutting LaySheet", ls_name)
	_clear_attribute_caches()
	return ls_name


def _create_rate(
	item: str,
	operation: str,
	rate: float,
	status: str = "Approved",
	reason: str = "",
	uom: str = "Pcs",
) -> str:
	doc = frappe.get_doc(
		{
			"doctype": "SD YRP Work Entry Item Rate",
			"item": item,
			"operation": operation,
			"uom": uom,
			"rate": rate,
			"status": status,
			"rejection_reason": reason,
		}
	).insert(ignore_permissions=True)
	return doc.name


class WorkEntryRoleMixin:
	def as_roles(self, roles, user="hr.test@example.com"):
		def _mock_get_roles(u=None):
			eff_user = u or getattr(work_entry.frappe.session, "user", user)
			if eff_user == "Administrator":
				return ["System Manager", "All"]
			return list(roles)

		return (
			patch.object(work_entry.frappe, "get_roles", side_effect=_mock_get_roles),
			patch.object(work_entry.frappe, "session", frappe._dict(user=user, data=frappe._dict())),
		)

	def tearDown(self):
		frappe.db.rollback()
		_clear_attribute_caches()
		super().tearDown()

	def with_roles(self, roles, user="hr.test@example.com"):
		stack = ExitStack()
		for p in self.as_roles(roles, user=user):
			stack.enter_context(p)
		return stack


class TestWorkEntryDocTypes(FrappeTestCase):
	def setUp(self):
		super().setUp()
		setup.ensure_work_entry_operations()
		self.item = _ensure_test_item(TEST_ITEM_CODE)
		self.item2 = _ensure_test_item(TEST_ITEM_CODE_2)
		self.lot1 = _ensure_test_lot(TEST_LOT_1, self.item)
		self.lot2 = _ensure_test_lot(TEST_LOT_2, self.item2)

	def tearDown(self):
		frappe.db.rollback()
		_clear_attribute_caches()
		super().tearDown()

	def test_default_operations_seeded_idempotently(self):
		expected = {
			"Cutting": "Cutting",
			"Sewing": "Manual",
			"Packing": "Manual",
			"Box Folding": "Manual",
			"Ironing": "Manual",
		}
		for name, mode in expected.items():
			row = frappe.db.get_value(
				"SD YRP Work Entry Operation", name, ["entry_mode", "default_uom"], as_dict=True
			)
			self.assertIsNotNone(row, f"Missing operation {name}")
			self.assertEqual(row.entry_mode, mode)
			self.assertEqual(row.default_uom, "Pcs")
		setup.ensure_work_entry_operations()
		self.assertGreaterEqual(frappe.db.count("SD YRP Work Entry Operation"), 5)

	def test_web_catalog_parity(self):
		new_doctypes = [
			"SD YRP Work Entry",
			"SD YRP Work Entry Item Rate",
			"SD YRP Work Entry Operation",
		]
		self.assertEqual(list(web_www.WEB_DOCTYPES), list(hooks.yrp_web_doctype_catalog))
		self.assertEqual(list(web_www.WEB_DOCTYPES[-3:]), new_doctypes)

	def test_item_rate_defaults_and_validations(self):
		doc = frappe.get_doc(
			{
				"doctype": "SD YRP Work Entry Item Rate",
				"item": self.item,
				"operation": "Sewing",
				"uom": "",
				"rate": 12.5,
				"status": "Pending",
			}
		).insert(ignore_permissions=True)
		self.assertEqual(doc.uom, "Pcs")
		self.assertEqual(doc.requested_by, frappe.session.user)
		self.assertIsNotNone(doc.requested_on)
		self.assertTrue(doc.name.startswith("WE-RATE-"))

		doc.rate = 0
		doc.status = "Approved"
		with self.assertRaisesRegex(frappe.ValidationError, "Rate must be greater than 0 to approve"):
			doc.save(ignore_permissions=True)

		doc.reload()
		doc.status = "Rejected"
		doc.rejection_reason = "   "
		with self.assertRaisesRegex(frappe.ValidationError, "Rejection reason is required"):
			doc.save(ignore_permissions=True)

	def test_item_rate_single_active_rule_and_expired_immutability(self):
		r1 = frappe.get_doc(
			{
				"doctype": "SD YRP Work Entry Item Rate",
				"item": self.item,
				"operation": "Sewing",
				"rate": 10,
				"status": "Pending",
			}
		).insert(ignore_permissions=True)

		with self.assertRaisesRegex(frappe.ValidationError, "An active or pending rate"):
			frappe.get_doc(
				{
					"doctype": "SD YRP Work Entry Item Rate",
					"item": self.item,
					"operation": "Sewing",
					"rate": 11,
					"status": "Pending",
				}
			).insert(ignore_permissions=True)

		r_other_op = frappe.get_doc(
			{
				"doctype": "SD YRP Work Entry Item Rate",
				"item": self.item,
				"operation": "Packing",
				"rate": 5,
				"status": "Approved",
			}
		).insert(ignore_permissions=True)
		self.assertEqual(r_other_op.status, "Approved")

		r1.status = "Approved"
		r1.save(ignore_permissions=True)

		# Approved rate cannot be edited or moved back to Pending/Rejected — only Expired is allowed
		r1.reload()
		r1.status = "Pending"
		with self.assertRaisesRegex(frappe.ValidationError, "Approved rate cannot be edited or have its status changed"):
			r1.save(ignore_permissions=True)

		r1.reload()
		r1.rate = 99
		with self.assertRaisesRegex(frappe.ValidationError, "Approved rate cannot be edited or have its status changed"):
			r1.save(ignore_permissions=True)

		r1.reload()
		r1.status = "Expired"
		r1.save(ignore_permissions=True)

		r1.reload()
		r1.note = "try edit"
		with self.assertRaisesRegex(frappe.ValidationError, "Expired rate cannot be edited"):
			r1.save(ignore_permissions=True)

		r2 = frappe.get_doc(
			{
				"doctype": "SD YRP Work Entry Item Rate",
				"item": self.item,
				"operation": "Sewing",
				"rate": 14,
				"status": "Approved",
			}
		).insert(ignore_permissions=True)
		self.assertEqual(r2.status, "Approved")

	def test_work_entry_calculations_and_cutting_advance_zero(self):
		# Manual Draft requires employee
		with self.assertRaisesRegex(frappe.ValidationError, "Employee is required for Manual Work Entries"):
			frappe.get_doc(
				{
					"doctype": "SD YRP Work Entry",
					"entry_type": "Manual",
					"date": "2031-08-01",
					"details": [{"item": self.item, "operation": "Sewing", "qty": 10, "rate": 15}],
				}
			).insert(ignore_permissions=True)

		manual = frappe.get_doc(
			{
				"doctype": "SD YRP Work Entry",
				"entry_type": "Manual",
				"date": "2031-08-01",
				"unit": "Unit - 2",
				"employee": TEST_EMP_1,
				"employee_name": "Arun",
				"employee_designation": "IRONER",
				"advance": 50,
				"details": [
					{
						"item": self.item,
						"operation": "Sewing",
						"qty": 10,
						"excess_qty": 2,
						"rate": 15,
					},
					{
						"item": self.item2,
						"operation": "Packing",
						"uom": "",
						"qty": 5,
						"excess_qty": 0,
						"rate": 10,
					},
				],
			}
		).insert(ignore_permissions=True)
		self.assertTrue(manual.name.startswith("WE-"))
		self.assertEqual(manual.status, "Draft")
		self.assertEqual(manual.details[0].excess_qty, 0)
		self.assertEqual(manual.details[0].total_qty, 10)
		self.assertEqual(manual.details[0].amount, 150)
		self.assertEqual(manual.details[1].uom, "Pcs")
		self.assertEqual(manual.details[1].amount, 50)
		self.assertEqual(manual.total_qty, 15)
		self.assertEqual(manual.total_excess_qty, 0)
		self.assertEqual(manual.total_rate, 25)
		self.assertEqual(manual.total_amount, 200)
		self.assertEqual(manual.net_amount, 150)

		# Cutting Draft allowed without top-level employee, forces advance = 0
		cutting = frappe.get_doc(
			{
				"doctype": "SD YRP Work Entry",
				"entry_type": "Cutting",
				"date": "2031-08-02",
				"unit": "Unit - 2",
				"advance": 200,
				"details": [
					{
						"item": self.item,
						"operation": "Cutting",
						"cutter": "Cutter A",
						"qty": 20,
						"excess_qty": 0,
						"rate": 8,
					}
				],
			}
		).insert(ignore_permissions=True)
		self.assertEqual(cutting.advance, 0)
		self.assertEqual(cutting.total_amount, 160)
		self.assertEqual(cutting.net_amount, 160)

		# Cutting cannot submit without employee
		with self.assertRaisesRegex(frappe.ValidationError, "Employee is required to submit"):
			cutting.submit()

		manual.advance = -10
		with self.assertRaisesRegex(frappe.ValidationError, "Advance cannot be negative"):
			manual.save(ignore_permissions=True)

	def test_approved_rate_enforcement_on_submit(self):
		# Missing rate: allowed in Draft with rate=0, blocked on submit
		doc = frappe.get_doc(
			{
				"doctype": "SD YRP Work Entry",
				"entry_type": "Manual",
				"date": "2031-08-05",
				"employee": TEST_EMP_1,
				"details": [{"item": self.item, "operation": "Ironing", "qty": 10, "rate": 0}],
			}
		).insert(ignore_permissions=True)
		self.assertEqual(doc.status, "Draft")
		self.assertEqual(doc.details[0].rate, 0)

		with self.assertRaisesRegex(frappe.ValidationError, "is not approved yet"):
			doc.submit()

		# Pending rate -> blocked on submit
		r_pending = _create_rate(self.item, "Ironing", 1.25, status="Pending")
		doc.reload()
		with self.assertRaisesRegex(frappe.ValidationError, "waiting for approval"):
			doc.submit()

		# Rejected rate -> blocked on submit
		frappe.db.set_value("SD YRP Work Entry Item Rate", r_pending, {"status": "Rejected", "rejection_reason": "Too high"})
		doc.reload()
		with self.assertRaisesRegex(frappe.ValidationError, "was rejected"):
			doc.submit()

		# Expired rate -> blocked on submit
		frappe.db.set_value("SD YRP Work Entry Item Rate", r_pending, "status", "Expired")
		doc.reload()
		with self.assertRaisesRegex(frappe.ValidationError, "has expired"):
			doc.submit()

		# Approved rate -> auto-syncs rate and submits cleanly!
		r_approved = _create_rate(self.item, "Ironing", 2.50, status="Approved")
		doc.reload()
		doc.submit()
		self.assertEqual(doc.status, "Submitted")
		self.assertEqual(doc.details[0].rate, 2.50)
		self.assertEqual(doc.details[0].rate_source, r_approved)
		self.assertEqual(doc.total_amount, 25.0)

	def test_manual_entry_allows_qty_without_grn_limit(self):
		# Negative or zero qty are rejected, while excess_qty is ignored/zeroed
		with self.assertRaisesRegex(frappe.ValidationError, "Qty must be greater than 0"):
			frappe.get_doc(
				{
					"doctype": "SD YRP Work Entry",
					"entry_type": "Manual",
					"date": "2031-08-06",
					"employee": TEST_EMP_1,
					"details": [{"lot": self.lot1, "item": self.item, "operation": "Ironing", "qty": -5}],
				}
			).insert(ignore_permissions=True)

		with self.assertRaisesRegex(frappe.ValidationError, "Qty must be greater than 0"):
			frappe.get_doc(
				{
					"doctype": "SD YRP Work Entry",
					"entry_type": "Manual",
					"date": "2031-08-06",
					"employee": TEST_EMP_1,
					"details": [
						{"lot": self.lot1, "item": self.item, "operation": "Ironing", "qty": 0, "excess_qty": 10}
					],
				}
			).insert(ignore_permissions=True)

		# User-entered positive qty allowed without any GRN (excess_qty forced to 0), while submit still requires approved rate
		e1 = frappe.get_doc(
			{
				"doctype": "SD YRP Work Entry",
				"entry_type": "Manual",
				"date": "2031-08-06",
				"employee": TEST_EMP_1,
				"details": [
					{"lot": self.lot1, "item": self.item, "operation": "Ironing", "qty": 500, "excess_qty": 25}
				],
			}
		).insert(ignore_permissions=True)
		self.assertEqual(e1.status, "Draft")
		self.assertEqual(e1.details[0].excess_qty, 0)
		self.assertEqual(e1.total_excess_qty, 0)
		self.assertEqual(e1.total_qty, 500)

		with self.assertRaisesRegex(frappe.ValidationError, "is not approved yet"):
			e1.submit()

		_create_rate(self.item, "Ironing", 1.5, status="Approved")
		e1.reload()
		e1.submit()
		self.assertEqual(e1.status, "Submitted")
		self.assertEqual(e1.total_qty, 500)
		self.assertEqual(e1.total_excess_qty, 0)
		self.assertEqual(e1.total_amount, 750.0)

		# Subsequent entry for same lot/item/operation succeeds without GRN cap
		e2 = frappe.get_doc(
			{
				"doctype": "SD YRP Work Entry",
				"entry_type": "Manual",
				"date": "2031-08-07",
				"employee": TEST_EMP_2,
				"details": [{"lot": self.lot1, "item": self.item, "operation": "Ironing", "qty": 300}],
			}
		).insert(ignore_permissions=True)
		e2.submit()
		self.assertEqual(e2.status, "Submitted")
		self.assertEqual(e2.total_amount, 450.0)

	def test_work_entry_date_wise_uniqueness_and_cancel_unblocks(self):
		_create_rate(self.item, "Sewing", 5.0, status="Approved")

		def make_entry(emp=TEST_EMP_1, dt="2031-08-10"):
			return frappe.get_doc(
				{
					"doctype": "SD YRP Work Entry",
					"entry_type": "Manual",
					"date": dt,
					"employee": emp,
					"employee_name": "Emp",
					"details": [
						{
							"item": self.item,
							"operation": "Sewing",
							"qty": 10,
							"excess_qty": 0,
							"rate": 5,
						}
					],
				}
			).insert(ignore_permissions=True)

		e1 = make_entry()
		e2 = make_entry()
		e1.submit()
		self.assertEqual(e1.status, "Submitted")

		with self.assertRaisesRegex(frappe.ValidationError, "already has a submitted Work Entry"):
			e2.submit()

		e_other_date = make_entry(emp=TEST_EMP_1, dt="2031-08-11")
		e_other_date.submit()
		self.assertEqual(e_other_date.status, "Submitted")

		e_other_emp = make_entry(emp=TEST_EMP_2, dt="2031-08-10")
		e_other_emp.submit()
		self.assertEqual(e_other_emp.status, "Submitted")

		e1.cancel()
		self.assertEqual(frappe.db.get_value("SD YRP Work Entry", e1.name, "status"), "Cancelled")
		e2.reload()
		e2.submit()
		self.assertEqual(e2.status, "Submitted")


class TestWorkEntryAPI(WorkEntryRoleMixin, FrappeTestCase):
	def setUp(self):
		super().setUp()
		setup.ensure_work_entry_operations()
		self.item = _ensure_test_item(TEST_ITEM_CODE)
		self.item2 = _ensure_test_item(TEST_ITEM_CODE_2)
		self.lot1 = _ensure_test_lot(TEST_LOT_1, self.item)
		self.lot2 = _ensure_test_lot(TEST_LOT_2, self.item2)
		_ensure_test_user(TEST_HR_USER, "WE HR User")
		_ensure_test_user(TEST_HR_MANAGER, "WE HR Manager")
		_ensure_test_user(TEST_FACTORY_MGR, "WE Factory Manager")
		_ensure_test_user(TEST_SYS_MGR, "WE System Manager")
		_ensure_test_user(TEST_FINISHING_USER, "WE Finishing User")
		_ensure_test_user(TEST_CUTTING_USER, "WE Cutting User")
		_ensure_test_user(TEST_SALES_USER, "WE Sales User")

	def test_write_endpoints_require_post(self):
		write_endpoints = (
			work_entry.save_rate,
			work_entry.approve_rate,
			work_entry.reject_rate,
			work_entry.expire_rate,
			work_entry.duplicate_rate,
			work_entry.bulk_cancel_rates,
			work_entry.bulk_delete_rates,
			work_entry.save_work_entry,
			work_entry.submit_work_entry,
			work_entry.cancel_work_entry,
			work_entry.bulk_submit_work_entries,
			work_entry.bulk_cancel_work_entries,
			work_entry.bulk_delete_work_entries,
			work_entry.submit_cutting_batch,
		)
		for fn in write_endpoints:
			with self.subTest(endpoint=fn.__name__):
				self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func[fn], ["POST"])

	def test_capabilities_and_context_by_role(self):
		# Unauthorized roles: Sales User & HR User
		for roles, user in (
			(["Sales User"], TEST_SALES_USER),
			(["HR User"], TEST_HR_USER),
		):
			with self.subTest(role=roles[0]), self.with_roles(roles, user=user):
				hr_sections = web_workspace.get_capabilities()["sections"]
				self.assertNotIn("rate_list", hr_sections)
				self.assertNotIn("work_entry", hr_sections)

				fin_sections = finishing_web_workspace.get_capabilities()["sections"]
				self.assertNotIn("work_entry", fin_sections)
				self.assertNotIn("rate_list", fin_sections)

				cut_caps = cutting_web_capabilities.get_capabilities()
				self.assertFalse(cut_caps["work-entry"]["can_read"])
				self.assertFalse(cut_caps["rate-list"]["can_read"])

				with self.assertRaises(frappe.PermissionError):
					work_entry.get_work_entry_context()

		# Managers: Factory Manager, HR Manager, System Manager, Administrator
		for roles, user in (
			(["Factory Manager"], TEST_FACTORY_MGR),
			(["HR Manager"], TEST_HR_MANAGER),
			(["System Manager"], TEST_SYS_MGR),
			(["System Manager"], "Administrator"),
		):
			with self.subTest(manager=user), self.with_roles(roles, user=user):
				hr_sections = web_workspace.get_capabilities()["sections"]
				self.assertNotIn("rate_list", hr_sections)
				self.assertNotIn("work_entry", hr_sections)

				fin_sections = finishing_web_workspace.get_capabilities()["sections"]
				self.assertIn("work_entry", fin_sections)
				self.assertIn("rate_list", fin_sections)
				self.assertTrue(fin_sections["work_entry"]["can_read"])
				self.assertTrue(fin_sections["rate_list"]["can_read"])
				self.assertTrue(fin_sections["rate_list"]["can_approve"])

				cut_caps = cutting_web_capabilities.get_capabilities()
				self.assertTrue(cut_caps["work-entry"]["can_read"])
				self.assertTrue(cut_caps["rate-list"]["can_read"])
				self.assertTrue(cut_caps["rate-list"]["can_approve"])

		with self.with_roles(["Factory Manager"], user=TEST_FACTORY_MGR):
			ctx = work_entry.get_work_entry_context()
			self.assertEqual(ctx["role_profile"], "manager")
			self.assertEqual(ctx["role_label"], "Production Manager")
			self.assertTrue(ctx["is_manager"])
			self.assertTrue(ctx["can_approve_rates"])
			self.assertEqual(ctx["entry_types"], ["Manual", "Cutting"])
			self.assertIsNone(ctx["allowed_designations"])
			self.assertEqual(ctx["units"], ["Unit - 1", "Unit - 2"])
			self.assertEqual(ctx["default_unit"], "Unit - 2")
			self.assertEqual(ctx["uoms"], ["Pcs", "Set", "Dozen"])
			self.assertEqual(ctx["default_uom"], "Pcs")

		with self.with_roles(["Cutting User"], user=TEST_CUTTING_USER):
			hr_sections = web_workspace.get_capabilities()["sections"]
			self.assertNotIn("rate_list", hr_sections)
			self.assertNotIn("work_entry", hr_sections)

			fin_sections = finishing_web_workspace.get_capabilities()["sections"]
			self.assertNotIn("work_entry", fin_sections)
			self.assertNotIn("rate_list", fin_sections)

			cut_caps = cutting_web_capabilities.get_capabilities()
			self.assertTrue(cut_caps["work-entry"]["can_read"])
			self.assertTrue(cut_caps["rate-list"]["can_read"])
			self.assertFalse(cut_caps["rate-list"]["can_approve"])

			ctx = work_entry.get_work_entry_context()
			self.assertEqual(ctx["role_profile"], "cutting")
			self.assertEqual(ctx["role_label"], "Cutting")
			self.assertFalse(ctx["is_manager"])
			self.assertEqual(ctx["allowed_operations"], ["Cutting"])
			self.assertEqual(ctx["entry_types"], ["Cutting"])
			self.assertIn("CUTTER", ctx["allowed_designations"])

		with self.with_roles(["Finishing User"], user=TEST_FINISHING_USER):
			hr_sections = web_workspace.get_capabilities()["sections"]
			self.assertNotIn("rate_list", hr_sections)
			self.assertNotIn("work_entry", hr_sections)

			fin_sections = finishing_web_workspace.get_capabilities()["sections"]
			self.assertIn("work_entry", fin_sections)
			self.assertIn("rate_list", fin_sections)
			self.assertTrue(fin_sections["work_entry"]["can_read"])
			self.assertTrue(fin_sections["rate_list"]["can_read"])
			self.assertFalse(fin_sections["rate_list"]["can_approve"])

			cut_caps = cutting_web_capabilities.get_capabilities()
			self.assertFalse(cut_caps["work-entry"]["can_read"])
			self.assertFalse(cut_caps["rate-list"]["can_read"])

			ctx = work_entry.get_work_entry_context()
			self.assertEqual(ctx["role_profile"], "finishing")
			self.assertEqual(ctx["role_label"], "Ironing & Packing")
			self.assertFalse(ctx["is_manager"])
			self.assertEqual(ctx["allowed_operations"], ["Ironing", "Packing", "Box Folding"])
			self.assertEqual(ctx["entry_types"], ["Manual"])
			self.assertIn("IRONER", ctx["allowed_designations"])

	def test_department_scope_isolation_and_role_guards(self):
		scope_date = "2031-10-20"
		_create_rate(self.item, "Ironing", 1.5, status="Approved")
		_create_rate(self.item2, "Packing", 2.0, status="Pending")
		_create_rate(self.item, "Cutting", 3.0, status="Approved")
		_create_rate(self.item2, "Cutting", 3.5, status="Pending")

		with self.with_roles(["Factory Manager"], user=TEST_FACTORY_MGR):
			with self.assertRaises(frappe.ValidationError):
				work_entry.get_work_entry_context("invalid")

			manual_entry = work_entry.save_work_entry(
				{
					"entry_type": "Manual",
					"date": scope_date,
					"unit": "Unit - 2",
					"employee": TEST_EMP_1,
					"employee_name": "Ironer One",
					"details": [{"item": self.item, "operation": "Ironing", "qty": 10, "rate": 1.5}],
				},
				department_scope="finishing",
			)
			cutting_entry = work_entry.save_work_entry(
				{
					"entry_type": "Cutting",
					"date": scope_date,
					"unit": "Unit - 2",
					"employee": TEST_EMP_2,
					"employee_name": "Cutter Two",
					"details": [
						{
							"cutter": "_TEST-CUTTER-SCOPE",
							"item": self.item,
							"operation": "Cutting",
							"qty": 20,
							"rate": 3.0,
						}
					],
				},
				department_scope="cutting",
			)

		# Finishing User: allowed in finishing scope, strictly blocked from cutting scope & cutting entries
		with self.with_roles(["Finishing User"], user=TEST_FINISHING_USER):
			ctx = work_entry.get_work_entry_context("finishing")
			self.assertEqual(ctx["department_scope"], "finishing")
			self.assertEqual(ctx["allowed_operations"], ["Ironing", "Packing", "Box Folding"])
			self.assertEqual(ctx["entry_types"], ["Manual"])
			self.assertTrue(all(op["operation_name"] in work_entry.FINISHING_SCOPE_OPERATIONS for op in ctx["operations"]))

			listed_fin = work_entry.list_work_entries(
				from_date=scope_date, to_date=scope_date, department_scope="finishing"
			)
			fin_names = {row["name"] for row in listed_fin["rows"]}
			self.assertIn(manual_entry["name"], fin_names)
			self.assertNotIn(cutting_entry["name"], fin_names)

			listed_default = work_entry.list_work_entries(from_date=scope_date, to_date=scope_date)
			self.assertNotIn(cutting_entry["name"], {row["name"] for row in listed_default["rows"]})

			rates_fin = work_entry.list_rates(search="_TEST-WE-ITEM-", department_scope="finishing")
			fin_ops = {row["operation"] for row in rates_fin["rows"]}
			self.assertTrue(fin_ops.issubset(set(work_entry.FINISHING_SCOPE_OPERATIONS)))
			self.assertIn("Ironing", fin_ops)
			self.assertNotIn("Cutting", fin_ops)

			self.assertEqual(work_entry.get_work_entry(manual_entry["name"], department_scope="finishing")["name"], manual_entry["name"])

			with self.assertRaises(frappe.PermissionError):
				work_entry.get_work_entry_context("cutting")
			with self.assertRaises(frappe.PermissionError):
				work_entry.list_work_entries(department_scope="cutting")
			with self.assertRaises(frappe.PermissionError):
				work_entry.list_rates(department_scope="cutting")
			with self.assertRaises(frappe.PermissionError):
				work_entry.get_rate_map(department_scope="cutting")
			with self.assertRaises(frappe.PermissionError):
				work_entry.fetch_cutting_production(date=scope_date)
			with self.assertRaises(frappe.PermissionError):
				work_entry.submit_cutting_batch(
					{
						"date": scope_date,
						"rows": [
							{
								"cutter": "_TEST-CUTTER-SCOPE",
								"employee": TEST_EMP_2,
								"item": self.item,
								"qty": 10,
							}
						],
					}
				)
			with self.assertRaises(frappe.PermissionError):
				work_entry.get_work_entry(cutting_entry["name"])
			with self.assertRaises(frappe.PermissionError):
				work_entry.get_work_entry(cutting_entry["name"], department_scope="finishing")
			with self.assertRaises(frappe.PermissionError):
				work_entry.save_work_entry(
					{
						"entry_type": "Cutting",
						"date": scope_date,
						"details": [{"item": self.item, "operation": "Cutting", "qty": 5}],
					}
				)
			with self.assertRaises(frappe.PermissionError):
				work_entry.save_work_entry(
					{
						"entry_type": "Manual",
						"date": scope_date,
						"employee": TEST_EMP_1,
						"details": [{"item": self.item, "operation": "Cutting", "qty": 5}],
					}
				)
			with self.assertRaises(frappe.PermissionError):
				work_entry.save_rate({"item": self.item, "operation": "Cutting", "rate": 4})
			with self.assertRaises(frappe.PermissionError):
				work_entry.submit_work_entry(cutting_entry["name"])
			with self.assertRaises(frappe.PermissionError):
				work_entry.get_print_entries([cutting_entry["name"]])

		# Cutting User: allowed in cutting scope, strictly blocked from finishing scope & manual entries
		with self.with_roles(["Cutting User"], user=TEST_CUTTING_USER):
			ctx = work_entry.get_work_entry_context("cutting")
			self.assertEqual(ctx["department_scope"], "cutting")
			self.assertEqual(ctx["allowed_operations"], ["Cutting"])
			self.assertEqual(ctx["uoms"], ["Pcs", "Dozen"])
			self.assertEqual(ctx["entry_types"], ["Cutting"])
			self.assertIn("FUSHING OPERATOR", ctx["allowed_designations"])
			self.assertEqual([op["operation_name"] for op in ctx["operations"]], ["Cutting"])

			listed_cut = work_entry.list_work_entries(
				from_date=scope_date, to_date=scope_date, department_scope="cutting"
			)
			cut_names = {row["name"] for row in listed_cut["rows"]}
			self.assertIn(cutting_entry["name"], cut_names)
			self.assertNotIn(manual_entry["name"], cut_names)

			listed_default = work_entry.list_work_entries(from_date=scope_date, to_date=scope_date)
			self.assertNotIn(manual_entry["name"], {row["name"] for row in listed_default["rows"]})

			rates_cut = work_entry.list_rates(search="_TEST-WE-ITEM-", department_scope="cutting")
			cut_ops = {row["operation"] for row in rates_cut["rows"]}
			self.assertEqual(cut_ops, {"Cutting"})

			self.assertEqual(work_entry.get_work_entry(cutting_entry["name"], department_scope="cutting")["name"], cutting_entry["name"])

			with self.assertRaises(frappe.PermissionError):
				work_entry.get_work_entry_context("finishing")
			with self.assertRaises(frappe.PermissionError):
				work_entry.list_work_entries(department_scope="finishing")
			with self.assertRaises(frappe.PermissionError):
				work_entry.list_rates(department_scope="finishing")
			with self.assertRaises(frappe.PermissionError):
				work_entry.get_rate_map(department_scope="finishing")
			with self.assertRaises(frappe.PermissionError):
				work_entry.get_work_entry(manual_entry["name"])
			with self.assertRaises(frappe.PermissionError):
				work_entry.get_work_entry(manual_entry["name"], department_scope="cutting")
			with self.assertRaises(frappe.PermissionError):
				work_entry.save_work_entry(
					{
						"entry_type": "Manual",
						"date": scope_date,
						"employee": TEST_EMP_1,
						"details": [{"item": self.item, "operation": "Ironing", "qty": 5}],
					}
				)
			with self.assertRaises(frappe.PermissionError):
				work_entry.save_work_entry(
					{
						"entry_type": "Cutting",
						"date": scope_date,
						"details": [{"item": self.item, "operation": "Ironing", "qty": 5}],
					}
				)
			with self.assertRaises(frappe.PermissionError):
				work_entry.save_rate({"item": self.item, "operation": "Ironing", "rate": 4})
			with self.assertRaises(frappe.PermissionError):
				work_entry.submit_work_entry(manual_entry["name"])
			with self.assertRaises(frappe.PermissionError):
				work_entry.get_print_entries([manual_entry["name"]])

		# Factory Manager & System Manager can access BOTH scopes, each returning strictly scoped data
		for roles, user in (
			(["Factory Manager"], TEST_FACTORY_MGR),
			(["System Manager"], TEST_SYS_MGR),
		):
			with self.subTest(manager_scope=roles[0]), self.with_roles(roles, user=user):
				ctx_fin = work_entry.get_work_entry_context("finishing")
				self.assertEqual(ctx_fin["department_scope"], "finishing")
				self.assertEqual(ctx_fin["allowed_operations"], ["Ironing", "Packing", "Box Folding"])
				self.assertEqual(ctx_fin["entry_types"], ["Manual"])
				self.assertIsNone(ctx_fin["allowed_designations"])
				self.assertTrue(ctx_fin["is_manager"])

				ctx_cut = work_entry.get_work_entry_context("cutting")
				self.assertEqual(ctx_cut["department_scope"], "cutting")
				self.assertEqual(ctx_cut["allowed_operations"], ["Cutting"])
				self.assertEqual(ctx_cut["entry_types"], ["Cutting"])
				self.assertIsNone(ctx_cut["allowed_designations"])
				self.assertTrue(ctx_cut["is_manager"])

				entries_fin = work_entry.list_work_entries(
					from_date=scope_date, to_date=scope_date, department_scope="finishing"
				)
				self.assertEqual({row["name"] for row in entries_fin["rows"]}, {manual_entry["name"]})
				self.assertTrue(all(row["entry_type"] == "Manual" for row in entries_fin["rows"]))

				entries_cut = work_entry.list_work_entries(
					from_date=scope_date, to_date=scope_date, department_scope="cutting"
				)
				self.assertEqual({row["name"] for row in entries_cut["rows"]}, {cutting_entry["name"]})
				self.assertTrue(all(row["entry_type"] == "Cutting" for row in entries_cut["rows"]))

				rates_fin = work_entry.list_rates(search="_TEST-WE-ITEM-", department_scope="finishing")
				self.assertTrue(
					all(row["operation"] in work_entry.FINISHING_SCOPE_OPERATIONS for row in rates_fin["rows"])
				)
				self.assertGreaterEqual(len(rates_fin["rows"]), 2)
				self.assertEqual(
					work_entry.list_rates(operation="Cutting", department_scope="finishing")["rows"], []
				)

				rates_cut = work_entry.list_rates(search="_TEST-WE-ITEM-", department_scope="cutting")
				self.assertTrue(all(row["operation"] == "Cutting" for row in rates_cut["rows"]))
				self.assertGreaterEqual(len(rates_cut["rows"]), 2)
				self.assertEqual(
					work_entry.list_rates(operation="Ironing", department_scope="cutting")["rows"], []
				)

				with self.assertRaises(frappe.PermissionError):
					work_entry.get_work_entry(cutting_entry["name"], department_scope="finishing")
				with self.assertRaises(frappe.PermissionError):
					work_entry.get_work_entry(manual_entry["name"], department_scope="cutting")
				with self.assertRaises(frappe.PermissionError):
					work_entry.save_rate(
						{"item": self.item, "operation": "Cutting", "rate": 4}, department_scope="finishing"
					)
				with self.assertRaises(frappe.PermissionError):
					work_entry.save_rate(
						{"item": self.item, "operation": "Ironing", "rate": 4}, department_scope="cutting"
					)

	def test_non_hr_role_blocked(self):
		with self.with_roles(["Sales User"], user=TEST_SALES_USER):
			for fn, args in (
				(work_entry.list_operations, ()),
				(work_entry.list_rates, ()),
				(work_entry.list_work_entries, ()),
				(work_entry.get_grn_options, ()),
				(work_entry.get_rate_map, ()),
				(work_entry.fetch_cutting_production, ()),
				(work_entry.search_local_link, ("Item",)),
				(work_entry.search_hr_employees, ()),
			):
				with self.assertRaises(frappe.PermissionError):
					fn(*args)

	def test_rate_api_lifecycle_and_role_guards(self):
		with self.with_roles(["Finishing User"], user=TEST_FINISHING_USER):
			with self.assertRaises(frappe.PermissionError):
				work_entry.save_rate(
					{"item": self.item, "operation": "Ironing", "rate": 15, "status": "Approved"}
				)

			created = work_entry.save_rate(
				json.dumps(
					{
						"item": self.item,
						"operation": "Ironing",
						"rate": 15,
						"note": "initial",
						"approver": TEST_FACTORY_MGR,
					}
				)
			)
			self.assertEqual(created["status"], "Pending")
			self.assertEqual(created["rate"], 15.0)
			self.assertEqual(created["uom"], "Pcs")

			with self.assertRaises(frappe.PermissionError):
				work_entry.approve_rate(created["name"])
			with self.assertRaises(frappe.PermissionError):
				work_entry.reject_rate(created["name"], "bad")
			with self.assertRaises(frappe.PermissionError):
				work_entry.expire_rate(created["name"])
			with self.assertRaises(frappe.PermissionError):
				work_entry.bulk_cancel_rates([created["name"]])
			with self.assertRaises(frappe.PermissionError):
				work_entry.bulk_delete_rates([created["name"]])

			dup = work_entry.duplicate_rate(created["name"])
			self.assertEqual(dup["status"], "Pending")
			self.assertIsNone(work_entry.get_active_rate(self.item, "Ironing"))

		# Factory Manager sees Pending first + pending_waiting_on_me
		with self.with_roles(["Factory Manager"], user=TEST_FACTORY_MGR):
			work_entry.save_rate({"item": self.item2, "operation": "Ironing", "rate": 9, "status": "Approved"})
			listed_before = work_entry.list_rates(operation="Ironing", search="_TEST-WE-ITEM-")
			self.assertEqual(listed_before["rows"][0]["status"], "Pending")
			self.assertGreaterEqual(listed_before["pending_waiting_on_me"], 1)

			approved = work_entry.approve_rate(created["name"], rate=18.5)
			self.assertEqual(approved["status"], "Approved")
			self.assertEqual(approved["rate"], 18.5)
			self.assertEqual(approved["decided_by"], TEST_FACTORY_MGR)

			with self.assertRaisesRegex(frappe.ValidationError, "Approved rate cannot be edited or have its status changed"):
				work_entry.save_rate({"status": "Pending", "rate": 18.5}, name=created["name"])
			with self.assertRaisesRegex(frappe.ValidationError, "Approved rate cannot be edited or have its status changed"):
				work_entry.save_rate({"rate": 25.0}, name=created["name"])

			rmap = work_entry.get_rate_map()
			self.assertEqual(rmap["by_key"][f"{self.item}||Ironing"]["rate"], 18.5)
			self.assertEqual(rmap["by_key"][f"{self.item}||Ironing"]["status"], "Approved")

			res = work_entry.bulk_cancel_rates([created["name"], "NON-EXISTENT"])
			self.assertEqual(res["expired"], [created["name"]])
			self.assertEqual(len(res["skipped"]), 1)

			pending = work_entry.save_rate(
				{"item": self.item, "operation": "Ironing", "rate": 20, "status": "Pending"}
			)
			rejected = work_entry.reject_rate(pending["name"], "Too high")
			self.assertEqual(rejected["status"], "Rejected")
			self.assertEqual(rejected["rejection_reason"], "Too high")

			del_res = work_entry.bulk_delete_rates([pending["name"], created["name"]])
			self.assertEqual(set(del_res["deleted"]), {pending["name"], created["name"]})

	def test_get_grn_options_and_rate_map(self):
		lot3 = _ensure_test_lot("_TEST-WE-LOT-003", self.item)
		lot_closed = _ensure_test_lot("_TEST-WE-LOT-CLOSED", self.item)
		lot_nopack = _ensure_test_lot("_TEST-WE-LOT-NOPACK", self.item)
		lot_draft = _ensure_test_lot("_TEST-WE-LOT-DRAFT", self.item)

		# Qualifying Work Orders: docstatus=1, open_status="Open", includes_packing=1
		wo1_a = _create_test_work_order(
			self.lot1, self.item, "Ironing and Packing", open_status="Open", includes_packing=1, docstatus=1
		)
		wo1_b = _create_test_work_order(
			self.lot1, self.item, "Packing", open_status="Open", includes_packing=1, docstatus=1
		)
		wo3 = _create_test_work_order(
			lot3, self.item, "Ironing and Packing", open_status="Open", includes_packing=1, docstatus=1
		)
		wo2 = _create_test_work_order(
			self.lot2, self.item2, "Packing", open_status="Open", includes_packing=1, docstatus=1
		)

		# Excluded Work Orders: closed, includes_packing=0, draft
		_create_test_work_order(
			lot_closed, self.item, "Ironing and Packing", open_status="Close", includes_packing=1, docstatus=1
		)
		_create_test_work_order(
			lot_nopack, self.item, "Stitching", open_status="Open", includes_packing=0, docstatus=1
		)
		_create_test_work_order(
			lot_draft, self.item, "Ironing and Packing", open_status="Open", includes_packing=1, docstatus=0
		)

		r_iron = _create_rate(self.item, "Ironing", 0.90, status="Approved")
		r_pack_pending = _create_rate(self.item, "Packing", 0.65, status="Pending")
		r_iron2 = _create_rate(self.item2, "Ironing", 1.10, status="Approved")

		with self.with_roles(["Factory Manager"], user=TEST_FACTORY_MGR):
			opts = work_entry.get_grn_options()
			lots_by_name = {row["name"]: row for row in opts["lots"]}
			items_by_name = {row["name"]: row for row in opts["items"]}

			# Only submitted + Open + includes_packing=1 Work Orders are returned
			self.assertIn(self.lot1, lots_by_name)
			self.assertIn(lot3, lots_by_name)
			self.assertIn(self.lot2, lots_by_name)
			self.assertNotIn(lot_closed, lots_by_name)
			self.assertNotIn(lot_nopack, lots_by_name)
			self.assertNotIn(lot_draft, lots_by_name)

			# Each lot maps to its item and lists its sorted work orders
			self.assertEqual(lots_by_name[self.lot1]["item"], self.item)
			self.assertEqual(lots_by_name[self.lot1]["item_name"], self.item)
			self.assertEqual(lots_by_name[self.lot1]["work_orders"], sorted([wo1_a, wo1_b]))
			self.assertEqual(lots_by_name[lot3]["item"], self.item)
			self.assertEqual(lots_by_name[lot3]["work_orders"], [wo3])
			self.assertEqual(lots_by_name[self.lot2]["item"], self.item2)
			self.assertEqual(lots_by_name[self.lot2]["work_orders"], [wo2])

			# Items map back to all qualifying lots (self.item spans both self.lot1 and lot3)
			self.assertEqual(items_by_name[self.item]["lots"], sorted([self.lot1, lot3]))
			self.assertEqual(items_by_name[self.item2]["lots"], [self.lot2])

			# Combinations carry finishing operations + rate metadata and no GRN remaining/qty blocking
			combos = {(c["lot"], c["item"], c["operation"]): c for c in opts["combinations"]}
			iron = combos[(self.lot1, self.item, "Ironing")]
			self.assertEqual(iron["work_orders"], sorted([wo1_a, wo1_b]))
			self.assertEqual(iron["rate_status"], "Approved")
			self.assertEqual(iron["rate"], 0.90)
			self.assertEqual(iron["rate_name"], r_iron)
			self.assertNotIn("grn_qty", iron)
			self.assertNotIn("remaining_qty", iron)

			pack = combos[(self.lot1, self.item, "Packing")]
			self.assertEqual(pack["rate_status"], "Pending")
			self.assertEqual(pack["rate"], 0.65)
			self.assertEqual(pack["rate_name"], r_pack_pending)

			box = combos[(self.lot1, self.item, "Box Folding")]
			self.assertIsNone(box["rate_status"])
			self.assertIsNone(box["rate"])
			self.assertIsNone(box["rate_name"])

			iron2 = combos[(self.lot2, self.item2, "Ironing")]
			self.assertEqual(iron2["rate_status"], "Approved")
			self.assertEqual(iron2["rate"], 1.10)
			self.assertEqual(iron2["rate_name"], r_iron2)

			# Lot filter narrows to a single lot and its 3 finishing operations
			opts_lot1 = work_entry.get_grn_options(lot=self.lot1)
			self.assertEqual([row["name"] for row in opts_lot1["lots"]], [self.lot1])
			self.assertEqual([row["name"] for row in opts_lot1["items"]], [self.item])
			self.assertEqual(
				[c["operation"] for c in opts_lot1["combinations"]],
				["Ironing", "Packing", "Box Folding"],
			)

			# Operation filter narrows combinations to the requested finishing operation
			opts_pack = work_entry.get_grn_options(lot=self.lot1, operation="Packing")
			self.assertEqual(len(opts_pack["combinations"]), 1)
			self.assertEqual(opts_pack["combinations"][0]["operation"], "Packing")

			# Disallowed operation for Manual/Finishing scope returns empty result
			self.assertEqual(
				work_entry.get_grn_options(lot=self.lot1, operation="Sewing"),
				{"lots": [], "items": [], "combinations": []},
			)

		with self.with_roles(["Finishing User"], user=TEST_FINISHING_USER):
			fin_opts = work_entry.get_grn_options(lot=self.lot1, department_scope="finishing")
			self.assertEqual([row["name"] for row in fin_opts["lots"]], [self.lot1])
			self.assertEqual(
				[c["operation"] for c in fin_opts["combinations"]],
				["Ironing", "Packing", "Box Folding"],
			)
			self.assertEqual(
				work_entry.get_grn_options(lot=self.lot1, operation="Cutting", department_scope="finishing"),
				{"lots": [], "items": [], "combinations": []},
			)

	def test_fetch_cutting_production_and_submit_cutting_batch(self):
		cut_date = "2031-10-15"
		_create_test_laysheet(cut_date, "_TEST-CUTTER-A", self.lot1, self.item, 120)
		_create_test_laysheet(cut_date, "_TEST-CUTTER-A", self.lot1, self.item, 80)
		_create_test_laysheet(cut_date, "_TEST-CUTTER-B", self.lot2, self.item2, 150)

		with self.with_roles(["Cutting User"], user=TEST_CUTTING_USER):
			fetched = work_entry.fetch_cutting_production(date=cut_date)
			self.assertEqual(fetched["date"], cut_date)
			self.assertIn(cut_date, fetched["available_dates"])
			rows_by_cutter = {r["cutter"]: r for r in fetched["rows"]}
			self.assertEqual(rows_by_cutter["_TEST-CUTTER-A"]["qty"], 200.0)
			self.assertEqual(len(rows_by_cutter["_TEST-CUTTER-A"]["laysheets"]), 2)
			self.assertEqual(rows_by_cutter["_TEST-CUTTER-B"]["qty"], 150.0)

			# Unlinked cutter blocked
			with self.assertRaisesRegex(frappe.ValidationError, "Link cutter _TEST-CUTTER-A"):
				work_entry.submit_cutting_batch(
					{
						"date": cut_date,
						"unit": "Unit - 2",
						"rows": [
							{"cutter": "_TEST-CUTTER-A", "employee": "", "lot": self.lot1, "item": self.item, "qty": 200}
						],
					}
				)

			# Unapproved rate blocked
			with self.assertRaisesRegex(frappe.ValidationError, "is not approved yet"):
				work_entry.submit_cutting_batch(
					{
						"date": cut_date,
						"unit": "Unit - 2",
						"rows": [
							{
								"cutter": "_TEST-CUTTER-A",
								"employee": TEST_EMP_1,
								"employee_name": "Cutter One",
								"lot": self.lot1,
								"item": self.item,
								"qty": 200,
							}
						],
					}
				)

			# Save a Cutting Draft first (no top-level employee)
			draft = work_entry.save_work_entry(
				{
					"entry_type": "Cutting",
					"date": cut_date,
					"unit": "Unit - 2",
					"cutting_location": "Manual",
					"details": [
						{
							"cutter": "_TEST-CUTTER-A",
							"employee": TEST_EMP_1,
							"employee_name": "Cutter One",
							"lot": self.lot1,
							"item": self.item,
							"operation": "Cutting",
							"qty": 200,
						}
					],
				}
			)
			self.assertEqual(draft["status"], "Draft")

			# Approve cutting rates and submit batch splitting into 2 submitted entries
			_create_rate(self.item, "Cutting", 1.2, status="Approved")
			_create_rate(self.item2, "Cutting", 1.5, status="Approved")

			res = work_entry.submit_cutting_batch(
				{
					"date": cut_date,
					"unit": "Unit - 2",
					"cutting_location": "Manual",
					"rows": [
						{
							"cutter": "_TEST-CUTTER-A",
							"employee": TEST_EMP_1,
							"employee_name": "Cutter One",
							"lot": self.lot1,
							"item": self.item,
							"uom": "Pcs",
							"qty": 200,
						},
						{
							"cutter": "_TEST-CUTTER-B",
							"employee": TEST_EMP_2,
							"employee_name": "Cutter Two",
							"lot": self.lot2,
							"item": self.item2,
							"uom": "Pcs",
							"qty": 150,
						},
					],
				},
				name=draft["name"],
			)
			self.assertEqual(res["count"], 2)
			self.assertFalse(frappe.db.exists("SD YRP Work Entry", draft["name"]))
			by_emp = {e["employee"]: e for e in res["created"]}
			self.assertEqual(by_emp[TEST_EMP_1]["status"], "Submitted")
			self.assertEqual(by_emp[TEST_EMP_1]["advance"], 0.0)
			self.assertEqual(by_emp[TEST_EMP_1]["total_amount"], 240.0)
			self.assertEqual(by_emp[TEST_EMP_2]["total_amount"], 225.0)

			# Re-submitting same employee on same date blocked
			with self.assertRaisesRegex(frappe.ValidationError, "already has a submitted Work Entry"):
				work_entry.submit_cutting_batch(
					{
						"date": cut_date,
						"rows": [
							{
								"cutter": "_TEST-CUTTER-A",
								"employee": TEST_EMP_1,
								"lot": self.lot1,
								"item": self.item,
								"qty": 50,
							}
						],
					}
				)

	def test_work_entry_api_lifecycle_filters_kpis_print(self):
		with self.with_roles(["HR Manager"], user=TEST_HR_MANAGER):
			rate_iron = work_entry.save_rate(
				{"item": self.item, "operation": "Ironing", "rate": 12, "status": "Approved"}
			)
			work_entry.save_rate({"item": self.item2, "operation": "Packing", "rate": 8, "status": "Approved"})

		with self.with_roles(["Finishing User"], user=TEST_FINISHING_USER):
			entry = work_entry.save_work_entry(
				{
					"entry_type": "Manual",
					"date": "2031-09-01",
					"unit": "Unit - 2",
					"employee": TEST_EMP_1,
					"employee_name": "Karthik",
					"employee_designation": "IRONER",
					"advance": 20,
					"details": [
						{
							"item": self.item,
							"operation": "Ironing",
							"qty": 10,
							"excess_qty": 2,
							"rate": 12,
							"rate_source": rate_iron["name"],
						},
						{
							"item": self.item2,
							"operation": "Packing",
							"qty": 5,
							"excess_qty": 0,
							"rate": 8,
						},
					],
				}
			)
			self.assertEqual(entry["status"], "Draft")
			self.assertEqual(entry["details"][0]["excess_qty"], 0.0)
			self.assertEqual(entry["total_excess_qty"], 0.0)
			self.assertEqual(entry["total_qty"], 15.0)
			self.assertEqual(entry["total_amount"], 160.0)
			self.assertEqual(entry["net_amount"], 140.0)
			self.assertEqual(entry["qty_by_uom"], "15 Pcs")

			listed = work_entry.list_work_entries(
				from_date="2031-09-01", to_date="2031-09-01", operation="Packing", search=self.item2
			)
			self.assertEqual(listed["total"], 1)
			self.assertEqual(listed["kpis"]["live_count"], 1)
			self.assertEqual(listed["kpis"]["draft_count"], 1)
			self.assertEqual(listed["kpis"]["total_amount"], 160.0)
			self.assertEqual(listed["kpis"]["total_qty_by_uom"], "15 Pcs")
			self.assertEqual(listed["rows"][0]["operations_summary"], "Ironing, Packing")
			self.assertEqual(listed["rows"][0]["qty_by_uom"], "15 Pcs")
			self.assertEqual(listed["rows"][0]["total_excess_qty"], 0.0)

			printed = work_entry.get_print_entries([entry["name"]])
			self.assertEqual(printed["count"], 1)
			self.assertEqual(len(printed["entries"][0]["details"]), 2)

			entry_dup = work_entry.save_work_entry(
				{
					"entry_type": "Manual",
					"date": "2031-09-01",
					"employee": TEST_EMP_1,
					"details": [{"item": self.item, "operation": "Ironing", "qty": 5, "rate": 12}],
				}
			)

			bulk_sub = work_entry.bulk_submit_work_entries([entry["name"], entry_dup["name"]])
			self.assertEqual(bulk_sub["submitted"], [entry["name"]])
			self.assertEqual(len(bulk_sub["skipped"]), 1)

			with self.assertRaises(frappe.PermissionError):
				work_entry.cancel_work_entry(entry["name"])
			with self.assertRaises(frappe.PermissionError):
				work_entry.bulk_delete_work_entries([entry_dup["name"]])

		with self.with_roles(["Factory Manager"], user=TEST_FACTORY_MGR):
			# Approved rate referenced by Work Entry is protected from deletion
			del_rate_res = work_entry.bulk_delete_rates([rate_iron["name"]])
			self.assertEqual(del_rate_res["deleted"], [])
			self.assertEqual(del_rate_res["skipped"][0]["name"], rate_iron["name"])

			# Once expired, deleting the rate unlinks rate_source and actually deletes the rate while preserving Work Entry rate/amount
			work_entry.expire_rate(rate_iron["name"])
			del_expired_res = work_entry.bulk_delete_rates([rate_iron["name"]])
			self.assertEqual(del_expired_res["deleted"], [rate_iron["name"]])
			self.assertFalse(frappe.db.exists("SD YRP Work Entry Item Rate", rate_iron["name"]))
			reloaded_we = frappe.get_doc("SD YRP Work Entry", entry["name"])
			self.assertEqual(reloaded_we.details[0].rate, 12.0)
			self.assertIsNone(reloaded_we.details[0].rate_source)

			# Cutting rate supports Pcs and Dozen, and rejects Set / invalid UOMs
			cut_rate_pcs = work_entry.save_rate(
				{"item": self.item, "operation": "Cutting", "uom": "Pcs", "rate": 3.5, "status": "Approved"}
			)
			self.assertEqual(cut_rate_pcs["uom"], "Pcs")
			cut_rate_doz = work_entry.save_rate(
				{"item": self.item, "operation": "Cutting", "uom": "Dozen", "rate": 0.5, "status": "Approved"}
			)
			self.assertEqual(cut_rate_doz["uom"], "Dozen")
			for bad_cut_uom in ("Set", "Box"):
				with self.assertRaisesRegex(frappe.ValidationError, "For Cutting, UOM must be one of: Pcs, Dozen"):
					work_entry.save_rate(
						{"item": self.item, "operation": "Cutting", "uom": bad_cut_uom, "rate": 3.5, "status": "Approved"}
					)

			# Cutting Work Entry with Dozen rate calculates (rate / 12) * qty (LaySheet qty is in Pcs)
			work_entry.save_rate(
				{"item": self.item2, "operation": "Cutting", "uom": "Dozen", "rate": 12.0, "status": "Approved"}
			)
			cut_doz_date = "2031-09-12"
			_create_test_laysheet(cut_doz_date, "_TEST-CUTTER-DOZ", self.lot2, self.item2, 120, piece_rate=1)
			fetched_doz = work_entry.fetch_cutting_production(date=cut_doz_date)
			doz_row = next(r for r in fetched_doz["rows"] if r["cutter"] == "_TEST-CUTTER-DOZ")
			self.assertEqual(doz_row["uom"], "Dozen")
			self.assertEqual(doz_row["rate_info"]["rate"], 12.0)
			sub_doz = work_entry.submit_cutting_batch(
				{
					"date": cut_doz_date,
					"unit": "Unit - 2",
					"rows": [
						{
							"cutter": "_TEST-CUTTER-DOZ",
							"employee": TEST_EMP_2,
							"employee_name": "Dozen Cutter",
							"lot": self.lot2,
							"item": self.item2,
							"qty": 120,
						}
					],
				}
			)
			self.assertEqual(sub_doz["count"], 1)
			self.assertEqual(sub_doz["created"][0]["details"][0]["uom"], "Dozen")
			self.assertEqual(sub_doz["created"][0]["details"][0]["qty"], 120.0)
			self.assertEqual(sub_doz["created"][0]["details"][0]["rate"], 12.0)
			# (12.0 / 12) * 120 = 1.0 * 120 = 120.0
			self.assertEqual(sub_doz["created"][0]["details"][0]["amount"], 120.0)
			self.assertEqual(sub_doz["created"][0]["total_amount"], 120.0)

			# Non-1 per-piece Cutting Dozen rate: rate = 18.0 -> (18.0 / 12) = 1.5/pc * 40 pcs = 60.0
			item3 = _ensure_test_item("_TEST-WE-ITEM-003")
			lot3_doz = _ensure_test_lot("_TEST-WE-LOT-003-DOZ", item3)
			work_entry.save_rate(
				{"item": item3, "operation": "Cutting", "uom": "Dozen", "rate": 18.0, "status": "Approved"}
			)
			cut_doz_date_2 = "2031-09-13"
			_create_test_laysheet(cut_doz_date_2, "_TEST-CUTTER-DOZ", lot3_doz, item3, 40, piece_rate=1)
			sub_doz_2 = work_entry.submit_cutting_batch(
				{
					"date": cut_doz_date_2,
					"unit": "Unit - 2",
					"rows": [
						{
							"cutter": "_TEST-CUTTER-DOZ",
							"employee": TEST_EMP_2,
							"employee_name": "Dozen Cutter",
							"lot": lot3_doz,
							"item": item3,
							"qty": 40,
						}
					],
				}
			)
			self.assertEqual(sub_doz_2["count"], 1)
			self.assertEqual(sub_doz_2["created"][0]["details"][0]["uom"], "Dozen")
			self.assertEqual(sub_doz_2["created"][0]["details"][0]["rate"], 18.0)
			self.assertEqual(sub_doz_2["created"][0]["details"][0]["amount"], 60.0)
			self.assertEqual(sub_doz_2["created"][0]["total_amount"], 60.0)

			del_we = work_entry.bulk_delete_work_entries([entry["name"], entry_dup["name"]])
			self.assertEqual(del_we["deleted"], [entry_dup["name"]])
			self.assertEqual(del_we["skipped"][0]["name"], entry["name"])

			cancelled = work_entry.cancel_work_entry(entry["name"])
			self.assertEqual(cancelled["status"], "Cancelled")

			del_we2 = work_entry.bulk_delete_work_entries([entry["name"]])
			self.assertEqual(del_we2["deleted"], [entry["name"]])

	def test_search_local_link_and_hr_employees(self):
		products_group = "Products"
		if not frappe.db.exists("Item Group", products_group):
			frappe.get_doc({"doctype": "Item Group", "item_group_name": products_group}).insert(
				ignore_permissions=True
			)
		other_group = (
			frappe.db.get_value("Item Group", {"name": ["!=", products_group], "is_group": 0}, "name")
			or "Raw Material"
		)
		if not frappe.db.exists("Item Group", other_group):
			frappe.get_doc({"doctype": "Item Group", "item_group_name": other_group}).insert(
				ignore_permissions=True
			)
		uom = frappe.db.exists("UOM", "Nos") or frappe.db.get_value("UOM", {}, "name") or "Nos"
		hsn = (
			frappe.db.get_value("GST HSN Code", {}, "name")
			if frappe.db.exists("DocType", "GST HSN Code")
			else None
		) or "61091000"

		def _make_filter_item(code, item_group, has_variants):
			if not frappe.db.exists("Item", code):
				vals = {
					"doctype": "Item",
					"item_code": code,
					"item_name": code,
					"item_group": item_group,
					"stock_uom": uom,
					"is_stock_item": 0,
					"has_variants": has_variants,
				}
				if frappe.get_meta("Item").has_field("gst_hsn_code"):
					vals["gst_hsn_code"] = hsn
				doc = frappe.get_doc(vals)
				doc.flags.ignore_validate = True
				doc.insert(ignore_permissions=True)

		tmpl_product = "_TEST-WE-FILTER-TMPL-PROD"
		non_variant_product = "_TEST-WE-FILTER-PLAIN-PROD"
		tmpl_other = "_TEST-WE-FILTER-TMPL-OTHER"
		_make_filter_item(tmpl_product, products_group, 1)
		_make_filter_item(non_variant_product, products_group, 0)
		_make_filter_item(tmpl_other, other_group, 1)

		with self.with_roles(["Finishing User"], user=TEST_FINISHING_USER):
			ops = work_entry.search_local_link("SD YRP Work Entry Operation", txt="Sew")
			self.assertTrue(any(row["name"] == "Sewing" for row in ops))

			items = work_entry.search_local_link("Item", txt="_TEST-WE-FILTER-")
			names = [row["name"] for row in items]
			self.assertIn(tmpl_product, names)
			self.assertNotIn(non_variant_product, names)
			self.assertNotIn(tmpl_other, names)

			with self.assertRaises(frappe.PermissionError):
				work_entry.search_local_link("User", txt="Admin")

			fake_site = MagicMock()
			fake_site.call.return_value = [
				{
					"name": "SD0200100",
					"employee_name": "UTHIRAM",
					"designation": "IRONER",
					"department": "Ironing",
					"branch": "Unit - 2",
					"employment_type": "Piece Rate",
				},
				{
					"name": "SD0200999",
					"employee_name": "UTHIRAM SHIFT",
					"designation": "PACKER",
					"department": "Packing",
					"branch": "Unit - 2",
					"employment_type": "Shift",
				},
				{
					"name": "SD0200112",
					"employee_name": "PANDIYAN",
					"designation": "HAND CUTTER",
					"department": "Cutting",
					"branch": "Unit - 2",
					"employment_type": "Piece Rate",
				},
			]
			with patch.object(payroll.PayrollHrSite, "connect", return_value=fake_site):
				res = work_entry.search_hr_employees(txt="UTH", designations=["ironer", "packer"])
				self.assertEqual(len(res), 1)
				self.assertEqual(res[0]["name"], "SD0200100")
				self.assertEqual(res[0]["designation"], "IRONER")
				self.assertEqual(res[0]["employment_type"], "Piece Rate")
				call_kwargs = fake_site.call.call_args.kwargs
				self.assertIn(["employment_type", "=", "Piece Rate"], call_kwargs["filters"])

			with patch.object(
				payroll.PayrollHrSite, "connect", side_effect=frappe.ValidationError("HR site not configured")
			):
				self.assertEqual(work_entry.search_hr_employees(txt="Arun"), [])

	def test_payroll_piece_totals_and_draft_count(self):
		self.assertEqual(work_entry.get_payroll_piece_totals(None, "2031-11-07"), {})
		self.assertEqual(work_entry.get_payroll_piece_totals("2031-11-01", None), {})
		self.assertEqual(work_entry.get_payroll_draft_work_entry_count(None, "2031-11-07"), 0)

		_create_rate(self.item, "Ironing", 10.0, status="Approved")
		_create_rate(self.item, "Cutting", 5.0, status="Approved")

		def _make_entry(entry_type, date_str, employee, qty, advance=0.0):
			op = "Cutting" if entry_type == "Cutting" else "Ironing"
			rate = 5.0 if entry_type == "Cutting" else 10.0
			detail = {"item": self.item, "operation": op, "qty": qty, "rate": rate}
			if entry_type == "Cutting":
				detail["cutter"] = "Cutter-Payroll"
			return frappe.get_doc(
				{
					"doctype": "SD YRP Work Entry",
					"entry_type": entry_type,
					"date": date_str,
					"unit": "Unit - 2",
					"employee": employee,
					"employee_name": employee,
					"advance": advance,
					"details": [detail],
				}
			).insert(ignore_permissions=True)

		# Submitted Manual entries for EMP 1 (advance summed)
		e_man_1 = _make_entry("Manual", "2031-11-01", TEST_EMP_1, 10, advance=40.0)
		e_man_1.submit()
		e_man_2 = _make_entry("Manual", "2031-11-02", TEST_EMP_1, 5, advance=15.0)
		e_man_2.submit()

		# Submitted Cutting entry for EMP 1 (advance forced to 0)
		e_cut_1 = _make_entry("Cutting", "2031-11-03", TEST_EMP_1, 20, advance=99.0)
		e_cut_1.submit()

		# Draft Manual entry for EMP 1 (excluded from totals, counted in draft count)
		_make_entry("Manual", "2031-11-04", TEST_EMP_1, 8, advance=25.0)

		# Cancelled Manual entry for EMP 1 (excluded from totals & draft count)
		e_cancelled = _make_entry("Manual", "2031-11-05", TEST_EMP_1, 6, advance=20.0)
		e_cancelled.submit()
		e_cancelled.cancel()

		# Out-of-range Submitted entry for EMP 1 (excluded)
		e_outside = _make_entry("Manual", "2031-11-10", TEST_EMP_1, 4, advance=10.0)
		e_outside.submit()

		# Submitted Cutting + Draft Manual for EMP 2
		e_cut_2 = _make_entry("Cutting", "2031-11-02", TEST_EMP_2, 12, advance=0.0)
		e_cut_2.submit()
		_make_entry("Manual", "2031-11-06", TEST_EMP_2, 3, advance=5.0)

		totals = work_entry.get_payroll_piece_totals("2031-11-01", "2031-11-07")
		self.assertEqual(
			totals[TEST_EMP_1],
			{
				"piece_amount": 250.0,
				"yrp_advance": 55.0,
				"daily_amounts": {
					"2031-11-01": 100.0,
					"2031-11-02": 50.0,
					"2031-11-03": 100.0,
				},
				"entry_count": 3,
			},
		)
		self.assertEqual(
			totals[TEST_EMP_2],
			{
				"piece_amount": 60.0,
				"yrp_advance": 0.0,
				"daily_amounts": {"2031-11-02": 60.0},
				"entry_count": 1,
			},
		)

		scoped_totals = work_entry.get_payroll_piece_totals(
			"2031-11-01", "2031-11-07", employees=[TEST_EMP_1]
		)
		self.assertEqual(list(scoped_totals.keys()), [TEST_EMP_1])

		self.assertEqual(work_entry.get_payroll_draft_work_entry_count("2031-11-01", "2031-11-07"), 2)
		self.assertEqual(
			work_entry.get_payroll_draft_work_entry_count(
				"2031-11-01", "2031-11-07", employees=[TEST_EMP_1]
			),
			1,
		)
		self.assertEqual(
			work_entry.get_payroll_draft_work_entry_count(
				"2031-11-01", "2031-11-07", employees=["EMP-NONE"]
			),
			0,
		)

	def test_multi_uom_item_rates_and_rate_map(self):
		with self.with_roles(["Factory Manager"], user=TEST_FACTORY_MGR):
			r_pcs = work_entry.save_rate(
				{"item": self.item, "operation": "Packing", "uom": "Pcs", "rate": 1.5, "status": "Approved"}
			)
			r_set = work_entry.save_rate(
				{"item": self.item, "operation": "Packing", "uom": "Set", "rate": 1.75, "status": "Approved"}
			)
			r_doz = work_entry.save_rate(
				{"item": self.item, "operation": "Packing", "uom": "Dozen", "rate": 2.0, "status": "Approved"}
			)

			self.assertEqual(r_pcs["uom"], "Pcs")
			self.assertEqual(r_set["uom"], "Set")
			self.assertEqual(r_doz["uom"], "Dozen")

			# Duplicate active/pending rate for the SAME (item, operation, uom) raises ValidationError
			for uom in ("Pcs", "Set", "Dozen"):
				with self.assertRaisesRegex(frappe.ValidationError, "An active or pending rate"):
					work_entry.save_rate(
						{"item": self.item, "operation": "Packing", "uom": uom, "rate": 3.0, "status": "Pending"}
					)

			# Disallowed UOM on non-Cutting operation raises ValidationError
			with self.assertRaisesRegex(frappe.ValidationError, "UOM must be one of"):
				work_entry.save_rate(
					{"item": self.item, "operation": "Packing", "uom": "Box", "rate": 5.0, "status": "Pending"}
				)

			# get_rate_map exposes item||operation||UOM keys + Pcs fallback alias item||operation
			rmap = work_entry.get_rate_map(department_scope="finishing")
			self.assertEqual(rmap["by_key"][f"{self.item}||Packing||Pcs"]["rate"], 1.5)
			self.assertEqual(rmap["by_key"][f"{self.item}||Packing||Set"]["rate"], 1.75)
			self.assertEqual(rmap["by_key"][f"{self.item}||Packing||Dozen"]["rate"], 2.0)
			self.assertEqual(rmap["by_key"][f"{self.item}||Packing"]["rate"], 1.5)

			# get_active_rate resolves per UOM
			self.assertEqual(work_entry.get_active_rate(self.item, "Packing", "Pcs")["name"], r_pcs["name"])
			self.assertEqual(work_entry.get_active_rate(self.item, "Packing", "Set")["name"], r_set["name"])
			self.assertEqual(work_entry.get_active_rate(self.item, "Packing", "Dozen")["name"], r_doz["name"])

	def test_uom_multipliers_dozen_and_ipd_set_parts(self):
		ipd_name, expected_parts = _create_test_set_ipd(
			"_TEST-WE-IPD-SET-001", self.item, "Part", ["Top", "Bottom"]
		)
		set_lot = _ensure_test_lot("_TEST-WE-LOT-SET-001", self.item, production_detail=ipd_name)
		_create_test_work_order(
			set_lot, self.item, "Ironing and Packing", open_status="Open", includes_packing=1, docstatus=1
		)

		lot_set_map = get_lot_set_parts_map([set_lot, self.lot2])
		self.assertTrue(lot_set_map[set_lot]["is_set_item"])
		self.assertEqual(lot_set_map[set_lot]["set_part_count"], 2)
		self.assertEqual(lot_set_map[set_lot]["set_parts"], expected_parts)
		self.assertFalse(lot_set_map[self.lot2]["is_set_item"])
		self.assertEqual(lot_set_map[self.lot2]["set_part_count"], 1)

		self.assertEqual(get_uom_factor("Pcs", set_lot, lot_set_map), 1)
		self.assertEqual(get_uom_factor("Dozen", set_lot, lot_set_map), 12)
		self.assertEqual(get_uom_factor("Set", set_lot, lot_set_map), 2)

		_create_rate(self.item, "Packing", 2.0, status="Approved", uom="Set")
		_create_rate(self.item, "Packing", 1.25, status="Approved", uom="Pcs")
		_create_rate(self.item2, "Ironing", 2.0, status="Approved", uom="Dozen")

		with self.with_roles(["Finishing User"], user=TEST_FINISHING_USER):
			opts = work_entry.get_grn_options(lot=set_lot, operation="Packing", department_scope="finishing")
			self.assertEqual(len(opts["lots"]), 1)
			self.assertTrue(opts["lots"][0]["is_set_item"])
			self.assertEqual(opts["lots"][0]["set_part_count"], 2)
			self.assertEqual(opts["lots"][0]["set_parts"], expected_parts)

			combo = opts["combinations"][0]
			self.assertTrue(combo["is_set_item"])
			self.assertEqual(combo["set_part_count"], 2)
			self.assertEqual(combo["set_parts"], expected_parts)
			self.assertEqual(combo["rate"], 1.25)
			self.assertEqual(combo["rates_by_uom"]["Pcs"]["rate"], 1.25)
			self.assertEqual(combo["rates_by_uom"]["Set"]["rate"], 2.0)

			# Test Dozen entry: qty=5, uom="Dozen", rate=2.0 -> amount = 5 * 12 * 2.0 = 120.0
			dozen_entry = work_entry.save_work_entry(
				{
					"entry_type": "Manual",
					"date": "2031-12-01",
					"unit": "Unit - 2",
					"employee": TEST_EMP_1,
					"employee_name": "Dozen Worker",
					"details": [
						{
							"lot": self.lot2,
							"item": self.item2,
							"operation": "Ironing",
							"uom": "Dozen",
							"qty": 5,
							"excess_qty": 9,
						}
					],
				},
				submit=1,
				department_scope="finishing",
			)
			self.assertEqual(dozen_entry["status"], "Submitted")
			self.assertEqual(dozen_entry["details"][0]["rate"], 2.0)
			self.assertEqual(dozen_entry["details"][0]["uom_factor"], 12)
			self.assertEqual(dozen_entry["details"][0]["excess_qty"], 0.0)
			self.assertEqual(dozen_entry["details"][0]["amount"], 120.0)
			self.assertEqual(dozen_entry["total_amount"], 120.0)
			self.assertEqual(dozen_entry["qty_by_uom"], "5 Dozen")

			# Test Set entry: qty=10, uom="Set", rate=2.0, set_part_count=2 -> amount = 10 * 2 * 2.0 = 40.0
			set_entry = work_entry.save_work_entry(
				{
					"entry_type": "Manual",
					"date": "2031-12-02",
					"unit": "Unit - 2",
					"employee": TEST_EMP_1,
					"employee_name": "Set Worker",
					"details": [
						{
							"lot": set_lot,
							"item": self.item,
							"operation": "Packing",
							"uom": "Set",
							"qty": 10,
							"excess_qty": 4,
						}
					],
				},
				submit=1,
				department_scope="finishing",
			)
			self.assertEqual(set_entry["status"], "Submitted")
			self.assertEqual(set_entry["details"][0]["rate"], 2.0)
			self.assertEqual(set_entry["details"][0]["uom_factor"], 2)
			self.assertEqual(set_entry["details"][0]["excess_qty"], 0.0)
			self.assertEqual(set_entry["details"][0]["amount"], 40.0)
			self.assertEqual(set_entry["total_amount"], 40.0)
			self.assertEqual(set_entry["qty_by_uom"], "10 Set")

	def test_cutter_piece_rate_filtering_and_auto_linking(self):
		cut_date = "2031-12-10"
		emp_piece = _ensure_test_employee(
			"00-SD0200201", "00 MURUGAN", designation="CUTTER", employment_type="Piece Rate"
		)
		emp_shift = _ensure_test_employee(
			"00-SD0200202", "00 RAVI SHIFT", designation="HELPER", employment_type="Shift"
		)
		emp_no_type = _ensure_test_employee(
			"00-SD0200204", "00 KUMAR LOCAL", designation="", employment_type=""
		)
		emp_new = _ensure_test_employee(
			"00-SD0200203", "00 SENTHIL", designation="HAND CUTTER", employment_type="Shift"
		)
		emp_inactive = _ensure_test_employee(
			"00-SD0200299", "00 INACTIVE", designation="CUTTER", employment_type="Piece Rate", status="Left"
		)

		# 1. SD YRP Cutter allows linking ANY Active local ERPNext Employee when piece_rate=1
		cutter_shift_linked = frappe.get_doc(
			{
				"doctype": "SD YRP Cutter",
				"cutter": "_TEST-CUTTER-PIECE-SHIFT-EMP",
				"piece_rate": 1,
				"employee": emp_shift,
			}
		).insert(ignore_permissions=True)
		self.assertEqual(cutter_shift_linked.employee, emp_shift)
		self.assertEqual(cutter_shift_linked.employee_name, "00 RAVI SHIFT")

		cutter_notype_linked = frappe.get_doc(
			{
				"doctype": "SD YRP Cutter",
				"cutter": "_TEST-CUTTER-PIECE-NOTYPE-EMP",
				"piece_rate": 1,
				"employee": emp_no_type,
			}
		).insert(ignore_permissions=True)
		self.assertEqual(cutter_notype_linked.employee, emp_no_type)
		self.assertEqual(cutter_notype_linked.employee_name, "00 KUMAR LOCAL")

		frappe.get_doc(
			{
				"doctype": "SD YRP Cutter",
				"cutter": "_TEST-CUTTER-PIECE",
				"piece_rate": 1,
				"employee": emp_piece,
				"employee_name": "00 MURUGAN",
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "SD YRP Cutter",
				"cutter": "_TEST-CUTTER-SHIFT",
				"piece_rate": 0,
				"employee": emp_shift,
				"employee_name": "00 RAVI SHIFT",
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "SD YRP Cutter",
				"cutter": "_TEST-CUTTER-NOT-PIECE",
				"piece_rate": 0,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "SD YRP Cutter",
				"cutter": "_TEST-CUTTER-PIECE-UNLINKED",
				"piece_rate": 1,
			}
		).insert(ignore_permissions=True)

		_create_test_laysheet(cut_date, "_TEST-CUTTER-PIECE", self.lot1, self.item, 90)
		_create_test_laysheet(cut_date, "_TEST-CUTTER-SHIFT", self.lot1, self.item, 140)
		_create_test_laysheet(cut_date, "_TEST-CUTTER-NOT-PIECE", self.lot1, self.item, 75)
		_create_test_laysheet(cut_date, "_TEST-CUTTER-PIECE-UNLINKED", self.lot2, self.item2, 60)

		_create_rate(self.item, "Cutting", 1.5, status="Approved")
		_create_rate(self.item2, "Cutting", 2.0, status="Approved")

		with self.with_roles(["Cutting User"], user=TEST_CUTTING_USER):
			fetched = work_entry.fetch_cutting_production(date=cut_date)
			rows_by_cutter = {r["cutter"]: r for r in fetched["rows"]}

			# 2 & 3. Cutters with piece_rate=0 (both linked shift cutter and unlinked non-piece cutter) are excluded
			self.assertNotIn("_TEST-CUTTER-SHIFT", rows_by_cutter)
			self.assertNotIn("_TEST-CUTTER-NOT-PIECE", rows_by_cutter)

			# 4. Piece-rate cutter (piece_rate=1) auto-populates employee and employee_name
			self.assertIn("_TEST-CUTTER-PIECE", rows_by_cutter)
			self.assertEqual(rows_by_cutter["_TEST-CUTTER-PIECE"]["employee"], emp_piece)
			self.assertEqual(rows_by_cutter["_TEST-CUTTER-PIECE"]["employee_name"], "00 MURUGAN")
			self.assertEqual(rows_by_cutter["_TEST-CUTTER-PIECE"]["rate_info"]["rate"], 1.5)

			# 5. Unlinked piece-rate cutter (piece_rate=1, employee="") is fetched unlinked
			self.assertIn("_TEST-CUTTER-PIECE-UNLINKED", rows_by_cutter)
			self.assertEqual(rows_by_cutter["_TEST-CUTTER-PIECE-UNLINKED"]["employee"], "")
			self.assertEqual(rows_by_cutter["_TEST-CUTTER-PIECE-UNLINKED"]["employee_name"], "")

			# Submitting cutting batch persists mapping on unlinked piece-rate cutter
			work_entry.submit_cutting_batch(
				{
					"date": cut_date,
					"unit": "Unit - 2",
					"rows": [
						{
							"cutter": "_TEST-CUTTER-PIECE-UNLINKED",
							"employee": emp_new,
							"employee_name": f"00 SENTHIL ({emp_new})",
							"lot": self.lot2,
							"item": self.item2,
							"qty": 60,
						}
					],
				}
			)

			persisted = frappe.db.get_value(
				"SD YRP Cutter",
				"_TEST-CUTTER-PIECE-UNLINKED",
				["employee", "employee_name", "piece_rate"],
				as_dict=True,
			)
			self.assertEqual(persisted.employee, emp_new)
			self.assertEqual(persisted.employee_name, "00 SENTHIL")
			self.assertEqual(persisted.piece_rate, 1)

			# Subsequent fetch auto-populates the newly linked cutter
			refetched = work_entry.fetch_cutting_production(date=cut_date)
			refetched_by_cutter = {r["cutter"]: r for r in refetched["rows"]}
			self.assertEqual(refetched_by_cutter["_TEST-CUTTER-PIECE-UNLINKED"]["employee"], emp_new)
			self.assertEqual(refetched_by_cutter["_TEST-CUTTER-PIECE-UNLINKED"]["employee_name"], "00 SENTHIL")

			# 6. search_hr_employees(..., local_all_active=1) returns local Active ERPNext Employees
			# regardless of employment_type or designation
			local_emps = work_entry.search_hr_employees(txt="", local_all_active=1)
			local_emp_ids = {row["name"] for row in local_emps}
			self.assertIn(emp_piece, local_emp_ids)
			self.assertIn(emp_shift, local_emp_ids)
			self.assertIn(emp_no_type, local_emp_ids)
			self.assertNotIn(emp_inactive, local_emp_ids)

	def test_employee_name_auto_resolution_and_suffix_stripping(self):
		emp_id = _ensure_test_employee("SD0200100", "UTHIRAM", designation="IRONER")
		_create_rate(self.item, "Ironing", 3.0, status="Approved")

		with self.with_roles(["Finishing User"], user=TEST_FINISHING_USER):
			# 1. Passing "UTHIRAM (SD0200100)" strips trailing "(SD0200100)"
			e_suffix = work_entry.save_work_entry(
				{
					"entry_type": "Manual",
					"date": "2031-12-15",
					"unit": "Unit - 2",
					"employee": emp_id,
					"employee_name": "UTHIRAM (SD0200100)",
					"details": [{"item": self.item, "operation": "Ironing", "qty": 10}],
				},
				department_scope="finishing",
			)
			self.assertEqual(e_suffix["employee"], emp_id)
			self.assertEqual(e_suffix["employee_name"], "UTHIRAM")

			# 2. Blank employee_name (or equal to employee ID) resolves from Employee master on save & submit
			e_blank = work_entry.save_work_entry(
				{
					"entry_type": "Manual",
					"date": "2031-12-16",
					"unit": "Unit - 2",
					"employee": emp_id,
					"employee_name": "",
					"details": [{"item": self.item, "operation": "Ironing", "qty": 8}],
				},
				submit=1,
				department_scope="finishing",
			)
			self.assertEqual(e_blank["status"], "Submitted")
			self.assertEqual(e_blank["employee_name"], "UTHIRAM")

	def test_fetch_cutting_production_syncs_with_daily_production_report(self):
		post_date = "2031-09-18"
		gen_date = "2031-09-19"

		emp_initial = _ensure_test_employee("00-SD0200301", "00 INITIAL CUTTER", designation="CUTTER")
		emp_updated = _ensure_test_employee("00-SD0200302", "00 UPDATED CUTTER", designation="CUTTER")

		frappe.get_doc(
			{
				"doctype": "SD YRP Cutter",
				"cutter": "_TEST-CUTTER-DPR-MAN-PR",
				"piece_rate": 1,
				"employee": emp_initial,
				"employee_name": "00 INITIAL CUTTER",
			}
		).insert(ignore_permissions=True)

		# 1. Multi-panel LaySheet (Front + Back, 100 each => total_no_of_pieces=200 on LaySheet, DPR garment qty=100)
		#    with posting_date=2031-09-18 and bundle_generated_date=2031-09-19
		ls_manual_pr = _create_test_laysheet(
			gen_date,
			"_TEST-CUTTER-DPR-MAN-PR",
			self.lot1,
			self.item,
			100,
			piece_rate=1,
			panels=("Front", "Back"),
			posting_date=post_date,
			cutting_location="Manual Cutting",
		)
		self.assertEqual(
			frappe.db.get_value("SD YRP Cutting LaySheet", ls_manual_pr, "total_no_of_pieces"),
			200,
		)

		# 2. Machine Cutting piece-rate cutter (Front + Back, 75 each => total_no_of_pieces=150, DPR garment qty=75)
		ls_machine_pr = _create_test_laysheet(
			gen_date,
			"_TEST-CUTTER-DPR-MACH-PR",
			self.lot2,
			self.item2,
			75,
			piece_rate=1,
			panels=("Front", "Back"),
			posting_date=gen_date,
			cutting_location="Machine Cutting",
		)
		self.assertEqual(
			frappe.db.get_value("SD YRP Cutting LaySheet", ls_machine_pr, "total_no_of_pieces"),
			150,
		)

		# 3. Non-piece-rate cutter (piece_rate=0) on Manual Cutting — included in DPR, excluded from Work Entry fetch
		_create_test_laysheet(
			gen_date,
			"_TEST-CUTTER-DPR-SALARIED",
			self.lot1,
			self.item,
			55,
			piece_rate=0,
			panels=("Front", "Back"),
			posting_date=gen_date,
			cutting_location="Manual Cutting",
		)

		# 4. Unprinted WIP LaySheet (status="Bundles Generated") for a piece-rate cutter — excluded from Work Entry fetch (matches DPR Summary)
		_create_test_laysheet(
			gen_date,
			"_TEST-CUTTER-DPR-WIP-PR",
			self.lot1,
			self.item,
			90,
			piece_rate=1,
			panels=("Front", "Back"),
			posting_date=gen_date,
			cutting_location="Manual Cutting",
			status="Bundles Generated",
		)

		_create_rate(self.item, "Cutting", 2.25, status="Approved", uom="Pcs")
		_create_rate(self.item2, "Cutting", 18.0, status="Approved", uom="Dozen")

		# Verify underlying Daily Production Report (only_label_printed=True) includes the 3 Label Printed cutters (100, 75, 55) and excludes unprinted WIP
		with attribute_read_scope():
			dpr_all = build_daily_production_report({"date": gen_date, "location": "", "only_label_printed": True})
		dpr_qty_by_cutter: dict[str, float] = {}
		for grp in dpr_all["report_data"]:
			for irow in grp["items"]:
				c = irow["cutter"]
				dpr_qty_by_cutter[c] = dpr_qty_by_cutter.get(c, 0.0) + flt(irow["total_qty"])
		self.assertEqual(dpr_qty_by_cutter["_TEST-CUTTER-DPR-MAN-PR"], 100.0)
		self.assertEqual(dpr_qty_by_cutter["_TEST-CUTTER-DPR-MACH-PR"], 75.0)
		self.assertEqual(dpr_qty_by_cutter["_TEST-CUTTER-DPR-SALARIED"], 55.0)
		self.assertNotIn("_TEST-CUTTER-DPR-WIP-PR", dpr_qty_by_cutter)

		with self.with_roles(["Cutting User"], user=TEST_CUTTING_USER):
			# A. Posting date (2031-09-18) returns 0 rows and is NOT in available_dates (strict bundle_generated_date)
			fetched_post = work_entry.fetch_cutting_production(date=post_date, location="")
			self.assertEqual(fetched_post["date"], post_date)
			self.assertEqual(fetched_post["rows"], [])
			self.assertNotIn(post_date, fetched_post["available_dates"])
			self.assertIn(gen_date, fetched_post["available_dates"])

			# B. All locations ("") on bundle_generated_date (2031-09-19): returns 100.0 & 75.0 (NOT 200/150), excludes piece_rate=0
			fetched_all = work_entry.fetch_cutting_production(date=gen_date, location="")
			self.assertEqual(fetched_all["date"], gen_date)
			self.assertEqual(fetched_all["location"], "")
			self.assertEqual(fetched_all["cutting_location"], "All locations")
			self.assertEqual(
				fetched_all["report_summary"],
				{
					"bundle_generated": dpr_all["bundle_generated"],
					"label_printed": dpr_all["label_printed"],
					"created": dpr_all["created"],
				},
			)
			all_by_cutter = {r["cutter"]: r for r in fetched_all["rows"]}
			self.assertEqual(set(all_by_cutter.keys()), {"_TEST-CUTTER-DPR-MAN-PR", "_TEST-CUTTER-DPR-MACH-PR"})
			self.assertNotIn("_TEST-CUTTER-DPR-SALARIED", all_by_cutter)
			self.assertEqual(all_by_cutter["_TEST-CUTTER-DPR-MAN-PR"]["qty"], 100.0)
			self.assertEqual(all_by_cutter["_TEST-CUTTER-DPR-MAN-PR"]["laysheets"], [ls_manual_pr])
			self.assertEqual(all_by_cutter["_TEST-CUTTER-DPR-MAN-PR"]["rate_info"]["rate"], 2.25)
			self.assertEqual(all_by_cutter["_TEST-CUTTER-DPR-MAN-PR"]["uom"], "Pcs")
			self.assertEqual(all_by_cutter["_TEST-CUTTER-DPR-MACH-PR"]["qty"], 75.0)
			self.assertEqual(all_by_cutter["_TEST-CUTTER-DPR-MACH-PR"]["laysheets"], [ls_machine_pr])
			self.assertEqual(all_by_cutter["_TEST-CUTTER-DPR-MACH-PR"]["rate_info"]["rate"], 18.0)
			self.assertEqual(all_by_cutter["_TEST-CUTTER-DPR-MACH-PR"]["uom"], "Dozen")

			# C. Manual Cutting location filter ("Manual Cutting" & "Manual" alias)
			for loc_arg in ("Manual Cutting", "Manual"):
				fetched_man = work_entry.fetch_cutting_production(date=gen_date, location=loc_arg)
				self.assertEqual(fetched_man["location"], "Manual Cutting")
				self.assertEqual(fetched_man["cutting_location"], "Manual Cutting")
				self.assertEqual([r["cutter"] for r in fetched_man["rows"]], ["_TEST-CUTTER-DPR-MAN-PR"])
				self.assertEqual(fetched_man["rows"][0]["qty"], 100.0)

			# D. Machine Cutting location filter ("Machine Cutting" & "Machine" alias)
			for loc_arg in ("Machine Cutting", "Machine"):
				fetched_mach = work_entry.fetch_cutting_production(date=gen_date, location=loc_arg)
				self.assertEqual(fetched_mach["location"], "Machine Cutting")
				self.assertEqual(fetched_mach["cutting_location"], "Machine Cutting")
				self.assertEqual([r["cutter"] for r in fetched_mach["rows"]], ["_TEST-CUTTER-DPR-MACH-PR"])
				self.assertEqual(fetched_mach["rows"][0]["qty"], 75.0)

			# E. Changing a cutter's linked employee in submit_cutting_batch updates SD YRP Cutter
			work_entry.submit_cutting_batch(
				{
					"date": gen_date,
					"unit": "Unit - 2",
					"cutting_location": "Manual Cutting",
					"rows": [
						{
							"cutter": "_TEST-CUTTER-DPR-MAN-PR",
							"employee": emp_updated,
							"employee_name": f"00 UPDATED CUTTER ({emp_updated})",
							"lot": self.lot1,
							"item": self.item,
							"uom": "Pcs",
							"qty": 100,
						}
					],
				}
			)
			updated_cutter = frappe.db.get_value(
				"SD YRP Cutter",
				"_TEST-CUTTER-DPR-MAN-PR",
				["employee", "employee_name", "piece_rate"],
				as_dict=True,
			)
			self.assertEqual(updated_cutter.employee, emp_updated)
			self.assertEqual(updated_cutter.employee_name, "00 UPDATED CUTTER")
			self.assertEqual(updated_cutter.piece_rate, 1)

		# F. Real Frappe user session check: Factory Manager & HR Manager succeed even without LaySheet DocPerm
		for role_name, mgr_email in (("Factory Manager", TEST_FACTORY_MGR), ("HR Manager", TEST_HR_MANAGER)):
			if not frappe.db.exists("Role", role_name):
				frappe.get_doc({"doctype": "Role", "role_name": role_name}).insert(ignore_permissions=True)
			mgr_user_doc = frappe.get_doc("User", mgr_email)
			mgr_user_doc.add_roles(role_name)
			try:
				frappe.set_user(mgr_email)
				fetched_mgr = work_entry.fetch_cutting_production(date=gen_date, location="")
				self.assertEqual(
					{r["cutter"]: r["qty"] for r in fetched_mgr["rows"]},
					{"_TEST-CUTTER-DPR-MAN-PR": 100.0, "_TEST-CUTTER-DPR-MACH-PR": 75.0},
				)
			finally:
				frappe.set_user("Administrator")
				mgr_user_doc.reload()
				mgr_user_doc.remove_roles(role_name)

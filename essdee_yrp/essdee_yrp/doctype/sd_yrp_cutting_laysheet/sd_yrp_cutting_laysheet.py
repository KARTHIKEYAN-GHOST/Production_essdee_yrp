import base64
import json
import math
import sys
import time
from secrets import token_bytes as get_random_bytes

import frappe

# Copyright (c) 2024, Essdee and contributors
# For license information, please see license.txt
from frappe import _, bold
from frappe.model.document import Document
from frappe.utils import flt, getdate, now, nowdate
from six import string_types
from yrp import attribute_links as attribute_db
from yrp.attribute_links import value as _attribute_value
from yrp.attribute_values import get_mapping_document
from yrp.utils import get_variant_attr_details, update_if_string_instance
from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import (
	_get_warehouse_for_supplier,
)
from yrp.yrp.doctype.yrp_item.yrp_item import get_or_create_variant, get_parent_item

from essdee_yrp.cutting.cloth_usage import (
	get_actual_cloth_key,
	get_cloth_keys,
	get_plan_cloth_rows,
	recompute_cutting_plan_cloth_usage,
)
from essdee_yrp.cutting.laysheet_manual_items import build_manual_item_details, get_web_manual_items
from essdee_yrp.cutting.parent_adapter import (
	get_completed_incomplete_json,
	get_detail_doc,
	get_parent_context,
	get_parent_ref,
	has_cloth_tracking,
	has_work_order,
	increment_lay_no,
	is_parent_completed,
	save_completed_incomplete_json,
	update_parent_status_on_first_lay,
	validate_parent_status,
)
from essdee_yrp.essdee_yrp.doctype.sd_yrp_cut_bundle_movement_ledger.sd_yrp_cut_bundle_movement_ledger import (
	cancel_cut_bundle_ledger,
	make_cut_bundle_ledger,
)
from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_marker.sd_yrp_cutting_marker import fetch_marker_details
from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import get_dia_attribute
from essdee_yrp.fabric_requirement import get_stich_details, get_stitching_combination
from essdee_yrp.ipd_attribute_links import major_stitching_value
from essdee_yrp.print_helpers import set_attribute_display_values
from essdee_yrp.secondary_uom.ledger import make_sl_entries
from essdee_yrp.time_and_action.cutting_dates import apply_cutting_plan


def get_part_list(ipd_doc):
	return list(
		dict.fromkeys(
			_attribute_value(row.set_item_attribute_value)
			for row in ipd_doc.stiching_item_details
			if _attribute_value(row.set_item_attribute_value)
		)
	)


DEFAULT_PIECE_WEIGHT_TOLERANCE = 0.003


def get_laysheet_piece_weight_tolerance(cls_doc):
	if cls_doc.cutting_plan:
		tolerance = flt(
			frappe.db.get_value("SD YRP Cutting Plan", cls_doc.cutting_plan, "piece_weight_tolerance")
		)
		if not tolerance:
			frappe.throw("Piece Weight Tolerance is not set in the Cutting Plan.")
		return tolerance

	settings = frappe.get_single("SD YRP MRP Settings")
	return flt(settings.piece_weight_tolerance) or DEFAULT_PIECE_WEIGHT_TOLERANCE


def _lock_cutting_laysheet(doc_name):
	frappe.db.sql(
		"SELECT name FROM `tabSD YRP Cutting LaySheet` WHERE name = %s FOR UPDATE",
		(doc_name,),
	)


def _save_laysheet_terminal_transition(doc, *, ignore_permissions=False):
	previous = frappe.flags.get("allow_laysheet_terminal_transition")
	frappe.flags.allow_laysheet_terminal_transition = doc.name
	try:
		doc.save(ignore_permissions=ignore_permissions)
	finally:
		frappe.flags.allow_laysheet_terminal_transition = previous


def _get_active_cutting_grn(doc_name):
	active = frappe.get_all(
		"YRP Goods Received Note",
		filters={"cutting_laysheet": doc_name, "docstatus": ["!=", 2]},
		fields=["name", "docstatus"],
		order_by="creation desc",
		limit=2,
	)
	if len(active) > 1:
		frappe.throw(
			f"Multiple active Goods Received Notes exist against Cutting LaySheet "
			f"{doc_name}: {', '.join(row.name for row in active)}."
		)
	return active[0] if active else None


def _bundle_movement_enabled(cls_doc):
	cancelled = frappe.db.get_single_value("SD YRP MRP Settings", "cut_bundle_cancelled_lot")
	cancelled_lots = {value.strip() for value in (cancelled or "").split(",") if value.strip()}
	return cls_doc.lot not in cancelled_lots and not cls_doc.avoid_bundle_movement


@frappe.whitelist()
def get_piece_weight_tolerance(doc_name):
	cls_doc = frappe.get_doc("SD YRP Cutting LaySheet", doc_name)
	cls_doc.check_permission("read")
	return get_laysheet_piece_weight_tolerance(cls_doc)


class SDYRPCuttingLaySheet(Document):
	def autoname(self):
		self.naming_series = "CLS-.YY..MM.-.{#####}."

	def before_print(self, settings=None):
		set_attribute_display_values(self)

	def onload(self):
		if not self.is_new():
			item_detail = {}
			if self.is_manual_entry:
				item_detail = fetch_manual_item_details(self.cutting_laysheet_manual_items, self.name)
			details = {
				"manual_items": item_detail,
				"cloth_items": self.cutting_laysheet_details,
			}
			self.set_onload("item_details", details)
			self.set_onload("item_accessories", self.cutting_laysheet_accessory_details)
			if self.selected_type:
				items = fetch_marker_details(self.cutting_marker_ratios, self.selected_type)
				details = {
					"cutting_marker_ratios": items,
					"cutting_marker_groups": [],
				}
				self.set_onload("marker_details", details)

	def on_update(self):
		previous = self.get_doc_before_save()
		statuses = {self.status, previous.status if previous else None}
		if self.cutting_plan and "Label Printed" in statuses:
			recompute_cutting_plan_cloth_usage(self.cutting_plan)

	def after_insert(self):
		parent_dt, parent_name = get_parent_ref(self)
		if self.lay_no == 1:
			update_parent_status_on_first_lay(parent_dt, parent_name)
		if parent_dt == "SD YRP Cutting Plan":
			update_cutting_plan_dates(parent_name)
		elif parent_dt == "SD YRP Cutting Order":
			update_cutting_order_dates(parent_name)

	def before_validate(self):
		if not self.is_new():
			db_status = frappe.get_value("SD YRP Cutting LaySheet", self.name, "status")
			transition_allowed = frappe.flags.get("allow_laysheet_terminal_transition") == self.name
			protected_statuses = {"Approval Pending", "Label Printed", "Cancelled"}
			if self.status != db_status and self.status in protected_statuses and not transition_allowed:
				frappe.throw(
					f"Use the approved Cutting LaySheet action to change status "
					f"from {db_status} to {self.status}."
				)
			if db_status == "Cancelled":
				frappe.throw("Can't update a Cancelled Cutting LaySheet")
			# CPM saves accessory moved_weight on Label Printed laysheets, as in
			# production_api. Do not require label reversion for that save.
			if db_status == "Approval Pending" and not transition_allowed:
				frappe.throw("Approve or Cancel before editing an Approval Pending Cutting LaySheet")

		if not self.cutting_plan and not self.cutting_order:
			frappe.throw("Either Cutting Plan or Cutting Order is required")
		self._validate_bulk_editor_lock()

		parent_dt, parent_name = get_parent_ref(self)
		if self.get("cutting_bulk_lay_sheet") and parent_dt == "SD YRP Cutting Plan":
			if frappe.db.get_value("SD YRP Cutting Plan", parent_name, "docstatus") != 1:
				frappe.throw("Cutting Plan was not Submitted")
		else:
			validate_parent_status(parent_dt, parent_name)

		if frappe.flags.in_patch:
			return
		if self.lay_no == 1 and has_work_order(parent_dt, parent_name):
			wo = frappe.get_value("SD YRP Cutting Plan", parent_name, "work_order")
			if wo:
				frappe.db.set_value(
					"YRP Work Order", wo, "start_date", self.posting_date, update_modified=False
				)

		if self.get("item_details"):
			if self.is_manual_entry:
				items = save_manual_item_details(self.item_details, self.name)
				self.set("cutting_laysheet_manual_items", items)
			items = save_item_details(
				self.item_details,
				self.cutting_plan,
				self.calculated_parts,
				self.is_manual_entry,
				cutting_order=self.cutting_order,
			)
			self.set("cutting_laysheet_details", items)

		for item in self.cutting_laysheet_details:
			if item.balance_weight and item.balance_weight >= item.weight:
				frappe.throw(
					f"Row {item.idx}: Balance Weight ({item.balance_weight}) must be less than Weight ({item.weight})"
				)

		if self.get("item_accessory_details"):
			items = save_accessory_details(
				self.item_accessory_details, self.cutting_plan, cutting_order=self.cutting_order
			)
			self.set("cutting_laysheet_accessory_details", items)

		self._validate_cloth_type_dia()

		if not self.is_new():
			db_status = frappe.get_value("SD YRP Cutting LaySheet", self.name, "status")
			if db_status == "Bundles Generated":
				old_details = attribute_db.get_all(
					"SD YRP Cutting LaySheet Detail",
					filters={"parent": self.name},
					fields=["colour", "no_of_bits", "shade", "fabric_type"],
					order_by="idx",
				)
				old_key = sorted(
					[(_attribute_value(d.colour), d.no_of_bits, d.shade, d.fabric_type) for d in old_details]
				)
				new_key = sorted(
					[
						(_attribute_value(item.colour), item.no_of_bits, item.shade, item.fabric_type)
						for item in self.cutting_laysheet_details
					]
				)
				if old_key != new_key:
					self.set("cutting_laysheet_bundles", [])
					self.status = "Completed"

		if self.is_new() and is_parent_completed(parent_dt, parent_name):
			label = "Cutting Plan" if parent_dt == "SD YRP Cutting Plan" else "Cutting Order"
			frappe.throw(f"Select an incompleted {label}")

		cm_doc_data = frappe.get_value(
			"SD YRP Cutting Marker",
			self.cutting_marker,
			["docstatus", "cutting_plan", "cutting_order"],
			as_dict=True,
		)
		if cm_doc_data.docstatus != 1:
			frappe.throw("Select a Submitted Cutting Marker")

		# Validate marker's parent matches laysheet's parent
		if parent_dt == "SD YRP Cutting Plan":
			if cm_doc_data.cutting_plan != self.cutting_plan:
				frappe.throw(f"Select a Cutting Marker which is against {self.cutting_plan}")
		else:
			if cm_doc_data.cutting_order != self.cutting_order:
				frappe.throw(f"Select a Cutting Marker which is against {self.cutting_order}")

		if self.is_new():
			ctx = get_parent_context(parent_dt, parent_name)
			self.item = ctx["item"]
			self.lot = ctx.get("lot")
			self.is_manual_entry = ctx.get("is_manual_entry") or 0
			cut_marker_doc = frappe.get_doc("SD YRP Cutting Marker", self.cutting_marker)
			detail_doc = get_detail_doc(parent_dt, parent_name)
			self.is_set_item = detail_doc.is_set_item
			self.lay_no = ctx["lay_no"] + 1
			self.maximum_no_of_plys = ctx["maximum_no_of_plys"]
			self.maximum_allow_percentage = ctx["maximum_allow_percent"]
			increment_lay_no(parent_dt, parent_name, self.lay_no)

			marker_list = []
			for item in cut_marker_doc.cutting_marker_ratios:
				marker_list.append(
					{
						"size": _attribute_value(item.size),
						"panel": _attribute_value(item.panel),
						"ratio": item.ratio,
					}
				)

			self.set("cutting_marker_ratios", marker_list)
			self.selected_type = cut_marker_doc.selected_type
			self.calculated_parts = cut_marker_doc.calculated_parts
		colours = set()
		total_bits = 0.0
		weight = 0.0
		end_bit_weight = 0.0
		accessory_weight = 0.0
		no_of_rolls = 0
		used_weight = 0.0

		if self.is_manual_entry:
			if len(self.cutting_laysheet_manual_items) > 0 and self.status == "Started":
				self.status = "Completed"

		for item in self.cutting_laysheet_details:
			total_bits += item.effective_bits
			weight += item.weight
			end_bit_weight += item.end_bit_weight
			no_of_rolls += item.no_of_rolls
			used_weight += item.used_weight
			colours.add(_attribute_value(item.colour))

		for item in self.cutting_laysheet_accessory_details:
			accessory_weight += item.weight
			no_of_rolls += item.no_of_rolls
			colours.add(_attribute_value(item.colour))

		sizes = {}
		ratio_sum = 0
		for row in self.cutting_marker_ratios:
			if _attribute_value(row.size) not in sizes:
				ratio_sum += row.ratio
				sizes[_attribute_value(row.size)] = row.ratio

		if weight and self.status == "Started":
			self.status = "Completed"

		items = []
		for colour in colours:
			for item in self.cutting_laysheet_details:
				if _attribute_value(item.colour) == colour:
					items.append(item)
		self.no_of_rolls = no_of_rolls
		self.no_of_bits = total_bits
		self.weight = weight
		self.end_bit_weight = end_bit_weight
		self.accessory_weight = accessory_weight
		self.set_piece_totals(total_bits, ratio_sum, used_weight)
		self.set("cutting_laysheet_details", items)

	def set_piece_totals(self, total_bits, ratio_sum, used_weight):
		self.total_used_weight = used_weight
		if self.is_manual_entry:
			self.total_no_of_pieces = sum(row.quantity for row in self.cutting_laysheet_bundles)
		else:
			self.total_no_of_pieces = total_bits * ratio_sum
		self.piece_weight = used_weight / self.total_no_of_pieces if self.total_no_of_pieces else 0

	def _validate_bulk_editor_lock(self):
		if (
			not self.get("cutting_bulk_lay_sheet")
			or self.is_new()
			or self.status == "Label Printed"
			or not (self.get("item_details") or self.get("item_accessory_details"))
		):
			return
		lot_transfer = frappe.db.get_value(
			"SD YRP Cutting Bulk Lay Sheet Detail",
			{
				"parent": self.get("cutting_bulk_lay_sheet"),
				"cutting_laysheet": self.name,
			},
			"lot_transfer",
		)
		if lot_transfer and frappe.db.get_value("SD YRP Lot Transfer", lot_transfer, "docstatus") != 2:
			frappe.throw(
				f"Lay Sheet {self.name} cannot be edited after Lot Transfer {lot_transfer} is created"
			)

	def _validate_cloth_type_dia(self):
		cloth_type_dia_map = self._get_cloth_type_dia_map()
		if not cloth_type_dia_map:
			return
		for table_name, label in [
			("cutting_laysheet_details", "Cloth Detail"),
			("cutting_laysheet_accessory_details", "Accessory Detail"),
		]:
			for row in self.get(table_name) or []:
				ct = row.get("cloth_type")
				d = _attribute_value(row.get("dia"))
				if ct and d and ct in cloth_type_dia_map:
					valid_dias = cloth_type_dia_map[ct]
					if valid_dias and d not in valid_dias:
						frappe.throw(
							f"{label} Row {row.idx}: Dia <b>{d}</b> is not valid for Cloth Type <b>{ct}</b>. "
							f"Valid dias: {', '.join(valid_dias)}"
						)

	def _get_cloth_type_dia_map(self):
		if self.cutting_order:
			co_doc = frappe.get_doc("SD YRP Cutting Order", self.cutting_order)
			cod = frappe.get_cached_doc("SD YRP Cutting Order Detail", co_doc.cutting_order_detail)
			cloth_data = json.loads(cod.cloth_detail_json or "[]")
			cloth_type_dia_map = {}
			for row in cloth_data:
				if row.get("name1"):
					cloth_type_dia_map[row["name1"]] = _attribute_value(row.get("dia", []))
			return cloth_type_dia_map
		elif self.cutting_plan:
			doc = frappe.get_doc("SD YRP Cutting Plan", self.cutting_plan)
			cloth_type_dia_map = {}
			for item in doc.cutting_plan_cloth_details:
				cloth_type_dia_map.setdefault(item.cloth_type, [])
				if _attribute_value(item.dia) not in cloth_type_dia_map[item.cloth_type]:
					cloth_type_dia_map[item.cloth_type].append(_attribute_value(item.dia))
			return cloth_type_dia_map
		return {}


def fetch_manual_item_details(manual_items, cutting_laysheet):
	grouped_items = get_grouped_items(manual_items, cutting_laysheet)
	manual_items = {}
	idx = 0
	for items in grouped_items:
		manual_items[idx] = {}
		manual_items[idx]["colour"] = _attribute_value(items[0].colour)
		manual_items[idx]["major_colour"] = items[0].major_colour
		manual_items[idx]["shade"] = items[0].shade
		manual_items[idx]["quantity"] = items[0].quantity
		manual_items[idx]["manual_index"] = idx
		for item in items:
			manual_items[idx][_attribute_value(item.size)] = item.multiplier
		set_combination = update_if_string_instance(items[0].set_combination)
		for key in set_combination:
			manual_items[idx][key] = set_combination[key]
		idx += 1
	return manual_items


def get_grouped_items(manual_items, cutting_laysheet):
	primary_values = get_primary_values(cutting_laysheet)
	group_size = len(primary_values)
	if group_size == 0:
		return []
	grouped_items = [manual_items[i : i + group_size] for i in range(0, len(manual_items), group_size)]
	return grouped_items


def save_item_details(items, cutting_plan, calculated_parts, is_manual_entry, cutting_order=None):
	items = update_if_string_instance(items)
	items = items["cloth_items"]
	if calculated_parts:
		panels = calculated_parts.split(",")
		panels = [panel.strip() for panel in panels]
	if cutting_order:
		parent_dt, parent_name = "SD YRP Cutting Order", cutting_order
	else:
		parent_dt, parent_name = "SD YRP Cutting Plan", cutting_plan
	ipd_doc = get_detail_doc(parent_dt, parent_name)
	is_co = parent_dt == "SD YRP Cutting Order"
	cloth_combination = None
	add_pack_attr = False
	if not is_co:
		cloth_combination, add_pack_attr = get_combined_combination(ipd_doc)
	item_list = []
	for item in items:
		attributes = {}
		attributes[ipd_doc.packing_attribute] = _attribute_value(item["colour"])
		attributes[get_dia_attribute()] = _attribute_value(item["dia"])
		cloth_name = None
		variant = None
		if not is_co:
			for cloth in ipd_doc.cloth_detail:
				if cloth.name1 == item["cloth_type"]:
					cloth_name = cloth.cloth
					break
			variant = get_or_create_variant(cloth_name, attributes)
			if not is_manual_entry:
				for panel in panels:
					d = {
						ipd_doc.stiching_attribute: panel,
						"Dia": _attribute_value(item["dia"]),
						"Cloth": item["cloth_type"],
					}
					if add_pack_attr:
						d[ipd_doc.packing_attribute] = _attribute_value(item["colour"])

					key = tuple(sorted(d.items()))
					if key not in cloth_combination:
						frappe.throw(
							f"{panel} is not mentioned with {item['cloth_type']}-{_attribute_value(item['dia'])}"
						)

		effective_bits = item.get("no_of_bits") or 0
		if item["fabric_type"] == "Tubler":
			effective_bits = effective_bits * 2
		item_list.append(
			{
				"cloth_item_variant": variant,
				"cloth_type": item["cloth_type"],
				"colour": _attribute_value(item["colour"]),
				"dia": _attribute_value(item["dia"]),
				"shade": item["shade"],
				"weight": item["weight"],
				"actual_dia": _attribute_value(item["actual_dia"]),
				"no_of_rolls": item.get("no_of_rolls") or 0,
				"no_of_bits": item.get("no_of_bits") or 0,
				"effective_bits": effective_bits,
				"end_bit_weight": item.get("end_bit_weight") or 0,
				"comments": item.get("comments", None),
				"fabric_type": item["fabric_type"],
				"used_weight": item.get("used_weight", 0),
				"balance_weight": item.get("balance_weight", 0),
				"items_json": item["items_json"]
				if item.get("items_json") and len(item["items_json"]) > 0
				else {},
				"set_combination": item["set_combination"]
				if item.get("set_combination") and len(item["set_combination"]) > 0
				else {},
			}
		)
	return item_list


def save_manual_item_details(items, cutting_laysheet):
	items = update_if_string_instance(items)
	items = items["manual_items"]
	primary_values = get_primary_values(cutting_laysheet)
	manual_items = []
	for _key, detail in items.items():
		d_list = []
		for pv in primary_values:
			d_list.append(
				{
					"colour": _attribute_value(detail["colour"]),
					"major_colour": detail["major_colour"],
					"shade": detail["shade"],
					"multiplier": int(detail[pv]),
					"size": pv,
					"quantity": int(detail["quantity"]),
				}
			)
		del detail["colour"]
		del detail["shade"]
		del detail["quantity"]
		del detail["manual_index"]
		for pv in primary_values:
			del detail[pv]
		for d in d_list:
			x = {"set_combination": detail}
			d.update(x)
			manual_items.append(d)
	return manual_items


def save_accessory_details(items, cutting_plan, cutting_order=None):
	items = update_if_string_instance(items)
	if cutting_order:
		parent_dt, parent_name = "SD YRP Cutting Order", cutting_order
	else:
		parent_dt, parent_name = "SD YRP Cutting Plan", cutting_plan
	ipd_doc = get_detail_doc(parent_dt, parent_name)
	is_co = parent_dt == "SD YRP Cutting Order"
	item_list = []
	for item in items:
		attributes = {}
		attributes[ipd_doc.packing_attribute] = _attribute_value(item["colour"])
		attributes[get_dia_attribute()] = _attribute_value(item["dia"])
		cloth_name = None
		variant = None
		if not is_co:
			for cloth in ipd_doc.cloth_detail:
				if cloth.name1 == item["cloth_type"]:
					cloth_name = cloth.cloth
					break
			variant = get_or_create_variant(cloth_name, attributes)
		item_list.append(
			{
				"accessory": item["accessory"],
				"cloth_item_variant": variant,
				"cloth_item": cloth_name,
				"cloth_type": item["cloth_type"],
				"actual_dia": _attribute_value(item["actual_dia"]),
				"colour": _attribute_value(item["colour"]),
				"dia": _attribute_value(item["dia"]),
				"shade": item["shade"],
				"weight": item["weight"],
				"no_of_rolls": item["no_of_rolls"],
				"moved_weight": item.get("moved_weight", 0),
			}
		)
	return item_list


def get_combined_combination(ipd_doc):
	cutting_items_json = update_if_string_instance(ipd_doc.cutting_items_json)
	cutting_cloths_json = update_if_string_instance(ipd_doc.cutting_cloths_json)
	cutting_attrs = [attr.attribute for attr in ipd_doc.cutting_attributes]
	cloths_attrs = [attr.attribute for attr in ipd_doc.cloth_attributes]
	add_pack_attr = False
	if ipd_doc.packing_attribute in cutting_attrs or ipd_doc.packing_attribute in cloths_attrs:
		add_pack_attr = True

	cutting_items = cutting_items_json["items"]
	cutting_cloths = cutting_cloths_json["items"]
	combination = {}
	if ipd_doc.stiching_attribute in cutting_attrs or ipd_doc.stiching_attribute in cloths_attrs:
		for row1 in cutting_items:
			for row2 in cutting_cloths:
				row1.update(row2)
				d = {
					ipd_doc.stiching_attribute: row1[ipd_doc.stiching_attribute],
					"Dia": row1["Dia"],
					"Cloth": row1["Cloth"],
				}
				if add_pack_attr and row1.get(ipd_doc.packing_attribute):
					d[ipd_doc.packing_attribute] = row1[ipd_doc.packing_attribute]

				key = tuple(sorted(d.items()))
				combination[key] = None
	else:
		for row1 in cutting_items:
			for row2 in cutting_cloths:
				row1.update(row2)
				for row in ipd_doc.stiching_item_details:
					d = {
						ipd_doc.stiching_attribute: _attribute_value(row.stiching_attribute_value),
						"Dia": row1["Dia"],
						"Cloth": row1["Cloth"],
					}
					if add_pack_attr and row1.get(ipd_doc.packing_attribute):
						d[ipd_doc.packing_attribute] = row1[ipd_doc.packing_attribute]
					key = tuple(sorted(d.items()))
					combination[key] = None
	return combination, add_pack_attr


@frappe.whitelist()
def get_select_attributes(cutting_plan=None, cutting_order=None):
	parent_dt = "SD YRP Cutting Order" if cutting_order else "SD YRP Cutting Plan"
	frappe.get_doc(parent_dt, cutting_order or cutting_plan).check_permission("read")
	if cutting_order:
		co_doc = frappe.get_doc("SD YRP Cutting Order", cutting_order)
		cod = frappe.get_cached_doc("SD YRP Cutting Order Detail", co_doc.cutting_order_detail)
		colour = set()
		for row in cod.attribute_values:
			colour.add(_attribute_value(row.attribute_value))
		cloth_type = set()
		dia = set()
		cloth_type_dia_map = {}
		cloth_data = json.loads(cod.cloth_detail_json or "[]")
		for row in cloth_data:
			if row.get("name1"):
				cloth_type.add(row["name1"])
				cloth_type_dia_map[row["name1"]] = _attribute_value(row.get("dia", []))
			for d in _attribute_value(row.get("dia", [])):
				dia.add(d)
		part = []
		if cod.is_set_item:
			part = list({_attribute_value(row.set_item_attribute_value) for row in cod.stiching_item_details})
		return {
			"cloth_type": cloth_type,
			"colour": colour,
			"dia": dia,
			"part": part,
			"cloth_type_dia_map": cloth_type_dia_map,
		}
	doc = frappe.get_doc("SD YRP Cutting Plan", cutting_plan)
	cloth_type = set()
	colour = set()
	dia = set()
	part = []

	ipd_doc = frappe.get_doc("YRP Item Production Detail", doc.production_detail)
	if ipd_doc.is_set_item:
		part = get_part_list(ipd_doc)

	cloth_type_dia_map = {}
	for item in doc.cutting_plan_cloth_details:
		cloth_type.add(item.cloth_type)
		colour.add(_attribute_value(item.colour))
		dia.add(_attribute_value(item.dia))
		cloth_type_dia_map.setdefault(item.cloth_type, [])
		if _attribute_value(item.dia) not in cloth_type_dia_map[item.cloth_type]:
			cloth_type_dia_map[item.cloth_type].append(_attribute_value(item.dia))
	return {
		"cloth_type": cloth_type,
		"colour": colour,
		"dia": dia,
		"part": part,
		"cloth_type_dia_map": cloth_type_dia_map,
	}


@frappe.whitelist()
def get_parts(cutting_marker):
	doc = frappe.get_doc("SD YRP Cutting Marker", cutting_marker)
	doc.check_permission("read")
	panel_list = []
	idx = 1
	if doc.version and doc.version == "V3" and len(doc.cutting_marker_groups) > 0:
		for row in doc.cutting_marker_groups:
			group = row.group_panels.split(",")
			for panel in group:
				panel_list.append({"part": panel, "value": idx})
			idx += 1
	else:
		panels = doc.calculated_parts.split(",")
		for panel in panels:
			panel_list.append({"part": panel, "value": idx})
			idx += 1
	return panel_list


def _attribute_row(row, fields, *, include_item_identity=False):
	as_dict = getattr(row, "as_dict", None)
	result = as_dict() if callable(as_dict) else dict(row)
	for fieldname in fields:
		if result.get(fieldname):
			result[fieldname] = _attribute_value(result[fieldname])
	if include_item_identity:
		variant = result.get("cloth_item_variant")
		result["item"] = (
			result.get("cloth_item")
			or result.get("item")
			or (frappe.db.get_value("Item", variant, "variant_of") if variant else None)
			or variant
		)
	return result


def _web_laysheet_parent(cutting_plan=None, cutting_order=None):
	if cutting_order:
		doc = frappe.get_doc("SD YRP Cutting Order", cutting_order)
		return doc, "SD YRP Cutting Order", cutting_order, "cutting_order"
	if cutting_plan:
		doc = frappe.get_doc("SD YRP Cutting Plan", cutting_plan)
		return doc, "SD YRP Cutting Plan", cutting_plan, "cutting_plan"
	frappe.throw("Cutting Plan or Cutting Order is required")


def _web_parent_accepts_laysheet(parent_doc, parent_field):
	if parent_doc.docstatus != 1:
		return False
	if parent_field == "cutting_plan":
		return parent_doc.cp_status not in ("Planned", "Completed")
	return parent_doc.co_status != "Completed"


@frappe.whitelist()
def get_web_laysheet(cutting_plan=None, cutting_laysheet=None, cutting_order=None):
	from essdee_yrp.print_registry import get_document_print_formats

	parent_doc, parent_dt, parent_name, parent_field = _web_laysheet_parent(cutting_plan, cutting_order)
	parent_doc.check_permission("read")
	doc = frappe.get_doc("SD YRP Cutting LaySheet", cutting_laysheet)
	doc.check_permission("read")
	if doc.get(parent_field) != parent_name:
		frappe.throw(f"This Cutting LaySheet does not belong to the selected {parent_dt}")

	details = {
		fieldname: doc.get(fieldname)
		for fieldname in (
			"name",
			"docstatus",
			"modified",
			"cutting_plan",
			"cutting_order",
			"lot",
			"cutting_marker",
			"marker_name",
			"item",
			"lay_no",
			"length",
			"width",
			"cutting_spreader",
			"cutter",
			"maximum_no_of_plys",
			"maximum_allow_percentage",
			"start_datetime",
			"end_datetime",
			"posting_date",
			"posting_time",
			"bundle_generated_date",
			"printed_time",
			"status",
			"approved_by",
			"no_of_rolls",
			"weight",
			"accessory_weight",
			"required_pcs_weight",
			"total_no_of_pieces",
			"no_of_bits",
			"end_bit_weight",
			"total_used_weight",
			"piece_weight",
			"goods_received_note",
			"calculated_parts",
			"selected_type",
			"reverted",
			"is_manual_entry",
			"is_set_item",
		)
	}
	details["ratios"] = fetch_marker_details(doc.cutting_marker_ratios, doc.selected_type)
	details["cloth_details"] = [
		_attribute_row(row, ("colour", "dia", "actual_dia"), include_item_identity=True)
		for row in doc.cutting_laysheet_details
	]
	details["accessory_details"] = [
		_attribute_row(row, ("colour", "dia", "actual_dia"), include_item_identity=True)
		for row in doc.cutting_laysheet_accessory_details
	]
	details["bundles"] = [
		_attribute_row(row, ("size", "colour")) for row in doc.cutting_laysheet_bundles
	]
	details["print_formats"] = get_document_print_formats(doc)
	if doc.is_manual_entry:
		sizes = get_primary_values(doc.name)
		details["sizes"] = sizes
		details["manual_items"] = get_web_manual_items(
			fetch_manual_item_details(doc.cutting_laysheet_manual_items, doc.name), sizes
		)

	can_write = bool(frappe.has_permission(doc.doctype, "write", doc=doc))
	can_print = bool(frappe.has_permission(doc.doctype, "print", doc=doc))
	has_details = bool(doc.cutting_laysheet_details) or bool(doc.is_manual_entry)
	can_generate = bool(
		can_write
		and doc.status in ("Completed", "Bundles Generated")
		and has_details
		and (not doc.bundle_generated_date or getdate(doc.bundle_generated_date) == getdate(nowdate()))
	)
	roles = set(frappe.get_roles())
	can_edit_details = bool(
		can_write and doc.docstatus != 2 and doc.status not in ("Approval Pending", "Label Printed", "Cancelled")
	)
	details["permissions"] = {
		"can_write": can_write,
		"can_edit_details": can_edit_details,
		"can_generate": can_generate,
		"can_print_labels": bool(
			can_write
			and doc.status == "Bundles Generated"
			and doc.cutting_laysheet_bundles
			and not doc.goods_received_note
		),
		"can_approve": bool(doc.status == "Approval Pending" and can_approve_grammage()),
		"can_cancel": bool(can_write and doc.status != "Cancelled" and "System Manager" in roles),
		"can_revert_labels": bool(
			can_write and doc.status == "Label Printed" and "System Manager" in roles
		),
		"can_restore_labels": bool(
			can_write
			and doc.status == "Bundles Generated"
			and doc.reverted
			and "System Manager" in roles
		),
		"can_print_movement_chart": bool(
			can_print and doc.status in ("Bundles Generated", "Label Printed")
		),
		"can_print_laysheet": bool(can_print and doc.status != "Cancelled"),
	}
	if can_edit_details:
		attributes = get_select_attributes(cutting_plan=cutting_plan, cutting_order=cutting_order)
		details["editor"] = {
			"attributes": {
				"cloth_type": sorted(attributes.get("cloth_type") or []),
				"colour": sorted(attributes.get("colour") or []),
				"dia": sorted(attributes.get("dia") or []),
				"part": sorted(attributes.get("part") or []),
				"cloth_type_dia_map": attributes.get("cloth_type_dia_map") or {},
			},
			"accessories": get_cloth_accessories(cutting_plan=cutting_plan, cutting_order=cutting_order),
		}
	return details


@frappe.whitelist()
def create_web_laysheet(cutting_plan=None, values=None, cutting_order=None):
	"""Create the LaySheet shell used by a Cutting parent web popup."""
	parent_doc, parent_dt, parent_name, parent_field = _web_laysheet_parent(cutting_plan, cutting_order)
	parent_doc.check_permission("read")
	frappe.has_permission("SD YRP Cutting LaySheet", "create", throw=True)
	if not _web_parent_accepts_laysheet(parent_doc, parent_field):
		frappe.throw(f"The {parent_dt} is not available for a new Lay Sheet")

	values = frappe.parse_json(values) if isinstance(values, string_types) else values
	values = values or {}
	marker_name = values.get("cutting_marker")
	if not marker_name:
		frappe.throw("Select a Cutting Marker")

	marker_doc = frappe.get_doc("SD YRP Cutting Marker", marker_name)
	marker_doc.check_permission("read")
	if marker_doc.docstatus != 1 or marker_doc.get(parent_field) != parent_name:
		frappe.throw(f"Select a submitted Cutting Marker against this {parent_dt}")

	for doctype, fieldname, label in (
		("SD YRP Cutting Spreader", "cutting_spreader", "Cutting Spreader"),
		("SD YRP Cutter", "cutter", "Cutter"),
	):
		name = values.get(fieldname)
		if not name:
			frappe.throw(f"Select {label}")
		linked_doc = frappe.get_doc(doctype, name)
		linked_doc.check_permission("read")

	doc = frappe.new_doc("SD YRP Cutting LaySheet")
	doc.set(parent_field, parent_name)
	doc.cutting_marker = marker_doc.name
	doc.marker_name = marker_doc.marker_name
	doc.length = marker_doc.length
	doc.width = marker_doc.width
	doc.required_pcs_weight = marker_doc.required_piece_weight
	doc.cutting_spreader = values.get("cutting_spreader")
	doc.cutter = values.get("cutter")
	doc.insert()
	return get_web_laysheet(cutting_plan, doc.name, cutting_order=cutting_order)


@frappe.whitelist()
def save_web_laysheet_details(
	cutting_plan=None,
	cutting_laysheet=None,
	cloth_details=None,
	accessory_details=None,
	modified=None,
	cutting_order=None,
	manual_items=None,
):
	"""Save the popup's cloth, accessory and manual bundle editors through normal LaySheet validation."""
	parent_doc, parent_dt, parent_name, parent_field = _web_laysheet_parent(cutting_plan, cutting_order)
	parent_doc.check_permission("read")
	doc = frappe.get_doc("SD YRP Cutting LaySheet", cutting_laysheet)
	doc.check_permission("write")
	if doc.get(parent_field) != parent_name:
		frappe.throw(f"This Cutting LaySheet does not belong to the selected {parent_dt}")
	if doc.docstatus == 2 or doc.status in ("Approval Pending", "Label Printed", "Cancelled"):
		frappe.throw(f"Cloth details cannot be changed while the Lay Sheet is {doc.status}")
	cloth_details = frappe.parse_json(cloth_details) if isinstance(cloth_details, string_types) else cloth_details
	accessory_details = (
		frappe.parse_json(accessory_details)
		if isinstance(accessory_details, string_types)
		else accessory_details
	)
	cloth_details = cloth_details or []
	accessory_details = accessory_details or []
	if not isinstance(cloth_details, list) or not isinstance(accessory_details, list):
		frappe.throw("Cloth and accessory details must be row lists")

	_lock_cutting_laysheet(doc.name)
	doc.reload()
	if modified and str(doc.modified) != str(modified):
		frappe.throw("This Lay Sheet changed after it was opened. Reload it and try again.")
	doc.item_details = {
		"cloth_items": cloth_details,
		"manual_items": get_web_manual_item_details(doc, manual_items, cutting_plan, cutting_order),
	}
	if accessory_details:
		doc.item_accessory_details = accessory_details
	else:
		# before_validate intentionally ignores a falsy pseudo-field. Clear the
		# child table explicitly so deleting the final accessory row is persisted.
		doc.set("cutting_laysheet_accessory_details", [])
		doc.item_accessory_details = None
	doc.save()
	return get_web_laysheet(cutting_plan, doc.name, cutting_order=cutting_order)


def get_web_manual_item_details(doc, manual_items, cutting_plan=None, cutting_order=None):
	"""Manual bundle rows to save: the posted rows, or the stored ones when none were posted."""
	manual_items = frappe.parse_json(manual_items) if isinstance(manual_items, string_types) else manual_items
	if manual_items is None:
		if not doc.is_manual_entry:
			return {}
		return fetch_manual_item_details(doc.cutting_laysheet_manual_items, doc.name)
	if not doc.is_manual_entry:
		frappe.throw("Bundle entries can be entered only on a Manual Entry Cutting LaySheet")
	colours = get_select_attributes(cutting_plan=cutting_plan, cutting_order=cutting_order)["colour"]
	set_fields = {}

	def get_set_fields(colour):
		if colour not in set_fields:
			set_fields[colour] = get_input_fields(doc.cutting_marker, colour, {"colour": sorted(colours)})[
				"input_fields"
			]
		return set_fields[colour]

	return build_manual_item_details(
		manual_items, get_primary_values(doc.name), colours, doc.is_set_item, get_set_fields
	)


def validate_cutting_plan_cloth_balance(laysheet_doc, cutting_plan):
	"""Check the plan can absorb this LaySheet's cloth; usage is persisted only at label print."""
	cp_doc = frappe.get_doc("SD YRP Cutting Plan", cutting_plan)
	cloth_keys = get_cloth_keys(cp_doc.cutting_plan_cloth_details)
	cloth = {}
	for row in laysheet_doc.cutting_laysheet_details:
		key = get_actual_cloth_key(cloth_keys, row.colour, row.cloth_type, row.actual_dia)
		cloth[key] = cloth.get(key, 0) + flt(row.used_weight)
	for row in laysheet_doc.cutting_laysheet_accessory_details:
		key = get_actual_cloth_key(cloth_keys, row.colour, row.cloth_type, row.actual_dia)
		cloth[key] = cloth.get(key, 0) + flt(row.weight)

	for row in cp_doc.cutting_plan_cloth_details:
		key = (_attribute_value(row.colour), row.cloth_type, _attribute_value(row.dia))
		if key in cloth and flt(row.weight - row.used_weight - cloth[key], 3) < 0:
			frappe.throw(
				f"{bold(_attribute_value(row.dia))} {bold(_attribute_value(row.colour))}, {bold(row.cloth_type)} "
				"was used more than the received weight"
			)


@frappe.whitelist()
def get_cut_sheet_data(
	doc_name,
	cutting_marker,
	laysheet_details,
	manual_item_details,
	items,
	max_plys: int,
	maximum_allow: int,
	bundle_generated_date,
):
	doc = frappe.get_doc("SD YRP Cutting LaySheet", doc_name)
	doc.check_permission("write")
	if doc.status not in ("Completed", "Bundles Generated"):
		frappe.throw(
			f"Bundles can only be generated for a Completed or Bundles Generated "
			f"Cutting LaySheet, not {doc.status}."
		)
	if cutting_marker != doc.cutting_marker:
		frappe.throw("The Cutting Marker does not match this Cutting LaySheet")
	if not bundle_generated_date:
		frappe.throw("Bundle Generated Date is required")
	bundle_generated_date = getdate(bundle_generated_date)

	items = update_if_string_instance(items)
	items_combined = {}
	for item in items:
		if items_combined.get(item["value"]):
			items_combined[item["value"]].append(_attribute_value(item["part"]))
		else:
			items_combined[item["value"]] = [_attribute_value(item["part"])]
	items = []
	for _value, arr in items_combined.items():
		arr.sort()
		items.append(",".join(arr))

	# Bundle quantities come from the saved LaySheet. Browser arguments remain
	# in the signature for compatibility but are never authoritative.
	del laysheet_details, manual_item_details
	item_details = [row.as_dict() for row in doc.cutting_laysheet_details]
	manual_details = [row.as_dict() for row in doc.cutting_laysheet_manual_items]
	maximum_plys = max_plys + (max_plys / 100) * maximum_allow
	bundle_no = 0
	cm_doc = frappe.get_doc("SD YRP Cutting Marker", cutting_marker)
	grouped_items = []
	group_length = {}
	if cm_doc.version and cm_doc.version == "V3":
		for row in cm_doc.cutting_marker_groups:
			grouped_items.append(row.group_panels)
			grp_panels = row.group_panels.split(",")
			if len(grp_panels) > 1:
				final_check = False
				for item in items:
					check = True
					p = item.split(",")
					for panel in grp_panels:
						if panel not in p:
							check = False
					if check:
						group_length[item] = len(grp_panels)
						final_check = True
				if not final_check:
					frappe.throw("Make the Group Correctly")
			else:
				group_length[row.group_panels] = 1
				for item in items:
					if item not in group_length:
						group_length[item] = 1

	check_ratio_parts(items_combined, cm_doc.cutting_marker_ratios)
	cut_sheet_data = []
	if cm_doc.is_manual_entry:
		bundle_no = 1
		cut_sheet_data = []
		colours = []
		for item in item_details:
			colours.append(_attribute_value(item["colour"]))

		for item in manual_details:
			if item["multiplier"] == 0:
				continue
			if _attribute_value(item["colour"]) not in colours:
				frappe.throw(f"There is no detail for Colour {_attribute_value(item['colour'])}")

			for part_value in items:
				bundle_count = item["multiplier"]
				for _i in range(bundle_count):
					qty = item["quantity"]
					d = get_cut_sheet_dict(
						_attribute_value(item["size"]),
						_attribute_value(item["colour"]),
						item["shade"],
						part_value,
						qty,
						bundle_no,
						item.get("set_combination", {}),
					)
					cut_sheet_data.append(d)
					bundle_no += 1
	else:
		for item in item_details:
			if item["effective_bits"] == 0:
				continue
			effective_bits = item["effective_bits"]
			first_size = None
			last_size = None
			calc_panels = []
			for cm_item in cm_doc.cutting_marker_ratios:
				first_size = _attribute_value(cm_item.size)
				markCount = cm_item.ratio
				no_of_marks = int(markCount)
				check = False
				if markCount != no_of_marks:
					check = True
					if item["effective_bits"] % 2 == 1:
						frappe.throw(f"You cannot divide this lay by 2 (effective bits = {effective_bits})")

				if no_of_marks == 0:
					if markCount > 0:
						if first_size != last_size:
							last_size = _attribute_value(cm_item.size)
							calc_panels = []
							bundle_no = bundle_no + 1

						qty = markCount * effective_bits
						for part_value in items:
							parts = part_value.split(",")
							start = True
							for part in parts:
								if part in calc_panels:
									start = False
									break
								else:
									calc_panels.append(part)
							if start:
								d = get_cut_sheet_dict(
									_attribute_value(cm_item.size),
									_attribute_value(item["colour"]),
									item["shade"],
									part_value,
									qty,
									bundle_no,
									item.get("set_combination", {}),
								)
								cut_sheet_data.append(d)
				else:
					max_grouping = int(maximum_plys / effective_bits)
					if max_grouping == 0:
						frappe.msgprint("Max number of Plys should not be less than No of Bits")
						return
					total_bundles = math.ceil(no_of_marks / max_grouping)
					avg_grouping = no_of_marks / total_bundles
					minimum = math.floor(avg_grouping)
					maximum = math.ceil(avg_grouping)
					maximum_count = no_of_marks - (total_bundles * minimum)
					minimum_count = total_bundles - maximum_count

					temp = bundle_no
					if first_size != last_size:
						last_size = _attribute_value(cm_item.size)
						calc_panels = []

					for part_value in items:
						parts = part_value.split(",")
						start = True
						for part in parts:
							if part in calc_panels:
								start = False
								break
							else:
								calc_panels.append(part)
						if start:
							bundle_no = temp
							update = True
							for j in range(maximum_count):
								bundle_no = bundle_no + 1
								qty = maximum * effective_bits
								if cm_doc.version and cm_doc.version == "V3":
									qty = qty / group_length[part_value]
								last_balance = 0
								if minimum_count == 0 and check and j == maximum_count - 1:
									x = qty + effective_bits / 2
									update = False
									if x > maximum_plys:
										last_balance = effective_bits / 2
									else:
										qty = qty + effective_bits / 2
								d = get_cut_sheet_dict(
									_attribute_value(cm_item.size),
									_attribute_value(item["colour"]),
									item["shade"],
									part_value,
									qty,
									bundle_no,
									item.get("set_combination", {}),
								)
								cut_sheet_data.append(d)

								if last_balance > 0:
									bundle_no = bundle_no + 1
									d = get_cut_sheet_dict(
										_attribute_value(cm_item.size),
										_attribute_value(item["colour"]),
										item["shade"],
										part_value,
										last_balance,
										bundle_no,
										item.get("set_combination", {}),
									)
									cut_sheet_data.append(d)

							for j in range(minimum_count):
								bundle_no = bundle_no + 1
								qty = minimum * effective_bits
								if cm_doc.version and cm_doc.version == "V3":
									qty = qty / group_length[part_value]
								last_balance = 0
								if check and j == minimum_count - 1:
									x = qty + effective_bits / 2
									update = False
									if x > maximum_plys:
										last_balance = effective_bits / 2
									else:
										qty = qty + effective_bits / 2

								d = get_cut_sheet_dict(
									_attribute_value(cm_item.size),
									_attribute_value(item["colour"]),
									item["shade"],
									part_value,
									qty,
									bundle_no,
									item.get("set_combination", {}),
								)
								cut_sheet_data.append(d)
								if last_balance > 0:
									bundle_no = bundle_no + 1
									d = get_cut_sheet_dict(
										_attribute_value(cm_item.size),
										_attribute_value(item["colour"]),
										item["shade"],
										part_value,
										last_balance,
										bundle_no,
										item.get("set_combination", {}),
									)
									cut_sheet_data.append(d)

							if update and check:
								bundle_no = bundle_no + 1
								d = get_cut_sheet_dict(
									_attribute_value(cm_item.size),
									_attribute_value(item["colour"]),
									item["shade"],
									part_value,
									effective_bits / 2,
									bundle_no,
									item.get("set_combination", {}),
								)
								cut_sheet_data.append(d)
				temp = bundle_no

	from operator import itemgetter

	cut_sheet_data = sorted(cut_sheet_data, key=itemgetter("bundle_no"))

	doc.maximum_no_of_plys = max_plys
	doc.maximum_allow_percentage = maximum_allow
	doc.status = "Bundles Generated"
	doc.set("cutting_laysheet_bundles", cut_sheet_data)
	doc.bundle_generated_date = bundle_generated_date
	doc.save()

	parent_dt, parent_name = get_parent_ref(doc)
	if has_cloth_tracking(parent_dt) and not doc.get("cutting_bulk_lay_sheet"):
		validate_cutting_plan_cloth_balance(doc, parent_name)

	update_cutting_plan(doc_name, check_cp=True)
	if doc.cutting_plan:
		update_cutting_plan_dates(doc.cutting_plan)
	elif doc.cutting_order:
		update_cutting_order_dates(doc.cutting_order)


def check_ratio_parts(parts, marker_ratios):
	calculated_sizes = []
	ratios = {}
	for marker in marker_ratios:
		if _attribute_value(marker.size) not in calculated_sizes:
			calculated_sizes.append(_attribute_value(marker.size))
			for _value, panels in parts.items():
				ratios = []
				if len(panels) > 0:
					for panel in panels:
						for marker2 in marker_ratios:
							if (
								_attribute_value(marker2.size) == _attribute_value(marker.size)
								and _attribute_value(marker2.panel) == panel
							):
								if marker2.ratio not in ratios and len(ratios) > 0:
									frappe.throw("Can't combine the different ratio's as a bundle")
								else:
									ratios.append(marker2.ratio)


def get_cut_sheet_dict(size, colour, shade, part, qty, bundle_no, set_combination):
	hash_value = get_timestamp_prefix() + generate_random_string(12)
	return {
		"size": size,
		"colour": colour,
		"shade": shade,
		"bundle_no": bundle_no,
		"part": part,
		"quantity": qty,
		"hash_value": hash_value,
		"set_combination": set_combination,
	}


def get_timestamp_prefix():
	ts = int(time.time() * 10)
	ts = ts % (32**4)
	return base64.b32hexencode(ts.to_bytes(length=5, byteorder="big")).decode()[-4:].lower()


def generate_random_string(length=10):
	return base64.b32hexencode(get_random_bytes(length)).decode()[:length].lower()


@frappe.whitelist()
def get_cloth_accessories(cutting_plan=None, cutting_order=None):
	parent_dt = "SD YRP Cutting Order" if cutting_order else "SD YRP Cutting Plan"
	frappe.get_doc(parent_dt, cutting_order or cutting_plan).check_permission("read")
	if cutting_order:
		return []
	ipd = frappe.get_value("SD YRP Cutting Plan", cutting_plan, "production_detail")
	ipd_doc = frappe.get_cached_doc("YRP Item Production Detail", ipd)
	accessory_list = []
	x = update_if_string_instance(ipd_doc.accessory_clothtype_json)
	if x:
		for key, _val in x.items():
			accessory_list.append(key)
	return accessory_list


@frappe.whitelist()
def print_labels(print_items, lay_no, doc_name, print_order, cutting_plan=None, cutting_order=None):
	cls = frappe.get_doc("SD YRP Cutting LaySheet", doc_name)
	cls.check_permission("write")
	cls.check_permission("print")
	_lock_cutting_laysheet(doc_name)
	cls.reload()
	if cls.status != "Bundles Generated":
		frappe.throw(
			f"Labels can only be printed for a Bundles Generated Cutting LaySheet, not {cls.status}."
		)
	if not cls.cutting_laysheet_bundles:
		frappe.throw("Generate bundles before printing labels")
	if print_order not in ("Panel", "Bundle No"):
		frappe.throw("Print Order must be Panel or Bundle No")

	# Printing and GRN creation use only the locked saved record. Do not trust
	# browser-supplied bundles, lay number, or parent references.
	del print_items, lay_no, cutting_plan, cutting_order
	print_items = [row.as_dict() for row in cls.cutting_laysheet_bundles]
	lay_no = cls.lay_no
	cutting_plan = cls.cutting_plan
	cutting_order = cls.cutting_order
	# A printer/network retry happens after the transaction has already committed.
	# Reuse the submitted GRN instead of duplicating its stock and bundle effects.
	active_grn = _get_active_cutting_grn(doc_name)
	if active_grn and active_grn.docstatus == 0:
		frappe.throw(
			f"Draft Goods Received Note {active_grn.name} already exists against "
			f"this Cutting LaySheet. Submit or cancel it before printing labels."
		)
	grn = active_grn.name if active_grn else None
	if cls.get("cutting_bulk_lay_sheet"):
		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_bulk_lay_sheets.sd_yrp_cutting_bulk_lay_sheets import (
			validate_bulk_print_prerequisites,
			validate_cutting_plan_stock,
		)

		validate_bulk_print_prerequisites(cls.name)
		validate_cutting_plan_stock(cls)

	# Validate grammage approval if weight difference exceeds tolerance
	tolerance = get_laysheet_piece_weight_tolerance(cls)
	diff = abs((cls.piece_weight or 0) - (cls.required_pcs_weight or 0))
	if diff > tolerance and not cls.approved_by:
		frappe.throw("Grammage approval required before printing labels")
	lot_row = ""
	if cutting_order:
		item_name = frappe.get_value("SD YRP Cutting Order", cutting_order, "item")
		lot_no = cutting_order
		work_order = None
		lot_row = "CTO No"
	else:
		lot_no, item_name, work_order = frappe.get_value(
			"SD YRP Cutting Plan", cutting_plan, ["lot", "item", "work_order"]
		)
		lot_row = "Lot No"
	print_items = update_if_string_instance(print_items)
	if print_order == "Panel":
		from operator import itemgetter

		print_items = sorted(print_items, key=itemgetter("part"))
	zpl = ""
	cls_doc = frappe.get_doc("SD YRP Cutting LaySheet", doc_name)
	creation = cls_doc.creation
	date = get_created_date(creation)
	# for item in print_items:
	# string_value = item['colour']
	# set_combination = update_if_string_instance(item.get("set_combination", {}))
	# if set_combination:
	# 	if set_combination.get('is_same_packing_attribute'):
	# 		if set_combination.get('set_part'):
	# 			string_value = string_value +" ("+set_combination.get('major_colour')+")"
	# 	else:
	# 		if set_combination.get('set_part'):
	# 			string_value = string_value +" / "+ set_combination.get("set_colour")+" ("+set_combination.get('major_colour')+")"
	# 		else:
	# 			string_value = string_value + " ("+set_combination.get('major_colour')+")"

	# x = f"""^XA
	# 	^FO70,30^GFA,2736,2736,38,,:::::::::::::::P0FI0MF803MFC01MFC0NFI0MF803LFEF8,0018001006B001MF807MFC07MFC0NF801MF807LFEB8,001C00300EI03MF80NFC07MFC0NFC03MF80MFE,001E00701EI07MF81NFC0NFC0NFE07MF81MFE,001F00F03EI07MF81NFC0NFC0NFE07MF81MFE,001F01F07EI07MF81NFC1NFC0NFE07MF81MFE,001F83F07EI07MF81NFC1NFC0NFE07MF81MFE,001F83F0FEI07MF81NFC1NFC0NFE07MF81MFE,001FC3F0FEI07MF01NF81NFC0NFE07MF01MFC,001FC3F0FEI07FCL01FFM01FF8M0FF8I07FE07FCL01FF,001FC3F0FEI07FCL01FFM01FF8M0FF8I03FE07FCL01FF,:::001FC3F0FEI07MF81MFE01MFE00FF8I03FE07MF81MFE,001FC3F0FEI07MF81NF01NF80FF8I03FE07MF81MFE,001FC3F0FEI07MF81NF81NF80FF8I03FE07MF81MFE,001FC3F0FEI07MF81NF80NFC0FF8I03FE07MF81MFE,I0FC3F0FCI07MF81NFC0NFC0FF8I03FE07MF81MFE,I07C3F0F8I07MF80NFC0NFC0FF8I03FE07MF81MFE,I03C3F0FJ07MF807MFC07MFC0FF8I03FE07MF81MFE,I01C3F0EJ07MF803MFC01MFC0FF8I03FE07MF81MFE,J0C3F0CJ07FCS0FFCM07FC0FF8I03FE07FCL01FF,J043F08J07FCS0FFCM07FC0FF8I03FE07FCL01FF,K03FL07FCS0FFCM07FC0FF8I03FE07FCL01FF,::::::K03FL07FCS0FFCM07FC0FF8I07FE07FCL01FF,K03FL07MF81NFC1NFC0NFE07MF81MFE,:K03EL07MF81NFC1NFC0NFE07MF81MFE,K03CL07MF81NFC1NFC0NFE07MF81MFE,K038L07MF81NF81NFC0NFE07MF81MFE,K03M03MF81NF81NFC0NFC03MF80MFE,K02M03MF81NF01NF80NFC01MF80MFE,K02N0MF81MFE01NF00NFI0MF803LFE,,:::::::::::::::^FS
	# 	^PW1000
	# 	^FO720,50^A0,40,40^FD{date}^FS
	# 	^FO108,35^A0,15,15^FDTM^FS
	# 	^FO350,35^A0,15,15^FDTM^FS

	# 	^FO30,15^GB910,435,5^FS
	# 	^FO30,110^GB910,70,5^FS
	# 	^FO30,245^GB910,70,5^FS
	# 	^FO30,380^GB910,70,5^FS
	# 	^FO30,447^GB475,70,5^FS
	# 	^FO500,310^GB2,205,5^FS

	# 	^FO40,130^A0,40,40^FDStyle^FS
	# 	^FO40,195^A0,40,40^FDPanel^FS
	# 	^FO40,267^A0,40,40^FDColour^FS
	# 	^FO40,335^A0,40,40^FDLay/Bundle No^FS
	# 	^FO40,403^A0,40,40^FDSize^FS
	# 	^FO40,470^A0,40,40^FDLot No^FS
	# 	^FO510,335^A0,40,40^FDShade^FS
	# 	^FO510,403^A0,40,40^FDQty^FS

	# 	^FO150,130^A0,40,40^FD: {item_name}^FS
	# 	^FO150,195^A0,40,40^FD: {item['part']}^FS
	# 	^FO150,269^A0,35,35^FD: {string_value}^FS
	# 	^FO280,335^A0,35,35^FD: {lay_no}/{item['bundle_no']}^FS
	# 	^FO150,405^A0,40,40^FD: {item['size']}^FS
	# 	^FO150,470^A0,40,40^FD: {lot_no}^FS
	# 	^FO610,335^A0,40,40^FD: {item['shade']}^FS
	# 	^FO610,403^A0,40,40^FD: {item['quantity']}^FS

	# 	^BY2,1,60
	# 	^FO510,455^BC^FD{item['hash_value']}^FS

	# 	^XZ"""
	# zpl += x
	for item in print_items:
		x = f"""^XA
			^FO70,30^GFA,2736,2736,38,,:::::::::::::::P0FI0MF803MFC01MFC0NFI0MF803LFEF8,0018001006B001MF807MFC07MFC0NF801MF807LFEB8,001C00300EI03MF80NFC07MFC0NFC03MF80MFE,001E00701EI07MF81NFC0NFC0NFE07MF81MFE,001F00F03EI07MF81NFC0NFC0NFE07MF81MFE,001F01F07EI07MF81NFC1NFC0NFE07MF81MFE,001F83F07EI07MF81NFC1NFC0NFE07MF81MFE,001F83F0FEI07MF81NFC1NFC0NFE07MF81MFE,001FC3F0FEI07MF01NF81NFC0NFE07MF01MFC,001FC3F0FEI07FCL01FFM01FF8M0FF8I07FE07FCL01FF,001FC3F0FEI07FCL01FFM01FF8M0FF8I03FE07FCL01FF,:::001FC3F0FEI07MF81MFE01MFE00FF8I03FE07MF81MFE,001FC3F0FEI07MF81NF01NF80FF8I03FE07MF81MFE,001FC3F0FEI07MF81NF81NF80FF8I03FE07MF81MFE,001FC3F0FEI07MF81NF80NFC0FF8I03FE07MF81MFE,I0FC3F0FCI07MF81NFC0NFC0FF8I03FE07MF81MFE,I07C3F0F8I07MF80NFC0NFC0FF8I03FE07MF81MFE,I03C3F0FJ07MF807MFC07MFC0FF8I03FE07MF81MFE,I01C3F0EJ07MF803MFC01MFC0FF8I03FE07MF81MFE,J0C3F0CJ07FCS0FFCM07FC0FF8I03FE07FCL01FF,J043F08J07FCS0FFCM07FC0FF8I03FE07FCL01FF,K03FL07FCS0FFCM07FC0FF8I03FE07FCL01FF,::::::K03FL07FCS0FFCM07FC0FF8I07FE07FCL01FF,K03FL07MF81NFC1NFC0NFE07MF81MFE,:K03EL07MF81NFC1NFC0NFE07MF81MFE,K03CL07MF81NFC1NFC0NFE07MF81MFE,K038L07MF81NF81NFC0NFE07MF81MFE,K03M03MF81NF81NFC0NFC03MF80MFE,K02M03MF81NF01NF80NFC01MF80MFE,K02N0MF81MFE01NF00NFI0MF803LFE,,:::::::::::::::^FS
			^PW1000
			^FO720,50^A0,40,40^FD{date}^FS
			^FO108,35^A0,15,15^FDTM^FS
			^FO350,35^A0,15,15^FDTM^FS

			^FO30,15^GB910,435,5^FS
			^FO30,110^GB910,70,5^FS
			^FO30,245^GB910,70,5^FS
			^FO30,380^GB910,70,5^FS
			^FO30,447^GB475,70,5^FS
			^FO500,245^GB2,205,5^FS

			^FO40,130^A0,40,40^FDStyle^FS
			^FO40,195^A0,40,40^FDPanel^FS
			^FO40,267^A0,40,40^FDLay No^FS
			^FO40,335^A0,40,40^FDColour^FS
			^FO40,403^A0,40,40^FDSize^FS
			^FO40,470^A0,40,40^FD{lot_row}^FS
			^FO510,267^A0,40,40^FDBundle No^FS
			^FO510,335^A0,40,40^FDShade^FS
			^FO510,403^A0,40,40^FDQty^FS

			^FO150,130^A0,40,40^FD: {item_name}^FS
			^FO150,195^A0,40,40^FD: {_attribute_value(item["part"])}^FS
			^FO150,267^A0,40,40^FD: {lay_no}^FS
			^FO150,335^A0,40,40^FD: {_attribute_value(item["colour"])}^FS
			^FO150,403^A0,40,40^FD: {_attribute_value(item["size"])}^FS
			^FO150,470^A0,40,40^FD: {lot_no}^FS
			^FO680,267^A0,40,40^FD: {item["bundle_no"]}^FS
			^FO610,335^A0,40,40^FD: {item["shade"]}^FS
			^FO610,403^A0,40,40^FD: {item["quantity"]}^FS

			^BY2,1,60
			^FO510,455^BC^FD{item["hash_value"]}^FS

			^XZ"""
		zpl += x
	# A retry with an already-submitted GRN must be a pure label regeneration.
	# Reapplying update_cutting_plan here would count the same bundles twice.
	if not work_order or not grn:
		update_cutting_plan(doc_name)
		if cutting_plan:
			update_cutting_plan_dates(cutting_plan)
		elif cutting_order:
			update_cutting_order_dates(cutting_order)
	if work_order and not grn:
		update_cloth_stock(cls_doc, -1, 1)
		grn = create_grn_entry(doc_name)
		if _bundle_movement_enabled(cls_doc):
			create_cut_bundle_ledger(cls_doc)
	return {
		"zpl": zpl,
		"grn": grn,
	}


@frappe.whitelist()
def mark_labels_printed(doc_name, grn=None):
	"""Confirm the client-side printer success through a server-owned transition."""
	doc = frappe.get_doc("SD YRP Cutting LaySheet", doc_name)
	doc.check_permission("write")
	doc.check_permission("print")
	_lock_cutting_laysheet(doc_name)
	doc.reload()
	if doc.status != "Bundles Generated":
		frappe.throw(
			f"Only a Bundles Generated Cutting LaySheet can be marked Label Printed, not {doc.status}."
		)

	parent_dt, parent_name = get_parent_ref(doc)
	if has_work_order(parent_dt, parent_name):
		active_grn = _get_active_cutting_grn(doc_name)
		if not active_grn or active_grn.docstatus != 1:
			frappe.throw("Submit the cutting Goods Received Note before confirming label printing.")
		if not grn or active_grn.name != grn:
			frappe.throw("The Goods Received Note does not match this Cutting LaySheet.")
		doc.goods_received_note = active_grn.name
	elif grn:
		frappe.throw("A Cutting Order LaySheet cannot be linked to a cutting GRN.")

	doc.printed_time = now()
	doc.approved_by = doc.approved_by or frappe.session.user
	doc.status = "Label Printed"
	doc.reverted = 0
	_save_laysheet_terminal_transition(doc)
	return {"status": doc.status, "goods_received_note": doc.goods_received_note}


def cancel_cut_bundle(cls_doc, is_cancelled=1):
	cancel_bundle_ledger(cls_doc, is_cancelled)


def cancel_bundle_ledger(cls_doc, is_cancelled):
	entries = get_cut_bundle_struct(cls_doc, is_cancelled)
	cancel_cut_bundle_ledger(entries)


def create_cut_bundle_ledger(cls_doc, is_cancelled=0):
	# The LaySheet is the single transaction root for label/GRN/bundle creation.
	# A row lock makes a second browser/worker retry observe the first ledger.
	_lock_cutting_laysheet(cls_doc.name)
	if frappe.db.exists(
		"SD YRP Cut Bundle Movement Ledger",
		{
			"voucher_type": cls_doc.doctype,
			"voucher_no": cls_doc.name,
			"is_cancelled": 0,
		},
	):
		return
	cut_bundle_ledger(cls_doc, is_cancelled)


def cut_bundle_ledger(cls_doc, is_cancelled=0):
	entries = get_cut_bundle_struct(cls_doc, is_cancelled)
	make_cut_bundle_ledger(entries)


def get_cut_bundle_struct(cls_doc, is_cancelled):
	if cls_doc.cutting_order:
		return []
	wo = frappe.get_value("SD YRP Cutting Plan", cls_doc.cutting_plan, "work_order")
	if not wo:
		return []
	supplier = frappe.get_value("YRP Work Order", wo, "supplier")
	entries = []
	for row in cls_doc.cutting_laysheet_bundles:
		entries.append(
			{
				"lot": cls_doc.lot,
				"supplier": supplier,
				"lay_no": cls_doc.lay_no,
				"bundle_no": row.bundle_no,
				"panel": _attribute_value(row.part),
				"shade": row.shade,
				"posting_date": cls_doc.posting_date,
				"posting_time": cls_doc.posting_time,
				"size": _attribute_value(row.size),
				"colour": _attribute_value(row.colour),
				"quantity": row.quantity,
				"item": cls_doc.item,
				"voucher_type": cls_doc.doctype,
				"voucher_no": cls_doc.name,
				"is_cancelled": is_cancelled,
				"set_combination": row.set_combination,
			}
		)
	return entries


@frappe.whitelist()
def get_panels(cutting_laysheet):
	doc = frappe.get_doc("SD YRP Cutting LaySheet", cutting_laysheet)
	doc.check_permission("read")
	items = []
	for item in doc.cutting_laysheet_bundles:
		if item.bundle_no > 1:
			break
		items.append(_attribute_value(item.part))
	return items


@frappe.whitelist()
def get_bundle_items(cutting_laysheet):
	doc = frappe.get_doc("SD YRP Cutting LaySheet", cutting_laysheet)
	doc.check_permission("read")
	items = []
	bundles = []
	for item in doc.cutting_laysheet_bundles:
		if item.bundle_no not in bundles:
			items.append(_attribute_row(item, ("size",)))
			bundles.append(item.bundle_no)
	return items


@frappe.whitelist()
def get_colours(cutting_laysheet, items):
	doc = frappe.get_doc("SD YRP Cutting LaySheet", cutting_laysheet)
	doc.check_permission("read")
	colours = set()
	for item in doc.cutting_laysheet_details:
		colours.add(f"{_attribute_value(item.colour)}({json.loads(item.set_combination)['major_colour']})")
	colour_items = {}
	for colour in colours:
		for item in items:
			item_colour = (
				f"{_attribute_value(item.colour)}({json.loads(item.set_combination)['major_colour']})"
			)
			if item_colour == colour:
				if colour in colour_items:
					colour_items[colour].append(item)
				else:
					colour_items[colour] = [item]
	return colours, colour_items


@frappe.whitelist()
def get_created_date(creation):
	created_date = getdate(creation)
	return created_date.strftime("%d-%m-%Y")


@frappe.whitelist()
def update_cutting_plan(cutting_laysheet, check_cp=False):
	cls_doc = frappe.get_doc("SD YRP Cutting LaySheet", cutting_laysheet)
	cls_doc.check_permission("write")
	if cls_doc.status not in ("Bundles Generated", "Label Printed"):
		frappe.throw(f"Cutting totals cannot be updated from a {cls_doc.status} Cutting LaySheet.")
	apply_laysheet_to_parent(cls_doc, check_cp)
	if cls_doc.cutting_plan and not check_cp:
		recompute_cutting_plan_cloth_usage(cls_doc.cutting_plan)


def apply_laysheet_to_parent(cls_doc, check_cp=False):
	"""Add a LaySheet's cut quantities to its plan/order and check its cloth rows; MRP update_cutting_plan.

	Cloth usage is not added here: recompute_cutting_plan_cloth_usage derives it from the plan's LaySheets.
	"""
	parent_dt, parent_name = get_parent_ref(cls_doc)
	_production_detail, incomplete_items_json, completed_items_json, version = get_completed_incomplete_json(
		parent_dt, parent_name
	)
	ipd_doc = get_detail_doc(parent_dt, parent_name)
	incomplete_items = json.loads(incomplete_items_json)
	completed_items = json.loads(completed_items_json)
	if cls_doc.is_manual_entry:
		colours = []
		for item in cls_doc.cutting_laysheet_details:
			colours.append(_attribute_value(item.colour))

		for item in cls_doc.cutting_laysheet_manual_items:
			if _attribute_value(item.colour) not in colours:
				frappe.throw(f"There is no detail for Colour {_attribute_value(item.colour)}")

	if version == "V2" or version == "V3":
		if not ipd_doc.is_set_item:
			alter_incomplete_items = {}
			for item in incomplete_items["items"]:
				colour = item["attributes"][ipd_doc.packing_attribute]
				alter_incomplete_items[colour] = item["values"]

			for item in cls_doc.cutting_laysheet_bundles:
				parts = _attribute_value(item.part).split(",")
				set_combination = update_if_string_instance(item.set_combination)
				set_colour = set_combination["major_colour"]
				qty = item.quantity
				for part in parts:
					alter_incomplete_items[set_colour][_attribute_value(item.size)][part] += qty

			total_qty = completed_items["total_qty"]
			for item in completed_items["items"]:
				colour = item["attributes"][ipd_doc.packing_attribute]
				for val in item["values"]:
					min = sys.maxsize
					for panel in alter_incomplete_items[colour][val]:
						if alter_incomplete_items[colour][val][panel] < min:
							min = alter_incomplete_items[colour][val][panel]

					if item["completed"] and min > 0 and check_cp:
						frappe.throw(f"Already {colour} was completed")

					if not check_cp:
						total_qty[val] += min
						item["values"][val] += min
						for panel in alter_incomplete_items[colour][val]:
							alter_incomplete_items[colour][val][panel] -= min
			if not check_cp:
				completed_items["total_qty"] = total_qty
				for item in incomplete_items["items"]:
					colour = item["attributes"][ipd_doc.packing_attribute]
					item["values"] = alter_incomplete_items[colour]
		else:
			stich_details = get_stich_details(ipd_doc)
			alter_incomplete_items = {}
			for item in incomplete_items["items"]:
				set_combination = update_if_string_instance(item["item_keys"])
				colour = set_combination["major_colour"]
				part = item["attributes"][ipd_doc.set_item_attribute]
				if alter_incomplete_items.get(colour):
					alter_incomplete_items[colour][part] = item["values"]
				else:
					alter_incomplete_items[colour] = {}
					alter_incomplete_items[colour][part] = item["values"]
			for item in cls_doc.cutting_laysheet_bundles:
				parts = _attribute_value(item.part).split(",")
				set_combination = update_if_string_instance(item.set_combination)
				major_part = set_combination["major_part"]
				major_colour = set_combination["major_colour"]
				d = {
					"major_colour": major_colour,
				}
				if set_combination.get("set_part"):
					major_part = set_combination["set_part"]
					major_colour = set_combination["set_colour"]
				d["major_part"] = major_part

				qty = item.quantity
				for part in parts:
					try:
						alter_incomplete_items[d["major_colour"]][d["major_part"]][
							_attribute_value(item.size)
						][part] += qty
					except (KeyError, TypeError):
						secondary_part = stich_details[part]
						alter_incomplete_items[d["major_colour"]][secondary_part][
							_attribute_value(item.size)
						][part] += qty

			total_qty = completed_items["total_qty"]
			for item in completed_items["items"]:
				set_combination = update_if_string_instance(item["item_keys"])
				colour = set_combination["major_colour"]
				part = item["attributes"][ipd_doc.set_item_attribute]
				for val in item["values"]:
					min = sys.maxsize
					for panel in alter_incomplete_items[colour][part][val]:
						if alter_incomplete_items[colour][part][val][panel] < min:
							min = alter_incomplete_items[colour][part][val][panel]

					if item["completed"] and min > 0 and check_cp:
						txt = colour + "-" + part
						frappe.throw(f"Already {txt} was completed")

					if not check_cp:
						total_qty[val] += min
						item["values"][val] += min
						for panel in alter_incomplete_items[colour][part][val]:
							alter_incomplete_items[colour][part][val][panel] -= min

			if not check_cp:
				completed_items["total_qty"] = total_qty
				for item in incomplete_items["items"]:
					set_combination = update_if_string_instance(item["item_keys"])
					colour = set_combination["major_colour"]
					part = item["attributes"][ipd_doc.set_item_attribute]
					item["values"] = alter_incomplete_items[colour][part]

		if has_cloth_tracking(parent_dt):
			cloth = {}
			accessory = {}
			cp_cloth = []
			cp_accessory = []
			cp_doc = frappe.get_doc("SD YRP Cutting Plan", parent_name)
			cloth_keys = get_cloth_keys(cp_doc.cutting_plan_cloth_details)
			for item in cls_doc.cutting_laysheet_details:
				key = get_actual_cloth_key(cloth_keys, item.colour, item.cloth_type, item.actual_dia)
				cloth.setdefault(key, 0)
				cloth[key] += item.weight - item.balance_weight
			for item in cls_doc.cutting_laysheet_accessory_details:
				key = (
					item.accessory,
					_attribute_value(item.colour),
					item.cloth_type,
					_attribute_value(item.dia),
				)
				accessory.setdefault(key, 0)
				accessory[key] += item.weight

			if check_cp:
				for item in cp_doc.cutting_plan_cloth_details:
					cp_cloth.append(
						(_attribute_value(item.colour), item.cloth_type, _attribute_value(item.dia))
					)

				for item in cp_doc.cutting_plan_accessory_details:
					cp_accessory.append(
						(
							item.accessory,
							_attribute_value(item.colour),
							item.cloth_type,
							_attribute_value(item.dia),
						)
					)

				for key in cloth:
					colour, cloth_type, dia = key
					if key not in cp_cloth:
						frappe.throw(f"No cloth is mentioned with {cloth_type}, {colour}-{dia}")

				if not cls_doc.is_manual_entry:
					for key in accessory:
						accessory, colour, cloth_type, dia = key
						if key not in cp_accessory:
							frappe.throw(
								f"Accessory {accessory} is not mentioned with {cloth_type}, {colour}-{dia}"
							)

			if not check_cp:
				cp_doc.incomplete_items_json = incomplete_items
				cp_doc.completed_items_json = completed_items
				cp_doc.save(ignore_permissions=True)
		else:
			# CO path: save JSON back without cloth tracking
			if not check_cp:
				save_completed_incomplete_json(parent_dt, parent_name, completed_items, incomplete_items)
	else:
		for item in cls_doc.cutting_laysheet_bundles:
			parts = _attribute_value(item.part).split(",")
			for x in incomplete_items["items"]:
				if x["attributes"][ipd_doc.packing_attribute] == _attribute_value(item.colour):
					check = False
					for val in x["values"]:
						if _attribute_value(item.size) == val:
							for part in parts:
								condition = True
								if completed_items["is_set_item"]:
									condition = (
										part
										in incomplete_items[ipd_doc.stiching_attribute][
											x["attributes"][ipd_doc.set_item_attribute]
										]
									)
								if condition:
									check = True
									x["values"][val][part] += item.quantity
					if check:
						break

		stitching_combination = get_stitching_combination(ipd_doc)
		set_item = ipd_doc.is_set_item
		item_panel = {}
		for item in incomplete_items["items"]:
			for val in item["values"]:
				for panel in item["values"][val]:
					if set_item:
						key = (
							val,
							item["attributes"][ipd_doc.packing_attribute],
							item["attributes"][ipd_doc.set_item_attribute],
						)
					else:
						key = (val, item["attributes"][ipd_doc.packing_attribute])
					if key in item_panel:
						if panel in item_panel[key]:
							item_panel[key][panel] += item["values"][val][panel]
						else:
							item_panel[key][panel] = item["values"][val][panel]
					else:
						item_panel[key] = {}
						item_panel[key][panel] = item["values"][val][panel]
		for item in item_panel:
			check = True
			min = sys.maxsize
			part = None
			condition1 = True
			stich_key = item[1]
			if set_item:
				part = item[2]
				stich_key = (stich_key, part)

			for i in stitching_combination["stitching_combination"][stich_key]:
				panel_colour = stitching_combination["stitching_combination"][stich_key][i]
				if set_item:
					condition1 = i in incomplete_items[ipd_doc.stiching_attribute][part]
				if condition1:
					m = False
					for panel in item_panel:
						condition2 = True
						if set_item:
							condition2 = panel[2] == part
						if (
							condition2
							and panel[0] == item[0]
							and panel[1] == panel_colour
							and item_panel[panel][i] > 0
						):
							m = True
							if item_panel[panel][i] < min:
								min = item_panel[panel][i]
							break
					if not m:
						check = False
						break
				else:
					check = False

			if check and min != sys.maxsize:
				for x in completed_items["items"]:
					total_qty = 0
					condition3 = True
					if set_item:
						condition3 = x["attributes"][ipd_doc.set_item_attribute] == part
					if x["attributes"][ipd_doc.packing_attribute] == item[1] and condition3:
						if x["completed"] and check_cp:
							txt = item[1]
							if set_item:
								txt += "-" + part
							frappe.throw(f"Already {txt} was completed")
						if not check_cp:
							x["values"][item[0]] += min
							completed_items["total_qty"][item[0]] += min
							total_qty += x["values"][item[0]]
							break
					if not check_cp:
						if total_qty != 0:
							x["total_qty"] = total_qty

				if not check_cp:
					for i in stitching_combination["stitching_combination"][stich_key]:
						panel_colour = stitching_combination["stitching_combination"][stich_key][i]
						condition4 = True
						if set_item:
							condition4 = i in incomplete_items[ipd_doc.stiching_attribute][part]
						if condition4:
							for panel in item_panel:
								condition5 = True
								if set_item:
									condition5 = panel[2] == part
								if (
									condition5
									and panel[0] == item[0]
									and panel[1] == panel_colour
									and item_panel[panel][i] > 0
								):
									item_panel[panel][i] -= min
									for x in incomplete_items["items"]:
										condition6 = True
										if set_item:
											condition6 = x["attributes"][ipd_doc.set_item_attribute] == part
										if (
											x["attributes"][ipd_doc.packing_attribute] == panel_colour
											and condition6
										):
											x["values"][panel[0]][i] -= min
											break
		if has_cloth_tracking(parent_dt):
			accessory = {}
			cloth = {}
			cp_cloth = []
			cp_accessory = []
			cp_doc = frappe.get_doc("SD YRP Cutting Plan", parent_name)
			for item in cls_doc.cutting_laysheet_details:
				key = (_attribute_value(item.colour), item.cloth_type, _attribute_value(item.dia))
				cloth.setdefault(key, 0)
				cloth[key] += item.weight - item.balance_weight

			for item in cls_doc.cutting_laysheet_accessory_details:
				key = (
					item.accessory,
					_attribute_value(item.colour),
					item.cloth_type,
					_attribute_value(item.dia),
				)
				accessory.setdefault(key, 0)
				accessory[key] += item.weight

			if check_cp:
				for item in cp_doc.cutting_plan_cloth_details:
					cp_cloth.append(
						(_attribute_value(item.colour), item.cloth_type, _attribute_value(item.dia))
					)

				for item in cp_doc.cutting_plan_accessory_details:
					cp_accessory.append(
						(_attribute_value(item.colour), item.cloth_type, _attribute_value(item.dia))
					)

				for key in cloth:
					colour, cloth_type, dia = key
					if key not in cp_cloth:
						frappe.throw(f"No cloth is mentioned with {cloth_type}, {colour}-{dia}")

				if not cls_doc.is_manual_entry:
					for key in accessory:
						colour, cloth_type, dia = key
						if key not in cp_accessory:
							frappe.throw(f"No accessory is mentioned with {cloth_type}, {colour}-{dia}")

			if not check_cp:
				cp_doc.incomplete_items_json = incomplete_items
				cp_doc.completed_items_json = completed_items
				cp_doc.save(ignore_permissions=True)
		else:
			# CO path: save JSON back without cloth tracking
			if not check_cp:
				save_completed_incomplete_json(parent_dt, parent_name, completed_items, incomplete_items)


@frappe.whitelist()
def get_input_fields(cutting_marker, colour, select_attributes):
	frappe.get_doc("SD YRP Cutting Marker", cutting_marker).check_permission("read")
	inputs = []
	select_attributes = update_if_string_instance(select_attributes)
	cm_doc = frappe.get_doc("SD YRP Cutting Marker", cutting_marker)
	panels = cm_doc.calculated_parts.split(",")
	parent_dt, parent_name = get_parent_ref(cm_doc)
	ipd_doc = get_detail_doc(parent_dt, parent_name)
	if parent_dt == "SD YRP Cutting Order":
		stich_attr_value = getattr(ipd_doc, "major_panel_value", None)
		major_attr_value = getattr(ipd_doc, "major_attribute_value", None)
		is_same_packing_attr = getattr(ipd_doc, "is_same_colour", False)
	else:
		stich_attr_value = major_stitching_value(ipd_doc)
		major_attr_value = _attribute_value(ipd_doc.major_attribute_value)
		is_same_packing_attr = ipd_doc.is_same_packing_attribute
	select_vals = _attribute_value(select_attributes["colour"])
	part_colours = {}
	if ipd_doc.is_set_item:
		stiching_details = {}
		default = {}
		for panel in ipd_doc.stiching_item_details:
			if panel.is_default:
				default[_attribute_value(panel.set_item_attribute_value)] = _attribute_value(
					panel.stiching_attribute_value
				)

			stiching_details[_attribute_value(panel.stiching_attribute_value)] = _attribute_value(
				panel.set_item_attribute_value
			)

		marker_parts = set()
		for panel in panels:
			marker_parts.add(stiching_details[panel])
		marker_parts = list(marker_parts)
		part_set_colours = {}
		index = -1
		last_colour = None
		for row in ipd_doc.set_item_combination_details:
			if row.index != index:
				part_colours[_attribute_value(row.attribute_value)] = {}
				index = row.index
				last_colour = _attribute_value(row.attribute_value)
			part_colours[last_colour][_attribute_value(row.set_item_attribute_value)] = _attribute_value(
				row.attribute_value
			)
			part_set_colours.setdefault(_attribute_value(row.set_item_attribute_value), set())
			part_set_colours[_attribute_value(row.set_item_attribute_value)].add(
				_attribute_value(row.attribute_value)
			)

		if len(marker_parts) > 1:
			inputs.append(
				{
					"fieldname": "major_part",
					"fieldtype": "Data",
					"label": "Major Part",
					"default": major_attr_value,
				}
			)
			inputs.append(
				{
					"fieldname": "major_panel",
					"fieldtype": "Data",
					"label": "Major Panel",
					"default": default[major_attr_value],
				}
			)
			inputs.append(
				{
					"fieldname": "major_colour",
					"fieldtype": "Select",
					"label": "Major Colour",
					"options": select_vals,
				}
			)
		else:
			if marker_parts[0] == major_attr_value:
				inputs.append(
					{
						"fieldname": "major_part",
						"fieldtype": "Data",
						"label": "Major Part",
						"default": major_attr_value,
					}
				)
				inputs.append(
					{
						"fieldname": "major_panel",
						"fieldtype": "Data",
						"label": "Major Panel",
						"default": default[marker_parts[0]],
					}
				)
				if is_same_packing_attr:
					inputs.append(
						{
							"fieldname": "major_colour",
							"fieldtype": "Data",
							"label": "Major Colour",
							"default": colour,
						}
					)
				else:
					inputs.append(
						{
							"fieldname": "major_colour",
							"fieldtype": "Select",
							"label": "Major Colour",
							"options": list(part_set_colours[major_attr_value]),
						}
					)
			else:
				inputs.append(
					{
						"fieldname": "major_part",
						"fieldtype": "Data",
						"label": "Major Part",
						"default": major_attr_value,
					}
				)
				inputs.append(
					{
						"fieldname": "major_panel",
						"fieldtype": "Data",
						"label": "Major Panel",
						"default": default[major_attr_value],
					}
				)
				if is_same_packing_attr:
					v = []
					for c in part_colours:
						if part_colours[c][marker_parts[0]] == colour:
							v.append(part_colours[c][major_attr_value])
					if len(v) == 1:
						inputs.append(
							{
								"fieldname": "major_colour",
								"fieldtype": "Data",
								"label": "Major Colour",
								"default": v[0],
							}
						)
					else:
						inputs.append(
							{
								"fieldname": "major_colour",
								"fieldtype": "Select",
								"label": "Major Colour",
								"options": v,
							}
						)
					inputs.append(
						{
							"fieldname": "set_part",
							"fieldtype": "Data",
							"label": "Set Part",
							"default": marker_parts[0],
						}
					)
					inputs.append(
						{
							"fieldname": "set_panel",
							"fieldtype": "Data",
							"label": "Set Panel",
							"default": default[marker_parts[0]],
						}
					)
					inputs.append(
						{
							"fieldname": "set_colour",
							"fieldtype": "Data",
							"label": "Set Colour",
							"default": colour,
						}
					)
				else:
					inputs.append(
						{
							"fieldname": "major_colour",
							"fieldtype": "Select",
							"label": "Major Colour",
							"options": list(part_set_colours[major_attr_value]),
						}
					)
					inputs.append(
						{
							"fieldname": "set_part",
							"fieldtype": "Data",
							"label": "Set Part",
							"default": marker_parts[0],
						}
					)
					inputs.append(
						{
							"fieldname": "set_panel",
							"fieldtype": "Data",
							"label": "Set Panel",
							"default": default[marker_parts[0]],
						}
					)
					inputs.append(
						{
							"fieldname": "set_colour",
							"fieldtype": "Select",
							"label": "Set Colour",
							"options": list(part_set_colours[marker_parts[0]]),
						}
					)
	else:
		if is_same_packing_attr or stich_attr_value in panels:
			inputs.append(
				{
					"fieldname": "major_panel",
					"fieldtype": "Data",
					"label": "Major Panel",
					"default": stich_attr_value,
				}
			)
			inputs.append(
				{"fieldname": "major_colour", "fieldtype": "Data", "label": "Major Colour", "default": colour}
			)
		else:
			inputs.append(
				{
					"fieldname": "major_panel",
					"fieldtype": "Data",
					"label": "Major Panel",
					"default": stich_attr_value,
				}
			)
			inputs.append(
				{
					"fieldname": "major_colour",
					"fieldtype": "Select",
					"label": "Major Colour",
					"options": select_vals,
				}
			)

	inputs.append(
		{
			"fieldname": "is_same_packing_attribute",
			"fieldtype": "Check",
			"label": "Is Same Packing Attribute",
			"hidden": True,
			"default": is_same_packing_attr,
		}
	)
	inputs.append(
		{
			"fieldname": "is_set_item",
			"fieldtype": "Check",
			"label": "Is Set Item",
			"hidden": True,
			"default": ipd_doc.is_set_item,
		}
	)
	return {"input_fields": inputs, "part_colours": part_colours if part_colours else None}


@frappe.whitelist()
def can_approve_grammage():
	"""Check if current user has any of the CLS Grammage Approval Roles."""
	settings = frappe.get_single("SD YRP MRP Settings")
	approval_roles = [row.role for row in (settings.get("cls_grammage_approval_roles") or [])]
	if not approval_roles:
		return False
	user_roles = frappe.get_roles(frappe.session.user)
	return bool(set(approval_roles) & set(user_roles))


@frappe.whitelist()
def request_grammage_approval(doc_name):
	"""Move an out-of-tolerance generated LaySheet to approval pending."""
	doc = frappe.get_doc("SD YRP Cutting LaySheet", doc_name)
	doc.check_permission("write")
	_lock_cutting_laysheet(doc_name)
	doc.reload()
	if doc.status != "Bundles Generated":
		frappe.throw("Only a Bundles Generated Cutting LaySheet can request approval.")
	if doc.approved_by:
		frappe.throw("This Cutting LaySheet already has grammage approval.")

	tolerance = get_laysheet_piece_weight_tolerance(doc)
	difference = abs(flt(doc.piece_weight) - flt(doc.required_pcs_weight))
	if difference <= tolerance:
		frappe.throw("Grammage approval is not required within the configured tolerance.")

	doc.status = "Approval Pending"
	_save_laysheet_terminal_transition(doc)
	return {"status": doc.status, "difference": difference, "tolerance": tolerance}


@frappe.whitelist()
def approve_grammage(doc_name):
	"""Approve grammage for a CLS that is in Approval Pending status; the approval role replaces write access."""
	frappe.get_doc("SD YRP Cutting LaySheet", doc_name).check_permission("read")
	settings = frappe.get_single("SD YRP MRP Settings")
	approval_roles = [row.role for row in (settings.get("cls_grammage_approval_roles") or [])]
	user_roles = frappe.get_roles(frappe.session.user)
	if not (set(approval_roles) & set(user_roles)):
		frappe.throw("You do not have the required role to approve grammage")

	cls_doc = frappe.get_doc("SD YRP Cutting LaySheet", doc_name)
	if cls_doc.status != "Approval Pending":
		frappe.throw("This Cutting LaySheet is not pending approval")

	cls_doc.approved_by = frappe.session.user
	cls_doc.status = "Bundles Generated"
	_save_laysheet_terminal_transition(cls_doc, ignore_permissions=True)
	frappe.msgprint("Grammage approved successfully", indicator="green", alert=True)


def has_moved_bundles(laysheet):
	"""True once a later voucher moved, collapsed or transformed this LaySheet's bundles."""
	return bool(
		frappe.db.sql(
			"""
			SELECT later.name FROM `tabSD YRP Cut Bundle Movement Ledger` own
			JOIN `tabSD YRP Cut Bundle Movement Ledger` later ON later.cbm_key = own.cbm_key
			WHERE own.voucher_no = %(laysheet)s AND own.is_cancelled = 0 AND later.is_cancelled = 0
				AND (own.is_collapsed = 1 OR later.voucher_no != %(laysheet)s OR later.transformed = 1)
			LIMIT 1
			""",
			{"laysheet": laysheet},
		)
	)


@frappe.whitelist()
def revert_labels(doc_name):
	cls_doc = frappe.get_doc("SD YRP Cutting LaySheet", doc_name)
	cls_doc.check_permission("write")
	if "System Manager" not in frappe.get_roles():
		frappe.throw("Only a System Manager can revert printed labels")
	_lock_cutting_laysheet(doc_name)
	cls_doc.reload()
	if cls_doc.status != "Label Printed":
		frappe.throw("Only a Label Printed Cutting LaySheet can be reverted")
	if has_moved_bundles(doc_name):
		frappe.throw("Some panels are moved, can't revert the process")

	acc_moved_list = frappe.db.sql(
		"""
			SELECT name FROM `tabSD YRP Cutting LaySheet Accessory Detail` WHERE parent = %s AND moved_weight > 0
		""",
		(doc_name,),
		as_list=True,
	)

	if len(acc_moved_list) > 0:
		frappe.throw("Some accessories are moved, can't revert the process")

	cls_doc.status = "Bundles Generated"
	if cls_doc.goods_received_note:
		grn_doc = frappe.get_doc("YRP Goods Received Note", cls_doc.goods_received_note)
		grn_doc.cancel()
		if frappe.db.exists(
			"SD YRP Cut Bundle Movement Ledger",
			{
				"voucher_type": cls_doc.doctype,
				"voucher_no": cls_doc.name,
				"is_cancelled": 0,
			},
		):
			cancel_cut_bundle(cls_doc, is_cancelled=1)

	if cls_doc.goods_received_note:
		update_cloth_stock(cls_doc, 1, -1)

	cls_doc.goods_received_note = None
	cls_doc.reverted = 1
	_save_laysheet_terminal_transition(cls_doc)
	if cls_doc.cutting_plan:
		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan import calculate_laysheets

		calculate_laysheets(cls_doc.cutting_plan)
	elif cls_doc.cutting_order:
		calculate_cutting_order_laysheets(cls_doc.cutting_order)


def update_cloth_stock(cls_doc, multiplier1, multiplier2):
	work_order = frappe.get_value("SD YRP Cutting Plan", cls_doc.cutting_plan, "work_order")
	sl_entries = []
	received_type = frappe.db.get_single_value("YRP Stock Settings", "default_received_type")
	ipd, supplier = frappe.get_value("YRP Work Order", work_order, ["production_detail", "supplier"])
	warehouse = _get_warehouse_for_supplier(supplier)
	ipd_doc = frappe.get_doc("YRP Item Production Detail", ipd)
	cloth_keys = get_cloth_keys(get_plan_cloth_rows(cls_doc.cutting_plan))
	for table in (cls_doc.cutting_laysheet_details, cls_doc.cutting_laysheet_accessory_details):
		sl_entries += get_table_entries(
			table,
			ipd_doc,
			warehouse,
			cls_doc.lot,
			cls_doc.name,
			received_type,
			multiplier1,
			multiplier2,
			cloth_keys,
		)
	# The outgoing Dia bucket must post before its paired incoming bucket so the
	# actual FIFO value, not a guessed current rate, becomes the incoming value.
	sl_entries.sort(key=lambda row: 0 if flt(row.get("qty")) < 0 else 1)
	make_sl_entries(sl_entries, force_inline=True)


def get_table_entries(
	cls_table, ipd_doc, warehouse, lot, doc_name, received_type, multiplier1, multiplier2, cloth_keys
):
	sl_entries = []
	for item in cls_table:
		if _attribute_value(item.dia) != _attribute_value(item.actual_dia):
			colour, actual_cloth_type, actual_dia = get_actual_cloth_key(
				cloth_keys, item.colour, item.cloth_type, item.actual_dia
			)
			attributes = {}
			attributes[ipd_doc.packing_attribute] = colour
			attributes[get_dia_attribute()] = actual_dia
			cloth_name = None
			for cloth in ipd_doc.cloth_detail:
				if cloth.name1 == actual_cloth_type:
					cloth_name = cloth.cloth
					break
			uom = frappe.get_cached_value("Item", cloth_name, "stock_uom")
			variant = get_or_create_variant(cloth_name, attributes)
			transfer_key = f"{doc_name}:{item.name}:dia-conversion"
			sl_entries.append(
				get_sl_entries(
					variant, warehouse, lot, item, uom, doc_name, received_type, multiplier1, transfer_key
				)
			)
			variant = item.cloth_item_variant
			sl_entries.append(
				get_sl_entries(
					variant, warehouse, lot, item, uom, doc_name, received_type, multiplier2, transfer_key
				)
			)
	return sl_entries


def get_sl_entries(variant, warehouse, lot, item, uom, doc_name, received_type, multiplier, transfer_key):
	from yrp.stock.dimensions import get_dimension_fieldnames

	balance_weight = item.get("balance_weight") or 0
	quantity = (item.weight - balance_weight) * multiplier
	dimensions = {}
	for fieldname in get_dimension_fieldnames():
		if fieldname == "lot":
			dimensions[fieldname] = lot
		elif fieldname == "received_type":
			dimensions[fieldname] = received_type
		else:
			dimensions[fieldname] = item.get(fieldname)
	valuation_rate = 0
	if quantity < 0:
		from yrp.stock.utils import get_stock_balance

		_balance, valuation_rate = get_stock_balance(
			variant,
			warehouse,
			posting_date=frappe.utils.nowdate(),
			posting_time=frappe.utils.nowtime(),
			with_valuation_rate=True,
			**dimensions,
		)
	return {
		"item": variant,
		"warehouse": warehouse,
		**dimensions,
		"voucher_type": "SD YRP Cutting LaySheet",
		"voucher_no": doc_name,
		"voucher_detail_no": item.name,
		"qty": quantity,
		"uom": uom,
		"rate": 0,
		"outgoing_rate": flt(valuation_rate) if quantity < 0 else 0,
		"_transfer_key": transfer_key,
		"_transfer_role": "outgoing" if quantity < 0 else "incoming",
		"is_cancelled": 0,
		"posting_date": frappe.utils.nowdate(),
		"posting_time": frappe.utils.nowtime(),
	}


def _combination_key(value):
	return frappe.as_json(
		dict(sorted((update_if_string_instance(value) or {}).items())),
		indent=None,
	)


def _cutting_grn_output_rows(cls_doc, work_order, item_name, production_detail):
	primary, pack_attr, stich_attr, stich_stage, dependent_attr = frappe.get_value(
		"YRP Item Production Detail",
		production_detail,
		[
			"primary_item_attribute",
			"packing_attribute",
			"stiching_attribute",
			"stiching_in_stage",
			"dependent_attribute",
		],
	)
	panel_qty = {
		_attribute_value(row.stiching_attribute_value): row.quantity
		for row in frappe.get_cached_doc(
			"YRP Item Production Detail", production_detail
		).stiching_item_details
	}
	outputs = {}
	for row in cls_doc.cutting_laysheet_bundles:
		combination = update_if_string_instance(row.set_combination) or {}
		set_combination = {"major_colour": combination.get("major_colour")}
		if combination.get("major_part"):
			set_combination["major_part"] = combination["major_part"]
		for part in _attribute_value(row.part).split(","):
			part = part.strip()
			attributes = {
				primary: _attribute_value(row.size),
				pack_attr: _attribute_value(row.colour),
				stich_attr: part,
				dependent_attr: stich_stage,
			}
			variant = get_or_create_variant(item_name, attributes)
			key = (variant, _combination_key(set_combination))
			outputs.setdefault(
				key,
				{
					"item_variant": variant,
					"quantity": 0.0,
					"set_combination": set_combination,
				},
			)
			outputs[key]["quantity"] += flt(row.quantity) * flt(panel_qty.get(part) or 1)

	for (variant, fabric_type), quantity in _cutting_accessory_quantities_by_type(cls_doc).items():
		outputs[(variant, _combination_key({}), fabric_type)] = {
			"item_variant": variant,
			"quantity": quantity,
			"set_combination": {},
			"fabric_type": fabric_type,
		}

	default_received_type = frappe.db.get_single_value("YRP Stock Settings", "default_received_type")
	pending_rows = []
	from essdee_yrp.overrides.goods_received_note import (
		_stamp_receivable_fabric_types,
		normalize_cutting_grn_row_indexes,
	)
	from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import (
		get_work_order_defaults,
	)

	defaults = get_work_order_defaults(work_order.name)
	_stamp_receivable_fabric_types(defaults.get("items") or [], work_order)
	for row in defaults.get("items") or []:
		row = frappe._dict(row)
		row.quantity = 0
		pending_rows.append(row)

	for output_key, output in outputs.items():
		variant = output_key[0]
		combination_key = output_key[1]
		fabric_type = output.get("fabric_type") or ""
		candidates = [
			row
			for row in pending_rows
			if row.item_variant == variant and _combination_key(row.get("set_combination")) == combination_key
		]
		if fabric_type:
			typed = [row for row in candidates if (row.get("fabric_type") or "") == fabric_type]
			if typed:
				candidates = typed
		if not candidates:
			variant_rows = [row for row in pending_rows if row.item_variant == variant]
			if fabric_type:
				typed = [row for row in variant_rows if (row.get("fabric_type") or "") == fabric_type]
				if typed:
					variant_rows = typed
			if len(variant_rows) == 1:
				candidates = variant_rows
		if not candidates:
			frappe.throw(f"Cut output {variant} is not present in Work Order {work_order.name} receivables.")
		target = next(
			(row for row in candidates if row.get("received_type") == default_received_type),
			candidates[0],
		)
		target.quantity += output["quantity"]

	return (
		defaults,
		normalize_cutting_grn_row_indexes([row for row in pending_rows if flt(row.quantity) > 0]),
	)


def _cutting_accessory_quantities(cls_doc):
	quantities = {}
	for row in cls_doc.get("cutting_laysheet_accessory_details") or []:
		if flt(row.weight) > 0:
			quantities[row.cloth_item_variant] = quantities.get(row.cloth_item_variant, 0) + flt(row.weight)
	return quantities


def _cutting_accessory_quantities_by_type(cls_doc):
	from essdee_yrp.fabric_requirement import get_fabric_type

	quantities = {}
	for row in cls_doc.get("cutting_laysheet_accessory_details") or []:
		if flt(row.weight) > 0:
			ft = get_fabric_type("accessory", row.get("accessory")) if row.get("accessory") else ""
			key = (row.cloth_item_variant, ft)
			quantities[key] = quantities.get(key, 0.0) + flt(row.weight)
	return quantities


def _cutting_grn_consumed_rows(cls_doc, *, split_by_fabric_type=False):
	from essdee_yrp.fabric_requirement import get_fabric_type

	quantities = {}
	colours = {}
	main_label = get_fabric_type("cloth")
	for row in cls_doc.cutting_laysheet_details:
		key = (row.cloth_item_variant, main_label) if split_by_fabric_type else (row.cloth_item_variant, "")
		quantities[key] = quantities.get(key, 0.0) + flt(row.used_weight)
		colours.setdefault(key, set()).add(_attribute_value(row.colour))
	for row in cls_doc.cutting_laysheet_accessory_details:
		ft = get_fabric_type("accessory", row.get("accessory")) if (split_by_fabric_type and row.get("accessory")) else ""
		key = (row.cloth_item_variant, ft)
		quantities[key] = quantities.get(key, 0.0) + flt(row.weight)
	rows = []
	for (variant, fabric_type), quantity in quantities.items():
		if quantity <= 0:
			continue
		item = get_parent_item(variant)
		rows.append(
			{
				"item_variant": variant,
				"fabric_type": fabric_type,
				"qty": quantity,
				"uom": frappe.get_cached_value("Item", item, "stock_uom"),
				"colours": colours.get((variant, fabric_type), set()),
			}
		)
	return rows


def calculate_cutting_consumption_plan(grn):
	"""Allocate weighed cloth/accessories across exact cutting output rows.

	The physical input total is authoritative. Accessory inputs return to their
	own receipt rows; the remaining cloth is distributed across the panel
	quantities of the colours it was laid for, so each colour's panels carry
	only that colour's cloth value.
	The final panel receives the residual so rounding cannot lose cloth. Every output has
	a deterministic production-value lineage without pretending that historical
	multi-output GRNs can be reconstructed the same way after migration.
	"""
	from yrp.stock.utils import get_conversion_factor, get_stock_balance
	from yrp.yrp.doctype.yrp_work_order.yrp_work_order import _stock_dimension_values

	from essdee_yrp.fabric_grn import QTY_TOLERANCE

	if not grn.get("cutting_laysheet") or not grn.get("against_id"):
		return []
	cls_doc = frappe.get_doc("SD YRP Cutting LaySheet", grn.cutting_laysheet)
	plan_work_order = frappe.db.get_value("SD YRP Cutting Plan", cls_doc.cutting_plan, "work_order")
	if not plan_work_order or plan_work_order != grn.against_id:
		frappe.throw(
			_("Cutting LaySheet {0} belongs to Work Order {1}, not GRN Work Order {2}.").format(
				cls_doc.name,
				plan_work_order or _("an unlinked Cutting Plan"),
				grn.against_id,
			)
		)
	work_order = frappe.get_doc("YRP Work Order", grn.against_id)
	deliverables = {}
	has_typed_deliverables = False
	for row in work_order.get("deliverables") or []:
		if row.get("is_calculated"):
			deliverables.setdefault((row.item_variant, row.uom), []).append(row)
			if row.get("fabric_type"):
				has_typed_deliverables = True
	outputs = [row for row in grn.get("items") or [] if flt(row.get("stock_qty") or row.get("quantity")) > 0]
	if not outputs:
		return []
	accessory_quantities = _cutting_accessory_quantities(cls_doc)
	accessory_quantities_by_type = _cutting_accessory_quantities_by_type(cls_doc)
	panel_outputs = [row for row in outputs if row.item_variant not in accessory_quantities]
	packing_attribute = frappe.get_cached_value(
		"YRP Item Production Detail", work_order.production_detail, "packing_attribute"
	)
	panel_colours = {
		row.item_variant: get_variant_attr_details(row.item_variant).get(packing_attribute)
		for row in panel_outputs
	}
	plan = []
	for consumed in _cutting_grn_consumed_rows(cls_doc, split_by_fabric_type=has_typed_deliverables):
		candidates = deliverables.get((consumed["item_variant"], consumed.get("uom")), [])
		if not candidates:
			frappe.throw(
				_("Cutting input {0} ({1}) is not a calculated Deliverable in Work Order {2}.").format(
					consumed["item_variant"], consumed.get("uom") or "", work_order.name
				)
			)
		consumed_ft = consumed.get("fabric_type") or ""
		if len(candidates) > 1 and consumed_ft:
			typed_candidates = [row for row in candidates if (row.get("fabric_type") or "") == consumed_ft]
			if typed_candidates:
				candidates = typed_candidates
		if len(candidates) > 1:
			frappe.throw(
				_(
					"Cutting input {0} ({1}) matches multiple calculated Deliverables in Work Order {2}. Consolidate or distinguish their Stock Dimensions before creating the LaySheet GRN."
				).format(
					consumed["item_variant"],
					consumed.get("uom") or "",
					work_order.name,
				)
			)
		source = candidates[0]
		conversion = get_conversion_factor(source.item_variant, source.uom)
		factor = flt(conversion.get("conversion_factor")) or 1
		input_stock_qty = flt(consumed["qty"]) * factor
		dimensions = _stock_dimension_values(work_order, source)
		# Like production_api, only the cutter's stock gates this input, never its
		# own DC quantity: an Actual Dia LaySheet converts other delivered cloth
		# into it. The stock ledger rejects a shortfall when the GRN posts.
		_balance, balance_rate = get_stock_balance(
			source.item_variant,
			grn.from_warehouse,
			posting_date=grn.posting_date,
			posting_time=grn.posting_time,
			with_valuation_rate=True,
			**dimensions,
		)
		if has_typed_deliverables and consumed_ft:
			acc_qty = flt(accessory_quantities_by_type.get((source.item_variant, consumed_ft))) * factor
			acc_outputs = [
				row
				for row in outputs
				if row.item_variant == source.item_variant
				and (not row.get("fabric_type") or row.get("fabric_type") == consumed_ft)
			]
			if acc_qty <= 0:
				acc_outputs = []
		else:
			acc_qty = flt(accessory_quantities.get(source.item_variant)) * factor
			acc_outputs = [row for row in outputs if row.item_variant == source.item_variant]
		allocations = _allocate_cutting_input(
			input_stock_qty,
			acc_qty,
			acc_outputs,
			[row for row in panel_outputs if panel_colours[row.item_variant] in consumed["colours"]],
		)
		assigned_stock_qty = 0.0
		for output, share in allocations:
			assigned_stock_qty += share
			if share <= QTY_TOLERANCE:
				continue
			plan.append(
				{
					"goods_received_note_item": output.name,
					"received_item_variant": output.item_variant,
					"item_variant": source.item_variant,
					"quantity": share / factor,
					"stock_qty": share,
					"uom": source.uom,
					"stock_uom": conversion.get("stock_uom") or source.uom,
					"conversion_factor": factor,
					"work_order_deliverable": source.name,
					"valuation_rate": flt(source.get("valuation_rate") or source.get("rate") or balance_rate),
					"dimensions": dimensions,
					"set_combination": output.get("set_combination") or {},
				}
			)
		if abs(assigned_stock_qty - input_stock_qty) > QTY_TOLERANCE:
			frappe.throw(_("Cutting input allocation did not conserve stock quantity."))
	return plan


def _allocate_cutting_input(input_qty, accessory_qty, accessory_outputs, panel_outputs):
	"""Return accessory value to its own SKU; allocate only cut cloth to panels."""
	tolerance = 0.000001
	returned_qty = sum(flt(row.get("stock_qty") or row.get("quantity")) for row in accessory_outputs)
	if abs(returned_qty - accessory_qty) > tolerance or accessory_qty > input_qty + tolerance:
		frappe.throw(_("Cutting accessory receipt quantity must match the LaySheet accessory weight."))
	allocations = [(row, flt(row.get("stock_qty") or row.get("quantity"))) for row in accessory_outputs]
	remaining = input_qty - accessory_qty
	if remaining <= tolerance:
		return allocations
	total = sum(flt(row.get("stock_qty") or row.get("quantity")) for row in panel_outputs)
	if total <= 0:
		frappe.throw(_("Cutting cloth consumption requires panel receipt rows."))
	assigned = 0.0
	for index, row in enumerate(panel_outputs):
		share = (
			remaining - assigned
			if index == len(panel_outputs) - 1
			else remaining * flt(row.get("stock_qty") or row.get("quantity")) / total
		)
		allocations.append((row, share))
		assigned += share
	return allocations


@frappe.whitelist()
def create_grn_entry(doc_name):
	cls_doc = frappe.get_doc("SD YRP Cutting LaySheet", doc_name)
	cls_doc.check_permission("write")
	_lock_cutting_laysheet(doc_name)
	cls_doc.reload()
	if cls_doc.status != "Bundles Generated":
		frappe.throw(
			f"A cutting GRN can only be created from a Bundles Generated Cutting "
			f"LaySheet, not {cls_doc.status}."
		)
	active_grn = _get_active_cutting_grn(doc_name)
	if active_grn:
		if active_grn.docstatus == 1:
			return active_grn.name
		frappe.throw(
			f"Draft Goods Received Note {active_grn.name} already exists against "
			f"this Cutting LaySheet. Submit or cancel it first."
		)
	work_order_name, production_detail = frappe.get_value(
		"SD YRP Cutting Plan",
		cls_doc.cutting_plan,
		["work_order", "production_detail"],
	)
	if not work_order_name:
		return None

	work_order = frappe.get_doc("YRP Work Order", work_order_name)
	work_order.check_permission("read")
	item_name = frappe.get_value("SD YRP Lot", cls_doc.lot, "item")
	defaults, receipt_rows = _cutting_grn_output_rows(
		cls_doc,
		work_order,
		item_name,
		production_detail,
	)
	if not receipt_rows:
		frappe.throw("Cutting LaySheet did not produce any receivable quantity.")

	grn = frappe.new_doc("YRP Goods Received Note")
	# A label-print GRN records the cutting output at the cutting unit.  The
	# later Cut Panel Movement / Stock Entry is the transaction that moves the
	# panels from that unit to the Work Order's delivery location.  Keeping the
	# normal Work Order delivery defaults here would incorrectly send the output
	# to transit immediately and leave no stock at the cutting unit for that
	# movement (the F15 production flow also used the supplier at both ends).
	cutting_warehouse = defaults.get("from_warehouse")
	grn.update(
		{
			"against": "YRP Work Order",
			"against_id": work_order.name,
			"posting_date": nowdate(),
			"posting_time": now(),
			"delivery_date": nowdate(),
			"process_name": defaults.get("process_name"),
			"item": defaults.get("item"),
			"production_detail": defaults.get("production_detail"),
			"supplier": defaults.get("supplier"),
			"delivery_location": defaults.get("supplier"),
			"delivery_location_name": defaults.get("supplier_name"),
			"supplier_address": work_order.get("supplier_address"),
			"supplier_address_display": work_order.get("supplier_address_details"),
			"delivery_address": work_order.get("supplier_address"),
			"delivery_address_display": work_order.get("supplier_address_details"),
			"from_warehouse": cutting_warehouse,
			"to_warehouse": cutting_warehouse,
			"is_internal_unit": 0,
			"is_manual_entry": work_order.get("is_manual_entry"),
			"vehicle_no": "NA",
			"supplier_document_no": "NA",
			"cutting_laysheet": doc_name,
		}
	)
	for dimension in ("lot", "received_type"):
		if defaults.get(dimension) and grn.meta.get_field(dimension):
			grn.set(dimension, defaults[dimension])
	grn.set("items", receipt_rows)

	grn.flags.from_cls = True
	grn.insert()
	grn.submit()
	return grn.name


@frappe.whitelist()
def cancel_laysheet(doc_name):
	doc = frappe.get_doc("SD YRP Cutting LaySheet", doc_name)
	doc.check_permission("write")
	if "System Manager" not in frappe.get_roles():
		frappe.throw("Only a System Manager can cancel a Cutting LaySheet")
	_lock_cutting_laysheet(doc_name)
	doc.reload()
	if doc.status == "Cancelled":
		frappe.throw("This Cutting LaySheet is already Cancelled")
	if has_moved_bundles(doc_name):
		frappe.throw("Some panels are moved, can't cancel the Cutting LaySheet")
	previous_status = doc.status
	doc.status = "Cancelled"
	if doc.goods_received_note:
		# Return the consumed input dia before converting it back to the Actual Dia.
		grn_doc = frappe.get_doc("YRP Goods Received Note", doc.goods_received_note)
		grn_doc.cancel()
		update_cloth_stock(doc, 1, -1)
		if frappe.db.exists(
			"SD YRP Cut Bundle Movement Ledger",
			{
				"voucher_type": doc.doctype,
				"voucher_no": doc.name,
				"is_cancelled": 0,
			},
		):
			cancel_cut_bundle(doc, is_cancelled=1)
	doc.goods_received_note = None
	# Save Cancelled first so the recalculation no longer counts this LaySheet as Label Printed.
	_save_laysheet_terminal_transition(doc)
	if previous_status == "Label Printed":
		if doc.cutting_plan:
			from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan import (
				calculate_laysheets,
			)

			calculate_laysheets(doc.cutting_plan)
			update_cutting_plan_dates(doc.cutting_plan)
		elif doc.cutting_order:
			calculate_cutting_order_laysheets(doc.cutting_order)


@frappe.whitelist()
def update_label_print_status(doc_name):
	doc = frappe.get_doc("SD YRP Cutting LaySheet", doc_name)
	doc.check_permission("write")
	if "System Manager" not in frappe.get_roles():
		frappe.throw("Only a System Manager can restore Label Printed status")
	_lock_cutting_laysheet(doc_name)
	doc.reload()
	if doc.status != "Bundles Generated" or not doc.reverted:
		frappe.throw("Only a reverted Cutting LaySheet can restore Label Printed status")
	parent_dt, parent_name = get_parent_ref(doc)
	if has_work_order(parent_dt, parent_name):
		wo = frappe.get_value("SD YRP Cutting Plan", parent_name, "work_order")
		if wo:
			active_grn = _get_active_cutting_grn(doc_name)
			if not active_grn:
				# Revert Labels reverses the Dia-conversion SLEs. A manual
				# recovery must reapply them before recreating the GRN.
				update_cloth_stock(doc, -1, 1)
			grn = create_grn_entry(doc_name)
			doc.goods_received_note = grn
			if _bundle_movement_enabled(doc):
				create_cut_bundle_ledger(doc)
	doc.status = "Label Printed"
	doc.reverted = 0
	_save_laysheet_terminal_transition(doc)
	if doc.cutting_plan:
		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan import calculate_laysheets

		calculate_laysheets(doc.cutting_plan)
	elif doc.cutting_order:
		calculate_cutting_order_laysheets(doc.cutting_order)
	return {
		"status": doc.status,
		"goods_received_note": doc.goods_received_note,
	}


@frappe.whitelist()
def get_primary_values(cutting_laysheet):
	from essdee_yrp.cutting.parent_adapter import get_primary_sizes as adapter_get_sizes

	cls_doc = frappe.get_doc("SD YRP Cutting LaySheet", cutting_laysheet)
	cls_doc.check_permission("read")
	parent_dt, parent_name = get_parent_ref(cls_doc)
	return adapter_get_sizes(parent_dt, parent_name)


def update_cutting_plan_dates(cutting_plan):
	"""Recalculate cutting_start_date and cutting_end_date on Cutting Plan from its LaySheets."""
	# Start date = creation date of Lay 1, fallback to earliest non-cancelled LaySheet
	lay1_creation = frappe.db.sql(
		"""
		SELECT creation FROM `tabSD YRP Cutting LaySheet`
		WHERE cutting_plan = %s AND status != 'Cancelled'
		ORDER BY lay_no ASC LIMIT 1
	""",
		cutting_plan,
	)
	start_date = getdate(lay1_creation[0][0]) if lay1_creation else None

	# End date = max bundle_generated_date across all non-cancelled LaySheets
	end_date = frappe.db.sql(
		"""
		SELECT MAX(bundle_generated_date)
		FROM `tabSD YRP Cutting LaySheet`
		WHERE cutting_plan = %s AND status != 'Cancelled' AND bundle_generated_date IS NOT NULL
	""",
		cutting_plan,
	)[0][0]

	frappe.db.set_value(
		"SD YRP Cutting Plan",
		cutting_plan,
		{
			"cutting_start_date": start_date,
			"cutting_end_date": end_date,
		},
		update_modified=False,
	)
	apply_cutting_plan(cutting_plan)


def update_cutting_order_dates(cutting_order):
	"""Recalculate cutting_start_date and cutting_end_date on Cutting Order from its LaySheets."""
	lay1_creation = frappe.db.sql(
		"""
		SELECT creation FROM `tabSD YRP Cutting LaySheet`
		WHERE cutting_order = %s AND status != 'Cancelled'
		ORDER BY lay_no ASC LIMIT 1
	""",
		cutting_order,
	)
	start_date = getdate(lay1_creation[0][0]) if lay1_creation else None

	end_date = frappe.db.sql(
		"""
		SELECT MAX(bundle_generated_date)
		FROM `tabSD YRP Cutting LaySheet`
		WHERE cutting_order = %s AND status != 'Cancelled' AND bundle_generated_date IS NOT NULL
	""",
		cutting_order,
	)[0][0]

	frappe.db.set_value(
		"SD YRP Cutting Order",
		cutting_order,
		{
			"cutting_start_date": start_date,
			"cutting_end_date": end_date,
		},
		update_modified=False,
	)


def calculate_cutting_order_laysheets(cutting_order):
	"""Recalculate completed/incomplete JSON for a Cutting Order from its LaySheets."""
	co_doc = frappe.get_doc("SD YRP Cutting Order", cutting_order)
	cod = frappe.get_cached_doc("SD YRP Cutting Order Detail", co_doc.cutting_order_detail)

	# Re-submit to regenerate fresh completed/incomplete JSON
	data = json.loads(co_doc.items_json)

	# Get sizes
	sizes = []
	for attr_row in cod.item_attributes:
		if attr_row.attribute == cod.primary_attribute and attr_row.mapping:
			mapping_doc = get_mapping_document(attr_row.mapping, cached=True)
			sizes = [_attribute_value(v.attribute_value) for v in mapping_doc.values]
			break

	# Build panels
	import copy

	if cod.is_set_item:
		panels = {}
		stiching_attrs = {cod.stiching_attribute: {}}
		for row in cod.stiching_item_details:
			panels.setdefault(_attribute_value(row.set_item_attribute_value), {})
			panels[_attribute_value(row.set_item_attribute_value)][
				_attribute_value(row.stiching_attribute_value)
			] = 0
			stiching_attrs[cod.stiching_attribute].setdefault(
				_attribute_value(row.set_item_attribute_value), []
			)
			stiching_attrs[cod.stiching_attribute][_attribute_value(row.set_item_attribute_value)].append(
				_attribute_value(row.stiching_attribute_value)
			)
	else:
		panels = {}
		stiching_attrs = {cod.stiching_attribute: []}
		for row in cod.stiching_item_details:
			panels[_attribute_value(row.stiching_attribute_value)] = 0
			stiching_attrs[cod.stiching_attribute].append(_attribute_value(row.stiching_attribute_value))

	total_qty = {size: 0 for size in sizes}
	completed_items = []
	incomplete_items = []

	for item in data.get("items", []):
		colour = _attribute_value(item.get("colour", ""))
		attributes = {cod.packing_attribute: colour}
		item_keys = {}
		if cod.is_set_item:
			part = _attribute_value(item.get("part", ""))
			attributes[cod.set_item_attribute] = part
			item_keys = {"major_colour": item.get("major_colour", colour), "major_part": part}

		comp_item = {
			"attributes": copy.deepcopy(attributes),
			"values": {size: 0 for size in sizes},
			"completed": False,
			"completed_date": None,
		}
		if cod.is_set_item:
			comp_item["item_keys"] = copy.deepcopy(item_keys)
		completed_items.append(comp_item)

		inc_item = {
			"attributes": copy.deepcopy(attributes),
			"completed": False,
			"completed_date": None,
		}
		if cod.is_set_item:
			inc_item["item_keys"] = copy.deepcopy(item_keys)
			inc_item["values"] = {size: copy.deepcopy(panels.get(part, {})) for size in sizes}
		else:
			inc_item["values"] = {size: copy.deepcopy(panels) for size in sizes}
		incomplete_items.append(inc_item)

	completed = {
		"items": completed_items,
		"total_qty": total_qty,
		"is_set_item": cod.is_set_item,
		"pack_attr": cod.packing_attribute,
		"stiching_attr": cod.stiching_attribute,
		"primary_attribute_values": sizes,
	}
	if cod.is_set_item:
		completed["set_item_attr"] = cod.set_item_attribute
	completed.update(stiching_attrs)

	incomplete = {
		"items": incomplete_items,
		"total_qty": copy.deepcopy(total_qty),
		"is_set_item": cod.is_set_item,
		"pack_attr": cod.packing_attribute,
		"stiching_attr": cod.stiching_attribute,
		"primary_attribute_values": sizes,
	}
	if cod.is_set_item:
		incomplete["set_item_attr"] = cod.set_item_attribute
	incomplete.update(copy.deepcopy(stiching_attrs))

	frappe.db.set_value(
		"SD YRP Cutting Order",
		cutting_order,
		{
			"completed_items_json": json.dumps(completed),
			"incomplete_items_json": json.dumps(incomplete),
		},
		update_modified=False,
	)

	# Replay all label-printed laysheets
	cls_list = frappe.get_list(
		"SD YRP Cutting LaySheet",
		filters={"cutting_order": cutting_order, "status": "Label Printed"},
		pluck="name",
	)
	for cls in cls_list:
		apply_laysheet_to_parent(frappe.get_doc("SD YRP Cutting LaySheet", cls))

	co_doc.reload()
	co_doc.run_method("on_update_after_submit")


CuttingLaySheet = SDYRPCuttingLaySheet

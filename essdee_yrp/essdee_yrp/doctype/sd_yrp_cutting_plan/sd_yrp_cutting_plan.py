import copy
from datetime import datetime

# Copyright (c) 2024, Essdee and contributors
# For license information, please see license.txt
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now, sbool
from yrp import attribute_links as attribute_db
from yrp.attribute_links import value as _attribute_value
from yrp.attribute_read_context import attribute_read_scope
from yrp.utils import update_if_string_instance
from yrp.yrp.doctype.yrp_item.yrp_item import get_attribute_details, get_or_create_variant
from yrp.yrp.doctype.yrp_item_production_detail.yrp_item_production_detail import get_ipd_primary_values

from essdee_yrp.cutting.cloth_substitution import expand_cutting_rows
from essdee_yrp.cutting.cloth_usage import recompute_cutting_plan_cloth_usage
from essdee_yrp.cutting.laysheet_jobs import enqueue_tracked_job
from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet.sd_yrp_cutting_laysheet import (
	_save_laysheet_terminal_transition,
	apply_laysheet_to_parent,
)
from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import get_dia_attribute
from essdee_yrp.essdee_yrp.doctype.sd_yrp_lot.sd_yrp_lot import fetch_order_item_details
from essdee_yrp.fabric_requirement import calculate_cloth, get_cloth_combination, get_stitching_combination
from essdee_yrp.fabric_substitution import substitution_index
from essdee_yrp.print_helpers import set_attribute_display_values

DEFAULT_PIECE_WEIGHT_TOLERANCE = 0.003
VERIFIED = "Verified"
LAYSHEET_LOCKED_FIELDS = {"cutting_location": "Cutting Location", "is_manual_entry": "Is Manual Entry"}


def _get_submitted_cutting_plan(name, permission="write"):
	doc = frappe.get_doc("SD YRP Cutting Plan", name)
	doc.check_permission(permission)
	if doc.docstatus != 1:
		frappe.throw(_("Cutting Plan {0} must be submitted for this action.").format(name))
	return doc


def get_mrp_piece_weight_tolerance():
	return (
		flt(frappe.db.get_single_value("SD YRP MRP Settings", "piece_weight_tolerance"))
		or DEFAULT_PIECE_WEIGHT_TOLERANCE
	)


def has_cls_grammage_approval_role(user=None):
	settings = frappe.get_single("SD YRP MRP Settings")
	approval_roles = [row.role for row in (settings.get("cls_grammage_approval_roles") or [])]
	if not approval_roles:
		return False

	user_roles = frappe.get_roles(user or frappe.session.user)
	return bool(set(approval_roles) & set(user_roles))


@frappe.whitelist()
def can_change_approval_grammage():
	return has_cls_grammage_approval_role()


def approve_pending_laysheets_within_tolerance(cutting_plan, piece_weight_tolerance):
	approved_laysheets = []
	laysheets = frappe.get_all(
		"SD YRP Cutting LaySheet",
		filters={
			"cutting_plan": cutting_plan,
			"status": "Approval Pending",
		},
		fields=["name", "piece_weight", "required_pcs_weight"],
	)

	for laysheet in laysheets:
		diff = abs(flt(laysheet.piece_weight) - flt(laysheet.required_pcs_weight))
		if diff > piece_weight_tolerance:
			continue

		cls_doc = frappe.get_doc("SD YRP Cutting LaySheet", laysheet.name)
		cls_doc.approved_by = frappe.session.user
		cls_doc.status = "Bundles Generated"
		_save_laysheet_terminal_transition(cls_doc, ignore_permissions=True)
		approved_laysheets.append(laysheet.name)

	return approved_laysheets


def add_grammage_change_log(cutting_plan, from_tolerance, to_tolerance):
	if from_tolerance == to_tolerance:
		return

	idx = frappe.db.sql(
		"""
		SELECT COALESCE(MAX(idx), 0) + 1
		FROM `tabSD YRP Cutting Plan Grammage Change Log`
		WHERE parent = %s
			AND parentfield = 'grammage_change_logs'
		""",
		(cutting_plan,),
	)[0][0]
	docstatus = frappe.db.get_value("SD YRP Cutting Plan", cutting_plan, "docstatus")
	frappe.get_doc(
		{
			"doctype": "SD YRP Cutting Plan Grammage Change Log",
			"parent": cutting_plan,
			"parenttype": "SD YRP Cutting Plan",
			"parentfield": "grammage_change_logs",
			"docstatus": docstatus,
			"idx": idx,
			"from_grammage_allowance": from_tolerance,
			"to_grammage_allowance": to_tolerance,
			"changed_by": frappe.session.user,
			"changed_on": now(),
		}
	).insert(ignore_permissions=True)


@frappe.whitelist()
def change_approval_grammage(doc_name, piece_weight_tolerance):
	_get_submitted_cutting_plan(doc_name)
	if not has_cls_grammage_approval_role():
		frappe.throw("You do not have the required role to change approval grammage")

	if not frappe.db.exists("SD YRP Cutting Plan", doc_name):
		frappe.throw("Cutting Plan not found")

	piece_weight_tolerance = flt(piece_weight_tolerance)
	if piece_weight_tolerance <= 0:
		frappe.throw("Grammage Allowance must be greater than zero")

	old_piece_weight_tolerance = flt(
		frappe.db.get_value("SD YRP Cutting Plan", doc_name, "piece_weight_tolerance")
	)
	frappe.db.set_value("SD YRP Cutting Plan", doc_name, "piece_weight_tolerance", piece_weight_tolerance)
	add_grammage_change_log(doc_name, old_piece_weight_tolerance, piece_weight_tolerance)
	approved_laysheets = approve_pending_laysheets_within_tolerance(doc_name, piece_weight_tolerance)
	frappe.msgprint(
		f"Approval grammage changed successfully. {len(approved_laysheets)} pending LaySheet(s) approved.",
		indicator="green",
		alert=True,
	)
	return {
		"piece_weight_tolerance": piece_weight_tolerance,
		"approved_laysheets": approved_laysheets,
	}


def has_merchandising_manager_role(user=None):
	role = frappe.db.get_single_value("SD YRP MRP Settings", "merchandising_manager_role")
	return bool(role and role in frappe.get_roles(user))


def get_verification_blocker(cutting_plan_doc):
	"""Why the session user cannot verify this plan, or "" when they can."""
	if not has_merchandising_manager_role():
		return _("Only the Merchandising Manager Role set in SD YRP MRP Settings can verify Cutting Plans.")
	if cutting_plan_doc.cp_status != "Completed":
		return _("Cutting Plan {0} must be Completed before it can be verified. Its status is {1}.").format(
			cutting_plan_doc.name, cutting_plan_doc.cp_status or _("Draft")
		)
	if cutting_plan_doc.verification_status == VERIFIED:
		return _("Cutting Plan {0} is already Verified.").format(cutting_plan_doc.name)
	return ""


@frappe.whitelist(methods=["POST"])
def verify_cutting_plan(cutting_plan, comments=None):
	"""Mark a Completed plan Verified without re-running submit-time status updates; records a Version."""
	cutting_plan_doc = frappe.get_doc("SD YRP Cutting Plan", cutting_plan)
	if blocker := get_verification_blocker(cutting_plan_doc):
		frappe.throw(blocker, title=_("Cannot Verify Cutting Plan"))
	cutting_plan_doc.load_doc_before_save()
	cutting_plan_doc.db_set(
		{"verification_status": VERIFIED, "verification_comments": (comments or "").strip() or None}, notify=True
	)
	cutting_plan_doc.save_version()
	return cutting_plan_doc.verification_status


def has_cutting_laysheets(cutting_plan):
	"""Any LaySheet (draft, submitted or cancelled) created against this plan."""
	return bool(cutting_plan and frappe.db.exists("SD YRP Cutting LaySheet", {"cutting_plan": cutting_plan}))


class SDYRPCuttingPlan(Document):
	def validate(self):
		self.validate_laysheet_locked_fields()

	def before_update_after_submit(self):
		self.validate_laysheet_locked_fields()

	def validate_laysheet_locked_fields(self):
		before = None if self.is_new() else self.get_doc_before_save()
		if not before:
			return
		changed = [
			label
			for fieldname, label in LAYSHEET_LOCKED_FIELDS.items()
			if (self.get(fieldname) or None) != (before.get(fieldname) or None)
		]
		if changed and has_cutting_laysheets(self.name):
			frappe.throw(
				_("{0} cannot be changed because LaySheets exist for Cutting Plan {1}.").format(
					" and ".join(_(label) for label in changed), self.name
				)
			)

	def before_print(self, settings=None):
		set_attribute_display_values(self)

	def on_cancel(self):
		self.db_set("cp_status", "Cancelled")

	def on_update_after_submit(self):
		if self.docstatus == 2:
			return
		if self.no_of_colours == 0:
			self.no_of_colours = self.get_no_of_colours()

		updated_status = self._fabric_receipt_status() or self._completion_status()

		completed_colours = self.get_completed_colours(updated_status)
		frappe.db.sql(
			"""
				UPDATE `tabSD YRP Cutting Plan Cloth Detail` SET balance_weight = weight - used_weight
				WHERE parent = %s AND parentfield = 'cutting_plan_cloth_details'
			""",
			(self.name,),
		)
		frappe.db.set_value(self.doctype, self.name, "cp_status", updated_status)
		frappe.db.set_value(self.doctype, self.name, "no_of_colours_completed", completed_colours)
		frappe.db.set_value(self.doctype, self.name, "no_of_colours", self.no_of_colours)
		self.reload()

	def _fabric_receipt_status(self):
		if self.cp_status not in ["Planned", "Ready to Cut", "Fabric Partially Received"]:
			return None
		if not any(flt(row.weight) > 0 for row in self.cutting_plan_cloth_details or []):
			return "Planned"
		percent = frappe.db.get_single_value("SD YRP MRP Settings", "cloth_allowance_percentage")
		for row in self.cutting_plan_cloth_details:
			if row.weight < row.required_weight:
				percent_weight = (row.weight / 100) * percent
				if row.weight < (row.required_weight - percent_weight):
					return "Fabric Partially Received"
		return "Ready to Cut"

	def _completion_status(self):
		completed_json = update_if_string_instance(self.completed_items_json)
		completed = [row["completed"] for row in completed_json["items"]]
		if all(completed):
			return "Completed"
		if any(completed):
			return "Partially Completed"
		return "Cutting In Progress"

	def get_completed_colours(self, status):
		if status in ["Draft", "Planned", "Ready to Cut", "Cutting In Progress", "Completed"]:
			return self.no_of_colours

		if status == "Partially Completed":
			completed_json = update_if_string_instance(self.completed_items_json)
			count = 0
			for row in completed_json["items"]:
				if row["completed"]:
					count += 1
			return count

		if status == "Fabric Partially Received":
			percent = frappe.db.get_single_value("SD YRP MRP Settings", "cloth_allowance_percentage")
			received_cloths = []
			for row in self.cutting_plan_cloth_details:
				if row.weight < row.required_weight:
					percent_weight = (row.weight / 100) * percent
					if row.weight >= (row.required_weight - percent_weight):
						received_cloths.append(row.cloth_item_variant)
				else:
					received_cloths.append(row.cloth_item_variant)

			ipd_doc = frappe.get_cached_doc("YRP Item Production Detail", self.production_detail)
			item_attributes = get_attribute_details(self.item)
			cloth_combination = get_cloth_combination(ipd_doc)
			stitching_combination = get_stitching_combination(ipd_doc)
			cloth_detail = {}
			for cloth in ipd_doc.cloth_detail:
				cloth_detail[cloth.name1] = cloth.cloth

			cloth_details = {}
			for item in self.items:
				variant = frappe.get_doc("Item", item.item_variant)
				attr_details = item_attribute_details(variant, item_attributes)
				set_combination = update_if_string_instance(item.set_combination)
				major_colour = set_combination.get("major_colour")
				colour = attr_details[ipd_doc.packing_attribute] + "-" + major_colour
				if ipd_doc.is_set_item:
					part = attr_details[ipd_doc.set_item_attribute]
					colour = colour + "-" + part

				cloth_details.setdefault(colour, [])
				c = calculate_cloth(
					ipd_doc, attr_details, item.quantity, cloth_combination, stitching_combination
				)
				for c1 in c:
					variant = get_or_create_variant(
						cloth_detail[c1["cloth_type"]],
						{
							ipd_doc.packing_attribute: _attribute_value(c1["colour"]),
							get_dia_attribute(): _attribute_value(c1["dia"]),
						},
					)
					if variant not in cloth_details[colour]:
						cloth_details[colour].append(variant)

			no_of_completed = 0
			for colour in cloth_details:
				check = True
				for variant in cloth_details[colour]:
					if variant not in received_cloths:
						check = False
						break
				if check:
					no_of_completed += 1

			return no_of_completed

		return 0

	def autoname(self):
		self.naming_series = "CP-.YY..MM.-.{#####}."

	def onload(self):
		items = fetch_order_item_details(self.items, self.production_detail)
		self.set_onload("item_details", items)

		cloth_items = fetch_cloth_details(self.cutting_plan_cloth_details)
		self.set_onload("item_cloth_details", cloth_items)

		accessory_items = fetch_cloth_details(self.cutting_plan_accessory_details)
		self.set_onload("item_accessory_details", accessory_items)
		self.set_onload("has_laysheets", has_cutting_laysheets(self.name))
		self.set_onload("can_verify", not get_verification_blocker(self))

	def validate_work_order_lot(self):
		if not self.work_order:
			return
		work_order_lot = frappe.db.get_value("YRP Work Order", self.work_order, "lot")
		if work_order_lot != self.lot:
			frappe.throw(
				_("Work Order {0} belongs to Lot {1}, not Lot {2}.").format(
					self.work_order, work_order_lot, self.lot
				)
			)

	def before_validate(self):
		self.validate_work_order_lot()
		if self.docstatus == 0 and self.amended_from:
			self.cp_status = "Draft"
		if not flt(self.piece_weight_tolerance):
			self.piece_weight_tolerance = get_mrp_piece_weight_tolerance()

		if self.is_new():
			self.version = "V3"
			if self.get("item_details"):
				x, y = get_complete_incomplete_structure(self.production_detail, self.item_details)
				self.completed_items_json = x
				self.incomplete_items_json = y

		if self.get("item_details"):
			items = save_item_details(self.item_details)
			self.set("items", items)

		if self.get("item_cloth_details"):
			items = save_item_cloth_details(self.item_cloth_details)
			self.set("cutting_plan_cloth_details", items)

	def get_no_of_colours(self):
		total_rows = len(self.items)
		total_sizes = len(get_ipd_primary_values(self.production_detail))
		return total_rows / total_sizes

	def before_submit(self):
		if not self.cutting_plan_cloth_details:
			_generate_cloth_requirements(self, preserve_operational_values=False)

		self.no_of_colours = self.get_no_of_colours()
		percent = frappe.db.get_single_value("SD YRP MRP Settings", "cloth_allowance_percentage")
		check = True
		all_zero = True
		for row in self.cutting_plan_cloth_details:
			if row.weight > 0:
				all_zero = False
			if row.weight < row.required_weight:
				percent_weight = (row.weight / 100) * percent
				if row.weight < (row.required_weight - percent_weight):
					check = False

		if all_zero:
			self.cp_status = "Planned"
		elif not check:
			self.cp_status = "Fabric Partially Received"
		else:
			self.cp_status = "Ready to Cut"


def get_complete_incomplete_structure(ipd, item_details):
	ipd_doc = frappe.get_doc("YRP Item Production Detail", ipd)
	stiching_attrs = None
	panels = {}
	item_details = update_if_string_instance(item_details)
	x = item_details
	x = x[0]
	x = add_additional_attributes(ipd_doc, x)
	if ipd_doc.is_set_item:
		panels, stiching_attrs = get_set_item_panels(ipd_doc, panels)
	else:
		panels, stiching_attrs = get_item_panels(ipd_doc, panels)
	y = copy.deepcopy(x)
	completed_items_json = get_complete_cut_structure(x, stiching_attrs)
	incomplete_items_json = get_incomplete_cut_structure(ipd_doc, panels, stiching_attrs, y)
	return completed_items_json, incomplete_items_json


def get_item_panels(ipd_doc, panels):
	stiching_attrs = {ipd_doc.stiching_attribute: []}
	for item in ipd_doc.stiching_item_details:
		panels[_attribute_value(item.stiching_attribute_value)] = 0
		stiching_attrs[ipd_doc.stiching_attribute].append(_attribute_value(item.stiching_attribute_value))
	return panels, stiching_attrs


def get_complete_cut_structure(x, stiching_attrs):
	for item in x["items"]:
		for val in item["values"]:
			item["values"][val] = 0
		item["completed"] = False
		item["completed_date"] = None
	x = x | stiching_attrs
	return x


def get_incomplete_cut_structure(ipd_doc, panels, stiching_attrs, y):
	if ipd_doc.is_set_item:
		for item in y["items"]:
			for val in item["values"]:
				item["values"][val] = panels[item["attributes"][ipd_doc.set_item_attribute]].copy()
	else:
		for item in y["items"]:
			for val in item["values"]:
				item["values"][val] = panels.copy()
	y = y | stiching_attrs
	return y


def add_additional_attributes(ipd_doc, x):
	x["is_set_item"] = ipd_doc.is_set_item
	x["set_item_attr"] = ipd_doc.set_item_attribute
	x["stiching_attr"] = ipd_doc.stiching_attribute
	x["pack_attr"] = ipd_doc.packing_attribute
	total_qty = {}
	for item in x["primary_attribute_values"]:
		total_qty[item] = 0
	x["total_qty"] = total_qty

	return x


def get_set_item_panels(ipd_doc, panels):
	m = {ipd_doc.stiching_attribute: {}}
	for item in ipd_doc.stiching_item_details:
		if _attribute_value(item.set_item_attribute_value) in panels:
			panels[_attribute_value(item.set_item_attribute_value)][
				_attribute_value(item.stiching_attribute_value)
			] = 0
			m[ipd_doc.stiching_attribute][_attribute_value(item.set_item_attribute_value)].append(
				_attribute_value(item.stiching_attribute_value)
			)
		else:
			panels[_attribute_value(item.set_item_attribute_value)] = {}
			panels[_attribute_value(item.set_item_attribute_value)][
				_attribute_value(item.stiching_attribute_value)
			] = 0
			m[ipd_doc.stiching_attribute][_attribute_value(item.set_item_attribute_value)] = []
			m[ipd_doc.stiching_attribute][_attribute_value(item.set_item_attribute_value)].append(
				_attribute_value(item.stiching_attribute_value)
			)
	return panels, m


def save_item_cloth_details(items):
	items = update_if_string_instance(items)
	item_details = []
	for item in items:
		item_details.append(
			{
				"cloth_item_variant": item["cloth_item_variant"],
				"cloth_type": item["cloth_type"],
				"colour": _attribute_value(item["colour"]),
				"dia": _attribute_value(item["dia"]),
				"required_weight": item["required_weight"],
				"weight": item["weight"],
				"used_weight": item["used_weight"],
				"balance_weight": round(item["weight"] - item["used_weight"], 3),
			}
		)
	return item_details


def save_item_details(item_details):
	item_details = update_if_string_instance(item_details)
	items = []
	row_index = 0
	table_index = -1
	for group in item_details:
		table_index += 1
		for item in group["items"]:
			item_name = item["name"]
			item_attributes = item["attributes"]
			for attr, values in item["values"].items():
				item1 = {}
				quantity = values.get("qty")
				if not quantity:
					quantity = 0
				item_attributes[item.get("primary_attribute")] = attr
				variant = get_or_create_variant(item_name, item_attributes)
				item1["item_variant"] = variant
				item1["quantity"] = quantity
				item1["row_index"] = row_index
				item1["table_index"] = 0
				item1["set_combination"] = item.get("item_keys", {})
				items.append(item1)
			row_index += 1
	return items


def fetch_cloth_details(items):
	item_details = []
	for item in items:
		variant = item.cloth_item_variant
		variant_doc = (
			frappe.db.get_value("Item", variant, ["name", "variant_of"], as_dict=True) if variant else None
		) or frappe.get_doc("Item", variant)
		item_details.append(
			{
				"accessory": item.accessory,
				"cloth_item_variant": item.cloth_item_variant,
				"item": (variant_doc.variant_of or variant_doc.name),
				"colour": _attribute_value(item.colour),
				"dia": _attribute_value(item.dia),
				"cloth_type": item.cloth_type,
				"required_weight": item.required_weight,
				"weight": item.weight,
				"used_weight": item.used_weight,
				"balance_weight": item.balance_weight,
			}
		)
	return item_details


@frappe.whitelist()
def get_items(lot):
	lot_doc = frappe.get_doc("SD YRP Lot", lot)
	lot_doc.check_permission("read")
	items = fetch_order_item_details(lot_doc.lot_order_details, lot_doc.production_detail)
	return items


@frappe.whitelist()
def get_cloth1(cutting_plan):
	from essdee_yrp.cutting.plan_lot_refresh import refresh_items_from_lot

	cutting_plan_doc = _get_submitted_cutting_plan(cutting_plan)
	kept_colours = refresh_items_from_lot(cutting_plan_doc)
	counts = _generate_cloth_requirements(cutting_plan_doc)
	counts["kept_colours"] = kept_colours
	text = f"Cloth Generated on {datetime.now().strftime('%d-%m-%Y %H:%M')} by {frappe.session.user}"
	cutting_plan_doc.add_comment("Comment", text=text)
	if kept_colours:
		cutting_plan_doc.add_comment(
			"Comment",
			text=f"Kept {', '.join(kept_colours)}: no longer in the Lot but already on LaySheets.",
		)
	if counts["substituted_rows"] > 0:
		n = counts["substituted_rows"]
		cutting_plan_doc.add_comment(
			"Comment", text=f"Applied Lot fabric substitutions to {n} planned cloth row(s)."
		)
	cutting_plan_doc.save()
	return counts


def _cloth_requirement_key(row):
	return (
		row.get("cloth_item_variant"),
		row.get("cloth_type"),
		_attribute_value(row.get("colour")),
		_attribute_value(row.get("dia")),
		row.get("accessory"),
	)


def _preserve_cloth_operational_values(required_rows, current_rows):
	current_by_key = {_cloth_requirement_key(row): row for row in current_rows}
	for row in required_rows:
		current = current_by_key.get(_cloth_requirement_key(row))
		row["weight"] = flt(current.get("weight")) if current else 0.0
		row["used_weight"] = flt(current.get("used_weight")) if current else 0.0
		row["balance_weight"] = round(row["weight"] - row["used_weight"], 3)
	return required_rows


def _build_cloth_requirement_rows(cutting_plan_doc):
	ipd_doc = frappe.get_cached_doc("YRP Item Production Detail", cutting_plan_doc.production_detail)
	item_attributes = get_attribute_details(cutting_plan_doc.item)
	cloth_combination = get_cloth_combination(ipd_doc)
	stitching_combination = get_stitching_combination(ipd_doc)
	cloth_detail = {}
	for cloth in ipd_doc.cloth_detail:
		cloth_detail[cloth.name1] = cloth.cloth

	cloth_details = {}
	accessory_detail = {}
	for item in cutting_plan_doc.items:
		variant = frappe.get_doc("Item", item.item_variant)
		attr_details = item_attribute_details(variant, item_attributes)
		if item.set_combination:
			set_combination = update_if_string_instance(item.set_combination)
			if set_colour := set_combination.get("major_colour"):
				attr_details["set_colour"] = set_colour

		c = calculate_cloth(ipd_doc, attr_details, item.quantity, cloth_combination, stitching_combination)
		for c1 in c:
			key = (c1["cloth_type"], _attribute_value(c1["colour"]), _attribute_value(c1["dia"]))
			cloth_details.setdefault(key, 0)
			cloth_details[key] += c1["quantity"]

			if c1["type"] == "accessory":
				key = (
					c1["cloth_type"],
					_attribute_value(c1["colour"]),
					_attribute_value(c1["dia"]),
					c1["accessory_name"],
				)
				accessory_detail.setdefault(key, 0)
				accessory_detail[key] += c1["quantity"]

	required_cloth_details = []
	for k in cloth_details:
		attributes = {ipd_doc.packing_attribute: k[1], get_dia_attribute(): k[2]}
		item_name = cloth_detail[k[0]]
		cloth_name = get_or_create_variant(item_name, attributes)
		required_cloth_details.append(
			{
				"cloth_item_variant": cloth_name,
				"cloth_type": k[0],
				"colour": k[1],
				"dia": k[2],
				"required_weight": cloth_details[k],
				"weight": 0.0,
				"used_weight": 0.0,
				"balance_weight": 0.0,
			}
		)
	if not required_cloth_details:
		frappe.throw(
			_(
				"No cloth requirements were generated for Cutting Plan {0}. "
				"Verify the Cutting consumption and Cutting Cloth mappings in Item Production Detail {1}."
			).format(cutting_plan_doc.name, cutting_plan_doc.production_detail)
		)

	required_accessory_details = []
	for k in accessory_detail:
		attributes = {ipd_doc.packing_attribute: k[1], get_dia_attribute(): k[2]}
		item_name = cloth_detail[k[0]]
		cloth_name = get_or_create_variant(item_name, attributes)
		required_accessory_details.append(
			{
				"accessory": k[3],
				"cloth_item_variant": cloth_name,
				"cloth_type": k[0],
				"colour": k[1],
				"dia": k[2],
				"required_weight": accessory_detail[k],
				"weight": 0.0,
				"used_weight": 0.0,
				"balance_weight": 0.0,
			}
		)
	return required_cloth_details, required_accessory_details


def _generate_cloth_requirements(cutting_plan_doc, preserve_operational_values=True):
	required_cloth_details, required_accessory_details = _build_cloth_requirement_rows(cutting_plan_doc)
	changed = 0
	if cutting_plan_doc.lot:
		required_cloth_details, changed = expand_cutting_rows(
			required_cloth_details, substitution_index(cutting_plan_doc.lot)
		)
	if preserve_operational_values:
		required_cloth_details = _preserve_cloth_operational_values(
			required_cloth_details, cutting_plan_doc.cutting_plan_cloth_details
		)
		required_accessory_details = _preserve_cloth_operational_values(
			required_accessory_details, cutting_plan_doc.cutting_plan_accessory_details
		)
	cutting_plan_doc.set("cutting_plan_accessory_details", required_accessory_details)
	cutting_plan_doc.set("cutting_plan_cloth_details", required_cloth_details)
	return {
		"cloth_requirements": len(required_cloth_details),
		"accessory_requirements": len(required_accessory_details),
		"substituted_rows": changed,
	}


def item_attribute_details(variant, item_attributes):
	attribute_details = {}
	for attr in variant.attributes:
		if attr.attribute != item_attributes["dependent_attribute"]:
			attribute_details[attr.attribute] = _attribute_value(attr.attribute_value)
	return attribute_details


def get_phantom_panels(cutting_plan):
	# Panels present in the current IPD stiching_item_details but cut in none of the
	# plan's Label Printed laysheet bundles, restricted to panels whose part holds
	# non-zero completed quantities in the stored completed_items_json. Rebuilding the
	# summary structure with such a panel makes min-across-panels 0, moving that
	# completed back to incomplete. Parts with zero completed (a set part deliberately
	# never cut in this plan, or one whose only laysheet is not yet Label Printed)
	# recalc to the same zero — harmless, not reported.
	cls_list = frappe.get_all(
		"SD YRP Cutting LaySheet",
		filters={"cutting_plan": cutting_plan, "status": "Label Printed"},
		pluck="name",
	)
	if not cls_list:
		return []
	ipd = frappe.get_value("SD YRP Cutting Plan", cutting_plan, "production_detail")
	if not ipd:
		return []
	ipd_doc = frappe.get_cached_doc("YRP Item Production Detail", ipd)
	panel_part = {}
	for row in ipd_doc.stiching_item_details:
		panel_part[_attribute_value(row.stiching_attribute_value)] = (
			_attribute_value(row.set_item_attribute_value) if ipd_doc.is_set_item else None
		)
	cut_panels = set()
	bundle_parts = attribute_db.get_all(
		"SD YRP Cutting LaySheet Bundle",
		filters={"parenttype": "SD YRP Cutting LaySheet", "parent": ["in", cls_list]},
		pluck="part",
	)
	for parts in bundle_parts:
		if not parts:
			continue
		# no strip: update_cutting_plan replays with raw split values as keys
		for part in parts.split(","):
			cut_panels.add(part)
	phantom_panels = set(panel_part) - cut_panels
	if not phantom_panels:
		return []
	completed_items = update_if_string_instance(
		frappe.get_value("SD YRP Cutting Plan", cutting_plan, "completed_items_json")
	)
	parts_with_completed = set()
	for item in completed_items.get("items") or []:
		# .get chains: legacy/odd-shaped stored JSON must degrade to not-reported,
		# never raise — this runs inside laysheet cancel/revert/print flows
		if not any((item.get("values") or {}).values()):
			continue
		parts_with_completed.add(
			(item.get("attributes") or {}).get(ipd_doc.set_item_attribute) if ipd_doc.is_set_item else None
		)
	return sorted(panel for panel in phantom_panels if panel_part[panel] in parts_with_completed)


@frappe.whitelist()
def calculate_laysheets(cutting_plan, ignore_phantom_panels=False):
	_get_submitted_cutting_plan(cutting_plan)
	# calc(cutting_plan)
	phantom_panels = get_phantom_panels(cutting_plan)
	if phantom_panels:
		manual_trigger = (
			frappe.form_dict.get("cmd")
			== "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.calculate_laysheets"
		)
		if manual_trigger and not sbool(ignore_phantom_panels):
			frappe.throw(
				f"Panel(s) <b>{', '.join(phantom_panels)}</b> are in the IPD stitching panels but were not cut in any Label Printed laysheet of this plan, "
				"while their part already has completed cut quantities. The IPD panel list changed after cutting, and recalculating now would reset "
				"those completed quantities to zero and move the parts back to incomplete. "
				"Fix the IPD panel list first, or pass ignore_phantom_panels=1 to recalculate anyway.",
				title="Panels Never Cut",
			)
		frappe.log_error(
			title=f"Cutting Plan {cutting_plan}: phantom panels on recalculation",
			message=(
				f"Panels {phantom_panels} exist in the current IPD stiching_item_details but in no cut bundle "
				f"of the plan's Label Printed laysheets, and their parts hold non-zero completed quantities. "
				f"Recalculation proceeded; those completed quantities are stranded back in incomplete_items_json."
			),
		)
	# Run after commit so the job reads the LaySheet statuses this request saved.
	return enqueue_tracked_job(
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.calc",
		"SD YRP Cutting Plan",
		cutting_plan,
		cutting_plan=cutting_plan,
	)


def calc(cutting_plan):
	"""Rebuild the plan's cut quantities and cloth usage from its Label Printed LaySheets."""
	cp_doc = frappe.get_doc("SD YRP Cutting Plan", cutting_plan)
	item_details = fetch_order_item_details(cp_doc.items, cp_doc.production_detail)
	completed, incomplete = get_complete_incomplete_structure(cp_doc.production_detail, item_details)
	cp_doc.completed_items_json = completed
	cp_doc.incomplete_items_json = incomplete
	cp_doc.save()

	cls_list = frappe.get_list(
		"SD YRP Cutting LaySheet",
		filters={"cutting_plan": cutting_plan, "status": "Label Printed"},
		pluck="name",
	)
	for cls in cls_list:
		apply_laysheet_to_parent(frappe.get_doc("SD YRP Cutting LaySheet", cls))
	recompute_cutting_plan_cloth_usage(cutting_plan)


@frappe.whitelist()
def get_cutting_plan_laysheets_report(cutting_plan):
	frappe.get_doc("SD YRP Cutting Plan", cutting_plan).check_permission("read")
	cp_doc = frappe.get_doc("SD YRP Cutting Plan", cutting_plan)
	ipd_doc = frappe.get_cached_doc("YRP Item Production Detail", cp_doc.production_detail)
	from yrp.yrp.doctype.yrp_item_production_detail.yrp_item_production_detail import get_ipd_primary_values

	sizes = get_ipd_primary_values(cp_doc.production_detail)
	panels = []
	if ipd_doc.is_set_item:
		panels = {}
		for row in ipd_doc.stiching_item_details:
			panels.setdefault(_attribute_value(row.set_item_attribute_value), [])

	cls_list = frappe.get_list(
		"SD YRP Cutting LaySheet",
		filters={"cutting_plan": cutting_plan, "status": "Label Printed"},
		pluck="name",
		order_by="lay_no asc",
	)
	lay_details = {}
	for cls in cls_list:
		cls_doc = frappe.get_doc("SD YRP Cutting LaySheet", cls)
		lay_no = cls_doc.lay_no
		lay_details[lay_no] = {}
		for row in cls_doc.cutting_laysheet_bundles:
			parts = _attribute_value(row.part).split(",")
			parts = ", ".join(parts)
			set_combination = update_if_string_instance(row.set_combination)
			major_colour = set_combination["major_colour"]
			if ipd_doc.is_set_item:
				if set_combination.get("set_part"):
					if parts not in panels[set_combination["set_part"]]:
						panels[set_combination["set_part"]].append(parts)
					major_colour = (
						"("
						+ major_colour
						+ ")"
						+ set_combination["set_colour"]
						+ "-"
						+ set_combination.get("set_part")
					)
				else:
					if parts not in panels[set_combination["major_part"]]:
						panels[set_combination["major_part"]].append(parts)
					major_colour = major_colour + "-" + set_combination.get("major_part")
			else:
				if parts not in panels:
					panels.append(parts)

			lay_details[lay_no].setdefault(major_colour, {})
			lay_details[lay_no][major_colour].setdefault(_attribute_value(row.size), {})
			lay_details[lay_no][major_colour][_attribute_value(row.size)].setdefault(row.shade, {})
			lay_details[lay_no][major_colour][_attribute_value(row.size)][row.shade].setdefault(parts, {})
			lay_details[lay_no][major_colour][_attribute_value(row.size)][row.shade][parts].setdefault(
				"qty", 0
			)
			lay_details[lay_no][major_colour][_attribute_value(row.size)][row.shade][parts]["qty"] += (
				row.quantity
			)
			lay_details[lay_no][major_colour][_attribute_value(row.size)][row.shade][parts].setdefault(
				"bundles", 0
			)
			lay_details[lay_no][major_colour][_attribute_value(row.size)][row.shade][parts]["bundles"] += 1
	final_data = {}
	for size in sizes:
		for lay_number, colour_dict in lay_details.items():
			if not lay_details.get(lay_number):
				continue
			for colour, _colour_detail in colour_dict.items():
				for cur_size, panel_detail in lay_details.get(lay_number).get(colour).items():
					if cur_size == size:
						final_data.setdefault(colour, [])
						for shade in panel_detail:
							duplicate = {}
							duplicate["lay_no"] = lay_number
							duplicate["size"] = size
							duplicate["shade"] = shade
							for panel, panel_details in panel_detail[shade].items():
								duplicate[panel] = panel_details["qty"]
								duplicate[panel + "_Bundle"] = panel_details["bundles"]
							final_data[colour].append(duplicate)
	return panels, final_data, ipd_doc.is_set_item


CCR_LAYSHEET_CHILDREN = {
	"cutting_marker_ratios": ("SD YRP Cutting Marker Ratio", ["size", "ratio"]),
	"cutting_laysheet_details": (
		"SD YRP Cutting LaySheet Detail",
		["colour", "cloth_type", "used_weight", "effective_bits"],
	),
	"cutting_laysheet_bundles": ("SD YRP Cutting LaySheet Bundle", ["colour", "size", "quantity"]),
}


@frappe.whitelist()
def get_ccr(doc_name):
	cp_doc = frappe.get_doc("SD YRP Cutting Plan", doc_name)
	cp_doc.check_permission("read")
	return build_ccr(cp_doc)


def get_ccr_laysheets(cutting_plan, include_bundles):
	"""Label-printed lay sheets of a plan with only the child rows the CCR reads."""
	laysheets = frappe.get_all(
		"SD YRP Cutting LaySheet",
		filters={"cutting_plan": cutting_plan, "status": "Label Printed"},
		fields=["name", "calculated_parts", "required_pcs_weight"],
		order_by="lay_no asc",
	)
	by_name = {row.name: row for row in laysheets}
	for parentfield, (doctype, fields) in CCR_LAYSHEET_CHILDREN.items():
		for row in laysheets:
			row[parentfield] = []
		if not by_name or (parentfield == "cutting_laysheet_bundles" and not include_bundles):
			continue
		for child in frappe.get_all(
			doctype,
			filters={
				"parent": ["in", list(by_name)],
				"parenttype": "SD YRP Cutting LaySheet",
				"parentfield": parentfield,
			},
			fields=["parent", *fields],
			order_by="idx asc",
			limit_page_length=0,
		):
			by_name[child.parent][parentfield].append(child)
	return laysheets


def build_ccr(cp_doc):
	print_panel_details = _get_recut_print_panel_details(cp_doc, "Print Panel")
	recut_details = _get_recut_print_panel_details(cp_doc, "Recut")
	markers = {}
	keys = []
	for cls_doc in get_ccr_laysheets(cp_doc.name, cp_doc.is_manual_entry):
		sizes = {}
		for row in cls_doc.cutting_marker_ratios:
			if _attribute_value(row.size) not in sizes:
				sizes[_attribute_value(row.size)] = row.ratio
		panels = cls_doc.calculated_parts.split(",")
		panels.sort()
		for idx, panel in enumerate(panels):
			panels[idx] = panel.strip()

		tup_panels = ", ".join(panels)
		markers.setdefault(tup_panels, {})
		cloth_type = {}
		for row in cls_doc.cutting_laysheet_details:
			key = (_attribute_value(row.colour), row.cloth_type)
			cloth_type.setdefault(_attribute_value(row.colour), row.cloth_type)
			markers[tup_panels].setdefault(
				key,
				{
					"used_weight": 0,
					"received_weight": 0,
					"balance_weight": 0,
					"total_pieces": 0,
					"reqd_weight": 0,
				},
			)
			if key not in keys:
				keys.append(key)
				markers[tup_panels][key]["reqd_weight"] += cls_doc.required_pcs_weight

			markers[tup_panels][key]["used_weight"] += row.used_weight
			for size in sizes:
				markers[tup_panels][key].setdefault(size, {"bits": 0})
				bits = sizes[size] * row.effective_bits
				markers[tup_panels][key][size]["bits"] += bits
				markers[tup_panels][key]["total_pieces"] += bits

		if cp_doc.is_manual_entry:
			for row in cls_doc.cutting_laysheet_bundles:
				key = (_attribute_value(row.colour), cloth_type[_attribute_value(row.colour)])
				markers[tup_panels][key][_attribute_value(row.size)]["bits"] += row.quantity
				markers[tup_panels][key]["total_pieces"] += row.quantity
		sizes = {}

	cp_doc_colours = {}
	for row in cp_doc.cutting_plan_cloth_details:
		key = (_attribute_value(row.colour), row.cloth_type)
		cp_doc_colours.setdefault(key, {"received_weight": 0})
		cp_doc_colours[key]["received_weight"] += row.weight

	for key in cp_doc_colours:
		colour_count = 0
		final_index = 0
		final_mark = None
		for idx, mark in enumerate(markers):
			if markers[mark].get(key):
				colour_count += 1
				final_index = idx
				final_mark = mark

		if colour_count == 1:
			markers[final_mark][key]["received_weight"] = cp_doc_colours[key]["received_weight"]
			markers[final_mark][key]["balance_weight"] = (
				cp_doc_colours[key]["received_weight"] - markers[final_mark][key]["used_weight"]
			)
		elif colour_count > 1:
			for idx, mark in enumerate(markers):
				if markers[mark].get(key):
					if idx == final_index:
						markers[final_mark][key]["received_weight"] = cp_doc_colours[key]["received_weight"]
						markers[final_mark][key]["balance_weight"] = (
							cp_doc_colours[key]["received_weight"] - markers[final_mark][key]["used_weight"]
						)
					else:
						markers[mark][key]["received_weight"] = markers[mark][key]["used_weight"]
						markers[mark][key]["balance_weight"] = 0
						cp_doc_colours[key]["received_weight"] -= markers[mark][key]["used_weight"]

	from yrp.yrp.doctype.yrp_item_production_detail.yrp_item_production_detail import get_ipd_primary_values

	sizes = get_ipd_primary_values(cp_doc.production_detail)
	# Ensure every colour entry has all IPD sizes (template iterates over full size list)
	for mark in markers:
		for key in markers[mark]:
			for size in sizes:
				markers[mark][key].setdefault(size, {"bits": 0})
	if markers:
		return {
			"marker_data": markers,
			"sizes": sizes,
			"print_panel_details": print_panel_details,
			"recut_details": recut_details,
		}


@frappe.whitelist()
def remove_empty_rows(cutting_json, json_type):
	cutting_json = update_if_string_instance(cutting_json)
	output_json = cutting_json.copy()
	output_json["items"] = []
	for row in cutting_json["items"]:
		check = False
		for val in row["values"]:
			if json_type == "completed":
				if row["values"][val]:
					check = True
					break
			else:
				for panel in row["values"][val]:
					if row["values"][val][panel]:
						check = True
						break
			if check:
				break
		if check:
			output_json["items"].append(row)

	if len(output_json["items"]) > 0:
		return [output_json]
	return None


@frappe.whitelist()
def get_cutting_plan_size_reports(cutting_plan):
	frappe.get_doc("SD YRP Cutting Plan", cutting_plan).check_permission("read")
	cp_doc = frappe.get_doc("SD YRP Cutting Plan", cutting_plan)
	ipd_doc = frappe.get_cached_doc("YRP Item Production Detail", cp_doc.production_detail)
	from yrp.yrp.doctype.yrp_item_production_detail.yrp_item_production_detail import get_ipd_primary_values

	sizes = get_ipd_primary_values(cp_doc.production_detail)
	panels = []
	if ipd_doc.is_set_item:
		panels = {}
		for row in ipd_doc.stiching_item_details:
			panels.setdefault(_attribute_value(row.set_item_attribute_value), [])

	cls_list = frappe.get_list(
		"SD YRP Cutting LaySheet",
		filters={"cutting_plan": cutting_plan, "status": "Label Printed"},
		pluck="name",
		order_by="lay_no asc",
	)
	size_details = {}
	for cls in cls_list:
		cls_doc = frappe.get_doc("SD YRP Cutting LaySheet", cls)
		for row in cls_doc.cutting_laysheet_bundles:
			parts = _attribute_value(row.part).split(",")
			parts = ", ".join(parts)
			set_combination = update_if_string_instance(row.set_combination)
			major_colour = set_combination["major_colour"]
			if ipd_doc.is_set_item:
				if set_combination.get("set_part"):
					if parts not in panels[set_combination["set_part"]]:
						panels[set_combination["set_part"]].append(parts)
					major_colour = (
						"("
						+ major_colour
						+ ")"
						+ set_combination["set_colour"]
						+ "-"
						+ set_combination.get("set_part")
					)
				else:
					if parts not in panels[set_combination["major_part"]]:
						panels[set_combination["major_part"]].append(parts)
					major_colour = major_colour + "-" + set_combination.get("major_part")
			else:
				if parts not in panels:
					panels.append(parts)
			size_details.setdefault(major_colour, {})
			size_details[major_colour].setdefault(_attribute_value(row.size), {})
			size_details[major_colour][_attribute_value(row.size)].setdefault(parts, {})
			size_details[major_colour][_attribute_value(row.size)][parts].setdefault("qty", 0)
			size_details[major_colour][_attribute_value(row.size)][parts]["qty"] += row.quantity
			size_details[major_colour][_attribute_value(row.size)][parts].setdefault("bundles", 0)
			size_details[major_colour][_attribute_value(row.size)][parts]["bundles"] += 1

	final_data = {}
	for size in sizes:
		for colour, colour_details in size_details.items():
			for dict_size, panel_detail in colour_details.items():
				if dict_size == size:
					final_data.setdefault(colour, [])
					duplicate = {}
					duplicate["size"] = size
					for panel in panel_detail:
						duplicate[panel] = panel_detail[panel]["qty"]
						duplicate[panel + "_Bundle"] = panel_detail[panel]["bundles"]
					final_data[colour].append(duplicate)
	return panels, final_data, ipd_doc.is_set_item


@frappe.whitelist()
def fetch_received_cloth(docname):
	cp_doc = _get_submitted_cutting_plan(docname)
	return rebuild_received_cloth(cp_doc, add_repair_comment=True)


def rebuild_received_cloth(cp_doc, add_repair_comment=False):
	"""Recompute received cloth from submitted dispatch/completion documents.

	This is deliberately a rebuild, not an increment. Submit retries, cancels,
	and historical repairs therefore converge on the same authoritative result.
	"""
	generated_requirements = False
	if not cp_doc.cutting_plan_cloth_details:
		_generate_cloth_requirements(cp_doc, preserve_operational_values=False)
		generated_requirements = True

	delivery_challans = frappe.get_all(
		"YRP Delivery Challan",
		filters={"docstatus": 1, "work_order": cp_doc.work_order},
		fields=["name", "is_internal_unit", "from_address", "supplier_address"],
	)
	direct_names = []
	completion_dc_names = []
	for delivery_challan in delivery_challans:
		if isinstance(delivery_challan, str):
			is_internal, from_address, supplier_address = frappe.get_value(
				"YRP Delivery Challan",
				delivery_challan,
				["is_internal_unit", "from_address", "supplier_address"],
			) or (0, None, None)
			delivery_challan = frappe._dict(
				name=delivery_challan,
				is_internal_unit=is_internal,
				from_address=from_address,
				supplier_address=supplier_address,
			)
		if (
			delivery_challan.is_internal_unit
			and delivery_challan.from_address != delivery_challan.supplier_address
		):
			completion_dc_names.append(delivery_challan.name)
		else:
			direct_names.append(delivery_challan.name)

	received_by_variant = {}
	if direct_names:
		direct_rows = frappe.get_all(
			"YRP Delivery Challan Item",
			filters={"parent": ["in", direct_names], "parenttype": "YRP Delivery Challan"},
			fields=["item_variant", "delivered_quantity"],
		)
		if direct_rows and isinstance(direct_rows[0], str):
			direct_rows = [
				row
				for name in direct_names
				for row in frappe.get_doc("YRP Delivery Challan", name).get("items") or []
			]
		for row in direct_rows:
			received_by_variant[row.item_variant] = flt(received_by_variant.get(row.item_variant)) + flt(
				row.delivered_quantity
			)

	if completion_dc_names:
		completion_names = frappe.get_all(
			"YRP Stock Entry",
			filters={
				"purpose": "DC Completion",
				"against": "YRP Delivery Challan",
				"against_id": ["in", completion_dc_names],
				"docstatus": 1,
			},
			pluck="name",
		)
		if completion_names:
			for row in frappe.get_all(
				"YRP Stock Entry Detail",
				filters={"parent": ["in", completion_names], "parenttype": "YRP Stock Entry"},
				fields=["item", "qty"],
			):
				received_by_variant[row.item] = flt(received_by_variant.get(row.item)) + flt(row.qty)

	for item in cp_doc.cutting_plan_cloth_details:
		item.weight = flt(received_by_variant.get(item.cloth_item_variant))
	for item in cp_doc.cutting_plan_cloth_details:
		item.balance_weight = round(item.weight - item.used_weight, 3)

	if generated_requirements and add_repair_comment:
		cp_doc.add_comment(
			"Comment",
			text=f"Missing cloth requirements regenerated while fetching received cloth on {datetime.now().strftime('%d-%m-%Y %H:%M')} by {frappe.session.user}",
		)
	cp_doc.save(ignore_permissions=True)
	return {
		"generated_requirements": generated_requirements,
		"cloth_requirements": len(cp_doc.cutting_plan_cloth_details),
	}


def get_balance_lot_transfer_items(cp_doc, warehouse, received_type):
	items = []
	for row in cp_doc.cutting_plan_cloth_details:
		balance_weight = flt(row.balance_weight, 3)
		if balance_weight <= 0 or not row.cloth_item_variant:
			continue

		items.append(
			{
				"item": row.cloth_item_variant,
				"qty": balance_weight,
				"from_lot": cp_doc.lot,
				"warehouse": warehouse,
				"received_type": received_type,
				"table_index": len(items),
				"row_index": len(items),
			}
		)
	return items


@frappe.whitelist()
def create_balance_lot_transfer(cutting_plan, to_lot):
	cp_doc = frappe.get_doc("SD YRP Cutting Plan", cutting_plan)
	cp_doc.check_permission("read")
	frappe.has_permission("SD YRP Lot Transfer", "create", throw=True)
	if cp_doc.docstatus != 1:
		frappe.throw(_("Submit the Cutting Plan before creating a Lot Transfer."))
	if not to_lot or not frappe.db.exists("SD YRP Lot", to_lot):
		frappe.throw(_("Select a valid target Lot."))
	if cp_doc.lot == to_lot:
		frappe.throw(_("The target Lot must be different from the current Lot."))
	frappe.get_doc("SD YRP Lot", to_lot).check_permission("read")
	if not cp_doc.work_order:
		frappe.throw(_("Work Order is required in the Cutting Plan."))

	supplier = frappe.get_cached_value("YRP Work Order", cp_doc.work_order, "supplier")
	if not supplier:
		frappe.throw(_("Supplier is not configured in Work Order {0}.").format(cp_doc.work_order))
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import (
		_get_warehouse_for_supplier,
	)

	warehouse = _get_warehouse_for_supplier(supplier)
	if not warehouse:
		frappe.throw(_("Exactly one enabled Warehouse must be linked to Supplier {0}.").format(supplier))
	received_type = frappe.db.get_single_value("YRP Stock Settings", "default_received_type")
	if not received_type:
		frappe.throw(_("Configure the default Received Type in YRP Stock Settings."))

	items = get_balance_lot_transfer_items(cp_doc, warehouse, received_type)
	if not items:
		frappe.throw(_("There is no balance cloth weight to transfer."))
	for item in items:
		item["to_lot"] = to_lot

	lot_transfer = frappe.new_doc("SD YRP Lot Transfer")
	lot_transfer.comments = _("Balance cloth from Cutting Plan {0}").format(cp_doc.name)
	lot_transfer.set("items", items)
	lot_transfer.insert()
	# Keep the web Cutting workspace audit trail complete even when the
	# established header action creates the balance-cloth transfer.
	from essdee_yrp.cutting.web_workspace import _append_transaction_link

	_append_transaction_link(cp_doc, lot_transfer)
	return lot_transfer.name


@frappe.whitelist()
def create_recut_print_panel(cutting_plan, type, item_details):
	_get_submitted_cutting_plan(cutting_plan)
	item_details = update_if_string_instance(item_details)
	doc = frappe.new_doc("SD YRP Recut and Print Panel")
	doc.cutting_plan = cutting_plan
	doc.type = type
	for row in item_details:
		doc.append(
			"recut_and_print_panel_details",
			{
				"cloth_type": row.get("cloth_type", None),
				"colour": _attribute_value(row.get("colour", None)),
				"dia": _attribute_value(row.get("dia", None)),
				"shade": row.get("shade", None),
				"weight": row.get("weight", 0),
				"panel_count": row.get("panel_count", 0),
				"no_of_rolls": row.get("no_of_rolls", 0),
			},
		)
	doc.save()
	doc.submit()


@frappe.whitelist()
def get_recut_print_panel_details(cutting_plan, type):
	doc = frappe.get_doc("SD YRP Cutting Plan", cutting_plan)
	doc.check_permission("read")
	return _get_recut_print_panel_details(doc, type)


def _get_recut_print_panel_details(cutting_plan_doc, type):
	frappe.has_permission("SD YRP Recut and Print Panel", "read", throw=True)
	doc_list = frappe.get_all(
		"SD YRP Recut and Print Panel",
		filters={"cutting_plan": cutting_plan_doc.name, "docstatus": 1, "type": type},
		pluck="name",
	)
	rows_by_doc = {doc: [] for doc in doc_list}
	if doc_list:
		for row in frappe.get_all(
			"SD YRP Recut and Print Panel Detail",
			filters={
				"parent": ["in", doc_list],
				"parenttype": "SD YRP Recut and Print Panel",
				"parentfield": "recut_and_print_panel_details",
			},
			fields=["parent", "cloth_type", "colour", "dia", "shade", "weight", "panel_count", "no_of_rolls"],
			order_by="idx asc",
			limit_page_length=0,
		):
			rows_by_doc[row.parent].append(row)
	items = {}
	for doc in doc_list:
		for row in rows_by_doc[doc]:
			key = (
				row.cloth_type
				+ "-"
				+ _attribute_value(row.colour)
				+ "-"
				+ _attribute_value(row.dia)
				+ "-"
				+ row.shade
			)
			if key not in items:
				items[key] = {
					"cloth_type": row.cloth_type,
					"colour": _attribute_value(row.colour),
					"dia": _attribute_value(row.dia),
					"shade": row.shade,
					"weight": row.weight,
					"panel_count": row.panel_count,
					"no_of_rolls": row.no_of_rolls,
				}
			else:
				items[key]["weight"] += row.weight
				items[key]["panel_count"] += row.panel_count
				items[key]["no_of_rolls"] += row.no_of_rolls
	return items


@frappe.whitelist()
def get_web_view_data(cutting_plan):
	"""Return the permission-checked data rendered by the Cutting Plan web tabs."""
	with attribute_read_scope():
		return _build_web_view_data(cutting_plan)


def _build_web_view_data(cutting_plan):
	cutting_plan_doc = frappe.get_doc("SD YRP Cutting Plan", cutting_plan)
	cutting_plan_doc.check_permission("read")

	planned_detail = {}
	if cutting_plan_doc.work_order:
		from essdee_yrp.api.work_order import fetch_summary_details

		planned_detail = fetch_summary_details(
			cutting_plan_doc.work_order,
			cutting_plan_doc.production_detail,
		)

	from essdee_yrp.print_registry import get_document_print_formats

	permissions = _get_web_cutting_plan_permissions(cutting_plan_doc)
	can_read_recut = permissions["can_read_recut"]

	return {
		"item_details": fetch_order_item_details(
			cutting_plan_doc.items,
			cutting_plan_doc.production_detail,
		)
		or [],
		"cloth_details": fetch_cloth_details(cutting_plan_doc.cutting_plan_cloth_details),
		"accessory_details": fetch_cloth_details(cutting_plan_doc.cutting_plan_accessory_details),
		"grammage_change_logs": [row.as_dict() for row in cutting_plan_doc.grammage_change_logs],
		"completed_items": update_if_string_instance(cutting_plan_doc.completed_items_json),
		"incomplete_items": update_if_string_instance(cutting_plan_doc.incomplete_items_json),
		"recut_details": _get_recut_print_panel_details(cutting_plan_doc, "Recut") if can_read_recut else {},
		"print_panel_details": _get_recut_print_panel_details(cutting_plan_doc, "Print Panel") if can_read_recut else {},
		"planned_detail": planned_detail,
		"markers": _get_web_cutting_markers(cutting_plan_doc),
		"laysheets": _get_web_cutting_laysheets(cutting_plan_doc),
		"permissions": permissions,
		"print_formats": get_document_print_formats(cutting_plan_doc),
	}


def _get_web_cutting_markers(cutting_plan_doc):
	if not frappe.has_permission("SD YRP Cutting Marker", "read"):
		return []
	return frappe.get_list(
		"SD YRP Cutting Marker",
		filters={"cutting_plan": cutting_plan_doc.name},
		fields=[
			"name",
			"marker_name",
			"length",
			"width",
			"required_piece_weight",
			"calculated_parts",
			"docstatus",
			"modified",
		],
		order_by="modified desc",
		limit_page_length=500,
	)


def _get_web_cutting_laysheets(cutting_plan_doc):
	if not frappe.has_permission("SD YRP Cutting LaySheet", "read"):
		return []
	return frappe.get_list(
		"SD YRP Cutting LaySheet",
		filters={"cutting_plan": cutting_plan_doc.name},
		fields=[
			"name",
			"lay_no",
			"cutting_marker",
			"marker_name",
			"status",
			"bundle_generated_date",
			"printed_time",
			"docstatus",
			"modified",
		],
		order_by="modified desc",
		limit_page_length=500,
	)


def _get_web_cutting_plan_permissions(cutting_plan_doc):
	can_write = bool(frappe.has_permission(cutting_plan_doc.doctype, "write", doc=cutting_plan_doc))
	is_active = cutting_plan_doc.docstatus != 2
	is_submitted = cutting_plan_doc.docstatus == 1
	can_read_marker = bool(frappe.has_permission("SD YRP Cutting Marker", "read"))
	can_read_laysheet = bool(frappe.has_permission("SD YRP Cutting LaySheet", "read"))
	can_read_movement = bool(frappe.has_permission("SD YRP Cut Panel Movement", "read"))
	can_read_recut = bool(frappe.has_permission("SD YRP Recut and Print Panel", "read"))
	stock_transfer_doctypes = (
		"YRP Stock Entry",
		"YRP Stock Update",
		"YRP Stock Reconciliation",
		"SD YRP Lot Transfer",
		"YRP Delivery Challan",
	)
	can_create_recut = frappe.has_permission("SD YRP Recut and Print Panel", "create")
	can_create_marker = frappe.has_permission("SD YRP Cutting Marker", "create")
	can_create_laysheet = frappe.has_permission("SD YRP Cutting LaySheet", "create")
	return {
		"can_write": can_write,
		"can_print": bool(frappe.has_permission(cutting_plan_doc.doctype, "print", doc=cutting_plan_doc)),
		"can_read_marker": can_read_marker,
		"can_read_laysheet": can_read_laysheet,
		"can_read_movement": can_read_movement,
		"can_read_recut": can_read_recut,
		"can_read_stock_transfers": any(
			frappe.has_permission(doctype, "read") for doctype in stock_transfer_doctypes
		),
		"can_run_plan_actions": can_write and is_active and is_submitted,
		"can_update_completed": can_write and is_active and is_submitted,
		"can_create_recut": bool(can_write and is_active and is_submitted and can_create_recut),
		"can_create_lot_transfer": bool(
			is_submitted and frappe.has_permission("SD YRP Lot Transfer", "create")
		),
		"can_change_approval_grammage": bool(
			is_submitted and can_write and has_cls_grammage_approval_role()
		),
		"can_verify": not get_verification_blocker(cutting_plan_doc),
		# Keep authorised actions visible in the rail. State gates are returned
		# separately so the UI can explain why an action is temporarily disabled.
		"can_create_marker": bool(can_create_marker),
		"can_start_marker": bool(
			can_create_marker and is_submitted and cutting_plan_doc.cp_status != "Planned"
		),
		"can_create_laysheet": bool(can_create_laysheet),
		"can_start_laysheet": bool(
			can_create_laysheet
			and is_submitted
			and cutting_plan_doc.cp_status not in ("Planned", "Completed")
		),
	}


@frappe.whitelist()
def update_web_completed_items(cutting_plan, completed_items):
	"""Update only completion flags; quantities remain owned by the saved plan."""
	cutting_plan_doc = _get_submitted_cutting_plan(cutting_plan)
	current = update_if_string_instance(cutting_plan_doc.completed_items_json)
	incoming = update_if_string_instance(completed_items)
	current_groups = current if isinstance(current, list) else [current]
	incoming_groups = incoming if isinstance(incoming, list) else [incoming]

	if len(current_groups) != len(incoming_groups):
		frappe.throw(_("The completed quantity structure changed. Reload and try again."))

	for group_index, current_group in enumerate(current_groups):
		if not isinstance(current_group, dict) or not isinstance(incoming_groups[group_index], dict):
			frappe.throw(_("The completed quantity structure is invalid. Reload and try again."))
		current_rows = current_group.get("items") or []
		incoming_rows = incoming_groups[group_index].get("items") or []
		if len(current_rows) != len(incoming_rows):
			frappe.throw(_("The completed quantity rows changed. Reload and try again."))
		for row_index, current_row in enumerate(current_rows):
			current_row["completed"] = bool(incoming_rows[row_index].get("completed"))

	cutting_plan_doc.completed_items_json = current_groups if isinstance(current, list) else current_groups[0]
	cutting_plan_doc.save()
	return update_if_string_instance(cutting_plan_doc.completed_items_json)


CuttingPlan = SDYRPCuttingPlan

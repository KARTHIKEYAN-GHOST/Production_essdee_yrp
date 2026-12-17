import copy
import json
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from essdee_yrp import print_helpers


def print_format_data(name):
	path = Path(frappe.get_app_path("essdee_yrp", "essdee_yrp", "print_format", name, f"{name}.json"))
	return json.loads(path.read_text())["format_data"]


class TestDeliveryChallanPrint(IntegrationTestCase):
	"""The Essdee Delivery Challan print reads like F15's Delivery Challan print."""

	def make_doc(self, **values):
		doc = frappe.new_doc("YRP Delivery Challan")
		doc.update(values)
		return doc

	def test_stored_party_names_and_address_snapshots_are_printed(self):
		doc = self.make_doc(
			from_location="FROM",
			from_location_name="Stored From",
			from_address_details="Stored from address",
			supplier="TO",
			supplier_name="Stored To",
			supplier_address_details="Stored to address",
			letter_head="Doc Head",
		)
		with patch.object(print_helpers, "get_supplier_address_display", return_value="Primary"):
			print_helpers.prepare_delivery_challan_print(doc)
		self.assertEqual(doc.from_location_name, "Stored From")
		self.assertEqual(doc.from_address_details, "Stored from address")
		self.assertEqual(doc.supplier_name, "Stored To")
		self.assertEqual(doc.supplier_address_details, "Stored to address")
		self.assertEqual(doc.letter_head, "Doc Head")

	def test_missing_snapshots_fall_back_to_address_link_then_party_address(self):
		doc = self.make_doc(from_location="FROM", from_address="FROM-Billing", supplier="TO")
		with (
			patch.object(print_helpers, "_supplier_name", side_effect=lambda party: f"{party} name"),
			patch.object(
				print_helpers,
				"_address_display",
				side_effect=lambda address: f"{address} display" if address else "",
			),
			patch.object(
				print_helpers, "get_supplier_address_display", side_effect=lambda party: f"{party} primary"
			),
		):
			print_helpers.prepare_delivery_challan_print(doc)
		self.assertEqual(doc.from_location_name, "FROM name")
		self.assertEqual(doc.from_address_details, "FROM-Billing display")
		self.assertEqual(doc.supplier_name, "TO name")
		self.assertEqual(doc.supplier_address_details, "TO primary")

	def test_letter_head_falls_back_to_dc_grn_setting(self):
		doc = self.make_doc(letter_head=None)
		with patch.object(frappe.db, "get_single_value", return_value="MRP Head") as get_single_value:
			self.assertEqual(print_helpers.get_dc_grn_letter_head(doc), "MRP Head")
		get_single_value.assert_called_once_with("SD YRP MRP Settings", "dc_grn_letter_head")
		doc.letter_head = "Doc Head"
		self.assertEqual(print_helpers.get_dc_grn_letter_head(doc), "Doc Head")

	def get_structure(self, groups):
		doc = self.make_doc(items=[])
		with (
			patch.object(frappe, "get_doc", return_value=doc),
			patch.object(print_helpers, "_group_items", return_value=groups),
		):
			return print_helpers.get_dc_structure("DC-TEST")[0]

	def test_attributes_sort_once_a_second_row_is_grouped(self):
		groups = self.get_structure([{"attributes": ["Panel", "Colour", "Stage"], "items": [{}, {}]}])
		self.assertEqual(groups[0]["attributes"], ["Colour", "Panel", "Stage"])

	def test_single_row_keeps_item_attribute_order(self):
		groups = self.get_structure([{"attributes": ["Panel", "Colour"], "items": [{}]}])
		self.assertEqual(groups[0]["attributes"], ["Panel", "Colour"])

	def test_address_snapshot_does_not_repeat_the_party_name(self):
		doc = self.make_doc(
			from_location_name="Sri Iyyappa Garments",
			from_address_details="Sri Iyyappa Garments<br>4/144/36, First Floor",
			supplier_name="Essdee Ironing Unit",
			supplier_address_details="Essdee Ironing Unit<br>No.1/2, Ground Floor",
			letter_head="Doc Head",
		)
		print_helpers.prepare_delivery_challan_print(doc)
		self.assertEqual(doc.from_address_details, "4/144/36, First Floor")
		self.assertEqual(doc.supplier_address_details, "No.1/2, Ground Floor")

	def test_size_grid_prints_zero_for_sizes_without_quantity(self):
		macro = Path(frappe.get_app_path("essdee_yrp", "templates", "print_formats", "essdee_challan.html"))
		for format_data in (macro.read_text(), print_format_data("essdee_dc")):
			self.assertIn("<td>0</td>", format_data)
			self.assertNotIn("<td>--</td>", format_data)

	def test_correction_rows_never_share_a_main_row_index(self):
		rows = print_helpers.with_correction_rows(
			[frappe._dict(row_index=1)],
			[
				frappe._dict(row_index=1, work_order_correction="WOC-A"),
				frappe._dict(row_index=None, work_order_correction="WOC-A"),
			],
		)
		self.assertEqual([row["row_index"] for row in rows], [1, "correction:WOC-A:1", None])

	def test_saved_dc_prints_correction_rows_in_the_main_table(self):
		name = frappe.db.get_value(
			"YRP Delivery Challan Item", {"parentfield": "correction_items", "docstatus": 1}, "parent"
		)
		if not name:
			self.skipTest("Needs a submitted Delivery Challan with correction rows")
		expected = frappe.db.sql(
			"""select sum(delivered_quantity) from `tabYRP Delivery Challan Item`
			where parent = %s and parentfield in ('items', 'correction_items')""",
			name,
		)[0][0]
		groups = print_helpers.get_dc_structure(name)[0]
		printed = sum(
			cell["delivered_quantity"]
			for group in groups
			for item in group["items"]
			for cell in item["values"].values()
		)
		self.assertAlmostEqual(printed, expected, 3)
		html = frappe.get_print("YRP Delivery Challan", name, "Essdee Delivery Challan", no_letterhead=1)
		self.assertNotIn("Work Order Corrections", html)
		self.assertEqual(html.count("Particulars"), 1)


def render_challan_items(groups):
	template = (
		'{% from "essdee_yrp/templates/print_formats/essdee_challan.html" import challan_items %}'
		"{{ challan_items(groups) }}"
	)
	return frappe.get_jenv().from_string(template).render(groups=groups)


def render_essdee_dc(groups):
	html = next(
		field["options"]
		for field in json.loads(print_format_data("essdee_dc"))
		if field.get("fieldname") == "_custom_html"
	)
	doc = frappe._dict(name="DC-1", posting_date="2026-12-05", total_value=0)
	return (
		frappe.get_jenv()
		.from_string(html)
		.render(
			doc=doc,
			frappe=frappe,
			get_dc_structure=lambda name: (groups, None),
			get_created_date=str,
			get_current_user_time=lambda: ("Administrator", ""),
		)
	)


def secondary_groups(rolls):
	plain = {
		"name": "Fabric",
		"attributes": {"Colour": "Black"},
		"values": {"default": {"delivered_quantity": 10, "secondary_qty": rolls}},
		"default_uom": "Kg",
		"secondary_uom": "Roll",
		"total_secondary_qty": rolls,
	}
	sized = {
		"name": "Shirt",
		"attributes": {"Colour": "Red"},
		"values": {
			"S": {"delivered_quantity": 2, "secondary_qty": rolls},
			"M": {"delivered_quantity": 3, "secondary_qty": 0},
		},
		"default_uom": "Pieces",
		"secondary_uom": "Box",
		"total_secondary_qty": rolls,
	}
	plain_rows = [print_helpers.set_secondary_print_text(copy.deepcopy(plain)) for _ in range(2)]
	sized_rows = [print_helpers.set_secondary_print_text(copy.deepcopy(sized)) for _ in range(2)]
	return [
		{"attributes": ["Colour"], "primary_attribute": "", "lot": "L1", "items": plain_rows},
		{
			"attributes": ["Colour"],
			"primary_attribute": "Size",
			"primary_attribute_values": ["S", "M"],
			"lot": "L1",
			"items": sized_rows,
		},
	]


def multi_uom_groups():
	"""Two sized rows, each with Roll and Bag entered in the S cell."""
	row = {
		"name": "Jersey",
		"attributes": {"Colour": "White"},
		"values": {
			"S": {
				"delivered_quantity": 4,
				"secondary_uom": "Roll",
				"secondary_qty": 2,
				"secondary_quantities": [{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 3}],
			},
			"M": {"delivered_quantity": 1},
		},
		"default_uom": "Kg",
		"secondary_uom": "Roll",
	}
	rows = [print_helpers.set_secondary_print_text(copy.deepcopy(row)) for _ in range(2)]
	return [
		{
			"attributes": ["Colour"],
			"primary_attribute": "Size",
			"primary_attribute_values": ["S", "M"],
			"lot": "L1",
			"items": rows,
		}
	]


class TestDeliveryChallanSecondaryQtyPrint(IntegrationTestCase):
	def test_secondary_qty_column_prints_rows_and_totals(self):
		for render in (render_challan_items, render_essdee_dc):
			with self.subTest(render=render.__name__):
				html = render(secondary_groups(2.5))
				self.assertEqual(html.count(">Secondary Qty</td>"), 2)
				self.assertEqual(html.count("Roll: 2.5"), 2)
				self.assertGreaterEqual(html.count("Box: 2.5"), 2)
				self.assertIn(">Roll: 5</td>", html)
				self.assertIn(">Box: 5</td>", html)

	def test_every_secondary_uom_prints_and_totals_on_its_own(self):
		for render in (render_challan_items, render_essdee_dc):
			with self.subTest(render=render.__name__):
				html = render(multi_uom_groups())
				self.assertEqual(html.count("Roll: 2, Bag: 3"), 2 if render is render_essdee_dc else 4)
				self.assertIn(">Roll: 4, Bag: 6</td>", html)

	def test_secondary_qty_column_shows_a_dash_without_secondary_qty(self):
		for render in (render_challan_items, render_essdee_dc):
			with self.subTest(render=render.__name__):
				html = render(secondary_groups(0))
				self.assertIn("Secondary Qty", html)
				self.assertRegex(html, r"<td[^>]*>\s*-\s*</td>")

	def test_essdee_dc_prints_the_saved_challan_rows(self):
		name = frappe.db.get_value("YRP Delivery Challan", {"docstatus": 1}, "name")
		if not name:
			self.skipTest("Needs a submitted Delivery Challan")
		html = frappe.get_print("YRP Delivery Challan", name, "Essdee DC", no_letterhead=1)
		self.assertIn("S.No.", html)

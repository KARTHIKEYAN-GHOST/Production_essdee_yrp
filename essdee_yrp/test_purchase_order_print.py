import json
import re
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase


def _attribute_details(item, primary_attribute=""):
	return {
		"item": item,
		"attributes": ["Colour"],
		"primary_attribute": primary_attribute,
		"primary_attribute_values": ["S", "M"] if primary_attribute else [],
		"dependent_attribute": None,
		"dependent_attribute_details": {},
		"additional_parameters": [{"additional_parameter_key": "GSM", "additional_parameter_value": "180"}],
		"secondary_uom": "Kg",
	}


def _entry(item, row_index, primary_attribute=""):
	return {
		"name": item,
		"row_index": row_index,
		"primary_attribute": primary_attribute,
		"attributes": {"Colour": "Red"},
		"values": {"default": {"qty": 1, "rate": 2}},
		"schedule_date": "2026-09-20",
		"additional_parameters": "[]",
	}


class TestPurchaseOrderPrint(IntegrationTestCase):
	def _fetch(self, entries, rows, details):
		from essdee_yrp import print_helpers

		with (
			patch.object(print_helpers, "_group_items", return_value=[{"items": entries}]),
			patch("yrp.yrp.doctype.yrp_item.yrp_item.get_attribute_details", side_effect=details),
		):
			return print_helpers.fetch_item_details(rows)

	def test_each_size_item_gets_its_own_table_like_mrp(self):
		entries = [_entry("Shirt", "0", "Size"), _entry("Trouser", "1", "Size"), _entry("Shirt", "2", "Size")]
		groups = self._fetch(entries, [], lambda item: _attribute_details(item, "Size"))

		self.assertEqual(
			[[row["name"] for row in group["items"]] for group in groups], [["Shirt", "Shirt"], ["Trouser"]]
		)

	def test_rows_follow_mrp_text_order_and_carry_print_fields(self):
		entries = [_entry("Tape", "2"), _entry("Tape", "10")]
		rows = [
			frappe._dict(row_index="2", schedule_date="2026-09-23", secondary_uom=None),
			frappe._dict(row_index="10", schedule_date="2026-09-21", secondary_uom=None),
			frappe._dict(row_index="10", schedule_date="2026-09-25", secondary_uom=None),
		]
		groups = self._fetch(entries, rows, _attribute_details)

		self.assertEqual(len(groups), 1)
		self.assertEqual([row["row_index"] for row in groups[0]["items"]], ["10", "2"])
		self.assertEqual([row["delivery_date"] for row in groups[0]["items"]], ["2026-09-25", "2026-09-23"])
		self.assertEqual(groups[0]["items"][0]["secondary_uom"], "Kg")
		self.assertEqual(groups[0]["additional_parameters"][0]["additional_parameter_key"], "GSM")

	def test_table_totals_are_per_uom_and_discounted(self):
		from essdee_yrp import print_helpers

		group = {
			"items": [
				{"default_uom": "Kg", "secondary_uom": "Bags", "discount_percentage": 10, "values": {"default": {"qty": 100, "rate": 2, "secondary_qty": 4}}},
				{"default_uom": "Kg", "values": {"S": {"qty": 1.5, "rate": 10}, "M": {"qty": 2, "rate": 10}}},
				{"default_uom": "Nos", "values": {"default": {"qty": 5, "rate": 3}}},
			]
		}
		print_helpers.set_purchase_order_print_totals(group)

		self.assertEqual([row["print_amount"] for row in group["items"]], [180, 35, 15])
		self.assertEqual(group["total_amount"], 230)
		self.assertEqual(group["total_quantity"], "103.5 Kg, 5 Nos")
		self.assertEqual(group["total_secondary_quantity"], "4 Bags")

	def test_template_prints_row_comments_and_total_row(self):
		html = self._template()

		self.assertEqual(html.count("<th>Comments</th>"), 2)
		self.assertNotIn("show_comments", html)
		self.assertEqual(html.count("{{ j.comments or \"\" }}"), 2)
		self.assertEqual(html.count("i.total_quantity"), 2)
		self.assertEqual(html.count("fmt_money(i.total_amount"), 2)
		self.assertEqual(html.count("fmt_money(j.print_amount"), 2)

	def test_template_prints_row_delivery_date_column(self):
		html = self._template()

		self.assertEqual(html.count("<th>Delivery Date</th>"), 2)
		self.assertEqual(html.count("<td>{{ get_created_date(j.delivery_date) }}</td>"), 2)
		self.assertNotIn("Delivery Date:", html)

	def test_renders_row_delivery_date_column_without_show_delivery_details(self):
		from types import SimpleNamespace

		from essdee_yrp import print_helpers

		plain_group = {
			"primary_attribute": None,
			"attributes": ["Colour"],
			"additional_parameters": [],
			"items": [
				{
					"name": "Tape",
					"lot": "LOT-1",
					"attributes": {"Colour": "Red"},
					"additional_parameters": "[]",
					"default_uom": "Kg",
					"secondary_uom": "",
					"discount_percentage": 0,
					"delivery_location": "",
					"delivery_date": "2026-09-25",
					"comments": "Urgent",
					"values": {"default": {"qty": 10, "rate": 5, "tax": 5}},
				},
				{
					"name": "Tape",
					"lot": "LOT-2",
					"attributes": {"Colour": "Blue"},
					"additional_parameters": "[]",
					"default_uom": "Kg",
					"secondary_uom": "",
					"discount_percentage": 0,
					"delivery_location": "",
					"delivery_date": "",
					"comments": "",
					"values": {"default": {"qty": 4, "rate": 5, "tax": 5}},
				},
			],
		}
		size_group = {
			"primary_attribute": "Size",
			"attributes": ["Colour"],
			"additional_parameters": [],
			"items": [
				{
					"name": "Shirt",
					"lot": "LOT-3",
					"attributes": {"Colour": "Black"},
					"additional_parameters": "[]",
					"default_uom": "Pcs",
					"secondary_uom": "",
					"discount_percentage": 0,
					"delivery_location": "SUP-1",
					"delivery_date": "2026-09-28",
					"comments": "Folded",
					"values": {
						"S": {"qty": 2, "rate": 100, "tax": 5},
						"M": {"qty": 3, "rate": 100, "tax": 5},
					},
				}
			],
		}
		print_helpers.set_purchase_order_print_totals(plain_group)
		print_helpers.set_purchase_order_print_totals(size_group)

		doc = SimpleNamespace(
			name="PO-TEST-001",
			docstatus=1,
			supplier_name="Test Supplier",
			supplier_address=None,
			address_display="Tirupur",
			items=[],
			show_delivery_details=0,
			comments="",
			total=570,
			total_discount=0,
			total_tax=28.5,
			grand_total=598.5,
			in_words="INR Five Hundred Ninety Eight Only",
			terms_and_condition=None,
			approved_by=None,
			get_formatted=lambda field: "20-09-2026" if field == "transaction_date" else "",
		)
		context = {
			"doc": doc,
			"fetch_item_details": lambda _items: [size_group, plain_group],
			"get_user_signature": lambda _user: None,
		}

		html = frappe.render_template(self._template(), context)

		self.assertEqual(html.count("<th>Delivery Date</th>"), 2)
		self.assertIn("<td>25-09-2026</td>", html)
		self.assertIn("<td>28-09-2026</td>", html)
		self.assertNotIn("<th>Delivery Location</th>", html)
		self.assertNotIn("Delivery Location:", html)
		# Size-wise table has 6 columns before Amount (S.No., Item, Lot, Colour, Delivery Date, Comments)
		self.assertIn('<td colspan="6" class="text-right"><strong>Total:</strong>', html)
		# Plain table has 9 columns total (S.No., Item, Lot, Colour, Quantity, Rate, Delivery Date, Amount, Comments)
		plain_table = html.split("<th>Quantity</th>", 1)[1].split("</table>", 1)[0]
		total_row = plain_table.split("<strong>Total</strong>", 1)[1].split("</tr>", 1)[0]
		# After colspan="4" (Total), remaining cells: Qty, Rate, Delivery Date, Amount, Comments = 5 tds
		self.assertEqual(total_row.count("<td"), 5)

		# With show_delivery_details=1: Delivery Location appears, Delivery Date is not duplicated in size-wise sub-row
		doc.show_delivery_details = 1
		with patch("frappe.db.get_value", return_value="Main Store"):
			html_with_loc = frappe.render_template(self._template(), context)

		self.assertIn("<th>Delivery Location</th>", html_with_loc)
		self.assertIn("Delivery Location:", html_with_loc)
		self.assertNotIn("Delivery Date:", html_with_loc)
		self.assertEqual(html_with_loc.count("28-09-2026"), 1)
		plain_table_loc = html_with_loc.split("<th>Quantity</th>", 1)[1].split("</table>", 1)[0]
		total_row_loc = plain_table_loc.split("<strong>Total</strong>", 1)[1].split("</tr>", 1)[0]
		# Qty, Rate, Delivery Location, Delivery Date, Amount, Comments = 6 tds
		self.assertEqual(total_row_loc.count("<td"), 6)

	def test_web_row_comment_saves_and_prints_with_total_row(self):
		from essdee_yrp.fabric_store.documents.purchase_order import (
			get_purchase_order_editor,
			save_purchase_order_document,
		)

		name = frappe.db.get_value("Purchase Order", {"docstatus": 0, "is_yrp_managed": 1}, "name")
		if not name:
			self.skipTest("Needs a Draft YRP Purchase Order")
		editor = get_purchase_order_editor(name)
		editor["item_groups"][0]["items"][0]["comments"] = "Pack in 25 Kg bags"
		save_purchase_order_document(
			{**editor["values"], "item_details": editor["item_groups"]},
			name=name,
			expected_modified=str(editor["modified"]),
		)

		self.assertIn("Pack in 25 Kg bags", frappe.get_all("Purchase Order Item", {"parent": name}, pluck="comments"))
		html = frappe.get_print("Purchase Order", name, "Essdee Purchase Order")
		self.assertIn("<th>Comments</th>", html)
		self.assertIn("Pack in 25 Kg bags", html)
		self.assertIn("<strong>Total</strong>", html)

	def _template(self):
		path = (
			Path(frappe.get_app_path("essdee_yrp"))
			/ "essdee_yrp"
			/ "print_format"
			/ "essdee_purchase_order"
			/ "essdee_purchase_order.json"
		)
		return json.loads(json.loads(path.read_text())["format_data"])[-1]["options"]

	def test_template_uses_purchase_order_fields(self):
		path = (
			Path(frappe.get_app_path("essdee_yrp"))
			/ "essdee_yrp"
			/ "print_format"
			/ "essdee_purchase_order"
			/ "essdee_purchase_order.json"
		)
		template = json.loads(json.loads(path.read_text())["format_data"])[-1]["options"]

		self.assertIn('doc.get_formatted("transaction_date")', template)
		self.assertIn("doc.supplier_address", template)
		self.assertNotIn("po_date", template)
		self.assertNotIn("supplier_address_display", template)
		self.assertIn("get_created_date(j.delivery_date)", template)
		self.assertNotIn("{{ j.delivery_date }}", template)

	def test_missing_schedule_date_leaves_delivery_date_blank(self):
		rows = [frappe._dict(row_index="2", schedule_date=None, secondary_uom=None)]
		entry = dict(_entry("Tape", "2"), schedule_date=None)
		groups = self._fetch([entry], rows, _attribute_details)

		self.assertEqual(groups[0]["items"][0]["delivery_date"], "")

	def test_print_dates_render_day_first(self):
		from essdee_yrp import print_helpers

		self.assertEqual(print_helpers.get_created_date("2026-10-23 14:05:09"), "23-10-2026")
		self.assertRegex(print_helpers.get_current_user_time()[1], r"^\d{2}-\d{2}-\d{4} \d{2}:\d{2}$")

	def test_print_formats_do_not_print_raw_iso_dates(self):
		raw_date = re.compile(r"\{\{\s*[\w.]*(?:\.|\[')\w*date'?\]?\s*\}\}")
		app = Path(frappe.get_app_path("essdee_yrp"))
		sources = [*app.glob("essdee_yrp/print_format/*/*.json"), *app.glob("templates/print_formats/*.html")]
		offenders = [f"{path.name}: {match}" for path in sources for match in raw_date.findall(path.read_text())]

		self.assertEqual(offenders, [])

	def test_migrated_order_renders_without_missing_fields(self):
		name = "PO-2627-1082"
		if not frappe.db.exists("Purchase Order", name):
			self.skipTest("Needs the migrated MRP purchase order")
		html = frappe.get_print("Purchase Order", name, "Essdee Purchase Order")

		self.assertNotIn("no such element", html)
		self.assertIn("21-09-2026", html)
		self.assertIn("TIRUPUR, Tamil Nadu - 641602", html)

	def test_purchase_order_default_print_format_is_essdee_fixture(self):
		from essdee_yrp import hooks

		name = "Purchase Order-main-default_print_format"
		fixtures = json.loads((Path(__file__).parent / "fixtures/property_setter.json").read_text())
		setter = next(row for row in fixtures if row["name"] == name)
		self.assertEqual((setter["doc_type"], setter["property"], setter["value"]), ("Purchase Order", "default_print_format", "Essdee Purchase Order"))
		names = next(entry["filters"][0][2] for entry in hooks.fixtures if entry["dt"] == "Property Setter")
		self.assertIn(name, names)
		self.assertTrue(frappe.db.exists("Print Format", {"name": "Essdee Purchase Order", "doc_type": "Purchase Order", "disabled": 0}))
		self.assertEqual(frappe.get_meta("Purchase Order").default_print_format, "Essdee Purchase Order")

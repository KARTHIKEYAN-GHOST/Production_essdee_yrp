import json
import re
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from essdee_yrp import print_helpers


def _sized_row(received_type, quantities, row_index="1", comments=""):
	sizes = ("S", "M", "L", "XL", "2XL")
	return {
		"name": "Pyjama",
		"row_index": row_index,
		"comments": comments,
		"dimensions": {"lot": "L1", "received_type": received_type},
		"attributes": {"Stage": "Piece", "Colour": "Black"},
		"set_combination": '{"major_colour":"Black"}',
		"default_uom": "Pieces",
		"values": {
			size: {
				"received": quantities.get(size, 0),
				"ref_docname": f"{size}-{received_type}" if size in quantities else "",
			}
			for size in sizes
		},
	}


MIXED_SIZE_ROWS = (
	("Accepted", {"S": 58, "M": 187, "L": 130, "XL": 70, "2XL": 59}),
	("Adas", {"S": 7, "M": 8, "L": 13}),
	("Fusing Mistake", {"S": 1, "M": 1}),
)


def _grouped_row(received_type, quantity):
	return {
		"name": "Shirt",
		"dimensions": {"lot": "L1", "received_type": received_type},
		"attributes": {"Stage": "Cut", "Colour": "Black"},
		"set_combination": '{"major_colour":"Black"}',
		"values": {
			"S": {"received": 0, "ref_docname": ""},
			"M": {"received": quantity, "ref_docname": f"row-{received_type}"},
		},
	}


def render_work_order_grn(groups):
	template = Path(
		frappe.get_app_path("essdee_yrp", "templates", "print_formats", "essdee_goods_received_note.html")
	)
	doc = frappe._dict(name="GRN-1", against="YRP Work Order", items=[], lot="L1", comments="")
	return (
		frappe.get_jenv()
		.from_string(template.read_text())
		.render(doc=doc, frappe=frappe, get_grn_structure=lambda name: groups)
	)


def table_rows(html):
	rows = []
	for row in re.findall(r"<tr>(.*?)</tr>", html, flags=re.S):
		cells = [
			re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cell)).strip()
			for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S)
		]
		if cells and (cells[0] in ("1", "2", "3", "Total") or cells[1:2] == ["Total"]):
			rows.append(cells)
	return rows


class TestGoodsReceivedNotePrint(IntegrationTestCase):
	def test_grn_structure_merges_received_types_like_mrp(self):
		groups = [
			{
				"attributes": ["Stage", "Colour"],
				"items": [_grouped_row("Accepted", 10), _grouped_row("Rejected", 2)],
			}
		]
		doc = frappe._dict(items=[], lot="L1")
		with (
			patch.object(frappe, "get_doc", return_value=doc),
			patch.object(print_helpers, "_group_items", return_value=groups),
		):
			result = print_helpers.get_grn_structure("GRN-1")

		item = result[0]["items"][0]
		self.assertEqual(len(result[0]["items"]), 1)
		self.assertEqual(item["types"], ["Accepted", "Rejected"])
		self.assertEqual(item["values"]["M"]["types"], {"Accepted": 10, "Rejected": 2})
		self.assertEqual(item["values"]["S"]["types"], {"Accepted": 0, "Rejected": 0})
		self.assertEqual(result[0]["attributes"], ["Stage", "Colour"])

	def get_mixed_structure(self, rows=MIXED_SIZE_ROWS, comments=None):
		comments = comments or {}
		groups = [
			{
				"attributes": ["Stage", "Colour"],
				"primary_attribute": "Size",
				"primary_attribute_values": ["S", "M", "L", "XL", "2XL"],
				"lot": "L1",
				"items": [
					_sized_row(received_type, quantities, comments=comments.get(received_type, ""))
					for received_type, quantities in rows
				],
			}
		]
		doc = frappe._dict(items=[], lot="L1")
		with (
			patch.object(frappe, "get_doc", return_value=doc),
			patch.object(print_helpers, "_group_items", return_value=groups),
		):
			return print_helpers.get_grn_structure("GRN-1")

	def test_every_size_holds_every_received_type_so_rows_stay_aligned(self):
		item = self.get_mixed_structure()[0]["items"][0]
		self.assertEqual(item["types"], ["Accepted", "Adas", "Fusing Mistake"])
		for cell in item["values"].values():
			self.assertEqual(list(cell["types"]), item["types"])
		self.assertEqual(item["values"]["XL"]["types"], {"Accepted": 70, "Adas": 0, "Fusing Mistake": 0})
		column_totals = {size: sum(cell["types"].values()) for size, cell in item["values"].items()}
		self.assertEqual(column_totals, {"S": 66, "M": 196, "L": 143, "XL": 70, "2XL": 59})

	def test_repeated_received_type_rows_add_up_instead_of_repeating_the_row(self):
		rows = (("Accepted", {"S": 5}), ("Adas", {"S": 1}), ("Accepted", {"M": 4}))
		item = self.get_mixed_structure(rows)[0]["items"][0]
		self.assertEqual(item["types"], ["Accepted", "Adas"])
		self.assertEqual(item["values"]["S"]["types"], {"Accepted": 5, "Adas": 1})
		self.assertEqual(item["values"]["M"]["types"], {"Accepted": 4, "Adas": 0})

	def test_received_types_follow_the_grn_row_order_like_mrp(self):
		items = [
			_sized_row("Accepted", {"S": 1}),
			_sized_row("Oil Mark", {"S": 1}),
			_sized_row("Adas", {"S": 1}),
		]
		positions = {("1", "Accepted"): 0, ("1", "Adas"): 1, ("1", "Oil Mark"): 2}
		merged = print_helpers.merge_received_types(items, positions)
		self.assertEqual(merged[0]["types"], ["Accepted", "Adas", "Oil Mark"])

	def test_work_order_grid_prints_a_cell_per_size_and_correct_column_totals(self):
		rows = table_rows(render_work_order_grn(self.get_mixed_structure()))
		self.assertEqual({len(row) for row in rows}, {12})
		self.assertEqual(
			rows[1],
			[
				"2",
				"Piece",
				"Black",
				"Adas",
				"7.0 Pieces",
				"8.0 Pieces",
				"13.0 Pieces",
				"0.0 Pieces",
				"0.0 Pieces",
				"28.0",
				"-",
				"",
			],
		)
		self.assertEqual(
			rows[-1], ["Total", "", "", "", "66.0", "196.0", "143.0", "70.0", "59.0", "534.0", "-", ""]
		)

	def test_work_order_grid_prints_each_received_type_row_comment_once(self):
		comments = {"Accepted": "Pressed &amp; packed", "Adas": "Oil mark\nre-wash"}
		html = render_work_order_grn(self.get_mixed_structure(comments=comments))
		self.assertEqual(html.count("Pressed &amp; packed"), 1)
		self.assertEqual(html.count("Oil mark\nre-wash"), 1)
		self.assertNotIn("&amp;amp;", html)
		self.assertIn(">Comments<", html)

	def test_received_type_rows_keep_their_own_comments_when_merged(self):
		rows = (("Accepted", {"S": 5}), ("Adas", {"S": 1}), ("Accepted", {"M": 4}))
		comments = {"Accepted": "First", "Adas": "Second"}
		item = self.get_mixed_structure(rows, comments=comments)[0]["items"][0]
		self.assertEqual(item["type_comments"], {"Accepted": "First", "Adas": "Second"})

	def test_unsized_work_order_rows_print_each_received_type_quantity(self):
		items = [
			{**_grouped_row("Accepted", 0), "values": {"default": {"received": 10, "ref_docname": "a"}}},
			{**_grouped_row("Rejected", 0), "values": {"default": {"received": 2, "ref_docname": "r"}}},
		]
		merged = print_helpers.merge_received_types(items)
		rows = table_rows(render_work_order_grn([{"attributes": ["Colour"], "lot": "L1", "items": merged}]))
		self.assertEqual([row[4] for row in rows], ["10.0", "2.0", "12.0"])

	def test_party_name_line_is_not_repeated_in_the_address(self):
		strip = print_helpers.strip_party_name_line
		self.assertEqual(
			strip("Sri Iyyappa Garments<br>\n4/144/36, First Floor", "Sri Iyyappa Garments"),
			"4/144/36, First Floor",
		)
		self.assertEqual(strip("Essdee Store,\nChengapalli", "Essdee Store"), "Chengapalli")
		self.assertEqual(
			strip("Banswara Syntex Limited Unit-BSL<br>Banswara", "Banswara Syntex Limited"),
			"Banswara Syntex Limited Unit-BSL<br>Banswara",
		)
		self.assertEqual(strip(None, "Party"), "")

	def test_grn_print_shows_each_party_name_once(self):
		doc = frappe.get_doc(
			{
				"doctype": "YRP Goods Received Note",
				"supplier_name": "Sri Iyyappa Garments",
				"supplier_address_display": "Sri Iyyappa Garments<br>4/144/36, First Floor",
				"delivery_location_name": "Essdee Ironing Unit - Tirupur",
				"delivery_address_display": "Essdee Ironing Unit - Tirupur<br>No.1/2, Ground Floor",
			}
		)
		with patch.object(print_helpers, "get_dc_grn_letter_head", return_value=""):
			print_helpers.prepare_print_document(doc)
		self.assertEqual(doc.supplier_address_display, "4/144/36, First Floor")
		self.assertEqual(doc.delivery_address_display, "No.1/2, Ground Floor")

	def test_attribute_columns_sort_once_a_second_row_is_grouped(self):
		single = [{"attributes": ["Stage", "Colour"], "items": [{}]}]
		double = [{"attributes": ["Stage", "Panel", "Colour"], "items": [{}, {}]}]
		self.assertEqual(print_helpers.sort_grouped_attributes(single)[0]["attributes"], ["Stage", "Colour"])
		self.assertEqual(
			print_helpers.sort_grouped_attributes(double)[0]["attributes"], ["Colour", "Panel", "Stage"]
		)

	def test_print_keeps_stored_addresses_and_fills_missing_ones(self):
		doc = frappe.get_doc(
			{
				"doctype": "YRP Goods Received Note",
				"supplier": "SUP-1",
				"supplier_name": "Stored Supplier",
				"supplier_address_display": "Stored address",
				"delivery_location": "SUP-2",
				"delivery_address": "ADDR-2",
				"posting_date": "2026-09-21",
			}
		)
		with (
			patch.object(print_helpers, "get_supplier_address_display", return_value="Primary address"),
			patch.object(
				print_helpers, "_address_display", side_effect=lambda name: f"Linked {name}" if name else ""
			),
			patch.object(print_helpers, "_supplier_name", return_value="Delivery Unit"),
			patch.object(print_helpers, "get_dc_grn_letter_head", return_value="MRP Head"),
		):
			print_helpers.prepare_print_document(doc)

		self.assertEqual(doc.letter_head, "MRP Head")
		self.assertEqual(doc.supplier_name, "Stored Supplier")
		self.assertEqual(doc.supplier_address_display, "Stored address")
		self.assertEqual(doc.delivery_location_name, "Delivery Unit")
		self.assertEqual(doc.delivery_address_display, "Linked ADDR-2")
		self.assertEqual(str(doc.grn_date), "2026-09-21")

	def test_web_print_defaults_to_the_essdee_format_and_dc_grn_letter_head(self):
		from essdee_yrp.api import print as print_api

		name = frappe.db.get_value("YRP Goods Received Note", {"docstatus": 1}, "name")
		letter_head = frappe.db.get_value("Letter Head", {"disabled": 0}, "name")
		if not name or not letter_head:
			self.skipTest("Needs a submitted GRN and an enabled Letter Head")
		with patch.object(print_api, "get_dc_grn_letter_head", return_value=letter_head):
			options = print_api.get_print_options("YRP Goods Received Note", name)

		self.assertEqual(options["default_format"], "Essdee Goods Received Note")
		self.assertEqual(options["default_letter_head"], letter_head)

	def test_grn_structure_adds_correction_rows_to_the_main_rows(self):
		doc = frappe._dict(
			items=[frappe._dict(row_index=1, received_type="Accepted")],
			correction_items=[
				frappe._dict(row_index=1, received_type="Accepted", work_order_correction="WOC-A")
			],
			lot="L1",
		)
		with (
			patch.object(frappe, "get_doc", return_value=doc),
			patch.object(print_helpers, "_group_items", return_value=[]) as group_items,
		):
			print_helpers.get_grn_structure("GRN-1")
		rows = group_items.call_args.args[0]
		self.assertEqual([row["row_index"] for row in rows], [1, "correction:WOC-A:1"])

	def test_saved_grn_prints_correction_rows_in_the_main_table(self):
		name = frappe.db.get_value(
			"YRP Goods Received Note Item", {"parentfield": "correction_items", "docstatus": 1}, "parent"
		)
		if not name:
			self.skipTest("Needs a submitted GRN with correction rows")
		expected = frappe.db.sql(
			"""select sum(quantity) from `tabYRP Goods Received Note Item`
			where parent = %s and parentfield in ('items', 'correction_items')""",
			name,
		)[0][0]
		printed = sum(
			quantity
			for group in print_helpers.get_grn_structure(name)
			for item in group["items"]
			for cell in item["values"].values()
			for quantity in cell["types"].values()
		)
		self.assertAlmostEqual(printed, expected, 3)
		html = frappe.get_print(
			"YRP Goods Received Note", name, "Essdee Goods Received Note", no_letterhead=1
		)
		self.assertNotIn("Work Order Corrections", html)
		self.assertEqual(html.count("Particulars"), 1)


class TestGoodsReceivedNoteSecondaryQty(IntegrationTestCase):
	def merged_items(self, secondary):
		items = [
			{
				**_grouped_row(received_type, 0),
				"secondary_uom": "Roll",
				"values": {
					"default": {"received": quantity, "ref_docname": received_type, "secondary_qty": rolls}
				},
			}
			for received_type, quantity, rolls in secondary
		]
		return print_helpers.merge_received_types(items)

	def test_received_types_keep_their_own_secondary_qty(self):
		item = self.merged_items((("Accepted", 10, 3), ("Rejected", 2, 1), ("Accepted", 4, 2)))[0]
		self.assertEqual(item["type_secondary_qty"], {"Accepted": 5, "Rejected": 1})
		self.assertEqual(item["total_secondary_qty"], 6)

	def test_secondary_qty_column_prints_per_type_and_total(self):
		merged = self.merged_items((("Accepted", 10, 3), ("Rejected", 2, 1)))
		html = render_work_order_grn([{"attributes": ["Colour"], "lot": "L1", "items": merged}])
		self.assertIn(">Secondary Qty<", html)
		rows = table_rows(html)
		self.assertEqual([row[5] for row in rows], ["Roll: 3", "Roll: 1", "Roll: 4"])

	def test_every_size_prints_its_own_secondary_qty_per_type(self):
		accepted = _sized_row("Accepted", {"S": 5, "M": 4})
		accepted["values"]["S"]["secondary_quantities"] = [
			{"uom": "Roll", "qty": 2},
			{"uom": "Bag", "qty": 3},
		]
		rejected = _sized_row("Rejected", {"S": 1})
		rejected["values"]["S"]["secondary_quantities"] = [{"uom": "Roll", "qty": 1}]
		merged = print_helpers.merge_received_types([accepted, rejected])
		groups = [
			{
				"attributes": ["Stage", "Colour"],
				"primary_attribute": "Size",
				"primary_attribute_values": ["S", "M", "L", "XL", "2XL"],
				"lot": "L1",
				"items": merged,
			}
		]
		rows = table_rows(render_work_order_grn(groups))
		self.assertEqual(rows[0][4:6], ["5.0 Pieces (Roll: 2, Bag: 3)", "4.0 Pieces"])
		self.assertEqual(rows[1][4], "1.0 Pieces (Roll: 1)")
		self.assertEqual({len(row) for row in rows}, {12})

	def test_every_secondary_uom_prints_per_type_and_total(self):
		items = [
			{
				**_grouped_row(received_type, 0),
				"secondary_uom": "Roll",
				"values": {
					"default": {
						"received": 5,
						"ref_docname": received_type,
						"secondary_quantities": [{"uom": "Roll", "qty": rolls}, {"uom": "Bag", "qty": bags}],
					}
				},
			}
			for received_type, rolls, bags in (("Accepted", 2, 3), ("Rejected", 1, 0))
		]
		merged = print_helpers.merge_received_types(items)
		html = render_work_order_grn([{"attributes": ["Colour"], "lot": "L1", "items": merged}])
		self.assertEqual(
			[row[5] for row in table_rows(html)], ["Roll: 2, Bag: 3", "Roll: 1", "Roll: 3, Bag: 3"]
		)

	def test_secondary_qty_column_shows_a_dash_without_secondary_qty(self):
		merged = self.merged_items((("Accepted", 10, 0),))
		html = render_work_order_grn([{"attributes": ["Colour"], "lot": "L1", "items": merged}])
		self.assertIn("Secondary Qty", html)
		self.assertEqual([row[5] for row in table_rows(html)][1:], ["-"])


def render_rework_print(fmt, doc):
	from essdee_yrp.test_delivery_challan_print import print_format_data

	html = next(
		field["options"]
		for field in json.loads(print_format_data(fmt))
		if field.get("fieldname") == "_custom_html"
	)
	detail = {
		"item": "Tee",
		"lot": "L1",
		"grn_number": doc.name,
		"date": "2026-12-01",
		"types": {"Accepted": 5},
		"total": 5,
		"reworked_detail": {},
		"total_reworked": 0,
		"rework_detail": {},
		"size": "Size",
	}
	items = {"report_detail": {"S1": detail}, "types": ["Accepted"]}
	return (
		frappe.get_jenv()
		.from_string(html)
		.render(doc=doc, frappe=frappe, get_rework_items=lambda *args: (items, "S1"), get_created_date=str)
	)


class TestReworkPrintSecondaryQty(IntegrationTestCase):
	def test_rework_prints_show_every_secondary_uom(self):
		doc = frappe.new_doc("YRP Goods Received Note")
		doc.name = "GRN-1"
		doc.append(
			"items",
			{"quantity": 5, "secondary_quantities": '[{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 3}]'},
		)
		for fmt in ("essdee_rework_print", "essdee_reworked_print"):
			with self.subTest(fmt=fmt):
				self.assertIn("Roll: 2, Bag: 3", render_rework_print(fmt, doc))

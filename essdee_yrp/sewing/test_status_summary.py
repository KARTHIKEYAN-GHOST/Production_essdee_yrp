"""MRP readiness guards, independent of stock lifecycle and persisted fixtures."""

from datetime import date
from unittest import TestCase

import frappe

from essdee_yrp.sewing.reporting import DATE_FIELDS, READINESS_FIELDS, _assemble_status


class TestStatusSummaryReadiness(TestCase):
	def row(self, *, line=0, checking=0, aql=0, pre_final=0, final=0, reject=0):
		settings = frappe._dict(
			sewing_input_qty_type="Input", sewing_line_output_type="Line",
			type_wise_diff_summary="Checking", sewing_plan_inspection_type="AQL",
		)
		plan = frappe._dict(name="SP", item="Shirt", lot="Lot", work_order="WO")
		stages = [("Line", line, "Accepted"), ("Checking", checking, "Accepted"),
			("AQL", aql, "Accepted"), ("Checking", reject, "Reject")]
		snapshot = frappe._dict(
			plans={"SP": plan},
			orders=[frappe._dict(parent="SP", item_variant="Blue-M", set_combination={"major_colour": "Blue"}, quantity=100, pre_final=pre_final, final_inspection=final, fi_date=None)],
			entries=[frappe._dict(name=str(i), sewing_plan="SP", input_type=stage, received_type=receipt, entry_date=None)
				for i, (stage, _, receipt) in enumerate(stages)],
			details=[frappe._dict(parent=str(i), item_variant="Blue-M", set_combination={"major_colour": "Blue"}, quantity=quantity) for i, (_, quantity, _) in enumerate(stages)],
			lots={"Lot": frappe._dict(production_detail="IPD")},
			ipds={"IPD": frappe._dict(is_set_item=0, packing_attribute="Colour", primary_item_attribute="Size", set_item_attribute="Part")},
		)
		rows, _ = _assemble_status(snapshot, [], {"Blue-M": {"Colour": "Blue", "Size": "M"}}, settings, "Accepted", ["Line", "Checking", "AQL"])
		return rows[0]

	def test_zero_entries_do_not_create_readiness(self):
		row = self.row()
		for label, alias in READINESS_FIELDS.items():
			self.assertEqual(row[label], "")
			self.assertEqual(row[alias], "")

	def test_upstream_quantity_alone_leaves_downstream_readiness_blank(self):
		row = self.row(line=100, checking=80, aql=60, pre_final=0, final=0)
		self.assertEqual(row["Ready for Checking"], "Under Checking")
		self.assertEqual(row["Ready for AQL"], "Under AQL")
		self.assertEqual(row["Ready for Pre final"], "")
		self.assertEqual(row["Ready for Final Inspection"], "")

	def test_completed_quantity_without_source_leaves_checking_and_aql_blank(self):
		self.assertEqual(self.row(checking=10)["Ready for Checking"], "")
		self.assertEqual(self.row(aql=10)["Ready for AQL"], "")
		self.assertEqual(self.row(pre_final=10)["Ready for Pre final"], "")

	def test_final_inspection_only_needs_a_positive_final_quantity(self):
		self.assertEqual(self.row(final=10)["Ready for Final Inspection"], "Completed")
		self.assertEqual(self.row(pre_final=20, final=10)["Ready for Final Inspection"], "Under Final Inspection")
		self.assertEqual(self.row(aql=20, pre_final=-1, final=-1)["Ready for Pre final"], "")
		self.assertEqual(self.row(final=-1)["Ready for Final Inspection"], "")

	def test_checking_counts_rejects_but_aql_uses_accepted_output(self):
		row = self.row(line=10, reject=10, aql=5)
		self.assertEqual(row["Ready for Checking"], "Completed")
		self.assertEqual(row["Ready for AQL"], "")
		self.assertEqual(row["Checking Stock"], 0)
		self.assertEqual(row["Checking"], 0)
		self.assertEqual(row["Reject"], 10)


class TestStatusSummaryGrouping(TestCase):
	def setUp(self):
		self.settings = frappe._dict(
			sewing_input_qty_type="Input", sewing_line_output_type="Line",
			type_wise_diff_summary="Checking", sewing_plan_inspection_type="AQL",
		)
		self.ipd = frappe._dict(is_set_item=0, packing_attribute="Colour",
			primary_item_attribute="Size", set_item_attribute="Part")
		self.attributes = {
			"blue-m": {"Colour": "Blue", "Size": "M", "Finish": "Plain"},
			"blue-l": {"Colour": "Blue", "Size": "L", "Finish": "Plain"},
			"blue-rib": {"Colour": "Blue", "Size": "M", "Finish": "Rib"},
			"red-m": {"Colour": "Red", "Size": "M", "Finish": "Plain"},
		}
		self.snapshot = frappe._dict(
			plans={name: frappe._dict(name=name, item="Shirt", lot="Lot", work_order="WO-" + name)
				for name in ("SP1", "SP2")},
			orders=[], entries=[], details=[],
			lots={"Lot": frappe._dict(production_detail="IPD")}, ipds={"IPD": self.ipd},
		)

	def quantity(self, variant, qty, **fields):
		return frappe._dict(item_variant=variant, set_combination={"major_colour": self.attributes[variant]["Colour"]},
			quantity=qty, pre_final=0, final_inspection=0, fi_date=None,
			delivered_quantity=qty, received_qty=0, **fields)

	def assemble(self, calculated):
		return _assemble_status(self.snapshot, calculated, self.attributes, self.settings,
			"Accepted", ["Input", "Line", "Checking", "Reject", "AQL"])

	def test_same_non_size_attributes_merge_across_plans_before_readiness(self):
		self.snapshot.orders = [self.quantity("blue-m", 10, parent="SP1"),
			self.quantity("blue-l", 20, parent="SP2")]
		self.snapshot.entries = [frappe._dict(name="E1", sewing_plan="SP1", input_type="Line", received_type="Accepted", entry_date=None),
			frappe._dict(name="E2", sewing_plan="SP2", input_type="Checking", received_type="Accepted", entry_date=None)]
		self.snapshot.details = [self.quantity("blue-m", 10, parent="E1"), self.quantity("blue-l", 10, parent="E2")]
		rows, _ = self.assemble([self.quantity("blue-m", 10, parent="WO-SP1"), self.quantity("blue-l", 20, parent="WO-SP2")])
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["Order Qty"], 30)
		self.assertEqual(rows[0]["Delivered Qty"], 30)
		self.assertEqual(rows[0]["Ready for Checking"], "Completed")

	def test_non_size_attributes_and_set_combinations_are_part_of_identity(self):
		rows = [self.quantity("blue-m", 10, parent="WO-SP1"),
			self.quantity("blue-rib", 20, parent="WO-SP1"),
			self.quantity("blue-m", 30, parent="WO-SP1")]
		rows[2].set_combination["major_part"] = "Top"
		result, _ = self.assemble(rows)
		self.assertEqual([row["Delivered Qty"] for row in result], [10, 20, 30])

	def test_plan_then_calculated_item_order_is_preserved_across_phases(self):
		# Order rows arrive Blue first; calculated rows across plans arrive SP2 first.
		# MRP loops plans, then their calculated rows, before order/entry facts.
		self.snapshot.orders = [self.quantity("blue-m", 5, parent="SP1"),
			self.quantity("red-m", 7, parent="SP1")]
		rows, _ = self.assemble([self.quantity("blue-m", 3, parent="WO-SP2"),
			self.quantity("red-m", 7, parent="WO-SP1"), self.quantity("blue-m", 5, parent="WO-SP1")])
		self.assertEqual([row["colour"] for row in rows], ["Red", "Blue"])

	def test_observed_unconfigured_receipt_does_not_add_visible_column(self):
		self.snapshot.entries = [frappe._dict(name="E", sewing_plan="SP1", input_type="Input", received_type="Oil Mark", entry_date="2026-01-01")]
		self.snapshot.details = [self.quantity("blue-m", 5, parent="E")]
		rows, columns = self.assemble([self.quantity("blue-m", 10, parent="WO-SP1")])
		self.assertNotIn("Input Oil Mark", columns)
		self.assertEqual(rows[0]["Input Oil Mark"], 5)

	def test_zero_quantity_entries_still_contribute_dates(self):
		self.snapshot.entries = [frappe._dict(name="E", sewing_plan="SP1", input_type="Input", received_type="Accepted", entry_date="2026-01-01")]
		self.snapshot.details = [self.quantity("blue-m", 0, parent="E")]
		rows, _ = self.assemble([self.quantity("blue-m", 10, parent="WO-SP1")])
		self.assertEqual(str(rows[0]["Input Date"]), "2026-01-01")


class TestStatusSummaryDeliveredDate(TestCase):
	def setUp(self):
		self.settings = frappe._dict(
			sewing_input_qty_type="Input",
			sewing_line_output_type="Line",
			type_wise_diff_summary="Checking",
			sewing_plan_inspection_type="AQL",
		)
		self.ipd = frappe._dict(
			name="IPD",
			is_set_item=0,
			packing_attribute="Colour",
			primary_item_attribute="Size",
			set_item_attribute="Part",
			stiching_attribute="Panel",
		)
		self.attributes = {
			"red-m": {"Colour": "Red", "Size": "M", "Stage": "Piece"},
			"black-m": {"Colour": "Black", "Size": "M", "Stage": "Piece"},
			"green-m": {"Colour": "Green", "Size": "M", "Stage": "Piece"},
			"red-front-m": {"Colour": "Red", "Size": "M", "Stage": "Cut", "Panel": "Front"},
			"black-front-m": {"Colour": "Black", "Size": "M", "Stage": "Cut", "Panel": "Front"},
			"label-trim": {},
		}
		self.snapshot = frappe._dict(
			plans={"SP1": frappe._dict(name="SP1", item="Shirt", lot="Lot", work_order="WO-1")},
			orders=[
				frappe._dict(parent="SP1", item_variant="red-m", set_combination={"major_colour": "Red"}, quantity=100, pre_final=0, final_inspection=0, fi_date=None),
				frappe._dict(parent="SP1", item_variant="black-m", set_combination={"major_colour": "Black"}, quantity=100, pre_final=0, final_inspection=0, fi_date=None),
				frappe._dict(parent="SP1", item_variant="green-m", set_combination={"major_colour": "Green"}, quantity=100, pre_final=0, final_inspection=0, fi_date=None),
			],
			entries=[],
			details=[],
			lots={"Lot": frappe._dict(production_detail="IPD")},
			ipds={"IPD": self.ipd},
		)

	def assemble(self, dcs, dc_items, *, panel_parts=None):
		rows, _ = _assemble_status(
			self.snapshot,
			[],
			self.attributes,
			self.settings,
			"Accepted",
			["Input", "Line", "Checking", "AQL"],
			delivery_challans=dcs,
			delivery_challan_items=dc_items,
			panel_parts=panel_parts,
		)
		return {row["colour"]: row for row in rows}

	def test_date_fields_places_delivered_date_right_after_input_date(self):
		labels = list(DATE_FIELDS)
		self.assertIn("Delivered Date", labels)
		self.assertEqual(labels.index("Delivered Date"), labels.index("Input Date") + 1)
		self.assertEqual(DATE_FIELDS["Delivered Date"], "delivered_date")

	def test_per_colour_last_dc_date_and_blank_when_no_dc(self):
		dcs = [
			frappe._dict(name="DC-1", work_order="WO-1", posting_date="2026-12-10", docstatus=1),
			frappe._dict(name="DC-2", work_order="WO-1", posting_date="2026-12-15", docstatus=1),
		]
		dc_items = [
			frappe._dict(parent="DC-1", parentfield="items", item_variant="red-m", set_combination={"major_colour": "Red"}, qty=50),
			frappe._dict(parent="DC-2", parentfield="items", item_variant="black-m", set_combination={"major_colour": "Black"}, qty=40),
		]
		by_colour = self.assemble(dcs, dc_items)
		self.assertEqual(by_colour["Red"]["delivered_date"], date(2026, 12, 10))
		self.assertEqual(by_colour["Red"]["Delivered Date"], date(2026, 12, 10))
		self.assertEqual(by_colour["Black"]["delivered_date"], date(2026, 12, 15))
		self.assertEqual(by_colour["Black"]["Delivered Date"], date(2026, 12, 15))
		self.assertIsNone(by_colour["Green"]["delivered_date"])
		self.assertIsNone(by_colour["Green"]["Delivered Date"])

	def test_multiple_dcs_for_same_colour_picks_latest_date(self):
		dcs = [
			frappe._dict(name="DC-1", work_order="WO-1", posting_date="2026-12-10", docstatus=1),
			frappe._dict(name="DC-2", work_order="WO-1", posting_date="2026-12-16", docstatus=1),
			frappe._dict(name="DC-3", work_order="WO-1", posting_date="2026-12-13", docstatus=1),
		]
		dc_items = [
			frappe._dict(parent="DC-1", parentfield="items", item_variant="red-m", set_combination={"major_colour": "Red"}, qty=20),
			frappe._dict(parent="DC-2", parentfield="items", item_variant="red-m", set_combination={"major_colour": "Red"}, qty=30),
			frappe._dict(parent="DC-3", parentfield="items", item_variant="red-m", set_combination={"major_colour": "Red"}, qty=10),
		]
		by_colour = self.assemble(dcs, dc_items)
		self.assertEqual(by_colour["Red"]["Delivered Date"], date(2026, 12, 16))
		self.assertIsNone(by_colour["Black"]["Delivered Date"])

	def test_ignores_cancelled_dcs_zero_qty_correction_items_and_accessories(self):
		dcs = [
			frappe._dict(name="DC-SUB", work_order="WO-1", posting_date="2026-12-10", docstatus=1),
			frappe._dict(name="DC-CAN", work_order="WO-1", posting_date="2026-12-20", docstatus=2),
			frappe._dict(name="DC-ACC", work_order="WO-1", posting_date="2026-12-22", docstatus=1),
		]
		dc_items = [
			frappe._dict(parent="DC-SUB", parentfield="items", item_variant="red-m", set_combination={"major_colour": "Red"}, qty=10),
			frappe._dict(parent="DC-SUB", parentfield="items", item_variant="black-m", set_combination={"major_colour": "Black"}, qty=0),
			frappe._dict(parent="DC-SUB", parentfield="correction_items", item_variant="green-m", set_combination={"major_colour": "Green"}, qty=5),
			frappe._dict(parent="DC-CAN", parentfield="items", item_variant="red-m", set_combination={"major_colour": "Red"}, qty=25),
			frappe._dict(parent="DC-ACC", parentfield="items", item_variant="label-trim", set_combination={}, qty=100),
		]
		by_colour = self.assemble(dcs, dc_items)
		self.assertEqual(set(by_colour), {"Red", "Black", "Green"})
		self.assertEqual(by_colour["Red"]["Delivered Date"], date(2026, 12, 10))
		self.assertIsNone(by_colour["Black"]["Delivered Date"])
		self.assertIsNone(by_colour["Green"]["Delivered Date"])

	def test_cut_panel_dcs_map_to_garment_rows_and_set_parts_separately(self):
		set_ipd = frappe._dict(
			name="SET-IPD",
			is_set_item=1,
			packing_attribute="Colour",
			primary_item_attribute="Size",
			set_item_attribute="Part",
			stiching_attribute="Panel",
		)
		attrs = {
			"red-top-m": {"Colour": "Red", "Part": "Top", "Size": "M", "Stage": "Piece"},
			"navy-bot-m": {"Colour": "Navy", "Part": "Bottom", "Size": "M", "Stage": "Piece"},
			"red-top-front-m": {"Colour": "Red", "Panel": "Top Front", "Size": "M", "Stage": "Cut"},
			"navy-bot-front-m": {"Colour": "Navy", "Panel": "Bottom Front", "Size": "M", "Stage": "Cut"},
		}
		sc = {"major_colour": "Red", "major_part": "Top"}
		snapshot = frappe._dict(
			plans={"SP1": frappe._dict(name="SP1", item="Set", lot="Lot", work_order="WO-SET")},
			orders=[
				frappe._dict(parent="SP1", item_variant="red-top-m", set_combination=sc, quantity=50, pre_final=0, final_inspection=0, fi_date=None),
				frappe._dict(parent="SP1", item_variant="navy-bot-m", set_combination=sc, quantity=50, pre_final=0, final_inspection=0, fi_date=None),
			],
			entries=[],
			details=[],
			lots={"Lot": frappe._dict(production_detail="SET-IPD")},
			ipds={"SET-IPD": set_ipd},
		)
		dcs = [
			frappe._dict(name="DC-TOP", work_order="WO-SET", posting_date="2026-12-10", docstatus=1),
			frappe._dict(name="DC-BOT", work_order="WO-SET", posting_date="2026-12-15", docstatus=1),
		]
		dc_items = [
			frappe._dict(parent="DC-TOP", parentfield="items", item_variant="red-top-front-m", set_combination=sc, qty=50),
			frappe._dict(parent="DC-BOT", parentfield="items", item_variant="navy-bot-front-m", set_combination=sc, qty=50),
		]
		rows, _ = _assemble_status(
			snapshot,
			[],
			attrs,
			self.settings,
			"Accepted",
			["Input", "Line", "Checking", "AQL"],
			delivery_challans=dcs,
			delivery_challan_items=dc_items,
			panel_parts={"SET-IPD": {"Top Front": "Top", "Bottom Front": "Bottom"}},
		)
		by_part = {row["part"]: row for row in rows}
		self.assertEqual(by_part["Top"]["Delivered Date"], date(2026, 12, 10))
		self.assertEqual(by_part["Bottom"]["Delivered Date"], date(2026, 12, 15))

	def test_assemble_status_sets_work_order_status_for_closed_mode(self):
		rows, _ = _assemble_status(
			self.snapshot,
			[],
			self.attributes,
			self.settings,
			"Accepted",
			["Input", "Line", "Checking", "AQL"],
			work_order_status="Closed",
		)
		self.assertEqual(len(rows), 3)
		self.assertTrue(all(row["work_order_status"] == "Closed" for row in rows))

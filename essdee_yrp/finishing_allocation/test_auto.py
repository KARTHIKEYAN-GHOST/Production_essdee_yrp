from unittest.mock import patch

import frappe

from essdee_yrp.finishing_allocation import web
from essdee_yrp.finishing_allocation.auto import allocate_time_and_action
from essdee_yrp.finishing_allocation.test_allocation import UNITS, make_allocation, make_unit, planned_lot
from essdee_yrp.time_and_action.create import create_time_and_action
from essdee_yrp.time_and_action.lot_progress import LotProgress
from essdee_yrp.time_and_action.sheet import get_pending_counts, get_sheet_tab_rows
from essdee_yrp.time_and_action.test_create import submitted_production_order
from essdee_yrp.time_and_action.test_rules import DEPENDENCIES, STEPS, save_actuals, set_window
from essdee_yrp.time_and_action.testing import (
	TimeAndActionTestCase,
	add_cut_rows,
	add_cutting_plan,
	make_master,
	use_company_holidays,
)

FINISHING_ACTION = STEPS[-1][0]
PIECES_PER_BOX = "essdee_yrp.finishing_allocation.sources.get_fg_pieces_per_box"


def make_packing_work_order(lot, supplier, includes_packing=1):
	"""A bare packing Work Order, written without validation; returns it for the hook."""
	doc = frappe.get_doc(
		{
			"doctype": "YRP Work Order",
			"name": f"WO-FA-AUTO-{frappe.generate_hash(length=6)}",
			"lot": lot,
			"supplier": supplier,
			"includes_packing": includes_packing,
		}
	)
	doc.db_insert()
	return doc


def make_finishing_plan(lot, work_order, fp_status="Ready to Pack"):
	"""A bare Finishing Plan, written without validation; returns it for the hook."""
	doc = frappe.get_doc(
		{
			"doctype": "SD YRP Finishing Plan",
			"name": f"FP-FA-AUTO-{frappe.generate_hash(length=6)}",
			"lot": lot,
			"work_order": work_order,
			"fp_status": fp_status,
		}
	)
	doc.db_insert()
	return doc


class TestFinishingAllocationAuto(TimeAndActionTestCase):
	def setUp(self):
		use_company_holidays([])
		set_window(3650, 3650)
		self.master = make_master(STEPS, DEPENDENCIES).name
		self.manual, self.lot = planned_lot(1200), planned_lot(6000)
		self.unit_a = make_allocation(UNITS[0], "2026-12-01", [{"lot": self.manual, "target": 5000}])

	def create(self, lot, *units):
		return create_time_and_action(
			"SD YRP Lot", lot, self.master, "2026-11-02", planned_suppliers={FINISHING_ACTION: list(units)}
		)

	def lots(self, unit):
		return [(row["lot"], row["target"]) for row in web.get_allocation(unit)["rows"]]

	def unassigned(self):
		return {row["lot"] or row["production_order"]: row for row in web.get_allocations()["unassigned"]}

	def row_of(self, unit, lot):
		return next(row for row in web.get_allocation(unit)["rows"] if row["lot"] == lot)

	def test_lot_appears_on_its_finishing_unit_when_its_time_and_action_is_created(self):
		self.create(self.lot, make_unit("FA-TEST-NOT-A-UNIT"), UNITS[0])
		self.assertEqual(self.lots(UNITS[0]), [(self.manual, 5000), (self.lot, 5000)])
		self.assertNotIn(self.lot, self.unassigned())

	def test_saving_the_time_and_action_again_adds_no_duplicate(self):
		name = self.create(self.lot, UNITS[0])
		frappe.get_doc("SD YRP Time and Action", name).save()
		allocate_time_and_action(frappe.get_doc("SD YRP Time and Action", name))
		self.assertEqual([lot for lot, _target in self.lots(UNITS[0])].count(self.lot), 1)

	def test_manual_row_on_another_unit_is_kept(self):
		make_allocation(UNITS[1], "2026-12-01", [{"lot": self.lot, "target": 700}])
		self.create(self.lot, UNITS[0])
		self.assertEqual(self.lots(UNITS[0]), [(self.manual, 5000)])
		self.assertEqual(self.lots(UNITS[1]), [(self.lot, 700)])

	def test_lot_without_a_finishing_unit_is_listed_as_unassigned(self):
		self.create(self.lot, make_unit("FA-TEST-NOT-A-UNIT"))
		self.assertEqual(self.lots(UNITS[0]), [(self.manual, 5000)])
		self.assertIn(self.lot, self.unassigned())
		self.assertNotIn(self.manual, self.unassigned())

	def test_packing_work_order_supplier_is_the_unit_when_nothing_is_planned(self):
		make_packing_work_order(self.lot, UNITS[0])
		self.create(self.lot)
		self.assertEqual(self.lots(UNITS[0]), [(self.manual, 5000), (self.lot, 5000)])

	def test_planned_supplier_wins_over_the_work_order_supplier(self):
		make_allocation(UNITS[1], "2026-12-01", [])
		make_packing_work_order(self.lot, UNITS[0])
		self.create(self.lot, UNITS[1])
		self.assertEqual(self.lots(UNITS[0]), [(self.manual, 5000)])
		self.assertEqual(self.lots(UNITS[1]), [(self.lot, 12000)])

	def test_non_packing_work_order_is_ignored(self):
		make_packing_work_order(self.lot, UNITS[0], includes_packing=0)
		self.create(self.lot)
		self.assertEqual(self.lots(UNITS[0]), [(self.manual, 5000)])

	def test_only_a_new_time_and_action_adds_rows(self):
		doc_events = frappe.get_hooks("doc_events")
		hooks = {
			doctype: str(doc_events.get(doctype))
			for doctype in ("SD YRP Time and Action", "SD YRP Finishing Plan", "YRP Work Order")
		}
		self.assertIn("finishing_allocation.auto.allocate_time_and_action", hooks["SD YRP Time and Action"])
		self.assertNotIn(
			"finishing_allocation.auto", hooks["SD YRP Finishing Plan"] + hooks["YRP Work Order"]
		)
		self.assertEqual(
			doc_events["SD YRP Time and Action"]["after_insert"],
			["essdee_yrp.finishing_allocation.auto.allocate_time_and_action"],
		)

	def total(self):
		return sum(web.get_pending_tab_counts().values())

	def test_deleted_row_goes_back_to_unassigned(self):
		frappe.db.set_value("SD YRP Lot", self.lot, "total_order_quantity", 7000)
		name = self.create(self.lot, UNITS[0])
		before = web.get_pending_tab_counts()
		allocation = web.get_allocation(UNITS[0])
		row = next(row for row in allocation["rows"] if row["lot"] == self.lot)
		result = web.delete_row(UNITS[0], allocation["modified"], row["name"])
		self.assertEqual([row["lot"] for row in result["rows"]], [self.manual])
		listed = web.get_unassigned_lots()
		self.assertEqual(listed["pending_counts"], before)
		unassigned = {row["lot"]: row for row in listed["unassigned"]}[self.lot]
		self.assertEqual((unassigned["time_and_action"], unassigned["lot_qty"]), (name, 7000))
		self.assertEqual(self.unassigned()[self.lot], unassigned)
		frappe.get_doc("SD YRP Time and Action", name).save()
		self.assertEqual(self.lots(UNITS[0]), [(self.manual, 5000)])
		web.add_lots(UNITS[0], result["modified"], [{"lot": self.lot, "target": 5000}])
		self.assertEqual(self.lots(UNITS[0]), [(self.manual, 5000), (self.lot, 5000)])
		self.assertNotIn(self.lot, self.unassigned())

	def test_deleted_row_with_one_action_undated_goes_back_to_unassigned(self):
		name = self.create(self.lot, UNITS[0])
		save_actuals(name, {action: "2026-11-20" for action, _days in STEPS[:-1]})
		allocation = web.get_allocation(UNITS[0])
		row = next(row for row in allocation["rows"] if row["lot"] == self.lot)
		web.delete_row(UNITS[0], allocation["modified"], row["name"])
		self.assertEqual(self.unassigned()[self.lot]["time_and_action"], name)
		self.assertEqual(frappe.db.get_value("SD YRP Time and Action", name, web.REMOVED_FIELD), 0)

	def test_deleted_row_with_every_action_dated_is_removed_for_good(self):
		name = self.create(self.lot, UNITS[0])
		save_actuals(name, {action: "2026-11-20" for action, _days in STEPS})
		self.assertEqual(frappe.db.get_value("SD YRP Time and Action", name, "status"), "In Progress")
		allocation = web.get_allocation(UNITS[0])
		row = next(row for row in allocation["rows"] if row["lot"] == self.lot)
		web.delete_row(UNITS[0], allocation["modified"], row["name"])
		self.assertNotIn(self.lot, self.unassigned())
		self.assertEqual(frappe.db.get_value("SD YRP Time and Action", name, web.REMOVED_FIELD), 1)
		self.assertEqual(self.lots(UNITS[0]), [(self.manual, 5000)])

	def test_deleted_row_of_a_lot_marked_deleted_goes_back_to_unassigned(self):
		name = self.create(self.lot, UNITS[0])
		frappe.db.set_value("SD YRP Time and Action", name, web.REMOVED_FIELD, 1)
		allocation = web.get_allocation(UNITS[0])
		row = next(row for row in allocation["rows"] if row["lot"] == self.lot)
		web.delete_row(UNITS[0], allocation["modified"], row["name"])
		self.assertEqual(self.unassigned()[self.lot]["time_and_action"], name)

	def test_split_lot_goes_to_unassigned_only_when_its_last_row_is_deleted(self):
		self.create(self.lot, UNITS[0])
		make_allocation(UNITS[1], "2026-12-01", [{"lot": self.lot, "target": 700, "quantity": 1000}])
		allocation = web.get_allocation(UNITS[0])
		row = next(row for row in allocation["rows"] if row["lot"] == self.lot)
		web.delete_row(UNITS[0], allocation["modified"], row["name"])
		self.assertNotIn(self.lot, self.unassigned())
		other = web.get_allocation(UNITS[1])
		web.delete_row(UNITS[1], other["modified"], other["rows"][0]["name"])
		self.assertIn(self.lot, self.unassigned())

	def test_deleted_unassigned_row_is_not_listed_again(self):
		name = self.create(self.lot)
		self.assertIn(self.lot, self.unassigned())
		before = self.total()
		web.delete_unassigned(name)
		self.assertNotIn(self.lot, self.unassigned())
		self.assertEqual(self.total(), before - 1)
		self.assertEqual(self.lots(UNITS[0]), [(self.manual, 5000)])

	def test_production_order_time_and_action_goes_onto_its_planned_unit_in_pieces(self):
		order = submitted_production_order()
		name = create_time_and_action(
			"YRP Production Order",
			order,
			self.master,
			"2026-11-02",
			planned_suppliers={FINISHING_ACTION: [UNITS[0]]},
		)
		boxes = frappe.db.get_value("SD YRP Time and Action", name, "qty")
		with patch(PIECES_PER_BOX, return_value={"pieces_per_box": 5}):
			row = web.get_allocation(UNITS[0])["rows"][-1]
		self.assertEqual((row["lot"], row["production_order"]), (None, order))
		self.assertEqual((row["lot_qty"], row["planned_qty"]), (boxes * 5, boxes * 5))
		self.assertEqual((row["time_and_action"], row["is_pending"]), (name, True))
		self.assertNotIn(order, self.unassigned())

	def test_unassigned_production_order_can_be_assigned_to_a_unit(self):
		order = submitted_production_order()
		name = create_time_and_action("YRP Production Order", order, self.master, "2026-11-02")
		boxes = frappe.db.get_value("SD YRP Time and Action", name, "qty")
		with patch(PIECES_PER_BOX, return_value={"pieces_per_box": 4}):
			unassigned = self.unassigned()[order]
			self.assertEqual((unassigned["time_and_action"], unassigned["lot_qty"]), (name, boxes * 4))
			allocation = web.get_allocation(UNITS[0])
			result = web.add_lots(
				UNITS[0], allocation["modified"], [{"production_order": order, "target": 5000}]
			)
		self.assertEqual(result["rows"][-1]["production_order"], order)
		self.assertNotIn(order, self.unassigned())

	def test_row_needs_a_lot_or_a_production_order(self):
		doc = frappe.get_doc("SD YRP Finishing Allocation", UNITS[0])
		doc.append("rows", {"target": 5000})
		self.assertRaises(frappe.ValidationError, doc.save)

	def test_partially_dispatched_lot_with_an_in_progress_time_and_action_stays_open(self):
		self.create(self.lot, UNITS[0])
		work_order = make_packing_work_order(self.lot, UNITS[0])
		make_finishing_plan(self.lot, work_order.name, "Partially Dispatched")
		row = self.row_of(UNITS[0], self.lot)
		self.assertTrue(row["is_done"])
		self.assertTrue(row["is_open"])
		self.assertFalse(self.row_of(UNITS[0], self.manual)["is_open"])

	def test_in_progress_time_and_action_with_every_action_done_is_not_open_or_pending(self):
		name = self.create(self.lot, UNITS[0])
		self.assertTrue(self.row_of(UNITS[0], self.lot)["is_pending"])
		work_order = make_packing_work_order(self.lot, UNITS[0])
		make_finishing_plan(self.lot, work_order.name, "Dispatched")
		save_actuals(name, {action: "2026-11-20" for action, _days in STEPS})
		row = self.row_of(UNITS[0], self.lot)
		self.assertEqual(row["status"], "Completed")
		self.assertFalse(row["is_open"])
		self.assertFalse(row["is_pending"])

	def test_rows_show_the_lot_order_qty_until_cutting_is_completed(self):
		frappe.db.set_value("SD YRP Lot", self.lot, "total_order_quantity", 7000)
		frappe.db.set_value("SD YRP Lot", self.manual, "total_order_quantity", 1500)
		self.create(self.lot, UNITS[0])
		with patch.object(LotProgress, "dispatched_pieces", {self.lot: 3500}):
			row = self.row_of(UNITS[0], self.lot)
		self.assertEqual((row["is_pending"], row["lot_qty"], row["planned_qty"]), (True, 7000, 6000))
		self.assertNotIn("pending_qty", row)
		self.assertEqual(self.row_of(UNITS[0], self.manual)["lot_qty"], 1500)
		add_cut_rows(self.lot, 3000, 2900)
		plan = add_cutting_plan(self.lot, "Partially Completed")
		self.assertEqual(self.row_of(UNITS[0], self.lot)["lot_qty"], 7000)
		frappe.db.set_value("SD YRP Cutting Plan", plan, "cp_status", "Completed")
		self.assertEqual(self.row_of(UNITS[0], self.lot)["lot_qty"], 5900)

	def test_fully_dispatched_lot_and_lot_without_time_and_action_are_not_pending(self):
		name = self.create(self.lot, UNITS[0])
		frappe.db.set_value("SD YRP Time and Action", name, "qty", 6000)
		with patch.object(LotProgress, "dispatched_pieces", {self.lot: 6000}):
			row = self.row_of(UNITS[0], self.lot)
			manual = self.row_of(UNITS[0], self.manual)
		self.assertFalse(row["is_pending"])
		self.assertFalse(manual["is_pending"])

	def test_page_counts_and_unassigned_follow_the_sheet_tabs(self):
		order = submitted_production_order()
		ppo_name = create_time_and_action("YRP Production Order", order, self.master, "2026-11-02")
		frappe.db.set_value("SD YRP Lot", self.lot, "total_order_quantity", 7000)
		self.create(self.lot)
		payload = web.get_allocations()
		self.assertEqual(payload["pending_counts"], get_pending_counts(get_sheet_tab_rows()))
		self.assertEqual(web.get_pending_tab_counts(), payload["pending_counts"])
		unassigned = {row["time_and_action"]: row for row in payload["unassigned"]}
		self.assertEqual(
			(unassigned[ppo_name]["lot"], unassigned[ppo_name]["production_order"]), (None, order)
		)
		self.assertTrue(unassigned[ppo_name]["is_pending"])
		lot_row = next(row for row in payload["unassigned"] if row["lot"] == self.lot)
		self.assertTrue(lot_row["is_pending"])
		self.assertEqual(lot_row["lot_qty"], 7000)

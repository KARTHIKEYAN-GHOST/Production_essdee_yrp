import frappe

from essdee_yrp.planning.dashboard.lot_metrics import get_sewing_processes
from essdee_yrp.time_and_action import sheet
from essdee_yrp.time_and_action.create import create_time_and_action
from essdee_yrp.time_and_action.lot_progress import (
	WAITING_FOR_CUTTING,
	WAITING_FOR_IRONING,
	WAITING_FOR_SEWING,
	LotProgress,
)
from essdee_yrp.time_and_action.test_rules import DEPENDENCIES, STEPS, set_window
from essdee_yrp.time_and_action.testing import (
	TimeAndActionTestCase,
	add_cut_rows,
	add_cutting_plan,
	make_lot,
	make_master,
	use_company_holidays,
)


def insert(doctype, **values):
	doc = frappe.get_doc({"doctype": doctype, **values})
	doc.name = f"TA-TEST-{frappe.generate_hash(length=10)}"
	doc.db_insert()
	return doc.name


class TestLotProgress(TimeAndActionTestCase):
	"""Waiting for Ironing / Sewing / Cutting and the Finishing Plan GRN / dispatched pieces of a Lot."""

	def setUp(self):
		self.lot = make_lot()
		add_cut_rows(self.lot, 100)

	def progress(self):
		return LotProgress([self.lot])

	def add_work_order(self, process_name, received=0, includes_packing=0):
		name = insert(
			"YRP Work Order",
			lot=self.lot,
			process_name=process_name,
			includes_packing=includes_packing,
			is_rework=0,
			docstatus=1,
		)
		insert(
			"YRP Work Order Calculated Item",
			parent=name,
			parenttype="YRP Work Order",
			parentfield="work_order_calculated_items",
			received_qty=received,
		)
		return name

	def add_sewing(self, received):
		processes = get_sewing_processes()
		if not processes:
			self.skipTest("No sewing process on this site")
		return self.add_work_order(processes[0], received=received)

	def test_waiting_for_ironing_needs_ninety_percent_of_cut_pieces_received_in_sewing(self):
		self.add_sewing(89)
		self.assertFalse(self.progress().is_waiting_for_ironing(self.lot))
		self.add_sewing(1)
		self.assertTrue(self.progress().is_waiting_for_ironing(self.lot))

	def test_a_delivery_challan_against_the_packing_work_order_ends_waiting_for_ironing(self):
		self.add_sewing(95)
		packing = self.add_work_order("Ironing and Packing", includes_packing=1)
		self.assertTrue(self.progress().is_waiting_for_ironing(self.lot))
		insert("YRP Delivery Challan", work_order=packing, docstatus=0)
		self.assertTrue(self.progress().is_waiting_for_ironing(self.lot))
		insert("YRP Delivery Challan", work_order=packing, docstatus=1)
		self.assertFalse(self.progress().is_waiting_for_ironing(self.lot))

	def test_waiting_for_cutting_needs_a_cutting_work_order_without_a_cutting_plan(self):
		self.assertFalse(self.progress().is_waiting_for_cutting(self.lot))
		self.add_work_order("Knitting")
		self.assertFalse(self.progress().is_waiting_for_cutting(self.lot))
		self.add_work_order("Cutting")
		self.assertTrue(self.progress().is_waiting_for_cutting(self.lot))
		add_cutting_plan(self.lot, "Planned")
		self.assertTrue(self.progress().is_waiting_for_cutting(self.lot))

	def test_a_live_marker_ends_waiting_for_cutting(self):
		self.add_work_order("Cutting")
		plan = add_cutting_plan(self.lot, "Planned")
		insert("SD YRP Cutting Marker", cutting_plan=plan, lot=self.lot, docstatus=2)
		self.assertTrue(self.progress().is_waiting_for_cutting(self.lot))
		insert("SD YRP Cutting Marker", cutting_plan=plan, lot=self.lot, docstatus=0)
		self.assertFalse(self.progress().is_waiting_for_cutting(self.lot))

	def test_a_live_laysheet_ends_waiting_for_cutting(self):
		self.add_work_order("Cutting")
		plan = add_cutting_plan(self.lot, "Planned")
		insert("SD YRP Cutting LaySheet", cutting_plan=plan, lot=self.lot, status="Cancelled")
		self.assertTrue(self.progress().is_waiting_for_cutting(self.lot))
		insert("SD YRP Cutting LaySheet", cutting_plan=plan, lot=self.lot, status="Started")
		self.assertFalse(self.progress().is_waiting_for_cutting(self.lot))

	def test_waiting_for_cutting_ignores_a_cutting_plan_without_work_order(self):
		add_cutting_plan(self.lot, "Planned")
		self.assertFalse(self.progress().is_waiting_for_cutting(self.lot))

	def test_status_from_dates_and_quantities(self):
		progress = self.progress()
		progress.is_waiting_for_ironing = lambda lot: True
		self.assertEqual(progress.get_status(self.lot, "In ironing"), WAITING_FOR_IRONING)
		self.assertEqual(progress.get_status(self.lot, "Dispatched"), "Dispatched")
		progress.finishing_delivered_lots = {self.lot}
		self.assertEqual(progress.get_status(self.lot, "Ready for dispatch"), "Ready for dispatch")
		progress.finishing_delivered_lots = set()
		progress.is_waiting_for_ironing = lambda lot: False
		progress.is_waiting_for_cutting = lambda lot: True
		self.assertEqual(progress.get_status(self.lot, "In cutting"), WAITING_FOR_CUTTING)
		self.assertEqual(progress.get_status(self.lot, "Fabric not received"), "Fabric not received")
		self.assertEqual(progress.get_status(self.lot, "In sewing"), WAITING_FOR_SEWING)
		progress.is_waiting_for_cutting = lambda lot: False
		self.assertEqual(progress.get_status(self.lot, "In cutting"), "In cutting")
		self.assertEqual(progress.get_status(self.lot, "Fabric not received"), "Fabric not received")

	def test_dated_cutting_with_only_a_cutting_work_order_stays_in_cutting(self):
		self.add_work_order("Cutting")
		plan = add_cutting_plan(self.lot, "Cutting In Progress")
		insert("SD YRP Cutting LaySheet", cutting_plan=plan, lot=self.lot, status="Started")
		self.assertEqual(self.progress().get_status(self.lot, "In sewing"), WAITING_FOR_SEWING)
		self.assertEqual(self.progress().get_status(self.lot, "In ironing"), "In cutting")

	def test_dated_cutting_never_goes_back_to_waiting_for_cutting(self):
		self.assertEqual(self.progress().get_status(self.lot, "In sewing"), WAITING_FOR_SEWING)
		self.add_work_order("Cutting")
		self.assertEqual(self.progress().get_status(self.lot, "In sewing"), WAITING_FOR_SEWING)
		self.assertEqual(self.progress().get_status(self.lot, "In ironing"), "In cutting")

	def test_fabric_work_orders_alone_keep_the_fabric_stage(self):
		self.add_work_order("Knitting")
		self.add_work_order("Washing")
		self.assertEqual(self.progress().get_status(self.lot, "Fabric not received"), "Fabric not received")
		self.assertEqual(self.progress().get_status(self.lot, "In cutting"), "In cutting")
		self.add_work_order("Cutting")
		self.assertEqual(self.progress().get_status(self.lot, "Fabric not received"), "Fabric not received")

	def test_a_sewing_work_order_allows_in_sewing(self):
		self.add_work_order("Cutting")
		self.add_sewing(0)
		self.assertEqual(self.progress().get_status(self.lot, "In sewing"), WAITING_FOR_SEWING)
		self.assertEqual(self.progress().get_status(self.lot, "In ironing"), "In sewing")

	def test_pieces_sent_to_sewing_move_an_undated_cutting_to_sewing(self):
		self.add_work_order("Cutting")
		self.assertEqual(self.progress().get_status(self.lot, "In cutting"), WAITING_FOR_CUTTING)
		self.add_sewing(10)
		self.assertEqual(self.progress().get_status(self.lot, "In cutting"), "In sewing")

	def test_dated_sewing_waits_for_sewing_until_pieces_go_to_sewing(self):
		self.add_work_order("Cutting")
		self.assertEqual(self.progress().get_status(self.lot, "In sewing"), WAITING_FOR_SEWING)
		self.add_work_order("Printing")
		progress = self.progress()
		progress.embellishment_processes = {"Printing"}
		self.assertEqual(progress.get_status(self.lot, "In sewing"), WAITING_FOR_SEWING)
		self.add_sewing(0)
		self.assertEqual(self.progress().get_status(self.lot, "In sewing"), WAITING_FOR_SEWING)
		self.add_sewing(10)
		self.assertEqual(self.progress().get_status(self.lot, "In sewing"), "In sewing")

	def test_waiting_for_ironing_stays_ahead_of_waiting_for_sewing(self):
		self.add_sewing(95)
		self.assertEqual(self.progress().get_status(self.lot, "In sewing"), WAITING_FOR_IRONING)

	def test_ironing_onward_needs_a_delivery_challan_to_the_packing_work_order(self):
		self.add_sewing(95)
		packing = self.add_work_order("Ironing and Packing", includes_packing=1)
		self.assertEqual(self.progress().get_status(self.lot, "Ready for dispatch"), WAITING_FOR_IRONING)
		insert("YRP Delivery Challan", work_order=packing, docstatus=1)
		self.assertEqual(self.progress().get_status(self.lot, "Ready for dispatch"), "Ready for dispatch")
		self.assertEqual(self.progress().get_status(self.lot, "In cutting"), "In ironing")

	def test_an_embellishment_work_order_without_sewing_is_in_embellishment(self):
		self.add_work_order("Cutting")
		self.add_work_order("Printing")
		progress = self.progress()
		progress.embellishment_processes = {"Printing"}
		self.assertEqual(progress.get_status(self.lot, "In sewing"), WAITING_FOR_SEWING)
		self.assertEqual(progress.get_status(self.lot, "Fabric not received"), "In embellishment")
		self.assertEqual(progress.get_status(self.lot, "In cutting"), "In embellishment")
		self.add_sewing(0)
		progress = self.progress()
		progress.embellishment_processes = {"Printing"}
		self.assertEqual(progress.get_status(self.lot, "In sewing"), WAITING_FOR_SEWING)

	def test_later_progress_wins_over_an_embellishment_work_order(self):
		self.add_work_order("Printing")
		progress = self.progress()
		progress.embellishment_processes = {"Printing"}
		progress.dispatched_pieces = {self.lot: 10}
		self.assertEqual(progress.get_status(self.lot, "In sewing"), "In ironing")
		packing = self.add_work_order("Ironing and Packing", includes_packing=1)
		insert("YRP Delivery Challan", work_order=packing, docstatus=1)
		progress = self.progress()
		progress.embellishment_processes = {"Printing"}
		self.assertEqual(progress.get_status(self.lot, "In sewing"), "In ironing")

	def test_embellishment_processes_follow_the_emblishment_action(self):
		process = frappe.db.get_value("SD YRP Action", {"name": ["like", "%EMBLISHMENT%"]}, "process_name")
		if not process:
			self.skipTest("No EMBLISHMENT action with a process on this site")
		self.assertIn(process, self.progress().embellishment_processes)

	def add_finishing_plan(self, packed_boxes, dispatches):
		doc = frappe.new_doc("SD YRP Finishing Plan")
		doc.update({"lot": self.lot, "pieces_per_box": 10})
		doc.append("finishing_plan_grn_details", {"quantity": packed_boxes})
		for actual_date, pieces, cancelled in dispatches:
			doc.append(
				"finishing_plan_dispatch_logs",
				{"actual_date": actual_date, "dispatch_pieces": pieces, "cancelled": cancelled},
			)
		doc.name = f"TA-TEST-FP-{frappe.generate_hash(length=8)}"
		doc.db_insert()
		doc.set_parent_in_children()
		for child in doc.get_all_children():
			child.db_insert()

	def test_finishing_plan_grn_and_dispatched_pieces(self):
		self.add_finishing_plan(12, [("2026-11-01", 30, 0), ("2026-11-02", 20, 0), ("2026-11-03", 50, 1)])
		progress = self.progress()
		self.assertEqual(progress.packed_pieces[self.lot], 120)
		self.assertEqual(progress.dispatched_pieces[self.lot], 50)
		self.assertEqual(LotProgress([make_lot()]).packed_pieces, {})

	def test_sheet_rows_carry_the_quantities_and_lot_status(self):
		use_company_holidays([], "2025-01-01", "2028-12-31")
		set_window(3650, 3650)
		master = make_master(STEPS, DEPENDENCIES)
		name = create_time_and_action("SD YRP Lot", self.lot, master.name, "2026-11-02")
		self.add_finishing_plan(12, [("2026-11-01", 30, 0)])
		rows = {row["name"]: row for row in sheet.get_time_and_action_sheet(masters=[master.name])["rows"]}
		self.assertEqual((rows[name]["finishing_grn_qty"], rows[name]["dispatched_qty"]), (120, 30))
		self.assertEqual(rows[name]["stage"], sheet.get_lot_stages([self.lot])[self.lot])

from unittest.mock import patch

import frappe
from frappe.utils import getdate

from essdee_yrp.time_and_action.create import create_time_and_action
from essdee_yrp.time_and_action.finishing_dates import (
	DISPATCH_ACTION,
	apply_finishing_plan,
	get_dispatched_sizes,
	get_packed_pieces,
	get_size_threshold_date,
	get_threshold_date,
)
from essdee_yrp.time_and_action.test_rules import save_actuals, set_window
from essdee_yrp.time_and_action.testing import (
	TimeAndActionTestCase,
	make_lot,
	make_master,
	use_company_holidays,
)

TIME_AND_ACTION = "SD YRP Time and Action"
GROUP = "Ironing and Packing"
SEWING = "TA-TEST-SEW"
PACKING = "TA-TEST-PACK"
STEPS = [(SEWING, 1), (PACKING, 1), (DISPATCH_ACTION, 1)]
DEPENDENCIES = {PACKING: [SEWING], DISPATCH_ACTION: [PACKING]}
STOCK_ENTRY = "YRP Stock Entry"
PLAN_DISPATCH = "SD YRP Finishing Plan Dispatch"


def size_of_test_variant(variant):
	return variant.rsplit("-", 1)[-1]


def make_stock_entry(**values):
	doc = frappe.get_doc({"doctype": STOCK_ENTRY, "purpose": "Material Issue", "docstatus": 1, **values})
	doc.name = f"TA-TEST-SE-{frappe.generate_hash(length=8)}"
	doc.db_insert()
	for row in values.get("items") or []:
		row.parent = doc.name
		row.db_insert()
	return doc.name


class TestFinishingActualDate(TimeAndActionTestCase):
	"""Ironing + Packing from the GRN behind Dispatched; Dispatch when every size has 90 % of its cut dispatched."""

	def setUp(self):
		size_patch = patch(
			"essdee_yrp.time_and_action.finishing_dates.get_size_of", return_value=size_of_test_variant
		)
		size_patch.start()
		self.addCleanup(size_patch.stop)
		self.work_order = frappe.db.get_value("YRP Work Order", {"process_name": GROUP}, "name")
		if not self.work_order:
			self.skipTest(f"No {GROUP} Work Order on this site")
		use_company_holidays([], "2025-01-01", "2028-12-31")
		set_window(3650, 3650)
		frappe.db.set_single_value("SD YRP MRP Settings", "ta_actual_date_percentage", 90)
		frappe.db.set_single_value("SD YRP MRP Settings", "partially_dispatched_percentage", 90)
		master = make_master(STEPS, DEPENDENCIES)
		frappe.db.set_value("SD YRP Action", PACKING, "process_name", GROUP)
		self.lot = make_lot()
		self.name = create_time_and_action("SD YRP Lot", self.lot, master.name, "2026-11-02")
		save_actuals(self.name, {SEWING: "2026-11-01"})

	def add_packing_grn(self, posting_date, **values):
		doc = frappe.get_doc(
			{
				"doctype": "YRP Goods Received Note",
				"against": "YRP Work Order",
				"against_id": self.work_order,
				"lot": self.lot,
				"posting_date": posting_date,
				"includes_packing": 1,
				"from_finishing": 1,
				"is_return": 0,
				"docstatus": 1,
				**values,
			}
		)
		doc.name = f"TA-TEST-GRN-{frappe.generate_hash(length=8)}"
		doc.db_insert()
		return doc.name

	def plan(self, dispatches, packed_boxes=10, cuts=None):
		"""`dispatches`: [(actual_date, pieces or {size: pieces}[, cancelled])]; size M cut 100 by default."""
		doc = frappe.new_doc("SD YRP Finishing Plan")
		doc.update({"lot": self.lot, "work_order": self.work_order, "pieces_per_box": 10})
		for size, cutting_qty in (cuts or {"M": 100}).items():
			doc.append(
				"finishing_plan_details", {"item_variant": f"TA-TEST-{size}", "cutting_qty": cutting_qty}
			)
		doc.append("finishing_plan_grn_details", {"item_variant": "TA-TEST-M", "quantity": packed_boxes})
		for index, (actual_date, pieces, *cancelled) in enumerate(dispatches, start=1):
			size_pieces = pieces if isinstance(pieces, dict) else {"M": pieces}
			batches = frappe.as_json([{"size_pieces": size_pieces}])
			doc.append(
				"finishing_plan_dispatch_logs",
				{
					"idx": index,
					"stock_entry": make_stock_entry(packing_batch_dispatch_json=batches),
					"source_doctype": "SD YRP Finishing Plan",
					"posting_date": "2026-12-31",
					"actual_date": actual_date,
					"dispatch_pieces": sum(size_pieces.values()),
					"cancelled": cancelled[0] if cancelled else 0,
				},
			)
		return doc

	def apply(self, dispatches, packed_boxes=10, cancelled_on=None, cuts=None):
		apply_finishing_plan(self.plan(dispatches, packed_boxes, cuts), cancelled_on)
		return self.actual_dates()

	def actual_dates(self):
		doc = frappe.get_doc(TIME_AND_ACTION, self.name)
		return {row.action: row.actual_date and str(getdate(row.actual_date)) for row in doc.details}

	def test_packing_is_the_last_grn_before_the_dispatch_that_made_it_dispatched(self):
		self.add_packing_grn("2026-11-03")
		self.add_packing_grn("2026-11-05")
		self.add_packing_grn("2026-11-10")
		dates = self.apply([("2026-11-06", 50), ("2026-11-08", 45)])
		self.assertEqual(dates[PACKING], "2026-11-05")
		self.assertEqual(dates[DISPATCH_ACTION], "2026-11-08")

	def test_not_dispatched_yet_dates_nothing(self):
		self.add_packing_grn("2026-11-03")
		dates = self.apply([("2026-11-06", 85)])
		self.assertIsNone(dates[PACKING])
		self.assertIsNone(dates[DISPATCH_ACTION])

	def test_dispatch_is_dated_when_ninety_percent_of_the_cut_is_dispatched(self):
		self.add_packing_grn("2026-11-03")
		dates = self.apply([("2026-11-06", 80), ("2026-11-07", 9), ("2026-11-09", 1)], packed_boxes=10)
		self.assertEqual(dates[DISPATCH_ACTION], "2026-11-09")
		dates = self.apply([("2026-11-06", 80), ("2026-11-07", 9), ("2026-11-09", 1)], packed_boxes=9)
		self.assertEqual(dates[DISPATCH_ACTION], "2026-11-09", "a later recompute keeps the first date")
		dates = self.apply(
			[("2026-11-06", 80), ("2026-11-07", 9), ("2026-11-09", 1, 1), ("2026-11-10", 1)],
			packed_boxes=9,
			cancelled_on="2026-11-09",
		)
		self.assertEqual(dates[DISPATCH_ACTION], "2026-11-10")

	def test_cancel_moves_to_the_next_qualifying_dispatch_then_clears(self):
		self.add_packing_grn("2026-11-03")
		self.apply([("2026-11-06", 92), ("2026-11-09", 5)])
		self.assertEqual(self.actual_dates()[DISPATCH_ACTION], "2026-11-06")
		dates = self.apply(
			[("2026-11-06", 92, 1), ("2026-11-07", 88), ("2026-11-09", 5)], cancelled_on="2026-11-06"
		)
		self.assertEqual(dates[PACKING], "2026-11-03")
		self.assertEqual(dates[DISPATCH_ACTION], "2026-11-09")
		dates = self.apply(
			[("2026-11-06", 92, 1), ("2026-11-07", 88), ("2026-11-09", 5, 1)], cancelled_on="2026-11-09"
		)
		self.assertIsNone(dates[PACKING])
		self.assertIsNone(dates[DISPATCH_ACTION])

	def test_later_grn_and_dispatch_keep_the_dates_and_update_the_quantity(self):
		self.add_packing_grn("2026-12-02")
		dates = self.apply([("2026-12-02", 90)], packed_boxes=9)
		self.assertEqual((dates[PACKING], dates[DISPATCH_ACTION]), ("2026-12-02", "2026-12-02"))
		self.add_packing_grn("2026-12-04")
		dates = self.apply([("2026-12-02", 90), ("2026-12-04", 6)], packed_boxes=10)
		self.assertEqual((dates[PACKING], dates[DISPATCH_ACTION]), ("2026-12-02", "2026-12-02"))
		self.assertEqual(get_packed_pieces(self.plan([], packed_boxes=10)), 100)

	def test_all_packed_pieces_dispatched_under_the_cut_percentage_dates_nothing(self):
		self.add_packing_grn("2026-12-02")
		save_actuals(self.name, {PACKING: "2026-12-02"})
		self.assertIsNone(self.apply([("2026-12-02", 20)], packed_boxes=2)[DISPATCH_ACTION])
		self.assertIsNone(self.apply([("2026-12-02", 81)], packed_boxes=9)[DISPATCH_ACTION])
		dates = self.apply([("2026-12-02", 81), ("2026-12-04", 9)], packed_boxes=10)
		self.assertEqual(dates[DISPATCH_ACTION], "2026-12-04")

	def test_one_size_under_the_percentage_dates_nothing(self):
		self.add_packing_grn("2026-12-02")
		save_actuals(self.name, {PACKING: "2026-12-02"})
		cuts = {"S": 100, "M": 200, "L": 0}
		dates = self.apply([("2026-12-02", {"S": 100, "M": 100}), ("2026-12-03", {"M": 79})], cuts=cuts)
		self.assertIsNone(dates[DISPATCH_ACTION])

	def test_every_size_at_the_percentage_dates_the_first_qualifying_dispatch(self):
		self.add_packing_grn("2026-12-02")
		save_actuals(self.name, {PACKING: "2026-12-02"})
		cuts = {"S": 100, "M": 200, "L": 0}
		dispatches = [
			("2026-12-02", {"S": 50, "M": 150}),
			("2026-12-03", {"S": 40}),
			("2026-12-04", {"M": 30}),
			("2026-12-05", {"S": 10, "M": 20}),
		]
		self.assertEqual(self.apply(dispatches, cuts=cuts)[DISPATCH_ACTION], "2026-12-04")

	def test_cancelling_a_later_dispatch_keeps_the_date(self):
		self.add_packing_grn("2026-12-02")
		self.apply([("2026-12-02", 90)], packed_boxes=9)
		self.add_packing_grn("2026-12-03")
		dates = self.apply(
			[("2026-12-02", 90), ("2026-12-04", 5, 1)], packed_boxes=11, cancelled_on="2026-12-04"
		)
		self.assertEqual((dates[PACKING], dates[DISPATCH_ACTION]), ("2026-12-02", "2026-12-02"))

	def test_cancelling_the_crossing_dispatch_recomputes_or_clears(self):
		self.add_packing_grn("2026-12-02")
		save_actuals(self.name, {PACKING: "2026-12-02"})
		self.apply([("2026-12-02", 90), ("2026-12-03", 95)], packed_boxes=19)
		dates = self.apply(
			[("2026-12-02", 90, 1), ("2026-12-03", 95)], packed_boxes=19, cancelled_on="2026-12-02"
		)
		self.assertEqual(dates[DISPATCH_ACTION], "2026-12-03")
		dates = self.apply(
			[("2026-12-02", 90, 1), ("2026-12-03", 95, 1)], packed_boxes=19, cancelled_on="2026-12-03"
		)
		self.assertIsNone(dates[DISPATCH_ACTION])

	def test_cancelling_the_packing_grn_recomputes_and_a_later_one_keeps(self):
		self.add_packing_grn("2026-12-01")
		crossing = self.add_packing_grn("2026-12-02")
		later = self.add_packing_grn("2026-12-05")
		dispatches, cuts = [("2026-12-04", {"M": 180})], {"M": 100, "S": 100}
		self.assertEqual(self.apply(dispatches, packed_boxes=20, cuts=cuts)[PACKING], "2026-12-02")
		frappe.db.set_value("YRP Goods Received Note", later, "docstatus", 2)
		self.assertEqual(
			self.apply(dispatches, packed_boxes=20, cancelled_on="2026-12-05", cuts=cuts)[PACKING],
			"2026-12-02",
		)
		frappe.db.set_value("YRP Goods Received Note", crossing, "docstatus", 2)
		self.assertEqual(
			self.apply(dispatches, packed_boxes=20, cancelled_on="2026-12-02", cuts=cuts)[PACKING],
			"2026-12-01",
		)

	def test_dispatch_uses_the_actual_date_not_the_posting_date(self):
		self.add_packing_grn("2026-11-03")
		dates = self.apply([("2026-11-06", 50), ("2026-11-08", 45)])
		self.assertEqual((dates[PACKING], dates[DISPATCH_ACTION]), ("2026-11-03", "2026-11-08"))

	def test_cancelling_a_packing_grn_after_the_dates_keeps_them(self):
		self.add_packing_grn("2026-12-01")
		later = self.add_packing_grn("2026-12-06")
		dispatches = [("2026-12-04", 90)]
		self.assertEqual(self.apply(dispatches, packed_boxes=10)[DISPATCH_ACTION], "2026-12-04")
		frappe.db.set_value("YRP Goods Received Note", later, "docstatus", 2)
		dates = self.apply(dispatches, packed_boxes=9, cancelled_on="2026-12-06")
		self.assertEqual((dates[PACKING], dates[DISPATCH_ACTION]), ("2026-12-01", "2026-12-04"))

	def test_manual_dispatch_date_is_untouched(self):
		self.add_packing_grn("2026-11-03")
		save_actuals(self.name, {PACKING: "2026-11-04", DISPATCH_ACTION: "2026-11-20"})
		dates = self.apply([("2026-11-06", 95)])
		self.assertEqual(dates[PACKING], "2026-11-04")
		self.assertEqual(dates[DISPATCH_ACTION], "2026-11-20")
		dates = self.apply([("2026-11-06", 95, 1)], cancelled_on="2026-11-06")
		self.assertEqual((dates[PACKING], dates[DISPATCH_ACTION]), ("2026-11-04", "2026-11-20"))

	def test_feature_off_dates_nothing(self):
		frappe.db.set_single_value("SD YRP MRP Settings", "ta_actual_date_percentage", None)
		self.add_packing_grn("2026-11-03")
		self.assertIsNone(self.apply([("2026-11-06", 95)])[DISPATCH_ACTION])


class TestThresholdDate(TimeAndActionTestCase):
	def test_first_dispatch_reaching_the_percentage(self):
		dispatches = [(getdate("2026-11-01"), 50), (getdate("2026-11-02"), 40), (getdate("2026-11-03"), 10)]
		self.assertEqual(get_threshold_date(dispatches, 100, 90), getdate("2026-11-02"))
		self.assertEqual(get_threshold_date(dispatches, 100, 91), getdate("2026-11-03"))
		self.assertIsNone(get_threshold_date(dispatches, 200, 90))

	def test_no_base_quantity_is_never_met(self):
		self.assertIsNone(get_threshold_date([(getdate("2026-11-01"), 10)], 0, 90))


class TestSizeThresholdDate(TimeAndActionTestCase):
	def test_first_dispatch_taking_every_size_to_the_percentage(self):
		dispatches = [
			(getdate("2026-11-01"), {"S": 95}),
			(getdate("2026-11-02"), {"M": 80}),
			(getdate("2026-11-03"), {"M": 10}),
		]
		cut = {"S": 100, "M": 100, "L": 0}
		self.assertEqual(get_size_threshold_date(dispatches, cut, 90), getdate("2026-11-03"))
		self.assertIsNone(get_size_threshold_date(dispatches, cut, 91))

	def test_no_cut_is_never_met(self):
		self.assertIsNone(get_size_threshold_date([(getdate("2026-11-01"), {"M": 10})], {"M": 0}, 90))


class TestDispatchedSizes(TimeAndActionTestCase):
	"""Pieces per size one dispatch log moved out of a plan: batch pieces, or legacy boxes × pieces per box."""

	def plan(self):
		doc = frappe.new_doc("SD YRP Finishing Plan")
		doc.update({"name": "TA-TEST-FP", "pieces_per_box": 10})
		return doc

	def test_direct_legacy_dispatch_counts_stock_entry_boxes(self):
		items = [
			frappe.get_doc({"doctype": "YRP Stock Entry Detail", "item": "TA-TEST-S", "qty": 2}),
			frappe.get_doc({"doctype": "YRP Stock Entry Detail", "item": "TA-TEST-M", "qty": 3}),
		]
		for row in items:
			row.update({"parenttype": STOCK_ENTRY, "parentfield": "items", "name": frappe.generate_hash()})
		log = frappe._dict(stock_entry=make_stock_entry(items=items), source_doctype="SD YRP Finishing Plan")
		self.assertEqual(get_dispatched_sizes(self.plan(), log, size_of_test_variant), {"S": 20, "M": 30})

	def test_plan_dispatch_counts_this_plans_rows_only(self):
		plan = self.plan()
		batches = [
			{"finishing_plan": plan.name, "size_pieces": {"S": 7}},
			{"finishing_plan": "TA-TEST-OTHER", "size_pieces": {"S": 100}},
		]
		dispatch = frappe.get_doc({"doctype": PLAN_DISPATCH, "docstatus": 1})
		dispatch.name = f"TA-TEST-FPD-{frappe.generate_hash(length=8)}"
		dispatch.db_insert()
		for against_id, variant, quantity, source in [
			(plan.name, "TA-TEST-M", 4, "legacy"),
			(plan.name, "TA-TEST-L", 1, None),
			(plan.name, "TA-TEST-S", 7, "batch"),
			("TA-TEST-OTHER", "TA-TEST-M", 9, "legacy"),
		]:
			row = frappe.get_doc(
				{
					"doctype": "SD YRP Finishing Plan Dispatch Item",
					"parent": dispatch.name,
					"parenttype": PLAN_DISPATCH,
					"parentfield": "finishing_plan_dispatch_items",
					"against_id": against_id,
					"item_variant": variant,
					"quantity": quantity,
					"packing_source": source,
				}
			)
			row.name = frappe.generate_hash()
			row.db_insert()
		log = frappe._dict(
			stock_entry=make_stock_entry(packing_batch_dispatch_json=frappe.as_json(batches)),
			source_doctype=PLAN_DISPATCH,
			source_name=dispatch.name,
		)
		self.assertEqual(get_dispatched_sizes(plan, log, size_of_test_variant), {"S": 7, "M": 40, "L": 10})

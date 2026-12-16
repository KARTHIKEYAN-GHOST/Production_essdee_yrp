import frappe
from frappe.utils import getdate

from essdee_yrp.finishing_allocation import web
from essdee_yrp.finishing_allocation.test_allocation import UNITS, make_allocation, payload_rows, planned_lot
from essdee_yrp.time_and_action.create import create_time_and_action
from essdee_yrp.time_and_action.test_create import submitted_production_order
from essdee_yrp.time_and_action.test_rules import set_window
from essdee_yrp.time_and_action.testing import (
	TimeAndActionTestCase,
	make_master,
	use_allocation_edit_user,
	use_company_holidays,
)
from essdee_yrp.time_and_action.update import update_actual_dates

TIME_AND_ACTION = "SD YRP Time and Action"
SEW = "FA-TEST-SEW"
PACK = "FA-TEST-PACK"
STEPS = [(SEW, 2), (PACK, 2), ("DISPATCH", 1)]
LEAD_TIME_DATES = {SEW: "2026-11-04", PACK: "2026-11-06", "DISPATCH": "2026-11-07"}


def get_dates(time_and_action) -> dict:
	doc = frappe.get_doc(TIME_AND_ACTION, time_and_action)
	return {row.action: str(row.rescheduled_date) for row in doc.details}


def stored_dates(doc) -> list:
	doc = frappe.get_doc(doc.doctype, doc.name)
	return [(str(row.end_date), str(row.revised_dispatch_date)) for row in doc.rows]


class TestFinishingAllocationTimeAndActionDates(TimeAndActionTestCase):
	"""The T&A owns the Dispatch date, shown as Rev Dispatch; the allocation End is its own Start + qty / target."""

	def setUp(self):
		use_company_holidays([])
		use_allocation_edit_user()
		set_window(3650, 3650)
		self.master = master = make_master(STEPS, {})
		process = frappe.db.get_value("YRP Process", {"includes_packing": 1}, "name")
		frappe.db.set_value("SD YRP Action", PACK, "process_name", process)
		self.lot, self.other = planned_lot(24000), planned_lot(1200)
		self.time_and_action = create_time_and_action("SD YRP Lot", self.lot, master.name, "2026-11-02")

	def allocation(self, start_date="2026-12-01"):
		return make_allocation(
			UNITS[0], start_date, [{"lot": self.lot, "target": 12000}, {"lot": self.other, "target": 12000}]
		)

	def modified(self):
		return str(frappe.db.get_value(TIME_AND_ACTION, self.time_and_action, "modified"))

	def test_sewing_actual_moves_rev_dispatch_and_keeps_the_calculated_end(self):
		doc = self.allocation("2026-11-26")
		update_actual_dates(
			self.time_and_action,
			[{"action": SEW, "actual_date": "2026-11-30", "reason": "late"}],
			self.modified(),
		)
		dates = get_dates(self.time_and_action)
		self.assertEqual((dates[PACK], dates["DISPATCH"]), ("2026-12-02", "2026-12-03"))
		self.assertEqual(stored_dates(doc)[0], ("2026-11-28", "2026-12-03"))
		view = web.get_allocation(doc.name)["rows"]
		self.assertEqual(
			(str(view[0]["end_date"]), str(view[0]["revised_dispatch_date"])), stored_dates(doc)[0]
		)

	def test_allocation_save_and_reorder_keep_the_time_and_action_and_chain_calculated_ends(self):
		modified = self.modified()
		doc = self.allocation()
		self.assertEqual(get_dates(self.time_and_action), LEAD_TIME_DATES)
		self.assertEqual(stored_dates(doc), [("2026-12-03", "2026-11-07"), ("2026-12-04", "None")])
		result = web.save_allocation(doc.name, str(doc.modified), rows=list(reversed(payload_rows(doc))))
		self.assertEqual(get_dates(self.time_and_action), LEAD_TIME_DATES)
		self.assertEqual(self.modified(), modified)
		self.assertEqual(
			[(row["lot"], str(row["end_date"]), str(row["revised_dispatch_date"])) for row in result["rows"]],
			[(self.other, "2026-12-01", "None"), (self.lot, "2026-12-03", "2026-11-07")],
		)
		self.assertEqual(stored_dates(doc), [("2026-12-01", "None"), ("2026-12-03", "2026-11-07")])

	def test_freeze_copies_the_time_and_action_dispatch_and_slip_follows(self):
		doc = self.allocation()
		frozen = web.freeze_dispatch_dates(doc.name, str(doc.modified))
		self.assertEqual(
			[row["frozen_dispatch_date"] for row in frozen["rows"]], [getdate("2026-11-07"), None]
		)
		update_actual_dates(
			self.time_and_action,
			[{"action": SEW, "actual_date": "2026-11-06", "reason": "late"}],
			self.modified(),
		)
		self.assertEqual(web.get_allocation(doc.name)["rows"][0]["slip"], 2)

	def test_production_order_row_shows_its_time_and_action_dispatch(self):
		order = submitted_production_order()
		create_time_and_action("YRP Production Order", order, self.master.name, "2026-11-02")
		doc = make_allocation(UNITS[0], "2026-12-01", [{"production_order": order, "target": 12000}])
		self.assertEqual(stored_dates(doc), [("2026-12-06", "2026-11-07")])
		row = web.get_allocation(doc.name)["rows"][0]
		self.assertEqual(
			(str(row["end_date"]), str(row["revised_dispatch_date"])), ("2026-12-06", "2026-11-07")
		)

	def test_time_and_action_save_keeps_a_typed_start(self):
		doc = self.allocation("2026-11-26")
		rows = payload_rows(doc)
		rows[0].update(is_start_auto=0, start_date="2026-11-20")
		web.save_allocation(doc.name, str(doc.modified), rows=rows)
		update_actual_dates(
			self.time_and_action,
			[{"action": SEW, "actual_date": "2026-11-30", "reason": "late"}],
			self.modified(),
		)
		row = frappe.get_doc(doc.doctype, doc.name).rows[0]
		self.assertEqual((str(row.start_date), row.is_start_auto), ("2026-11-20", 0))
		self.assertEqual(stored_dates(doc)[0], ("2026-11-22", "2026-12-03"))

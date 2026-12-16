from datetime import timedelta

import frappe
from frappe.utils import getdate

from essdee_yrp.finishing_allocation import web
from essdee_yrp.finishing_allocation.test_allocation import UNITS, make_allocation, payload_rows, planned_lot
from essdee_yrp.time_and_action.create import create_time_and_action
from essdee_yrp.time_and_action.test_rules import DEPENDENCIES, STEPS, set_window
from essdee_yrp.time_and_action.testing import (
	TimeAndActionTestCase,
	make_master,
	use_allocation_edit_user,
	use_company_holidays,
)

ALLOCATION = "SD YRP Finishing Allocation"


def starts(view):
	return [(str(row["start_date"]), row["is_start_auto"]) for row in view["rows"]]


class TestFinishingAllocationManualStart(TimeAndActionTestCase):
	"""A typed Start keeps its date; auto rows chain from the row above, down to the next typed Start."""

	def setUp(self):
		use_company_holidays([])
		use_allocation_edit_user()
		self.big, self.small, self.other = planned_lot(24000), planned_lot(1200), planned_lot(6000)

	def allocation(self, *extra):
		rows = [
			{"lot": self.big, "target": 12000},
			{"lot": self.small, "target": 12000},
			{"lot": self.other, "target": 6000},
			*extra,
		]
		return make_allocation(UNITS[0], "2026-12-01", rows)

	def save(self, name, change):
		"""Save the stored rows after `change(rows)`, as the /web tab sends them."""
		doc = frappe.get_doc(ALLOCATION, name)
		rows = payload_rows(doc)
		change(rows)
		return web.save_allocation(doc.name, str(doc.modified), rows=frappe.as_json(rows))

	def type_start(self, name, index, value):
		return self.save(
			name, lambda rows: rows[index].update(is_start_auto=0 if value else 1, start_date=value)
		)

	def test_typed_start_stays_when_rows_above_change_and_rows_below_chain_from_it(self):
		doc = self.allocation()
		view = self.type_start(doc.name, 1, "2026-12-10")
		self.assertEqual(starts(view), [("2026-12-01", True), ("2026-12-10", False), ("2026-12-10", True)])
		view = self.save(doc.name, lambda rows: rows[0].update(target=6000))
		self.assertEqual(starts(view), [("2026-12-01", True), ("2026-12-10", False), ("2026-12-10", True)])
		self.assertEqual(frappe.get_doc(ALLOCATION, doc.name).rows[1].is_start_auto, 0)

	def test_an_edit_moves_only_the_auto_rows_down_to_the_next_typed_start(self):
		doc = self.allocation({"lot": planned_lot(12000), "target": 12000})
		before = self.type_start(doc.name, 2, "2026-12-21")
		after = self.save(doc.name, lambda rows: rows[0].update(target=6000))
		self.assertEqual(str(before["rows"][1]["start_date"]), "2026-12-04")
		self.assertEqual(str(after["rows"][1]["start_date"]), "2026-12-06")
		self.assertEqual(starts(after)[2:], [("2026-12-21", False), ("2026-12-23", True)])
		self.assertEqual(starts(before)[2:], starts(after)[2:])

	def test_clearing_a_typed_start_rechains_the_row(self):
		doc = self.allocation()
		self.type_start(doc.name, 1, "2026-12-10")
		view = self.type_start(doc.name, 1, "")
		self.assertEqual(starts(view), [("2026-12-01", True), ("2026-12-04", True), ("2026-12-04", True)])
		self.assertEqual(frappe.get_doc(ALLOCATION, doc.name).rows[1].is_start_auto, 1)

	def test_reorder_carries_the_typed_start_with_the_row(self):
		doc = self.allocation()
		self.type_start(doc.name, 1, "2026-12-10")
		view = self.save(doc.name, lambda rows: rows.reverse())
		self.assertEqual([row["lot"] for row in view["rows"]], [self.other, self.small, self.big])
		self.assertEqual(starts(view)[1], ("2026-12-10", False))

	def test_moving_a_row_to_another_unit_drops_its_typed_start(self):
		doc = self.allocation()
		view = self.type_start(doc.name, 1, "2026-12-20")
		target = make_allocation(UNITS[1], "2026-12-10", [{"lot": planned_lot(6000), "target": 6000}])
		result = web.move_row(
			doc.name, view["rows"][1]["name"], target.name, 1, view["modified"], str(target.modified)
		)
		self.assertEqual(starts(result["target"])[1], ("2026-12-12", True))

	def test_split_balance_and_added_rows_start_auto_and_merge_keeps_the_first_rows_typed_start(self):
		lot = planned_lot(2018)
		doc = make_allocation(
			UNITS[0], "2026-12-01", [{"lot": self.small, "target": 1000}, {"lot": lot, "target": 1000}]
		)
		self.type_start(doc.name, 1, "2026-12-10")
		view = self.save(doc.name, lambda rows: rows[1].update(quantity=1000))
		self.assertEqual([row["planned_qty"] for row in view["rows"]], [1200, 1000, 1018])
		self.assertEqual(starts(view), [("2026-12-01", True), ("2026-12-10", False), ("2026-12-12", True)])
		merged = web.merge_back(doc.name, view["modified"], view["rows"][2]["name"])["allocation"]
		self.assertEqual(starts(merged), [("2026-12-01", True), ("2026-12-10", False)])
		added = web.add_lots(
			doc.name, merged["modified"], frappe.as_json([{"lot": self.other, "target": 6000}])
		)
		self.assertEqual(starts(added)[2], ("2026-12-13", True))

	def test_delete_rechains_the_rows_below_and_keeps_typed_starts(self):
		doc = self.allocation()
		view = self.type_start(doc.name, 2, "2026-12-20")
		view = web.delete_row(doc.name, view["modified"], view["rows"][0]["name"])
		self.assertEqual(starts(view), [("2026-12-01", True), ("2026-12-20", False)])

	def test_a_time_and_action_row_in_the_middle_takes_a_typed_start(self):
		set_window(3650, 3650)
		create_time_and_action("SD YRP Lot", self.small, make_master(STEPS, DEPENDENCIES).name, "2026-11-02")
		doc = self.allocation()
		view = self.type_start(doc.name, 1, "2026-12-15")
		self.assertTrue(view["rows"][1]["time_and_action"])
		self.assertEqual(starts(view), [("2026-12-01", True), ("2026-12-15", False), ("2026-12-15", True)])
		self.assertEqual(starts(web.get_allocation(doc.name)), starts(view))

	def test_a_dispatched_row_takes_a_typed_start_and_the_rows_below_chain_from_it(self):
		plan = frappe.get_all(
			"SD YRP Finishing Plan", filters={"fp_status": "Ready to Pack"}, fields=["name", "lot"], limit=1
		)[0]
		frappe.db.delete("SD YRP Finishing Allocation Row", {"lot": plan.lot})
		doc = make_allocation(
			UNITS[0], "2026-12-01", [{"lot": self.small, "target": 12000}, {"lot": plan.lot, "target": 1000}]
		)
		frappe.db.set_value("SD YRP Finishing Plan", plan.name, "fp_status", "Dispatched")
		view = self.type_start(doc.name, 1, "2026-12-10")
		dispatched = view["rows"][1]
		end = getdate("2026-12-10") + timedelta(days=int(dispatched["duration"]))
		self.assertTrue(dispatched["is_done"])
		self.assertEqual((starts(view)[1], getdate(dispatched["end_date"])), (("2026-12-10", False), end))
		view = web.add_lots(doc.name, view["modified"], frappe.as_json([{"lot": self.other, "target": 6000}]))
		self.assertEqual(starts(view)[1:], [("2026-12-10", False), (str(end + timedelta(days=1)), True)])
		self.assertEqual(frappe.get_doc(ALLOCATION, doc.name).rows[1].is_start_auto, 0)

	def test_only_the_allocation_edit_user_types_starts_and_drags_rows(self):
		doc = self.allocation()
		view = self.type_start(doc.name, 1, "2026-12-10")
		self.assertTrue(web.get_allocations()["can_edit_allocation"])
		for user in ("someone-else@example.com", None):
			use_allocation_edit_user(user)
			self.assertFalse(web.get_allocations()["can_edit_allocation"])
			self.assertRaises(frappe.PermissionError, self.type_start, doc.name, 2, "2026-12-15")
			self.assertRaises(frappe.PermissionError, self.type_start, doc.name, 1, "")
			self.assertRaises(
				frappe.PermissionError,
				web.save_allocation,
				doc.name,
				view["modified"],
				start_date="2026-12-07",
			)
			self.assertRaises(frappe.PermissionError, self.save, doc.name, lambda rows: rows.reverse())
			target = make_allocation(UNITS[1], "2026-12-10", [{"lot": planned_lot(6000), "target": 6000}])
			self.assertRaises(
				frappe.PermissionError,
				web.move_row,
				doc.name,
				view["rows"][0]["name"],
				target.name,
				0,
				view["modified"],
				str(target.modified),
			)
			target.delete()
		view = self.save(doc.name, lambda rows: rows[0].update(target=6000))
		self.assertEqual(starts(view)[1], ("2026-12-10", False))
		use_allocation_edit_user()
		view = self.save(doc.name, lambda rows: rows.reverse())
		self.assertEqual(starts(view)[1], ("2026-12-10", False))

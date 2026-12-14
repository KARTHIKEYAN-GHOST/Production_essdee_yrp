from unittest.mock import patch

import frappe
from frappe.utils import getdate

from essdee_yrp.cutting_allocation import allocation, web
from essdee_yrp.patches import renumber_open_cutting_queues
from essdee_yrp.time_and_action.create import create_time_and_action
from essdee_yrp.time_and_action.sheet import get_time_and_action_sheet
from essdee_yrp.time_and_action.test_rules import DEPENDENCIES, STEPS, set_window
from essdee_yrp.time_and_action.testing import (
	TimeAndActionTestCase,
	make_lot,
	make_master,
	use_allocation_edit_user,
	use_company_holidays,
)

TIME_AND_ACTION = "SD YRP Time and Action"
SETTINGS = "SD YRP T and A Settings"
COMPUTED = ("planned_cutting_start_date", "planned_cutting_end_date", "planned_cutting_dispatch_date")


class TestCuttingAllocation(TimeAndActionTestCase):
	def setUp(self):
		use_company_holidays([], "2025-01-01", "2028-12-31")
		use_allocation_edit_user()
		frappe.db.set_single_value(SETTINGS, "cutting_holiday_list", None)
		for field in ("machine_cutting_work_station", "manual_cutting_work_station"):
			frappe.db.set_single_value(SETTINGS, field, None)
		# Keep the site's own cutting queues out of the test's queues; rolled back after each test.
		frappe.db.sql("update `tabSD YRP Time and Action` set cutting_type = null")
		set_window(3650, 3650)
		self.master = make_master(STEPS, DEPENDENCIES)
		self.first, self.second, self.manual = (self.make_time_and_action() for _ in range(3))

	def make_time_and_action(self, qty=8000):
		name = create_time_and_action("SD YRP Lot", make_lot(), self.master.name, "2026-11-02")
		frappe.db.set_value(TIME_AND_ACTION, name, "qty", qty)
		return name

	def save(self, name, **values):
		return web.save_cutting_allocation(name, frappe.as_json(values))

	def stored(self, name):
		values = frappe.db.get_value(TIME_AND_ACTION, name, ["cutting_duration", *COMPUTED], as_dict=True)
		return (values.cutting_duration, *(str(values[field]) for field in COMPUTED))

	def allocate_two(self):
		self.save(
			self.first,
			cutting_type="Machine",
			cutting_priority=1,
			cutting_target=4000,
			fixed_cutting_start_date="2026-12-01",
		)
		return self.save(self.second, cutting_type="Machine", cutting_priority=2, cutting_target=4000)

	def test_saving_chains_the_next_priority_from_the_previous_end(self):
		self.allocate_two()
		self.assertEqual(self.stored(self.first), (2.0, "2026-12-01", "2026-12-03", "2026-12-04"))
		self.assertEqual(self.stored(self.second), (2.0, "2026-12-04", "2026-12-06", "2026-12-07"))

	def test_reply_carries_every_recomputed_row_of_the_cutting_type(self):
		rows = {row["name"]: row for row in self.allocate_two()["rows"]}
		self.assertEqual(set(rows), {self.first, self.second})
		self.assertEqual(str(rows[self.second]["planned_cutting_start_date"]), "2026-12-04")

	def test_lower_priority_number_goes_first_and_takes_over_the_queue_start(self):
		self.allocate_two()
		self.save(self.first, cutting_priority=3)
		self.assertEqual(self.stored(self.second)[1:3], ("2026-12-01", "2026-12-03"))
		self.assertEqual(self.stored(self.first)[1:3], ("2026-12-04", "2026-12-06"))
		self.assertEqual(self.fixed_starts(), {self.second: "2026-12-01", self.first: "None"})

	def test_only_the_first_row_keeps_a_typed_start_later_ones_chain(self):
		self.allocate_two()
		self.save(self.second, fixed_cutting_start_date="2026-12-20")
		self.assertEqual(self.stored(self.second)[1], "2026-12-04")
		self.assertEqual(self.fixed_starts(), {self.first: "2026-12-01", self.second: "None"})

	def test_new_priority_chains_after_the_last_one(self):
		self.allocate_two()
		third = self.make_time_and_action()
		self.save(third, cutting_type="Machine", cutting_priority=3, cutting_target=4000)
		self.assertEqual(self.stored(third)[1], "2026-12-07")

	def test_rows_say_which_one_holds_the_queue_start(self):
		rows = {row["name"]: row for row in self.allocate_two()["rows"]}
		self.assertEqual(
			(rows[self.first]["is_cutting_start"], rows[self.second]["is_cutting_start"]), (True, False)
		)
		sheet_rows = {
			row["name"]: row for row in get_time_and_action_sheet(masters=[self.master.name])["rows"]
		}
		self.assertEqual(sheet_rows[self.first]["is_cutting_start"], True)
		self.assertEqual(sheet_rows[self.manual]["is_cutting_start"], False)

	def test_saving_cutting_inputs_never_touches_action_rows(self):
		before = frappe.get_all(
			"SD YRP Time and Action Detail", filters={"parent": self.first}, fields=["*"], order_by="idx"
		)
		self.allocate_two()
		after = frappe.get_all(
			"SD YRP Time and Action Detail", filters={"parent": self.first}, fields=["*"], order_by="idx"
		)
		self.assertEqual(after, before)

	def fixed_starts(self):
		return {
			name: str(frappe.db.get_value(TIME_AND_ACTION, name, "fixed_cutting_start_date"))
			for name in (self.first, self.second)
		}

	def test_cutting_types_chain_separately(self):
		self.allocate_two()
		self.save(self.manual, cutting_type="Manual", cutting_priority=1, cutting_target=4000)
		self.assertEqual(self.stored(self.manual), (2.0, "None", "None", "None"))

	def test_duration_is_the_planned_qty_over_the_target(self):
		self.allocate_two()
		frappe.db.set_value(TIME_AND_ACTION, self.first, "qty", 12000)
		self.save(self.first, cutting_target=4000)
		self.assertEqual(self.stored(self.first), (3.0, "2026-12-01", "2026-12-04", "2026-12-05"))

	def test_allocation_qty_is_no_longer_an_input(self):
		self.assertRaises(frappe.ValidationError, self.save, self.first, cutting_allocation_qty=12000)

	def test_blank_numbers_save_as_zero_and_blank_priority_leaves_the_queue(self):
		self.allocate_two()
		self.save(self.first, cutting_priority="", cutting_target="")
		self.save(self.second, cutting_priority=None)
		self.assertEqual(
			frappe.db.get_value(
				TIME_AND_ACTION, self.first, ["cutting_priority", "cutting_target"], as_dict=True
			),
			{"cutting_priority": 0, "cutting_target": 0},
		)
		self.assertEqual(self.stored(self.second)[1:], ("None", "None", "None"))

	def test_moving_to_another_cutting_type_reschedules_the_one_it_left(self):
		self.allocate_two()
		self.save(self.first, cutting_type="Manual")
		self.assertEqual(self.stored(self.second)[1:], ("None", "None", "None"))

	def test_clearing_the_cutting_type_clears_the_dates(self):
		self.allocate_two()
		self.save(self.second, cutting_type=None)
		self.assertEqual(self.stored(self.second), (0, "None", "None", "None"))

	def test_autosave_keeps_the_modified_timestamp(self):
		before = frappe.db.get_value(TIME_AND_ACTION, self.first, "modified")
		self.allocate_two()
		self.assertEqual(frappe.db.get_value(TIME_AND_ACTION, self.first, "modified"), before)

	def test_only_allocation_inputs_are_saved(self):
		self.assertRaises(frappe.ValidationError, self.save, self.first, status="Completed")

	def test_target_cannot_be_negative(self):
		self.assertRaises(frappe.ValidationError, self.save, self.first, cutting_target=-1)

	def test_needs_write_permission(self):
		with patch.object(web.frappe, "has_permission", return_value=False):
			self.assertRaises(frappe.PermissionError, self.save, self.first, cutting_priority=1)

	def test_only_the_allocation_edit_user_edits_the_serial_no(self):
		self.save(self.first, cutting_type="Machine", cutting_priority=1)
		self.assertTrue(get_time_and_action_sheet()["can_edit_allocation"])
		for user in ("someone-else@example.com", None):
			use_allocation_edit_user(user)
			self.assertFalse(get_time_and_action_sheet()["can_edit_allocation"])
			self.assertRaises(frappe.PermissionError, self.save, self.first, cutting_priority=2)
			self.save(self.first, cutting_target=1000)
		self.assertEqual(frappe.db.get_value(TIME_AND_ACTION, self.first, "cutting_priority"), 1)

	def test_cutting_holiday_list_setting_is_used(self):
		frappe.db.set_single_value(SETTINGS, "cutting_holiday_list", use_company_holidays(["2026-12-02"]))
		use_company_holidays([], "2025-01-01", "2028-12-31")
		self.allocate_two()
		self.assertEqual(self.stored(self.first)[1:3], ("2026-12-01", "2026-12-04"))

	def test_desk_save_reschedules_too(self):
		self.allocate_two()
		doc = frappe.get_doc(TIME_AND_ACTION, self.first)
		doc.cutting_target = 8000
		doc.save()
		self.assertEqual(self.stored(self.second)[1], "2026-12-03")

	def test_sheet_rows_carry_the_cutting_allocation(self):
		self.allocate_two()
		rows = {row["name"]: row for row in get_time_and_action_sheet(masters=[self.master.name])["rows"]}
		row = rows[self.second]
		self.assertEqual(
			(row["cutting_type"], row["cutting_priority"], row["cutting_target"]), ("Machine", 2, 4000)
		)
		self.assertEqual(str(row["planned_cutting_end_date"]), "2026-12-06")
		self.assertNotIn("cutting_allocation_qty", row)

	def test_sheet_says_whether_the_user_can_edit_the_cutting_allocation(self):
		self.assertTrue(get_time_and_action_sheet(masters=[self.master.name])["can_edit_cutting"])
		with patch(
			"essdee_yrp.time_and_action.sheet.frappe.has_permission",
			side_effect=lambda doctype, ptype="read", *args, **kwargs: ptype != "write",
		):
			self.assertFalse(get_time_and_action_sheet(masters=[self.master.name])["can_edit_cutting"])

	def make_queue(self, count):
		names = [self.make_time_and_action() for _ in range(count)]
		for priority, name in enumerate(names, start=1):
			frappe.db.set_value(
				TIME_AND_ACTION, name, {"cutting_type": "Machine", "cutting_priority": priority}
			)
		return names

	def serials(self, cutting_type="Machine"):
		return frappe.get_all(
			TIME_AND_ACTION,
			filters={"cutting_type": cutting_type, "cutting_priority": [">", 0]},
			fields=["name", "cutting_priority"],
			order_by="cutting_priority asc",
			as_list=True,
		)

	def assert_serials(self, names, cutting_type="Machine"):
		self.assertEqual(
			list(self.serials(cutting_type)), [(name, float(index)) for index, name in enumerate(names, 1)]
		)

	def test_moving_up_renumbers_the_queue_one_to_n(self):
		rows = self.make_queue(10)
		reply = self.save(rows[6], cutting_priority=1.1)
		self.assert_serials([rows[0], rows[6], *rows[1:6], *rows[7:]])
		replied = {row["name"]: row["cutting_priority"] for row in reply["rows"]}
		self.assertEqual((replied[rows[6]], replied[rows[1]], replied[rows[9]]), (2, 3, 10))

	def test_moving_down_renumbers_the_queue_one_to_n(self):
		rows = self.make_queue(10)
		self.save(rows[1], cutting_priority=8.5)
		self.assert_serials([rows[0], *rows[2:8], rows[1], *rows[8:]])

	def test_a_whole_number_lands_at_that_serial_both_ways(self):
		rows = self.make_queue(5)
		self.save(rows[3], cutting_priority=2)
		self.assert_serials([rows[0], rows[3], rows[1], rows[2], rows[4]])
		self.save(rows[0], cutting_priority=4)
		self.assert_serials([rows[3], rows[1], rows[2], rows[0], rows[4]])

	def test_leaving_the_queue_closes_the_gap(self):
		rows = self.make_queue(4)
		self.save(rows[1], cutting_priority="")
		self.assert_serials([rows[0], rows[2], rows[3]])
		self.save(rows[1], cutting_priority=1)
		self.assert_serials([rows[1], rows[0], rows[2], rows[3]])

	def test_changing_the_cutting_type_renumbers_both_queues(self):
		rows = self.make_queue(3)
		self.save(self.manual, cutting_type="Manual", cutting_priority=1)
		self.save(rows[0], cutting_type="Manual")
		self.assert_serials([rows[1], rows[2]])
		self.assert_serials([rows[0], self.manual], "Manual")

	def close_last_action(self, name):
		frappe.db.sql(
			"""update `tabSD YRP Time and Action Detail` set actual_date='2026-11-20'
			where parent=%s and parentfield='details' order by idx desc limit 1""",
			name,
		)

	def assert_open_serials(self, names, closed, cutting_type="Machine"):
		self.assertEqual(
			[(name, priority) for name, priority in self.serials(cutting_type) if name not in closed],
			[(name, float(index)) for index, name in enumerate(names, 1)],
		)

	def test_closed_rows_keep_their_number_and_dates_and_open_rows_stay_one_to_n(self):
		rows = self.make_queue(6)
		frappe.db.set_value(TIME_AND_ACTION, rows[1], "status", "Completed")
		self.close_last_action(rows[3])
		before = {
			name: frappe.db.get_value(TIME_AND_ACTION, name, ["cutting_priority", *COMPUTED])
			for name in (rows[1], rows[3])
		}
		self.save(rows[5], cutting_priority=1.5)
		self.assert_open_serials([rows[0], rows[5], rows[2], rows[4]], {rows[1], rows[3]})
		self.assertEqual(
			{
				name: frappe.db.get_value(TIME_AND_ACTION, name, ["cutting_priority", *COMPUTED])
				for name in before
			},
			before,
		)

	def test_fully_dispatched_manual_rows_are_skipped_on_manual(self):
		rows = self.make_queue(3)
		for name in rows:
			frappe.db.set_value(TIME_AND_ACTION, name, "cutting_type", "Manual")
		lot = frappe.db.get_value(TIME_AND_ACTION, rows[0], "against_id")
		with patch.object(allocation.LotProgress, "dispatched_pieces", {lot: 8000}):
			self.save(rows[2], cutting_priority=2.5)
		self.assert_open_serials([rows[1], rows[2]], {rows[0]}, "Manual")
		self.assertEqual(frappe.db.get_value(TIME_AND_ACTION, rows[0], "cutting_priority"), 1)

	def test_fully_dispatched_machine_rows_are_skipped_on_machine(self):
		rows = self.make_queue(3)
		lot = frappe.db.get_value(TIME_AND_ACTION, rows[0], "against_id")
		with patch.object(allocation.LotProgress, "dispatched_pieces", {lot: 8000}):
			self.save(rows[2], cutting_priority=2.5)
		self.assert_open_serials([rows[1], rows[2]], {rows[0]})
		self.assertEqual(frappe.db.get_value(TIME_AND_ACTION, rows[0], "cutting_priority"), 1)

	def test_typed_zero_goes_first_and_blank_leaves_the_queue(self):
		rows = self.make_queue(4)
		self.save(rows[2], cutting_priority=0)
		self.assert_serials([rows[2], rows[0], rows[1], rows[3]])
		self.save(rows[1], cutting_priority=0.5)
		self.assert_serials([rows[1], rows[2], rows[0], rows[3]])
		self.save(rows[0], cutting_priority="")
		self.assert_serials([rows[1], rows[2], rows[3]])
		self.assertEqual(frappe.db.get_value(TIME_AND_ACTION, rows[0], "cutting_priority"), 0)

	def test_desk_typed_zero_goes_first(self):
		rows = self.make_queue(3)
		doc = frappe.get_doc(TIME_AND_ACTION, rows[2])
		doc.cutting_priority = 0
		doc.save()
		self.assert_serials([rows[2], rows[0], rows[1]])
		self.assertEqual(doc.cutting_priority, 1)

	def test_desk_save_renumbers_like_the_web_save(self):
		rows = self.make_queue(10)
		doc = frappe.get_doc(TIME_AND_ACTION, rows[6])
		doc.cutting_priority = 1.1
		doc.save()
		self.assert_serials([rows[0], rows[6], *rows[1:6], *rows[7:]])
		self.assertEqual(doc.cutting_priority, 2)
		doc = frappe.get_doc(TIME_AND_ACTION, rows[1])
		doc.cutting_priority = 8.5
		doc.save()
		self.assert_serials([rows[0], rows[6], *rows[2:6], rows[7], rows[1], rows[8], rows[9]])

	def allocate_three(self):
		self.allocate_two()
		third = self.make_time_and_action()
		self.save(third, cutting_type="Machine", cutting_priority=3, cutting_target=4000)
		return third

	def test_the_first_open_row_takes_the_start_from_a_closed_one_without_moving_dates(self):
		third = self.allocate_three()
		closed_dates = self.stored(self.first)
		self.close_last_action(self.first)
		self.save(third, cutting_target=4000)
		self.assertEqual(self.fixed_starts(), {self.first: "None", self.second: "2026-12-04"})
		self.assertEqual(self.stored(self.first), closed_dates)
		self.assertEqual(self.stored(self.second)[1:3], ("2026-12-04", "2026-12-06"))
		self.assertEqual(self.stored(third)[1], "2026-12-07")
		self.assertEqual(allocation.get_queue_starts(), {self.second})
		sheet_rows = {
			row["name"]: row for row in get_time_and_action_sheet(masters=[self.master.name])["rows"]
		}
		self.assertEqual(
			[sheet_rows[name]["is_cutting_start"] for name in (self.first, self.second, third)],
			[False, True, False],
		)

	def test_an_open_row_without_target_does_not_take_the_start(self):
		third = self.allocate_three()
		self.close_last_action(self.first)
		self.save(self.second, cutting_target=0)
		self.assertEqual(allocation.get_queue_starts(), {third})
		self.assertEqual(
			frappe.db.get_value(TIME_AND_ACTION, third, "fixed_cutting_start_date"), getdate("2026-12-04")
		)
		self.assertEqual(self.stored(third)[1:3], ("2026-12-04", "2026-12-06"))
		self.assertEqual(self.stored(self.second), (0.0, "None", "None", "None"))

	def test_a_closed_row_inside_the_queue_still_pushes_the_next_one(self):
		third = self.allocate_three()
		frappe.db.set_value(TIME_AND_ACTION, self.second, "cutting_duration", 99)
		self.close_last_action(self.second)
		self.save(third, cutting_target=4000)
		self.assertEqual(self.stored(third)[1], "2026-12-07")
		self.assertEqual(self.stored(self.second)[0], 99)
		self.assertEqual(allocation.get_queue_starts(), {self.first})

	def test_renumber_patch_makes_open_queues_one_to_n_and_is_idempotent(self):
		rows = self.make_queue(4)
		for name, priority in zip(rows, (4, 9, 12, 13), strict=True):
			frappe.db.set_value(TIME_AND_ACTION, name, "cutting_priority", priority)
		self.close_last_action(rows[0])
		renumber_open_cutting_queues.execute()
		self.assert_open_serials(rows[1:], {rows[0]})
		self.assertEqual(frappe.db.get_value(TIME_AND_ACTION, rows[0], "cutting_priority"), 4)
		renumber_open_cutting_queues.execute()
		self.assert_open_serials(rows[1:], {rows[0]})

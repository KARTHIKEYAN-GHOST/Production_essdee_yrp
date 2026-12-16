from unittest.mock import patch

import frappe
from frappe.utils import getdate

from essdee_yrp.finishing.box_sticker import get_missing_box_sticker_prices
from essdee_yrp.finishing_allocation import web
from essdee_yrp.finishing_allocation.sources import (
	DONE_STATUSES,
	MRP_NO_PPO,
	get_mrp_work_orders,
	is_done_status,
)
from essdee_yrp.time_and_action.create import create_time_and_action
from essdee_yrp.time_and_action.sheet import get_lot_stages
from essdee_yrp.time_and_action.test_rules import DEPENDENCIES, STEPS, set_window
from essdee_yrp.time_and_action.testing import (
	TimeAndActionTestCase,
	add_cut_rows,
	add_cutting_plan,
	make_lot,
	make_master,
	use_allocation_edit_user,
	use_company_holidays,
)

UNITS = ("FA-TEST-UNIT-A", "FA-TEST-UNIT-B")


def make_unit(name):
	if not frappe.db.exists("Supplier", name):
		doc = frappe.get_doc({"doctype": "Supplier", "supplier_name": name, "is_company_location": 1})
		doc.flags.ignore_mandatory = True
		doc.insert(set_name=name)
	return name


def planned_lot(quantity):
	lot = make_lot()
	frappe.db.set_value("SD YRP Lot", lot, "total_planned_qty", quantity)
	return lot


def make_allocation(unit, start_date, rows):
	doc = frappe.get_doc(
		{
			"doctype": "SD YRP Finishing Allocation",
			"unit": make_unit(unit),
			"start_date": start_date,
			"rows": rows,
		}
	)
	return doc.insert()


def make_work_order(lot, quantities):
	"""A bare YRP Work Order of `lot` with one calculated item per quantity, written without validation."""
	variants = frappe.get_all("Item Variant Attribute", pluck="parent", distinct=True, limit=len(quantities))
	name = f"WO-FA-TEST-{frappe.generate_hash(length=6)}"
	item = frappe.db.get_value("SD YRP Lot", lot, "item")
	frappe.get_doc({"doctype": "YRP Work Order", "name": name, "lot": lot, "item": item}).db_insert()
	for index, (variant, quantity) in enumerate(zip(variants, quantities, strict=True), start=1):
		frappe.get_doc(
			{
				"doctype": "YRP Work Order Calculated Item",
				"parent": name,
				"parenttype": "YRP Work Order",
				"parentfield": "work_order_calculated_items",
				"idx": index,
				"item_variant": variant,
				"quantity": quantity,
			}
		).db_insert()
	return name


def row_dates(doc):
	return [(str(row.start_date), str(row.end_date)) for row in doc.rows]


def payload_rows(doc):
	return [row.as_dict() for row in doc.rows]


class TestFinishingAllocation(TimeAndActionTestCase):
	def setUp(self):
		use_company_holidays([])
		use_allocation_edit_user()
		self.big, self.small, self.other = planned_lot(24000), planned_lot(1200), planned_lot(6000)

	def allocation(self):
		return make_allocation(
			UNITS[0], "2026-12-01", [{"lot": self.big, "target": 12000}, {"lot": self.small, "target": 12000}]
		)

	def test_save_computes_every_date_from_the_first_start_date(self):
		doc = self.allocation()
		self.assertEqual(doc.rows[0].planned_qty, 24000)
		self.assertEqual(doc.rows[0].duration, 2)
		self.assertEqual(
			row_dates(doc),
			[("2026-12-01", "2026-12-03"), ("2026-12-04", "2026-12-04")],
		)

	def test_target_change_moves_downstream_rows(self):
		doc = self.allocation()
		rows = payload_rows(doc)
		rows[0]["target"] = 6000
		result = web.save_allocation(doc.name, str(doc.modified), rows=frappe.as_json(rows))
		self.assertEqual(
			[row["start_date"] for row in result["rows"]], [getdate("2026-12-01"), getdate("2026-12-06")]
		)

	def test_first_start_date_shifts_every_row(self):
		doc = self.allocation()
		result = web.save_allocation(
			doc.name, str(doc.modified), start_date="2026-12-07", rows=frappe.as_json(payload_rows(doc))
		)
		self.assertEqual([str(row["start_date"]) for row in result["rows"]], ["2026-12-07", "2026-12-10"])

	def test_reorder_recomputes(self):
		doc = self.allocation()
		result = web.save_allocation(
			doc.name, str(doc.modified), rows=frappe.as_json(list(reversed(payload_rows(doc))))
		)
		self.assertEqual([row["lot"] for row in result["rows"]], [self.small, self.big])
		self.assertEqual([str(row["end_date"]) for row in result["rows"]], ["2026-12-01", "2026-12-03"])

	def test_stale_save_is_refused(self):
		doc = self.allocation()
		with self.assertRaises(frappe.TimestampMismatchError):
			web.save_allocation(doc.name, "2020-01-01 00:00:00", rows=frappe.as_json(payload_rows(doc)))

	def test_move_row_between_units_recomputes_both(self):
		source = self.allocation()
		target = make_allocation(UNITS[1], "2026-12-10", [{"lot": self.other, "target": 6000}])
		result = web.move_row(
			source.name, source.rows[0].name, target.name, 0, str(source.modified), str(target.modified)
		)
		source_rows, target_rows = result["source"]["rows"], result["target"]["rows"]
		self.assertEqual([row["lot"] for row in source_rows], [self.small])
		self.assertEqual(str(source_rows[0]["start_date"]), "2026-12-01")
		self.assertEqual([row["lot"] for row in target_rows], [self.big, self.other])
		self.assertEqual(str(target_rows[1]["start_date"]), "2026-12-13")

	def test_done_status_starts_at_partially_dispatched(self):
		self.assertTrue(is_done_status("Partially Dispatched"))
		self.assertTrue(is_done_status("OCR Completed"))
		self.assertFalse(is_done_status("Ready to Pack"))
		self.assertFalse(is_done_status(None))
		self.assertIn("P&L Submitted", DONE_STATUSES)

	def test_split_rows_need_a_quantity(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Split Quantity"):
			make_allocation(
				UNITS[0],
				"2026-12-01",
				[{"lot": self.big, "target": 12000}, {"lot": self.big, "target": 12000}],
			)

	def test_split_rows_take_their_quantity_and_the_rest(self):
		doc = make_allocation(
			UNITS[0],
			"2026-12-01",
			[{"lot": self.big, "target": 12000}, {"lot": self.big, "quantity": 6000, "target": 12000}],
		)
		self.assertEqual([row.planned_qty for row in doc.rows], [18000, 6000])

	def test_split_over_planned_warns(self):
		doc = make_allocation(
			UNITS[0],
			"2026-12-01",
			[
				{"lot": self.small, "quantity": 1000, "target": 12000},
				{"lot": self.small, "quantity": 1000, "target": 12000},
			],
		)
		result = web.get_allocation(doc.name)
		self.assertTrue(all(row["split_excess"] for row in result["rows"]))

	def test_add_lots_appends_at_the_bottom(self):
		doc = self.allocation()
		result = web.add_lots(
			doc.name, str(doc.modified), frappe.as_json([{"lot": self.other, "target": 6000}])
		)
		self.assertEqual(result["rows"][-1]["lot"], self.other)
		self.assertEqual(str(result["rows"][-1]["start_date"]), "2026-12-04")

	def test_done_row_keeps_its_dates_and_frees_the_unit(self):
		plan = frappe.get_all(
			"SD YRP Finishing Plan", filters={"fp_status": "Ready to Pack"}, fields=["name", "lot"], limit=1
		)[0]
		frappe.db.delete("SD YRP Finishing Allocation Row", {"lot": plan.lot})
		frappe.db.set_value("SD YRP Time and Action", {"against_id": plan.lot}, "status", "Completed")
		doc = make_allocation(
			UNITS[0],
			"2026-12-01",
			[{"lot": plan.lot, "target": 1000000}, {"lot": self.small, "target": 12000}],
		)
		kept = row_dates(doc)[0]
		frappe.db.set_value("SD YRP Finishing Plan", plan.name, "fp_status", "Partially Dispatched")
		result = web.save_allocation(
			doc.name, str(doc.modified), start_date="2026-12-07", rows=frappe.as_json(payload_rows(doc))
		)
		self.assertTrue(result["rows"][0]["is_done"])
		self.assertEqual(result["rows"][0]["status"], get_lot_stages([plan.lot]).get(plan.lot, "No T&A"))
		self.assertEqual(
			tuple(str(result["rows"][0][field]) for field in ("start_date", "end_date")),
			kept,
		)
		self.assertEqual(str(result["rows"][1]["start_date"]), "2026-12-07")

	def test_unit_holiday_list_overrides_the_company_list(self):
		holidays = use_company_holidays(["2026-12-02"])
		use_company_holidays([])
		doc = self.allocation()
		doc.holiday_list = holidays
		doc.save()
		self.assertEqual(row_dates(doc)[0], ("2026-12-01", "2026-12-04"))

	def test_lot_without_planned_qty_falls_back_to_order_qty(self):
		lot = planned_lot(0)
		frappe.db.set_value("SD YRP Lot", lot, "total_order_quantity", 5000)
		doc = make_allocation(UNITS[0], "2026-12-01", [{"lot": lot, "target": 10000}])
		self.assertEqual(doc.rows[0].planned_qty, 5000)
		self.assertEqual(doc.rows[0].duration, 0.5)

	def test_new_unit_needs_no_start_date_and_rows_stay_blank_until_it_is_typed(self):
		created = web.create_allocation(make_unit(UNITS[1]))
		self.assertIsNone(created["start_date"])
		result = web.add_lots(
			created["name"],
			created["modified"],
			frappe.as_json([{"lot": self.big, "target": 12000}, {"lot": self.small, "target": 12000}]),
		)
		self.assertEqual([row["start_date"] for row in result["rows"]], [None, None])
		self.assertEqual([row["is_completed"] for row in result["rows"]], [False, False])
		result = web.save_allocation(created["name"], result["modified"], start_date="2026-12-01")
		self.assertEqual([str(row["start_date"]) for row in result["rows"]], ["2026-12-01", "2026-12-04"])

	def split(self, doc, quantity, index=0):
		rows = payload_rows(doc)
		rows[index]["quantity"] = quantity
		result = web.save_allocation(doc.name, str(doc.modified), rows=frappe.as_json(rows))
		return result, frappe.get_doc("SD YRP Finishing Allocation", doc.name)

	def test_split_keeps_the_typed_qty_on_the_row_and_adds_the_balance_row_after_it(self):
		lot = planned_lot(1752)
		doc = make_allocation(
			UNITS[0],
			"2026-12-01",
			[
				{"lot": lot, "target": 500, "accessory_details": "TBC", "remarks": "Rush"},
				{"lot": self.small, "target": 1000},
			],
		)
		original = doc.rows[0].name
		result, doc = self.split(doc, 500)
		self.assertEqual(
			[(row["lot"], row["quantity"], row["planned_qty"]) for row in result["rows"]],
			[(lot, 500, 500), (lot, None, 1252), (self.small, None, 1200)],
		)
		self.assertEqual(result["rows"][0]["name"], original)
		self.assertEqual([row["is_balance"] for row in result["rows"]], [False, True, False])
		self.assertEqual(
			[(row["accessory_details"], row["remarks"], row["target"]) for row in result["rows"][:2]],
			[("TBC", "Rush", 500), ("TBC", "Rush", 500)],
		)
		self.assertEqual(frappe.db.get_value("SD YRP Lot", lot, "total_planned_qty"), 1752)
		self.assertAlmostEqual(result["rows"][0]["duration"], 500 / 500)
		self.assertAlmostEqual(result["rows"][1]["duration"], 1252 / 500)
		self.assertEqual(
			[(str(row["start_date"]), str(row["end_date"])) for row in result["rows"][:2]],
			[("2026-12-01", "2026-12-02"), ("2026-12-03", "2026-12-05")],
		)

	def test_second_split_on_balance_row_keeps_typed_qty_and_adds_new_balance_after_it(self):
		lot = planned_lot(1752)
		doc = make_allocation(UNITS[0], "2026-12-01", [{"lot": lot, "target": 500}])
		first_name = doc.rows[0].name
		result, doc = self.split(doc, 500, index=0)
		second_name = doc.rows[1].name
		result, doc = self.split(doc, 200, index=1)
		self.assertEqual(
			[(row["quantity"], row["planned_qty"], row["is_balance"]) for row in result["rows"]],
			[(500, 500, False), (200, 200, False), (None, 1052, True)],
		)
		self.assertEqual([row["name"] for row in result["rows"][:2]], [first_name, second_name])
		self.assertAlmostEqual(result["rows"][0]["duration"], 500 / 500)
		self.assertAlmostEqual(result["rows"][1]["duration"], 200 / 500)
		self.assertAlmostEqual(result["rows"][2]["duration"], 1052 / 500)
		self.assertTrue(all(row["start_date"] and row["end_date"] for row in result["rows"]))
		self.assertEqual(
			[(str(row["start_date"]), str(row["end_date"])) for row in result["rows"]],
			[("2026-12-01", "2026-12-02"), ("2026-12-03", "2026-12-03"), ("2026-12-03", "2026-12-05")],
		)

	def test_split_keeps_at_most_one_balance_row_across_units(self):
		lot = planned_lot(1752)
		unit_a = make_allocation(UNITS[0], "2026-12-01", [{"lot": lot, "target": 500}])
		unit_b = make_allocation(UNITS[1], "2026-12-10", [{"lot": self.other, "target": 6000}])
		_res, unit_a = self.split(unit_a, 500, index=0)
		moved = web.move_row(
			unit_a.name, unit_a.rows[1].name, unit_b.name, 1, str(unit_a.modified), str(unit_b.modified)
		)
		unit_a = frappe.get_doc("SD YRP Finishing Allocation", unit_a.name)
		res_a, unit_a = self.split(unit_a, 400, index=0)
		self.assertEqual([(row["quantity"], row["planned_qty"]) for row in res_a["rows"]], [(400, 400)])
		unit_b = frappe.get_doc("SD YRP Finishing Allocation", unit_b.name)
		res_b, unit_b = self.split(unit_b, 200, index=1)
		self.assertEqual(
			[(row["lot"], row["quantity"], row["planned_qty"], row["is_balance"]) for row in res_b["rows"]],
			[(self.other, None, 6000, False), (lot, 200, 200, False), (lot, None, 1152, True)],
		)
		self.assertTrue(res_b["rows"][2]["start_date"])

	def test_splitting_partially_dispatched_lot_schedules_the_new_balance_row(self):
		plan = frappe.get_all(
			"SD YRP Finishing Plan", filters={"fp_status": "Ready to Pack"}, fields=["name", "lot"], limit=1
		)[0]
		frappe.db.delete("SD YRP Finishing Allocation Row", {"lot": plan.lot})
		doc = make_allocation(UNITS[0], "2026-12-01", [{"lot": plan.lot, "target": 500}])
		lot_qty = doc.rows[0].planned_qty
		self.assertGreater(lot_qty, 100)
		frappe.db.set_value("SD YRP Finishing Plan", plan.name, "fp_status", "Partially Dispatched")
		result, _doc = self.split(doc, 100, index=0)
		self.assertEqual([row["planned_qty"] for row in result["rows"]], [100, lot_qty - 100])
		self.assertTrue(result["rows"][1]["start_date"])
		self.assertTrue(result["rows"][1]["end_date"])

	def test_editing_a_split_adjusts_the_balance_row_and_drops_it_at_zero(self):
		lot = planned_lot(2018)
		doc = make_allocation(UNITS[0], "2026-12-01", [{"lot": lot, "target": 1000}])
		result, doc = self.split(doc, 1000)
		balance = result["rows"][1]["name"]
		result, doc = self.split(doc, 1500, index=0)
		self.assertEqual(
			[(row["name"] == balance, row["planned_qty"]) for row in result["rows"]],
			[(False, 1500), (True, 518)],
		)
		result, doc = self.split(doc, 2018, index=0)
		self.assertEqual(
			[(row["quantity"], row["planned_qty"], row["is_balance"]) for row in result["rows"]],
			[(None, 2018, False)],
		)

	def test_typing_the_full_qty_on_an_unsplit_row_keeps_one_row(self):
		lot = planned_lot(2018)
		doc = make_allocation(UNITS[0], "2026-12-01", [{"lot": lot, "target": 1000}])
		result, _doc = self.split(doc, 2018)
		self.assertEqual([(row["quantity"], row["planned_qty"]) for row in result["rows"]], [(None, 2018)])

	def split_2018(self):
		lot = planned_lot(2018)
		doc = make_allocation(
			UNITS[0], "2026-12-01", [{"lot": self.small, "target": 1000}, {"lot": lot, "target": 1000}]
		)
		result, doc = self.split(doc, 1000, index=1)
		self.assertEqual([row["planned_qty"] for row in result["rows"]], [1200, 1000, 1018])
		return lot, doc

	def assert_merged(self, rows, lot):
		self.assertEqual(
			[(row["lot"], row["quantity"], row["planned_qty"], row["is_balance"]) for row in rows],
			[(self.small, None, 1200, False), (lot, None, 2018, False)],
		)
		self.assertEqual([str(row["start_date"]) for row in rows], ["2026-12-01", "2026-12-03"])
		self.assertEqual(str(rows[1]["end_date"]), "2026-12-05")

	def test_merge_back_makes_one_full_lot_row(self):
		lot, doc = self.split_2018()
		result = web.merge_back(doc.name, str(doc.modified), doc.rows[2].name)
		self.assert_merged(result["allocation"]["rows"], lot)
		self.assertEqual(result["allocation"]["rows"][1]["name"], doc.rows[1].name)
		self.assertEqual(result["others"], [])

	def test_clearing_the_split_qty_merges_back(self):
		lot, doc = self.split_2018()
		rows = payload_rows(doc)
		rows[1]["quantity"] = None
		result = web.merge_back(doc.name, str(doc.modified), rows[1]["name"], rows=frappe.as_json(rows))
		self.assert_merged(result["allocation"]["rows"], lot)

	def test_merge_back_gathers_split_rows_from_other_units(self):
		lot, doc = self.split_2018()
		target = make_allocation(UNITS[1], "2026-12-10", [{"lot": self.other, "target": 6000}])
		moved = web.move_row(
			doc.name, doc.rows[2].name, target.name, 1, str(doc.modified), str(target.modified)
		)
		self.assertEqual([row["lot"] for row in moved["target"]["rows"]], [self.other, lot])
		result = web.merge_back(
			doc.name,
			moved["source"]["modified"],
			doc.rows[1].name,
			others=frappe.as_json({target.name: moved["target"]["modified"]}),
		)
		self.assert_merged(result["allocation"]["rows"], lot)
		self.assertEqual([row["lot"] for row in result["others"][0]["rows"]], [self.other])

	def test_merge_back_refuses_a_stale_other_unit(self):
		_lot, doc = self.split_2018()
		target = make_allocation(UNITS[1], "2026-12-10", [{"lot": self.other, "target": 6000}])
		moved = web.move_row(
			doc.name, doc.rows[2].name, target.name, 1, str(doc.modified), str(target.modified)
		)
		with self.assertRaises(frappe.TimestampMismatchError):
			web.merge_back(doc.name, moved["source"]["modified"], doc.rows[1].name)

	def test_untouched_split_lots_get_no_balance_row(self):
		lot = planned_lot(2018)
		doc = make_allocation(
			UNITS[0],
			"2026-12-01",
			[{"lot": lot, "quantity": 500, "target": 1000}, {"lot": lot, "quantity": 500, "target": 1000}],
		)
		self.assertEqual(len(doc.rows), 3)
		rows = payload_rows(doc)[:2]
		result = web.save_allocation(doc.name, str(doc.modified), rows=frappe.as_json(rows))
		self.assertEqual([row["planned_qty"] for row in result["rows"]], [500, 500])

	def test_quantity_is_the_cutting_qty_once_every_cutting_plan_is_completed(self):
		lot = planned_lot(2018)
		add_cut_rows(lot, 1200, 790)
		plan = add_cutting_plan(lot, "Partially Completed")
		doc = make_allocation(UNITS[0], "2026-12-01", [{"lot": lot, "target": 1000}])
		self.assertEqual(doc.rows[0].planned_qty, 2018)
		frappe.db.set_value("SD YRP Cutting Plan", plan, "cp_status", "Completed")
		doc.save()
		self.assertEqual((doc.rows[0].planned_qty, doc.rows[0].duration), (1990, 1.99))

	def test_status_is_the_time_and_action_sheet_status(self):
		set_window(3650, 3650)
		master = make_master(STEPS, DEPENDENCIES)
		create_time_and_action("SD YRP Lot", self.big, master.name, "2026-11-02")
		doc = self.allocation()
		statuses = [row["status"] for row in web.get_allocation(doc.name)["rows"]]
		self.assertEqual(statuses, [f"Waiting for {STEPS[0][0]}", "No T&A"])

	def test_save_skips_the_mrp_status_and_the_view_still_shows_it(self):
		doc = self.allocation()
		target = "essdee_yrp.finishing_allocation.sources.get_mrp_status"
		with patch(target, return_value=MRP_NO_PPO) as get_mrp_status:
			doc.rows[0].target = 6000
			doc.save()
			self.assertFalse(get_mrp_status.called)
			view = web.get_allocation(doc.name)
		self.assertEqual(get_mrp_status.call_count, 2)
		self.assertEqual([row["mrp_status"] for row in view["rows"]], [MRP_NO_PPO, MRP_NO_PPO])

	def test_batched_work_order_matches_the_full_document(self):
		name = make_work_order(self.big, [120, 80])
		light = get_mrp_work_orders([name, None])[name]
		full = frappe.get_doc("YRP Work Order", name)
		self.assertEqual((light.lot, light.item), (full.lot, full.item))
		self.assertEqual(
			[(row.item_variant, row.quantity) for row in light.work_order_calculated_items],
			[(row.item_variant, row.quantity) for row in full.work_order_calculated_items],
		)
		self.assertEqual(get_missing_box_sticker_prices(light), get_missing_box_sticker_prices(name))

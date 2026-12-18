"""Unit & integration tests for the Sewing IE & Production Cadre suite."""

from __future__ import annotations

import datetime
import json

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from essdee_yrp.essdee_yrp.doctype.sd_yrp_hourly_operator_entry.sd_yrp_hourly_operator_entry import (
	parse_hourly_map,
)
from essdee_yrp.ie.api import _format_hhmm
from essdee_yrp.ie.cadre_engine import (
	build_cadre_dataset,
	compute_employee_line_shares,
	get_cadre_cost_settings,
	split_line_across_styles,
)
from essdee_yrp.ie.hr_client import sanitize_hr_employee_for_ui
from essdee_yrp.web_search import CAPABILITY_SOURCES


class TestIeCadreEngine(FrappeTestCase):
	def test_past_midnight_shift_with_midday_transfer_conserves_100_percent(self):
		# 08:30 to next-day 00:30 = 16 hours = 2.0 shifts, rate 510 => wages 1020
		# Transfer to Line 2 at 16:30 (8h in Line 1, 8h in Line 2)
		att = {
			"status": "Present",
			"sd_no_of_shifts": 2.0,
			"sd_shift_rate": 510.0,
			"in_time": "2026-12-15 08:30:00",
			"out_time": "2026-12-16 00:30:00",
		}
		segs = [
			{"work_station": "Sewing Line 1", "from_time": None, "designation": "OPERATOR"},
			{"work_station": "Sewing Line 2", "from_time": "16:30:00", "designation": "OPERATOR"},
		]
		res = compute_employee_line_shares("2026-12-15", segs, att, standard_shift_hours=8.0)
		self.assertEqual(res["bucket"], "rated")
		self.assertEqual(len(res["shares"]), 2)
		self.assertAlmostEqual(sum(s["mandays"] for s in res["shares"]), 2.0, places=6)
		self.assertAlmostEqual(sum(s["avail_mins"] for s in res["shares"]), 960.0, places=6)
		self.assertAlmostEqual(sum(s["wages"] for s in res["shares"]), 1020.0, places=6)
		by_ws = {s["work_station"]: s for s in res["shares"]}
		self.assertAlmostEqual(by_ws["Sewing Line 1"]["mandays"], 1.0, places=4)
		self.assertAlmostEqual(by_ws["Sewing Line 2"]["mandays"], 1.0, places=4)

	def test_manual_hr_attendance_with_null_punches(self):
		att = {
			"status": "Present",
			"sd_no_of_shifts": 1.0,
			"sd_shift_rate": 460.0,
			"in_time": None,
			"out_time": None,
		}
		segs = [{"work_station": "Sewing Line 1", "from_time": None, "designation": "OPERATOR"}]
		res = compute_employee_line_shares("2026-12-16", segs, att, standard_shift_hours=8.0)
		self.assertEqual(res["bucket"], "rated")
		self.assertAlmostEqual(res["total_mandays"], 1.0, places=6)
		self.assertAlmostEqual(res["total_avail_mins"], 480.0, places=6)
		self.assertAlmostEqual(res["total_wages"], 460.0, places=6)

		# Also works cleanly when manual NULL-punch employee had a mid-day transfer at 12:30 (4h / 4h)
		segs2 = [
			{"work_station": "Sewing Line 1", "from_time": None},
			{"work_station": "Sewing Line 2", "from_time": "12:30:00"},
		]
		res2 = compute_employee_line_shares("2026-12-16", segs2, att, standard_shift_hours=8.0)
		self.assertAlmostEqual(sum(s["mandays"] for s in res2["shares"]), 1.0, places=6)
		self.assertAlmostEqual(sum(s["wages"] for s in res2["shares"]), 460.0, places=6)
		self.assertAlmostEqual(res2["shares"][0]["proportion"], 0.5, places=4)

	def test_absent_and_zero_rate_splits(self):
		segs = [{"work_station": "Sewing Line 1", "from_time": None}]
		# Absent -> routed to absent bucket, zero mandays/wages
		res_abs = compute_employee_line_shares("2026-12-16", segs, {"status": "Absent", "sd_no_of_shifts": 0})
		self.assertEqual(res_abs["bucket"], "absent")
		self.assertEqual(res_abs["total_wages"], 0.0)
		self.assertEqual(res_abs["total_mandays"], 0.0)

		# Zero shift rate -> routed to zero_rate bucket, mandays tracked, wages = 0 (no fake fallback)
		res_zero = compute_employee_line_shares(
			"2026-12-16",
			segs,
			{"status": "Present", "sd_no_of_shifts": 1.25, "sd_shift_rate": 0.0},
			employee_meta={"sd_shift_rate": 0.0},
		)
		self.assertEqual(res_zero["bucket"], "zero_rate")
		self.assertAlmostEqual(res_zero["total_mandays"], 1.25, places=6)
		self.assertEqual(res_zero["total_wages"], 0.0)

	def test_multi_style_line_split_conserves_100_percent(self):
		line_totals = {
			"rated_mandays": 10.0,
			"zero_rate_mandays": 1.0,
			"avail_mins": 5280.0,
			"wages": 5000.0,
			"overhead": 1081.77,
			"npt_mins": 120.0,
		}
		styles = [
			{"item": "Style A", "output": 400, "sam": 3.0},  # earned = 1200 (25%)
			{"item": "Style B", "output": 600, "sam": 6.0},  # earned = 3600 (75%)
		]
		out = split_line_across_styles(line_totals, styles)
		self.assertAlmostEqual(out[0]["wages"], 1250.0, places=4)
		self.assertAlmostEqual(out[1]["wages"], 3750.0, places=4)
		self.assertAlmostEqual(sum(x["rated_mandays"] for x in out), 10.0, places=6)
		self.assertAlmostEqual(sum(x["wages"] for x in out), 5000.0, places=6)
		self.assertAlmostEqual(sum(x["npt_mins"] for x in out), 120.0, places=6)

	def test_ob_npt_hourly_15h_and_checker_controllers(self):
		item = frappe.db.get_value("YRP Item Production Detail", {"stiching_process": "Stitching"}, "item")
		if not item:
			self.skipTest("No stitching item available")
		ws = frappe.db.get_value("YRP Work Station", {"process_name": "Stitching"}, "name")
		sup = frappe.db.get_value("YRP Work Station", ws, "warehouse") or "TPL Sewing Unit 1"

		# 1. OB Sheet auto-calc
		ob = frappe.get_doc(
			{
				"doctype": "SD YRP Operation Bulletin",
				"style_name": "TEST OB 15H",
				"item": item,
				"is_active": 0,
				"working_minutes_per_shift": 480,
				"plan_efficiency_percent": 65,
				"target_cpm": 1.9,
				"operations": [
					{
						"operation_name": "Shoulder Join",
						"operation_type": "Machine",
						"machine_type": "4T OL",
						"cycle_time_seconds": 30,
						"operators_required": 1,
					},
					{
						"operation_name": "Bottom Hem",
						"operation_type": "Machine",
						"machine_type": "FLAT LOCK",
						"cycle_time_seconds": 60,
						"operators_required": 1,
						"is_last_operation": 1,
					},
				],
			}
		)
		ob.compute_metrics()
		self.assertAlmostEqual(ob.total_sam, 1.5, places=4)
		# Excel OB Budget formula: Planned SAM (1.5 / 0.65 = 2.3077) * Target CPM (1.9) = 4.38
		self.assertAlmostEqual(ob.total_budget_cost, 4.38, places=2)
		self.assertGreater(ob.planned_target_per_shift, 0)

		# 2. NPT Log auto-calc (including past-midnight wrap)
		npt = frappe.get_doc(
			{
				"doctype": "SD YRP Sewing NPT Log",
				"npt_date": "2026-12-16",
				"supplier": sup,
				"work_station": ws,
				"issue": "MACHINE BREAK DOWN",
				"operators_affected": 3,
				"breakdown_time": "10:00:00",
				"attend_time": "10:05:00",
				"solved_time": "10:25:00",
				"sam": 5.0,
				"plan_eff_percent": 65,
				"budget_cost": 10.0,
			}
		)
		npt._compute_losses()
		self.assertAlmostEqual(npt.duration_minutes, 25.0, places=2)
		self.assertAlmostEqual(npt.lost_minutes, 75.0, places=2)
		self.assertAlmostEqual(npt.response_minutes, 5.0, places=2)
		self.assertAlmostEqual(npt.repair_minutes, 20.0, places=2)
		self.assertAlmostEqual(npt.lost_pieces, 9.75, places=2)
		self.assertAlmostEqual(npt.lost_value, 97.5, places=2)

		# 3. IE Hourly 15-hour day support (no 8h or 10h cap!)
		hourly_15 = {str(h): 40 for h in range(1, 16)}  # 15 hours * 40 pcs = 600 pcs
		hdoc = frappe.get_doc(
			{
				"doctype": "SD YRP Hourly Operator Entry",
				"entry_date": "2026-12-15",
				"supplier": sup,
				"work_station": ws,
				"item": item,
				"entries": [
					{
						"employee": "HR-EMP-TEST",
						"employee_name": "Test Op",
						"operation_name": "Bottom Hem",
						"sam": 1.0,
						"is_last_operation": 1,
						"hourly_json": json.dumps(hourly_15),
					}
				],
			}
		)
		hdoc.compute_metrics()
		self.assertEqual(hdoc.max_hours, 15)
		self.assertAlmostEqual(hdoc.entries[0].hours_worked, 15.0, places=2)
		self.assertAlmostEqual(hdoc.total_line_output, 600.0, places=1)
		self.assertAlmostEqual(hdoc.entries[0].available_minutes, 900.0, places=1)
		self.assertAlmostEqual(hdoc.entries[0].earned_minutes, 600.0, places=1)
		self.assertAlmostEqual(hdoc.entries[0].efficiency_percent, 66.67, places=1)

		# 4. Checker Performance (15h shift + AQL quality %)
		cdoc = frappe.get_doc(
			{
				"doctype": "SD YRP Checker Performance Entry",
				"entry_date": "2026-12-15",
				"supplier": sup,
				"entries": [
					{
						"checker": "HR-EMP-CHK",
						"checker_name": "Meena P",
						"working_hours": 15.0,
						"target_per_hour": 100.0,
						"pass_qty": 1200,
						"rework_qty": 60,
						"recheck_qty": 40,
						"ot_pass_qty": 200,
						"ot_rework_qty": 0,
						"aql_total_qty": 100,
						"aql_pass_qty": 96,
						"aql_fail_qty": 4,
					}
				],
			}
		)
		cdoc.compute_metrics()
		self.assertEqual(cdoc.entries[0].total_checked_qty, 1500)
		self.assertAlmostEqual(cdoc.entries[0].efficiency_percent, 100.0, places=1)
		self.assertAlmostEqual(cdoc.entries[0].quality_performance_percent, 96.0, places=1)

		# 5. Reject multiple Last Operations on OB & Hourly Entry
		ob.operations[0].is_last_operation = 1
		ob.operations[1].is_last_operation = 1
		with self.assertRaises(frappe.ValidationError):
			ob.validate()
		hdoc.append(
			"entries",
			{
				"employee": "HR-EMP-TEST-2",
				"employee_name": "Test Op 2",
				"operation_name": "Shoulder Join",
				"sam": 0.5,
				"is_last_operation": 1,
				"hourly_json": "{}",
			},
		)
		with self.assertRaises(frappe.ValidationError):
			hdoc.validate()

		# 6. Lot + Work Station auto-resolves item, supplier, work_order without hardcoded demo names
		sample_wo = frappe.db.get_value(
			"YRP Work Order",
			{"process_name": "Stitching", "docstatus": 1, "lot": ["is", "set"]},
			["name", "lot", "item", "supplier"],
			as_dict=True,
		)
		if sample_wo and ws:
			ws_sup = frappe.db.get_value("YRP Work Station", ws, "warehouse") or sample_wo.supplier
			lot_hdoc = frappe.get_doc(
				{
					"doctype": "SD YRP Hourly Operator Entry",
					"entry_date": "2026-12-16",
					"work_station": ws,
					"lot": sample_wo.lot,
					"entries": [],
				}
			)
			lot_hdoc._populate_links()
			self.assertEqual(lot_hdoc.item, sample_wo.item)
			self.assertEqual(lot_hdoc.supplier, ws_sup)
			self.assertTrue(bool(lot_hdoc.work_order))

			lot_npt = frappe.get_doc(
				{
					"doctype": "SD YRP Sewing NPT Log",
					"npt_date": "2026-12-16",
					"work_station": ws,
					"lot": sample_wo.lot,
					"operators_affected": 1,
					"breakdown_time": "10:00:00",
					"solved_time": "10:20:00",
				}
			)
			lot_npt._populate_defaults()
			self.assertEqual(lot_npt.item, sample_wo.item)
			self.assertEqual(lot_npt.supplier, ws_sup)
			self.assertTrue(bool(lot_npt.work_order))

	def test_three_segment_past_midnight_transfer_orders_monotonically(self):
		# 08:30 -> 00:30 next day (16h = 960 mins):
		# Line 1: 08:30..16:30 (480m = 50%), Line 2: 16:30..00:15 (465m), Line 3: 00:15..00:30 (15m)
		att = {
			"status": "Present",
			"sd_no_of_shifts": 2.0,
			"sd_shift_rate": 480.0,
			"in_time": "2026-12-15 08:30:00",
			"out_time": "2026-12-16 00:30:00",
		}
		segs = [
			{"work_station": "Sewing Line 1", "from_time": None},
			{"work_station": "Sewing Line 3", "from_time": "00:15:00"},
			{"work_station": "Sewing Line 2", "from_time": "16:30:00"},
		]
		res = compute_employee_line_shares("2026-12-15", segs, att, standard_shift_hours=8.0)
		by_ws = {s["work_station"]: s for s in res["shares"]}
		self.assertAlmostEqual(by_ws["Sewing Line 1"]["avail_mins"], 480.0, places=2)
		self.assertAlmostEqual(by_ws["Sewing Line 2"]["avail_mins"], 465.0, places=2)
		self.assertAlmostEqual(by_ws["Sewing Line 3"]["avail_mins"], 15.0, places=2)
		self.assertAlmostEqual(sum(s["wages"] for s in res["shares"]), 960.0, places=4)

	def test_time_formatting_midnight_npt_and_attend_bounds(self):
		# Morning <10:00 and midnight timedelta(0) format cleanly as zero-padded HH:MM
		self.assertEqual(_format_hhmm(datetime.timedelta(hours=8, minutes=30)), "08:30")
		self.assertEqual(_format_hhmm(datetime.timedelta(0)), "00:00")
		self.assertEqual(_format_hhmm(None), "")

		# Midnight breakdown_time (timedelta(0)) calculates duration accurately
		npt = frappe.get_doc(
			{
				"doctype": "SD YRP Sewing NPT Log",
				"npt_date": "2026-12-16",
				"operators_affected": 2,
				"breakdown_time": datetime.timedelta(0),
				"attend_time": datetime.timedelta(minutes=5),
				"solved_time": datetime.timedelta(minutes=25),
				"sam": 5.0,
				"plan_eff_percent": 65,
				"budget_cost": 10.0,
			}
		)
		npt._compute_losses()
		self.assertAlmostEqual(npt.duration_minutes, 25.0, places=2)
		self.assertAlmostEqual(npt.response_minutes, 5.0, places=2)
		self.assertAlmostEqual(npt.repair_minutes, 20.0, places=2)

		# Attend time before breakdown_time must be rejected
		npt.breakdown_time = "10:15:00"
		npt.attend_time = "10:10:00"
		npt.solved_time = "10:40:00"
		with self.assertRaises(frappe.ValidationError):
			npt._compute_losses()

	def test_security_rbac_wage_masking_and_search_registration(self):
		# C1: ie registered in cross-department capability search
		self.assertIn("ie", CAPABILITY_SOURCES)

		# C2: No IE DocType grants permission to role "All"
		expected_roles = {"System Manager", "IE Manager", "IE User", "Factory Manager", "Manufacturing Manager"}
		for dt in (
			"SD YRP Operation Bulletin",
			"SD YRP Daily Sewing Allocation",
			"SD YRP Hourly Operator Entry",
			"SD YRP Checker Performance Entry",
			"SD YRP Sewing NPT Log",
		):
			meta = frappe.get_meta(dt)
			roles = {p.role for p in meta.permissions}
			self.assertNotIn("All", roles)
			self.assertTrue(expected_roles.issubset(roles), f"{dt} missing expected roles: {expected_roles - roles}")

		# C3: UI sanitizer strips raw wage and sets boolean has_shift_rate
		sanitized_pos = sanitize_hr_employee_for_ui({"name": "E1", "employee_name": "A", "sd_shift_rate": 520.0})
		self.assertNotIn("sd_shift_rate", sanitized_pos)
		self.assertTrue(sanitized_pos["has_shift_rate"])
		sanitized_zero = sanitize_hr_employee_for_ui({"name": "E2", "employee_name": "B", "sd_shift_rate": 0.0})
		self.assertNotIn("sd_shift_rate", sanitized_zero)
		self.assertFalse(sanitized_zero["has_shift_rate"])

	def test_cadre_workstation_filter_preserves_midday_transfer_split(self):
		# C4: Filtering by a single work_station must NOT double mandays/wages of a mid-day transfer worker
		ws_list = frappe.get_all(
			"YRP Work Station",
			filters={"process_name": "Stitching", "disabled": 0},
			fields=["name", "warehouse"],
			limit=2,
		)
		if len(ws_list) < 2 or not ws_list[0].warehouse:
			self.skipTest("Need at least 2 active Stitching Work Stations")
		ws1, ws2 = ws_list[0].name, ws_list[1].name
		sup = ws_list[0].warehouse
		test_date = "2026-01-19"

		alloc = frappe.get_doc(
			{
				"doctype": "SD YRP Daily Sewing Allocation",
				"allocation_date": test_date,
				"supplier": sup,
				"allocations": [
					{
						"employee": "HR-EMP-SPLIT-TEST",
						"employee_name": "Split Worker",
						"designation": "OPERATOR",
						"work_station": ws1,
						"from_time": None,
					},
					{
						"employee": "HR-EMP-SPLIT-TEST",
						"employee_name": "Split Worker",
						"designation": "OPERATOR",
						"work_station": ws2,
						"from_time": "12:30:00",
					},
				],
			}
		).insert(ignore_permissions=True)
		try:
			hr_emps = [{"name": "HR-EMP-SPLIT-TEST", "employee_name": "Split Worker", "designation": "OPERATOR", "sd_shift_rate": 500.0}]
			hr_att = [
				{
					"employee": "HR-EMP-SPLIT-TEST",
					"employee_name": "Split Worker",
					"attendance_date": test_date,
					"status": "Present",
					"sd_no_of_shifts": 1.0,
					"sd_shift_rate": 500.0,
					"in_time": f"{test_date} 08:30:00",
					"out_time": f"{test_date} 16:30:00",
				}
			]
			ds = build_cadre_dataset(
				from_date=test_date,
				to_date=test_date,
				supplier=sup,
				work_station=ws1,
				source="hr",
				hr_employees=hr_emps,
				hr_attendance=hr_att,
			)
			ws1_rows = [r for r in ds["rows"] if r["work_station"] == ws1]
			self.assertTrue(ws1_rows)
			self.assertAlmostEqual(sum(r["rated_mandays"] for r in ws1_rows), 0.5, places=2)
			self.assertAlmostEqual(sum(r["wages"] for r in ws1_rows), 250.0, places=2)
			self.assertEqual(len(ds["unallocated_exceptions"]), 0)
		finally:
			frappe.delete_doc("SD YRP Daily Sewing Allocation", alloc.name, ignore_permissions=True)

	def test_cadre_cost_settings_global_vs_unit_priority(self):
		fake_settings = frappe._dict(
			default_overhead_per_manday=98.343,
			default_target_cpm=1.9,
			default_target_npt_percent=1.0,
			sewing_cadre_cost_rates=[
				frappe._dict(
					supplier="",
					effective_from="2026-01-01",
					overhead_per_manday=100.0,
					target_cpm=2.0,
					budget_source="Work Order Process Cost",
					target_npt_percent=1.2,
				),
				frappe._dict(
					supplier="Unit-Special",
					effective_from="2026-06-01",
					overhead_per_manday=150.0,
					target_cpm=2.5,
					budget_source="OB Budget Cost",
					target_npt_percent=0.0,
				),
			],
		)
		# Global lookup must NEVER pick Unit-Special's row
		global_cfg = get_cadre_cost_settings(supplier=None, on_date="2026-12-01", settings_doc=fake_settings)
		self.assertAlmostEqual(global_cfg["overhead_per_manday"], 100.0, places=2)
		self.assertAlmostEqual(global_cfg["target_npt_percent"], 1.2, places=2)

		# Specific unit lookup picks its unit row and respects explicit 0.0
		unit_cfg = get_cadre_cost_settings(supplier="Unit-Special", on_date="2026-12-01", settings_doc=fake_settings)
		self.assertAlmostEqual(unit_cfg["overhead_per_manday"], 150.0, places=2)
		self.assertAlmostEqual(unit_cfg["target_npt_percent"], 0.0, places=2)
		self.assertEqual(unit_cfg["budget_source"], "OB Budget Cost")

	def test_parse_hourly_map_and_checker_aql_validation(self):
		parsed = parse_hourly_map({"1": 50, "H2": 60, "h15": 35, "H0": 10, "H25": 10, "bogus": 99})
		self.assertEqual(parsed, {"1": 50.0, "2": 60.0, "15": 35.0})

		with self.assertRaises(frappe.ValidationError):
			parse_hourly_map({"1": -5})

		# Checker AQL fail_qty updates cleanly when pass increases and rejects pass > total
		cdoc = frappe.get_doc(
			{
				"doctype": "SD YRP Checker Performance Entry",
				"entry_date": "2026-12-16",
				"entries": [
					{
						"checker": "HR-EMP-CHK",
						"working_hours": 8.0,
						"aql_total_qty": 50,
						"aql_pass_qty": 49,
						"aql_fail_qty": 10,  # stale previous value must be overwritten to 1
					}
				],
			}
		)
		cdoc.compute_metrics()
		self.assertEqual(cdoc.entries[0].aql_fail_qty, 1)

		cdoc.entries[0].aql_pass_qty = 55
		with self.assertRaises(frappe.ValidationError):
			cdoc.compute_metrics()

import json
from unittest import TestCase
from unittest.mock import MagicMock, patch

import frappe
import requests

from essdee_yrp.hr import hr_site, payroll
from essdee_yrp.hr.hr_site import HrSite

HR_URL = "https://hr.example.com"
PROCESS = "SD-PP-2031-00001"


def response(payload, status=200):
	result = MagicMock(status_code=status, is_redirect=False)
	result.json.return_value = payload
	return result


def server_messages(*messages):
	return json.dumps([json.dumps({"message": message, "raise_exception": 1}) for message in messages])


class PayrollTestCase(TestCase):
	"""Runs payroll methods as a user with `roles` against a mocked HR site."""

	roles = ("HR Manager",)

	def setUp(self):
		self.hr_site = HrSite(HR_URL, "hr-key", "hr-secret")
		patches = [
			patch.object(payroll.HrSite, "from_settings", side_effect=lambda: self.hr_site),
			patch.object(payroll.frappe, "get_roles", side_effect=lambda: list(self.roles)),
			patch.object(payroll.frappe, "session", frappe._dict(user="payroll@example.com")),
		]
		for patcher in patches:
			patcher.start()
			self.addCleanup(patcher.stop)
		frappe.clear_messages()

	def mock_requests(self, *responses):
		"""Patches requests.get/post/put to answer from one shared queue, in call order."""
		queue = list(responses)

		def answer(*args, **kwargs):
			result = queue.pop(0)
			if isinstance(result, Exception):
				raise result
			return result

		mocks = {method: MagicMock(side_effect=answer) for method in ("get", "post", "put", "delete")}
		for method, mock in mocks.items():
			patcher = patch.object(hr_site.requests, method, mock)
			patcher.start()
			self.addCleanup(patcher.stop)
		return mocks


class TestPayrollRemoteCalls(PayrollTestCase):
	def test_weekly_report_posts_report_run_with_token(self):
		mocks = self.mock_requests(
			response({"message": {"columns": [{"fieldname": "employee"}], "result": [{"employee": "E1"}]}})
		)
		result = payroll.get_weekly_report(json.dumps({"company": "Essdee"}))
		self.assertEqual(result, {"columns": [{"fieldname": "employee"}], "rows": [{"employee": "E1"}]})
		call = mocks["post"].call_args
		self.assertEqual(call.args[0], f"{HR_URL}/api/method/frappe.desk.query_report.run")
		self.assertEqual(call.kwargs["headers"]["Authorization"], "token hr-key:hr-secret")
		self.assertEqual(call.kwargs["timeout"], payroll.LONG_TIMEOUT_SECONDS)
		self.assertEqual(
			call.kwargs["json"],
			{
				"report_name": "Weekly Employee Report",
				"filters": {"company": "Essdee"},
				"ignore_prepared_report": 1,
			},
		)

	def test_find_existing_process_matches_same_unit_or_all_units(self):
		rows = [
			{"name": "U2-S", "branch": "Unit - 2", "employment_type": "Shift"},
			{"name": "U1", "branch": "Unit - 1", "employment_type": None},
		]
		mocks = self.mock_requests(*[response({"data": rows})] * 5)
		self.assertEqual(
			payroll.find_existing_process("Essdee", "2031-06-01", "2031-06-07", "Unit - 1")["name"], "U1"
		)
		self.assertEqual(payroll.find_existing_process("Essdee", "a", "b")["name"], "U2-S")
		self.assertIsNone(payroll.find_existing_process("Essdee", "a", "b", "Unit - 3"))
		self.assertIsNone(payroll.find_existing_process("Essdee", "a", "b", "Unit - 2", "Piece Rate"))
		self.assertEqual(
			payroll.find_existing_process("Essdee", "a", "b", "Unit - 2", "Shift")["name"], "U2-S"
		)
		call = mocks["get"].call_args_list[0]
		self.assertEqual(call.args[0], f"{HR_URL}/api/resource/SD%20Payroll%20Process")
		self.assertEqual(
			json.loads(call.kwargs["params"]["filters"])[1:],
			[["from_date", "<=", "2031-06-07"], ["to_date", ">=", "2031-06-01"], ["docstatus", "<", 2]],
		)
		self.assertEqual(call.kwargs["params"]["limit_page_length"], 0)

	def test_find_existing_process_checks_employee_overlap(self):
		p1 = {
			"name": "SD-PP-1",
			"status": "Draft",
			"docstatus": 0,
			"branch": "Unit - 1",
			"employment_type": "Shift",
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
		}
		p2 = {
			"name": "SD-PP-2",
			"status": "Submitted",
			"docstatus": 1,
			"branch": "Unit - 1",
			"employment_type": "Shift",
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
		}
		p_other_unit = {
			"name": "SD-PP-U2",
			"status": "Submitted",
			"docstatus": 1,
			"branch": "Unit - 2",
			"employment_type": "Piece Rate",
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
		}
		# 0 covered -> None
		self.mock_requests(
			response({"data": [p1]}),
			response({"data": {"name": "SD-PP-1", "employees": [{"employee": "EMP-9"}]}}),
		)
		self.assertIsNone(
			payroll.find_existing_process(
				"Essdee", "2031-06-01", "2031-06-07", "Unit - 1", "Shift", ["EMP-1", "EMP-2"]
			)
		)

		# Partial overlap -> all_covered=False, covered_count=1, remaining_count=1
		self.mock_requests(
			response({"data": [p1, p2]}),
			response({"data": {"name": "SD-PP-1", "employees": [{"employee": "EMP-9"}]}}),
			response({"data": {"name": "SD-PP-2", "employees": [{"employee": "EMP-1", "salary_slip": "SS-1"}]}}),
		)
		partial = payroll.find_existing_process(
			"Essdee", "2031-06-01", "2031-06-07", "Unit - 1", "Shift", json.dumps(["EMP-1", "EMP-2", "EMP-1"])
		)
		self.assertEqual(partial["name"], "SD-PP-2")
		self.assertFalse(partial["all_covered"])
		self.assertEqual(partial["covered_count"], 1)
		self.assertEqual(partial["remaining_count"], 1)
		self.assertEqual(partial["processes"], [p2])

		# Full overlap across two processes -> all_covered=True, covered_count=2, remaining_count=0
		self.mock_requests(
			response({"data": [p1, p2]}),
			response({"data": {"name": "SD-PP-1", "employees": [{"employee": "EMP-1"}]}}),
			response({"data": {"name": "SD-PP-2", "employees": [{"employee": "EMP-2", "salary_slip": "SS-2"}]}}),
		)
		full = payroll.find_existing_process(
			"Essdee", "2031-06-01", "2031-06-07", "Unit - 1", "Shift", ["EMP-1", "EMP-2"]
		)
		self.assertEqual(full["name"], "SD-PP-1")
		self.assertTrue(full["all_covered"])
		self.assertEqual(full["covered_count"], 2)
		self.assertEqual(full["remaining_count"], 0)
		self.assertEqual(full["processes"], [p1, p2])

		# Cross-branch/employment-type overlap and skipped submitted rows (no salary_slip -> not covered)
		self.mock_requests(
			response({"data": [p2, p_other_unit]}),
			response(
				{
					"data": {
						"name": "SD-PP-2",
						"employees": [
							{"employee": "EMP-1", "salary_slip": None},
							{"employee": "EMP-2", "salary_slip": ""},
						],
					}
				}
			),
			response(
				{
					"data": {
						"name": "SD-PP-U2",
						"employees": [{"employee": "EMP-1", "salary_slip": "SS-U2-1"}],
					}
				}
			),
		)
		cross = payroll.find_existing_process(
			"Essdee", "2031-06-01", "2031-06-07", "Unit - 1", "Shift", ["EMP-1", "EMP-2"]
		)
		self.assertEqual(cross["name"], "SD-PP-U2")
		self.assertFalse(cross["all_covered"])
		self.assertEqual(cross["covered_count"], 1)
		self.assertEqual(cross["remaining_count"], 1)
		self.assertEqual(cross["processes"], [p_other_unit])

		# Submitted rows without salary_slip alone do not block or count as covered
		self.mock_requests(
			response({"data": [p2]}),
			response(
				{
					"data": {
						"name": "SD-PP-2",
						"employees": [
							{"employee": "EMP-1", "salary_slip": None},
							{"employee": "EMP-2", "salary_slip": ""},
						],
					}
				}
			),
		)
		self.assertIsNone(
			payroll.find_existing_process(
				"Essdee", "2031-06-01", "2031-06-07", "Unit - 1", "Shift", ["EMP-1", "EMP-2"]
			)
		)

	def test_create_get_and_save_process(self):
		mocks = self.mock_requests(
			response({"message": PROCESS}),
			response({"data": {"name": PROCESS}}),
			response(
				{
					"data": {
						"name": PROCESS,
						"status": "Draft",
						"modified": "m1",
						"employees": [{"name": "r1", "shift_count": 5}],
					}
				}
			),
			response({"data": {"name": PROCESS, "modified": "m2"}}),
		)
		self.assertEqual(payroll.create_process({"company": "Essdee"}), PROCESS)
		self.assertTrue(mocks["post"].call_args.args[0].endswith("sd_payroll_process.create_from_report"))
		self.assertEqual(payroll.get_process(PROCESS), {"name": PROCESS})
		self.assertEqual(
			mocks["get"].call_args.args[0], f"{HR_URL}/api/resource/SD%20Payroll%20Process/{PROCESS}"
		)
		saved = payroll.save_process_rows(PROCESS, "m1", json.dumps([{"name": "r1", "shift_count": 6}]))
		self.assertEqual(saved["modified"], "m2")
		self.assertEqual(
			mocks["put"].call_args.kwargs["json"],
			{"modified": "m1", "employees": [{"name": "r1", "shift_count": 6}]},
		)

	def test_actions_go_through_run_doc_method(self):
		mocks = self.mock_requests(
			response({"data": {"name": PROCESS}}),
			response({"message": None}),
			response({"message": None}),
		)
		payroll.run_process_action(PROCESS, "approve_pf")
		payroll.run_process_action(PROCESS, "reject_pf", {"reason": "Wrong shifts"})
		self.assertEqual(
			mocks["get"].call_args.args[0], f"{HR_URL}/api/resource/SD%20Payroll%20Process/{PROCESS}"
		)
		self.assertEqual(
			mocks["post"].call_args_list[0].args[0], f"{HR_URL}/api/method/frappe.handler.run_doc_method"
		)
		self.assertEqual(
			mocks["post"].call_args_list[0].kwargs["json"],
			{"dt": "SD Payroll Process", "dn": PROCESS, "method": "approve_pf", "args": {}},
		)
		self.assertEqual(mocks["post"].call_args_list[1].kwargs["json"]["args"], {"reason": "Wrong shifts"})

	def test_unknown_action_and_blank_reason_never_reach_hr(self):
		mocks = self.mock_requests()
		with self.assertRaisesRegex(frappe.ValidationError, "Unknown payroll action"):
			payroll.run_process_action(PROCESS, "submit")
		with self.assertRaisesRegex(frappe.ValidationError, "rejection reason"):
			payroll.run_process_action(PROCESS, "reject_pf", {"reason": "  "})
		mocks["post"].assert_not_called()

	def test_profiles_count_and_link_search(self):
		mocks = self.mock_requests(
			response({"message": [{"name": "E1"}]}),
			response({"message": 4}),
			response({"message": [{"value": "Unit - 1", "description": "Main"}]}),
		)
		self.assertEqual(
			payroll.get_employee_profiles(["E1", "E1"], ["name", "sd_uan", "sd_esic_uan_date"]),
			[{"name": "E1"}],
		)
		self.assertEqual(mocks["post"].call_args.kwargs["json"]["filters"], [["name", "in", ["E1"]]])
		self.assertEqual(
			mocks["post"].call_args.kwargs["json"]["fields"], ["name", "sd_uan", "sd_esic_uan_date"]
		)
		self.assertEqual(payroll.get_salary_slip_count(PROCESS), 4)
		self.assertEqual(mocks["post"].call_args.kwargs["json"]["doctype"], "SD Salary Slip")
		self.assertEqual(
			payroll.search_link("Branch", "unit"),
			[{"name": "Unit - 1", "label": "Unit - 1", "description": "Main"}],
		)
		self.assertEqual(mocks["post"].call_args.kwargs["json"]["txt"], "unit")

	def test_list_processes_defaults_and_status_counts(self):
		rows = [{"name": "SD-PP-1", "status": "Draft"}, {"name": "SD-PP-2", "status": "Submitted"}]
		grouped = [{"status": "Draft", "count": 40}, {"status": "Submitted", "count": 80}]
		mocks = self.mock_requests(response({"message": rows}), response({"message": grouped}))
		result = payroll.list_processes()
		self.assertEqual(result["rows"], rows)
		self.assertEqual(result["total"], 120)
		self.assertEqual(result["status_counts"], {"__all__": 120, "Draft": 40, "Submitted": 80})
		self.assertFalse(result["has_more"])
		self.assertEqual(mocks["post"].call_count, 2)
		rows_call = mocks["post"].call_args_list[0].kwargs["json"]
		counts_call = mocks["post"].call_args_list[1].kwargs["json"]
		self.assertEqual(rows_call["doctype"], payroll.PAYROLL_DOCTYPE)
		self.assertEqual(rows_call["fields"], payroll.LIST_FIELDS)
		self.assertIn("creation", rows_call["fields"])
		self.assertEqual(rows_call["filters"], [])
		self.assertIsNone(rows_call["or_filters"])
		self.assertEqual(rows_call["order_by"], "modified desc, name desc")
		self.assertEqual(rows_call["limit_start"], 0)
		self.assertEqual(rows_call["limit_page_length"], 50)
		self.assertEqual(counts_call["fields"], ["status", "count(name) as count"])
		self.assertEqual(counts_call["group_by"], "status")
		self.assertEqual(counts_call["limit_page_length"], 0)

	def test_list_processes_filters_search_overlap_and_status_total(self):
		rows = [{"name": f"SD-PP-{i}"} for i in range(2)]
		grouped = [{"status": "Draft", "count": 5}, {"status": "Review", "count": 2}]
		mocks = self.mock_requests(response({"message": rows}), response({"message": grouped}))
		result = payroll.list_processes(
			start=0,
			page_length=2,
			search=" unit-1 ",
			status="Draft",
			company="Essdee",
			branch="Unit - 1",
			employment_type="Shift",
			from_date="2031-06-01",
			to_date="2031-06-30",
			order_by="from_date asc",
			include_counts=1,
		)
		self.assertEqual(result["total"], 5)
		self.assertTrue(result["has_more"])
		rows_call = mocks["post"].call_args_list[0].kwargs["json"]
		counts_call = mocks["post"].call_args_list[1].kwargs["json"]
		expected_base = [
			["company", "=", "Essdee"],
			["branch", "=", "Unit - 1"],
			["employment_type", "=", "Shift"],
			["to_date", ">=", "2031-06-01"],
			["from_date", "<=", "2031-06-30"],
		]
		expected_or = [
			["name", "like", "%unit-1%"],
			["branch", "like", "%unit-1%"],
			["employment_type", "like", "%unit-1%"],
			["company", "like", "%unit-1%"],
		]
		self.assertEqual(rows_call["filters"], [*expected_base, ["status", "=", "Draft"]])
		self.assertEqual(counts_call["filters"], expected_base)
		self.assertEqual(rows_call["or_filters"], expected_or)
		self.assertEqual(counts_call["or_filters"], expected_or)
		self.assertEqual(rows_call["order_by"], "from_date asc, name asc")

	def test_list_processes_skips_counts_clamps_bounds_and_validates_sort_and_status(self):
		# include_counts=0 skips the grouped query and computes has_more from page_length
		mocks = self.mock_requests(
			response({"message": [{"name": f"P-{i}"} for i in range(200)]}),
			response({"message": [{"name": "P-1"}]}),
			response({"message": [{"status": "Draft", "count": 1}]}),
			response({"message": [{"name": "P-1"}]}),
		)
		page = payroll.list_processes(start=-5, page_length=999, order_by="name asc", include_counts=0)
		self.assertEqual(mocks["post"].call_count, 1)
		self.assertIsNone(page["total"])
		self.assertIsNone(page["status_counts"])
		self.assertTrue(page["has_more"])
		call_json = mocks["post"].call_args_list[0].kwargs["json"]
		self.assertEqual(call_json["limit_start"], 0)
		self.assertEqual(call_json["limit_page_length"], 200)
		self.assertEqual(call_json["order_by"], "name asc")

		# Exact boundary: start + len(rows) == total -> has_more is False
		exact = payroll.list_processes(start=0, page_length=1, order_by="bad_col asc", include_counts=1)
		self.assertEqual(exact["total"], 1)
		self.assertFalse(exact["has_more"])
		self.assertEqual(mocks["post"].call_args_list[1].kwargs["json"]["order_by"], "modified desc, name desc")

		# page_length clamped to >= 1 and invalid direction falls back
		payroll.list_processes(page_length=0, order_by="from_date sideways", include_counts=0)
		self.assertEqual(mocks["post"].call_args_list[3].kwargs["json"]["limit_page_length"], 1)
		self.assertEqual(mocks["post"].call_args_list[3].kwargs["json"]["order_by"], "modified desc, name desc")

		# Invalid status throws without contacting HR
		call_count_before = mocks["post"].call_count
		with self.assertRaisesRegex(frappe.ValidationError, "Invalid payroll process status"):
			payroll.list_processes(status="Bogus")
		self.assertEqual(mocks["post"].call_count, call_count_before)

	def test_profiles_and_search_reject_unlisted_fields_and_doctypes(self):
		mocks = self.mock_requests()
		with self.assertRaisesRegex(frappe.ValidationError, "not allowed"):
			payroll.get_employee_profiles(["E1"], ["name", "password"])
		with self.assertRaises(frappe.PermissionError):
			payroll.search_link("User", "")
		mocks["get"].assert_not_called()
		mocks["post"].assert_not_called()

	def test_employee_profiles_deduplicate_and_reject_other_fields(self):
		mocks = self.mock_requests(
			response({"message": [{"name": "E1", "sd_esic_uan_date": "2026-12-21"}]})
		)
		self.assertEqual(
			payroll.get_employee_profiles(["E1", "E1"], ["name", "sd_esic_uan_date"]),
			[{"name": "E1", "sd_esic_uan_date": "2026-12-21"}],
		)
		self.assertEqual(
			mocks["post"].call_args.kwargs["json"],
			{
				"doctype": "Employee",
				"fields": ["name", "sd_esic_uan_date"],
				"filters": [["name", "in", ["E1"]]],
				"limit_page_length": 0,
			},
		)
		with self.assertRaisesRegex(frappe.ValidationError, "not allowed"):
			payroll.get_employee_profiles(["E1"], ["name", "sd_esic_uan_date", "password"])
		self.assertEqual(mocks["post"].call_count, 1)

	def test_delete_processes_deletes_draft_and_cancelled_and_skips_submitted_and_missing(self):
		docs = [
			{"name": "SD-PP-1", "docstatus": 0, "status": "Draft"},
			{"name": "SD-PP-2", "docstatus": 1, "status": "Submitted"},
			{"name": "SD-PP-3", "docstatus": 2, "status": "Cancelled"},
		]
		mocks = self.mock_requests(
			response({"message": docs}),
			response({"data": "ok"}),
			response({"data": "ok"}),
		)
		result = payroll.delete_processes(
			json.dumps([" SD-PP-1 ", "SD-PP-2", "SD-PP-3", "SD-PP-1", "SD-PP-404"])
		)
		self.assertEqual(result["deleted"], ["SD-PP-1", "SD-PP-3"])
		self.assertEqual(
			result["skipped"],
			[
				{"name": "SD-PP-2", "reason": "Submitted process cannot be deleted"},
				{"name": "SD-PP-404", "reason": "Not found"},
			],
		)
		self.assertEqual(mocks["post"].call_count, 1)
		list_call = mocks["post"].call_args.kwargs["json"]
		self.assertEqual(list_call["doctype"], payroll.PAYROLL_DOCTYPE)
		self.assertEqual(list_call["fields"], ["name", "docstatus", "status"])
		self.assertEqual(list_call["filters"], [["name", "in", ["SD-PP-1", "SD-PP-2", "SD-PP-3", "SD-PP-404"]]])
		self.assertEqual(list_call["limit_page_length"], 4)
		self.assertEqual(
			[call.args[0] for call in mocks["delete"].call_args_list],
			[
				f"{HR_URL}/api/resource/SD%20Payroll%20Process/SD-PP-1",
				f"{HR_URL}/api/resource/SD%20Payroll%20Process/SD-PP-3",
			],
		)

	def test_cancel_processes_cancels_submitted_and_skips_non_submitted_and_missing(self):
		docs = [
			{"name": "SD-PP-1", "docstatus": 0, "status": "Draft"},
			{"name": "SD-PP-2", "docstatus": 1, "status": "Submitted"},
			{"name": "SD-PP-3", "docstatus": 2, "status": "Cancelled"},
		]
		mocks = self.mock_requests(
			response({"message": docs}),
			response({"message": None}),
		)
		result = payroll.cancel_processes(["SD-PP-1", "SD-PP-2", "SD-PP-3", "SD-PP-404"])
		self.assertEqual(result["cancelled"], ["SD-PP-2"])
		self.assertEqual(
			result["skipped"],
			[
				{"name": "SD-PP-1", "reason": "Only Submitted processes can be cancelled"},
				{"name": "SD-PP-3", "reason": "Only Submitted processes can be cancelled"},
				{"name": "SD-PP-404", "reason": "Not found"},
			],
		)
		self.assertEqual(mocks["post"].call_count, 2)
		cancel_call = mocks["post"].call_args_list[1]
		self.assertEqual(cancel_call.args[0], f"{HR_URL}/api/method/frappe.client.cancel")
		self.assertEqual(cancel_call.kwargs["timeout"], payroll.LONG_TIMEOUT_SECONDS)
		self.assertEqual(cancel_call.kwargs["json"], {"doctype": payroll.PAYROLL_DOCTYPE, "name": "SD-PP-2"})

	def test_bulk_delete_and_cancel_reject_empty_or_oversized_batches(self):
		mocks = self.mock_requests()
		too_many = [f"SD-PP-{i}" for i in range(payroll.MAX_BULK_PROCESSES + 1)]
		for fn in (payroll.delete_processes, payroll.cancel_processes):
			for bad in ([], ["  "], "[]"):
				with self.subTest(fn=fn.__name__, bad=bad), self.assertRaises(frappe.ValidationError):
					fn(bad)
			with (
				self.subTest(fn=fn.__name__, bad="too_many"),
				self.assertRaisesRegex(frappe.ValidationError, f"at most {payroll.MAX_BULK_PROCESSES}"),
			):
				fn(too_many)
		mocks["post"].assert_not_called()
		mocks["delete"].assert_not_called()

	def test_bulk_delete_and_cancel_isolate_per_item_failures_and_trim_message_log(self):
		delete_docs = [
			{"name": "SD-PP-1", "docstatus": 0, "status": "Draft"},
			{"name": "SD-PP-2", "docstatus": 0, "status": "Draft"},
			{"name": "SD-PP-3", "docstatus": 2, "status": "Cancelled"},
		]
		self.mock_requests(
			response({"message": delete_docs}),
			response({"data": "ok"}),
			response(
				{
					"exc_type": "LinkExistsError",
					"_server_messages": server_messages("Cannot delete SD-PP-2 because it is linked"),
				},
				417,
			),
			response({"data": "ok"}),
		)
		frappe.clear_messages()
		deleted = payroll.delete_processes(["SD-PP-1", "SD-PP-2", "SD-PP-3"])
		self.assertEqual(deleted["deleted"], ["SD-PP-1", "SD-PP-3"])
		self.assertEqual(
			deleted["skipped"],
			[{"name": "SD-PP-2", "reason": "Cannot delete SD-PP-2 because it is linked"}],
		)
		self.assertEqual(list(frappe.local.message_log), [])

		cancel_docs = [
			{"name": "SD-PP-10", "docstatus": 1, "status": "Submitted"},
			{"name": "SD-PP-11", "docstatus": 1, "status": "Submitted"},
		]
		with patch.object(hr_site.frappe, "log_error"):
			self.mock_requests(
				response({"message": cancel_docs}),
				requests.Timeout("timed out"),
				response({"message": None}),
			)
			frappe.clear_messages()
			cancelled = payroll.cancel_processes(["SD-PP-10", "SD-PP-11"])
		self.assertEqual(cancelled["cancelled"], ["SD-PP-11"])
		self.assertEqual(len(cancelled["skipped"]), 1)
		self.assertEqual(cancelled["skipped"][0]["name"], "SD-PP-10")
		self.assertIn("did not answer in time", cancelled["skipped"][0]["reason"])
		self.assertEqual(list(frappe.local.message_log), [])


class TestPayrollHrErrors(PayrollTestCase):
	def test_hr_messages_pass_through_with_exception_type(self):
		message = (
			'Payroll Process <a href="/app/sd-payroll-process/X">X</a> (all units) already covers these dates'
		)
		self.mock_requests(
			response({"exc_type": "ValidationError", "_server_messages": server_messages(message)}, 417)
		)
		with self.assertRaises(frappe.ValidationError) as raised:
			payroll.create_process({"company": "Essdee"})
		self.assertIn("already covers these dates", str(raised.exception))
		self.assertIn(f'href="{HR_URL}/app/sd-payroll-process/X"', str(raised.exception))

	def test_stale_save_keeps_timestamp_mismatch_type(self):
		self.mock_requests(
			response(
				{
					"exc_type": "TimestampMismatchError",
					"_server_messages": server_messages("Document has been modified"),
				},
				417,
			)
		)
		with self.assertRaises(frappe.TimestampMismatchError):
			payroll.save_process_rows(PROCESS, "old", [])

	def test_stale_save_is_caught_before_the_pf_pending_check(self):
		mocks = self.mock_requests(
			response({"data": {"name": PROCESS, "status": "PF Pending", "modified": "new", "employees": []}})
		)
		with self.assertRaises(frappe.TimestampMismatchError):
			payroll.save_process_rows(PROCESS, "old", [])
		mocks["put"].assert_not_called()

	def test_hr_permission_error_stays_permission_error(self):
		self.mock_requests(
			response(
				{
					"exc_type": "PermissionError",
					"_server_messages": server_messages("Only an HR Manager can approve or reject PF"),
				},
				403,
			)
		)
		with self.assertRaisesRegex(frappe.PermissionError, "Only an HR Manager"):
			payroll.run_process_action(PROCESS, "approve_pf")

	def test_errors_without_messages_are_sanitized(self):
		for status, title in ((401, "HR authentication failed"), (500, "HR request failed")):
			with self.subTest(status=status), patch.object(hr_site.frappe, "log_error") as log:
				self.mock_requests(response({"exc_type": "AuthenticationError"}, status))
				frappe.clear_messages()
				with self.assertRaises(frappe.ValidationError):
					payroll.get_process(PROCESS)
				self.assertEqual(frappe.message_log[-1].title, title)
				self.assertNotIn("hr-secret", str(log.call_args))

	def test_timeout_and_invalid_json(self):
		with patch.object(hr_site.frappe, "log_error"):
			self.mock_requests(requests.Timeout("hr-secret"))
			with self.assertRaisesRegex(frappe.ValidationError, "timed out") as raised:
				payroll.get_process(PROCESS)
			self.assertIsNone(raised.exception.__context__)
			invalid = MagicMock(status_code=200)
			invalid.json.side_effect = ValueError("not json")
			self.mock_requests(invalid)
			with self.assertRaisesRegex(frappe.ValidationError, "Unable to connect to HR"):
				payroll.get_process(PROCESS)

	def test_unconfigured_hr_site_throws_before_any_request(self):
		self.hr_site = HrSite(HR_URL, "hr-key", "")
		mocks = self.mock_requests()
		with self.assertRaisesRegex(
			frappe.ValidationError, "Configure the HR Site URL, API Key and API Secret"
		):
			payroll.get_recent_processes()
		mocks["get"].assert_not_called()


class TestPayrollRoles(PayrollTestCase):
	roles = ("HR User",)

	def test_hr_user_can_run_non_manager_actions(self):
		mocks = self.mock_requests(
			response({"data": {"name": PROCESS}}),
			response({"message": None}),
			response({"data": {"name": PROCESS}}),
			response({"message": None}),
			response({"message": None}),
			response({"data": {"name": PROCESS}}),
			response({"message": None}),
		)
		for method in ("request_pf_approval", "open_review", "back_to_edit", "refetch"):
			payroll.run_process_action(PROCESS, method)
		self.assertEqual(mocks["get"].call_count, 3)
		self.assertEqual(mocks["post"].call_count, 4)

	def test_hr_user_cannot_approve_reject_or_submit(self):
		mocks = self.mock_requests()
		for method, args in (
			("approve_pf", None),
			("reject_pf", {"reason": "x"}),
			("submit_with_options", {"slips_as_draft": 1}),
		):
			with (
				self.subTest(method=method),
				self.assertRaisesRegex(frappe.PermissionError, "Only an HR Manager"),
			):
				payroll.run_process_action(PROCESS, method, args)
		mocks["post"].assert_not_called()

	def test_hr_user_cannot_cancel_or_delete_processes(self):
		mocks = self.mock_requests()
		with self.assertRaisesRegex(frappe.PermissionError, "Only an HR Manager"):
			payroll.cancel_processes([PROCESS])
		with self.assertRaisesRegex(frappe.PermissionError, "Only an HR Manager"):
			payroll.delete_processes([PROCESS])
		mocks["post"].assert_not_called()
		mocks["delete"].assert_not_called()

	def test_users_without_hr_role_are_refused_everywhere(self):
		self.roles = ("Employee",)
		mocks = self.mock_requests()
		calls = [
			lambda: payroll.get_weekly_report({}),
			lambda: payroll.find_existing_process("Essdee", "a", "b"),
			lambda: payroll.create_process({}),
			lambda: payroll.get_recent_processes(),
			lambda: payroll.list_processes(),
			lambda: payroll.get_process(PROCESS),
			lambda: payroll.delete_processes([PROCESS]),
			lambda: payroll.cancel_processes([PROCESS]),
			lambda: payroll.save_process_rows(PROCESS, "m", []),
			lambda: payroll.run_process_action(PROCESS, "refetch"),
			lambda: payroll.get_employee_profiles(["E1"], ["name"]),
			lambda: payroll.get_salary_slip_count(PROCESS),
			lambda: payroll.search_link("Company", ""),
		]
		for index, call in enumerate(calls):
			with self.subTest(index=index), self.assertRaises(frappe.PermissionError):
				call()
		for mock in mocks.values():
			mock.assert_not_called()


class TestPayrollGuards(PayrollTestCase):
	"""The HR site sees only the API user (an HR Manager), so these checks live on the yrp side."""

	roles = ("HR User",)

	def current(self, status="Draft"):
		return response(
			{
				"data": {
					"name": PROCESS,
					"status": status,
					"modified": "m1",
					"employees": [{"name": "r1", "shift_count": 5}],
				}
			}
		)

	def test_hr_user_cannot_approve_bank_accounts(self):
		mocks = self.mock_requests()
		changes = {"EMP-1": {"bank_ac_no": "123", "sd_bank_account_status": "Approved"}}
		with self.assertRaisesRegex(frappe.PermissionError, "Only an HR Manager"):
			payroll.run_process_action(PROCESS, "update_employee_details", {"changes": changes})
		mocks["post"].assert_not_called()

	def test_employee_changes_are_limited_to_bank_details_and_staff_salary(self):
		self.mock_requests()
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be changed here: ctc"):
			payroll.run_process_action(PROCESS, "update_employee_details", {"changes": {"EMP-1": {"ctc": 1}}})

	def test_hr_user_can_update_bank_details_without_approval(self):
		mocks = self.mock_requests(response({"message": None}))
		payroll.run_process_action(
			PROCESS, "update_employee_details", {"changes": {"EMP-1": {"bank_ac_no": "123"}}}
		)
		self.assertEqual(mocks["post"].call_count, 1)

	def test_hr_user_cannot_change_rows_while_pf_is_pending(self):
		mocks = self.mock_requests(self.current("PF Pending"))
		with self.assertRaisesRegex(frappe.PermissionError, "PF approval is pending"):
			payroll.save_process_rows(PROCESS, "m1", json.dumps([{"name": "r1", "shift_count": 9}]))
		mocks["put"].assert_not_called()

	def test_hr_user_cannot_blank_fields_while_pf_is_pending(self):
		mocks = self.mock_requests(self.current("PF Pending"))
		with self.assertRaisesRegex(frappe.PermissionError, "PF approval is pending"):
			payroll.save_process_rows(PROCESS, "m1", json.dumps([{"name": "r1"}]))
		mocks["put"].assert_not_called()

	def test_hr_manager_can_save_while_pf_is_pending(self):
		self.roles = ("HR Manager",)
		mocks = self.mock_requests(self.current("PF Pending"), response({"data": {"modified": "m2"}}))
		payroll.save_process_rows(PROCESS, "m1", json.dumps([{"name": "r1", "shift_count": 6}]))
		self.assertEqual(mocks["put"].call_count, 1)

	def test_profiles_are_fetched_with_post(self):
		mocks = self.mock_requests(response({"message": [{"name": "EMP-1"}]}))
		self.assertEqual(payroll.get_employee_profiles(["EMP-1"], ["name"]), [{"name": "EMP-1"}])
		self.assertTrue(mocks["post"].call_args.args[0].endswith("frappe.client.get_list"))
		mocks["get"].assert_not_called()

	def test_redirect_is_refused_not_followed(self):
		redirect = response({}, 301)
		redirect.is_redirect = True
		mocks = self.mock_requests(redirect)
		with patch.object(hr_site.frappe, "log_error"), self.assertRaises(frappe.ValidationError):
			payroll.get_recent_processes()
		self.assertFalse(mocks["get"].call_args.kwargs["allow_redirects"])

	def test_rows_of_another_process_are_refused(self):
		mocks = self.mock_requests(self.current())
		with self.assertRaisesRegex(frappe.ValidationError, "not part of this Payroll Process: other-row"):
			payroll.save_process_rows(PROCESS, "m1", json.dumps([{"name": "other-row", "shift_count": 5}]))
		mocks["put"].assert_not_called()

	def test_write_endpoints_accept_post_only(self):
		for method in (
			payroll.create_process,
			payroll.save_process_rows,
			payroll.run_process_action,
			payroll.delete_processes,
			payroll.cancel_processes,
		):
			self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func[method], ["POST"])

	def test_hr_auth_failure_never_logs_the_yrp_user_out(self):
		self.mock_requests(
			response({"exc_type": "AuthenticationError", "_server_messages": server_messages("Invalid")}, 401)
		)
		with patch.object(hr_site.frappe, "log_error"), self.assertRaises(frappe.ValidationError) as caught:
			payroll.get_process(PROCESS)
		self.assertNotIsInstance(caught.exception, frappe.AuthenticationError)
		self.assertIn("HR rejected the API credentials", str(caught.exception))

	def test_unknown_hr_exception_becomes_validation_error_without_traceback(self):
		self.mock_requests(
			response(
				{
					"exc_type": "SessionExpired",
					"exception": "frappe.exceptions.SessionExpired: x",
					"_server_messages": server_messages("Session expired"),
				},
				417,
			)
		)
		with self.assertRaises(frappe.ValidationError) as caught:
			payroll.get_process(PROCESS)
		self.assertIs(type(caught.exception), frappe.ValidationError)

	def test_search_filters_are_limited(self):
		self.mock_requests()
		with self.assertRaisesRegex(frappe.ValidationError, "Search filters allowed"):
			payroll.search_link("Employee", "", {"ctc": [">", 50000]})

	def test_export_process_excel_requires_role_and_builds_xlsx(self):
		self.assertEqual(
			frappe.allowed_http_methods_for_whitelisted_func[payroll.export_process_excel],
			["POST"],
		)
		with patch.object(payroll.frappe, "get_roles", return_value=["Sales User"]), self.assertRaises(
			frappe.PermissionError
		):
			payroll.export_process_excel("SD-PP-2026-00001", [["Employee ID"], ["EMP-1"]])
		with self.assertRaises(frappe.ValidationError):
			payroll.export_process_excel("SD-PP-2026-00001", [])
		captured = {}

		def fake_provide(filename, extension, content):
			captured["filename"] = filename
			captured["extension"] = extension
			captured["content"] = content

		with patch.object(payroll, "provide_binary_file", side_effect=fake_provide):
			payroll.export_process_excel(
				"SD-PP-2026-00001",
				[["Employee ID", "Employee Name", "Net Pay"], ["EMP-1", "Arun", 1500]],
			)
		self.assertEqual(captured["filename"], "SD-PP-2026-00001")
		self.assertEqual(captured["extension"], "xlsx")
		self.assertTrue(captured["content"].startswith(b"PK"))


class TestPayrollPieceRateIntegration(PayrollTestCase):
	def test_create_process_forwards_yrp_piece_data(self):
		piece_data = {
			"EMP-1": {
				"piece_amount": 320.0,
				"yrp_advance": 50.0,
				"daily_amounts": {"2031-06-02": 320.0},
				"entry_count": 1,
			}
		}
		mocks = self.mock_requests(response({"message": PROCESS}))
		filters = {"company": "Essdee", "from_date": "2031-06-01", "to_date": "2031-06-07"}
		with patch.object(payroll, "get_payroll_piece_totals", return_value=piece_data) as totals_mock:
			result = payroll.create_process(json.dumps(filters))
		self.assertEqual(result, PROCESS)
		totals_mock.assert_called_once_with("2031-06-01", "2031-06-07")
		self.assertEqual(
			mocks["post"].call_args.kwargs["json"],
			{"filters": filters, "yrp_piece_data": piece_data},
		)

	def test_refetch_fetches_dates_forwards_yrp_piece_data_and_enriches_returned_doc(self):
		piece_data = {
			"EMP-1": {
				"piece_amount": 410.0,
				"yrp_advance": 75.0,
				"daily_amounts": {"2031-06-03": 410.0},
				"entry_count": 1,
			}
		}
		refreshed_doc = {
			"name": PROCESS,
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"employment_type": "Piece Rate",
			"employees": [{"name": "r1", "employee": "EMP-1", "employment_type": "Piece Rate"}],
		}
		mocks = self.mock_requests(
			response({"data": {"name": PROCESS, "from_date": "2031-06-01", "to_date": "2031-06-07"}}),
			response({"message": refreshed_doc}),
		)
		with (
			patch.object(payroll, "get_payroll_piece_totals", return_value=piece_data) as totals_mock,
			patch.object(payroll, "get_payroll_draft_work_entry_count", return_value=2) as draft_mock,
		):
			result = payroll.run_process_action(PROCESS, "refetch")
		self.assertEqual(
			mocks["get"].call_args.args[0], f"{HR_URL}/api/resource/SD%20Payroll%20Process/{PROCESS}"
		)
		self.assertEqual(
			mocks["post"].call_args.kwargs["json"]["args"],
			{"yrp_piece_data": piece_data},
		)
		self.assertEqual(totals_mock.call_count, 2)
		totals_mock.assert_any_call("2031-06-01", "2031-06-07")
		totals_mock.assert_any_call("2031-06-01", "2031-06-07", employees=["EMP-1"])
		draft_mock.assert_called_once_with("2031-06-01", "2031-06-07", employees=["EMP-1"])
		self.assertEqual(result["employees"][0]["yrp_advance"], 75.0)
		self.assertEqual(result["yrp_draft_work_entries"], 2)

	def test_get_process_attaches_yrp_advance_and_draft_count(self):
		piece_doc = {
			"name": PROCESS,
			"docstatus": 0,
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"employment_type": "Piece Rate",
			"employees": [
				{"name": "r1", "employee": "EMP-1", "employment_type": "Piece Rate", "yrp_advance": 40.0},
				{"name": "r2", "employee": "EMP-2", "employment_type": "Piece Rate"},
			],
		}
		shift_doc = {
			"name": "SD-PP-SHIFT",
			"docstatus": 0,
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"employment_type": "Shift",
			"employees": [{"name": "r3", "employee": "EMP-3", "employment_type": "Shift"}],
		}
		submitted_doc = {
			"name": "SD-PP-SUB",
			"docstatus": 1,
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"employment_type": "Piece Rate",
			"employees": [
				{"name": "r4", "employee": "EMP-1", "employment_type": "Piece Rate", "yrp_advance": 95.0},
				{"name": "r5", "employee": "EMP-1", "employment_type": "Piece Rate", "yrp_advance": 0.0},
				{"name": "r6", "employee": "EMP-1", "employment_type": "Piece Rate"},
			],
		}
		cancelled_doc = {
			"name": "SD-PP-CAN",
			"docstatus": 2,
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"employment_type": "Piece Rate",
			"employees": [
				{"name": "r7", "employee": "EMP-1", "employment_type": "Piece Rate", "yrp_advance": 80.0},
			],
		}
		self.mock_requests(
			response({"data": piece_doc}),
			response({"data": shift_doc}),
			response({"data": submitted_doc}),
			response({"data": cancelled_doc}),
		)
		totals = {"EMP-1": {"piece_amount": 500.0, "yrp_advance": 120.5, "daily_amounts": {}, "entry_count": 2}}
		with (
			patch.object(payroll, "get_payroll_piece_totals", return_value=totals),
			patch.object(payroll, "get_payroll_draft_work_entry_count", return_value=3) as draft_mock,
		):
			got_piece = payroll.get_process(PROCESS)
			got_shift = payroll.get_process("SD-PP-SHIFT")
			got_submitted = payroll.get_process("SD-PP-SUB")
			got_cancelled = payroll.get_process("SD-PP-CAN")

		self.assertEqual(got_piece["employees"][0]["yrp_advance"], 120.5)
		self.assertEqual(got_piece["employees"][1]["yrp_advance"], 0.0)
		self.assertEqual(got_piece["yrp_draft_work_entries"], 3)
		draft_mock.assert_any_call("2031-06-01", "2031-06-07", employees=["EMP-1", "EMP-2"])

		self.assertEqual(got_shift["employees"][0]["yrp_advance"], 0.0)
		self.assertEqual(got_shift["yrp_draft_work_entries"], 0)

		# Submitted / Cancelled docs preserve non-zero persisted yrp_advance snapshots and fall back when 0/missing
		self.assertEqual(got_submitted["employees"][0]["yrp_advance"], 95.0)
		self.assertEqual(got_submitted["employees"][1]["yrp_advance"], 120.5)
		self.assertEqual(got_submitted["employees"][2]["yrp_advance"], 120.5)
		self.assertEqual(got_cancelled["employees"][0]["yrp_advance"], 80.0)

	def test_save_process_rows_syncs_authoritative_yrp_advance_and_reattaches_on_return(self):
		self.assertEqual(payroll.YRP_READONLY_ROW_FIELDS, frozenset())
		current = {
			"name": PROCESS,
			"status": "Draft",
			"docstatus": 0,
			"modified": "m1",
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"employment_type": "Piece Rate",
			"employees": [
				{"name": "r1", "employee": "EMP-1", "employment_type": "Piece Rate"},
				{"name": "r2", "employee": "EMP-2", "employment_type": "Piece Rate"},
			],
		}
		updated = {
			"name": PROCESS,
			"status": "Draft",
			"docstatus": 0,
			"modified": "m2",
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"employment_type": "Piece Rate",
			"employees": [
				{"name": "r1", "employee": "EMP-1", "employment_type": "Piece Rate", "advance": 100, "yrp_advance": 85.0},
				{"name": "r2", "employee": "EMP-2", "employment_type": "Piece Rate", "advance": 0, "yrp_advance": 0.0},
			],
		}
		mocks = self.mock_requests(response({"data": current}), response({"data": updated}))
		totals = {"EMP-1": {"piece_amount": 400.0, "yrp_advance": 85.0, "daily_amounts": {}, "entry_count": 1}}
		with (
			patch.object(payroll, "get_payroll_piece_totals", return_value=totals) as totals_mock,
			patch.object(payroll, "get_payroll_draft_work_entry_count", return_value=1),
		):
			saved = payroll.save_process_rows(
				PROCESS,
				"m1",
				json.dumps(
					[
						{"name": "r1", "employee": "EMP-1", "advance": 100, "yrp_advance": 999.0},
						{"name": "r2", "employee": "EMP-2", "advance": 0, "yrp_advance": 500.0},
					]
				),
			)
		totals_mock.assert_any_call("2031-06-01", "2031-06-07", employees=["EMP-1", "EMP-2"])
		sent_rows = mocks["put"].call_args.kwargs["json"]["employees"]
		self.assertEqual(
			sent_rows,
			[
				{"name": "r1", "employee": "EMP-1", "advance": 100, "yrp_advance": 85.0},
				{"name": "r2", "employee": "EMP-2", "advance": 0, "yrp_advance": 0.0},
			],
		)
		self.assertEqual(saved["employees"][0]["yrp_advance"], 85.0)
		self.assertEqual(saved["employees"][1]["yrp_advance"], 0.0)
		self.assertEqual(saved["yrp_draft_work_entries"], 1)

	def test_status_and_submit_actions_sync_yrp_advances(self):
		proc_doc = {
			"name": PROCESS,
			"docstatus": 0,
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"employment_type": "Piece Rate",
			"employees": [
				{"name": "r1", "employee": "EMP-1", "employment_type": "Piece Rate"},
				{"name": "r2", "employee": "EMP-2", "employment_type": "Piece Rate"},
			],
		}
		totals = {"EMP-1": {"piece_amount": 600.0, "yrp_advance": 150.0, "daily_amounts": {}, "entry_count": 2}}
		mocks = self.mock_requests(
			response({"data": proc_doc}),
			response({"message": None}),
			response({"data": proc_doc}),
			response({"message": None}),
			response({"data": proc_doc}),
			response({"message": None}),
			response({"data": proc_doc}),
			response({"message": None}),
		)
		with patch.object(payroll, "get_payroll_piece_totals", return_value=totals) as totals_mock:
			payroll.run_process_action(PROCESS, "request_pf_approval")
			payroll.run_process_action(PROCESS, "approve_pf")
			payroll.run_process_action(PROCESS, "open_review")
			payroll.run_process_action(
				PROCESS, "submit_with_options", {"slips_as_draft": 1, "skip_issue_rows": 1}
			)

		self.assertEqual(mocks["get"].call_count, 4)
		self.assertEqual(mocks["post"].call_count, 4)
		self.assertEqual(totals_mock.call_count, 4)
		expected_advances = {"EMP-1": 150.0, "EMP-2": 0.0}
		for idx, method in enumerate(("request_pf_approval", "approve_pf", "open_review")):
			call_json = mocks["post"].call_args_list[idx].kwargs["json"]
			self.assertEqual(call_json["method"], method)
			self.assertEqual(call_json["args"], {"yrp_advances": expected_advances})
		submit_call = mocks["post"].call_args_list[3]
		self.assertEqual(submit_call.kwargs["timeout"], payroll.LONG_TIMEOUT_SECONDS)
		self.assertEqual(
			submit_call.kwargs["json"]["args"],
			{"slips_as_draft": 1, "skip_issue_rows": 1, "yrp_advances": expected_advances},
		)

	def test_export_process_excel_by_name_includes_yrp_adv_column(self):
		process_doc = {
			"name": PROCESS,
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"employment_type": "Piece Rate",
			"employees": [
				{
					"employee": "EMP-1",
					"employee_name": "Arun",
					"employment_type": "Piece Rate",
					"piece_amount": 500.0,
					"salary_amount": 500.0,
					"advance_balance": 200.0,
					"advance": 100.0,
					"net_amount": 400.0,
				}
			],
		}
		self.mock_requests(response({"data": process_doc}))
		totals = {"EMP-1": {"piece_amount": 500.0, "yrp_advance": 65.0, "daily_amounts": {}, "entry_count": 1}}
		captured = {}

		def fake_provide(filename, extension, content):
			captured["filename"] = filename
			captured["extension"] = extension
			captured["content"] = content

		orig_make_xlsx = payroll.make_xlsx

		def spy_make_xlsx(rows, sheet_name):
			captured["rows"] = rows
			return orig_make_xlsx(rows, sheet_name)

		with (
			patch.object(payroll, "get_payroll_piece_totals", return_value=totals),
			patch.object(payroll, "get_payroll_draft_work_entry_count", return_value=0),
			patch.object(payroll, "make_xlsx", side_effect=spy_make_xlsx),
			patch.object(payroll, "provide_binary_file", side_effect=fake_provide),
		):
			payroll.export_process_excel(name=PROCESS)

		header = captured["rows"][0]
		bal_idx = header.index("Advance Balance")
		self.assertEqual(header[bal_idx : bal_idx + 3], ["Advance Balance", "YRP Adv", "Advance"])
		self.assertEqual(captured["rows"][1][bal_idx : bal_idx + 3], [200.0, 65.0, 100.0])
		self.assertEqual(captured["filename"], PROCESS)
		self.assertEqual(captured["extension"], "xlsx")
		self.assertTrue(captured["content"].startswith(b"PK"))


class TestWeeklyReportPieceRateEnrichment(PayrollTestCase):
	def test_piece_rate_slab_and_rounding_helpers(self):
		# Half-up rounding matches HRMS math.floor(n + 0.5)
		self.assertEqual(payroll._round_half_up(12.5), 13)
		self.assertEqual(payroll._round_half_up(13.5), 14)
		self.assertEqual(payroll._round_half_up(213.12), 213)
		self.assertEqual(payroll._round_half_up(13.32), 13)
		self.assertEqual(payroll._round_half_up(277.5), 278)

		# Slabs: (1.5, 1.0, 0.75, 0.5, 0.25) — NO 1.25
		self.assertEqual(payroll._match_piece_rate_slab(700, 444), 1.5)
		self.assertEqual(payroll._match_piece_rate_slab(600, 444), 1.0)
		self.assertEqual(payroll._match_piece_rate_slab(390, 444), 0.75)
		self.assertEqual(payroll._match_piece_rate_slab(250, 444), 0.5)
		self.assertEqual(payroll._match_piece_rate_slab(120, 444), 0.25)
		self.assertEqual(payroll._match_piece_rate_slab(80, 444), 0.0)
		self.assertEqual(payroll._match_piece_rate_slab(500, 0), 0.0)

		# Empty / zero / missing statutory early-return
		empty_expected = {
			"total_shifts": 0.0,
			"payable_days": 0.0,
			"ot_shifts": 0.0,
			"pf_salary": 0,
			"ot_salary": 0,
			"gross_salary": 0,
			"pf": 0,
			"esi": 0,
			"daily_slabs": {},
		}
		self.assertEqual(payroll._calculate_piece_rate_pf_esi({}, 444, "3100", "1001"), empty_expected)
		self.assertEqual(
			payroll._calculate_piece_rate_pf_esi({"2031-06-01": 800}, 0, "3100", "1001"), empty_expected
		)
		self.assertEqual(
			payroll._calculate_piece_rate_pf_esi({"2031-06-01": 800}, 444, "", "1001"), empty_expected
		)

	def test_summarized_report_mixed_piece_rate_and_shift(self):
		hr_columns = [
			{"label": "Employee", "fieldname": "employee", "fieldtype": "Link"},
			{"label": "Employment Type", "fieldname": "employment_type", "fieldtype": "Link"},
			{"label": "Shift", "fieldname": "shift", "fieldtype": "Data"},
			{"label": "No. of Shifts", "fieldname": "shift_count", "fieldtype": "Float"},
			{"label": "Rate", "fieldname": "rate", "fieldtype": "Float"},
			{"label": "Amount", "fieldname": "amount", "fieldtype": "Float"},
		]
		hr_rows = [
			{
				"employee": "EMP-PR-1",
				"employment_type": "Piece Rate",
				"shift": "General",
				"shift_count": 5,
				"rate": 400,
				"amount": 2000,
			},
			{
				"employee": "EMP-SH-1",
				"employment_type": "Shift",
				"shift": "General",
				"shift_count": 6,
				"rate": 500,
				"amount": 3000,
			},
		]
		piece_totals = {
			"EMP-PR-1": {
				"piece_amount": 2140.0,
				"yrp_advance": 300.0,
				"daily_amounts": {"2031-06-02": 2140.0},
				"entry_count": 1,
			}
		}
		mocks = self.mock_requests(response({"message": {"columns": hr_columns, "result": hr_rows}}))
		filters = {
			"company": "Essdee",
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"select": "Summarized Report",
		}
		with patch.object(payroll, "get_payroll_piece_totals", return_value=piece_totals) as totals_mock:
			result = payroll.get_weekly_report(json.dumps(filters))

		totals_mock.assert_called_once_with("2031-06-01", "2031-06-07", employees=["EMP-PR-1"])
		self.assertEqual(mocks["post"].call_count, 1)

		col_names = [col["fieldname"] for col in result["columns"]]
		self.assertEqual(col_names[-1], "yrp_advance")

		pr_row, sh_row = result["rows"]
		self.assertEqual(pr_row["shift_count"], 0)
		self.assertEqual(pr_row["rate"], 0)
		self.assertEqual(pr_row["amount"], 2140.0)
		self.assertEqual(pr_row["yrp_advance"], 300.0)

		# Shift row untouched except default yrp_advance=0
		self.assertEqual(
			sh_row,
			{
				"employee": "EMP-SH-1",
				"employment_type": "Shift",
				"shift": "General",
				"shift_count": 6,
				"rate": 500,
				"amount": 3000,
				"yrp_advance": 0,
			},
		)

	def test_pf_view_piece_rate_slabs_no_uan_esic_and_shift_untouched(self):
		hr_columns = [
			{"label": "Employee", "fieldname": "employee", "fieldtype": "Link"},
			{"label": "Employment Type", "fieldname": "employment_type", "fieldtype": "Link"},
			{"label": "ESIC", "fieldname": "esic", "fieldtype": "Data"},
			{"label": "UAN", "fieldname": "uan", "fieldtype": "Data"},
			{"label": "1 Sun", "fieldname": "2031-06-01", "fieldtype": "Data"},
			{"label": "2 Mon", "fieldname": "2031-06-02", "fieldtype": "Data"},
			{"label": "3 Tue", "fieldname": "2031-06-03", "fieldtype": "Data"},
			{"label": "4 Wed", "fieldname": "2031-06-04", "fieldtype": "Data"},
			{"label": "5 Thu", "fieldname": "2031-06-05", "fieldtype": "Data"},
			{"label": "6 Fri", "fieldname": "2031-06-06", "fieldtype": "Data"},
			{"label": "7 Sat", "fieldname": "2031-06-07", "fieldtype": "Data"},
			{"label": "Total Working Days", "fieldname": "total_working_days", "fieldtype": "Float"},
			{"label": "Payable Days", "fieldname": "payable_days", "fieldtype": "Float"},
			{"label": "OT Hours", "fieldname": "ot_hours", "fieldtype": "Float"},
			{"label": "PF Salary", "fieldname": "pf_salary", "fieldtype": "Currency"},
			{"label": "OT Salary", "fieldname": "ot_salary", "fieldtype": "Currency"},
			{"label": "Gross Salary", "fieldname": "gross_salary", "fieldtype": "Currency"},
			{"label": "ESI", "fieldname": "esi", "fieldtype": "Currency"},
			{"label": "PF", "fieldname": "pf", "fieldtype": "Currency"},
			{"label": "Welfare Fund", "fieldname": "welfare_fund", "fieldtype": "Currency"},
			{"label": "Advance", "fieldname": "advance", "fieldtype": "Currency"},
			{"label": "LIC", "fieldname": "lic", "fieldtype": "Currency"},
			{"label": "Total Deduction", "fieldname": "total_deduction", "fieldtype": "Currency"},
			{"label": "Take Home", "fieldname": "take_home", "fieldtype": "Currency"},
		]
		hr_rows = [
			{
				"employee": "EMP-RUPAN",
				"employee_name": "RUPAN DAS",
				"employment_type": "Piece Rate",
				"total_working_days": 6,
				"welfare_fund": 0,
			},
			{
				"employee": "SD0200803",
				"employee_name": "VINCENT PACKING",
				"employment_type": "Piece Rate",
				"total_working_days": 6,
				"welfare_fund": 0,
			},
			{
				"employee": "EMP-NO-PF",
				"employee_name": "NO STATUTORY",
				"employment_type": "Piece Rate",
				"2031-06-01": "1",
				"total_working_days": 6,
				"welfare_fund": 0,
			},
			{
				"employee": "EMP-SH-1",
				"employee_name": "SHIFT WORKER",
				"employment_type": "Shift",
				"2031-06-01": "1",
				"payable_days": 6,
				"gross_salary": 3000,
				"pf": 360,
				"esi": 23,
				"advance": 100,
				"total_deduction": 383,
				"take_home": 2617,
			},
		]
		piece_totals = {
			"EMP-RUPAN": {
				"piece_amount": 2140.0,
				"yrp_advance": 300.0,
				"daily_amounts": {
					"2031-06-01": 600.0,
					"2031-06-02": 390.0,
					"2031-06-03": 700.0,
					"2031-06-04": 250.0,
					"2031-06-05": 120.0,
					"2031-06-06": 80.0,
				},
				"entry_count": 6,
			},
			"SD0200803": {
				"piece_amount": 5230.0,
				"yrp_advance": 0.0,
				"daily_amounts": {
					"2031-06-01": 800.0,
					"2031-06-02": 800.0,
					"2031-06-03": 900.0,
					"2031-06-04": 1374.0,
					"2031-06-05": 1044.0,
					"2031-06-06": 312.0,
				},
				"entry_count": 6,
			},
			"EMP-NO-PF": {
				"piece_amount": 1500.0,
				"yrp_advance": 200.0,
				"daily_amounts": {
					"2031-06-01": 750.0,
					"2031-06-02": 750.0,
				},
				"entry_count": 2,
			},
		}
		hr_employees = [
			{"name": "EMP-RUPAN", "sd_minimum_wages": 444, "sd_uan": "100123456789", "sd_esic": "3100123456"},
			{"name": "SD0200803", "sd_minimum_wages": 444, "sd_uan": "101789456123", "sd_esic": "3100654321"},
			{"name": "EMP-NO-PF", "sd_minimum_wages": 444, "sd_uan": "", "sd_esic": "3100999999"},
		]
		mocks = self.mock_requests(
			response({"message": {"columns": hr_columns, "result": hr_rows}}),
			response({"message": hr_employees}),
		)
		filters = {
			"company": "Essdee",
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"select": "PF View",
		}
		with patch.object(payroll, "get_payroll_piece_totals", return_value=piece_totals) as totals_mock:
			result = payroll.get_weekly_report(json.dumps(filters))

		totals_mock.assert_called_once_with(
			"2031-06-01", "2031-06-07", employees=["EMP-RUPAN", "SD0200803", "EMP-NO-PF"]
		)
		self.assertEqual(mocks["post"].call_count, 2)
		emp_list_call = mocks["post"].call_args_list[1]
		self.assertEqual(emp_list_call.args[0], f"{HR_URL}/api/method/frappe.client.get_list")
		self.assertEqual(
			emp_list_call.kwargs["json"],
			{
				"doctype": "Employee",
				"fields": ["name", "sd_minimum_wages", "sd_uan", "sd_esic", "sd_esic_uan_date"],
				"filters": [["name", "in", ["EMP-RUPAN", "SD0200803", "EMP-NO-PF"]]],
				"limit_page_length": 0,
			},
		)

		col_names = [col["fieldname"] for col in result["columns"]]
		payable_idx = col_names.index("payable_days")
		self.assertEqual(col_names[payable_idx + 1], "ot_shifts")
		self.assertEqual(col_names[payable_idx + 2], "total_shifts")
		self.assertEqual(col_names[col_names.index("gross_salary") - 1], "piece_amount")
		self.assertEqual(col_names[col_names.index("advance") + 1], "yrp_advance")

		rupan, vincent, no_pf, shift_row = result["rows"]

		# EMP-RUPAN exact PF View verification (600, 390, 700, 250, 120, 80 @ min_wages=444)
		self.assertEqual(rupan["uan"], "100123456789")
		self.assertEqual(rupan["esic"], "3100123456")
		self.assertEqual(rupan["2031-06-01"], "1 (₹600)")
		self.assertEqual(rupan["2031-06-02"], "0.75 (₹390)")
		self.assertEqual(rupan["2031-06-03"], "1.5 (₹700)")
		self.assertEqual(rupan["2031-06-04"], "0.5 (₹250)")
		self.assertEqual(rupan["2031-06-05"], "0.25 (₹120)")
		self.assertEqual(rupan["2031-06-06"], "0 (₹80)")
		self.assertEqual(rupan["2031-06-07"], "")
		self.assertEqual(rupan["total_working_days"], 6)
		self.assertEqual(rupan["present_days"], 3.5)
		self.assertEqual(rupan["lop_days"], 2.5)
		self.assertEqual(rupan["payable_days"], 3.5)
		self.assertEqual(rupan["ot_shifts"], 0.5)
		self.assertEqual(rupan["total_shifts"], 4.0)
		self.assertEqual(rupan["ot_hours"], 2.0)
		self.assertEqual(rupan["fixed_salary"], 444)
		self.assertEqual(rupan["basic_da"], 444)
		self.assertEqual(rupan["payable_basic_da"], 1554)
		self.assertEqual(rupan["pf_salary"], 1554)
		self.assertEqual(rupan["ot_salary"], 56)
		self.assertEqual(rupan["piece_amount"], 2140.0)
		self.assertEqual(rupan["gross_salary"], 1610)
		self.assertEqual(rupan["pf"], 186)
		self.assertEqual(rupan["esi"], 12)
		self.assertEqual(rupan["advance"], 0)
		self.assertEqual(rupan["yrp_advance"], 300.0)
		self.assertEqual(rupan["total_deduction"], 198)
		self.assertEqual(rupan["take_home"], 1942)

		# SD0200803 (VINCENT PACKING) exact factory Excel match (800, 800, 900, 1374, 1044, 312 @ min_wages=444)
		self.assertEqual(vincent["uan"], "101789456123")
		self.assertEqual(vincent["esic"], "3100654321")
		self.assertEqual(vincent["2031-06-01"], "1.5 (₹800)")
		self.assertEqual(vincent["2031-06-02"], "1.5 (₹800)")
		self.assertEqual(vincent["2031-06-03"], "1.5 (₹900)")
		self.assertEqual(vincent["2031-06-04"], "1.5 (₹1,374)")
		self.assertEqual(vincent["2031-06-05"], "1.5 (₹1,044)")
		self.assertEqual(vincent["2031-06-06"], "0.5 (₹312)")
		self.assertEqual(vincent["2031-06-07"], "")
		self.assertEqual(vincent["piece_amount"], 5230.0)
		self.assertEqual(vincent["present_days"], 5.5)
		self.assertEqual(vincent["payable_days"], 5.5)
		self.assertEqual(vincent["lop_days"], 0.5)
		self.assertEqual(vincent["ot_shifts"], 2.5)
		self.assertEqual(vincent["total_shifts"], 8.0)
		self.assertEqual(vincent["ot_hours"], 10.0)
		self.assertEqual(vincent["fixed_salary"], 444)
		self.assertEqual(vincent["basic_da"], 444)
		self.assertEqual(vincent["payable_basic_da"], 2442)
		self.assertEqual(vincent["pf_salary"], 2442)
		self.assertEqual(vincent["ot_salary"], 278)
		self.assertEqual(vincent["gross_salary"], 2720)
		self.assertEqual(vincent["esi"], 18)
		self.assertEqual(vincent["pf"], 293)
		self.assertEqual(vincent["total_deduction"], 311)
		self.assertEqual(vincent["take_home"], 4919)

		# No UAN/ESIC => zero PF/ESI/gross/payable_days/ot_shifts/total_shifts, day cells show 0 slab + worked amount
		self.assertEqual(no_pf["payable_days"], 0.0)
		self.assertEqual(no_pf["ot_shifts"], 0.0)
		self.assertEqual(no_pf["total_shifts"], 0.0)
		self.assertEqual(no_pf["ot_hours"], 0.0)
		self.assertEqual(no_pf["pf_salary"], 0)
		self.assertEqual(no_pf["ot_salary"], 0)
		self.assertEqual(no_pf["gross_salary"], 0)
		self.assertEqual(no_pf["pf"], 0)
		self.assertEqual(no_pf["esi"], 0)
		self.assertEqual(no_pf["piece_amount"], 1500.0)
		self.assertEqual(no_pf["yrp_advance"], 200.0)
		self.assertEqual(no_pf["total_deduction"], 0.0)
		self.assertEqual(no_pf["take_home"], 1500.0)
		self.assertEqual(no_pf["2031-06-01"], "0 (₹750)")
		self.assertEqual(no_pf["2031-06-02"], "0 (₹750)")

		# Shift row untouched except default ot_shifts/total_shifts/piece_amount/yrp_advance
		self.assertEqual(
			shift_row,
			{
				"employee": "EMP-SH-1",
				"employee_name": "SHIFT WORKER",
				"employment_type": "Shift",
				"2031-06-01": "1",
				"payable_days": 6,
				"ot_shifts": 0,
				"total_shifts": 0,
				"gross_salary": 3000,
				"pf": 360,
				"esi": 23,
				"advance": 100,
				"total_deduction": 383,
				"take_home": 2617,
				"piece_amount": 0,
				"yrp_advance": 0,
			},
		)

	def test_day_wise_report_is_untouched_with_no_extra_calls(self):
		hr_columns = [
			{"label": "Employee", "fieldname": "employee", "fieldtype": "Link"},
			{"label": "1 Sun", "fieldname": "2031-06-01", "fieldtype": "Data"},
		]
		hr_rows = [{"employee": "EMP-PR-1", "employment_type": "Piece Rate", "2031-06-01": "08:30 - 17:30"}]
		mocks = self.mock_requests(response({"message": {"columns": hr_columns, "result": hr_rows}}))
		filters = {
			"company": "Essdee",
			"from_date": "2031-06-01",
			"to_date": "2031-06-07",
			"select": "Day Wise Report",
		}
		with patch.object(payroll, "get_payroll_piece_totals") as totals_mock:
			result = payroll.get_weekly_report(json.dumps(filters))

		totals_mock.assert_not_called()
		self.assertEqual(mocks["post"].call_count, 1)
		self.assertEqual(result, {"columns": hr_columns, "rows": hr_rows})

	def test_pure_shift_report_is_untouched_with_no_extra_columns_or_calls(self):
		for view in ("Summarized Report", "PF View"):
			with self.subTest(view=view):
				hr_columns = [
					{"label": "Employee", "fieldname": "employee", "fieldtype": "Link"},
					{"label": "Gross Salary", "fieldname": "gross_salary", "fieldtype": "Currency"},
					{"label": "Advance", "fieldname": "advance", "fieldtype": "Currency"},
				]
				hr_rows = [
					{
						"employee": "EMP-SH-1",
						"employment_type": "Shift",
						"gross_salary": 3000,
						"advance": 100,
					}
				]
				mocks = self.mock_requests(response({"message": {"columns": hr_columns, "result": hr_rows}}))
				filters = {
					"company": "Essdee",
					"from_date": "2031-06-01",
					"to_date": "2031-06-07",
					"select": view,
				}
				with patch.object(payroll, "get_payroll_piece_totals") as totals_mock:
					result = payroll.get_weekly_report(json.dumps(filters))

				totals_mock.assert_not_called()
				self.assertEqual(mocks["post"].call_count, 1)
				self.assertEqual(result, {"columns": hr_columns, "rows": hr_rows})

	def test_pf_view_piece_rate_esic_uan_date_cutoff_and_older_hr_fallback(self):
		daily_amounts = {
			"2026-12-18": 800.0,
			"2026-12-19": 800.0,
			"2026-12-21": 900.0,
			"2026-12-22": 1374.0,
			"2026-12-23": 1044.0,
			"2026-12-24": 312.0,
		}
		# Direct helper verification: mid-week Monday cutoff (2026-12-21) skips Fri/Sat slabs
		mid_week = payroll._calculate_piece_rate_pf_esi(
			daily_amounts, 444, "3100654321", "101789456123", esic_uan_date="2026-12-21"
		)
		self.assertEqual(
			mid_week,
			{
				"total_shifts": 5.0,
				"payable_days": 3.5,
				"ot_shifts": 1.5,
				"pf_salary": 1554,
				"ot_salary": 167,
				"gross_salary": 1721,
				"pf": 186,
				"esi": 12,
				"daily_slabs": {
					"2026-12-18": 0.0,
					"2026-12-19": 0.0,
					"2026-12-21": 1.5,
					"2026-12-22": 1.5,
					"2026-12-23": 1.5,
					"2026-12-24": 0.5,
				},
			},
		)

		# Direct helper verification: post-period cutoff (2026-12-28) zeroes all slabs and statutory figures
		after_period = payroll._calculate_piece_rate_pf_esi(
			daily_amounts, 444, "3100654321", "101789456123", esic_uan_date="2026-12-28"
		)
		self.assertEqual(after_period["total_shifts"], 0.0)
		self.assertEqual(after_period["payable_days"], 0.0)
		self.assertEqual(after_period["ot_shifts"], 0.0)
		self.assertEqual(after_period["pf_salary"], 0)
		self.assertEqual(after_period["ot_salary"], 0)
		self.assertEqual(after_period["gross_salary"], 0)
		self.assertEqual(after_period["pf"], 0)
		self.assertEqual(after_period["esi"], 0)

		# End-to-end PF View report for Fri-Thu week 2026-12-18..2026-12-24
		hr_columns = [
			{"label": "Employee", "fieldname": "employee", "fieldtype": "Link"},
			{"label": "Employment Type", "fieldname": "employment_type", "fieldtype": "Link"},
			{"label": "ESIC", "fieldname": "esic", "fieldtype": "Data"},
			{"label": "UAN", "fieldname": "uan", "fieldtype": "Data"},
			{"label": "18 Fri", "fieldname": "2026-12-18", "fieldtype": "Data"},
			{"label": "19 Sat", "fieldname": "2026-12-19", "fieldtype": "Data"},
			{"label": "20 Sun", "fieldname": "2026-12-20", "fieldtype": "Data"},
			{"label": "21 Mon", "fieldname": "2026-12-21", "fieldtype": "Data"},
			{"label": "22 Tue", "fieldname": "2026-12-22", "fieldtype": "Data"},
			{"label": "23 Wed", "fieldname": "2026-12-23", "fieldtype": "Data"},
			{"label": "24 Thu", "fieldname": "2026-12-24", "fieldtype": "Data"},
			{"label": "Total Working Days", "fieldname": "total_working_days", "fieldtype": "Float"},
			{"label": "Payable Days", "fieldname": "payable_days", "fieldtype": "Float"},
			{"label": "OT Hours", "fieldname": "ot_hours", "fieldtype": "Float"},
			{"label": "PF Salary", "fieldname": "pf_salary", "fieldtype": "Currency"},
			{"label": "OT Salary", "fieldname": "ot_salary", "fieldtype": "Currency"},
			{"label": "Gross Salary", "fieldname": "gross_salary", "fieldtype": "Currency"},
			{"label": "ESI", "fieldname": "esi", "fieldtype": "Currency"},
			{"label": "PF", "fieldname": "pf", "fieldtype": "Currency"},
			{"label": "Welfare Fund", "fieldname": "welfare_fund", "fieldtype": "Currency"},
			{"label": "Advance", "fieldname": "advance", "fieldtype": "Currency"},
			{"label": "Total Deduction", "fieldname": "total_deduction", "fieldtype": "Currency"},
			{"label": "Take Home", "fieldname": "take_home", "fieldtype": "Currency"},
		]
		hr_rows = [
			{
				"employee": "EMP-MID-WEEK",
				"employment_type": "Piece Rate",
				"total_working_days": 6,
				"welfare_fund": 0,
			},
			{
				"employee": "EMP-AFTER-PERIOD",
				"employment_type": "Piece Rate",
				"total_working_days": 6,
				"welfare_fund": 0,
			},
		]
		piece_totals = {
			"EMP-MID-WEEK": {
				"piece_amount": 5230.0,
				"yrp_advance": 0.0,
				"daily_amounts": dict(daily_amounts),
				"entry_count": 6,
			},
			"EMP-AFTER-PERIOD": {
				"piece_amount": 5230.0,
				"yrp_advance": 0.0,
				"daily_amounts": dict(daily_amounts),
				"entry_count": 6,
			},
		}
		hr_employees = [
			{
				"name": "EMP-MID-WEEK",
				"sd_minimum_wages": 444,
				"sd_uan": "101789456123",
				"sd_esic": "3100654321",
				"sd_esic_uan_date": "2026-12-21",
			},
			{
				"name": "EMP-AFTER-PERIOD",
				"sd_minimum_wages": 444,
				"sd_uan": "101789456999",
				"sd_esic": "3100654999",
				"sd_esic_uan_date": "2026-12-28",
			},
		]
		self.mock_requests(
			response({"message": {"columns": hr_columns, "result": hr_rows}}),
			response({"message": hr_employees}),
		)
		filters = {
			"company": "Essdee",
			"from_date": "2026-12-18",
			"to_date": "2026-12-24",
			"select": "PF View",
		}
		with patch.object(payroll, "get_payroll_piece_totals", return_value=piece_totals):
			result = payroll.get_weekly_report(json.dumps(filters))

		mid_row, after_row = result["rows"]
		self.assertEqual(mid_row["2026-12-18"], "0 (₹800)")
		self.assertEqual(mid_row["2026-12-19"], "0 (₹800)")
		self.assertEqual(mid_row["2026-12-20"], "")
		self.assertEqual(mid_row["2026-12-21"], "1.5 (₹900)")
		self.assertEqual(mid_row["2026-12-22"], "1.5 (₹1,374)")
		self.assertEqual(mid_row["2026-12-23"], "1.5 (₹1,044)")
		self.assertEqual(mid_row["2026-12-24"], "0.5 (₹312)")
		self.assertEqual(mid_row["piece_amount"], 5230.0)
		self.assertEqual(mid_row["payable_days"], 3.5)
		self.assertEqual(mid_row["ot_shifts"], 1.5)
		self.assertEqual(mid_row["total_shifts"], 5.0)
		self.assertEqual(mid_row["pf_salary"], 1554)
		self.assertEqual(mid_row["ot_salary"], 167)
		self.assertEqual(mid_row["gross_salary"], 1721)
		self.assertEqual(mid_row["pf"], 186)
		self.assertEqual(mid_row["esi"], 12)
		self.assertEqual(mid_row["total_deduction"], 198)
		self.assertEqual(mid_row["take_home"], 5032)

		self.assertEqual(after_row["2026-12-18"], "0 (₹800)")
		self.assertEqual(after_row["2026-12-19"], "0 (₹800)")
		self.assertEqual(after_row["2026-12-20"], "")
		self.assertEqual(after_row["2026-12-21"], "0 (₹900)")
		self.assertEqual(after_row["2026-12-22"], "0 (₹1,374)")
		self.assertEqual(after_row["2026-12-23"], "0 (₹1,044)")
		self.assertEqual(after_row["2026-12-24"], "0 (₹312)")
		self.assertEqual(after_row["piece_amount"], 5230.0)
		self.assertEqual(after_row["payable_days"], 0.0)
		self.assertEqual(after_row["ot_shifts"], 0.0)
		self.assertEqual(after_row["total_shifts"], 0.0)
		self.assertEqual(after_row["pf_salary"], 0)
		self.assertEqual(after_row["ot_salary"], 0)
		self.assertEqual(after_row["gross_salary"], 0)
		self.assertEqual(after_row["pf"], 0)
		self.assertEqual(after_row["esi"], 0)
		self.assertEqual(after_row["total_deduction"], 0.0)
		self.assertEqual(after_row["take_home"], 5230.0)

		# Fallback when an older HR site does not have sd_esic_uan_date yet
		legacy_rows = [
			{"employee": "EMP-LEGACY", "employment_type": "Piece Rate", "total_working_days": 6}
		]
		legacy_totals = {
			"EMP-LEGACY": {
				"piece_amount": 5230.0,
				"yrp_advance": 0.0,
				"daily_amounts": dict(daily_amounts),
				"entry_count": 6,
			}
		}
		mocks = self.mock_requests(
			response({"message": {"columns": list(hr_columns), "result": legacy_rows}}),
			response(
				{
					"exc_type": "DataError",
					"_server_messages": server_messages("Unknown column 'sd_esic_uan_date'"),
				},
				417,
			),
			response(
				{
					"message": [
						{
							"name": "EMP-LEGACY",
							"sd_minimum_wages": 444,
							"sd_uan": "101789456123",
							"sd_esic": "3100654321",
						}
					]
				}
			),
		)
		frappe.clear_messages()
		with patch.object(payroll, "get_payroll_piece_totals", return_value=legacy_totals):
			legacy_result = payroll.get_weekly_report(json.dumps(filters))
		self.assertEqual(mocks["post"].call_count, 3)
		self.assertEqual(
			mocks["post"].call_args_list[2].kwargs["json"]["fields"],
			["name", "sd_minimum_wages", "sd_uan", "sd_esic"],
		)
		self.assertEqual(frappe.message_log, [])
		self.assertEqual(legacy_result["rows"][0]["pf"], 293)
		self.assertEqual(legacy_result["rows"][0]["esi"], 18)

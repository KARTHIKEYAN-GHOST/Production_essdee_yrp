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

		mocks = {method: MagicMock(side_effect=answer) for method in ("get", "post", "put")}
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
		rows = [{"name": "U2", "branch": "Unit - 2"}, {"name": "U1", "branch": "Unit - 1"}]
		mocks = self.mock_requests(*[response({"data": rows})] * 3)
		self.assertEqual(
			payroll.find_existing_process("Essdee", "2031-06-01", "2031-06-07", "Unit - 1")["name"], "U1"
		)
		self.assertEqual(payroll.find_existing_process("Essdee", "a", "b")["name"], "U2")
		self.assertIsNone(payroll.find_existing_process("Essdee", "a", "b", "Unit - 3"))
		call = mocks["get"].call_args_list[0]
		self.assertEqual(call.args[0], f"{HR_URL}/api/resource/SD%20Payroll%20Process")
		self.assertEqual(
			json.loads(call.kwargs["params"]["filters"])[1:],
			[["from_date", "<=", "2031-06-07"], ["to_date", ">=", "2031-06-01"], ["docstatus", "<", 2]],
		)
		self.assertEqual(call.kwargs["params"]["limit_page_length"], 0)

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
		mocks = self.mock_requests(response({"message": None}), response({"message": None}))
		payroll.run_process_action(PROCESS, "approve_pf")
		payroll.run_process_action(PROCESS, "reject_pf", {"reason": "Wrong shifts"})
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
		self.assertEqual(payroll.get_employee_profiles(["E1", "E1"], ["name", "sd_uan"]), [{"name": "E1"}])
		self.assertEqual(mocks["post"].call_args.kwargs["json"]["filters"], [["name", "in", ["E1"]]])
		self.assertEqual(payroll.get_salary_slip_count(PROCESS), 4)
		self.assertEqual(mocks["post"].call_args.kwargs["json"]["doctype"], "SD Salary Slip")
		self.assertEqual(
			payroll.search_link("Branch", "unit"),
			[{"name": "Unit - 1", "label": "Unit - 1", "description": "Main"}],
		)
		self.assertEqual(mocks["post"].call_args.kwargs["json"]["txt"], "unit")

	def test_profiles_and_search_reject_unlisted_fields_and_doctypes(self):
		mocks = self.mock_requests()
		with self.assertRaisesRegex(frappe.ValidationError, "not allowed"):
			payroll.get_employee_profiles(["E1"], ["name", "password"])
		with self.assertRaises(frappe.PermissionError):
			payroll.search_link("User", "")
		mocks["get"].assert_not_called()
		mocks["post"].assert_not_called()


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
		mocks = self.mock_requests(*[response({"message": None})] * 4)
		for method in ("request_pf_approval", "open_review", "back_to_edit", "refetch"):
			payroll.run_process_action(PROCESS, method)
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

	def test_users_without_hr_role_are_refused_everywhere(self):
		self.roles = ("Employee",)
		mocks = self.mock_requests()
		calls = [
			lambda: payroll.get_weekly_report({}),
			lambda: payroll.find_existing_process("Essdee", "a", "b"),
			lambda: payroll.create_process({}),
			lambda: payroll.get_recent_processes(),
			lambda: payroll.get_process(PROCESS),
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
		for method in (payroll.create_process, payroll.save_process_rows, payroll.run_process_action):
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

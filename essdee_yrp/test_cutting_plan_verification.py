from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan import (
	has_merchandising_manager_role,
	verify_cutting_plan,
)

DOCTYPE = "SD YRP Cutting Plan"
ROLE = "Merch Manager"


class TestCuttingPlanVerification(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.setting = patch.object(frappe.db, "get_single_value", side_effect=self.single_value)
		self.setting.start()
		self.user_roles = [ROLE]
		self.roles = patch.object(frappe, "get_roles", side_effect=lambda user=None: self.user_roles)
		self.roles.start()

	def tearDown(self):
		self.roles.stop()
		self.setting.stop()
		frappe.db.rollback()
		frappe.set_user("Administrator")

	@staticmethod
	def single_value(doctype, fieldname, *args, **kwargs):
		if (doctype, fieldname) == ("SD YRP MRP Settings", "merchandising_manager_role"):
			return ROLE
		return frappe.db.__class__.get_single_value(frappe.db, doctype, fieldname, *args, **kwargs)

	def plan(self, cp_status):
		name = frappe.db.get_value(DOCTYPE, {"cp_status": cp_status, "docstatus": 1}, "name")
		if not name:
			self.skipTest(f"No submitted {cp_status} Cutting Plan on this site")
		frappe.db.set_value(
			DOCTYPE,
			name,
			{"verification_status": "Not Verified", "verification_comments": None},
			update_modified=False,
		)
		return name

	def assert_rejected(self, name, message):
		with self.assertRaises(frappe.ValidationError) as raised:
			verify_cutting_plan(name)
		self.assertIn(message, str(raised.exception))
		self.assertEqual(frappe.db.get_value(DOCTYPE, name, "verification_status"), "Not Verified")

	def test_role_holder_verifies_a_completed_plan_and_keeps_a_version(self):
		name = self.plan("Completed")
		versions = frappe.db.count("Version", {"ref_doctype": DOCTYPE, "docname": name})
		self.assertEqual(verify_cutting_plan(name), "Verified")
		self.assertEqual(
			frappe.db.get_value(DOCTYPE, name, ["verification_status", "cp_status"]),
			("Verified", "Completed"),
		)
		self.assertEqual(frappe.db.count("Version", {"ref_doctype": DOCTYPE, "docname": name}), versions + 1)
		latest = frappe.get_last_doc("Version", filters={"ref_doctype": DOCTYPE, "docname": name})
		self.assertIn(
			["verification_status", "Not Verified", "Verified"], frappe.parse_json(latest.data)["changed"]
		)

	def test_verification_stores_the_comment_in_the_same_version(self):
		name = self.plan("Completed")
		verify_cutting_plan(name, comments="  Checked against the CCR  ")
		self.assertEqual(
			frappe.db.get_value(DOCTYPE, name, ["verification_status", "verification_comments"]),
			("Verified", "Checked against the CCR"),
		)
		latest = frappe.get_last_doc("Version", filters={"ref_doctype": DOCTYPE, "docname": name})
		changed = {row[0] for row in frappe.parse_json(latest.data)["changed"]}
		self.assertTrue({"verification_status", "verification_comments"} <= changed)

	def test_verification_without_a_comment_leaves_it_blank(self):
		name = self.plan("Completed")
		verify_cutting_plan(name)
		self.assertEqual(frappe.db.get_value(DOCTYPE, name, "verification_status"), "Verified")
		self.assertIsNone(frappe.db.get_value(DOCTYPE, name, "verification_comments"))
		latest = frappe.get_last_doc("Version", filters={"ref_doctype": DOCTYPE, "docname": name})
		self.assertEqual(
			[row[0] for row in frappe.parse_json(latest.data)["changed"]], ["verification_status"]
		)

	def test_user_without_the_role_is_rejected(self):
		self.user_roles = ["Cutting User"]
		self.assert_rejected(self.plan("Completed"), "Merchandising Manager Role")

	def test_role_holder_without_write_permission_can_verify(self):
		name = self.plan("Completed")
		with patch.object(frappe, "has_permission", return_value=False):
			verify_cutting_plan(name)
		self.assertEqual(frappe.db.get_value("SD YRP Cutting Plan", name, "verification_status"), "Verified")

	def test_plan_that_is_not_completed_is_rejected(self):
		self.assert_rejected(self.plan("Cutting In Progress"), "must be Completed")

	def test_already_verified_plan_is_rejected(self):
		name = self.plan("Completed")
		verify_cutting_plan(name)
		with self.assertRaises(frappe.ValidationError) as raised:
			verify_cutting_plan(name)
		self.assertIn("already Verified", str(raised.exception))

	def test_role_comes_from_the_mrp_settings_field(self):
		self.assertTrue(has_merchandising_manager_role())
		self.user_roles = ["Cutting User"]
		self.assertFalse(has_merchandising_manager_role())
		with patch.object(frappe.db, "get_single_value", return_value=None):
			self.user_roles = [ROLE]
			self.assertFalse(has_merchandising_manager_role())

	def test_web_permissions_expose_can_verify(self):
		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan import (
			_get_web_cutting_plan_permissions,
		)

		completed = frappe.get_doc(DOCTYPE, self.plan("Completed"))
		self.assertTrue(_get_web_cutting_plan_permissions(completed)["can_verify"])
		self.user_roles = ["Cutting User"]
		self.assertFalse(_get_web_cutting_plan_permissions(completed)["can_verify"])

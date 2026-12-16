import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate
from yrp.yrp.doctype.yrp_bill_tracking.test_yrp_bill_tracking import _bill, _department, _received_via
from yrp.yrp.doctype.yrp_goods_received_note.test_purchase_order_grn import _supplier

from essdee_yrp.overrides.bill_tracking import get_assignable_departments, get_previous_bill_department


class TestPreviousBillDepartment(FrappeTestCase):
	def setUp(self):
		_received_via()
		self.supplier = _supplier(f"_T_BT_Dept_{frappe.generate_hash(length=6)}")

	def make_bill(self, department=None, days_ago=0):
		bill = _bill(supplier=self.supplier, bill_date=add_days(nowdate(), -days_ago))
		if department:
			bill.db_set("department", department)
		return bill

	def test_returns_department_of_latest_bill_by_bill_date(self):
		older, newer = _department("_T_Older"), _department("_T_Newer")
		self.make_bill(newer, days_ago=1)
		self.make_bill(older, days_ago=5)

		self.assertEqual(get_previous_bill_department(self.supplier), newer)

	def test_same_bill_date_uses_latest_creation(self):
		first, second = _department("_T_First"), _department("_T_Second")
		self.make_bill(first, days_ago=2)
		self.make_bill(second, days_ago=2)

		self.assertEqual(get_previous_bill_department(self.supplier), second)

	def test_excludes_current_bill(self):
		previous, current_department = _department("_T_Prev"), _department("_T_Cur")
		self.make_bill(previous, days_ago=3)
		current = self.make_bill(current_department, days_ago=0)

		self.assertEqual(get_previous_bill_department(self.supplier, current.name), previous)

	def test_skips_cancelled_bills(self):
		kept, cancelled_department = _department("_T_Kept"), _department("_T_Cancelled")
		self.make_bill(kept, days_ago=4)
		cancelled = self.make_bill(cancelled_department, days_ago=1)
		cancelled.db_set("docstatus", 2)

		self.assertEqual(get_previous_bill_department(self.supplier), kept)

	def test_skips_bills_without_department(self):
		department = _department("_T_Set")
		self.make_bill(department, days_ago=6)
		self.make_bill(None, days_ago=1)

		self.assertEqual(get_previous_bill_department(self.supplier), department)

	def test_returns_none_without_previous_department(self):
		self.make_bill(None, days_ago=1)

		self.assertIsNone(get_previous_bill_department(self.supplier))
		self.assertIsNone(get_previous_bill_department(None))

	def test_other_suppliers_are_ignored(self):
		other = _bill(bill_date=nowdate())
		other.db_set("department", _department("_T_Other"))

		self.assertIsNone(get_previous_bill_department(self.supplier))


def _department_with_users(prefix, users=(), disabled=0):
	doc = frappe.get_doc(
		{
			"doctype": "Department",
			"department_name": f"{prefix}_{frappe.generate_hash(length=6)}",
			"disabled": disabled,
			"department_users": [{"user": user} for user in users],
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def _search_assignable_departments(txt):
	return [row[0] for row in get_assignable_departments("Department", txt, "name", 0, 50, {})]


class TestAssignableDepartments(FrappeTestCase):
	def test_lists_only_enabled_departments_with_users(self):
		with_users = _department_with_users("_T_Assign_Members", users=["Administrator"])
		without_users = _department_with_users("_T_Assign_Empty")
		disabled = _department_with_users("_T_Assign_Disabled", users=["Administrator"], disabled=1)

		names = _search_assignable_departments("_T_Assign_")

		self.assertIn(with_users, names)
		self.assertNotIn(without_users, names)
		self.assertNotIn(disabled, names)

	def test_matches_search_text_once_per_department(self):
		department = _department_with_users("_T_Assign_Match", users=["Administrator", "Guest"])

		self.assertEqual(_search_assignable_departments(department), [department])
		self.assertNotIn(department, _search_assignable_departments("_T_Assign_NoSuchName"))

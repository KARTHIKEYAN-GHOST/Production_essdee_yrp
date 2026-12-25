# Copyright (c) 2026, Essdee and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class SDYRPCutter(Document):
	def validate(self):
		if self.employee:
			emp_name = frappe.db.get_value("Employee", self.employee, "employee_name")
			self.employee_name = emp_name or self.employee_name or self.employee
		else:
			self.employee_name = ""


Cutter = SDYRPCutter

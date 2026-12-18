from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document


class SDYRPDailySewingAllocation(Document):
	def validate(self):
		self._validate_unique_date_supplier()
		self._validate_rows()

	def _validate_unique_date_supplier(self):
		existing = frappe.db.get_value(
			"SD YRP Daily Sewing Allocation",
			{
				"allocation_date": self.allocation_date,
				"supplier": self.supplier,
				"name": ["!=", self.name],
			},
			"name",
		)
		if existing:
			frappe.throw(
				_("Allocation already exists for {0} on {1} ({2}).").format(
					self.supplier, self.allocation_date, existing
				)
			)

	def _validate_rows(self):
		seen: set[tuple[str, str]] = set()
		for row in self.allocations or []:
			emp = (row.employee or "").strip()
			if not emp:
				frappe.throw(_("Employee ID is required on row {0}.").format(row.idx))
			key = (emp, str(row.from_time or ""))
			if key in seen:
				frappe.throw(
					_("Duplicate allocation segment for employee {0} at time {1}.").format(
						row.employee_name or emp, row.from_time or "Shift Start"
					)
				)
			seen.add(key)

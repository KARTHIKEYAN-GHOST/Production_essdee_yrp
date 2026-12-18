import frappe
from frappe.model.document import Document


class SDYRPSewingMachine(Document):
	def validate(self):
		if self.work_station and not self.supplier:
			self.supplier = frappe.db.get_value("YRP Work Station", self.work_station, "warehouse") or ""

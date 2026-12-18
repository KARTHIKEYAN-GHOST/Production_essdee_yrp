from frappe.model.document import Document


class SDYRPSewingMachineType(Document):
	def validate(self):
		mt = (self.machine_type or "").strip().upper()
		if mt == "MANUAL" or mt.startswith("MANUAL"):
			self.is_manual = 1

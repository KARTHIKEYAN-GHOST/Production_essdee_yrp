from frappe.model.document import Document


class SDYRPSewingOperation(Document):
	def validate(self):
		mtype = (self.default_machine_type or "").strip().upper()
		if mtype == "MANUAL" or mtype.startswith("MANUAL"):
			self.is_manual = 1
		elif mtype:
			self.is_manual = 0

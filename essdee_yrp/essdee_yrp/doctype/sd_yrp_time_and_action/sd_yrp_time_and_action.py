# Copyright (c) 2024, Essdee and contributors
# For license information, please see license.txt
from frappe.model.document import Document

from essdee_yrp.cutting_allocation.allocation import reschedule_changed, schedule_cutting_type
from essdee_yrp.time_and_action.create import set_against_details, set_rows_from_master, validate_can_create
from essdee_yrp.time_and_action.derived import apply_schedule
from essdee_yrp.time_and_action.rules import validate_actual_dates
from essdee_yrp.time_and_action.suppliers import validate_planned_suppliers
from essdee_yrp.time_and_action.update import validate_revision_log


class SDYRPTimeandAction(Document):
	"""One T&A per Lot or Production Order; rows are a snapshot of one Action Master."""

	def before_validate(self):
		if self.is_new():
			set_against_details(self)
			if not self.details:
				set_rows_from_master(self)

	def validate(self):
		if self.is_new():
			validate_can_create(
				self.against, self.against_id, self.copied_from if self.flags.copying else None
			)
		apply_schedule(self)
		if not self.flags.copying:
			validate_actual_dates(self)
		validate_revision_log(self)
		validate_planned_suppliers(self)

	def on_update(self):
		reschedule_changed(self)

	def after_delete(self):
		if self.cutting_type:
			schedule_cutting_type(self.cutting_type)


TimeandAction = SDYRPTimeandAction

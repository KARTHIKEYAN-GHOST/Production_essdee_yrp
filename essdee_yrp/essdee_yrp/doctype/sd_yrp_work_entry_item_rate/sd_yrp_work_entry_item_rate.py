import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now_datetime

ALLOWED_UOMS = ("Pcs", "Set", "Dozen")
CUTTING_ALLOWED_UOMS = ("Pcs", "Dozen")


class SDYRPWorkEntryItemRate(Document):
	def validate(self):
		if not (self.uom or "").strip():
			self.uom = "Pcs"
		else:
			self.uom = self.uom.strip()

		if self.operation == "Cutting":
			if self.uom not in CUTTING_ALLOWED_UOMS:
				frappe.throw(_("For Cutting, UOM must be one of: Pcs, Dozen."), frappe.ValidationError)
		elif self.uom not in ALLOWED_UOMS:
			frappe.throw(_("UOM must be one of: Pcs, Set, Dozen."), frappe.ValidationError)

		if self.is_new():
			if not self.requested_by:
				self.requested_by = frappe.session.user
			if not self.requested_on:
				self.requested_on = now_datetime()
		else:
			before = self.get_doc_before_save()
			if before is not None:
				prev_status = before.status
				prev_vals = {
					"item": before.item,
					"operation": before.operation,
					"uom": before.uom,
					"rate": flt(before.rate),
					"note": str(before.note or ""),
					"rejection_reason": str(before.rejection_reason or ""),
				}
			else:
				db_prev = (
					frappe.db.get_value(
						self.doctype,
						self.name,
						["status", "item", "operation", "uom", "rate", "note", "rejection_reason"],
						as_dict=True,
					)
					or {}
				)
				prev_status = db_prev.get("status")
				prev_vals = {
					"item": db_prev.get("item"),
					"operation": db_prev.get("operation"),
					"uom": db_prev.get("uom"),
					"rate": flt(db_prev.get("rate")),
					"note": str(db_prev.get("note") or ""),
					"rejection_reason": str(db_prev.get("rejection_reason") or ""),
				}
			if prev_status == "Expired":
				frappe.throw(
					_("Expired rate cannot be edited. Use Duplicate to create a new rate."),
					frappe.ValidationError,
				)
			if prev_status == "Approved":
				curr_vals = {
					"item": self.item,
					"operation": self.operation,
					"uom": self.uom,
					"rate": flt(self.rate),
					"note": str(self.note or ""),
					"rejection_reason": str(self.rejection_reason or ""),
				}
				if self.status != "Expired" or curr_vals != prev_vals:
					frappe.throw(
						_(
							"Approved rate cannot be edited or have its status changed. "
							"Use Expire or Duplicate instead."
						),
						frappe.ValidationError,
					)

		if self.status == "Approved" and flt(self.rate) <= 0:
			frappe.throw(_("Rate must be greater than 0 to approve."), frappe.ValidationError)

		if flt(self.rate) < 0:
			frappe.throw(_("Rate cannot be negative."), frappe.ValidationError)

		if self.status == "Rejected" and not (self.rejection_reason or "").strip():
			frappe.throw(_("Rejection reason is required."), frappe.ValidationError)

		if self.status in ("Approved", "Pending"):
			params = [self.item, self.operation, self.uom]
			exclude_clause = ""
			if self.name:
				exclude_clause = "AND name != %s"
				params.append(self.name)
			locked = frappe.db.sql(
				f"""
				SELECT name
				FROM `tabSD YRP Work Entry Item Rate`
				WHERE item = %s AND operation = %s AND uom = %s
					AND status IN ('Approved', 'Pending')
					{exclude_clause}
				LIMIT 1
				FOR UPDATE
				""",
				tuple(params),
				as_dict=True,
			)
			existing = locked[0]["name"] if locked else None
			if existing:
				frappe.throw(
					_(
						"An active or pending rate ({0}) already exists for {1} · {2} ({3}). "
						"Expire or reject it first."
					).format(existing, self.item, self.operation, self.uom),
					frappe.ValidationError,
				)

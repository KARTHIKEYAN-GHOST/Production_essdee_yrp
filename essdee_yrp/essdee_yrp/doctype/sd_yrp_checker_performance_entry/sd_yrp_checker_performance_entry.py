from __future__ import annotations

import frappe
from frappe.model.document import Document
from frappe.utils import flt


class SDYRPCheckerPerformanceEntry(Document):
	def validate(self):
		self._validate_no_duplicate()
		self._populate_links()
		self.compute_metrics()

	def _validate_no_duplicate(self):
		if not self.entry_date or not self.supplier:
			return
		dup_filters: dict[str, object] = {
			"entry_date": self.entry_date,
			"supplier": self.supplier,
		}
		if self.work_station:
			dup_filters["work_station"] = self.work_station
		else:
			dup_filters["work_station"] = ["in", ["", None]]
		if self.name:
			dup_filters["name"] = ["!=", self.name]
		existing = frappe.db.get_value("SD YRP Checker Performance Entry", dup_filters, "name")
		if existing:
			frappe.throw(
				f"A Checker Performance Entry ({existing}) already exists for {self.supplier} on "
				f"{self.entry_date}. Please load and update it instead.",
				exc=frappe.ValidationError,
			)

	def _populate_links(self):
		for row in self.entries or []:
			row_supplier = (
				(frappe.db.get_value("YRP Work Station", row.work_station, "warehouse") or "")
				if row.work_station
				else ""
			) or (self.supplier or "")
			if row.lot:
				if not row.item and frappe.db.exists("SD YRP Lot", row.lot):
					row.item = frappe.db.get_value("SD YRP Lot", row.lot, "item") or ""
				if not row.work_order:
					wo_filters = {"lot": row.lot, "process_name": "Stitching", "docstatus": 1}
					if row_supplier:
						row.work_order = (
							frappe.db.get_value(
								"YRP Work Order",
								{**wo_filters, "supplier": row_supplier},
								"name",
								order_by="modified desc",
							)
							or ""
						)
					if not row.work_order:
						row.work_order = (
							frappe.db.get_value("YRP Work Order", wo_filters, "name", order_by="modified desc")
							or ""
						)
			elif row.work_order:
				wo = frappe.db.get_value("YRP Work Order", row.work_order, ["lot", "item"], as_dict=True)
				if wo:
					if not row.lot and wo.lot:
						row.lot = wo.lot
					if not row.item and wo.item:
						row.item = wo.item

	def compute_metrics(self):
		for row in self.entries or []:
			pass_q = int(row.pass_qty or 0)
			rework_q = int(row.rework_qty or 0)
			recheck_q = int(row.recheck_qty or 0)
			ot_pass = int(row.ot_pass_qty or 0)
			ot_rework = int(row.ot_rework_qty or 0)

			total_checked = pass_q + rework_q + recheck_q + ot_pass + ot_rework
			row.total_checked_qty = total_checked

			hours = flt(row.working_hours)
			target_per_hr = flt(row.target_per_hour) or 100.0
			row.target_per_hour = target_per_hr
			target_qty = hours * target_per_hr
			row.efficiency_percent = round((total_checked / target_qty) * 100.0, 2) if target_qty > 0 else 0.0

			aql_total = max(int(row.aql_total_qty or 0), 0)
			aql_pass = max(int(row.aql_pass_qty or 0), 0)
			aql_fail = max(int(row.aql_fail_qty or 0), 0)
			if aql_total <= 0 and (aql_pass > 0 or aql_fail > 0):
				aql_total = aql_pass + aql_fail
			elif aql_total > 0 and aql_pass > aql_total:
				frappe.throw(
					f"AQL Pass Qty ({aql_pass}) cannot exceed AQL Total Qty ({aql_total}) for checker {row.checker_name or row.checker}.",
					exc=frappe.ValidationError,
				)
			row.aql_total_qty = aql_total
			row.aql_pass_qty = aql_pass
			row.aql_fail_qty = max(aql_total - aql_pass, 0) if aql_total > 0 else 0

			row.quality_performance_percent = (
				round((aql_pass / aql_total) * 100.0, 2) if aql_total > 0 else 0.0
			)

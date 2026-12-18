from __future__ import annotations

import frappe
from frappe.model.document import Document
from frappe.utils import flt


class SDYRPCheckerPerformanceEntry(Document):
	def validate(self):
		self._populate_links()
		self.compute_metrics()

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

			aql_total = int(row.aql_total_qty or 0)
			aql_pass = int(row.aql_pass_qty or 0)
			aql_fail = int(row.aql_fail_qty or 0)
			if aql_total <= 0 and (aql_pass > 0 or aql_fail > 0):
				aql_total = aql_pass + aql_fail
				row.aql_total_qty = aql_total
			elif aql_total > 0 and aql_fail <= 0 and aql_pass <= aql_total:
				row.aql_fail_qty = max(aql_total - aql_pass, 0)

			row.quality_performance_percent = (
				round((aql_pass / aql_total) * 100.0, 2) if aql_total > 0 else 0.0
			)

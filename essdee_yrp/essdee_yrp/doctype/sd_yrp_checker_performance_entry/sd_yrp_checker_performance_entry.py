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
		rows = self.entries or []
		if not rows:
			return
		ws_names = list({r.work_station for r in rows if r.work_station})
		ws_wh_map = (
			{
				w["name"]: w.get("warehouse") or ""
				for w in frappe.get_all(
					"YRP Work Station", filters={"name": ["in", ws_names]}, fields=["name", "warehouse"]
				)
			}
			if ws_names
			else {}
		)
		lot_names = list({r.lot for r in rows if r.lot})
		lot_item_map = (
			{
				l["name"]: l.get("item") or ""
				for l in frappe.get_all(
					"SD YRP Lot", filters={"name": ["in", lot_names]}, fields=["name", "item"]
				)
			}
			if lot_names
			else {}
		)
		wo_by_lot_sup: dict[tuple[str, str], str] = {}
		wo_by_lot: dict[str, str] = {}
		if lot_names:
			for w in frappe.get_all(
				"YRP Work Order",
				filters={"lot": ["in", lot_names], "process_name": "Stitching", "docstatus": 1},
				fields=["name", "lot", "supplier"],
				order_by="modified desc",
			):
				if w.get("lot"):
					wo_by_lot_sup.setdefault((w["lot"], w.get("supplier") or ""), w["name"])
					wo_by_lot.setdefault(w["lot"], w["name"])

		direct_wos = list({r.work_order for r in rows if not r.lot and r.work_order})
		direct_wo_map = (
			{
				w["name"]: w
				for w in frappe.get_all(
					"YRP Work Order",
					filters={"name": ["in", direct_wos]},
					fields=["name", "lot", "item"],
				)
			}
			if direct_wos
			else {}
		)

		for row in rows:
			row_supplier = (ws_wh_map.get(row.work_station) or "") or (self.supplier or "")
			if row.lot:
				if not row.item and row.lot in lot_item_map:
					row.item = lot_item_map[row.lot]
				if not row.work_order:
					row.work_order = (
						(wo_by_lot_sup.get((row.lot, row_supplier)) if row_supplier else None)
						or wo_by_lot.get(row.lot)
						or ""
					)
			elif row.work_order:
				wo = direct_wo_map.get(row.work_order)
				if wo:
					if not row.lot and wo.get("lot"):
						row.lot = wo["lot"]
					if not row.item and wo.get("item"):
						row.item = wo["item"]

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

from __future__ import annotations

import json
import re

import frappe
from frappe.model.document import Document
from frappe.utils import flt

HOUR_KEY_RE = re.compile(r"^[Hh]?([1-9]|1[0-9]|2[0-4])$")


def parse_hourly_map(raw) -> dict[str, float]:
	if not raw:
		return {}
	if isinstance(raw, str):
		try:
			data = json.loads(raw)
		except (ValueError, TypeError):
			return {}
	elif isinstance(raw, dict):
		data = raw
	else:
		return {}
	cleaned: dict[str, float] = {}
	for k, v in data.items():
		if v is None or v == "":
			continue
		raw_key = str(k).strip()
		m = HOUR_KEY_RE.match(raw_key)
		if not m:
			continue
		try:
			num = float(v)
		except (ValueError, TypeError):
			continue
		if num < 0:
			frappe.throw(f"Hourly output for H{m.group(1)} cannot be negative.", exc=frappe.ValidationError)
		cleaned[m.group(1)] = num
	return cleaned


class SDYRPHourlyOperatorEntry(Document):
	def validate(self):
		last_ops = [r for r in (self.entries or []) if r.is_last_operation]
		if len(last_ops) > 1:
			frappe.throw("Only one Last Operation can be selected. Unselect the existing one first.")
		self._populate_links()
		self._validate_no_duplicate()
		self._sync_row_sams()
		self.compute_metrics()

	def _validate_no_duplicate(self):
		if not self.entry_date or not self.work_station:
			return
		dup_filters: dict[str, object] = {
			"entry_date": self.entry_date,
			"work_station": self.work_station,
		}
		if self.lot:
			dup_filters["lot"] = self.lot
		elif self.work_order:
			dup_filters["work_order"] = self.work_order
		else:
			return
		if self.name:
			dup_filters["name"] = ["!=", self.name]
		existing = frappe.db.get_value("SD YRP Hourly Operator Entry", dup_filters, "name")
		if existing:
			frappe.throw(
				f"An IE Hourly Entry ({existing}) already exists for {self.work_station} / "
				f"{self.lot or self.work_order} on {self.entry_date}. Please load and update it instead.",
				exc=frappe.ValidationError,
			)

	def _sync_row_sams(self):
		"""Ensure row SAM always comes from the linked Operation Bulletin or Sewing Operation master."""
		ob_sam_map: dict[str, float] = {}
		if self.operation_bulletin and frappe.db.exists("SD YRP Operation Bulletin", self.operation_bulletin):
			for op_row in frappe.get_all(
				"SD YRP Operation Bulletin Item",
				filters={"parent": self.operation_bulletin},
				fields=["operation_name", "sam"],
			):
				if op_row.operation_name and flt(op_row.sam) > 0:
					ob_sam_map[op_row.operation_name] = flt(op_row.sam)
		missing_ops = list(
			{
				r.operation_name
				for r in (self.entries or [])
				if r.operation_name and r.operation_name not in ob_sam_map and flt(r.sam) <= 0
			}
		)
		op_cycle_map: dict[str, float] = {}
		if missing_ops:
			for rec in frappe.get_all(
				"SD YRP Sewing Operation",
				filters={"name": ["in", missing_ops]},
				fields=["name", "default_cycle_time_seconds"],
			):
				op_cycle_map[rec["name"]] = flt(rec.get("default_cycle_time_seconds"))

		for row in self.entries or []:
			if row.operation_name in ob_sam_map:
				row.sam = ob_sam_map[row.operation_name]
			elif row.operation_name and flt(row.sam) <= 0:
				cyc = op_cycle_map.get(row.operation_name, 0.0)
				if cyc > 0:
					row.sam = round(cyc / 60.0, 4)

	def _populate_links(self):
		if self.work_station and not self.supplier:
			self.supplier = frappe.db.get_value("YRP Work Station", self.work_station, "warehouse") or ""
		if self.lot:
			if not self.item and frappe.db.exists("SD YRP Lot", self.lot):
				self.item = frappe.db.get_value("SD YRP Lot", self.lot, "item") or ""
			if not self.work_order:
				wo_filters = {"lot": self.lot, "process_name": "Stitching", "docstatus": 1}
				if self.supplier:
					self.work_order = (
						frappe.db.get_value(
							"YRP Work Order",
							{**wo_filters, "supplier": self.supplier},
							"name",
							order_by="modified desc",
						)
						or ""
					)
				if not self.work_order:
					self.work_order = (
						frappe.db.get_value("YRP Work Order", wo_filters, "name", order_by="modified desc") or ""
					)
		if self.work_order:
			wo = frappe.db.get_value(
				"YRP Work Order", self.work_order, ["lot", "item", "supplier"], as_dict=True
			)
			if wo:
				if not self.lot and wo.lot:
					self.lot = wo.lot
				if not self.item and wo.item:
					self.item = wo.item
				if not self.supplier and wo.supplier:
					self.supplier = wo.supplier
		if self.item and not self.operation_bulletin:
			self.operation_bulletin = frappe.db.get_value(
				"SD YRP Operation Bulletin", {"item": self.item, "is_active": 1}, "name"
			)
		if self.work_station and not self.supervisor:
			if frappe.get_meta("YRP Work Station").has_field("supervisor"):
				self.supervisor = frappe.db.get_value("YRP Work Station", self.work_station, "supervisor") or ""

	def compute_metrics(self):
		max_h = max(int(self.max_hours or 10), 1)
		total_line_out = 0.0
		total_earned = 0.0
		total_avail = 0.0

		for row in self.entries or []:
			hmap = parse_hourly_map(row.hourly_json)
			row.hourly_json = json.dumps(hmap, sort_keys=True)
			# Dynamic hour count: count filled hour slots (even if > 10h, e.g., 15h or 16h!)
			filled_keys = [k for k, v in hmap.items() if v is not None]
			for k in filled_keys:
				try:
					slot = int(str(k).replace("H", "").replace("h", ""))
					if slot > max_h:
						max_h = slot
				except ValueError:
					pass

			hours_worked = float(len(filled_keys))
			total_pcs = round(sum(flt(v) for v in hmap.values()), 1)
			sam = flt(row.sam)
			hr_target = flt(row.hourly_target)
			if hr_target <= 0 and sam > 0:
				hr_target = round(60.0 / sam, 1)
				row.hourly_target = hr_target
			op_cap = flt(row.operator_capacity) or hr_target
			row.operator_capacity = op_cap

			avail_mins = round(hours_worked * 60.0, 2)
			earned_mins = round(total_pcs * sam, 2)
			target_total = round(hr_target * hours_worked, 1)

			row.hours_worked = hours_worked
			row.total_pcs = total_pcs
			row.target_diff = round(total_pcs - target_total, 1)
			row.available_minutes = avail_mins
			row.earned_minutes = earned_mins
			row.efficiency_percent = round((earned_mins / avail_mins) * 100.0, 2) if avail_mins > 0 else 0.0
			row.capacity_efficiency_percent = (
				round((total_pcs / (op_cap * hours_worked)) * 100.0, 2)
				if op_cap > 0 and hours_worked > 0
				else 0.0
			)

			if row.is_last_operation:
				total_line_out += total_pcs
			total_earned += earned_mins
			total_avail += avail_mins

		# Include Line Helpers in line available minutes (same as IE cadre)
		for hrow in self.helpers or []:
			total_avail += round(flt(hrow.hours_worked) * 60.0, 2)

		self.max_hours = max(min(max_h, 24), 1)
		self.total_line_output = round(total_line_out, 1)
		self.total_earned_minutes = round(total_earned, 2)
		self.total_available_minutes = round(total_avail, 2)
		self.line_efficiency_percent = (
			round((total_earned / total_avail) * 100.0, 2) if total_avail > 0 else 0.0
		)

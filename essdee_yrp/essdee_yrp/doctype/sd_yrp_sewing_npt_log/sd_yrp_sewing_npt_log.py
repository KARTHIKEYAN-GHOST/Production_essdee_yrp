from __future__ import annotations

import datetime

import frappe
from frappe.model.document import Document
from frappe.utils import flt, get_time


def _time_to_minutes(val) -> float | None:
	if val is None or val == "":
		return None
	if isinstance(val, datetime.timedelta):
		return val.total_seconds() / 60.0
	t = get_time(val)
	return t.hour * 60.0 + t.minute + t.second / 60.0


def _diff_minutes(start_val, end_val) -> float:
	s = _time_to_minutes(start_val)
	e = _time_to_minutes(end_val)
	if s is None or e is None:
		return 0.0
	diff = e - s
	if diff < 0:
		# Past-midnight shift wrap
		diff += 1440.0
	return round(diff, 2)


class SDYRPSewingNPTLog(Document):
	def validate(self):
		self._populate_defaults()
		self._compute_losses()

	def _populate_defaults(self):
		if self.machine_no and frappe.db.exists("SD YRP Sewing Machine", self.machine_no):
			mach = frappe.db.get_value(
				"SD YRP Sewing Machine",
				self.machine_no,
				["machine_type", "work_station", "supplier"],
				as_dict=True,
			)
			if mach:
				if not self.machine_type and mach.machine_type:
					self.machine_type = mach.machine_type
				if not self.work_station and mach.work_station:
					self.work_station = mach.work_station
				if not self.supplier and mach.supplier:
					self.supplier = mach.supplier
		if self.issue and not self.responsible_department:
			self.responsible_department = (
				frappe.db.get_value("SD YRP NPT Issue", self.issue, "responsible_department") or ""
			)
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
				"YRP Work Order",
				self.work_order,
				["lot", "item", "supplier", "process_cost"],
				as_dict=True,
			)
			if wo:
				if not self.lot and wo.lot:
					self.lot = wo.lot
				if not self.item and wo.item:
					self.item = wo.item
				if not self.supplier and wo.supplier:
					self.supplier = wo.supplier
				if not flt(self.sam):
					wo_sam = (
						frappe.db.get_value("YRP Work Order", self.work_order, "sewing_sam")
						if frappe.get_meta("YRP Work Order").has_field("sewing_sam")
						else 0
					)
					if flt(wo_sam) > 0:
						self.sam = flt(wo_sam)
				if not flt(self.budget_cost) and wo.process_cost:
					price = frappe.db.get_value(
						"YRP Process Cost Value",
						{"parent": wo.process_cost},
						"price",
						order_by="idx asc",
					)
					if flt(price) > 0:
						self.budget_cost = flt(price)
		if self.item and (not flt(self.sam) or not flt(self.budget_cost)):
			ob = frappe.db.get_value(
				"SD YRP Operation Bulletin",
				{"item": self.item, "is_active": 1},
				["total_sam", "total_budget_cost"],
				as_dict=True,
			)
			if ob:
				if not flt(self.sam) and flt(ob.total_sam) > 0:
					self.sam = flt(ob.total_sam)
				if not flt(self.budget_cost) and flt(ob.total_budget_cost) > 0:
					self.budget_cost = flt(ob.total_budget_cost)
		if self.work_station and not flt(self.plan_eff_percent):
			if frappe.get_meta("YRP Work Station").has_field("default_plan_eff_percent"):
				eff = frappe.db.get_value(
					"YRP Work Station", self.work_station, "default_plan_eff_percent"
				)
				if flt(eff) > 0:
					self.plan_eff_percent = flt(eff)
		if not flt(self.plan_eff_percent):
			self.plan_eff_percent = 65.0

	def _compute_losses(self):
		ops = max(int(self.operators_affected or 1), 1)
		self.operators_affected = ops

		dur = _diff_minutes(self.breakdown_time, self.solved_time)
		self.duration_minutes = dur
		self.lost_minutes = round(dur * ops, 2)

		if self.attend_time is not None and self.attend_time != "":
			resp = _diff_minutes(self.breakdown_time, self.attend_time)
			rep = _diff_minutes(self.attend_time, self.solved_time)
			if dur > 0 and (resp > dur + 0.01 or rep > dur + 0.01 or abs((resp + rep) - dur) > 0.5):
				frappe.throw(
					"Attend Time must fall between Breakdown Time and Solved Time.",
					exc=frappe.ValidationError,
				)
			self.response_minutes = resp
			self.repair_minutes = rep
		else:
			self.response_minutes = 0.0
			self.repair_minutes = dur

		sam = flt(self.sam)
		plan_eff = (flt(self.plan_eff_percent) or 65.0) / 100.0
		if sam > 0:
			self.lost_pieces = round((self.lost_minutes / sam) * plan_eff, 2)
		else:
			self.lost_pieces = 0.0
		self.lost_value = round(self.lost_pieces * flt(self.budget_cost), 2)

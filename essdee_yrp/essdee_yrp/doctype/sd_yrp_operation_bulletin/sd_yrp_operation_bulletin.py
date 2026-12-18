from __future__ import annotations

import json

import frappe
from frappe.model.document import Document
from frappe.utils import flt


def _is_manual_machine(machine_type: str | None, manual_map: dict[str, bool] | None = None) -> bool:
	mt = (machine_type or "").strip()
	if not mt:
		return False
	if mt.upper() == "MANUAL" or mt.upper().startswith("MANUAL"):
		return True
	if manual_map is not None:
		return bool(manual_map.get(mt, False))
	if frappe.db.exists("SD YRP Sewing Machine Type", mt):
		return bool(frappe.db.get_value("SD YRP Sewing Machine Type", mt, "is_manual"))
	return False


class SDYRPOperationBulletin(Document):
	def validate(self):
		last_ops = [r for r in (self.operations or []) if r.is_last_operation]
		if len(last_ops) > 1:
			frappe.throw("Only one Last Operation can be selected. Unselect the existing one first.")
		self.compute_metrics()

	def on_update(self):
		if self.is_active:
			self._deactivate_siblings()
			if self.has_value_changed("item"):
				self._clear_ipd_links(exclude_item=self.item)
			self._sync_to_ipd()
		else:
			self._clear_ipd_links()

	def on_trash(self):
		self._clear_ipd_links()

	def compute_metrics(self):
		working_mins = flt(self.working_minutes_per_shift) or 480.0
		plan_eff = (flt(self.plan_efficiency_percent) or 65.0) / 100.0
		target_cpm = flt(self.target_cpm) or 1.9

		total_sam = 0.0
		machine_sam = 0.0
		manual_sam = 0.0
		planned_ops = 0.0
		planned_helpers = 0.0
		total_budget = 0.0
		machine_summary: dict[str, dict[str, float]] = {}

		# Batch-prefetch Sewing Operation defaults & Machine Type manual flags (zero N+1 queries)
		op_rows = self.operations or []
		op_names = list({r.operation_name for r in op_rows if r.operation_name})
		op_meta_map: dict[str, dict] = {}
		if op_names:
			for rec in frappe.get_all(
				"SD YRP Sewing Operation",
				filters={"name": ["in", op_names]},
				fields=["name", "default_machine_type", "default_cycle_time_seconds"],
			):
				op_meta_map[rec["name"]] = rec

		mtype_names = list(
			{
				(r.machine_type or "").strip()
				for r in op_rows
				if (r.machine_type or "").strip()
			}
			| {
				(m.get("default_machine_type") or "").strip()
				for m in op_meta_map.values()
				if (m.get("default_machine_type") or "").strip()
			}
		)
		manual_map: dict[str, bool] = {}
		if mtype_names:
			for rec in frappe.get_all(
				"SD YRP Sewing Machine Type",
				filters={"name": ["in", mtype_names]},
				fields=["name", "is_manual"],
			):
				manual_map[rec["name"]] = bool(rec.get("is_manual"))

		for idx, row in enumerate(op_rows, start=1):
			row.seq_no = row.seq_no or idx

			# Auto-fill default machine type / cycle from SD YRP Sewing Operation master if blank
			if row.operation_name and (not row.machine_type or (flt(row.cycle_time_seconds) <= 0 and flt(row.sam) <= 0)):
				op_meta = op_meta_map.get(row.operation_name)
				if op_meta:
					if not row.machine_type and op_meta.get("default_machine_type"):
						row.machine_type = op_meta["default_machine_type"]
					if (
						flt(row.cycle_time_seconds) <= 0
						and flt(row.sam) <= 0
						and flt(op_meta.get("default_cycle_time_seconds")) > 0
					):
						row.cycle_time_seconds = flt(op_meta["default_cycle_time_seconds"])

			is_manual = _is_manual_machine(row.machine_type, manual_map)
			row.operation_type = "Manual" if is_manual else "Machine"

			cycle = flt(row.cycle_time_seconds)
			sam = flt(row.sam)
			if cycle > 0:
				sam = round(cycle / 60.0, 4)
			elif sam > 0:
				cycle = round(sam * 60.0, 2)

			row.cycle_time_seconds = round(cycle, 2)
			row.sam = round(sam, 4)
			row.target_per_hour = round(60.0 / sam, 1) if sam > 0 else 0.0
			row.planned_sam = round(sam / plan_eff, 4) if plan_eff > 0 and sam > 0 else 0.0
			row.planned_target_per_hour = round(60.0 / row.planned_sam, 1) if row.planned_sam > 0 else 0.0
			# Exact OB Sheet.xlsx Col G formula: Planned SAM * Target CPM
			row.budget_cost = round(row.planned_sam * target_cpm, 4)

			# Single Manpower column (Excel Col K): counts as Helpers when MANUAL, Operators otherwise
			manpower = flt(row.operators_required) or flt(row.helpers_required) or 1.0
			row.operators_required = manpower
			row.helpers_required = manpower if is_manual else 0.0

			total_sam += sam
			if is_manual:
				manual_sam += sam
				planned_helpers += manpower
			else:
				machine_sam += sam
				planned_ops += manpower

			total_budget += row.budget_cost

			mtype = (row.machine_type or ("MANUAL" if is_manual else "GENERAL")).strip()
			bucket = machine_summary.setdefault(mtype, {"count": 0.0, "sam": 0.0, "ops": 0})
			bucket["count"] = round(bucket["count"] + manpower, 2)
			bucket["sam"] = round(bucket["sam"] + sam, 4)
			bucket["ops"] += 1

		self.total_sam = round(total_sam, 4)
		self.machine_sam = round(machine_sam, 4)
		self.manual_sam = round(manual_sam, 4)
		self.planned_operators = round(planned_ops, 2)
		self.planned_helpers = round(planned_helpers, 2)
		self.total_manpower = round(planned_ops + planned_helpers, 2)
		self.total_budget_cost = round(total_budget, 2)

		if self.total_sam > 0 and self.total_manpower > 0:
			shift_target = (self.total_manpower * working_mins * plan_eff) / self.total_sam
			shift_hours = working_mins / 60.0
			self.planned_target_per_shift = round(shift_target, 1)
			self.hourly_target = round(shift_target / shift_hours, 1) if shift_hours > 0 else 0.0
			self.takt_time_seconds = round((working_mins * 60.0) / shift_target, 2) if shift_target > 0 else 0.0
			self.pieces_per_head = round(shift_target / self.total_manpower, 2)
		else:
			self.planned_target_per_shift = 0.0
			self.hourly_target = 0.0
			self.takt_time_seconds = 0.0
			self.pieces_per_head = 0.0

		self.machine_summary_json = json.dumps(machine_summary, sort_keys=True)

	def _deactivate_siblings(self):
		siblings = frappe.get_all(
			"SD YRP Operation Bulletin",
			filters={"item": self.item, "name": ["!=", self.name], "is_active": 1},
			pluck="name",
		)
		for sib in siblings:
			frappe.db.set_value("SD YRP Operation Bulletin", sib, "is_active", 0, update_modified=False)

	def _clear_ipd_links(self, exclude_item: str | None = None):
		"""Clear stale `active_operation_bulletin` pointers on IPDs pointing to this OB."""
		meta = frappe.get_meta("YRP Item Production Detail")
		if not meta.has_field("active_operation_bulletin"):
			return
		filters: dict[str, object] = {"active_operation_bulletin": self.name}
		if exclude_item:
			filters["item"] = ["!=", exclude_item]
		linked_ipds = frappe.get_all("YRP Item Production Detail", filters=filters, pluck="name")
		for ipd_name in linked_ipds:
			frappe.db.set_value(
				"YRP Item Production Detail",
				ipd_name,
				"active_operation_bulletin",
				None,
				update_modified=False,
			)

	def _sync_to_ipd(self):
		"""Silently sync active OB SAM to Stitching IPDs of this Item (IE never needs to pick IPD)."""
		if not self.item:
			return
		ipds = frappe.get_all(
			"YRP Item Production Detail",
			filters={"item": self.item, "stiching_process": "Stitching"},
			pluck="name",
			order_by="modified desc",
		)
		if not ipds:
			ipds = frappe.get_all(
				"YRP Item Production Detail",
				filters={"item": self.item},
				pluck="name",
				order_by="modified desc",
			)
		if not ipds:
			return
		# Store latest IPD silently for reference (in DB and in-memory)
		if self.item_production_detail != ipds[0]:
			self.item_production_detail = ipds[0]
			frappe.db.set_value(
				"SD YRP Operation Bulletin", self.name, "item_production_detail", ipds[0], update_modified=False
			)
		meta = frappe.get_meta("YRP Item Production Detail")
		updates = {}
		if meta.has_field("sewing_sam"):
			updates["sewing_sam"] = self.total_sam
		if meta.has_field("active_operation_bulletin"):
			updates["active_operation_bulletin"] = self.name
		if updates:
			for ipd_name in ipds:
				frappe.db.set_value("YRP Item Production Detail", ipd_name, updates, update_modified=False)

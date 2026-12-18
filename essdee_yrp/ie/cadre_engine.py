"""Pure & Frappe-integrated Sewing Cadre calculation engine.

Implements confirmed payroll & efficiency rules:
  - Available Mins = sd_no_of_shifts * (standard_shift_hours * 60)
  - Actual Wages   = sd_no_of_shifts * effective_shift_rate (never statutory sd_shift_wages)
  - Zero shift rate -> split cleanly into `zero_rate_exceptions` (no fake fallback)
  - Absent / missing HR attendance -> split cleanly into `absent_exceptions`
  - Mid-day line transfers (including past-midnight shifts and NULL manual punches)
    conserve 100% of mandays, available minutes, and wages across line segments
  - Multi-lot / multi-style lines split mandays, avail mins, wages, and overhead
    proportionally by `Output * SAM` (falling back to `Output` if SAM is 0)
  - Source modes: `auto` (IE Hourly if entered for date+line, else HR+Allocation+Plan),
    `hr` (HR+Allocation+Plan only), `ie` (IE Hourly+Checker only)
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from typing import Any

import frappe
from frappe.utils import flt, get_datetime, get_time, getdate

from essdee_yrp.ie.hr_client import HrClientError, fetch_hr_attendance, fetch_hr_employees


def _has_time_value(val) -> bool:
	return val is not None and val != ""


def _time_to_min_of_day(val) -> float | None:
	if val is None or val == "":
		return None
	if isinstance(val, datetime.timedelta):
		return val.total_seconds() / 60.0
	t = get_time(val)
	return t.hour * 60.0 + t.minute + t.second / 60.0


def _dt_to_offset_mins(dt_val, base_date: datetime.date) -> float | None:
	if not dt_val:
		return None
	dt = get_datetime(dt_val)
	base_dt = datetime.datetime.combine(base_date, datetime.time(0, 0))
	return (dt - base_dt).total_seconds() / 60.0


def compute_employee_line_shares(
	allocation_date: str | datetime.date,
	segments: list[dict[str, Any]],
	attendance: dict[str, Any] | None,
	employee_meta: dict[str, Any] | None = None,
	standard_shift_hours: float = 8.0,
) -> dict[str, Any]:
	"""Compute exact line-wise shares for one employee on one date.

	Returns:
	    {
	      "bucket": "rated" | "zero_rate" | "absent",
	      "shares": [
	          {
	              "work_station": str,
	              "proportion": float,
	              "mandays": float,
	              "avail_mins": float,
	              "wages": float,
	              "designation": str,
	              "manpower_agent": str,
	          }
	      ],
	      "total_mandays": float,
	      "total_avail_mins": float,
	      "total_wages": float,
	      "shift_rate": float,
	      "reason": str,
	    }
	"""
	base_date = getdate(allocation_date)
	emp_meta = employee_meta or {}
	std_hrs = flt(standard_shift_hours) or 8.0

	if not segments:
		return {
			"bucket": "absent",
			"shares": [],
			"total_mandays": 0.0,
			"total_avail_mins": 0.0,
			"total_wages": 0.0,
			"shift_rate": 0.0,
			"reason": "No line allocation",
		}

	# Check HR attendance presence & status
	att_status = (attendance.get("status") or "").strip() if attendance else ""
	shifts = flt(attendance.get("sd_no_of_shifts")) if attendance else 0.0
	if not attendance or att_status not in ("Present", "Half Day", "Work From Home") or shifts <= 0:
		ordered_segments = sorted(
			segments,
			key=lambda s: (
				0 if not _has_time_value(s.get("from_time")) else 1,
				_time_to_min_of_day(s.get("from_time")) or 0.0,
			),
		)
		reason = "Missing HR Attendance" if not attendance else f"HR Status: {att_status or 'Absent'} (0 shifts)"
		return {
			"bucket": "absent",
			"shares": [
				{
					"work_station": seg["work_station"],
					"proportion": 1.0 / len(ordered_segments),
					"mandays": 0.0,
					"avail_mins": 0.0,
					"wages": 0.0,
					"designation": seg.get("designation") or emp_meta.get("designation") or "",
					"manpower_agent": seg.get("manpower_agent") or emp_meta.get("manpower_agent") or "Direct",
				}
				for seg in ordered_segments
			],
			"total_mandays": 0.0,
			"total_avail_mins": 0.0,
			"total_wages": 0.0,
			"shift_rate": 0.0,
			"reason": reason,
		}

	# Effective shift rate: Attendance.sd_shift_rate, falling back to Employee.sd_shift_rate
	shift_rate = flt(attendance.get("sd_shift_rate")) or flt(emp_meta.get("sd_shift_rate"))
	total_avail_mins = shifts * std_hrs * 60.0
	total_wages = shifts * shift_rate if shift_rate > 0 else 0.0
	bucket = "rated" if shift_rate > 0 else "zero_rate"

	# Determine attendance window before sorting so past-midnight segments order monotonically
	start_min = _dt_to_offset_mins(attendance.get("in_time"), base_date)
	end_min = _dt_to_offset_mins(attendance.get("out_time"), base_date)
	if start_min is None or end_min is None or end_min <= start_min:
		# Manual HR attendance with NULL in/out time -> synthesize window from 08:30
		start_min = 8.5 * 60.0
		end_min = start_min + total_avail_mins

	def _seg_offset(seg: dict[str, Any]) -> tuple[int, float]:
		if not _has_time_value(seg.get("from_time")):
			return (0, 0.0)
		t_min = _time_to_min_of_day(seg.get("from_time"))
		if t_min is None:
			return (0, 0.0)
		if end_min > 1440.0 and t_min < start_min:
			t_min += 1440.0
		return (1, t_min)

	ordered_segments = sorted(segments, key=_seg_offset)

	# Determine proportions across 1 or more line segments (100% conserved)
	if len(ordered_segments) == 1:
		proportions = [1.0]
	else:
		# Build monotonic boundary list: [start_min, t1, t2, ..., end_min]
		boundaries = [start_min]
		for seg in ordered_segments[1:]:
			has_ft, t_min = _seg_offset(seg)
			if not has_ft:
				boundaries.append(boundaries[-1])
				continue
			clamped = min(max(t_min, boundaries[-1]), end_min)
			boundaries.append(clamped)
		boundaries.append(end_min)

		durations = [max(boundaries[i + 1] - boundaries[i], 0.0) for i in range(len(ordered_segments))]
		total_dur = sum(durations)
		if total_dur > 0:
			proportions = [d / total_dur for d in durations]
		else:
			# Fallback equal split if all transfer timestamps landed outside window
			proportions = [1.0 / len(ordered_segments)] * len(ordered_segments)

	# Aggregate duplicate work_station visits by the same employee on the same day if any
	merged: dict[str, dict[str, Any]] = {}
	for seg, prop in zip(ordered_segments, proportions, strict=True):
		ws = seg["work_station"]
		if ws not in merged:
			merged[ws] = {
				"work_station": ws,
				"proportion": 0.0,
				"mandays": 0.0,
				"avail_mins": 0.0,
				"wages": 0.0,
				"designation": seg.get("designation") or emp_meta.get("designation") or "",
				"manpower_agent": seg.get("manpower_agent") or emp_meta.get("manpower_agent") or "Direct",
			}
		merged[ws]["proportion"] += prop
		merged[ws]["mandays"] += shifts * prop
		merged[ws]["avail_mins"] += total_avail_mins * prop
		merged[ws]["wages"] += total_wages * prop

	shares = list(merged.values())
	return {
		"bucket": bucket,
		"shares": shares,
		"total_mandays": shifts,
		"total_avail_mins": total_avail_mins,
		"total_wages": total_wages,
		"shift_rate": shift_rate,
		"reason": "" if bucket == "rated" else "HR Shift Rate is ₹0 (HR Action Required)",
	}


def split_line_across_styles(
	line_totals: dict[str, float],
	style_outputs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
	"""Proportionally allocate line mandays, avail_mins, wages, overhead, and NPT across 1..N styles.

	Weights by `output * sam` (falling back to `output`, then equal split) so 100% of
	line resources are strictly conserved.
	"""
	if not style_outputs:
		return []
	if len(style_outputs) == 1:
		weights = [1.0]
	else:
		earned_weights = [max(flt(s.get("output")) * flt(s.get("sam")), 0.0) for s in style_outputs]
		if sum(earned_weights) > 0:
			total_w = sum(earned_weights)
			weights = [w / total_w for w in earned_weights]
		else:
			out_weights = [max(flt(s.get("output")), 0.0) for s in style_outputs]
			if sum(out_weights) > 0:
				total_w = sum(out_weights)
				weights = [w / total_w for w in out_weights]
			else:
				weights = [1.0 / len(style_outputs)] * len(style_outputs)

	allocated = []
	for style, w in zip(style_outputs, weights, strict=True):
		row = dict(style)
		for key in (
			"rated_mandays",
			"zero_rate_mandays",
			"avail_mins",
			"wages",
			"overhead",
			"npt_mins",
			"npt_lost_pcs",
			"npt_lost_value",
			"operator_mandays",
			"helper_mandays",
			"checker_mandays",
		):
			row[key] = flt(line_totals.get(key)) * w
		row["allocation_weight"] = w
		allocated.append(row)
	return allocated


def get_cadre_cost_settings(
	supplier: str | None = None,
	on_date: str | None = None,
	settings_doc: Any | None = None,
) -> dict[str, Any]:
	settings = settings_doc or frappe.get_single("SD YRP MRP Settings")
	raw_default_oh = settings.get("default_overhead_per_manday")
	raw_default_cpm = settings.get("default_target_cpm")
	raw_default_npt = settings.get("default_target_npt_percent")
	default_oh = flt(raw_default_oh) if raw_default_oh not in (None, "") else 98.343
	default_cpm = flt(raw_default_cpm) if raw_default_cpm not in (None, "") else 1.9
	default_npt_target = flt(raw_default_npt) if raw_default_npt not in (None, "") else 1.0

	best_specific = None
	best_global = None
	target_date = getdate(on_date) if on_date else None
	for row in settings.get("sewing_cadre_cost_rates") or []:
		if target_date and row.effective_from and getdate(row.effective_from) > target_date:
			continue
		row_eff = getdate(row.effective_from) if row.effective_from else datetime.date.min
		if supplier:
			if row.supplier == supplier:
				if best_specific is None or row_eff > (
					getdate(best_specific.effective_from) if best_specific.effective_from else datetime.date.min
				):
					best_specific = row
			elif not row.supplier:
				if best_global is None or row_eff > (
					getdate(best_global.effective_from) if best_global.effective_from else datetime.date.min
				):
					best_global = row
		else:
			# Global lookup (All Units): never apply a unit-specific rate globally
			if row.supplier:
				continue
			if best_global is None or row_eff > (
				getdate(best_global.effective_from) if best_global.effective_from else datetime.date.min
			):
				best_global = row

	best = best_specific or best_global
	if best:
		return {
			"overhead_per_manday": (
				flt(best.overhead_per_manday)
				if best.overhead_per_manday not in (None, "")
				else default_oh
			),
			"target_cpm": flt(best.target_cpm) if best.target_cpm not in (None, "") else default_cpm,
			"budget_source": best.budget_source or "Work Order Process Cost",
			"target_npt_percent": (
				flt(best.target_npt_percent)
				if best.target_npt_percent not in (None, "")
				else default_npt_target
			),
		}
	return {
		"overhead_per_manday": default_oh,
		"target_cpm": default_cpm,
		"budget_source": "Work Order Process Cost",
		"target_npt_percent": default_npt_target,
	}


def _resolve_sam_and_budget(
	item: str | None,
	work_order: str | None,
	ob_cache: dict[str, dict[str, Any]],
	wo_cache: dict[str, dict[str, Any]],
	budget_source: str = "Work Order Process Cost",
) -> tuple[float, float]:
	sam = 0.0
	budget = 0.0
	wo = wo_cache.get(work_order or "") if work_order else None
	if wo:
		sam = flt(wo.get("sewing_sam"))
		if budget_source == "Work Order Process Cost":
			budget = flt(wo.get("process_cost_price"))
	ob = ob_cache.get(item or "") if item else None
	if ob:
		if sam <= 0:
			sam = flt(ob.get("total_sam"))
		if budget <= 0:
			budget = flt(ob.get("total_budget_cost"))
	if budget <= 0 and wo:
		budget = flt(wo.get("process_cost_price"))
	return sam, budget


def build_cadre_dataset(
	from_date: str,
	to_date: str,
	supplier: str | None = None,
	work_station: str | None = None,
	source: str = "auto",
	hr_employees: list[dict[str, Any]] | None = None,
	hr_attendance: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
	"""Build complete Sewing Cadre dataset across a date range.

	Returns:
	    {
	      "rows": [...],                # Line x Date x Style cadre rows
	      "zero_rate_exceptions": [...],
	      "absent_exceptions": [...],
	      "unallocated_exceptions": [...],
	      "summary": {...},
	      "source": source,
	      "cost_settings": {...},
	    }
	"""
	source = (source or "auto").lower()
	if source not in ("auto", "hr", "ie"):
		source = "auto"

	mrp_settings = frappe.get_single("SD YRP MRP Settings")
	cost_settings_cache: dict[tuple[str | None, str], dict[str, Any]] = {}

	def _cost_settings_for(row_supplier: str | None, row_date: str) -> dict[str, Any]:
		key = (row_supplier or None, row_date)
		if key not in cost_settings_cache:
			cost_settings_cache[key] = get_cadre_cost_settings(
				supplier=row_supplier or None,
				on_date=row_date,
				settings_doc=mrp_settings,
			)
		return cost_settings_cache[key]

	cost_settings = _cost_settings_for(supplier, to_date)

	# 1. Load Work Stations (Stitching) — keep full unit list for transfer splits, filter output via allowed_ws
	ws_fields = ["name", "warehouse", "process_name"]
	ws_meta = frappe.get_meta("YRP Work Station")
	for cf in ("hr_branch", "hr_department", "supervisor", "standard_shift_hours", "default_plan_eff_percent"):
		if ws_meta.has_field(cf):
			ws_fields.append(cf)
	all_workstations = frappe.get_all(
		"YRP Work Station",
		filters={"process_name": "Stitching", "disabled": 0},
		fields=ws_fields,
	)
	all_ws_map = {w["name"]: w for w in all_workstations}
	workstations = list(all_workstations)
	if supplier:
		workstations = [w for w in workstations if w.get("warehouse") == supplier]
	if work_station:
		workstations = [w for w in workstations if w["name"] == work_station]
	ws_map = {w["name"]: w for w in workstations}
	allowed_ws = set(ws_map.keys()) if (work_station or supplier) else set(all_ws_map.keys())

	# 2. Load OB cache & Stitching WO cache
	obs = frappe.get_all(
		"SD YRP Operation Bulletin",
		filters={"is_active": 1},
		fields=["name", "item", "total_sam", "total_budget_cost", "style_name"],
	)
	ob_cache = {o["item"]: o for o in obs if o.get("item")}

	wo_fields = ["name", "supplier", "lot", "item", "planned_quantity", "process_cost", "production_detail"]
	if frappe.get_meta("YRP Work Order").has_field("sewing_sam"):
		wo_fields.append("sewing_sam")
	wo_query_filters: dict[str, Any] = {"process_name": "Stitching", "docstatus": 1}
	if supplier:
		wo_query_filters["supplier"] = supplier
	wos = frappe.get_all("YRP Work Order", filters=wo_query_filters, fields=wo_fields)
	pc_names = list({w["process_cost"] for w in wos if w.get("process_cost")})
	pc_prices: dict[str, float] = {}
	if pc_names:
		for row in frappe.get_all(
			"YRP Process Cost Value",
			filters={"parent": ["in", pc_names]},
			fields=["parent", "price"],
			order_by="idx asc",
		):
			pc_prices.setdefault(row["parent"], flt(row["price"]))
	wo_cache: dict[str, dict[str, Any]] = {}
	for w in wos:
		w["process_cost_price"] = pc_prices.get(w.get("process_cost") or "", 0.0)
		wo_cache[w["name"]] = w

	# 3. Load HR employees & attendance (gracefully handle if HR is unreachable in IE-only mode)
	hr_error = None
	if hr_employees is None or hr_attendance is None:
		try:
			depts = list({w.get("hr_department") for w in workstations if w.get("hr_department")})
			dept_filter = depts[0] if len(depts) == 1 else None
			if hr_employees is None:
				hr_employees = fetch_hr_employees(department=dept_filter, include_inactive=True)
			if hr_attendance is None:
				hr_attendance = fetch_hr_attendance(from_date, to_date, department=dept_filter)
		except HrClientError as exc:
			hr_error = str(exc)
			hr_employees = hr_employees or []
			hr_attendance = hr_attendance or []

	emp_map = {e["name"]: e for e in (hr_employees or [])}
	att_map: dict[tuple[str, str], dict[str, Any]] = {}
	att_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
	for att in hr_attendance or []:
		d_str = str(att.get("attendance_date"))
		att_map[(d_str, att["employee"])] = att
		att_by_date[d_str].append(att)

	# 4. Load Daily Sewing Allocations
	alloc_filters: dict[str, Any] = {"allocation_date": ["between", [from_date, to_date]]}
	if supplier:
		alloc_filters["supplier"] = supplier
	alloc_docs = frappe.get_all(
		"SD YRP Daily Sewing Allocation",
		filters=alloc_filters,
		fields=["name", "allocation_date", "supplier", "hr_branch", "hr_department"],
	)
	alloc_items_by_date_emp: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
	allocated_emps_by_date: dict[str, set[str]] = defaultdict(set)
	alloc_supplier_by_date_ws: dict[tuple[str, str], str] = {}
	if alloc_docs:
		alloc_parent_map = {d["name"]: d for d in alloc_docs}
		items = frappe.get_all(
			"SD YRP Daily Sewing Allocation Item",
			filters={"parent": ["in", list(alloc_parent_map.keys())]},
			fields=["parent", "employee", "employee_name", "designation", "manpower_agent", "work_station", "from_time"],
			order_by="idx asc",
		)
		for it in items:
			parent = alloc_parent_map[it["parent"]]
			d_str = str(parent["allocation_date"])
			# Keep ALL line segments for the employee so mid-day transfers split accurately before filtering
			alloc_items_by_date_emp[(d_str, it["employee"])].append(it)
			allocated_emps_by_date[d_str].add(it["employee"])
			alloc_supplier_by_date_ws[(d_str, it["work_station"])] = parent["supplier"]

	# 5. Load IE Hourly Operator Entries & Checker Entries
	ie_filters: dict[str, Any] = {"entry_date": ["between", [from_date, to_date]]}
	if supplier:
		ie_filters["supplier"] = supplier
	if work_station:
		ie_filters["work_station"] = work_station
	ie_docs = frappe.get_all(
		"SD YRP Hourly Operator Entry",
		filters=ie_filters,
		fields=[
			"name",
			"entry_date",
			"supplier",
			"work_station",
			"work_order",
			"lot",
			"item",
			"supervisor",
			"total_line_output",
			"total_earned_minutes",
			"total_available_minutes",
		],
	)
	ie_by_date_ws: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
	ie_rows_by_parent: dict[str, list[dict[str, Any]]] = defaultdict(list)
	ie_helpers_by_parent: dict[str, list[dict[str, Any]]] = defaultdict(list)
	if ie_docs:
		ie_names = [d["name"] for d in ie_docs]
		for d in ie_docs:
			ie_by_date_ws[(str(d["entry_date"]), d["work_station"])].append(d)
		for r in frappe.get_all(
			"SD YRP Hourly Operator Entry Item",
			filters={"parent": ["in", ie_names]},
			fields=[
				"parent",
				"employee",
				"employee_name",
				"designation",
				"manpower_agent",
				"operation_name",
				"sam",
				"is_last_operation",
				"hours_worked",
				"total_pcs",
				"available_minutes",
				"earned_minutes",
			],
		):
			ie_rows_by_parent[r["parent"]].append(r)
		for h in frappe.get_all(
			"SD YRP Hourly Helper Item",
			filters={"parent": ["in", ie_names]},
			fields=["parent", "employee", "employee_name", "manpower_agent", "hours_worked"],
		):
			ie_helpers_by_parent[h["parent"]].append(h)

	# Load Checker Entries (for Checking Output & Checker hours in IE mode)
	chk_docs = frappe.get_all(
		"SD YRP Checker Performance Entry",
		filters={"entry_date": ["between", [from_date, to_date]], **({"supplier": supplier} if supplier else {})},
		fields=["name", "entry_date", "supplier", "work_station"],
	)
	chk_by_date_ws: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
	if chk_docs:
		chk_parent_map = {d["name"]: d for d in chk_docs}
		for r in frappe.get_all(
			"SD YRP Checker Performance Item",
			filters={"parent": ["in", list(chk_parent_map.keys())]},
			fields=[
				"parent",
				"checker",
				"checker_name",
				"work_station",
				"work_order",
				"lot",
				"item",
				"working_hours",
				"total_checked_qty",
				"pass_qty",
			],
		):
			parent = chk_parent_map[r["parent"]]
			ws = r.get("work_station") or parent.get("work_station") or ""
			if work_station and ws != work_station:
				continue
			chk_by_date_ws[(str(parent["entry_date"]), ws)].append(r)

	# 6. Load Sewing Plan Entry Detail outputs (HR / Plan output source)
	line_output_type = mrp_settings.get("sewing_line_output_type") or "Line Output"
	sp_entries = frappe.db.sql(
		"""
		SELECT
			d.entry_date,
			d.work_station,
			d.input_type,
			sp.supplier,
			sp.work_order,
			sp.lot,
			sp.item,
			SUM(c.quantity) AS qty
		FROM `tabSD YRP Sewing Plan Entry Detail` d
		JOIN `tabSD YRP Sewing Plan` sp ON sp.name = d.sewing_plan
		JOIN `tabSD YRP Sewing Plan Detail` c ON c.parent = d.name
		WHERE d.entry_date BETWEEN %(from_date)s AND %(to_date)s
		  AND d.work_station IS NOT NULL AND d.work_station != ''
		  {supplier_cond}
		  {ws_cond}
		GROUP BY d.entry_date, d.work_station, d.input_type, sp.supplier, sp.work_order, sp.lot, sp.item
		""".format(
			supplier_cond="AND sp.supplier = %(supplier)s" if supplier else "",
			ws_cond="AND d.work_station = %(work_station)s" if work_station else "",
		),
		{"from_date": from_date, "to_date": to_date, "supplier": supplier, "work_station": work_station},
		as_dict=True,
	)
	plan_outputs_by_date_ws: dict[tuple[str, str], dict[tuple[str, str, str], dict[str, Any]]] = defaultdict(dict)
	for row in sp_entries:
		key = (str(row["entry_date"]), row["work_station"])
		skey = (row.get("work_order") or "", row.get("lot") or "", row.get("item") or "")
		bucket = plan_outputs_by_date_ws[key].setdefault(
			skey,
			{
				"supplier": row.get("supplier") or "",
				"work_order": row.get("work_order") or "",
				"lot": row.get("lot") or "",
				"item": row.get("item") or "",
				"output": 0.0,
				"checking_output": 0.0,
				"aql_output": 0.0,
				"input_qty": 0.0,
			},
		)
		it = (row.get("input_type") or "").strip()
		if it == line_output_type:
			bucket["output"] += flt(row["qty"])
		elif "Check" in it:
			bucket["checking_output"] += flt(row["qty"])
		elif "AQL" in it:
			bucket["aql_output"] += flt(row["qty"])
		elif "Input" in it:
			bucket["input_qty"] += flt(row["qty"])

	# 7. Load NPT Logs per (date, work_station)
	npt_filters: dict[str, Any] = {"npt_date": ["between", [from_date, to_date]]}
	if supplier:
		npt_filters["supplier"] = supplier
	if work_station:
		npt_filters["work_station"] = work_station
	npt_by_date_ws: dict[tuple[str, str], dict[str, float]] = defaultdict(
		lambda: {"npt_mins": 0.0, "npt_lost_pcs": 0.0, "npt_lost_value": 0.0, "npt_incidents": 0}
	)
	for n in frappe.get_all(
		"SD YRP Sewing NPT Log",
		filters=npt_filters,
		fields=["npt_date", "work_station", "lost_minutes", "lost_pieces", "lost_value"],
	):
		nkey = (str(n["npt_date"]), n["work_station"])
		npt_by_date_ws[nkey]["npt_mins"] += flt(n["lost_minutes"])
		npt_by_date_ws[nkey]["npt_lost_pcs"] += flt(n["lost_pieces"])
		npt_by_date_ws[nkey]["npt_lost_value"] += flt(n["lost_value"])
		npt_by_date_ws[nkey]["npt_incidents"] += 1

	# 8. Compute HR Allocation Line Buckets + HR Action Exceptions
	hr_line_totals: dict[tuple[str, str], dict[str, float]] = defaultdict(
		lambda: {
			"rated_mandays": 0.0,
			"zero_rate_mandays": 0.0,
			"avail_mins": 0.0,
			"wages": 0.0,
			"operator_mandays": 0.0,
			"helper_mandays": 0.0,
			"checker_mandays": 0.0,
			"headcount_rated": 0.0,
			"headcount_zero_rate": 0.0,
		}
	)
	zero_rate_exceptions: list[dict[str, Any]] = []
	absent_exceptions: list[dict[str, Any]] = []

	for (d_str, emp_id), segs in alloc_items_by_date_emp.items():
		emp_meta = emp_map.get(emp_id, {})
		att = att_map.get((d_str, emp_id))
		first_ws = all_ws_map.get(segs[0]["work_station"], {})
		std_hrs = flt(first_ws.get("standard_shift_hours")) or 8.0
		res = compute_employee_line_shares(
			allocation_date=d_str,
			segments=segs,
			attendance=att,
			employee_meta=emp_meta,
			standard_shift_hours=std_hrs,
		)
		emp_name = segs[0].get("employee_name") or emp_meta.get("employee_name") or emp_id
		desig = (segs[0].get("designation") or emp_meta.get("designation") or "").upper()
		agent = segs[0].get("manpower_agent") or emp_meta.get("manpower_agent") or "Direct"
		touches_allowed_ws = (not work_station) or any(s["work_station"] in allowed_ws for s in segs)

		if res["bucket"] == "absent":
			if source != "ie" and touches_allowed_ws:
				absent_exceptions.append(
					{
						"date": d_str,
						"employee": emp_id,
						"employee_name": emp_name,
						"designation": desig,
						"manpower_agent": agent,
						"work_stations": ", ".join(dict.fromkeys(s["work_station"] for s in segs)),
						"reason": res["reason"],
					}
				)
			continue

		if res["bucket"] == "zero_rate" and source != "ie" and touches_allowed_ws:
			scoped_shares = (
				[sh for sh in res["shares"] if sh["work_station"] in allowed_ws]
				if work_station
				else res["shares"]
			)
			zero_rate_exceptions.append(
				{
					"date": d_str,
					"employee": emp_id,
					"employee_name": emp_name,
					"designation": desig,
					"manpower_agent": agent,
					"work_stations": ", ".join(dict.fromkeys(sh["work_station"] for sh in scoped_shares)),
					"mandays": round(sum(sh["mandays"] for sh in scoped_shares), 2),
					"avail_mins": round(sum(sh["avail_mins"] for sh in scoped_shares), 1),
					"reason": res["reason"],
				}
			)

		for sh in res["shares"]:
			if work_station and sh["work_station"] not in allowed_ws:
				continue
			lkey = (d_str, sh["work_station"])
			lt = hr_line_totals[lkey]
			lt["avail_mins"] += sh["avail_mins"]
			if res["bucket"] == "rated":
				lt["rated_mandays"] += sh["mandays"]
				lt["wages"] += sh["wages"]
				lt["headcount_rated"] += sh["proportion"]
			else:
				lt["zero_rate_mandays"] += sh["mandays"]
				lt["headcount_zero_rate"] += sh["proportion"]

			if "HELPER" in desig:
				lt["helper_mandays"] += sh["mandays"]
			elif "CHECKER" in desig:
				lt["checker_mandays"] += sh["mandays"]
			elif "SUPERVISOR" not in desig:
				lt["operator_mandays"] += sh["mandays"]

	# Unallocated HR Present employees (present in HR Sewing dept for that date, not in any unit allocation)
	unallocated_exceptions: list[dict[str, Any]] = []
	if source != "ie":
		active_branches = {w.get("hr_branch") for w in workstations if w.get("hr_branch")}
		active_depts = {w.get("hr_department") for w in workstations if w.get("hr_department")}
		for d_str, alloc_emp_set in allocated_emps_by_date.items():
			for att in att_by_date.get(d_str, []):
				emp_id = att["employee"]
				if emp_id in alloc_emp_set:
					continue
				if (att.get("status") or "") not in ("Present", "Half Day") or flt(att.get("sd_no_of_shifts")) <= 0:
					continue
				em = emp_map.get(emp_id, {})
				if active_branches and em.get("branch") and em.get("branch") not in active_branches:
					continue
				if active_depts and em.get("department") and em.get("department") not in active_depts:
					continue
				if "SUPERVISOR" in (em.get("designation") or "").upper():
					continue
				unallocated_exceptions.append(
					{
						"date": d_str,
						"employee": emp_id,
						"employee_name": att.get("employee_name") or em.get("employee_name") or emp_id,
						"designation": em.get("designation") or "",
						"manpower_agent": em.get("manpower_agent") or "Direct",
						"mandays": round(flt(att.get("sd_no_of_shifts")), 2),
						"shift_rate": round(flt(att.get("sd_shift_rate")) or flt(em.get("sd_shift_rate")), 2),
					}
				)

	# 9. Union all active (date, work_station) keys and compute Cadre Rows
	all_keys = set(hr_line_totals.keys()) | set(plan_outputs_by_date_ws.keys()) | set(ie_by_date_ws.keys())
	cadre_rows: list[dict[str, Any]] = []

	for d_str, ws in sorted(all_keys):
		if allowed_ws and ws not in allowed_ws:
			continue
		ws_info = ws_map.get(ws) or all_ws_map.get(ws, {})
		std_hrs = flt(ws_info.get("standard_shift_hours")) or 8.0
		plan_eff_pct = flt(ws_info.get("default_plan_eff_percent")) or 65.0
		npt = npt_by_date_ws.get((d_str, ws), {"npt_mins": 0.0, "npt_lost_pcs": 0.0, "npt_lost_value": 0.0, "npt_incidents": 0})
		row_supplier = alloc_supplier_by_date_ws.get((d_str, ws)) or ws_info.get("warehouse") or supplier
		row_cost_settings = _cost_settings_for(row_supplier, d_str)
		overhead_per_md = row_cost_settings["overhead_per_manday"]
		budget_source = row_cost_settings["budget_source"]

		has_ie = bool(ie_by_date_ws.get((d_str, ws)))
		use_ie = (source == "ie") or (source == "auto" and has_ie)
		if source == "ie" and not has_ie:
			continue

		if use_ie:
			ie_entries = ie_by_date_ws[(d_str, ws)]
			# Build line totals from IE Hourly + Checker entries + HR shift rates
			line_totals = {
				"rated_mandays": 0.0,
				"zero_rate_mandays": 0.0,
				"avail_mins": 0.0,
				"wages": 0.0,
				"overhead": 0.0,
				"npt_mins": npt["npt_mins"],
				"npt_lost_pcs": npt["npt_lost_pcs"],
				"npt_lost_value": npt["npt_lost_value"],
				"operator_mandays": 0.0,
				"helper_mandays": 0.0,
				"checker_mandays": 0.0,
			}
			style_list: list[dict[str, Any]] = []

			for doc in ie_entries:
				op_rows = ie_rows_by_parent.get(doc["name"], [])
				helper_rows = ie_helpers_by_parent.get(doc["name"], [])
				for r in op_rows:
					hrs = flt(r["hours_worked"])
					md = hrs / std_hrs if std_hrs > 0 else 0.0
					emp_id = r["employee"]
					att = att_map.get((d_str, emp_id))
					em = emp_map.get(emp_id, {})
					rate = flt(att.get("sd_shift_rate")) if att else 0.0
					if rate <= 0:
						rate = flt(em.get("sd_shift_rate"))
					line_totals["avail_mins"] += hrs * 60.0
					line_totals["operator_mandays"] += md
					if rate > 0:
						line_totals["rated_mandays"] += md
						line_totals["wages"] += md * rate
					else:
						line_totals["zero_rate_mandays"] += md
				for h in helper_rows:
					hrs = flt(h["hours_worked"])
					md = hrs / std_hrs if std_hrs > 0 else 0.0
					emp_id = h["employee"]
					att = att_map.get((d_str, emp_id))
					em = emp_map.get(emp_id, {})
					rate = flt(att.get("sd_shift_rate")) if att else 0.0
					if rate <= 0:
						rate = flt(em.get("sd_shift_rate"))
					line_totals["avail_mins"] += hrs * 60.0
					line_totals["helper_mandays"] += md
					if rate > 0:
						line_totals["rated_mandays"] += md
						line_totals["wages"] += md * rate
					else:
						line_totals["zero_rate_mandays"] += md

				doc_sup = doc.get("supplier") or row_supplier or ""
				doc_cs = _cost_settings_for(doc_sup, d_str)
				sam, budget = _resolve_sam_and_budget(
					doc.get("item"), doc.get("work_order"), ob_cache, wo_cache, doc_cs["budget_source"]
				)
				style_list.append(
					{
						"date": d_str,
						"supplier": doc_sup,
						"work_station": ws,
						"supervisor": doc.get("supervisor") or ws_info.get("supervisor") or "",
						"work_order": doc.get("work_order") or "",
						"lot": doc.get("lot") or "",
						"item": doc.get("item") or "",
						"output": flt(doc.get("total_line_output")),
						"checking_output": 0.0,
						"sam": sam,
						"budget_cost": budget,
						"data_source": "IE Hourly",
					}
				)

			# Allocate each checker row's checked qty ONCE across matching styles (never double-count!)
			line_checkers = chk_by_date_ws.get((d_str, ws), [])
			for c in line_checkers:
				chk_qty = flt(c.get("total_checked_qty"))
				if chk_qty > 0 and style_list:
					c_lot = (c.get("lot") or "").strip()
					c_item = (c.get("item") or "").strip()
					targets = []
					if c_lot:
						targets = [s for s in style_list if s["lot"] == c_lot]
					if not targets and c_item:
						targets = [s for s in style_list if s["item"] == c_item]
					if not targets:
						targets = style_list
					tot_t_out = sum(max(flt(s["output"]), 0.0) for s in targets)
					for s in targets:
						share = (max(flt(s["output"]), 0.0) / tot_t_out) if tot_t_out > 0 else (1.0 / len(targets))
						s["checking_output"] += chk_qty * share

			# Include checkers on this line in mandays/wages
			for c in line_checkers:
				hrs = flt(c.get("working_hours"))
				md = hrs / std_hrs if std_hrs > 0 else 0.0
				emp_id = c["checker"]
				att = att_map.get((d_str, emp_id))
				em = emp_map.get(emp_id, {})
				rate = (flt(att.get("sd_shift_rate")) if att else 0.0) or flt(em.get("sd_shift_rate"))
				line_totals["avail_mins"] += hrs * 60.0
				line_totals["checker_mandays"] += md
				if rate > 0:
					line_totals["rated_mandays"] += md
					line_totals["wages"] += md * rate
				else:
					line_totals["zero_rate_mandays"] += md

			line_totals["overhead"] = (line_totals["rated_mandays"] + line_totals["zero_rate_mandays"]) * overhead_per_md
			split_rows = split_line_across_styles(line_totals, style_list)
			for sr in split_rows:
				sr["checking_output"] = round(flt(sr["checking_output"]), 1)
		else:
			# HR + Line Allocation + Sewing Plan Entry Detail
			lt_raw = hr_line_totals.get((d_str, ws), {})
			total_md = flt(lt_raw.get("rated_mandays")) + flt(lt_raw.get("zero_rate_mandays"))
			line_totals = {
				"rated_mandays": flt(lt_raw.get("rated_mandays")),
				"zero_rate_mandays": flt(lt_raw.get("zero_rate_mandays")),
				"avail_mins": flt(lt_raw.get("avail_mins")),
				"wages": flt(lt_raw.get("wages")),
				"overhead": total_md * overhead_per_md,
				"npt_mins": npt["npt_mins"],
				"npt_lost_pcs": npt["npt_lost_pcs"],
				"npt_lost_value": npt["npt_lost_value"],
				"operator_mandays": flt(lt_raw.get("operator_mandays")),
				"helper_mandays": flt(lt_raw.get("helper_mandays")),
				"checker_mandays": flt(lt_raw.get("checker_mandays")),
			}
			raw_styles = list(plan_outputs_by_date_ws.get((d_str, ws), {}).values())
			if not raw_styles:
				if total_md <= 0:
					continue
				raw_styles = [
					{
						"supplier": alloc_supplier_by_date_ws.get((d_str, ws)) or ws_info.get("warehouse") or "",
						"work_order": "",
						"lot": "",
						"item": "(No Output Logged)",
						"output": 0.0,
						"checking_output": 0.0,
					}
				]
			style_list = []
			for st in raw_styles:
				sam, budget = _resolve_sam_and_budget(
					st.get("item"), st.get("work_order"), ob_cache, wo_cache, budget_source
				)
				style_list.append(
					{
						"date": d_str,
						"supplier": st.get("supplier") or alloc_supplier_by_date_ws.get((d_str, ws)) or ws_info.get("warehouse") or "",
						"work_station": ws,
						"supervisor": ws_info.get("supervisor") or "",
						"work_order": st.get("work_order") or "",
						"lot": st.get("lot") or "",
						"item": st.get("item") or "",
						"output": flt(st.get("output")),
						"checking_output": flt(st.get("checking_output")),
						"sam": sam,
						"budget_cost": budget,
						"data_source": "HR + Plan",
					}
				)
			split_rows = split_line_across_styles(line_totals, style_list)

		for row in split_rows:
			out = flt(row["output"])
			sam = flt(row["sam"])
			avail = flt(row["avail_mins"])
			npt_m = flt(row["npt_mins"])
			on_std = max(avail - npt_m, 0.0)
			earned = out * sam
			total_md = flt(row["rated_mandays"]) + flt(row["zero_rate_mandays"])
			wages = flt(row["wages"])
			overhead = flt(row["overhead"])
			total_cost = wages + overhead
			budget = flt(row["budget_cost"])
			budget_val = out * budget
			pnl = budget_val - total_cost

			row["total_mandays"] = round(total_md, 2)
			row["rated_mandays"] = round(flt(row["rated_mandays"]), 2)
			row["zero_rate_mandays"] = round(flt(row["zero_rate_mandays"]), 2)
			row["operator_mandays"] = round(flt(row["operator_mandays"]), 2)
			row["helper_mandays"] = round(flt(row["helper_mandays"]), 2)
			row["checker_mandays"] = round(flt(row["checker_mandays"]), 2)
			row["avail_mins"] = round(avail, 1)
			row["npt_mins"] = round(npt_m, 1)
			row["on_std_mins"] = round(on_std, 1)
			row["earned_mins"] = round(earned, 1)
			row["npt_percent"] = round((npt_m / avail) * 100.0, 2) if avail > 0 else 0.0
			row["gross_eff_percent"] = round((earned / avail) * 100.0, 1) if avail > 0 else 0.0
			row["net_eff_percent"] = round((earned / on_std) * 100.0, 1) if on_std > 0 else 0.0
			row["plan_eff_percent"] = plan_eff_pct
			row["plan_target"] = round(((avail * (plan_eff_pct / 100.0)) / sam), 0) if sam > 0 else 0.0
			row["pcs_per_head"] = round(out / total_md, 1) if total_md > 0 else 0.0
			row["wages"] = round(wages, 2)
			row["overhead"] = round(overhead, 2)
			row["total_cost"] = round(total_cost, 2)
			row["cost_per_pc_wo_oh"] = round(wages / out, 2) if out > 0 else 0.0
			row["cost_per_pc_with_oh"] = round(total_cost / out, 2) if out > 0 else 0.0
			row["budget_value"] = round(budget_val, 2)
			row["pnl"] = round(pnl, 2)
			row["npt_lost_pcs"] = round(flt(row["npt_lost_pcs"]), 1)
			row["npt_lost_value"] = round(flt(row["npt_lost_value"]), 2)
			cadre_rows.append(row)

	# Summary KPIs
	tot_out = sum(r["output"] for r in cadre_rows)
	tot_chk = sum(r["checking_output"] for r in cadre_rows)
	tot_md = sum(r["total_mandays"] for r in cadre_rows)
	tot_rated_md = sum(r["rated_mandays"] for r in cadre_rows)
	tot_zero_md = sum(r["zero_rate_mandays"] for r in cadre_rows)
	tot_avail = sum(r["avail_mins"] for r in cadre_rows)
	tot_npt = sum(r["npt_mins"] for r in cadre_rows)
	tot_on_std = max(tot_avail - tot_npt, 0.0)
	tot_earned = sum(r["earned_mins"] for r in cadre_rows)
	tot_wages = sum(r["wages"] for r in cadre_rows)
	tot_oh = sum(r["overhead"] for r in cadre_rows)
	tot_cost = tot_wages + tot_oh
	tot_budget_val = sum(r["budget_value"] for r in cadre_rows)
	tot_pnl = tot_budget_val - tot_cost

	summary = {
		"total_output": round(tot_out, 0),
		"total_checking_output": round(tot_chk, 0),
		"total_mandays": round(tot_md, 2),
		"rated_mandays": round(tot_rated_md, 2),
		"zero_rate_mandays": round(tot_zero_md, 2),
		"total_avail_mins": round(tot_avail, 1),
		"total_npt_mins": round(tot_npt, 1),
		"total_earned_mins": round(tot_earned, 1),
		"npt_percent": round((tot_npt / tot_avail) * 100.0, 2) if tot_avail > 0 else 0.0,
		"gross_eff_percent": round((tot_earned / tot_avail) * 100.0, 1) if tot_avail > 0 else 0.0,
		"net_eff_percent": round((tot_earned / tot_on_std) * 100.0, 1) if tot_on_std > 0 else 0.0,
		"pcs_per_head": round(tot_out / tot_md, 1) if tot_md > 0 else 0.0,
		"total_wages": round(tot_wages, 2),
		"total_overhead": round(tot_oh, 2),
		"total_cost": round(tot_cost, 2),
		"cost_per_pc_wo_oh": round(tot_wages / tot_out, 2) if tot_out > 0 else 0.0,
		"cost_per_pc_with_oh": round(tot_cost / tot_out, 2) if tot_out > 0 else 0.0,
		"total_budget_value": round(tot_budget_val, 2),
		"avg_budget_per_pc": round(tot_budget_val / tot_out, 2) if tot_out > 0 else 0.0,
		"total_pnl": round(tot_pnl, 2),
		"zero_rate_count": len(zero_rate_exceptions),
		"absent_count": len(absent_exceptions),
		"unallocated_count": len(unallocated_exceptions),
		"hr_error": hr_error,
	}

	return {
		"rows": cadre_rows,
		"zero_rate_exceptions": zero_rate_exceptions,
		"absent_exceptions": absent_exceptions,
		"unallocated_exceptions": unallocated_exceptions,
		"summary": summary,
		"source": source,
		"cost_settings": cost_settings,
		"_hr_employees": hr_employees or [],
		"_hr_attendance": hr_attendance or [],
		"_ws_map": all_ws_map,
	}

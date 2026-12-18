"""Whitelisted backend APIs for the `/web/ie` Industrial Engineering workspace."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from essdee_yrp.ie.hr_client import HrClientError, fetch_hr_employees, sanitize_hr_employee_for_ui

IE_OPERATIONAL_DOCTYPES = (
	"SD YRP Operation Bulletin",
	"SD YRP Daily Sewing Allocation",
	"SD YRP Hourly Operator Entry",
	"SD YRP Checker Performance Entry",
	"SD YRP Sewing NPT Log",
)

IE_REPORT_DOCTYPES: dict[str, tuple[str, ...]] = {
	"daily_cadre": ("SD YRP Operation Bulletin", "SD YRP Daily Sewing Allocation"),
	"weekly_dashboard": ("SD YRP Operation Bulletin", "SD YRP Daily Sewing Allocation"),
	"wo_target_vs_actual": ("SD YRP Operation Bulletin", "SD YRP Daily Sewing Allocation"),
	"monthly_summary": ("SD YRP Operation Bulletin", "SD YRP Daily Sewing Allocation"),
	"article_cost_analysis": ("SD YRP Operation Bulletin", "SD YRP Daily Sewing Allocation"),
	"npt_analytics": ("SD YRP Sewing NPT Log",),
	"hourly_production": ("SD YRP Hourly Operator Entry",),
	"operator_performance": ("SD YRP Hourly Operator Entry",),
	"checker_performance": ("SD YRP Checker Performance Entry",),
	"workstation_unit_audit": ("SD YRP Daily Sewing Allocation", "SD YRP Hourly Operator Entry"),
}


def has_ie_report_permission(report_key: str) -> bool:
	doctypes = IE_REPORT_DOCTYPES.get(report_key)
	if not doctypes:
		return False
	return all(
		frappe.has_permission(dt, "read") and frappe.has_permission(dt, "report")
		for dt in doctypes
	)


def _format_hhmm(val: Any) -> str:
	"""Format a Frappe Time / timedelta / HH:MM[:SS] string safely as zero-padded HH:MM."""
	if val is None or val == "":
		return ""
	if isinstance(val, timedelta):
		total_mins = int(val.total_seconds() // 60) % (24 * 60)
		return f"{total_mins // 60:02d}:{total_mins % 60:02d}"
	s = str(val).strip()
	if not s:
		return ""
	parts = s.split(":")
	if len(parts) >= 2:
		try:
			return f"{int(parts[0]) % 24:02d}:{int(parts[1]) % 60:02d}"
		except ValueError:
			pass
	return s[:5]


def _normalize_time_for_db(val: Any) -> str | None:
	"""Normalize HH:MM / HH:MM:SS into HH:MM:00 for Frappe Time fields."""
	if val is None or val == "":
		return None
	hhmm = _format_hhmm(val)
	if not hhmm:
		return None
	return f"{hhmm}:00" if len(hhmm) == 5 else hhmm


def _parse_json(val):
	if isinstance(val, str):
		try:
			return json.loads(val)
		except json.JSONDecodeError:
			frappe.throw(_("Invalid JSON payload."), exc=frappe.ValidationError)
	return val


@frappe.whitelist()
def get_ie_capabilities() -> dict[str, Any]:
	"""Return workspace permissions, per-report capabilities, and card counts for `/web/ie`."""
	section_map = {
		"ob": ("OB Detail", "SD YRP Operation Bulletin"),
		"line_allocation": ("Line Allocation", "SD YRP Daily Sewing Allocation"),
		"hourly": ("IE Hourly Entry", "SD YRP Hourly Operator Entry"),
		"npt": ("NPT Entry", "SD YRP Sewing NPT Log"),
	}
	sections: dict[str, dict[str, Any]] = {}
	for key, (label, dt) in section_map.items():
		sections[key] = {
			"label": _(label),
			"doctype": dt,
			"can_read": bool(frappe.has_permission(dt, "read")),
			"can_create": bool(frappe.has_permission(dt, "create")),
			"can_write": bool(frappe.has_permission(dt, "write")),
			"can_delete": bool(frappe.has_permission(dt, "delete")),
			"can_report": bool(frappe.has_permission(dt, "report")),
		}

	# Include Checker permissions alongside hourly entry
	sections["checker"] = {
		"label": _("Checker & AQL Detail"),
		"doctype": "SD YRP Checker Performance Entry",
		"can_read": bool(frappe.has_permission("SD YRP Checker Performance Entry", "read")),
		"can_create": bool(frappe.has_permission("SD YRP Checker Performance Entry", "create")),
		"can_write": bool(frappe.has_permission("SD YRP Checker Performance Entry", "write")),
		"can_delete": bool(frappe.has_permission("SD YRP Checker Performance Entry", "delete")),
		"can_report": bool(frappe.has_permission("SD YRP Checker Performance Entry", "report")),
	}
	# Hourly section is accessible if user can read either Operator Hourly or Checker entries
	if not sections["hourly"]["can_read"] and sections["checker"]["can_read"]:
		sections["hourly"]["can_read"] = True

	reports: dict[str, dict[str, Any]] = {}
	for rkey in IE_REPORT_DOCTYPES:
		can_read_report = has_ie_report_permission(rkey)
		reports[rkey] = {"can_read": can_read_report, "can_report": can_read_report}

	readable_reports = sum(1 for r in reports.values() if r["can_read"])
	sections["reports"] = {
		"label": _("Reports"),
		"doctype": "SD YRP Operation Bulletin",
		"can_read": readable_reports > 0,
		"can_create": False,
		"can_write": False,
		"can_delete": False,
		"can_report": readable_reports > 0,
	}

	# Only compute live counts for sections this user can read
	counts: dict[str, int] = {}
	if sections["ob"]["can_read"]:
		counts["ob"] = frappe.db.count("SD YRP Operation Bulletin", {"is_active": 1})
	if sections["line_allocation"]["can_read"]:
		counts["line_allocation"] = frappe.db.count("SD YRP Daily Sewing Allocation")
	if sections["hourly"]["can_read"]:
		h_count = (
			frappe.db.count("SD YRP Hourly Operator Entry")
			if frappe.has_permission("SD YRP Hourly Operator Entry", "read")
			else 0
		)
		c_count = (
			frappe.db.count("SD YRP Checker Performance Entry")
			if sections["checker"]["can_read"]
			else 0
		)
		counts["hourly"] = h_count + c_count
	if sections["npt"]["can_read"]:
		counts["npt"] = frappe.db.count("SD YRP Sewing NPT Log")
	if readable_reports > 0:
		counts["reports"] = readable_reports

	return {
		"sections": sections,
		"reports": reports,
		"counts": counts,
		"can_configure_workstations": bool(frappe.has_permission("YRP Work Station", "write")),
	}


@frappe.whitelist()
def get_ie_reference_options() -> dict[str, Any]:
	"""Return Stitching Work Stations, Suppliers, Items, IPDs, Stitching WOs, Lots, and NPT Issues."""
	if not any(frappe.has_permission(dt, "read") for dt in IE_OPERATIONAL_DOCTYPES):
		frappe.throw(_("Not permitted to access Sewing IE reference options."), frappe.PermissionError)

	ws_fields = ["name", "warehouse", "process_name", "minutes_available"]
	ws_meta = frappe.get_meta("YRP Work Station")
	for cf in ("hr_branch", "hr_department", "supervisor", "standard_shift_hours", "default_plan_eff_percent"):
		if ws_meta.has_field(cf):
			ws_fields.append(cf)
	workstations = frappe.get_all(
		"YRP Work Station",
		filters={"process_name": "Stitching", "disabled": 0},
		fields=ws_fields,
		order_by="name asc",
	)

	# In-house Sewing Units (put suppliers owning active Stitching Work Stations first!)
	ws_suppliers = sorted({w["warehouse"] for w in workstations if w.get("warehouse")})
	inhouse_suppliers = frappe.get_all(
		"Supplier",
		filters={"is_company_location": 1, "disabled": 0},
		pluck="name",
		order_by="name asc",
	)
	suppliers = ws_suppliers + [s for s in inhouse_suppliers if s not in ws_suppliers]

	ipds = frappe.get_all(
		"YRP Item Production Detail",
		filters={"stiching_process": "Stitching"},
		fields=["name", "item", "approval_status"]
		+ (
			["sewing_sam", "active_operation_bulletin"]
			if frappe.get_meta("YRP Item Production Detail").has_field("sewing_sam")
			else []
		),
		order_by="item asc",
	)
	items = sorted({i["item"] for i in ipds if i.get("item")})

	wo_fields = ["name", "supplier", "lot", "item", "planned_quantity", "production_detail"]
	if frappe.has_permission("YRP Work Order", "read"):
		wo_fields.append("process_cost")
	if frappe.get_meta("YRP Work Order").has_field("sewing_sam"):
		wo_fields.append("sewing_sam")
	work_orders = (
		frappe.get_all(
			"YRP Work Order",
			filters={"process_name": "Stitching", "docstatus": 1},
			fields=wo_fields,
			order_by="modified desc",
			limit_page_length=200,
		)
		if frappe.has_permission("YRP Work Order", "read")
		else []
	)

	lot_items = frappe.get_all(
		"SD YRP Lot",
		filters={"item": ["is", "set"]},
		fields=["name", "item"],
		order_by="modified desc",
		limit_page_length=500,
	)
	lots = [l["name"] for l in lot_items]

	npt_issues = (
		frappe.get_all(
			"SD YRP NPT Issue",
			filters={"active": 1},
			fields=["name", "issue_name", "responsible_department", "is_machine_issue"],
			order_by="issue_name asc",
		)
		if frappe.has_permission("SD YRP NPT Issue", "read")
		else []
	)

	obs = (
		frappe.get_all(
			"SD YRP Operation Bulletin",
			fields=["name", "style_name", "item", "is_active", "total_sam", "total_budget_cost"],
			order_by="modified desc",
		)
		if frappe.has_permission("SD YRP Operation Bulletin", "read")
		else []
	)

	operations = frappe.get_all(
		"SD YRP Sewing Operation",
		filters={"active": 1},
		fields=["name", "operation_name", "default_machine_type", "default_cycle_time_seconds", "is_manual"],
		order_by="operation_name asc",
		limit_page_length=2000,
	)

	machine_types = frappe.get_all(
		"SD YRP Sewing Machine Type",
		filters={"active": 1},
		fields=["name", "machine_type", "is_manual"],
		order_by="machine_type asc",
		limit_page_length=500,
	)

	machines = frappe.get_all(
		"SD YRP Sewing Machine",
		filters={"active": 1},
		fields=["name", "machine_no", "machine_type", "work_station", "supplier"],
		order_by="machine_no asc",
		limit_page_length=1000,
	)

	return {
		"workstations": workstations,
		"suppliers": suppliers,
		"items": items,
		"ipds": ipds,
		"work_orders": work_orders,
		"lots": lots,
		"lot_items": lot_items,
		"npt_issues": npt_issues,
		"operation_bulletins": obs,
		"operations": operations,
		"machine_types": machine_types,
		"machines": machines,
	}


def _ensure_machine_type(machine_type: str | None) -> str:
	mt = (machine_type or "").strip()
	if not mt:
		return ""
	if not frappe.db.exists("SD YRP Sewing Machine Type", mt):
		frappe.has_permission("SD YRP Sewing Machine Type", "create", throw=True)
		frappe.get_doc(
			{
				"doctype": "SD YRP Sewing Machine Type",
				"machine_type": mt,
				"is_manual": 1 if mt.upper().startswith("MANUAL") else 0,
				"active": 1,
			}
		).insert()
	return mt


@frappe.whitelist()
def create_sewing_operation(
	operation_name: str,
	default_machine_type: str = "4TH O/L",
	default_cycle_time_seconds: float = 30.0,
) -> dict[str, Any]:
	"""Quick-create a reusable SD YRP Sewing Operation master inline from /web/ie/ob."""
	frappe.has_permission("SD YRP Sewing Operation", "create", throw=True)
	name = (operation_name or "").strip()
	if not name:
		frappe.throw(_("Operation Name is mandatory."))
	if frappe.db.exists("SD YRP Sewing Operation", name):
		return frappe.get_doc("SD YRP Sewing Operation", name).as_dict()
	mt = _ensure_machine_type(default_machine_type or "4TH O/L")
	doc = frappe.get_doc(
		{
			"doctype": "SD YRP Sewing Operation",
			"operation_name": name,
			"default_machine_type": mt,
			"default_cycle_time_seconds": flt(default_cycle_time_seconds) or 30.0,
			"active": 1,
		}
	)
	doc.insert()
	return doc.as_dict()


@frappe.whitelist()
def update_workstation_ie_config(
	work_station: str,
	hr_branch: str | None = None,
	hr_department: str | None = None,
	supervisor: str | None = None,
	standard_shift_hours: float = 8.0,
	default_plan_eff_percent: float = 65.0,
) -> dict[str, Any]:
	"""Update HR mapping & IE defaults on a YRP Work Station (stored in Data fields)."""
	frappe.has_permission("YRP Work Station", "write", throw=True)
	doc = frappe.get_doc("YRP Work Station", work_station)
	doc.hr_branch = (hr_branch or "").strip()
	doc.hr_department = (hr_department or "").strip()
	doc.supervisor = (supervisor or "").strip()
	doc.standard_shift_hours = flt(standard_shift_hours) or 8.0
	doc.default_plan_eff_percent = flt(default_plan_eff_percent) or 65.0
	doc.save()
	return {
		"name": doc.name,
		"warehouse": doc.warehouse,
		"hr_branch": doc.hr_branch,
		"hr_department": doc.hr_department,
		"supervisor": doc.supervisor,
		"standard_shift_hours": doc.standard_shift_hours,
		"default_plan_eff_percent": doc.default_plan_eff_percent,
	}


# ---------------------------------------------------------------------------
# 1. OB Sheet APIs
# ---------------------------------------------------------------------------


@frappe.whitelist()
def list_operation_bulletins() -> list[dict[str, Any]]:
	frappe.has_permission("SD YRP Operation Bulletin", "read", throw=True)
	rows = frappe.get_all(
		"SD YRP Operation Bulletin",
		fields=[
			"name",
			"style_name",
			"item",
			"item_production_detail",
			"style_category",
			"is_active",
			"effective_date",
			"working_minutes_per_shift",
			"plan_efficiency_percent",
			"target_cpm",
			"total_sam",
			"machine_sam",
			"manual_sam",
			"planned_operators",
			"planned_helpers",
			"total_manpower",
			"hourly_target",
			"planned_target_per_shift",
			"takt_time_seconds",
			"pieces_per_head",
			"total_budget_cost",
			"machine_summary_json",
			"modified",
		],
		order_by="is_active desc, modified desc",
	)
	for r in rows:
		try:
			r["machine_summary"] = json.loads(r.get("machine_summary_json") or "{}")
		except ValueError:
			r["machine_summary"] = {}
	return rows


@frappe.whitelist()
def get_operation_bulletin(name: str) -> dict[str, Any]:
	frappe.has_permission("SD YRP Operation Bulletin", "read", throw=True)
	doc = frappe.get_doc("SD YRP Operation Bulletin", name)
	doc.check_permission("read")
	data = doc.as_dict()
	try:
		data["machine_summary"] = json.loads(doc.machine_summary_json or "{}")
	except ValueError:
		data["machine_summary"] = {}
	return data


@frappe.whitelist()
def save_operation_bulletin(payload) -> dict[str, Any]:
	data = _parse_json(payload)
	name = data.get("name")
	if name and frappe.db.exists("SD YRP Operation Bulletin", name):
		frappe.has_permission("SD YRP Operation Bulletin", "write", throw=True)
		doc = frappe.get_doc("SD YRP Operation Bulletin", name)
	else:
		frappe.has_permission("SD YRP Operation Bulletin", "create", throw=True)
		doc = frappe.new_doc("SD YRP Operation Bulletin")

	for fld in (
		"style_name",
		"item",
		"item_production_detail",
		"style_category",
		"is_active",
		"effective_date",
		"working_minutes_per_shift",
		"plan_efficiency_percent",
		"target_cpm",
	):
		if fld in data:
			doc.set(fld, data[fld])

	doc.set("operations", [])
	for idx, row in enumerate(data.get("operations") or [], start=1):
		op_name = (row.get("operation_name") or "").strip()
		if not op_name:
			continue
		mt = _ensure_machine_type(row.get("machine_type"))
		# Auto-create master if typed inline and missing (respecting create permission)
		if not frappe.db.exists("SD YRP Sewing Operation", op_name):
			frappe.has_permission("SD YRP Sewing Operation", "create", throw=True)
			frappe.get_doc(
				{
					"doctype": "SD YRP Sewing Operation",
					"operation_name": op_name,
					"default_machine_type": mt or _ensure_machine_type("4TH O/L"),
					"default_cycle_time_seconds": flt(row.get("cycle_time_seconds")) or 30.0,
					"active": 1,
				}
			).insert()
		doc.append(
			"operations",
			{
				"seq_no": int(row.get("seq_no") or idx),
				"operation_name": op_name,
				"machine_type": mt,
				"cycle_time_seconds": flt(row.get("cycle_time_seconds")),
				"sam": flt(row.get("sam")),
				"operators_required": flt(row.get("operators_required")) or flt(row.get("helpers_required")) or 1.0,
				"is_last_operation": 1 if row.get("is_last_operation") else 0,
				"remarks": row.get("remarks") or "",
			},
		)

	doc.save()
	out = doc.as_dict()
	out["machine_summary"] = json.loads(doc.machine_summary_json or "{}")
	return out


@frappe.whitelist()
def delete_operation_bulletin(name: str) -> dict[str, Any]:
	frappe.has_permission("SD YRP Operation Bulletin", "delete", throw=True)
	frappe.delete_doc("SD YRP Operation Bulletin", name)
	return {"deleted": name}


# ---------------------------------------------------------------------------
# 2. Line Allocation Board APIs
# ---------------------------------------------------------------------------


@frappe.whitelist()
def get_line_allocation_board(allocation_date: str | None = None, supplier: str | None = None) -> dict[str, Any]:
	"""Load clean floor-first Line Allocation board (NO punch-in/out clutter)."""
	frappe.has_permission("SD YRP Daily Sewing Allocation", "read", throw=True)
	alloc_date = str(getdate(allocation_date or nowdate()))

	ws_fields = ["name", "warehouse", "process_name"]
	ws_meta = frappe.get_meta("YRP Work Station")
	for cf in ("hr_branch", "hr_department", "supervisor", "standard_shift_hours", "default_plan_eff_percent"):
		if ws_meta.has_field(cf):
			ws_fields.append(cf)
	workstations = frappe.get_all(
		"YRP Work Station",
		filters={"process_name": "Stitching", "disabled": 0},
		fields=ws_fields,
		order_by="name asc",
	)
	if supplier:
		workstations = [w for w in workstations if w.get("warehouse") == supplier]

	hr_branch = next((w.get("hr_branch") for w in workstations if w.get("hr_branch")), None)
	hr_department = next((w.get("hr_department") for w in workstations if w.get("hr_department")), None)

	hr_error = None
	employees: list[dict[str, Any]] = []
	try:
		raw_employees = fetch_hr_employees(branch=hr_branch, department=hr_department)
		# Filter out supervisors from operator/helper/checker pool and strip raw shift wage
		employees = [
			sanitize_hr_employee_for_ui(e)
			for e in raw_employees
			if "SUPERVISOR" not in (e.get("designation") or "").upper()
		]
	except HrClientError as exc:
		hr_error = str(exc)

	existing_name = None
	alloc_rows: list[dict[str, Any]] = []
	if supplier:
		existing_name = frappe.db.get_value(
			"SD YRP Daily Sewing Allocation",
			{"allocation_date": alloc_date, "supplier": supplier},
			"name",
		)
	else:
		existing_name = frappe.db.get_value(
			"SD YRP Daily Sewing Allocation",
			{"allocation_date": alloc_date},
			"name",
		)
	if existing_name:
		doc = frappe.get_doc("SD YRP Daily Sewing Allocation", existing_name)
		supplier = doc.supplier
		for r in doc.allocations:
			alloc_rows.append(
				{
					"name": r.name,
					"employee": r.employee,
					"employee_name": r.employee_name,
					"designation": r.designation,
					"manpower_agent": r.manpower_agent,
					"work_station": r.work_station,
					"from_time": _format_hhmm(r.from_time),
					"remarks": r.remarks or "",
				}
			)

	return {
		"name": existing_name,
		"allocation_date": alloc_date,
		"supplier": supplier or (workstations[0]["warehouse"] if workstations else ""),
		"hr_branch": hr_branch or "",
		"hr_department": hr_department or "",
		"workstations": workstations,
		"employees": employees,
		"allocations": alloc_rows,
		"hr_error": hr_error,
	}


@frappe.whitelist()
def save_line_allocation_board(
	allocation_date: str,
	supplier: str,
	allocations,
	hr_branch: str | None = None,
	hr_department: str | None = None,
	remarks: str | None = None,
) -> dict[str, Any]:
	rows = _parse_json(allocations) or []
	alloc_date = str(getdate(allocation_date))
	existing_name = frappe.db.get_value(
		"SD YRP Daily Sewing Allocation",
		{"allocation_date": alloc_date, "supplier": supplier},
		"name",
	)
	if existing_name:
		frappe.has_permission("SD YRP Daily Sewing Allocation", "write", throw=True)
		doc = frappe.get_doc("SD YRP Daily Sewing Allocation", existing_name)
	else:
		frappe.has_permission("SD YRP Daily Sewing Allocation", "create", throw=True)
		doc = frappe.new_doc("SD YRP Daily Sewing Allocation")
		doc.allocation_date = alloc_date
		doc.supplier = supplier

	if hr_branch is not None:
		doc.hr_branch = hr_branch
	if hr_department is not None:
		doc.hr_department = hr_department
	if remarks is not None:
		doc.remarks = remarks

	doc.set("allocations", [])
	for r in rows:
		if not r.get("employee") or not r.get("work_station"):
			continue
		ft = _normalize_time_for_db(r.get("from_time"))
		doc.append(
			"allocations",
			{
				"employee": r["employee"],
				"employee_name": r.get("employee_name") or r["employee"],
				"designation": r.get("designation") or "OPERATOR",
				"manpower_agent": r.get("manpower_agent") or "Direct",
				"work_station": r["work_station"],
				"from_time": ft,
				"remarks": r.get("remarks") or "",
			},
		)

	doc.save()
	return {
		"name": doc.name,
		"allocation_date": str(doc.allocation_date),
		"supplier": doc.supplier,
		"hr_branch": doc.hr_branch or "",
		"hr_department": doc.hr_department or "",
		"allocations": [
			{
				"name": r.name,
				"employee": r.employee,
				"employee_name": r.employee_name,
				"designation": r.designation,
				"manpower_agent": r.manpower_agent,
				"work_station": r.work_station,
				"from_time": _format_hhmm(r.from_time),
				"remarks": r.remarks or "",
			}
			for r in doc.allocations
		],
	}


@frappe.whitelist()
def copy_previous_day_allocation(allocation_date: str, supplier: str) -> dict[str, Any]:
	"""Copy the most recent previous day's full-day line assignments onto `allocation_date`."""
	target_date = str(getdate(allocation_date))
	existing_target = frappe.db.get_value(
		"SD YRP Daily Sewing Allocation",
		{"allocation_date": target_date, "supplier": supplier},
		"name",
	)
	frappe.has_permission(
		"SD YRP Daily Sewing Allocation",
		"write" if existing_target else "create",
		throw=True,
	)
	prev_name = frappe.db.get_value(
		"SD YRP Daily Sewing Allocation",
		{"supplier": supplier, "allocation_date": ["<", target_date]},
		"name",
		order_by="allocation_date desc",
	)
	if not prev_name:
		frappe.throw(_("No previous day allocation found for {0}.").format(supplier))

	prev = frappe.get_doc("SD YRP Daily Sewing Allocation", prev_name)
	# Take each employee's primary (latest or first) line without mid-day transfer times
	seen: dict[str, dict[str, Any]] = {}
	for r in prev.allocations:
		if r.employee not in seen or not r.from_time:
			seen[r.employee] = {
				"employee": r.employee,
				"employee_name": r.employee_name,
				"designation": r.designation,
				"manpower_agent": r.manpower_agent,
				"work_station": r.work_station,
				"from_time": "",
				"remarks": "",
			}

	return save_line_allocation_board(
		allocation_date=target_date,
		supplier=supplier,
		allocations=list(seen.values()),
		hr_branch=prev.hr_branch,
		hr_department=prev.hr_department,
	)


# ---------------------------------------------------------------------------
# 3. IE Hourly Operator & Checker Entry APIs
# ---------------------------------------------------------------------------


@frappe.whitelist()
def list_hourly_entries(
	from_date: str | None = None,
	to_date: str | None = None,
	supplier: str | None = None,
	work_station: str | None = None,
) -> list[dict[str, Any]]:
	frappe.has_permission("SD YRP Hourly Operator Entry", "read", throw=True)
	filters: dict[str, Any] = {}
	if from_date and to_date:
		filters["entry_date"] = ["between", [from_date, to_date]]
	elif from_date:
		filters["entry_date"] = [">=", from_date]
	elif to_date:
		filters["entry_date"] = ["<=", to_date]
	if supplier:
		filters["supplier"] = supplier
	if work_station:
		filters["work_station"] = work_station

	return frappe.get_all(
		"SD YRP Hourly Operator Entry",
		filters=filters,
		fields=[
			"name",
			"entry_date",
			"supplier",
			"work_station",
			"work_order",
			"lot",
			"item",
			"operation_bulletin",
			"supervisor",
			"max_hours",
			"total_line_output",
			"total_earned_minutes",
			"total_available_minutes",
			"line_efficiency_percent",
		],
		order_by="entry_date desc, modified desc",
		limit_page_length=200,
	)


@frappe.whitelist()
def get_hourly_entry(name: str) -> dict[str, Any]:
	frappe.has_permission("SD YRP Hourly Operator Entry", "read", throw=True)
	doc = frappe.get_doc("SD YRP Hourly Operator Entry", name)
	doc.check_permission("read")
	data = doc.as_dict()
	for row in data.get("entries") or []:
		try:
			row["hourly"] = json.loads(row.get("hourly_json") or "{}")
		except ValueError:
			row["hourly"] = {}
	return data


def _resolve_lot_context(
	lot: str | None = None,
	work_station: str | None = None,
	supplier: str | None = None,
) -> dict[str, str]:
	"""Resolve item, supplier, and matching Stitching Work Order from Lot + Work Station."""
	resolved_supplier = (supplier or "").strip()
	if not resolved_supplier and work_station:
		resolved_supplier = frappe.db.get_value("YRP Work Station", work_station, "warehouse") or ""
	resolved_item = ""
	resolved_wo = ""
	if lot and frappe.db.exists("SD YRP Lot", lot):
		resolved_item = frappe.db.get_value("SD YRP Lot", lot, "item") or ""
		wo_filters: dict[str, Any] = {"lot": lot, "process_name": "Stitching", "docstatus": 1}
		if resolved_supplier:
			resolved_wo = (
				frappe.db.get_value(
					"YRP Work Order",
					{**wo_filters, "supplier": resolved_supplier},
					"name",
					order_by="modified desc",
				)
				or ""
			)
		if not resolved_wo:
			wo_row = frappe.db.get_value(
				"YRP Work Order",
				wo_filters,
				["name", "supplier", "item"],
				as_dict=True,
				order_by="modified desc",
			)
			if wo_row:
				resolved_wo = wo_row.name or ""
				if not resolved_supplier and wo_row.supplier:
					resolved_supplier = wo_row.supplier
				if not resolved_item and wo_row.item:
					resolved_item = wo_row.item
	return {
		"item": resolved_item,
		"supplier": resolved_supplier,
		"work_order": resolved_wo,
	}


@frappe.whitelist()
def prefill_hourly_from_lot_or_wo(
	work_order: str | None = None,
	lot: str | None = None,
	item: str | None = None,
	entry_date: str | None = None,
	work_station: str | None = None,
) -> dict[str, Any]:
	"""Auto-prefill OB operations + line-allocated operators/helpers for fast IE Hourly entry."""
	frappe.has_permission("SD YRP Hourly Operator Entry", "read", throw=True)
	supplier = frappe.db.get_value("YRP Work Station", work_station, "warehouse") or "" if work_station else ""
	if work_order and frappe.db.exists("YRP Work Order", work_order):
		wo = frappe.db.get_value("YRP Work Order", work_order, ["lot", "item", "supplier"], as_dict=True)
		lot = lot or wo.lot
		item = item or wo.item
		supplier = supplier or wo.supplier or ""
	elif lot:
		ctx = _resolve_lot_context(lot=lot, work_station=work_station, supplier=supplier)
		item = item or ctx["item"]
		supplier = supplier or ctx["supplier"]
		work_order = work_order or ctx["work_order"]

	ob_name = (
		frappe.db.get_value("SD YRP Operation Bulletin", {"item": item, "is_active": 1}, "name")
		if item
		else None
	)
	ob_ops: list[dict[str, Any]] = []
	if ob_name:
		ob = frappe.get_doc("SD YRP Operation Bulletin", ob_name)
		for op in ob.operations:
			ob_ops.append(
				{
					"operation_name": op.operation_name,
					"machine_type": op.machine_type or "",
					"sam": flt(op.sam),
					"hourly_target": flt(op.planned_target_per_hour) or flt(op.target_per_hour),
					"operator_capacity": flt(op.target_per_hour),
					"is_last_operation": 1 if op.is_last_operation else 0,
				}
			)

	# Fetch allocated operators & helpers for this line on this date to auto-pair!
	allocated_ops: list[dict[str, Any]] = []
	allocated_helpers: list[dict[str, Any]] = []
	if entry_date and work_station:
		alloc_parents = frappe.get_all(
			"SD YRP Daily Sewing Allocation",
			filters={"allocation_date": str(getdate(entry_date))},
			pluck="name",
		)
		if alloc_parents:
			seen_emp: set[str] = set()
			for r in frappe.get_all(
				"SD YRP Daily Sewing Allocation Item",
				filters={"parent": ["in", alloc_parents], "work_station": work_station},
				fields=["employee", "employee_name", "designation", "manpower_agent"],
				order_by="idx asc",
			):
				if r["employee"] in seen_emp:
					continue
				seen_emp.add(r["employee"])
				desig = (r.get("designation") or "").upper()
				if "HELPER" in desig:
					allocated_helpers.append({**r, "hours_worked": 8})
				elif "CHECKER" not in desig and "SUPERVISOR" not in desig:
					allocated_ops.append(r)

	prefilled_entries = []
	for idx, op in enumerate(ob_ops):
		emp = allocated_ops[idx] if idx < len(allocated_ops) else {}
		prefilled_entries.append(
			{
				"employee": emp.get("employee") or "",
				"employee_name": emp.get("employee_name") or "",
				"designation": emp.get("designation") or "OPERATOR",
				"manpower_agent": emp.get("manpower_agent") or "Direct",
				"operation_name": op["operation_name"],
				"machine_type": op["machine_type"],
				"sam": op["sam"],
				"is_last_operation": op["is_last_operation"],
				"hourly_target": op["hourly_target"],
				"operator_capacity": op["operator_capacity"],
				"hourly": {},
			}
		)

	supervisor = ""
	if work_station and frappe.get_meta("YRP Work Station").has_field("supervisor"):
		supervisor = frappe.db.get_value("YRP Work Station", work_station, "supervisor") or ""

	return {
		"work_order": work_order or "",
		"lot": lot or "",
		"item": item or "",
		"supplier": supplier,
		"operation_bulletin": ob_name or "",
		"supervisor": supervisor,
		"entries": prefilled_entries,
		"helpers": allocated_helpers,
		"allocated_operators": allocated_ops,
	}


@frappe.whitelist()
def save_hourly_entry(payload) -> dict[str, Any]:
	data = _parse_json(payload)
	name = data.get("name")
	if name and frappe.db.exists("SD YRP Hourly Operator Entry", name):
		frappe.has_permission("SD YRP Hourly Operator Entry", "write", throw=True)
		doc = frappe.get_doc("SD YRP Hourly Operator Entry", name)
	else:
		frappe.has_permission("SD YRP Hourly Operator Entry", "create", throw=True)
		doc = frappe.new_doc("SD YRP Hourly Operator Entry")

	for fld in (
		"entry_date",
		"supplier",
		"work_station",
		"work_order",
		"lot",
		"item",
		"operation_bulletin",
		"supervisor",
		"max_hours",
		"remarks",
	):
		if fld in data:
			doc.set(fld, data[fld])

	doc.set("entries", [])
	for r in data.get("entries") or []:
		op_name = (r.get("operation_name") or "").strip()
		if not (r.get("employee") or "").strip() or not op_name:
			continue
		mt = _ensure_machine_type(r.get("machine_type") or "")
		if not frappe.db.exists("SD YRP Sewing Operation", op_name):
			frappe.has_permission("SD YRP Sewing Operation", "create", throw=True)
			frappe.get_doc(
				{
					"doctype": "SD YRP Sewing Operation",
					"operation_name": op_name,
					"default_machine_type": mt or _ensure_machine_type("4TH O/L"),
					"default_cycle_time_seconds": round(flt(r.get("sam")) * 60.0, 2) or 30.0,
					"active": 1,
				}
			).insert()
		hourly = r.get("hourly") if "hourly" in r else r.get("hourly_json")
		doc.append(
			"entries",
			{
				"employee": r["employee"].strip(),
				"employee_name": r.get("employee_name") or r["employee"],
				"designation": r.get("designation") or "OPERATOR",
				"manpower_agent": r.get("manpower_agent") or "Direct",
				"operation_name": op_name,
				"machine_type": mt,
				"sam": flt(r.get("sam")),
				"is_last_operation": 1 if r.get("is_last_operation") else 0,
				"hourly_target": flt(r.get("hourly_target")),
				"operator_capacity": flt(r.get("operator_capacity")),
				"hourly_json": json.dumps(hourly) if isinstance(hourly, dict) else (hourly or "{}"),
			},
		)

	doc.set("helpers", [])
	for h in data.get("helpers") or []:
		if not (h.get("employee") or "").strip():
			continue
		doc.append(
			"helpers",
			{
				"employee": h["employee"].strip(),
				"employee_name": h.get("employee_name") or h["employee"],
				"manpower_agent": h.get("manpower_agent") or "Direct",
				"hours_worked": flt(h.get("hours_worked")) or 8.0,
				"remarks": h.get("remarks") or "",
			},
		)

	doc.save()
	return get_hourly_entry(doc.name)


@frappe.whitelist()
def list_checker_entries(
	from_date: str | None = None,
	to_date: str | None = None,
	supplier: str | None = None,
	entry_date: str | None = None,
) -> list[dict[str, Any]]:
	frappe.has_permission("SD YRP Checker Performance Entry", "read", throw=True)
	filters: dict[str, Any] = {}
	if entry_date:
		filters["entry_date"] = str(getdate(entry_date))
	elif from_date and to_date:
		filters["entry_date"] = ["between", [from_date, to_date]]
	elif from_date:
		filters["entry_date"] = [">=", from_date]
	elif to_date:
		filters["entry_date"] = ["<=", to_date]
	if supplier:
		filters["supplier"] = supplier
	docs = frappe.get_all(
		"SD YRP Checker Performance Entry",
		filters=filters,
		fields=["name", "entry_date", "supplier", "work_station", "remarks"],
		order_by="entry_date desc, modified desc",
		limit_page_length=200,
	)
	if docs:
		names = [d["name"] for d in docs]
		counts = {}
		for row in frappe.get_all(
			"SD YRP Checker Performance Item",
			filters={"parent": ["in", names]},
			fields=["parent", "total_checked_qty", "efficiency_percent", "quality_performance_percent"],
		):
			b = counts.setdefault(row["parent"], {"rows": 0, "checked": 0, "eff_sum": 0.0, "qual_sum": 0.0})
			b["rows"] += 1
			b["checked"] += int(row["total_checked_qty"] or 0)
			b["eff_sum"] += flt(row["efficiency_percent"])
			b["qual_sum"] += flt(row["quality_performance_percent"])
		for d in docs:
			c = counts.get(d["name"], {"rows": 0, "checked": 0, "eff_sum": 0.0, "qual_sum": 0.0})
			d["checker_count"] = c["rows"]
			d["total_checked"] = c["checked"]
			d["avg_eff"] = round(c["eff_sum"] / c["rows"], 1) if c["rows"] else 0.0
			d["avg_quality"] = round(c["qual_sum"] / c["rows"], 1) if c["rows"] else 0.0
	return docs


@frappe.whitelist()
def get_checker_entry(name: str) -> dict[str, Any]:
	frappe.has_permission("SD YRP Checker Performance Entry", "read", throw=True)
	doc = frappe.get_doc("SD YRP Checker Performance Entry", name)
	doc.check_permission("read")
	return doc.as_dict()


@frappe.whitelist()
def save_checker_entry(payload) -> dict[str, Any]:
	data = _parse_json(payload)
	name = data.get("name")
	if name and frappe.db.exists("SD YRP Checker Performance Entry", name):
		frappe.has_permission("SD YRP Checker Performance Entry", "write", throw=True)
		doc = frappe.get_doc("SD YRP Checker Performance Entry", name)
	else:
		frappe.has_permission("SD YRP Checker Performance Entry", "create", throw=True)
		doc = frappe.new_doc("SD YRP Checker Performance Entry")

	for fld in ("entry_date", "supplier", "work_station", "remarks"):
		if fld in data:
			doc.set(fld, data[fld])

	doc.set("entries", [])
	for r in data.get("entries") or []:
		if not (r.get("checker") or "").strip():
			continue
		doc.append(
			"entries",
			{
				"checker": r["checker"].strip(),
				"checker_name": r.get("checker_name") or r["checker"],
				"manpower_agent": r.get("manpower_agent") or "Direct",
				"work_station": r.get("work_station") or doc.work_station or "",
				"work_order": r.get("work_order") or "",
				"lot": r.get("lot") or "",
				"item": r.get("item") or "",
				"style_type": r.get("style_type") or "",
				"working_hours": flt(r.get("working_hours")) or 8.0,
				"target_per_hour": flt(r.get("target_per_hour")) or 100.0,
				"pass_qty": int(r.get("pass_qty") or 0),
				"rework_qty": int(r.get("rework_qty") or 0),
				"recheck_qty": int(r.get("recheck_qty") or 0),
				"ot_pass_qty": int(r.get("ot_pass_qty") or 0),
				"ot_rework_qty": int(r.get("ot_rework_qty") or 0),
				"aql_total_qty": int(r.get("aql_total_qty") or 0),
				"aql_pass_qty": int(r.get("aql_pass_qty") or 0),
				"aql_fail_qty": int(r.get("aql_fail_qty") or 0),
			},
		)
	doc.save()
	return doc.as_dict()


# ---------------------------------------------------------------------------
# 4. NPT Entry APIs
# ---------------------------------------------------------------------------


@frappe.whitelist()
def list_npt_logs(
	from_date: str | None = None,
	to_date: str | None = None,
	supplier: str | None = None,
	work_station: str | None = None,
) -> list[dict[str, Any]]:
	frappe.has_permission("SD YRP Sewing NPT Log", "read", throw=True)
	filters: dict[str, Any] = {}
	if from_date and to_date:
		filters["npt_date"] = ["between", [from_date, to_date]]
	elif from_date:
		filters["npt_date"] = [">=", from_date]
	elif to_date:
		filters["npt_date"] = ["<=", to_date]
	if supplier:
		filters["supplier"] = supplier
	if work_station:
		filters["work_station"] = work_station
	rows = frappe.get_all(
		"SD YRP Sewing NPT Log",
		filters=filters,
		fields=[
			"name",
			"npt_date",
			"supplier",
			"work_station",
			"work_order",
			"lot",
			"item",
			"issue",
			"responsible_department",
			"machine_no",
			"machine_type",
			"operation_name",
			"operators_affected",
			"breakdown_time",
			"attend_time",
			"solved_time",
			"sam",
			"plan_eff_percent",
			"budget_cost",
			"duration_minutes",
			"lost_minutes",
			"response_minutes",
			"repair_minutes",
			"lost_pieces",
			"lost_value",
			"remarks",
		],
		order_by="npt_date desc, breakdown_time desc",
		limit_page_length=500,
	)
	for r in rows:
		for tf in ("breakdown_time", "attend_time", "solved_time"):
			r[tf] = _format_hhmm(r.get(tf))
	return rows


@frappe.whitelist()
def save_npt_log(payload) -> dict[str, Any]:
	data = _parse_json(payload)
	name = data.get("name")
	if name and frappe.db.exists("SD YRP Sewing NPT Log", name):
		frappe.has_permission("SD YRP Sewing NPT Log", "write", throw=True)
		doc = frappe.get_doc("SD YRP Sewing NPT Log", name)
	else:
		frappe.has_permission("SD YRP Sewing NPT Log", "create", throw=True)
		doc = frappe.new_doc("SD YRP Sewing NPT Log")

	for fld in (
		"npt_date",
		"supplier",
		"work_station",
		"work_order",
		"lot",
		"item",
		"issue",
		"responsible_department",
		"machine_no",
		"machine_type",
		"operation_name",
		"operators_affected",
		"sam",
		"plan_eff_percent",
		"budget_cost",
		"remarks",
	):
		if fld in data:
			doc.set(fld, data[fld])

	for tf in ("breakdown_time", "attend_time", "solved_time"):
		if tf in data:
			doc.set(tf, _normalize_time_for_db(data.get(tf)))

	doc.save()
	out = doc.as_dict()
	for tf in ("breakdown_time", "attend_time", "solved_time"):
		out[tf] = _format_hhmm(out.get(tf))
	return out


@frappe.whitelist()
def delete_npt_log(name: str) -> dict[str, Any]:
	frappe.has_permission("SD YRP Sewing NPT Log", "delete", throw=True)
	frappe.delete_doc("SD YRP Sewing NPT Log", name)
	return {"deleted": name}

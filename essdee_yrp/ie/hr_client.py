"""Standard Frappe REST client for reading Sewing HR masters and Attendance from HRMS.

Uses the HR Site URL, API Key, and API Secret configured in `SD YRP MRP Settings`.
Requires zero custom code changes on the HRMS bench (works against standard
`/api/resource/Branch`, `/api/resource/Department`, `/api/resource/Employee`,
and `/api/resource/Attendance` endpoints).
"""

from __future__ import annotations

import json
from typing import Any

import frappe
import requests
from frappe.utils import flt

EMPLOYEE_FIELDS = [
	"name",
	"employee_name",
	"branch",
	"department",
	"designation",
	"status",
	"default_shift",
	"manpower_agent",
	"sd_shift_rate",
]

ATTENDANCE_FIELDS = [
	"name",
	"employee",
	"employee_name",
	"attendance_date",
	"status",
	"department",
	"shift",
	"working_hours",
	"in_time",
	"out_time",
	"sd_no_of_shifts",
	"sd_shift_rate",
	"sd_shift_wages",
]

DEFAULT_PAGE_SIZE = 1000
MAX_PAGES = 100
EMPLOYEE_FILTER_CHUNK = 200


class HrClientError(Exception):
	"""Internal HR client failure that does not pollute `frappe.local.message_log`."""

	def __init__(self, message: str, title: str = "HR request failed"):
		super().__init__(message)
		self.title = title


def sanitize_hr_employee_for_ui(row: dict[str, Any]) -> dict[str, Any]:
	"""Return UI-safe HR employee payload without raw payroll shift wages."""
	out = {k: v for k, v in row.items() if k != "sd_shift_rate"}
	out["has_shift_rate"] = flt(row.get("sd_shift_rate")) > 0
	return out


def _get_hr_connection() -> tuple[str, dict[str, str]]:
	settings = frappe.get_single("SD YRP MRP Settings")
	hr_site_url = (settings.get("hr_site_url") or "").strip().rstrip("/")
	api_key = (settings.get("hr_api_key") or "").strip()
	api_secret = settings.get_password("hr_api_secret", raise_exception=False)
	if not hr_site_url or not api_key or not api_secret:
		raise HrClientError(
			"Configure HR Site URL, HR API Key, and HR API Secret Key in SD YRP MRP Settings.",
			title="HR configuration required",
		)
	if not hr_site_url.startswith(("http://", "https://")):
		raise HrClientError(
			"HR Site URL in SD YRP MRP Settings must start with http:// or https://.",
			title="Invalid HR configuration",
		)
	headers = {
		"Accept": "application/json",
		"Authorization": f"token {api_key}:{api_secret}",
	}
	return hr_site_url, headers


def _fetch_resource(
	doctype: str,
	fields: list[str],
	filters: list[list[Any]] | None = None,
	page_size: int = DEFAULT_PAGE_SIZE,
	order_by: str | None = None,
) -> list[dict[str, Any]]:
	hr_site_url, headers = _get_hr_connection()
	url = f"{hr_site_url}/api/resource/{doctype}"
	page_size = max(1, int(page_size or DEFAULT_PAGE_SIZE))
	all_rows: list[dict[str, Any]] = []
	limit_start = 0

	for _page in range(MAX_PAGES):
		params: dict[str, Any] = {
			"fields": json.dumps(fields),
			"limit_page_length": page_size,
			"limit_start": limit_start,
		}
		if filters:
			params["filters"] = json.dumps(filters)
		if order_by:
			params["order_by"] = order_by

		failure = None
		try:
			response = requests.get(
				url,
				headers=headers,
				params=params,
				timeout=(5, 25),
				allow_redirects=False,
			)
			if 300 <= response.status_code < 400:
				failure = ("RedirectBlocked", response.status_code, False)
			else:
				response.raise_for_status()
		except requests.RequestException as exc:
			failure = (
				type(exc).__name__,
				getattr(exc.response, "status_code", None),
				isinstance(exc, requests.Timeout),
			)

		if failure is not None:
			category, status, timed_out = failure
			frappe.log_error(
				title=f"IE HR {doctype} fetch failed",
				message=f"Failure: {category}; HTTP status: {status or 'unavailable'}; offset: {limit_start}",
			)
			if timed_out:
				raise HrClientError(
					"The HR connection timed out. Please try again.",
					title="HR connection timed out",
				)
			if status in (401, 403):
				raise HrClientError(
					"HR rejected the API credentials. Check SD YRP MRP Settings.",
					title="HR authentication failed",
				)
			raise HrClientError(
				f"Unable to fetch {doctype} from HR (HTTP {status or 'network error'}).",
				title="HR request failed",
			)

		try:
			payload = response.json()
		except ValueError as exc:
			raise HrClientError(
				f"HR returned invalid JSON for {doctype}.",
				title="Invalid HR response",
			) from exc

		rows = payload.get("data") if isinstance(payload, dict) else None
		if not isinstance(rows, list):
			raise HrClientError(
				f"HR returned unexpected payload for {doctype}.",
				title="Invalid HR response",
			)

		all_rows.extend(rows)
		if len(rows) < page_size:
			break
		limit_start += page_size

	return all_rows


HR_MASTER_CACHE_TTL = 60


def fetch_hr_branches(use_cache: bool = True) -> list[str]:
	cache_key = "ie_hr_branches"
	if use_cache:
		cached = frappe.cache.get_value(cache_key)
		if isinstance(cached, list):
			return cached
	rows = _fetch_resource("Branch", ["name"], order_by="name asc", page_size=500)
	result = [r["name"] for r in rows if r.get("name")]
	frappe.cache.set_value(cache_key, result, expires_in_sec=HR_MASTER_CACHE_TTL)
	return result


def fetch_hr_departments(use_cache: bool = True) -> list[str]:
	cache_key = "ie_hr_departments"
	if use_cache:
		cached = frappe.cache.get_value(cache_key)
		if isinstance(cached, list):
			return cached
	rows = _fetch_resource("Department", ["name"], order_by="name asc", page_size=500)
	result = [r["name"] for r in rows if r.get("name") and r["name"] != "All Departments"]
	frappe.cache.set_value(cache_key, result, expires_in_sec=HR_MASTER_CACHE_TTL)
	return result


def fetch_hr_employees(
	branch: str | None = None,
	department: str | None = None,
	designation: str | None = None,
	include_inactive: bool = False,
) -> list[dict[str, Any]]:
	filters: list[list[Any]] = []
	if not include_inactive:
		filters.append(["status", "=", "Active"])
	if branch:
		filters.append(["branch", "=", branch])
	if department:
		filters.append(["department", "=", department])
	if designation:
		filters.append(["designation", "=", designation])

	rows = _fetch_resource(
		"Employee",
		EMPLOYEE_FIELDS,
		filters=filters,
		page_size=DEFAULT_PAGE_SIZE,
		order_by="employee_name asc, name asc",
	)
	for row in rows:
		row["sd_shift_rate"] = flt(row.get("sd_shift_rate"))
		row["manpower_agent"] = (row.get("manpower_agent") or "Direct").strip() or "Direct"
		row["designation"] = (row.get("designation") or "").strip()
	return rows


def fetch_hr_attendance(
	from_date: str,
	to_date: str,
	department: str | None = None,
	employees: list[str] | None = None,
) -> list[dict[str, Any]]:
	base_filters: list[list[Any]] = [
		["attendance_date", ">=", from_date],
		["attendance_date", "<=", to_date],
		["docstatus", "=", 1],
	]
	if department:
		base_filters.append(["department", "=", department])

	rows: list[dict[str, Any]] = []
	if employees:
		emp_list = list(dict.fromkeys(employees))
		for idx in range(0, len(emp_list), EMPLOYEE_FILTER_CHUNK):
			chunk = emp_list[idx : idx + EMPLOYEE_FILTER_CHUNK]
			rows.extend(
				_fetch_resource(
					"Attendance",
					ATTENDANCE_FIELDS,
					filters=[*base_filters, ["employee", "in", chunk]],
					page_size=DEFAULT_PAGE_SIZE,
					order_by="attendance_date asc, employee asc, name asc",
				)
			)
	else:
		rows = _fetch_resource(
			"Attendance",
			ATTENDANCE_FIELDS,
			filters=base_filters,
			page_size=DEFAULT_PAGE_SIZE,
			order_by="attendance_date asc, employee asc, name asc",
		)

	for row in rows:
		row["sd_no_of_shifts"] = flt(row.get("sd_no_of_shifts"))
		row["sd_shift_rate"] = flt(row.get("sd_shift_rate"))
		row["working_hours"] = flt(row.get("working_hours"))
	return rows


@frappe.whitelist()
def get_hr_workstation_options() -> dict[str, Any]:
	"""Live HR options for the injected YRP Work Station HR picker (Desk & /web)."""
	frappe.has_permission("YRP Work Station", "read", throw=True)
	try:
		branches = fetch_hr_branches()
		departments = fetch_hr_departments()
		employees = fetch_hr_employees()
	except HrClientError as exc:
		frappe.throw(str(exc), title=exc.title)

	supervisors = [
		{
			"value": e["employee_name"],
			"employee": e["name"],
			"employee_name": e["employee_name"],
			"designation": e.get("designation") or "",
			"branch": e.get("branch") or "",
			"department": e.get("department") or "",
		}
		for e in employees
	]
	# Prioritize supervisors/production leads at top
	supervisors.sort(
		key=lambda x: (
			0 if "SUPERVISOR" in (x["designation"] or "").upper() else 1,
			x["employee_name"],
		)
	)
	return {
		"branches": branches,
		"departments": departments,
		"supervisors": supervisors,
	}


@frappe.whitelist()
def get_hr_sewing_employees(
	branch: str | None = None,
	department: str | None = None,
	designation: str | None = None,
) -> list[dict[str, Any]]:
	"""Return UI-safe active HRMS employees filtered by branch / department / designation."""
	if not any(
		frappe.has_permission(dt, "read")
		for dt in (
			"SD YRP Daily Sewing Allocation",
			"SD YRP Hourly Operator Entry",
			"SD YRP Checker Performance Entry",
		)
	):
		frappe.throw("Not permitted to access Sewing HR employees.", frappe.PermissionError)
	try:
		rows = fetch_hr_employees(branch=branch, department=department, designation=designation)
	except HrClientError as exc:
		frappe.throw(str(exc), title=exc.title)
	return [sanitize_hr_employee_for_ui(r) for r in rows]

import json
import math
import re
from urllib.parse import quote

import frappe
from frappe import _
from frappe.desk.utils import provide_binary_file
from frappe.utils import cint, date_diff, flt, getdate
from frappe.utils.xlsxutils import make_xlsx

from essdee_yrp.hr.hr_site import HrSite, throw_request_failure
from essdee_yrp.hr.work_entry import get_payroll_draft_work_entry_count, get_payroll_piece_totals
from essdee_yrp.report_export import validate_rows

PAYROLL_DOCTYPE = "SD Payroll Process"
SALARY_SLIP_DOCTYPE = "SD Salary Slip"
WEEKLY_REPORT_NAME = "Weekly Employee Report"
CREATE_METHOD = (
	"essdee_attendance.essdee_attendance.doctype.sd_payroll_process.sd_payroll_process.create_from_report"
)
USER_ROLES = frozenset({"HR User", "HR Manager", "System Manager"})
MANAGER_ROLES = frozenset({"HR Manager", "System Manager"})
PROCESS_ACTIONS = frozenset(
	{
		"request_pf_approval",
		"approve_pf",
		"reject_pf",
		"open_review",
		"back_to_edit",
		"refetch",
		"update_employee_details",
		"submit_with_options",
	}
)
SYNC_YRP_ADVANCE_ACTIONS = frozenset(
	{
		"request_pf_approval",
		"approve_pf",
		"open_review",
		"submit_with_options",
	}
)
# Below the yrp site's own 120 s request limit, so the user gets the "reload" message, not a 502.
LONG_TIMEOUT_SECONDS = 110
EMPLOYEE_DETAIL_FIELDS = frozenset(
	{"bank_name", "bank_ac_no", "sd_bank_account_name", "ifsc_code", "sd_staff_salary"}
)
BANK_STATUS_FIELD = "sd_bank_account_status"
# HR exceptions shown to the user as they are; anything else (auth, session, server errors) becomes a plain failure.
PASSTHROUGH_EXCEPTIONS = frozenset(
	{
		"ValidationError",
		"PermissionError",
		"TimestampMismatchError",
		"DoesNotExistError",
		"MandatoryError",
		"LinkValidationError",
		"DuplicateEntryError",
	}
)
SEARCH_FILTER_FIELDS = frozenset({"company", "status", "branch", "department", "employment_type"})
MANAGER_ACTIONS = {
	"approve_pf": "approve PF",
	"reject_pf": "reject PF",
	"submit_with_options": "submit the payroll",
}
RECENT_FIELDS = [
	"name",
	"status",
	"docstatus",
	"from_date",
	"to_date",
	"company",
	"branch",
	"employment_type",
	"total_employees",
	"total_net",
	"issue_count",
	"modified",
]
LIST_FIELDS = [*RECENT_FIELDS, "creation"]
LIST_STATUSES = frozenset({"Draft", "PF Pending", "PF Approved", "Review", "Submitted", "Cancelled"})
LIST_SORT_FIELDS = frozenset(
	{"modified", "creation", "from_date", "to_date", "name", "total_net", "total_employees"}
)
LIST_SORT_DIRECTIONS = frozenset({"asc", "desc"})
MAX_LIST_PAGE_LENGTH = 200
MAX_BULK_PROCESSES = 20
OVERLAP_FIELDS = ["name", "status", "docstatus", "branch", "employment_type", "from_date", "to_date"]
PROFILE_FIELDS = frozenset(
	{
		"name",
		"employee_name",
		"designation",
		"department",
		"branch",
		"employment_type",
		"date_of_joining",
		"cell_number",
		"sd_is_migrant",
		"hostel",
		"canteen",
		"sd_uan",
		"sd_esic",
		"sd_esic_uan_date",
		"sd_minimum_wages",
		"sd_shift_rate",
		"salary_mode",
		"sd_bank_account_status",
		"sd_staff_salary",
		"sd_pay_later",
		"sd_via_cash",
		"bank_name",
		"bank_ac_no",
		"sd_bank_account_name",
		"ifsc_code",
	}
)
LINK_DOCTYPES = frozenset({"Company", "Branch", "Employment Type", "Department", "Employee", "Shift Type"})
YRP_READONLY_ROW_FIELDS = frozenset()
EXPORT_COLUMNS = (
	("Employee ID", "employee"),
	("Employee Name", "employee_name"),
	("Department", "department"),
	("Designation", "designation"),
	("Employment Type", "employment_type"),
	("Shift Count", "shift_count"),
	("Shift Rate", "shift_rate"),
	("Piece Amount", "piece_amount"),
	("Salary", "salary_amount"),
	("Gross Salary", "gross_salary"),
	("PF", "pf"),
	("ESI", "esi"),
	("Advance Balance", "advance_balance"),
	("YRP Adv", "yrp_advance"),
	("Advance", "advance"),
	("Deductions", "total_deductions"),
	("Net Pay", "net_amount"),
)
MAX_RECENT = 50
NOT_CONFIGURED_MESSAGE = "Configure the HR Site URL, API Key and API Secret in MRP Settings"
PIECE_RATE_SLABS = (1.5, 1.0, 0.75, 0.5, 0.25)
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _round_half_up(value):
	return math.floor(flt(value) + 0.5)


def _match_piece_rate_slab(daily_amount, min_wages):
	amount = flt(daily_amount)
	min_wages = flt(min_wages)
	if amount <= 0 or min_wages <= 0:
		return 0.0
	for slab in PIECE_RATE_SLABS:
		if amount >= flt(slab * min_wages, 4):
			return slab
	return 0.0


def _calculate_piece_rate_pf_esi(daily_amounts, min_wages, esic, uan, esic_uan_date=None):
	min_wages = flt(min_wages)
	has_statutory = bool(str(esic or "").strip() and str(uan or "").strip())
	if not has_statutory or min_wages <= 0 or not daily_amounts:
		return {
			"total_shifts": 0.0,
			"payable_days": 0.0,
			"ot_shifts": 0.0,
			"pf_salary": 0,
			"ot_salary": 0,
			"gross_salary": 0,
			"pf": 0,
			"esi": 0,
			"daily_slabs": {},
		}
	cutoff = None
	if esic_uan_date:
		try:
			cutoff = getdate(esic_uan_date)
		except Exception:
			cutoff = None
	daily_slabs = {}
	total_general = 0.0
	total_ot = 0.0
	for date_iso, daily_amount in daily_amounts.items():
		day_str = str(date_iso)[:10]
		if cutoff is not None:
			try:
				if day_str and getdate(day_str) < cutoff:
					daily_slabs[day_str] = 0.0
					continue
			except Exception:
				pass
		slab = _match_piece_rate_slab(daily_amount, min_wages)
		daily_slabs[day_str] = slab
		if slab > 0:
			general = min(slab, 1.0)
			ot = flt(max(slab - 1.0, 0.0), 2)
			total_general += general
			total_ot += ot
	total_general = flt(total_general, 2)
	total_ot = flt(total_ot, 2)
	total_shifts = flt(total_general + total_ot, 2)
	pf_salary = _round_half_up(total_general * min_wages)
	ot_salary = _round_half_up((min_wages / 8) * 2 * total_ot)
	gross_salary = _round_half_up(pf_salary + ot_salary)
	pf = _round_half_up((pf_salary / 100) * 12)
	esi = _round_half_up((pf_salary / 100) * 0.75)
	return {
		"total_shifts": total_shifts,
		"payable_days": total_general,
		"ot_shifts": total_ot,
		"pf_salary": pf_salary,
		"ot_salary": ot_salary,
		"gross_salary": gross_salary,
		"pf": pf,
		"esi": esi,
		"daily_slabs": daily_slabs,
	}


def _format_pf_view_piece_day(slab, daily_amount):
	amount = flt(daily_amount, 2)
	if amount <= 0:
		return ""
	slab_text = f"{flt(slab, 2):g}"
	amount_text = f"₹{int(amount):,}" if amount.is_integer() else f"₹{amount:,.2f}"
	return f"{slab_text} ({amount_text})"


def _column_fieldname(column):
	if isinstance(column, dict):
		return column.get("fieldname")
	return None


def _insert_column(columns, column_def, before=None, after=None):
	fieldname = column_def["fieldname"]
	existing = [_column_fieldname(col) for col in columns]
	if fieldname in existing:
		return columns
	if before and before in existing:
		columns.insert(existing.index(before), column_def)
	elif after and after in existing:
		columns.insert(existing.index(after) + 1, column_def)
	else:
		columns.append(column_def)
	return columns


def _enrich_weekly_report_piece_rate(columns, rows, parsed_filters, site):
	if not isinstance(parsed_filters, dict):
		return columns, rows
	report_view = parsed_filters.get("select")
	from_date = parsed_filters.get("from_date")
	to_date = parsed_filters.get("to_date")
	if report_view not in ("Summarized Report", "PF View") or not from_date or not to_date:
		return columns, rows

	piece_emp_ids = list(
		dict.fromkeys(
			row.get("employee")
			for row in (rows or [])
			if isinstance(row, dict)
			and row.get("employment_type") == "Piece Rate"
			and row.get("employee")
		)
	)
	if not piece_emp_ids:
		return columns, rows

	piece_totals = get_payroll_piece_totals(from_date, to_date, employees=piece_emp_ids) or {}
	columns = list(columns or [])

	if report_view == "Summarized Report":
		_insert_column(
			columns,
			{"label": _("YRP Adv"), "fieldname": "yrp_advance", "fieldtype": "Currency", "width": 110},
		)
		for row in rows:
			if not isinstance(row, dict):
				continue
			if row.get("employment_type") == "Piece Rate":
				emp_data = piece_totals.get(row.get("employee")) or {}
				row["shift_count"] = 0
				row["rate"] = 0
				row["amount"] = flt(emp_data.get("piece_amount"), 2)
				row["yrp_advance"] = flt(emp_data.get("yrp_advance"), 2)
			else:
				row.setdefault("yrp_advance", 0)
		return columns, rows

	# PF View
	msg_log = getattr(frappe.local, "message_log", None)
	msg_count = len(msg_log) if isinstance(msg_log, list) else None
	try:
		emp_records = (
			site.call(
				"frappe.client.get_list",
				doctype="Employee",
				fields=["name", "sd_minimum_wages", "sd_uan", "sd_esic", "sd_esic_uan_date"],
				filters=[["name", "in", piece_emp_ids]],
				limit_page_length=0,
			)
			or []
		)
	except Exception:
		if msg_count is not None:
			del msg_log[msg_count:]
		emp_records = (
			site.call(
				"frappe.client.get_list",
				doctype="Employee",
				fields=["name", "sd_minimum_wages", "sd_uan", "sd_esic"],
				filters=[["name", "in", piece_emp_ids]],
				limit_page_length=0,
			)
			or []
		)
	emp_map = {rec["name"]: rec for rec in emp_records if isinstance(rec, dict) and rec.get("name")}

	_insert_column(
		columns,
		{"label": _("OT Shifts"), "fieldname": "ot_shifts", "fieldtype": "Float", "width": 100},
		after="payable_days",
	)
	_insert_column(
		columns,
		{"label": _("Total Shifts"), "fieldname": "total_shifts", "fieldtype": "Float", "width": 105},
		after="ot_shifts",
	)
	_insert_column(
		columns,
		{"label": _("Piece Amount"), "fieldname": "piece_amount", "fieldtype": "Currency", "width": 120},
		before="gross_salary",
	)
	_insert_column(
		columns,
		{"label": _("YRP Adv"), "fieldname": "yrp_advance", "fieldtype": "Currency", "width": 110},
		after="advance",
	)

	date_fieldnames = [
		fieldname
		for col in columns
		if (fieldname := _column_fieldname(col)) and ISO_DATE_RE.match(str(fieldname))
	]

	for row in rows:
		if not isinstance(row, dict):
			continue
		if row.get("employment_type") != "Piece Rate":
			row.setdefault("ot_shifts", 0)
			row.setdefault("total_shifts", 0)
			row.setdefault("piece_amount", 0)
			row.setdefault("yrp_advance", 0)
			continue

		emp_id = row.get("employee")
		emp_data = piece_totals.get(emp_id) or {}
		emp_meta = emp_map.get(emp_id) or {}
		min_wages = flt(emp_meta.get("sd_minimum_wages"))
		uan = (emp_meta.get("sd_uan") if "sd_uan" in emp_meta else row.get("uan")) or ""
		esic = (emp_meta.get("sd_esic") if "sd_esic" in emp_meta else row.get("esic")) or ""
		esic_uan_date = emp_meta.get("sd_esic_uan_date")
		daily_amounts = emp_data.get("daily_amounts") or {}
		daily_amounts_by_date = {str(date_iso)[:10]: flt(amt, 2) for date_iso, amt in daily_amounts.items()}
		pf_esi = _calculate_piece_rate_pf_esi(
			daily_amounts_by_date, min_wages, esic, uan, esic_uan_date=esic_uan_date
		)

		for date_key in date_fieldnames:
			day_amount = daily_amounts_by_date.get(date_key, 0.0)
			if day_amount > 0:
				day_slab = pf_esi["daily_slabs"].get(date_key, 0.0) if pf_esi["total_shifts"] > 0 else 0.0
				row[date_key] = _format_pf_view_piece_day(day_slab, day_amount)
			else:
				row[date_key] = ""

		welfare_fund = flt(row.get("welfare_fund") or 0)
		total_working_days = (
			row.get("total_working_days")
			if row.get("total_working_days") not in (None, "")
			else (date_diff(to_date, from_date) + 1)
		)
		lop_days = flt(max(flt(total_working_days) - flt(pf_esi["payable_days"]), 0), 2)
		piece_amount = flt(emp_data.get("piece_amount"), 2)
		yrp_advance = flt(emp_data.get("yrp_advance"), 2)
		total_deduction = flt(pf_esi["pf"] + pf_esi["esi"] + welfare_fund, 2)
		take_home = flt(piece_amount - total_deduction, 2)
		fixed_min_wages = _round_half_up(min_wages)

		row.update(
			{
				"uan": uan,
				"esic": esic,
				"total_working_days": total_working_days,
				"fl": flt(row.get("fl") or 0),
				"present_days": pf_esi["payable_days"],
				"cl": 0,
				"lop_days": lop_days,
				"payable_days": pf_esi["payable_days"],
				"ot_shifts": pf_esi["ot_shifts"],
				"total_shifts": pf_esi["total_shifts"],
				"ot_hours": flt(pf_esi["ot_shifts"] / 0.25, 2),
				"fixed_salary": fixed_min_wages,
				"basic_da": fixed_min_wages,
				"hra": 0,
				"others": 0,
				"payable_basic_da": pf_esi["pf_salary"],
				"payable_hra": 0,
				"payable_others": 0,
				"pf_salary": pf_esi["pf_salary"],
				"ot_salary": pf_esi["ot_salary"],
				"piece_amount": piece_amount,
				"gross_salary": pf_esi["gross_salary"],
				"esi": pf_esi["esi"],
				"pf": pf_esi["pf"],
				"pt": 0,
				"welfare_fund": welfare_fund,
				"lunch": 0,
				"cug": 0,
				"advance": 0,
				"yrp_advance": yrp_advance,
				"lic": 0,
				"total_deduction": total_deduction,
				"take_home": take_home,
			}
		)

	return columns, rows


def has_any_role(roles):
	return frappe.session.user == "Administrator" or bool(roles & set(frappe.get_roles()))


def check_payroll_user():
	if not has_any_role(USER_ROLES):
		frappe.throw(_("Only an HR User or HR Manager can use Payroll Process"), frappe.PermissionError)


def check_payroll_manager(action):
	if not has_any_role(MANAGER_ROLES):
		frappe.throw(_("Only an HR Manager can {0}").format(action), frappe.PermissionError)


def get_capability():
	"""Payroll card flags: yrp-site roles decide, and the HR site connection must be configured."""
	hr_site = HrSite.from_settings()
	is_user = hr_site.is_configured and has_any_role(USER_ROLES)
	is_manager = is_user and has_any_role(MANAGER_ROLES)
	return {
		"label": _("Payroll Process"),
		"can_read": is_user,
		"can_create": is_user,
		"can_submit": is_manager,
		"can_approve_pf": is_manager,
		"desk_url": hr_site.url if is_user else "",
	}


def get_server_messages(payload):
	"""Messages the HR site showed the user: thrown messages first, else every message; never tracebacks."""
	messages = [json.loads(entry) for entry in json.loads(payload.get("_server_messages") or "[]")]
	thrown = [entry for entry in messages if isinstance(entry, dict) and entry.get("raise_exception")]
	texts = [entry.get("message") if isinstance(entry, dict) else entry for entry in (thrown or messages)]
	return [str(text) for text in texts if text]


def get_exception_class(exc_type):
	if exc_type in PASSTHROUGH_EXCEPTIONS:
		return getattr(frappe.exceptions, exc_type)
	return frappe.ValidationError


class PayrollHrSite:
	"""SD Payroll Process on the HR site through its REST API; requests run as the API key's user."""

	def __init__(self, hr_site):
		self.hr_site = hr_site

	@classmethod
	def connect(cls):
		hr_site = HrSite.from_settings()
		if not hr_site.is_configured:
			frappe.throw(_(NOT_CONFIGURED_MESSAGE), title=_("HR configuration required"))
		return cls(hr_site)

	def request(self, method, path, **kwargs):
		kwargs.setdefault("is_write", method != "get")
		response = self.hr_site.send(method, path, "payroll", check_status=False, **kwargs)
		payload = None
		try:
			payload = response.json()
		except ValueError:
			pass
		if not isinstance(payload, dict):
			throw_request_failure("payroll", "InvalidJSON", response.status_code)
		if response.status_code >= 400:
			self.throw_hr_error(response.status_code, payload)
		return payload

	def throw_hr_error(self, status, payload):
		messages = get_server_messages(payload)
		is_auth_failure = status in (401, 403) and payload.get("exc_type") not in PASSTHROUGH_EXCEPTIONS
		if not messages or is_auth_failure:
			throw_request_failure("payroll", "HTTPError", status)
		message = "\n".join(messages).replace('href="/app/', f'href="{self.hr_site.url}/app/')
		frappe.throw(message, get_exception_class(payload.get("exc_type")), title=_("HR site"))

	def call(self, method_path, /, timeout=None, **args):
		options = {"timeout": timeout} if timeout else {}
		return self.request("post", f"/api/method/{method_path}", json=args, **options).get("message")

	def get_list(self, doctype, fields, filters, limit, order_by=None):
		params = {"fields": json.dumps(fields), "filters": json.dumps(filters), "limit_page_length": limit}
		if order_by:
			params["order_by"] = order_by
		return self.request("get", resource_path(doctype), params=params).get("data") or []

	def get_doc(self, doctype, name):
		return self.request("get", resource_path(doctype, name)).get("data")

	def update_doc(self, doctype, name, values):
		return self.request("put", resource_path(doctype, name), json=values).get("data")

	def delete_doc(self, doctype, name):
		return self.request("delete", resource_path(doctype, name))


def resource_path(doctype, name=None):
	path = f"/api/resource/{quote(doctype, safe='')}"
	return f"{path}/{quote(str(name), safe='')}" if name else path


def connect_as_user():
	check_payroll_user()
	return PayrollHrSite.connect()


@frappe.whitelist()
def get_weekly_report(filters):
	site = connect_as_user()
	parsed_filters = frappe.parse_json(filters)
	message = (
		site.call(
			"frappe.desk.query_report.run",
			report_name=WEEKLY_REPORT_NAME,
			filters=parsed_filters,
			ignore_prepared_report=1,
			timeout=LONG_TIMEOUT_SECONDS,
		)
		or {}
	)
	columns = message.get("columns") or []
	rows = message.get("result") or []
	columns, rows = _enrich_weekly_report_piece_rate(columns, rows, parsed_filters or {}, site)
	return {"columns": columns, "rows": rows}


@frappe.whitelist()
def find_existing_process(company, from_date, to_date, branch=None, employment_type=None, employees=None):
	"""Mirrors the HR validate_duplicate: an open or submitted process sharing a day, same unit and employment type (empty = all).
	When `employees` is provided, checks overlap at the employee level across all overlapping processes of the company."""
	filters = [
		["company", "=", company],
		["from_date", "<=", to_date],
		["to_date", ">=", from_date],
		["docstatus", "<", 2],
	]
	site = connect_as_user()
	rows = site.get_list(PAYROLL_DOCTYPE, OVERLAP_FIELDS, filters, limit=0)
	if not rows:
		return None
	parsed = frappe.parse_json(employees) if employees else []
	requested = list(dict.fromkeys(emp for emp in (parsed or []) if emp))
	if not requested:
		matching = [
			row
			for row in rows
			if (not branch or not row.get("branch") or row["branch"] == branch)
			and (
				not employment_type
				or not row.get("employment_type")
				or row["employment_type"] == employment_type
			)
		]
		return matching[0] if matching else None
	covered = {}
	for proc in rows:
		doc = site.get_doc(PAYROLL_DOCTYPE, proc["name"]) or {}
		is_submitted = cint(proc.get("docstatus")) == 1
		for row in doc.get("employees") or []:
			if is_submitted and not row.get("salary_slip"):
				continue
			emp = row.get("employee")
			if emp:
				covered.setdefault(emp, proc)
	covered_ids = [emp for emp in requested if emp in covered]
	if not covered_ids:
		return None
	remaining_count = len(requested) - len(covered_ids)
	covering_names = {covered[emp]["name"] for emp in covered_ids}
	covering_processes = [proc for proc in rows if proc["name"] in covering_names]
	return {
		**covering_processes[0],
		"all_covered": remaining_count == 0,
		"covered_count": len(covered_ids),
		"remaining_count": remaining_count,
		"processes": covering_processes,
	}


def _attach_yrp_piece_info(doc):
	"""Attach read-only YRP Work Entry advance info and draft count onto a Payroll Process doc."""
	if not isinstance(doc, dict):
		return doc
	from_date = doc.get("from_date")
	to_date = doc.get("to_date")
	if not from_date or not to_date:
		return doc
	rows = doc.get("employees") or []
	employees = [row.get("employee") for row in rows if isinstance(row, dict) and row.get("employee")]
	totals = get_payroll_piece_totals(from_date, to_date, employees=employees) if employees else {}
	is_unsubmitted = cint(doc.get("docstatus")) == 0
	for row in rows:
		if not isinstance(row, dict):
			continue
		live_yrp_advance = flt((totals.get(row.get("employee")) or {}).get("yrp_advance"), 2)
		if is_unsubmitted:
			row["yrp_advance"] = live_yrp_advance
		elif "yrp_advance" in row and flt(row.get("yrp_advance"), 2) > 0:
			row["yrp_advance"] = flt(row.get("yrp_advance"), 2)
		else:
			row["yrp_advance"] = live_yrp_advance
	is_piece_rate = doc.get("employment_type") == "Piece Rate" or any(
		isinstance(row, dict) and row.get("employment_type") == "Piece Rate" for row in rows
	)
	doc["yrp_draft_work_entries"] = (
		get_payroll_draft_work_entry_count(from_date, to_date, employees=employees) if is_piece_rate else 0
	)
	return doc


@frappe.whitelist(methods=["POST"])
def create_process(filters):
	site = connect_as_user()
	parsed_filters = frappe.parse_json(filters) or {}
	from_date = parsed_filters.get("from_date") if isinstance(parsed_filters, dict) else None
	to_date = parsed_filters.get("to_date") if isinstance(parsed_filters, dict) else None
	yrp_piece_data = get_payroll_piece_totals(from_date, to_date)
	return site.call(
		CREATE_METHOD,
		filters=parsed_filters,
		yrp_piece_data=yrp_piece_data,
		timeout=LONG_TIMEOUT_SECONDS,
	)


@frappe.whitelist()
def get_recent_processes(limit=10):
	limit = min(max(cint(limit), 1), MAX_RECENT)
	return connect_as_user().get_list(PAYROLL_DOCTYPE, RECENT_FIELDS, [], limit, order_by="modified desc")


def resolve_list_order(order_by):
	parts = str(order_by or "").strip().split()
	field = parts[0] if parts else ""
	direction = parts[1].lower() if len(parts) > 1 else "desc"
	if len(parts) > 2 or field not in LIST_SORT_FIELDS or direction not in LIST_SORT_DIRECTIONS:
		field, direction = "modified", "desc"
	if field == "name":
		return f"name {direction}"
	return f"{field} {direction}, name {direction}"


@frappe.whitelist()
def list_processes(
	start=0,
	page_length=50,
	search="",
	status="",
	company="",
	branch="",
	employment_type="",
	from_date="",
	to_date="",
	order_by="modified desc",
	include_counts=1,
):
	site = connect_as_user()
	start = max(cint(start), 0)
	page_length = min(max(cint(page_length), 1), MAX_LIST_PAGE_LENGTH)
	resolved_order = resolve_list_order(order_by)

	status = str(status or "").strip()
	if status and status not in LIST_STATUSES:
		frappe.throw(_("Invalid payroll process status: {0}").format(status))

	base_filters = []
	for fieldname, raw in (
		("company", company),
		("branch", branch),
		("employment_type", employment_type),
	):
		value = str(raw or "").strip()
		if value:
			base_filters.append([fieldname, "=", value])
	from_value = str(from_date or "").strip()
	if from_value:
		base_filters.append(["to_date", ">=", from_value])
	to_value = str(to_date or "").strip()
	if to_value:
		base_filters.append(["from_date", "<=", to_value])

	filters = [*base_filters, ["status", "=", status]] if status else base_filters
	query = str(search or "").strip()
	or_filters = (
		[[field, "like", f"%{query}%"] for field in ("name", "branch", "employment_type", "company")]
		if query
		else None
	)

	rows = (
		site.call(
			"frappe.client.get_list",
			doctype=PAYROLL_DOCTYPE,
			fields=LIST_FIELDS,
			filters=filters,
			or_filters=or_filters,
			order_by=resolved_order,
			limit_start=start,
			limit_page_length=page_length,
		)
		or []
	)

	if cint(include_counts):
		grouped = (
			site.call(
				"frappe.client.get_list",
				doctype=PAYROLL_DOCTYPE,
				fields=["status", "count(name) as count"],
				filters=base_filters,
				or_filters=or_filters,
				group_by="status",
				limit_page_length=0,
			)
			or []
		)
		by_status = {row["status"]: cint(row["count"]) for row in grouped if row.get("status")}
		status_counts = {"__all__": sum(cint(row.get("count")) for row in grouped), **by_status}
		total = status_counts.get(status, 0) if status else status_counts["__all__"]
	else:
		status_counts = None
		total = None

	return {
		"rows": rows,
		"total": total,
		"status_counts": status_counts,
		"has_more": len(rows) == page_length and (total is None or start + len(rows) < total),
	}


@frappe.whitelist()
def get_process(name):
	doc = connect_as_user().get_doc(PAYROLL_DOCTYPE, name)
	return _attach_yrp_piece_info(doc)


def _parse_process_names(names):
	parsed = frappe.parse_json(names) if isinstance(names, str) else names
	if not isinstance(parsed, (list, tuple)):
		frappe.throw(_("Select at least one Payroll Process."))
	cleaned = list(
		dict.fromkeys(str(name).strip() for name in parsed if name is not None and str(name).strip())
	)
	if not cleaned:
		frappe.throw(_("Select at least one Payroll Process."))
	if len(cleaned) > MAX_BULK_PROCESSES:
		frappe.throw(_("Select at most {0} Payroll Processes at a time.").format(MAX_BULK_PROCESSES))
	return cleaned


@frappe.whitelist(methods=["POST"])
def delete_processes(names):
	check_payroll_user()
	check_payroll_manager(_("delete the payroll"))
	site = PayrollHrSite.connect()
	names = _parse_process_names(names)
	docs = (
		site.call(
			"frappe.client.get_list",
			doctype=PAYROLL_DOCTYPE,
			fields=["name", "docstatus", "status"],
			filters=[["name", "in", names]],
			limit_page_length=len(names),
		)
		or []
	)
	by_name = {d["name"]: d for d in docs}
	deleted = []
	skipped = []
	for name in names:
		if name not in by_name:
			skipped.append({"name": name, "reason": "Not found"})
		elif cint(by_name[name].get("docstatus")) == 1 or by_name[name].get("status") == "Submitted":
			skipped.append({"name": name, "reason": "Submitted process cannot be deleted"})
		else:
			msg_count = len(getattr(frappe.local, "message_log", None) or [])
			try:
				site.delete_doc(PAYROLL_DOCTYPE, name)
			except Exception as exc:
				if getattr(frappe.local, "message_log", None) is not None:
					del frappe.local.message_log[msg_count:]
				skipped.append({"name": name, "reason": str(exc).strip() or _("Failed")})
			else:
				deleted.append(name)
	return {"deleted": deleted, "skipped": skipped}


@frappe.whitelist(methods=["POST"])
def cancel_processes(names):
	check_payroll_user()
	check_payroll_manager(_("cancel the payroll"))
	site = PayrollHrSite.connect()
	names = _parse_process_names(names)
	docs = (
		site.call(
			"frappe.client.get_list",
			doctype=PAYROLL_DOCTYPE,
			fields=["name", "docstatus", "status"],
			filters=[["name", "in", names]],
			limit_page_length=len(names),
		)
		or []
	)
	by_name = {d["name"]: d for d in docs}
	cancelled = []
	skipped = []
	for name in names:
		if name not in by_name:
			skipped.append({"name": name, "reason": "Not found"})
		elif cint(by_name[name].get("docstatus")) != 1 and by_name[name].get("status") != "Submitted":
			skipped.append({"name": name, "reason": "Only Submitted processes can be cancelled"})
		else:
			msg_count = len(getattr(frappe.local, "message_log", None) or [])
			try:
				site.call(
					"frappe.client.cancel",
					doctype=PAYROLL_DOCTYPE,
					name=name,
					timeout=LONG_TIMEOUT_SECONDS,
				)
			except Exception as exc:
				if getattr(frappe.local, "message_log", None) is not None:
					del frappe.local.message_log[msg_count:]
				skipped.append({"name": name, "reason": str(exc).strip() or _("Failed")})
			else:
				cancelled.append(name)
	return {"cancelled": cancelled, "skipped": skipped}


@frappe.whitelist(methods=["POST"])
def save_process_rows(name, modified, employees):
	"""Saves every row: a missing row is deleted on the HR site; `modified` guards against stale saves."""
	hr_site = connect_as_user()
	employees = frappe.parse_json(employees) or []
	current = hr_site.get_doc(PAYROLL_DOCTYPE, name) or {}
	if modified != current.get("modified"):
		frappe.throw(
			_("This Payroll Process was changed by someone else. Reload to see the latest."),
			frappe.TimestampMismatchError,
		)
	check_rows_belong(current, employees)
	if current.get("status") == "PF Pending":
		# The HR site sees only the API user, an HR Manager, so only the yrp role decides who may save now.
		check_payroll_manager(_("change wages while PF approval is pending"))
	from_date = current.get("from_date")
	to_date = current.get("to_date")
	row_emp_by_name = {
		row.get("name"): row.get("employee")
		for row in (current.get("employees") or [])
		if isinstance(row, dict) and row.get("name") and row.get("employee")
	}
	if from_date and to_date:
		emp_ids = list(
			dict.fromkeys(
				emp_id
				for row in employees
				if isinstance(row, dict)
				and (emp_id := (row.get("employee") or row_emp_by_name.get(row.get("name"))))
			)
		)
		totals = get_payroll_piece_totals(from_date, to_date, employees=emp_ids) if emp_ids else {}
	else:
		totals = {}
	cleaned_employees = []
	for row in employees:
		if not isinstance(row, dict):
			cleaned_employees.append(row)
			continue
		row_copy = {k: v for k, v in row.items() if k not in YRP_READONLY_ROW_FIELDS}
		if from_date and to_date:
			emp_id = row.get("employee") or row_emp_by_name.get(row.get("name"))
			if emp_id:
				row_copy["yrp_advance"] = flt((totals.get(emp_id) or {}).get("yrp_advance"), 2)
			else:
				row_copy["yrp_advance"] = flt(row.get("yrp_advance"), 2)
		elif "yrp_advance" in row_copy:
			row_copy["yrp_advance"] = flt(row_copy.get("yrp_advance"), 2)
		cleaned_employees.append(row_copy)
	updated = hr_site.update_doc(
		PAYROLL_DOCTYPE, name, {"modified": modified, "employees": cleaned_employees}
	)
	return _attach_yrp_piece_info(updated)


def check_rows_belong(current, employees):
	"""Row names must be rows of this process, so a save cannot pull rows out of another one."""
	own = {row.get("name") for row in current.get("employees") or []}
	foreign = [row.get("name") for row in employees if row.get("name") and row.get("name") not in own]
	if foreign:
		frappe.throw(_("These rows are not part of this Payroll Process: {0}").format(", ".join(foreign)))


def _build_yrp_advances_map(proc):
	from_date = proc.get("from_date")
	to_date = proc.get("to_date")
	if not from_date or not to_date:
		return None
	emp_ids = list(
		dict.fromkeys(
			row.get("employee")
			for row in (proc.get("employees") or [])
			if isinstance(row, dict) and row.get("employee")
		)
	)
	totals = (
		get_payroll_piece_totals(from_date, to_date, employees=emp_ids)
		if emp_ids
		else get_payroll_piece_totals(from_date, to_date)
	) or {}
	yrp_advances = {
		emp: flt((totals.get(emp) or {}).get("yrp_advance"), 2)
		for emp in emp_ids
	}
	for emp, data in totals.items():
		yrp_advances.setdefault(emp, flt((data or {}).get("yrp_advance"), 2))
	return yrp_advances


@frappe.whitelist(methods=["POST"])
def run_process_action(name, method, args=None):
	if method not in PROCESS_ACTIONS:
		frappe.throw(_("Unknown payroll action: {0}").format(method))
	if method in MANAGER_ACTIONS:
		check_payroll_manager(_(MANAGER_ACTIONS[method]))
	args = frappe.parse_json(args) or {}
	if not isinstance(args, dict):
		frappe.throw(_("Payroll action arguments must be an object"))
	if method == "reject_pf" and not str(args.get("reason") or "").strip():
		frappe.throw(_("A rejection reason is required."))
	if method == "update_employee_details":
		check_employee_changes(args.get("changes"))
	site = connect_as_user()
	method_args = dict(args)
	if method == "refetch":
		proc = site.get_doc(PAYROLL_DOCTYPE, name) or {}
		method_args["yrp_piece_data"] = get_payroll_piece_totals(
			proc.get("from_date"),
			proc.get("to_date"),
		)
	elif method in SYNC_YRP_ADVANCE_ACTIONS:
		proc = site.get_doc(PAYROLL_DOCTYPE, name) or {}
		yrp_advances = _build_yrp_advances_map(proc)
		if yrp_advances is not None:
			method_args["yrp_advances"] = yrp_advances
	timeout = LONG_TIMEOUT_SECONDS if method in ("submit_with_options", "refetch") else None
	result = site.call(
		"frappe.handler.run_doc_method",
		dt=PAYROLL_DOCTYPE,
		dn=name,
		method=method,
		args=method_args,
		timeout=timeout,
	)
	if isinstance(result, dict):
		if isinstance(result.get("doc"), dict):
			_attach_yrp_piece_info(result["doc"])
		else:
			_attach_yrp_piece_info(result)
	return result


def check_employee_changes(changes):
	"""Only bank details and staff salary; approving a bank account needs an HR Manager on the yrp side."""
	changes = frappe.parse_json(changes) or {}
	if not isinstance(changes, dict) or not all(isinstance(values, dict) for values in changes.values()):
		frappe.throw(_("Employee changes must map each employee to its field values"))
	fields = {field for values in changes.values() for field in values}
	unknown = fields - EMPLOYEE_DETAIL_FIELDS - {BANK_STATUS_FIELD}
	if unknown:
		frappe.throw(
			_("These Employee fields cannot be changed here: {0}").format(", ".join(sorted(unknown)))
		)
	if BANK_STATUS_FIELD in fields:
		check_payroll_manager(_("approve or reject bank accounts"))


@frappe.whitelist()
def get_employee_profiles(employees, fields):
	employees = sorted(set(frappe.parse_json(employees) or []))
	fields = frappe.parse_json(fields) or []
	unknown = set(fields) - PROFILE_FIELDS
	if unknown:
		frappe.throw(_("Employee fields not allowed: {0}").format(", ".join(sorted(unknown))))
	if not employees:
		return []
	# POST keeps a long employee list out of the URL, which proxies cap at a few KB.
	return connect_as_user().call(
		"frappe.client.get_list",
		doctype="Employee",
		fields=fields,
		filters=[["name", "in", employees]],
		limit_page_length=0,
	)


@frappe.whitelist()
def get_salary_slip_count(name):
	filters = [["payroll_process", "=", name], ["docstatus", "<", 2]]
	return cint(
		connect_as_user().call("frappe.client.get_count", doctype=SALARY_SLIP_DOCTYPE, filters=filters)
	)


@frappe.whitelist()
def search_link(doctype, txt="", filters=None, page_length=20):
	"""HR-site values for the Weekly Employee Report filters."""
	if doctype not in LINK_DOCTYPES:
		frappe.throw(_("Search is not allowed for {0}").format(doctype), frappe.PermissionError)
	filters = frappe.parse_json(filters) or {}
	if not isinstance(filters, dict) or set(filters) - SEARCH_FILTER_FIELDS:
		frappe.throw(_("Search filters allowed: {0}").format(", ".join(sorted(SEARCH_FILTER_FIELDS))))
	payload = connect_as_user().request(
		"post",
		"/api/method/frappe.desk.search.search_link",
		json={
			"doctype": doctype,
			"txt": txt or "",
			"filters": filters,
			"page_length": min(max(cint(page_length), 1), MAX_RECENT),
		},
	)
	# Older Frappe versions put the rows in `results` instead of `message`.
	rows = payload.get("message") or payload.get("results") or []
	return [
		{
			"name": row.get("value"),
			"label": row.get("label") or row.get("value"),
			"description": row.get("description"),
		}
		for row in rows
	]


def _build_process_export_rows(doc) -> list[list]:
	header = [label for label, _field in EXPORT_COLUMNS]
	data_rows = []
	for row in doc.get("employees") or []:
		if not isinstance(row, dict):
			continue
		data_rows.append([row.get(field) for _label, field in EXPORT_COLUMNS])
	return [header, *data_rows]


@frappe.whitelist(methods=["POST"])
def export_process_excel(title=None, rows=None, name=None):
	"""Download an Excel file for all employee rows of a Payroll Process."""
	check_payroll_user()
	if rows is None:
		process_name = str(name or title or "").strip()
		if not process_name:
			frappe.throw(_("There are no report rows to export."))
		doc = _attach_yrp_piece_info(connect_as_user().get_doc(PAYROLL_DOCTYPE, process_name) or {})
		export_rows = validate_rows(_build_process_export_rows(doc))
		safe_title = (
			str(title or doc.get("name") or process_name or "Payroll Process").strip() or "Payroll Process"
		)
	else:
		safe_title = str(title or "Payroll Process").strip() or "Payroll Process"
		export_rows = validate_rows(frappe.parse_json(rows))
	sheet_name = safe_title[:31]
	provide_binary_file(safe_title, "xlsx", make_xlsx(export_rows, sheet_name).getvalue())

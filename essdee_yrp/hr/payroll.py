import json
from urllib.parse import quote

import frappe
from frappe import _
from frappe.desk.utils import provide_binary_file
from frappe.utils import cint
from frappe.utils.xlsxutils import make_xlsx

from essdee_yrp.hr.hr_site import HrSite, throw_request_failure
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
MAX_RECENT = 50
NOT_CONFIGURED_MESSAGE = "Configure the HR Site URL, API Key and API Secret in MRP Settings"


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
	message = (
		connect_as_user().call(
			"frappe.desk.query_report.run",
			report_name=WEEKLY_REPORT_NAME,
			filters=frappe.parse_json(filters),
			ignore_prepared_report=1,
			timeout=LONG_TIMEOUT_SECONDS,
		)
		or {}
	)
	return {"columns": message.get("columns") or [], "rows": message.get("result") or []}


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


@frappe.whitelist(methods=["POST"])
def create_process(filters):
	return connect_as_user().call(
		CREATE_METHOD, filters=frappe.parse_json(filters), timeout=LONG_TIMEOUT_SECONDS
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
	return connect_as_user().get_doc(PAYROLL_DOCTYPE, name)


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
	return hr_site.update_doc(PAYROLL_DOCTYPE, name, {"modified": modified, "employees": employees})


def check_rows_belong(current, employees):
	"""Row names must be rows of this process, so a save cannot pull rows out of another one."""
	own = {row.get("name") for row in current.get("employees") or []}
	foreign = [row.get("name") for row in employees if row.get("name") and row.get("name") not in own]
	if foreign:
		frappe.throw(_("These rows are not part of this Payroll Process: {0}").format(", ".join(foreign)))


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
	timeout = LONG_TIMEOUT_SECONDS if method in ("submit_with_options", "refetch") else None
	return connect_as_user().call(
		"frappe.handler.run_doc_method",
		dt=PAYROLL_DOCTYPE,
		dn=name,
		method=method,
		args=args,
		timeout=timeout,
	)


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


@frappe.whitelist(methods=["POST"])
def export_process_excel(title, rows):
	"""Download an Excel file for all employee rows of a Payroll Process."""
	check_payroll_user()
	safe_title = str(title or "Payroll Process").strip() or "Payroll Process"
	export_rows = validate_rows(frappe.parse_json(rows))
	sheet_name = safe_title[:31]
	provide_binary_file(safe_title, "xlsx", make_xlsx(export_rows, sheet_name).getvalue())

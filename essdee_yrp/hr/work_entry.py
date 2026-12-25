import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, getdate, now_datetime, today
from yrp.attribute_read_context import attribute_read_scope

from essdee_yrp.cutting.reports import build_daily_production_report
from essdee_yrp.essdee_yrp.doctype.sd_yrp_work_entry.sd_yrp_work_entry import (
	CUTTING_ALLOWED_UOMS,
	FINISHING_OPERATIONS,
	RATE_STATUS_PRIORITY,
	format_unapproved_rate_error,
	get_best_cutting_rate_for,
	get_best_rate_for,
	get_cutting_uom_factor,
	get_lot_set_parts_map,
	get_uom_factor,
)
from essdee_yrp.web_common import parse_mapping

OPERATION_DOCTYPE = "SD YRP Work Entry Operation"
RATE_DOCTYPE = "SD YRP Work Entry Item Rate"
WORK_ENTRY_DOCTYPE = "SD YRP Work Entry"
WORK_ENTRY_DETAIL_DOCTYPE = "SD YRP Work Entry Detail"

MANAGER_ROLES = frozenset({"HR Manager", "Factory Manager", "Production Manager", "System Manager"})
FINISHING_ROLES = frozenset({"Finishing User"}) | MANAGER_ROLES
CUTTING_ROLES = frozenset({"Cutting User"}) | MANAGER_ROLES
USER_ROLES = FINISHING_ROLES | CUTTING_ROLES

FINISHING_SCOPE_OPERATIONS = ["Ironing", "Packing", "Box Folding"]
CUTTING_SCOPE_OPERATIONS = ["Cutting"]
DEPARTMENT_SCOPES = frozenset({"", "finishing", "cutting"})

ALL_OPERATIONS = ["Ironing", "Packing", "Box Folding", "Cutting", "Sewing"]
CUTTING_DESIGNATIONS = [
	"CUTTER",
	"CUTTING MASTER",
	"HAND CUTTER",
	"SPREADER OPERATOR",
	"FUSHING OPERATOR",
	"FUSING OPERATOR",
	"Cutter",
	"Fushing Operator",
]
FINISHING_DESIGNATIONS = [
	"IRONER",
	"PACKER",
	"HELPER",
	"COUNTING HELPER",
	"Ironer",
	"Packer",
	"Ironing & Packing Helper",
]
UNITS = ["Unit - 1", "Unit - 2"]
DEFAULT_UNIT = "Unit - 2"
UOMS = ["Pcs", "Set", "Dozen"]
CUTTING_UOMS = ["Pcs", "Dozen"]
DEFAULT_UOM = "Pcs"

GRN_PROCESS_TO_OPERATION = {
	"Stitching": "Sewing",
	"Sewing": "Sewing",
	"Ironing": "Ironing",
	"Packing": "Packing",
	"Box Folding": "Box Folding",
	"Cutting": "Cutting",
}

RATE_STATUSES = frozenset({"Pending", "Approved", "Rejected", "Expired"})
WORK_ENTRY_STATUSES = frozenset({"Draft", "Submitted", "Cancelled"})
WORK_ENTRY_TYPES = frozenset({"Manual", "Cutting"})
LOCAL_LINK_DOCTYPES = frozenset({"Item", "SD YRP Lot", "SD YRP Work Entry Operation", "UOM"})

MAX_PAGE_LENGTH = 200
MAX_LINK_PAGE_LENGTH = 50

RATE_LIST_FIELDS = [
	"name",
	"item",
	"operation",
	"uom",
	"rate",
	"status",
	"note",
	"requested_by",
	"requested_on",
	"approver",
	"decided_by",
	"decided_on",
	"rejection_reason",
	"modified",
	"creation",
]

RATE_EDITABLE_FIELDS = ("item", "operation", "uom", "rate", "note", "approver")

WORK_ENTRY_LIST_FIELDS = [
	"name",
	"entry_type",
	"date",
	"unit",
	"cutting_location",
	"employee",
	"employee_name",
	"employee_designation",
	"status",
	"docstatus",
	"advance",
	"remarks",
	"total_qty",
	"total_excess_qty",
	"total_rate",
	"total_amount",
	"net_amount",
	"modified",
	"creation",
]

WORK_ENTRY_HEADER_FIELDS = (
	"entry_type",
	"date",
	"unit",
	"cutting_location",
	"employee",
	"employee_name",
	"employee_designation",
	"advance",
	"remarks",
)

WORK_ENTRY_DETAIL_FIELDS = (
	"lot",
	"item",
	"operation",
	"cutter",
	"employee",
	"employee_name",
	"uom",
	"qty",
	"excess_qty",
	"rate",
	"rate_source",
	"remarks",
)


def _has_any_role(roles) -> bool:
	return frappe.session.user == "Administrator" or bool(roles & set(frappe.get_roles()))


def _is_manager() -> bool:
	return _has_any_role(MANAGER_ROLES)


def _check_user() -> None:
	if not _has_any_role(USER_ROLES):
		frappe.throw(
			_(
				"Only authorized Finishing, Cutting, Production Manager, Factory Manager, HR Manager, "
				"or System Manager users can access Rate List and Work Entry."
			),
			frappe.PermissionError,
		)


def _check_manager(action: str) -> None:
	_check_user()
	if not _is_manager():
		frappe.throw(
			_("Only an HR Manager, Factory Manager, or Production Manager can {0}.").format(action),
			frappe.PermissionError,
		)


def _normalize_department_scope(department_scope="") -> str:
	scope = str(department_scope or "").strip().lower()
	if scope not in DEPARTMENT_SCOPES:
		frappe.throw(_("Invalid department scope: {0}").format(department_scope), frappe.ValidationError)
	return scope


def _check_scope_access(department_scope="") -> str:
	_check_user()
	scope = _normalize_department_scope(department_scope)
	if scope == "finishing" and not _has_any_role(FINISHING_ROLES):
		frappe.throw(
			_("You do not have permission to access Finishing Work Entry or Rate List."),
			frappe.PermissionError,
		)
	if scope == "cutting" and not _has_any_role(CUTTING_ROLES):
		frappe.throw(
			_("You do not have permission to access Cutting Work Entry or Rate List."),
			frappe.PermissionError,
		)
	return scope


def _can_access_entry_type(entry_type: str) -> bool:
	if _is_manager():
		return True
	if entry_type == "Cutting":
		return _has_any_role(CUTTING_ROLES)
	return _has_any_role(FINISHING_ROLES)


def _check_entry_type_access(entry_type: str, department_scope: str = "") -> None:
	normalized_type = str(entry_type or "Manual").strip() or "Manual"
	scope = _normalize_department_scope(department_scope)
	if not _can_access_entry_type(normalized_type):
		frappe.throw(
			_("You do not have permission to access {0} Work Entries.").format(normalized_type),
			frappe.PermissionError,
		)
	if scope == "finishing" and normalized_type != "Manual":
		frappe.throw(
			_("Cutting Work Entries cannot be accessed from Finishing Work Entry."),
			frappe.PermissionError,
		)
	if scope == "cutting" and normalized_type != "Cutting":
		frappe.throw(
			_("Manual Work Entries cannot be accessed from Cutting Work Entry."),
			frappe.PermissionError,
		)


def _check_operation_access(operation: str, department_scope: str = "") -> None:
	op = str(operation or "").strip()
	scope = _normalize_department_scope(department_scope)
	if not _is_manager():
		allowed_by_role: set[str] = set()
		if _has_any_role(FINISHING_ROLES):
			allowed_by_role.update(FINISHING_SCOPE_OPERATIONS)
		if _has_any_role(CUTTING_ROLES):
			allowed_by_role.update(CUTTING_SCOPE_OPERATIONS)
		if op not in allowed_by_role:
			frappe.throw(
				_("You do not have permission to access operation {0}.").format(op),
				frappe.PermissionError,
			)
	if scope == "finishing" and op not in FINISHING_SCOPE_OPERATIONS:
		frappe.throw(
			_("Operation {0} is not allowed in Finishing Work Entry or Rate List.").format(op),
			frappe.PermissionError,
		)
	if scope == "cutting" and op not in CUTTING_SCOPE_OPERATIONS:
		frappe.throw(
			_("Operation {0} is not allowed in Cutting Work Entry or Rate List.").format(op),
			frappe.PermissionError,
		)


def _resolve_role_profile(department_scope: str = "") -> dict:
	scope = _normalize_department_scope(department_scope)
	roles = set(frappe.get_roles())
	if frappe.session.user == "Administrator" or bool(MANAGER_ROLES & roles):
		profile = {
			"role_profile": "manager",
			"role_label": "Production Manager",
			"allowed_operations": list(ALL_OPERATIONS),
			"allowed_designations": None,
			"entry_types": ["Manual", "Cutting"],
			"is_manager": True,
		}
	else:
		has_cutting = "Cutting User" in roles
		has_finishing = "Finishing User" in roles
		if has_cutting and not has_finishing:
			profile = {
				"role_profile": "cutting",
				"role_label": "Cutting",
				"allowed_operations": list(CUTTING_SCOPE_OPERATIONS),
				"allowed_designations": list(CUTTING_DESIGNATIONS),
				"entry_types": ["Cutting"],
				"is_manager": False,
			}
		elif has_finishing and not has_cutting:
			profile = {
				"role_profile": "finishing",
				"role_label": "Ironing & Packing",
				"allowed_operations": list(FINISHING_SCOPE_OPERATIONS),
				"allowed_designations": list(FINISHING_DESIGNATIONS),
				"entry_types": ["Manual"],
				"is_manager": False,
			}
		else:
			profile = {
				"role_profile": "dual",
				"role_label": "Finishing & Cutting",
				"allowed_operations": list(FINISHING_SCOPE_OPERATIONS) + list(CUTTING_SCOPE_OPERATIONS),
				"allowed_designations": None,
				"entry_types": ["Manual", "Cutting"],
				"is_manager": False,
			}

	if scope == "finishing":
		profile["allowed_operations"] = list(FINISHING_SCOPE_OPERATIONS)
		profile["entry_types"] = ["Manual"]
		if not profile["is_manager"]:
			profile["allowed_designations"] = list(FINISHING_DESIGNATIONS)
	elif scope == "cutting":
		profile["allowed_operations"] = list(CUTTING_SCOPE_OPERATIONS)
		profile["entry_types"] = ["Cutting"]
		if not profile["is_manager"]:
			profile["allowed_designations"] = list(CUTTING_DESIGNATIONS)

	return profile


def get_finishing_work_entry_capability() -> dict:
	allowed = _has_any_role(FINISHING_ROLES)
	return {
		"label": _("Finishing Work Entry"),
		"can_read": allowed,
		"can_create": allowed,
		"can_write": allowed,
		"can_submit": allowed,
	}


def get_finishing_rate_list_capability() -> dict:
	allowed = _has_any_role(FINISHING_ROLES)
	is_mgr = allowed and _is_manager()
	return {
		"label": _("Rate List"),
		"can_read": allowed,
		"can_create": allowed,
		"can_write": allowed,
		"can_approve": is_mgr,
	}


def get_cutting_work_entry_capability() -> dict:
	allowed = _has_any_role(CUTTING_ROLES)
	return {
		"label": _("Cutting Work Entry"),
		"can_read": allowed,
		"can_create": allowed,
		"can_write": allowed,
		"can_submit": allowed,
	}


def get_cutting_rate_list_capability() -> dict:
	allowed = _has_any_role(CUTTING_ROLES)
	is_mgr = allowed and _is_manager()
	return {
		"label": _("Rate List"),
		"can_read": allowed,
		"can_create": allowed,
		"can_write": allowed,
		"can_approve": is_mgr,
	}


def get_rate_list_capability() -> dict:
	is_user = _has_any_role(USER_ROLES)
	is_manager = is_user and _is_manager()
	return {
		"label": _("Rate List"),
		"can_read": is_user,
		"can_create": is_user,
		"can_write": is_user,
		"can_approve": is_manager,
	}


def get_work_entry_capability() -> dict:
	is_user = _has_any_role(USER_ROLES)
	return {
		"label": _("Work Entry"),
		"can_read": is_user,
		"can_create": is_user,
		"can_write": is_user,
		"can_submit": is_user,
	}


def _parse_names(names, label: str) -> list[str]:
	parsed = frappe.parse_json(names) if isinstance(names, str) else names
	if not isinstance(parsed, (list, tuple)):
		frappe.throw(_("Select at least one {0}.").format(label))
	cleaned = list(
		dict.fromkeys(str(name).strip() for name in parsed if name is not None and str(name).strip())
	)
	if not cleaned:
		frappe.throw(_("Select at least one {0}.").format(label))
	return cleaned


def _format_number(value: float) -> str:
	v = flt(value)
	if v.is_integer():
		return f"{int(v):,}"
	return f"{v:,.2f}".rstrip("0").rstrip(".")


def _format_qty_by_uom(rows: list[dict]) -> tuple[str, dict[str, float]]:
	by_uom: dict[str, float] = {}
	for row in rows:
		qty = flt(row.get("qty")) or flt(row.get("total_qty"))
		if qty <= 0:
			continue
		uom = (row.get("uom") or DEFAULT_UOM).strip() or DEFAULT_UOM
		by_uom[uom] = flt(by_uom.get(uom, 0.0) + qty)
	label = " · ".join(f"{_format_number(qty)} {uom}" for uom, qty in by_uom.items()) or "0"
	return label, by_uom


def _resolve_employee_name(employee: str, employee_name: str) -> str:
	emp = str(employee or "").strip()
	name_val = str(employee_name or "").strip()
	if emp and name_val:
		suffix = f"({emp})"
		if name_val.endswith(suffix):
			name_val = name_val[: -len(suffix)].strip()
	if emp and (not name_val or name_val == emp):
		if frappe.db.exists("DocType", "Employee") and frappe.db.exists("Employee", emp):
			resolved = (frappe.db.get_value("Employee", emp, "employee_name") or "").strip()
			if resolved:
				name_val = resolved
	return name_val


def _format_items_summary(items: list[str]) -> str:
	unique = list(dict.fromkeys(i for i in items if i))
	if not unique:
		return ""
	if len(unique) <= 2:
		return ", ".join(unique)
	return f"{', '.join(unique[:2])} +{len(unique) - 2}"


def _ts_for_sort(row: dict) -> float:
	raw = row.get("decided_on") or row.get("requested_on") or row.get("modified")
	if not raw:
		return 0.0
	try:
		return get_datetime(raw).timestamp()
	except Exception:
		return 0.0


def _is_waiting_on_me(row: dict, user: str, is_manager: bool) -> bool:
	if row.get("status") != "Pending":
		return False
	approver = (row.get("approver") or "").strip()
	if approver == user:
		return True
	if user == "Administrator":
		return True
	return is_manager and not approver


def _serialize_rate(doc, item_name: str | None = None) -> dict:
	if item_name is None:
		item_name = frappe.db.get_value("Item", doc.item, "item_name") if doc.item else None
	return {
		"name": doc.name,
		"item": doc.item,
		"item_name": item_name or doc.item,
		"operation": doc.operation,
		"uom": doc.uom or DEFAULT_UOM,
		"rate": flt(doc.rate),
		"status": doc.status,
		"note": doc.note or "",
		"requested_by": doc.requested_by,
		"requested_on": str(doc.requested_on) if doc.requested_on else None,
		"approver": doc.approver,
		"decided_by": doc.decided_by,
		"decided_on": str(doc.decided_on) if doc.decided_on else None,
		"rejection_reason": doc.rejection_reason or "",
		"modified": str(doc.modified) if doc.modified else None,
		"creation": str(doc.creation) if doc.creation else None,
	}


def _serialize_work_entry(doc) -> dict:
	details = [
		{
			"name": row.name,
			"idx": row.idx,
			"lot": row.lot or "",
			"item": row.item,
			"operation": row.operation,
			"cutter": row.get("cutter") or "",
			"employee": row.get("employee") or "",
			"employee_name": row.get("employee_name") or "",
			"uom": row.uom or DEFAULT_UOM,
			"qty": flt(row.qty),
			"excess_qty": 0.0,
			"total_qty": flt(row.total_qty),
			"rate": flt(row.rate),
			"rate_source": row.rate_source or "",
			"amount": flt(row.amount),
			"remarks": row.remarks or "",
		}
		for row in (doc.details or [])
	]
	lot_set_map = get_lot_set_parts_map([d.get("lot") for d in details if d.get("lot")])
	for d in details:
		d["uom_factor"] = (
			get_cutting_uom_factor(d.get("uom") or DEFAULT_UOM)
			if (doc.entry_type == "Cutting" or d.get("operation") == "Cutting")
			else get_uom_factor(d.get("uom") or DEFAULT_UOM, d.get("lot") or "", lot_set_map)
		)
	operations = list(dict.fromkeys(row["operation"] for row in details if row.get("operation")))
	items = [row["item"] for row in details if row.get("item")]
	lots = list(dict.fromkeys(row["lot"] for row in details if row.get("lot")))
	cutters = list(dict.fromkeys(row["cutter"] for row in details if row.get("cutter")))
	qty_by_uom_label, qty_by_uom_map = _format_qty_by_uom(details)

	return {
		"name": doc.name,
		"entry_type": doc.entry_type,
		"date": str(doc.date) if doc.date else None,
		"unit": doc.unit or "",
		"cutting_location": doc.get("cutting_location") or "Manual",
		"employee": doc.employee or "",
		"employee_name": doc.employee_name or "",
		"employee_designation": doc.get("employee_designation") or "",
		"status": doc.status,
		"docstatus": cint(doc.docstatus),
		"advance": flt(doc.advance),
		"remarks": doc.remarks or "",
		"total_qty": flt(doc.total_qty),
		"total_excess_qty": 0.0,
		"total_rate": flt(doc.total_rate),
		"total_amount": flt(doc.total_amount),
		"net_amount": flt(doc.net_amount),
		"amended_from": doc.amended_from or "",
		"operations_summary": ", ".join(operations),
		"items_summary": _format_items_summary(items),
		"lots_summary": ", ".join(lots),
		"qty_by_uom": qty_by_uom_label,
		"qty_by_uom_map": qty_by_uom_map,
		"row_count": len(details),
		"cutter_count": len(cutters),
		"details": details,
		"modified": str(doc.modified) if doc.modified else None,
		"creation": str(doc.creation) if doc.creation else None,
		"owner": doc.owner,
	}


def _build_rate_map_data(allowed_operations=None, items=None) -> tuple[list[dict], dict[str, dict]]:
	filters = {}
	if allowed_operations is not None:
		filters["operation"] = ["in", list(allowed_operations)]
	if items is not None:
		item_list = [i for i in items if i]
		if not item_list:
			return [], {}
		filters["item"] = ["in", item_list]
	all_rates = frappe.get_all(
		RATE_DOCTYPE,
		filters=filters,
		fields=RATE_LIST_FIELDS,
		limit_page_length=0,
	)
	item_codes = list({row["item"] for row in all_rates if row.get("item")})
	item_names = {}
	if item_codes:
		for item_row in frappe.get_all(
			"Item",
			filters={"name": ["in", item_codes]},
			fields=["name", "item_name"],
			limit_page_length=0,
		):
			item_names[item_row["name"]] = item_row.get("item_name") or item_row["name"]

	grouped: dict[tuple[str, str, str], list[dict]] = {}
	for row in all_rates:
		item = (row.get("item") or "").strip()
		op = (row.get("operation") or "").strip()
		if not item or not op:
			continue
		uom = (row.get("uom") or DEFAULT_UOM).strip() or DEFAULT_UOM
		if op == "Cutting" and uom not in CUTTING_ALLOWED_UOMS:
			continue
		grouped.setdefault((item, op, uom), []).append(row)

	best_list: list[dict] = []
	by_key: dict[str, dict] = {}
	cutting_candidates_by_item: dict[str, list[tuple[dict, dict]]] = {}
	for (item, op, uom), candidates in grouped.items():
		candidates.sort(
			key=lambda r: (RATE_STATUS_PRIORITY.get(r.get("status"), 9), -_ts_for_sort(r), r.get("name") or "")
		)
		top = candidates[0]
		serialized = {
			"name": top["name"],
			"item": item,
			"item_name": item_names.get(item, item),
			"operation": op,
			"uom": uom,
			"rate": flt(top.get("rate")),
			"status": top.get("status"),
			"approver": top.get("approver") or "",
			"rejection_reason": top.get("rejection_reason") or "",
			"requested_by": top.get("requested_by") or "",
			"requested_on": str(top["requested_on"]) if top.get("requested_on") else None,
			"decided_by": top.get("decided_by") or "",
			"decided_on": str(top["decided_on"]) if top.get("decided_on") else None,
			"note": top.get("note") or "",
		}
		best_list.append(serialized)
		by_key[f"{item}||{op}||{uom}"] = serialized
		if op == "Cutting":
			cutting_candidates_by_item.setdefault(item, []).append((top, serialized))
		elif uom == DEFAULT_UOM:
			by_key.setdefault(f"{item}||{op}", serialized)

	for item, pairs in cutting_candidates_by_item.items():
		pairs.sort(
			key=lambda pair: (
				RATE_STATUS_PRIORITY.get(pair[0].get("status"), 9),
				-_ts_for_sort(pair[0]),
				0 if pair[1]["uom"] == DEFAULT_UOM else 1,
				pair[0].get("name") or "",
			)
		)
		by_key[f"{item}||Cutting"] = pairs[0][1]

	best_list.sort(key=lambda r: (r["item"], r["operation"], r["uom"]))
	return best_list, by_key


def _get_approver_users() -> list[dict]:
	role_rows = frappe.get_all(
		"Has Role",
		filters={"parenttype": "User", "role": ["in", list(MANAGER_ROLES)]},
		fields=["parent"],
		limit_page_length=0,
	)
	user_ids = sorted({row["parent"] for row in role_rows if row.get("parent") and row["parent"] != "Guest"})
	if "Administrator" not in user_ids and frappe.db.exists("User", "Administrator"):
		user_ids.insert(0, "Administrator")
	if not user_ids:
		return []
	users = frappe.get_all(
		"User",
		filters={"name": ["in", user_ids], "enabled": 1},
		fields=["name", "full_name"],
		order_by="full_name asc, name asc",
		limit_page_length=0,
	)
	return [{"name": u["name"], "label": u.get("full_name") or u["name"]} for u in users]


@frappe.whitelist()
def get_work_entry_context(department_scope="") -> dict:
	scope = _check_scope_access(department_scope)
	profile = _resolve_role_profile(scope)
	user = frappe.session.user
	user_fullname = frappe.db.get_value("User", user, "full_name") or user
	is_mgr = profile["is_manager"]
	allowed_ops = profile["allowed_operations"]

	operations = frappe.get_all(
		OPERATION_DOCTYPE,
		filters={"disabled": 0, "operation_name": ["in", allowed_ops]},
		fields=["name", "operation_name", "entry_mode", "default_uom", "disabled"],
		order_by="operation_name asc",
		limit_page_length=0,
	)

	pending_rates = frappe.get_all(
		RATE_DOCTYPE,
		filters={"status": "Pending", "operation": ["in", allowed_ops]},
		fields=["name", "status", "approver"],
		limit_page_length=0,
	)
	pending_rate_count = sum(1 for row in pending_rates if _is_waiting_on_me(row, user, is_mgr))

	return {
		"user": user,
		"user_fullname": user_fullname,
		"department_scope": scope,
		"role_profile": profile["role_profile"],
		"role_label": profile["role_label"],
		"is_manager": is_mgr,
		"can_approve_rates": is_mgr,
		"can_cancel_entries": is_mgr,
		"can_delete_entries": is_mgr,
		"allowed_operations": allowed_ops,
		"allowed_designations": profile["allowed_designations"],
		"entry_types": profile["entry_types"],
		"units": list(UNITS),
		"default_unit": DEFAULT_UNIT,
		"uoms": list(CUTTING_UOMS) if scope == "cutting" else list(UOMS),
		"cutting_uoms": list(CUTTING_UOMS),
		"default_uom": DEFAULT_UOM,
		"approvers": _get_approver_users(),
		"operations": operations,
		"pending_rate_count": pending_rate_count,
	}


@frappe.whitelist()
def get_rate_map(department_scope="") -> dict:
	scope = _check_scope_access(department_scope)
	profile = _resolve_role_profile(scope)
	rows, by_key = _build_rate_map_data(allowed_operations=profile["allowed_operations"])
	return {"rows": rows, "by_key": by_key}


@frappe.whitelist()
def get_grn_options(operation="", lot="", exclude_entry="", entry_type="Manual", department_scope="") -> dict:
	scope = _check_scope_access(department_scope)
	profile = _resolve_role_profile(scope)
	allowed_ops = list(profile["allowed_operations"])
	normalized_type = str(entry_type or "Manual").strip()
	if normalized_type == "Manual":
		allowed_ops = [op for op in allowed_ops if op in FINISHING_OPERATIONS]

	op_filter = str(operation or "").strip()
	lot_filter = str(lot or "").strip()

	if op_filter:
		if op_filter not in allowed_ops:
			return {"lots": [], "items": [], "combinations": []}
		target_ops = [op_filter]
	else:
		target_ops = allowed_ops

	if not target_ops:
		return {"lots": [], "items": [], "combinations": []}

	wo_filters = {
		"docstatus": 1,
		"open_status": "Open",
		"includes_packing": 1,
		"lot": ["is", "set"],
		"item": ["is", "set"],
	}
	if lot_filter:
		wo_filters["lot"] = lot_filter

	work_orders = frappe.get_all(
		"YRP Work Order",
		filters=wo_filters,
		fields=["name", "lot", "item", "process_name", "open_status", "includes_packing"],
		order_by="lot asc, name asc",
		limit_page_length=0,
	)

	pair_wos: dict[tuple[str, str], set[str]] = {}
	lot_ids: set[str] = set()
	item_ids: set[str] = set()
	for wo in work_orders:
		wo_lot = (wo.get("lot") or "").strip()
		wo_item = (wo.get("item") or "").strip()
		wo_name = (wo.get("name") or "").strip()
		if not wo_lot or not wo_item:
			continue
		lot_ids.add(wo_lot)
		item_ids.add(wo_item)
		wos = pair_wos.setdefault((wo_lot, wo_item), set())
		if wo_name:
			wos.add(wo_name)

	if not pair_wos:
		return {"lots": [], "items": [], "combinations": []}

	lot_ipd_map = {}
	if lot_ids:
		for lrow in frappe.get_all(
			"SD YRP Lot",
			filters={"name": ["in", list(lot_ids)]},
			fields=["name", "production_detail"],
			limit_page_length=0,
		):
			lot_ipd_map[lrow["name"]] = lrow.get("production_detail") or ""

	item_name_map = {}
	if item_ids:
		for irow in frappe.get_all(
			"Item",
			filters={"name": ["in", list(item_ids)]},
			fields=["name", "item_name"],
			limit_page_length=0,
		):
			item_name_map[irow["name"]] = irow.get("item_name") or irow["name"]

	lot_set_map = get_lot_set_parts_map(lot_ids)
	_, rate_by_key = _build_rate_map_data(allowed_operations=target_ops, items=item_ids)

	lots_map: dict[str, dict] = {}
	items_map: dict[str, dict] = {}
	combinations: list[dict] = []

	for wo_lot, wo_item in sorted(pair_wos.keys()):
		sorted_wo_names = sorted(pair_wos[(wo_lot, wo_item)])
		prod_detail = lot_ipd_map.get(wo_lot, "")
		item_name = item_name_map.get(wo_item, wo_item)
		set_info = lot_set_map.get(wo_lot) or {}
		is_set_item = bool(set_info.get("is_set_item"))
		set_part_count = cint(set_info.get("set_part_count")) or 1
		set_parts = list(set_info.get("set_parts") or [])

		if wo_lot not in lots_map:
			lots_map[wo_lot] = {
				"name": wo_lot,
				"item": wo_item,
				"item_name": item_name,
				"production_detail": prod_detail,
				"work_orders": list(sorted_wo_names),
				"is_set_item": is_set_item,
				"set_part_count": set_part_count,
				"set_parts": list(set_parts),
			}
		else:
			existing_wos = set(lots_map[wo_lot]["work_orders"])
			existing_wos.update(sorted_wo_names)
			lots_map[wo_lot]["work_orders"] = sorted(existing_wos)

		item_entry = items_map.setdefault(
			wo_item,
			{
				"name": wo_item,
				"item_name": item_name,
				"lots": [],
			},
		)
		if wo_lot not in item_entry["lots"]:
			item_entry["lots"].append(wo_lot)

		for op in target_ops:
			rate_rec = rate_by_key.get(f"{wo_item}||{op}||{DEFAULT_UOM}")
			rates_by_uom = {
				u: rate_by_key.get(f"{wo_item}||{op}||{u}")
				for u in UOMS
				if rate_by_key.get(f"{wo_item}||{op}||{u}")
			}
			combinations.append(
				{
					"lot": wo_lot,
					"production_detail": prod_detail,
					"item": wo_item,
					"item_name": item_name,
					"operation": op,
					"work_orders": list(sorted_wo_names),
					"is_set_item": is_set_item,
					"set_part_count": set_part_count,
					"set_parts": list(set_parts),
					"rate_status": rate_rec.get("status") if rate_rec else None,
					"rate": flt(rate_rec.get("rate")) if rate_rec else None,
					"rate_name": rate_rec.get("name") if rate_rec else None,
					"rates_by_uom": rates_by_uom,
				}
			)

	lots = [lots_map[k] for k in sorted(lots_map.keys())]
	items = [
		{
			"name": items_map[k]["name"],
			"item_name": items_map[k]["item_name"],
			"lots": sorted(items_map[k]["lots"]),
		}
		for k in sorted(items_map.keys())
	]
	return {"lots": lots, "items": items, "combinations": combinations}


@frappe.whitelist()
def fetch_cutting_production(date="", location="") -> dict:
	_check_scope_access("cutting")

	raw_loc = str(location or "").strip()
	if raw_loc in ("", "All", "All locations"):
		loc = ""
	elif raw_loc == "Manual":
		loc = "Manual Cutting"
	elif raw_loc == "Machine":
		loc = "Machine Cutting"
	else:
		loc = raw_loc

	cutter_map: dict[str, dict] = {}
	piece_rate_cutter_names: list[str] = []
	if frappe.db.exists("DocType", "SD YRP Cutter"):
		cutter_meta = frappe.get_meta("SD YRP Cutter")
		cutter_fields = ["name", "cutter"]
		if cutter_meta.has_field("employee"):
			cutter_fields.extend(["employee", "employee_name", "piece_rate"])
		elif cutter_meta.has_field("piece_rate"):
			cutter_fields.append("piece_rate")
		cutter_docs = frappe.get_all(
			"SD YRP Cutter",
			fields=cutter_fields,
			limit_page_length=0,
		)
		piece_rate_set: set[str] = set()
		for c in cutter_docs:
			cname = (c.get("name") or "").strip()
			ccutter = (c.get("cutter") or "").strip()
			if cname:
				cutter_map[cname] = c
			if ccutter:
				cutter_map.setdefault(ccutter, c)
			if cint(c.get("piece_rate")) == 1:
				if cname:
					piece_rate_set.add(cname)
				if ccutter:
					piece_rate_set.add(ccutter)
		piece_rate_cutter_names = sorted(piece_rate_set)

	prev_session_user = frappe.session.user
	prev_local_user = getattr(getattr(frappe.local, "session", None), "user", prev_session_user)
	prev_user_perms = getattr(frappe.local, "user_perms", None)
	try:
		if getattr(frappe.local, "session", None) is not None:
			frappe.local.session.user = "Administrator"
		frappe.session.user = "Administrator"
		frappe.local.user_perms = None

		if piece_rate_cutter_names:
			loc_join = ""
			loc_where = ""
			sql_params: list = list(piece_rate_cutter_names)
			if loc:
				has_co = bool(frappe.db.exists("DocType", "SD YRP Cutting Order"))
				if has_co:
					loc_join = (
						"LEFT JOIN `tabSD YRP Cutting Plan` cp ON cp.name = ls.cutting_plan "
						"LEFT JOIN `tabSD YRP Cutting Order` co ON co.name = ls.cutting_order"
					)
					loc_where = (
						"AND ((ls.cutting_plan IS NOT NULL AND ls.cutting_plan != '' AND cp.cutting_location = %s) "
						"OR ((ls.cutting_plan IS NULL OR ls.cutting_plan = '') AND ls.cutting_order IS NOT NULL AND ls.cutting_order != '' AND co.cutting_location = %s))"
					)
					sql_params.extend([loc, loc])
				else:
					loc_join = "INNER JOIN `tabSD YRP Cutting Plan` cp ON cp.name = ls.cutting_plan"
					loc_where = "AND cp.cutting_location = %s"
					sql_params.append(loc)
			placeholders = ", ".join(["%s"] * len(piece_rate_cutter_names))
			date_rows = frappe.db.sql(
				f"""
				SELECT DISTINCT ls.bundle_generated_date AS d
				FROM `tabSD YRP Cutting LaySheet` ls
				{loc_join}
				WHERE ls.status = 'Label Printed'
					AND ls.bundle_generated_date IS NOT NULL
					AND ((ls.cutting_plan IS NOT NULL AND ls.cutting_plan != '')
						OR (ls.cutting_order IS NOT NULL AND ls.cutting_order != ''))
					AND ls.cutter IN ({placeholders})
					{loc_where}
				ORDER BY ls.bundle_generated_date DESC
				LIMIT 20
				""",
				tuple(sql_params),
				as_dict=True,
			)
			available_dates = [str(r["d"]).strip() for r in date_rows if r.get("d")]
		else:
			available_dates = []

		target_date = str(date or "").strip() or (available_dates[0] if available_dates else today())

		with attribute_read_scope():
			dpr = build_daily_production_report(
				{"date": target_date, "location": loc, "only_label_printed": True}
			)

		grouped: dict[tuple[str, str, str], dict] = {}
		lot_ids: set[str] = set()
		item_ids: set[str] = set()
		for group in dpr.get("report_data") or []:
			lot = str(group.get("lot_no") or "").strip()
			item = str(group.get("style_no") or "").strip()
			if not item:
				continue
			for item_row in group.get("items") or []:
				cutter = str(item_row.get("cutter") or "").strip()
				cutter_doc = cutter_map.get(cutter) if cutter else None
				if not cutter_doc or cint(cutter_doc.get("piece_rate")) != 1:
					continue
				qty = flt(item_row.get("total_qty"))
				if qty <= 0:
					continue
				if lot:
					lot_ids.add(lot)
				item_ids.add(item)
				key = (cutter, lot, item)
				bucket = grouped.setdefault(
					key,
					{
						"cutter": cutter,
						"lot": lot,
						"item": item,
						"qty": 0.0,
						"laysheets": [],
					},
				)
				bucket["qty"] = flt(bucket["qty"] + qty)

		if grouped:
			matched_cutters = sorted({k[0] for k in grouped})
			day_laysheets = frappe.get_all(
				"SD YRP Cutting LaySheet",
				filters=[
					["bundle_generated_date", "=", getdate(target_date)],
					["status", "=", "Label Printed"],
					["cutter", "in", matched_cutters],
				],
				fields=["name", "cutter", "cutting_plan", "cutting_order"],
				limit_page_length=0,
			)
			day_cp_names = sorted({r["cutting_plan"] for r in day_laysheets if r.get("cutting_plan")})
			day_co_names = sorted(
				{
					r["cutting_order"]
					for r in day_laysheets
					if not r.get("cutting_plan") and r.get("cutting_order")
				}
			)
			cp_info_map = (
				{
					row["name"]: row
					for row in frappe.get_all(
						"SD YRP Cutting Plan",
						filters={"name": ["in", day_cp_names]},
						fields=["name", "lot", "item", "cutting_location"],
						limit_page_length=0,
					)
				}
				if day_cp_names
				else {}
			)
			co_info_map = (
				{
					row["name"]: row
					for row in frappe.get_all(
						"SD YRP Cutting Order",
						filters={"name": ["in", day_co_names]},
						fields=["name", "item", "cutting_location"],
						limit_page_length=0,
					)
				}
				if day_co_names and frappe.db.exists("DocType", "SD YRP Cutting Order")
				else {}
			)
			for ls in day_laysheets:
				ls_cutter = str(ls.get("cutter") or "").strip()
				if ls.get("cutting_plan"):
					pinfo = cp_info_map.get(ls["cutting_plan"])
					if not pinfo:
						continue
					if loc and (pinfo.get("cutting_location") or "") != loc:
						continue
					ls_lot = str(pinfo.get("lot") or "").strip()
					ls_item = str(pinfo.get("item") or "").strip()
				elif ls.get("cutting_order"):
					oinfo = co_info_map.get(ls["cutting_order"])
					if not oinfo:
						continue
					if loc and (oinfo.get("cutting_location") or "") != loc:
						continue
					ls_lot = ""
					ls_item = str(oinfo.get("item") or "").strip()
				else:
					continue
				bucket = grouped.get((ls_cutter, ls_lot, ls_item))
				if bucket is not None and ls["name"] not in bucket["laysheets"]:
					bucket["laysheets"].append(ls["name"])
	finally:
		if getattr(frappe.local, "session", None) is not None:
			frappe.local.session.user = prev_local_user
		frappe.session.user = prev_session_user
		frappe.local.user_perms = prev_user_perms

	lot_ipd_map = {}
	if lot_ids:
		for lrow in frappe.get_all(
			"SD YRP Lot",
			filters={"name": ["in", list(lot_ids)]},
			fields=["name", "production_detail"],
			limit_page_length=0,
		):
			lot_ipd_map[lrow["name"]] = lrow.get("production_detail") or ""

	item_name_map = {}
	if item_ids:
		for irow in frappe.get_all(
			"Item",
			filters={"name": ["in", list(item_ids)]},
			fields=["name", "item_name"],
			limit_page_length=0,
		):
			item_name_map[irow["name"]] = irow.get("item_name") or irow["name"]

	_, rate_by_key = _build_rate_map_data(allowed_operations=CUTTING_SCOPE_OPERATIONS, items=item_ids)

	has_emp_doctype = bool(frappe.db.exists("DocType", "Employee"))
	rows = []
	for key in sorted(grouped.keys()):
		bucket = grouped[key]
		cutter_doc = cutter_map.get(bucket["cutter"]) if bucket["cutter"] else None
		if (
			cutter_doc
			and cint(cutter_doc.get("piece_rate")) == 1
			and (cutter_doc.get("employee") or "").strip()
		):
			emp_id = cutter_doc["employee"].strip()
			raw_emp_name = (
				(cutter_doc.get("employee_name") or "").strip()
				or (frappe.db.get_value("Employee", emp_id, "employee_name") if has_emp_doctype else None)
				or emp_id
			)
			emp_name = _resolve_employee_name(emp_id, raw_emp_name) or emp_id
		else:
			emp_id = ""
			emp_name = ""
		best_cut_rate = (
			rate_by_key.get(f"{bucket['item']}||Cutting")
			or rate_by_key.get(f"{bucket['item']}||Cutting||Pcs")
			or rate_by_key.get(f"{bucket['item']}||Cutting||Dozen")
		)
		rows.append(
			{
				"cutter": bucket["cutter"],
				"employee": emp_id,
				"employee_name": emp_name,
				"lot": bucket["lot"],
				"production_detail": lot_ipd_map.get(bucket["lot"], ""),
				"item": bucket["item"],
				"item_name": item_name_map.get(bucket["item"], bucket["item"]),
				"operation": "Cutting",
				"uom": (best_cut_rate.get("uom") if best_cut_rate else None) or DEFAULT_UOM,
				"qty": flt(bucket["qty"]),
				"laysheets": sorted(bucket["laysheets"]),
				"rate_info": best_cut_rate,
			}
		)

	return {
		"date": target_date,
		"cutting_location": loc or "All locations",
		"location": loc,
		"rows": rows,
		"available_dates": available_dates,
		"report_summary": {
			"bundle_generated": cint(dpr.get("bundle_generated")),
			"label_printed": cint(dpr.get("label_printed")),
			"created": cint(dpr.get("created")),
		},
	}


@frappe.whitelist(methods=["POST"])
def submit_cutting_batch(values, name=None) -> dict:
	_check_scope_access("cutting")
	data = parse_mapping(values, _("Cutting batch values"))
	entry_date = str(data.get("date") or "").strip()
	if not entry_date:
		frappe.throw(_("Date is required for Cutting batch submission."), frappe.ValidationError)

	unit = str(data.get("unit") or DEFAULT_UNIT).strip() or DEFAULT_UNIT
	cutting_location = str(data.get("cutting_location") or "Manual").strip() or "Manual"
	raw_rows = data.get("rows")
	if not isinstance(raw_rows, list) or not raw_rows:
		frappe.throw(_("At least one cutting row is required."), frappe.ValidationError)

	grouped_by_emp: dict[str, dict] = {}
	rate_cache: dict[str, dict] = {}
	cutter_mappings: list[tuple[str, str, str]] = []
	for idx, raw_row in enumerate(raw_rows, start=1):
		if not isinstance(raw_row, dict):
			frappe.throw(_("Row {0}: Invalid cutting row payload.").format(idx), frappe.ValidationError)
		emp = str(raw_row.get("employee") or "").strip()
		cutter = str(raw_row.get("cutter") or "").strip()
		if not emp:
			frappe.throw(
				_("Link cutter {0} to an employee before submitting.").format(cutter or f"Row {idx}"),
				frappe.ValidationError,
			)
		item = str(raw_row.get("item") or "").strip()
		if not item:
			frappe.throw(_("Row {0}: Item is required.").format(idx), frappe.ValidationError)
		qty = flt(raw_row.get("qty"))
		if qty <= 0:
			frappe.throw(_("Row {0}: Qty must be greater than 0.").format(idx), frappe.ValidationError)

		req_uom = str(raw_row.get("uom") or "").strip()
		if req_uom and req_uom not in CUTTING_ALLOWED_UOMS:
			frappe.throw(_("Row {0}: For Cutting, UOM must be Pcs or Dozen.").format(idx), frappe.ValidationError)
		cache_key = f"{item}||{req_uom}"
		if cache_key not in rate_cache:
			best = get_best_cutting_rate_for(item, preferred_uom=req_uom)
			if not best or best.get("status") != "Approved" or flt(best.get("rate")) <= 0:
				err_uom = (best.get("uom") if best else None) or req_uom or DEFAULT_UOM
				frappe.throw(format_unapproved_rate_error(item, "Cutting", best, err_uom), frappe.ValidationError)
			rate_cache[cache_key] = best

		resolved_emp_name = _resolve_employee_name(emp, raw_row.get("employee_name") or "")
		emp_bucket = grouped_by_emp.setdefault(
			emp,
			{
				"employee": emp,
				"employee_name": resolved_emp_name,
				"employee_designation": str(raw_row.get("employee_designation") or "").strip(),
				"rows": [],
			},
		)
		if (not emp_bucket["employee_name"] or emp_bucket["employee_name"] == emp) and resolved_emp_name:
			emp_bucket["employee_name"] = resolved_emp_name
		if not emp_bucket["employee_designation"] and raw_row.get("employee_designation"):
			emp_bucket["employee_designation"] = str(raw_row["employee_designation"]).strip()

		if cutter and emp:
			cutter_mappings.append((cutter, emp, emp_bucket["employee_name"]))

		approved = rate_cache[cache_key]
		emp_bucket["rows"].append(
			{
				"lot": str(raw_row.get("lot") or "").strip(),
				"item": item,
				"operation": "Cutting",
				"cutter": cutter,
				"employee": emp,
				"employee_name": emp_bucket["employee_name"],
				"uom": approved.get("uom") or DEFAULT_UOM,
				"qty": qty,
				"excess_qty": 0,
				"rate": flt(approved["rate"]),
				"rate_source": approved["name"],
			}
		)

	# Pre-check date-wise uniqueness across ALL employees in the batch before creating any entry
	for emp in sorted(grouped_by_emp.keys()):
		dup_filters = {
			"employee": emp,
			"date": entry_date,
			"docstatus": 1,
		}
		if name:
			dup_filters["name"] = ["!=", name]
		existing = frappe.db.get_value(WORK_ENTRY_DOCTYPE, dup_filters, "name")
		if existing:
			frappe.throw(
				_(
					"Employee {0} already has a submitted Work Entry ({1}) for {2}. "
					"Only one submitted entry per employee per date is allowed."
				).format(emp, existing, entry_date),
				frappe.ValidationError,
			)

	created_docs = []
	for emp in sorted(grouped_by_emp.keys()):
		emp_data = grouped_by_emp[emp]
		doc = frappe.new_doc(WORK_ENTRY_DOCTYPE)
		doc.entry_type = "Cutting"
		doc.date = entry_date
		doc.unit = unit
		doc.cutting_location = cutting_location
		doc.employee = emp_data["employee"]
		doc.employee_name = emp_data["employee_name"]
		doc.employee_designation = emp_data["employee_designation"]
		doc.advance = 0
		for detail in emp_data["rows"]:
			doc.append("details", detail)
		doc.insert(ignore_permissions=True)
		doc.flags.ignore_permissions = True
		doc.submit()
		created_docs.append(doc)

	if (
		cutter_mappings
		and frappe.db.exists("DocType", "SD YRP Cutter")
		and frappe.get_meta("SD YRP Cutter").has_field("employee")
	):
		has_emp_doctype = bool(frappe.db.exists("DocType", "Employee"))
		seen_cutters: set[str] = set()
		for cutter, emp, emp_name in cutter_mappings:
			if cutter in seen_cutters:
				continue
			seen_cutters.add(cutter)
			cutter_doc_name = (
				cutter
				if frappe.db.exists("SD YRP Cutter", cutter)
				else frappe.db.get_value("SD YRP Cutter", {"cutter": cutter}, "name")
			)
			if not cutter_doc_name:
				continue
			existing_emp = (frappe.db.get_value("SD YRP Cutter", cutter_doc_name, "employee") or "").strip()
			clean_emp_name = _resolve_employee_name(emp, emp_name or "") or emp
			if existing_emp != emp and (not has_emp_doctype or frappe.db.exists("Employee", emp)):
				frappe.db.set_value(
					"SD YRP Cutter",
					cutter_doc_name,
					{
						"employee": emp,
						"employee_name": clean_emp_name,
						"piece_rate": 1,
					},
					update_modified=False,
				)

	if name and frappe.db.exists(WORK_ENTRY_DOCTYPE, name):
		draft_type, draft_status = frappe.db.get_value(
			WORK_ENTRY_DOCTYPE, name, ["entry_type", "docstatus"]
		) or (None, None)
		if cint(draft_status) == 0 and draft_type == "Cutting":
			frappe.delete_doc(WORK_ENTRY_DOCTYPE, name, ignore_permissions=True)

	return {
		"created": [_serialize_work_entry(d) for d in created_docs],
		"count": len(created_docs),
	}


@frappe.whitelist()
def list_operations(department_scope="") -> list[dict]:
	scope = _check_scope_access(department_scope)
	profile = _resolve_role_profile(scope)
	return frappe.get_all(
		OPERATION_DOCTYPE,
		filters={"disabled": 0, "operation_name": ["in", profile["allowed_operations"]]},
		fields=["name", "operation_name", "entry_mode", "default_uom", "disabled"],
		order_by="operation_name asc",
		limit_page_length=0,
	)


@frappe.whitelist()
def list_rates(status="", operation="", search="", start=0, page_length=50, department_scope="") -> dict:
	scope = _check_scope_access(department_scope)
	profile = _resolve_role_profile(scope)
	allowed_ops = list(profile["allowed_operations"])
	start = max(cint(start), 0)
	page_length = min(max(cint(page_length), 1), MAX_PAGE_LENGTH)

	status = str(status or "").strip()
	if status and status not in RATE_STATUSES:
		frappe.throw(_("Invalid rate status: {0}").format(status))

	base_filters = []
	operation = str(operation or "").strip()
	if operation:
		if operation not in allowed_ops:
			return {
				"rows": [],
				"total": 0,
				"status_counts": {"__all__": 0, "Pending": 0, "Approved": 0, "Rejected": 0, "Expired": 0},
				"pending_waiting_on_me": 0,
				"has_more": False,
			}
		base_filters.append(["operation", "=", operation])
	else:
		base_filters.append(["operation", "in", allowed_ops])

	query = str(search or "").strip()
	or_filters = (
		[[field, "like", f"%{query}%"] for field in ("name", "item", "operation", "note", "requested_by", "approver")]
		if query
		else None
	)

	all_matching = frappe.get_all(
		RATE_DOCTYPE,
		fields=RATE_LIST_FIELDS,
		filters=base_filters,
		or_filters=or_filters,
		limit_page_length=0,
	)

	user = frappe.session.user
	is_mgr = _is_manager()

	by_status: dict[str, int] = {}
	pending_waiting_on_me = 0
	for row in all_matching:
		st = row.get("status")
		if st:
			by_status[st] = by_status.get(st, 0) + 1
		if _is_waiting_on_me(row, user, is_mgr):
			pending_waiting_on_me += 1

	status_counts = {
		"__all__": len(all_matching),
		"Pending": by_status.get("Pending", 0),
		"Approved": by_status.get("Approved", 0),
		"Rejected": by_status.get("Rejected", 0),
		"Expired": by_status.get("Expired", 0),
	}

	filtered = [row for row in all_matching if not status or row.get("status") == status]
	# Sort Pending first (newest requested_on/modified first), then others (newest decided_on/modified first)
	filtered.sort(
		key=lambda r: (
			0 if r.get("status") == "Pending" else 1,
			-_ts_for_sort(r),
			r.get("name") or "",
		)
	)

	total = len(filtered)
	rows = filtered[start : start + page_length]

	item_codes = list({row["item"] for row in rows if row.get("item")})
	item_names = {}
	if item_codes:
		for item_row in frappe.get_all(
			"Item",
			filters={"name": ["in", item_codes]},
			fields=["name", "item_name"],
			limit_page_length=0,
		):
			item_names[item_row["name"]] = item_row.get("item_name") or item_row["name"]
	for row in rows:
		row["item_name"] = item_names.get(row.get("item"), row.get("item"))
		row["is_waiting_on_me"] = _is_waiting_on_me(row, user, is_mgr)

	return {
		"rows": rows,
		"total": total,
		"status_counts": status_counts,
		"pending_waiting_on_me": pending_waiting_on_me,
		"has_more": start + len(rows) < total,
	}


@frappe.whitelist(methods=["POST"])
def save_rate(values, name=None, department_scope="") -> dict:
	scope = _check_scope_access(department_scope)
	data = parse_mapping(values, _("Rate values"))
	is_manager = _is_manager()
	requested_status = str(data.get("status") or "").strip()

	if requested_status and requested_status not in ("Pending", "Approved"):
		frappe.throw(
			_("Use the reject or expire actions to set status to {0}.").format(requested_status),
			frappe.ValidationError,
		)
	if requested_status == "Approved" and not is_manager:
		frappe.throw(_("Only an HR Manager or Factory Manager can approve rates."), frappe.PermissionError)

	if name:
		doc = frappe.get_doc(RATE_DOCTYPE, name)
		if doc.operation:
			_check_operation_access(doc.operation, scope)
		if doc.status == "Expired":
			frappe.throw(
				_("Expired rate cannot be edited. Use Duplicate to create a new rate."),
				frappe.ValidationError,
			)
		if doc.status == "Approved":
			frappe.throw(
				_(
					"Approved rate cannot be edited or have its status changed. "
					"Use Expire or Duplicate instead."
				),
				frappe.ValidationError,
			)
		is_new = False
	else:
		doc = frappe.new_doc(RATE_DOCTYPE)
		is_new = True

	for fieldname in RATE_EDITABLE_FIELDS:
		if fieldname in data:
			doc.set(fieldname, data[fieldname])

	op = str(doc.operation or "").strip()
	if op:
		_check_operation_access(op, scope)

	if is_new and not (doc.uom or "").strip() and doc.operation:
		default_uom = frappe.db.get_value(OPERATION_DOCTYPE, doc.operation, "default_uom")
		doc.uom = default_uom or DEFAULT_UOM

	if is_new:
		if is_manager:
			if requested_status:
				doc.status = requested_status
			else:
				doc.status = "Approved" if flt(doc.rate) > 0 else "Pending"
			if doc.status == "Approved":
				doc.decided_by = frappe.session.user
				doc.decided_on = now_datetime()
		else:
			doc.status = "Pending"
	else:
		if is_manager and requested_status:
			doc.status = requested_status
			if requested_status == "Approved":
				doc.decided_by = frappe.session.user
				doc.decided_on = now_datetime()
				doc.rejection_reason = ""
		elif not is_manager and doc.status == "Rejected":
			doc.status = "Pending"
			doc.rejection_reason = ""
			doc.decided_by = None
			doc.decided_on = None

	if is_new:
		doc.insert(ignore_permissions=True)
	else:
		doc.save(ignore_permissions=True)
	return _serialize_rate(doc)


@frappe.whitelist(methods=["POST"])
def approve_rate(name, rate=None) -> dict:
	_check_manager(_("approve rates"))
	doc = frappe.get_doc(RATE_DOCTYPE, name)
	if doc.status == "Expired":
		frappe.throw(
			_("Expired rate cannot be edited. Use Duplicate to create a new rate."),
			frappe.ValidationError,
		)
	if doc.status == "Approved":
		frappe.throw(_("Rate is already approved."), frappe.ValidationError)

	if rate is not None and str(rate).strip() != "":
		doc.rate = flt(rate)
	doc.status = "Approved"
	doc.decided_by = frappe.session.user
	doc.decided_on = now_datetime()
	doc.rejection_reason = ""
	doc.save(ignore_permissions=True)
	return _serialize_rate(doc)


@frappe.whitelist(methods=["POST"])
def reject_rate(name, reason) -> dict:
	_check_manager(_("reject rates"))
	doc = frappe.get_doc(RATE_DOCTYPE, name)
	if doc.status == "Expired":
		frappe.throw(
			_("Expired rate cannot be edited. Use Duplicate to create a new rate."),
			frappe.ValidationError,
		)
	if doc.status == "Approved":
		frappe.throw(_("Approved rate cannot be rejected. Expire it instead."), frappe.ValidationError)

	doc.status = "Rejected"
	doc.rejection_reason = str(reason or "").strip()
	doc.decided_by = frappe.session.user
	doc.decided_on = now_datetime()
	doc.save(ignore_permissions=True)
	return _serialize_rate(doc)


@frappe.whitelist(methods=["POST"])
def expire_rate(name) -> dict:
	_check_manager(_("expire rates"))
	doc = frappe.get_doc(RATE_DOCTYPE, name)
	if doc.status != "Approved":
		frappe.throw(_("Only an Approved rate can be expired."), frappe.ValidationError)

	doc.status = "Expired"
	doc.decided_by = frappe.session.user
	doc.decided_on = now_datetime()
	doc.save(ignore_permissions=True)
	return _serialize_rate(doc)


@frappe.whitelist(methods=["POST"])
def duplicate_rate(name, department_scope="") -> dict:
	scope = _check_scope_access(department_scope)
	doc = frappe.get_doc(RATE_DOCTYPE, name)
	if doc.operation:
		_check_operation_access(doc.operation, scope)
	return {
		"item": doc.item,
		"operation": doc.operation,
		"uom": doc.uom or DEFAULT_UOM,
		"rate": flt(doc.rate),
		"note": doc.note or "",
		"status": "Approved" if _is_manager() else "Pending",
	}


@frappe.whitelist(methods=["POST"])
def bulk_cancel_rates(names) -> dict:
	_check_manager(_("expire rates"))
	rate_names = _parse_names(names, _("Rate"))
	expired = []
	skipped = []
	for rate_name in rate_names:
		if not frappe.db.exists(RATE_DOCTYPE, rate_name):
			skipped.append({"name": rate_name, "reason": _("Not found")})
			continue
		doc = frappe.get_doc(RATE_DOCTYPE, rate_name)
		if doc.status != "Approved":
			skipped.append({"name": rate_name, "reason": _("Only Approved rates can be expired")})
			continue
		doc.status = "Expired"
		doc.decided_by = frappe.session.user
		doc.decided_on = now_datetime()
		doc.save(ignore_permissions=True)
		expired.append(rate_name)
	return {"cancelled": expired, "expired": expired, "skipped": skipped}


@frappe.whitelist(methods=["POST"])
def bulk_delete_rates(names) -> dict:
	_check_manager(_("delete rates"))
	rate_names = _parse_names(names, _("Rate"))
	deleted = []
	skipped = []
	for rate_name in rate_names:
		if not frappe.db.exists(RATE_DOCTYPE, rate_name):
			skipped.append({"name": rate_name, "reason": _("Not found")})
			continue
		rate_status = frappe.db.get_value(RATE_DOCTYPE, rate_name, "status")
		has_refs = frappe.db.exists(WORK_ENTRY_DETAIL_DOCTYPE, {"rate_source": rate_name})
		if has_refs and rate_status == "Approved":
			skipped.append(
				{
					"name": rate_name,
					"reason": _("Approved rate is referenced by Work Entry records — expire it first"),
				}
			)
			continue
		if has_refs:
			frappe.db.set_value(
				WORK_ENTRY_DETAIL_DOCTYPE,
				{"rate_source": rate_name},
				"rate_source",
				None,
				update_modified=False,
			)
		try:
			frappe.delete_doc(RATE_DOCTYPE, rate_name, ignore_permissions=True)
			deleted.append(rate_name)
		except frappe.LinkExistsError as exc:
			skipped.append({"name": rate_name, "reason": str(exc)})
	return {"deleted": deleted, "skipped": skipped}


@frappe.whitelist()
def get_active_rate(item, operation, uom="Pcs", department_scope="") -> dict | None:
	_check_scope_access(department_scope)
	item = str(item or "").strip()
	operation = str(operation or "").strip()
	if not item or not operation:
		return None
	norm_uom = str(uom or DEFAULT_UOM).strip() or DEFAULT_UOM
	best = get_best_rate_for(item, operation, norm_uom)
	if not best or best.get("status") != "Approved" or flt(best.get("rate")) <= 0:
		return None
	return {
		"name": best["name"],
		"rate": flt(best["rate"]),
		"uom": best.get("uom") or norm_uom,
		"status": best["status"],
	}


def _empty_work_entry_list() -> dict:
	return {
		"rows": [],
		"total": 0,
		"status_counts": {"__all__": 0, "Draft": 0, "Submitted": 0, "Cancelled": 0},
		"has_more": False,
		"kpis": {
			"live_count": 0,
			"draft_count": 0,
			"submitted_count": 0,
			"total_qty": 0.0,
			"total_qty_by_uom": "0",
			"total_amount": 0.0,
		},
	}


@frappe.whitelist()
def list_work_entries(
	status="",
	entry_type="",
	unit="",
	search="",
	from_date="",
	to_date="",
	operation="",
	start=0,
	page_length=50,
	department_scope="",
) -> dict:
	scope = _check_scope_access(department_scope)
	profile = _resolve_role_profile(scope)
	allowed_entry_types = list(profile["entry_types"])
	start = max(cint(start), 0)
	page_length = min(max(cint(page_length), 1), MAX_PAGE_LENGTH)

	status = str(status or "").strip()
	if status and status not in WORK_ENTRY_STATUSES:
		frappe.throw(_("Invalid work entry status: {0}").format(status))

	entry_type = str(entry_type or "").strip()
	if entry_type and entry_type not in WORK_ENTRY_TYPES:
		frappe.throw(_("Invalid entry type: {0}").format(entry_type))

	base_filters = []
	if entry_type:
		if entry_type not in allowed_entry_types:
			return _empty_work_entry_list()
		base_filters.append(["entry_type", "=", entry_type])
	elif len(allowed_entry_types) == 1:
		base_filters.append(["entry_type", "=", allowed_entry_types[0]])
	else:
		base_filters.append(["entry_type", "in", allowed_entry_types])
	unit = str(unit or "").strip()
	if unit:
		base_filters.append(["unit", "=", unit])
	from_date = str(from_date or "").strip()
	if from_date:
		base_filters.append(["date", ">=", from_date])
	to_date = str(to_date or "").strip()
	if to_date:
		base_filters.append(["date", "<=", to_date])

	operation = str(operation or "").strip()
	if operation:
		op_parents = list(
			set(
				frappe.get_all(
					WORK_ENTRY_DETAIL_DOCTYPE,
					filters={"parenttype": WORK_ENTRY_DOCTYPE, "operation": operation},
					pluck="parent",
					limit_page_length=0,
				)
			)
		)
		if not op_parents:
			return _empty_work_entry_list()
		base_filters.append(["name", "in", op_parents])

	query = str(search or "").strip()
	or_filters = None
	if query:
		or_filters = [
			[field, "like", f"%{query}%"]
			for field in ("name", "employee", "employee_name", "employee_designation", "unit", "remarks")
		]
		child_matches = list(
			set(
				frappe.get_all(
					WORK_ENTRY_DETAIL_DOCTYPE,
					filters={"parenttype": WORK_ENTRY_DOCTYPE},
					or_filters=[
						["item", "like", f"%{query}%"],
						["lot", "like", f"%{query}%"],
						["cutter", "like", f"%{query}%"],
						["operation", "like", f"%{query}%"],
					],
					pluck="parent",
					limit_page_length=0,
				)
			)
		)
		if child_matches:
			or_filters.append(["name", "in", child_matches])

	filters = [*base_filters, ["status", "=", status]] if status else list(base_filters)

	rows = frappe.get_all(
		WORK_ENTRY_DOCTYPE,
		fields=WORK_ENTRY_LIST_FIELDS,
		filters=filters,
		or_filters=or_filters,
		order_by="date desc, modified desc, name desc",
		limit_start=start,
		limit_page_length=page_length,
	)

	names = [row["name"] for row in rows]
	details_by_parent: dict[str, list[dict]] = {}
	if names:
		child_rows = frappe.get_all(
			WORK_ENTRY_DETAIL_DOCTYPE,
			filters={"parent": ["in", names], "parenttype": WORK_ENTRY_DOCTYPE},
			fields=["parent", "operation", "item", "lot", "uom", "qty", "excess_qty", "total_qty", "cutter"],
			order_by="idx asc",
			limit_page_length=0,
		)
		for child in child_rows:
			details_by_parent.setdefault(child["parent"], []).append(child)

	for row in rows:
		children = details_by_parent.get(row["name"], [])
		ops = list(dict.fromkeys(c["operation"] for c in children if c.get("operation")))
		items = [c["item"] for c in children if c.get("item")]
		lots = list(dict.fromkeys(c["lot"] for c in children if c.get("lot")))
		cutters = list(dict.fromkeys(c["cutter"] for c in children if c.get("cutter")))
		qty_label, qty_map = _format_qty_by_uom(children)

		row["operations_summary"] = ", ".join(ops)
		row["items_summary"] = _format_items_summary(items)
		row["lots_summary"] = ", ".join(lots)
		row["qty_by_uom"] = qty_label
		row["qty_by_uom_map"] = qty_map
		row["row_count"] = len(children)
		row["cutter_count"] = len(cutters)
		row["total_excess_qty"] = 0.0
		row["employee_designation"] = row.get("employee_designation") or ""
		row["date"] = str(row["date"]) if row.get("date") else None

	grouped = frappe.get_all(
		WORK_ENTRY_DOCTYPE,
		fields=[
			"status",
			{"COUNT": "name", "as": "count"},
			{"SUM": "total_qty", "as": "sum_qty"},
			{"SUM": "total_amount", "as": "sum_amount"},
		],
		filters=base_filters,
		or_filters=or_filters,
		group_by="status",
		order_by="status asc",
		limit_page_length=0,
	)
	by_status = {row["status"]: cint(row["count"]) for row in grouped if row.get("status")}
	status_counts = {
		"__all__": sum(by_status.values()),
		"Draft": by_status.get("Draft", 0),
		"Submitted": by_status.get("Submitted", 0),
		"Cancelled": by_status.get("Cancelled", 0),
	}
	total = status_counts.get(status, 0) if status else status_counts["__all__"]

	live_count = status_counts["Draft"] + status_counts["Submitted"]
	kpi_total_qty = flt(
		sum(flt(row.get("sum_qty")) for row in grouped if row.get("status") in ("Draft", "Submitted"))
	)
	kpi_total_amount = flt(
		sum(flt(row.get("sum_amount")) for row in grouped if row.get("status") in ("Draft", "Submitted")),
		2,
	)

	live_names = frappe.get_all(
		WORK_ENTRY_DOCTYPE,
		filters=[*base_filters, ["status", "in", ["Draft", "Submitted"]]],
		or_filters=or_filters,
		pluck="name",
		limit_page_length=0,
	)
	kpi_qty_by_uom = "0"
	if live_names:
		live_children = frappe.get_all(
			WORK_ENTRY_DETAIL_DOCTYPE,
			filters={"parent": ["in", live_names], "parenttype": WORK_ENTRY_DOCTYPE},
			fields=["uom", "qty", "excess_qty", "total_qty"],
			limit_page_length=0,
		)
		kpi_qty_by_uom, _ = _format_qty_by_uom(live_children)

	return {
		"rows": rows,
		"total": total,
		"status_counts": status_counts,
		"has_more": start + len(rows) < total,
		"kpis": {
			"live_count": live_count,
			"draft_count": status_counts["Draft"],
			"submitted_count": status_counts["Submitted"],
			"total_qty": kpi_total_qty,
			"total_qty_by_uom": kpi_qty_by_uom,
			"total_amount": kpi_total_amount,
		},
	}


@frappe.whitelist()
def get_work_entry(name, department_scope="") -> dict:
	scope = _check_scope_access(department_scope)
	doc = frappe.get_doc(WORK_ENTRY_DOCTYPE, name)
	_check_entry_type_access(doc.entry_type or "Manual", scope)
	return _serialize_work_entry(doc)


@frappe.whitelist()
def get_print_entries(names, department_scope="") -> dict:
	scope = _check_scope_access(department_scope)
	entry_names = _parse_names(names, _("Work Entry"))
	entries = []
	for entry_name in entry_names:
		if not frappe.db.exists(WORK_ENTRY_DOCTYPE, entry_name):
			continue
		doc = frappe.get_doc(WORK_ENTRY_DOCTYPE, entry_name)
		_check_entry_type_access(doc.entry_type or "Manual", scope)
		entries.append(_serialize_work_entry(doc))
	return {"entries": entries, "count": len(entries)}


@frappe.whitelist(methods=["POST"])
def save_work_entry(values, name=None, submit=0, department_scope="") -> dict:
	scope = _check_scope_access(department_scope)
	data = parse_mapping(values, _("Work Entry values"))

	if name:
		doc = frappe.get_doc(WORK_ENTRY_DOCTYPE, name)
		_check_entry_type_access(doc.entry_type or "Manual", scope)
		if cint(doc.docstatus) != 0:
			frappe.throw(_("Only a Draft Work Entry can be edited."), frappe.ValidationError)
		is_new = False
	else:
		doc = frappe.new_doc(WORK_ENTRY_DOCTYPE)
		is_new = True

	for fieldname in WORK_ENTRY_HEADER_FIELDS:
		if fieldname in data:
			doc.set(fieldname, data[fieldname])

	if doc.employee:
		doc.employee = str(doc.employee).strip()
		doc.employee_name = _resolve_employee_name(doc.employee, doc.employee_name or "")

	if is_new and "entry_type" not in data and scope == "cutting":
		doc.entry_type = "Cutting"

	entry_type = str(doc.entry_type or "Manual").strip() or "Manual"
	_check_entry_type_access(entry_type, scope)

	if "details" in data:
		raw_details = data["details"]
		if not isinstance(raw_details, list):
			frappe.throw(_("Work Details must be a list of rows."), frappe.ValidationError)
		doc.set("details", [])
		for raw_row in raw_details:
			if not isinstance(raw_row, dict):
				frappe.throw(_("Each Work Detail row must be an object."), frappe.ValidationError)
			clean_row = {
				fieldname: raw_row[fieldname]
				for fieldname in WORK_ENTRY_DETAIL_FIELDS
				if fieldname in raw_row
			}
			clean_row["excess_qty"] = 0
			row_op = str(clean_row.get("operation") or "").strip()
			if row_op:
				_check_operation_access(row_op, scope)
			if clean_row.get("employee"):
				clean_row["employee"] = str(clean_row["employee"]).strip()
				clean_row["employee_name"] = _resolve_employee_name(
					clean_row["employee"], clean_row.get("employee_name") or ""
				)
			raw_uom = str(clean_row.get("uom") or "").strip()
			row_uom = raw_uom or DEFAULT_UOM
			if (clean_row.get("rate") in (None, "", 0)) and clean_row.get("item") and clean_row.get("operation"):
				active = get_active_rate(clean_row["item"], clean_row["operation"], row_uom)
				if not active and (entry_type == "Cutting" or row_op == "Cutting") and not raw_uom:
					best_cut = get_best_cutting_rate_for(clean_row["item"])
					if best_cut and best_cut.get("status") == "Approved" and flt(best_cut.get("rate")) > 0:
						active = {
							"name": best_cut["name"],
							"rate": flt(best_cut["rate"]),
							"uom": best_cut.get("uom") or DEFAULT_UOM,
						}
				if active:
					clean_row["rate"] = active["rate"]
					if not raw_uom:
						clean_row["uom"] = active["uom"]
					clean_row["rate_source"] = active["name"]
				else:
					clean_row["rate"] = 0
			doc.append("details", clean_row)
	else:
		for existing_row in doc.details or []:
			existing_row.excess_qty = 0
			row_op = str(existing_row.operation or "").strip()
			if row_op:
				_check_operation_access(row_op, scope)

	if is_new:
		doc.insert(ignore_permissions=True)
	else:
		doc.save(ignore_permissions=True)

	if cint(submit):
		doc.flags.ignore_permissions = True
		doc.submit()

	return _serialize_work_entry(doc)


@frappe.whitelist(methods=["POST"])
def submit_work_entry(name, department_scope="") -> dict:
	scope = _check_scope_access(department_scope)
	doc = frappe.get_doc(WORK_ENTRY_DOCTYPE, name)
	_check_entry_type_access(doc.entry_type or "Manual", scope)
	if cint(doc.docstatus) != 0:
		frappe.throw(_("Only a Draft Work Entry can be submitted."), frappe.ValidationError)
	if doc.employee:
		doc.employee = str(doc.employee).strip()
		doc.employee_name = _resolve_employee_name(doc.employee, doc.employee_name or "")
	doc.flags.ignore_permissions = True
	doc.submit()
	return _serialize_work_entry(doc)


@frappe.whitelist(methods=["POST"])
def cancel_work_entry(name, department_scope="") -> dict:
	_check_manager(_("cancel work entries"))
	scope = _normalize_department_scope(department_scope)
	doc = frappe.get_doc(WORK_ENTRY_DOCTYPE, name)
	_check_entry_type_access(doc.entry_type or "Manual", scope)
	if cint(doc.docstatus) != 1:
		frappe.throw(_("Only a Submitted Work Entry can be cancelled."), frappe.ValidationError)
	doc.flags.ignore_permissions = True
	doc.cancel()
	return _serialize_work_entry(doc)


@frappe.whitelist(methods=["POST"])
def bulk_submit_work_entries(names, department_scope="") -> dict:
	scope = _check_scope_access(department_scope)
	entry_names = _parse_names(names, _("Work Entry"))
	submitted = []
	skipped = []
	for entry_name in entry_names:
		if not frappe.db.exists(WORK_ENTRY_DOCTYPE, entry_name):
			skipped.append({"name": entry_name, "reason": _("Not found")})
			continue
		doc = frappe.get_doc(WORK_ENTRY_DOCTYPE, entry_name)
		_check_entry_type_access(doc.entry_type or "Manual", scope)
		if cint(doc.docstatus) != 0:
			skipped.append({"name": entry_name, "reason": _("Only Draft work entries can be submitted")})
			continue
		try:
			doc.flags.ignore_permissions = True
			doc.submit()
			submitted.append(entry_name)
		except frappe.ValidationError as exc:
			skipped.append({"name": entry_name, "reason": str(exc)})
	return {"submitted": submitted, "skipped": skipped}


@frappe.whitelist(methods=["POST"])
def bulk_cancel_work_entries(names) -> dict:
	_check_manager(_("cancel work entries"))
	entry_names = _parse_names(names, _("Work Entry"))
	cancelled = []
	skipped = []
	for entry_name in entry_names:
		if not frappe.db.exists(WORK_ENTRY_DOCTYPE, entry_name):
			skipped.append({"name": entry_name, "reason": _("Not found")})
			continue
		doc = frappe.get_doc(WORK_ENTRY_DOCTYPE, entry_name)
		if cint(doc.docstatus) != 1:
			skipped.append({"name": entry_name, "reason": _("Only Submitted work entries can be cancelled")})
			continue
		doc.flags.ignore_permissions = True
		doc.cancel()
		cancelled.append(entry_name)
	return {"cancelled": cancelled, "skipped": skipped}


@frappe.whitelist(methods=["POST"])
def bulk_delete_work_entries(names) -> dict:
	_check_manager(_("delete work entries"))
	entry_names = _parse_names(names, _("Work Entry"))
	deleted = []
	skipped = []
	for entry_name in entry_names:
		docstatus = frappe.db.get_value(WORK_ENTRY_DOCTYPE, entry_name, "docstatus")
		if docstatus is None:
			skipped.append({"name": entry_name, "reason": _("Not found")})
			continue
		if cint(docstatus) == 1:
			skipped.append(
				{"name": entry_name, "reason": _("Submitted work entry cannot be deleted. Cancel it first.")}
			)
			continue
		frappe.delete_doc(WORK_ENTRY_DOCTYPE, entry_name, ignore_permissions=True)
		deleted.append(entry_name)
	return {"deleted": deleted, "skipped": skipped}


@frappe.whitelist()
def search_local_link(doctype, txt="", page_length=20) -> list[dict]:
	_check_user()
	if doctype not in LOCAL_LINK_DOCTYPES:
		frappe.throw(_("Search is not allowed for {0}").format(doctype), frappe.PermissionError)

	limit = min(max(cint(page_length), 1), MAX_LINK_PAGE_LENGTH)
	query = str(txt or "").strip()

	if doctype == "Item":
		or_filters = (
			[["name", "like", f"%{query}%"], ["item_name", "like", f"%{query}%"]] if query else None
		)
		rows = frappe.get_all(
			"Item",
			filters={"disabled": 0, "has_variants": 1, "item_group": "Products"},
			or_filters=or_filters,
			fields=["name", "item_name", "item_group", "stock_uom"],
			order_by="modified desc",
			limit_page_length=limit,
		)
		return [
			{
				"name": row["name"],
				"label": row.get("item_name") or row["name"],
				"description": row.get("item_group") or "",
				"stock_uom": row.get("stock_uom") or "",
			}
			for row in rows
		]

	if doctype == "SD YRP Lot":
		or_filters = [["name", "like", f"%{query}%"], ["item", "like", f"%{query}%"]] if query else None
		rows = frappe.get_all(
			"SD YRP Lot",
			or_filters=or_filters,
			fields=["name", "item"],
			order_by="modified desc",
			limit_page_length=limit,
		)
		return [
			{
				"name": row["name"],
				"label": row["name"],
				"description": row.get("item") or "",
				"item": row.get("item") or "",
			}
			for row in rows
		]

	if doctype == "SD YRP Work Entry Operation":
		or_filters = (
			[["name", "like", f"%{query}%"], ["operation_name", "like", f"%{query}%"]]
			if query
			else None
		)
		rows = frappe.get_all(
			OPERATION_DOCTYPE,
			filters={"disabled": 0},
			or_filters=or_filters,
			fields=["name", "operation_name", "entry_mode", "default_uom"],
			order_by="operation_name asc",
			limit_page_length=limit,
		)
		return [
			{
				"name": row["name"],
				"label": row.get("operation_name") or row["name"],
				"description": f"{row.get('entry_mode') or 'Manual'} · {row.get('default_uom') or DEFAULT_UOM}",
				"entry_mode": row.get("entry_mode") or "Manual",
				"default_uom": row.get("default_uom") or DEFAULT_UOM,
			}
			for row in rows
		]

	# UOM
	filters = [["enabled", "=", 1]]
	if query:
		filters.append(["name", "like", f"%{query}%"])
	rows = frappe.get_all(
		"UOM",
		filters=filters,
		fields=["name"],
		order_by="name asc",
		limit_page_length=limit,
	)
	return [{"name": row["name"], "label": row["name"], "description": ""} for row in rows]


def _parse_designations(designations) -> list[str]:
	if not designations:
		return []
	if isinstance(designations, str):
		text = designations.strip()
		if not text:
			return []
		if text.startswith("["):
			parsed = frappe.parse_json(text)
			if isinstance(parsed, list):
				return [str(d).strip() for d in parsed if str(d or "").strip()]
		return [part.strip() for part in text.split(",") if part.strip()]
	if isinstance(designations, (list, tuple, set)):
		return [str(d).strip() for d in designations if str(d or "").strip()]
	return []


@frappe.whitelist()
def search_hr_employees(txt="", page_length=25, designations=None, local_all_active=0) -> list[dict]:
	_check_user()
	limit = min(max(cint(page_length), 1), MAX_LINK_PAGE_LENGTH)
	query = str(txt or "").strip()

	if cint(local_all_active) == 1:
		try:
			filters = [["status", "=", "Active"]]
			or_filters = (
				[
					["name", "like", f"%{query}%"],
					["employee_name", "like", f"%{query}%"],
					["designation", "like", f"%{query}%"],
				]
				if query
				else None
			)
			rows = (
				frappe.get_all(
					"Employee",
					filters=filters,
					or_filters=or_filters,
					fields=[
						"name",
						"employee_name",
						"designation",
						"department",
						"branch",
						"employment_type",
					],
					order_by="name asc",
					limit_page_length=limit,
				)
				or []
			)
			return [
				{
					"name": row.get("name") or "",
					"employee_name": row.get("employee_name") or row.get("name") or "",
					"designation": (row.get("designation") or "").strip(),
					"department": row.get("department") or "",
					"branch": row.get("branch") or "",
					"employment_type": (row.get("employment_type") or "").strip(),
				}
				for row in rows
			]
		except Exception:
			return []

	desig_list = _parse_designations(designations)
	desig_lower = {d.lower() for d in desig_list}

	try:
		from essdee_yrp.hr import payroll

		site = payroll.PayrollHrSite.connect()
		filters = [["status", "=", "Active"], ["employment_type", "=", "Piece Rate"]]
		if desig_list:
			filters.append(["designation", "in", desig_list])
		or_filters = (
			[
				["name", "like", f"%{query}%"],
				["employee_name", "like", f"%{query}%"],
				["designation", "like", f"%{query}%"],
			]
			if query
			else None
		)
		rows = (
			site.call(
				"frappe.client.get_list",
				doctype="Employee",
				fields=["name", "employee_name", "designation", "department", "branch", "employment_type"],
				filters=filters,
				or_filters=or_filters,
				order_by="name asc",
				limit_page_length=limit if not desig_lower else max(limit * 2, 50),
			)
			or []
		)
		result = []
		for row in rows:
			emp_type = (row.get("employment_type") or "").strip()
			if emp_type != "Piece Rate":
				continue
			desig = (row.get("designation") or "").strip()
			if desig_lower and desig.lower() not in desig_lower:
				continue
			result.append(
				{
					"name": row.get("name") or "",
					"employee_name": row.get("employee_name") or row.get("name") or "",
					"designation": desig,
					"department": row.get("department") or "",
					"branch": row.get("branch") or "",
					"employment_type": emp_type,
				}
			)
			if len(result) >= limit:
				break
		return result
	except frappe.PermissionError:
		raise
	except Exception:
		return []


def get_payroll_piece_totals(from_date, to_date, employees=None) -> dict:
	"""Aggregate submitted Work Entry piece totals and YRP advances per employee for a date range."""
	if not from_date or not to_date:
		return {}

	filters = {
		"docstatus": 1,
		"date": ["between", [str(from_date), str(to_date)]],
		"employee": ["is", "set"],
	}
	if employees:
		emp_list = list(dict.fromkeys(str(emp).strip() for emp in employees if str(emp or "").strip()))
		if emp_list:
			filters["employee"] = ["in", emp_list]

	rows = frappe.get_all(
		WORK_ENTRY_DOCTYPE,
		filters=filters,
		fields=["name", "employee", "date", "entry_type", "total_amount", "advance"],
		limit_page_length=0,
	)

	totals: dict[str, dict] = {}
	for row in rows:
		emp = row.get("employee")
		if not emp:
			continue
		bucket = totals.setdefault(
			emp,
			{
				"piece_amount": 0.0,
				"yrp_advance": 0.0,
				"daily_amounts": {},
				"entry_count": 0,
			},
		)
		amount = flt(row.get("total_amount"))
		advance = flt(row.get("advance")) if row.get("entry_type") != "Cutting" else 0.0
		bucket["piece_amount"] += amount
		bucket["yrp_advance"] += advance
		bucket["entry_count"] += 1
		if row.get("date"):
			day_key = str(row["date"])[:10]
			bucket["daily_amounts"][day_key] = bucket["daily_amounts"].get(day_key, 0.0) + amount

	for bucket in totals.values():
		bucket["piece_amount"] = flt(bucket["piece_amount"], 2)
		bucket["yrp_advance"] = flt(bucket["yrp_advance"], 2)
		bucket["daily_amounts"] = {day: flt(val, 2) for day, val in bucket["daily_amounts"].items()}

	return totals


def get_payroll_draft_work_entry_count(from_date, to_date, employees=None) -> int:
	"""Count Draft Work Entries in the given date range (optionally scoped to employees)."""
	if not from_date or not to_date:
		return 0

	filters = {
		"docstatus": 0,
		"date": ["between", [str(from_date), str(to_date)]],
	}
	if employees:
		emp_list = list(dict.fromkeys(str(emp).strip() for emp in employees if str(emp or "").strip()))
		if emp_list:
			filters["employee"] = ["in", emp_list]

	return cint(frappe.db.count(WORK_ENTRY_DOCTYPE, filters=filters))

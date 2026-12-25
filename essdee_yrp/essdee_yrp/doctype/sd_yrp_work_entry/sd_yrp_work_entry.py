import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

DOCSTATUS_TO_STATUS = {
	0: "Draft",
	1: "Submitted",
	2: "Cancelled",
}

FINISHING_OPERATIONS = ("Ironing", "Packing", "Box Folding")
CUTTING_ALLOWED_UOMS = ("Pcs", "Dozen")

OPERATION_TO_GRN_PROCESSES = {
	"Ironing": ["Ironing", "Ironing and Packing"],
	"Packing": ["Packing", "Ironing and Packing"],
	"Box Folding": ["Box Folding"],
	"Cutting": ["Cutting"],
	"Sewing": ["Sewing", "Stitching"],
}

_GRN_PROCESS_TO_OPERATIONS_CANONICAL = {
	"ironing": ["Ironing"],
	"ironing and packing": ["Ironing", "Packing"],
	"ironing & packing": ["Ironing", "Packing"],
	"packing": ["Packing"],
	"box folding": ["Box Folding"],
	"cutting": ["Cutting"],
	"sewing": ["Sewing"],
	"stitching": ["Sewing"],
}

RATE_STATUS_PRIORITY = {
	"Approved": 0,
	"Pending": 1,
	"Rejected": 2,
	"Expired": 3,
}


def _get_group_process_members() -> dict[str, list[str]]:
	"""Return {group_process_name: [child_process_names]} for YRP Process groups."""
	if not frappe.db.exists("DocType", "YRP Process Details"):
		return {}
	rows = frappe.get_all(
		"YRP Process Details",
		filters={"parenttype": "YRP Process"},
		fields=["parent", "process_name"],
		limit_page_length=0,
	)
	groups: dict[str, list[str]] = {}
	for row in rows:
		parent = (row.get("parent") or "").strip()
		child = (row.get("process_name") or "").strip()
		if parent and child:
			members = groups.setdefault(parent, [])
			if child not in members:
				members.append(child)
	return groups


def get_operations_for_grn_process(process_name: str, group_members: dict[str, list[str]] | None = None) -> list[str]:
	"""Map a YRP GRN process_name (including group processes like 'Ironing and Packing') to Work Entry operations."""
	raw = str(process_name or "").strip()
	if not raw:
		return []
	ops: list[str] = []
	for op in _GRN_PROCESS_TO_OPERATIONS_CANONICAL.get(raw.lower(), []):
		if op not in ops:
			ops.append(op)

	groups = _get_group_process_members() if group_members is None else group_members
	for child in groups.get(raw, []):
		for op in _GRN_PROCESS_TO_OPERATIONS_CANONICAL.get(child.lower(), []):
			if op not in ops:
				ops.append(op)
	return ops


def get_grn_processes_for_operation(operation: str) -> list[str]:
	op = str(operation or "").strip()
	if not op:
		return []
	processes = list(OPERATION_TO_GRN_PROCESSES.get(op, [op]))
	for group_name, children in _get_group_process_members().items():
		mapped_children = {
			mapped
			for child in children
			for mapped in _GRN_PROCESS_TO_OPERATIONS_CANONICAL.get(child.lower(), [])
		}
		if op in mapped_children and group_name not in processes:
			processes.append(group_name)
	return processes


def get_grn_remaining(
	lot: str,
	item: str,
	operation: str,
	exclude_entry: str | None = None,
) -> dict:
	lot = str(lot or "").strip()
	item = str(item or "").strip()
	operation = str(operation or "").strip()
	if not lot or not item or not operation:
		return {"grn_qty": 0.0, "used_qty": 0.0, "remaining_qty": 0.0, "grn_ids": []}

	processes = get_grn_processes_for_operation(operation)
	grns = frappe.get_all(
		"YRP Goods Received Note",
		filters={
			"docstatus": 1,
			"lot": lot,
			"item": item,
			"process_name": ["in", processes],
		},
		fields=["name", "total_received_quantity"],
		order_by="name asc",
		limit_page_length=0,
	)
	grn_qty = flt(sum(flt(row.get("total_received_quantity")) for row in grns))
	grn_ids = [row["name"] for row in grns]

	detail_filters = {
		"parenttype": "SD YRP Work Entry",
		"docstatus": ["!=", 2],
		"lot": lot,
		"item": item,
		"operation": operation,
	}
	if exclude_entry:
		detail_filters["parent"] = ["!=", exclude_entry]

	detail_rows = frappe.get_all(
		"SD YRP Work Entry Detail",
		filters=detail_filters,
		fields=["parent", "qty"],
		limit_page_length=0,
	)
	used_qty = 0.0
	if detail_rows:
		parent_names = list({row["parent"] for row in detail_rows if row.get("parent")})
		live_parents = set(
			frappe.get_all(
				"SD YRP Work Entry",
				filters={"name": ["in", parent_names], "docstatus": ["!=", 2]},
				pluck="name",
				limit_page_length=0,
			)
		)
		used_qty = flt(sum(flt(row.get("qty")) for row in detail_rows if row.get("parent") in live_parents))

	remaining_qty = flt(max(grn_qty - used_qty, 0.0))
	return {
		"grn_qty": grn_qty,
		"used_qty": used_qty,
		"remaining_qty": remaining_qty,
		"grn_ids": grn_ids,
	}


def get_lot_set_parts_map(lots) -> dict[str, dict]:
	lot_names = list({str(l).strip() for l in (lots or []) if l and str(l).strip()})
	if not lot_names:
		return {}

	result: dict[str, dict] = {
		lot_name: {"is_set_item": False, "set_part_count": 1, "set_parts": []}
		for lot_name in lot_names
	}

	if not frappe.db.exists("DocType", "SD YRP Lot"):
		return result

	lot_rows = frappe.get_all(
		"SD YRP Lot",
		filters={"name": ["in", lot_names]},
		fields=["name", "production_detail"],
		limit_page_length=0,
	)
	lot_to_ipd = {
		row["name"]: str(row.get("production_detail") or "").strip()
		for row in lot_rows
		if row.get("name")
	}
	ipd_names = list({ipd for ipd in lot_to_ipd.values() if ipd})
	if not ipd_names or not frappe.db.exists("DocType", "YRP Item Production Detail"):
		return result

	ipd_rows = frappe.get_all(
		"YRP Item Production Detail",
		filters={"name": ["in", ipd_names]},
		fields=["name", "is_set_item", "set_item_attribute"],
		limit_page_length=0,
	)
	set_ipds = {
		row["name"]: str(row.get("set_item_attribute") or "").strip()
		for row in ipd_rows
		if row.get("name") and cint(row.get("is_set_item")) == 1
	}
	if not set_ipds:
		return result

	set_ipd_names = list(set_ipds.keys())
	has_attr_val_dt = bool(frappe.db.exists("DocType", "YRP Item Attribute Value"))

	ipd_to_mapping: dict[str, str] = {}
	if frappe.db.exists("DocType", "YRP IPD Item Attribute"):
		attr_rows = frappe.get_all(
			"YRP IPD Item Attribute",
			filters={"parent": ["in", set_ipd_names]},
			fields=["parent", "attribute", "mapping"],
			limit_page_length=0,
		)
		for row in attr_rows:
			parent_ipd = str(row.get("parent") or "").strip()
			set_attr = set_ipds.get(parent_ipd) or ""
			mapping = str(row.get("mapping") or "").strip()
			if (
				parent_ipd
				and set_attr
				and str(row.get("attribute") or "").strip() == set_attr
				and mapping
				and parent_ipd not in ipd_to_mapping
			):
				ipd_to_mapping[parent_ipd] = mapping

	mapping_to_raw_vals: dict[str, list[str]] = {}
	raw_attr_val_ids: set[str] = set()
	if ipd_to_mapping and frappe.db.exists("DocType", "YRP Item Item Attribute Mapping Value"):
		mapping_names = list(set(ipd_to_mapping.values()))
		mapping_val_rows = frappe.get_all(
			"YRP Item Item Attribute Mapping Value",
			filters={"parent": ["in", mapping_names]},
			fields=["parent", "attribute_value", "idx"],
			order_by="idx asc",
			limit_page_length=0,
		)
		mapping_val_rows.sort(key=lambda r: cint(r.get("idx")))
		for row in mapping_val_rows:
			m_parent = str(row.get("parent") or "").strip()
			val = str(row.get("attribute_value") or "").strip()
			if m_parent and val:
				vals = mapping_to_raw_vals.setdefault(m_parent, [])
				if val not in vals:
					vals.append(val)
				raw_attr_val_ids.add(val)

	fallback_ipds = [
		ipd_name
		for ipd_name in set_ipd_names
		if not mapping_to_raw_vals.get(ipd_to_mapping.get(ipd_name, ""))
	]
	fallback_to_raw_vals: dict[str, list[str]] = {}
	if fallback_ipds and frappe.db.exists(
		"DocType", "SD YRP Item Production Detail Set Item Combination"
	):
		comb_rows = frappe.get_all(
			"SD YRP Item Production Detail Set Item Combination",
			filters={
				"parent": ["in", fallback_ipds],
				"parentfield": "set_item_combination_details",
			},
			fields=["parent", "set_item_attribute_value", "idx"],
			order_by="idx asc",
			limit_page_length=0,
		)
		comb_rows.sort(key=lambda r: cint(r.get("idx")))
		for row in comb_rows:
			c_parent = str(row.get("parent") or "").strip()
			val = str(row.get("set_item_attribute_value") or "").strip()
			if c_parent and val:
				vals = fallback_to_raw_vals.setdefault(c_parent, [])
				if val not in vals:
					vals.append(val)
				raw_attr_val_ids.add(val)

	attr_val_display: dict[str, str] = {}
	if raw_attr_val_ids and has_attr_val_dt:
		av_rows = frappe.get_all(
			"YRP Item Attribute Value",
			filters={"name": ["in", list(raw_attr_val_ids)]},
			fields=["name", "attribute_value"],
			limit_page_length=0,
		)
		for row in av_rows:
			if row.get("name"):
				disp = str(row.get("attribute_value") or "").strip()
				if disp:
					attr_val_display[row["name"]] = disp

	ipd_info_map: dict[str, dict] = {}
	for ipd_name in set_ipd_names:
		raw_parts = mapping_to_raw_vals.get(ipd_to_mapping.get(ipd_name, "")) or fallback_to_raw_vals.get(
			ipd_name, []
		)
		parts: list[str] = []
		for raw_v in raw_parts:
			label = attr_val_display.get(raw_v, raw_v)
			if label and label not in parts:
				parts.append(label)
		ipd_info_map[ipd_name] = {
			"is_set_item": True,
			"set_part_count": max(len(parts), 1),
			"set_parts": parts,
		}

	for lot_name in lot_names:
		ipd_name = lot_to_ipd.get(lot_name, "")
		if ipd_name and ipd_name in ipd_info_map:
			info = ipd_info_map[ipd_name]
			result[lot_name] = {
				"is_set_item": True,
				"set_part_count": info["set_part_count"],
				"set_parts": list(info["set_parts"]),
			}

	return result


def get_uom_factor(uom: str, lot: str = "", lot_set_map: dict | None = None) -> int:
	u = (uom or "Pcs").strip() or "Pcs"
	if u == "Dozen":
		return 12
	if u == "Set":
		lot_key = str(lot or "").strip()
		if not lot_key:
			return 1
		info = (lot_set_map or {}).get(lot_key) or get_lot_set_parts_map([lot_key]).get(lot_key) or {}
		return max(cint(info.get("set_part_count")) or 1, 1)
	return 1


def get_cutting_uom_factor(uom: str) -> float:
	if (uom or "Pcs").strip() == "Dozen":
		return 1.0 / 12.0
	return 1.0


def _sort_rate_candidates(rows: list[dict], preferred_uom: str = "") -> list[dict]:
	pref = str(preferred_uom or "").strip()
	rows.sort(
		key=lambda r: (
			RATE_STATUS_PRIORITY.get(r.get("status"), 9),
			-(
				frappe.utils.get_datetime(r.get("decided_on") or r.get("requested_on") or r.get("modified")).timestamp()
				if (r.get("decided_on") or r.get("requested_on") or r.get("modified"))
				else 0.0
			),
			0 if (pref and r.get("uom") == pref) else 1,
		)
	)
	return rows


def get_best_rate_for(item: str, operation: str, uom: str = "Pcs") -> dict | None:
	item = str(item or "").strip()
	operation = str(operation or "").strip()
	if not item or not operation:
		return None
	norm_uom = str(uom or "Pcs").strip() or "Pcs"
	if operation == "Cutting" and norm_uom not in CUTTING_ALLOWED_UOMS:
		return None
	rows = frappe.get_all(
		"SD YRP Work Entry Item Rate",
		filters={"item": item, "operation": operation, "uom": norm_uom},
		fields=[
			"name",
			"item",
			"operation",
			"uom",
			"rate",
			"status",
			"approver",
			"rejection_reason",
			"requested_by",
			"requested_on",
			"decided_by",
			"decided_on",
			"note",
			"modified",
		],
		limit_page_length=0,
	)
	if not rows:
		return None
	_sort_rate_candidates(rows)
	return rows[0]


def get_best_cutting_rate_for(item: str, preferred_uom: str = "") -> dict | None:
	item = str(item or "").strip()
	if not item:
		return None
	pref = str(preferred_uom or "").strip()
	if pref in CUTTING_ALLOWED_UOMS:
		exact = get_best_rate_for(item, "Cutting", pref)
		if exact and exact.get("status") == "Approved" and flt(exact.get("rate")) > 0:
			return exact
	rows = frappe.get_all(
		"SD YRP Work Entry Item Rate",
		filters={"item": item, "operation": "Cutting", "uom": ["in", list(CUTTING_ALLOWED_UOMS)]},
		fields=[
			"name",
			"item",
			"operation",
			"uom",
			"rate",
			"status",
			"approver",
			"rejection_reason",
			"requested_by",
			"requested_on",
			"decided_by",
			"decided_on",
			"note",
			"modified",
		],
		limit_page_length=0,
	)
	if not rows:
		return None
	_sort_rate_candidates(rows, preferred_uom=pref)
	return rows[0]


def format_unapproved_rate_error(item: str, operation: str, rate_doc: dict | None, uom: str = "") -> str:
	norm_uom = str(uom or "").strip()
	target_label = (
		f"{item} · {operation} ({norm_uom})"
		if norm_uom and (operation != "Cutting" or norm_uom != "Pcs")
		else f"{item} · {operation}"
	)
	if rate_doc:
		status = rate_doc.get("status")
		if status == "Pending":
			return _("Rate for {0} is waiting for approval.").format(target_label)
		if status == "Rejected":
			reason = (rate_doc.get("rejection_reason") or "").strip()
			if reason:
				return _("Rate for {0} was rejected ({1}).").format(target_label, reason)
			return _("Rate for {0} was rejected.").format(target_label)
		if status == "Expired":
			return _("Rate for {0} has expired.").format(target_label)
	return _("Rate for {0} is not approved yet.").format(target_label)


class SDYRPWorkEntry(Document):
	def validate(self):
		if self.entry_type == "Cutting":
			self.advance = 0
		elif flt(self.advance) < 0:
			frappe.throw(_("Advance cannot be negative."), frappe.ValidationError)

		emp_id = (self.employee or "").strip()
		if emp_id:
			self.employee = emp_id
		if self.employee_name:
			cleaned_name = str(self.employee_name).strip()
			suffix = f"({emp_id})"
			if emp_id and cleaned_name.endswith(suffix):
				cleaned_name = cleaned_name[: -len(suffix)].strip()
			self.employee_name = cleaned_name

		if self.entry_type != "Cutting" and not emp_id:
			frappe.throw(_("Employee is required for Manual Work Entries."), frappe.ValidationError)

		if emp_id and (
			not (self.employee_name or "").strip()
			or self.employee_name.strip() == emp_id
			or not (self.employee_designation or "").strip()
		):
			local_emp = (
				frappe.db.get_value("Employee", emp_id, ["employee_name", "designation"], as_dict=True)
				if frappe.db.exists("DocType", "Employee")
				else None
			)
			if local_emp:
				if not (self.employee_name or "").strip() or self.employee_name.strip() == emp_id:
					self.employee_name = (local_emp.get("employee_name") or "").strip() or emp_id
				if not (self.employee_designation or "").strip() and local_emp.get("designation"):
					self.employee_designation = (local_emp.get("designation") or "").strip()
			elif not (
				self.entry_type == "Cutting"
				and (self.employee_name or "").strip()
				and self.employee_name.strip() != emp_id
			):
				hr_cache = getattr(frappe.local, "_we_hr_emp_cache", None)
				if hr_cache is None:
					hr_cache = {}
					frappe.local._we_hr_emp_cache = hr_cache
				if emp_id in hr_cache:
					hr_emp = hr_cache[emp_id]
					if hr_emp:
						if not (self.employee_name or "").strip() or self.employee_name.strip() == emp_id:
							self.employee_name = (hr_emp.get("employee_name") or "").strip() or emp_id
						if not (self.employee_designation or "").strip() and hr_emp.get("designation"):
							self.employee_designation = (hr_emp.get("designation") or "").strip()
				else:
					msg_log = getattr(frappe.local, "message_log", None)
					msg_count = len(msg_log) if isinstance(msg_log, list) else None
					err_log = getattr(frappe.local, "error_log", None)
					err_count = len(err_log) if isinstance(err_log, list) else None
					try:
						from essdee_yrp.hr.hr_site import HrSite
						from essdee_yrp.hr.payroll import PayrollHrSite

						hr_emp = None
						if HrSite.from_settings().is_configured:
							site = PayrollHrSite.connect()
							call_res = site.call(
								"frappe.client.get_list",
								doctype="Employee",
								fields=["name", "employee_name", "designation"],
								filters=[["name", "=", emp_id]],
								limit_page_length=1,
							)
							if isinstance(call_res, list):
								if call_res and isinstance(call_res[0], dict):
									hr_emp = call_res[0]
							else:
								list_res = site.get_list(
									"Employee",
									["name", "employee_name", "designation"],
									[["name", "=", emp_id]],
									limit=1,
								)
								if isinstance(list_res, list) and list_res and isinstance(list_res[0], dict):
									hr_emp = list_res[0]
								else:
									doc_res = site.get_doc("Employee", emp_id)
									if isinstance(doc_res, dict):
										hr_emp = doc_res
						hr_cache[emp_id] = hr_emp
						if hr_emp:
							if not (self.employee_name or "").strip() or self.employee_name.strip() == emp_id:
								self.employee_name = (hr_emp.get("employee_name") or "").strip() or emp_id
							if not (self.employee_designation or "").strip() and hr_emp.get("designation"):
								self.employee_designation = (hr_emp.get("designation") or "").strip()
					except Exception:
						hr_cache[emp_id] = None
						if msg_count is not None:
							del msg_log[msg_count:]
						if err_count is not None:
							del err_log[err_count:]

		if not self.details:
			frappe.throw(_("At least one work detail row is required."), frappe.ValidationError)

		self._sync_and_calculate_rows(require_approved=False)
		self.status = DOCSTATUS_TO_STATUS.get(cint(self.docstatus), "Draft")

	def _sync_and_calculate_rows(self, require_approved: bool = False):
		lot_set_map = get_lot_set_parts_map([r.lot for r in self.details if getattr(r, "lot", None)])
		total_qty = 0.0
		total_rate = 0.0
		total_amount = 0.0

		for idx, row in enumerate(self.details, start=1):
			qty = flt(row.qty)
			row.excess_qty = 0
			rate = flt(row.rate)

			if qty <= 0:
				frappe.throw(_("Row {0}: Qty must be greater than 0.").format(idx), frappe.ValidationError)
			if rate < 0:
				frappe.throw(_("Row {0}: Rate cannot be negative.").format(idx), frappe.ValidationError)

			raw_uom = (row.uom or "").strip()
			row.uom = raw_uom or "Pcs"
			is_cutting_row = self.entry_type == "Cutting" or row.operation == "Cutting"
			if is_cutting_row and row.uom not in CUTTING_ALLOWED_UOMS:
				frappe.throw(
					_("Row {0}: For Cutting, UOM must be one of: Pcs, Dozen.").format(idx),
					frappe.ValidationError,
				)

			if row.item and row.operation:
				best_rate = get_best_rate_for(row.item, row.operation, row.uom)
				if (
					is_cutting_row
					and not raw_uom
					and not (best_rate and best_rate.get("status") == "Approved" and flt(best_rate.get("rate")) > 0)
				):
					alt_cut_rate = get_best_cutting_rate_for(row.item)
					if alt_cut_rate:
						best_rate = alt_cut_rate
						row.uom = alt_cut_rate.get("uom") or "Pcs"
				is_approved = bool(
					best_rate and best_rate.get("status") == "Approved" and flt(best_rate.get("rate")) > 0
				)
				if require_approved:
					if not is_approved:
						frappe.throw(
							format_unapproved_rate_error(row.item, row.operation, best_rate, uom=row.uom),
							frappe.ValidationError,
						)
					rate = flt(best_rate["rate"])
					row.rate = rate
					row.rate_source = best_rate["name"]
				elif is_approved and (rate <= 0 or not (row.rate_source or "").strip()):
					if rate <= 0:
						rate = flt(best_rate["rate"])
						row.rate = rate
						row.rate_source = best_rate["name"]
					elif flt(rate, 4) == flt(best_rate["rate"], 4):
						row.rate_source = best_rate["name"]

			row.total_qty = flt(qty)
			if is_cutting_row:
				if row.uom == "Dozen":
					one_pcs_rate = rate / 12.0
					row.amount = flt(one_pcs_rate * qty, 2)
				else:
					row.amount = flt(rate * qty, 2)
			else:
				factor = get_uom_factor(row.uom, row.lot or "", lot_set_map)
				row.amount = flt(qty * factor * rate, 2)

			total_qty += row.total_qty
			total_rate += rate
			total_amount += row.amount

		self.total_qty = flt(total_qty)
		self.total_excess_qty = 0.0
		self.total_rate = flt(total_rate, 2)
		self.total_amount = flt(total_amount, 2)
		self.net_amount = flt(self.total_amount - flt(self.advance), 2)

	def _validate_grn_limits(self):
		"""No-op: GRN quantity limit enforcement is currently disabled.

		Users enter quantities directly; GRN limits will be re-introduced in a future phase.
		"""
		return

	def before_submit(self):
		if not (self.employee or "").strip():
			frappe.throw(_("Employee is required to submit a Work Entry."), frappe.ValidationError)

		self._sync_and_calculate_rows(require_approved=True)

		locked_rows = frappe.db.sql(
			"""
			SELECT name, docstatus
			FROM `tabSD YRP Work Entry`
			WHERE employee = %s AND date = %s AND docstatus IN (0, 1)
			ORDER BY name ASC
			FOR UPDATE
			""",
			(self.employee, self.date),
			as_dict=True,
		)
		existing = next(
			(r["name"] for r in locked_rows if cint(r["docstatus"]) == 1 and r["name"] != self.name),
			None,
		)
		if existing:
			frappe.throw(
				_(
					"Employee {0} already has a submitted Work Entry ({1}) for {2}. "
					"Only one submitted entry per employee per date is allowed."
				).format(self.employee, existing, self.date),
				frappe.ValidationError,
			)
		self.status = "Submitted"

	def on_cancel(self):
		self.db_set("status", "Cancelled")

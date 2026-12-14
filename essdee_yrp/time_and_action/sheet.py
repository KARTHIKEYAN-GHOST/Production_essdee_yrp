"""/web Planning T&A sheet: every T&A as one row with planned and actual dates per action, like the delivery plan sheet."""

import frappe
from frappe import _

from essdee_yrp.cutting_allocation.allocation import (
	CUTTING_FIELDS,
	get_pending_qty,
	get_queue_starts,
	is_allocation_edit_user,
)
from essdee_yrp.time_and_action.create import LOT, PRODUCTION_ORDER, TIME_AND_ACTION
from essdee_yrp.time_and_action.lot_progress import LotProgress
from essdee_yrp.time_and_action.work_order_dates import get_lot_cut_quantities

DETAIL = "SD YRP Time and Action Detail"
ACTION_MASTER = "SD YRP Action Master"
ROW_FIELDS = (
	"name",
	"against",
	"lot",
	"item",
	"sizes",
	"qty",
	"status",
	"delay",
	"rescheduled_delay",
	"start_date",
	"end_date",
	"master",
	"master_description",
	"fabric",
	"product_type",
	"emblishment",
	"season",
	"production_order",
	"assigned_person_name",
	*CUTTING_FIELDS,
)
STEP_FIELDS = ("lead_time", "planned", "rescheduled", "actual", "diff", "reason")
SHEET_TABS = ("Machine", "Manual")
OPEN_STATUS = "In Progress"
STAGE_LABELS = {
	"fabric receiving": "Fabric not received",
	"fabric receipt including collar": "Fabric not received",
	"file receipt and sample evaluation": "File not received",
	"cutting": "In cutting",
	"emblishment": "In embellishment",
	"sewing": "In sewing",
	"ironning and packing": "In ironing",
	"dispatch": "Ready for dispatch",
}


@frappe.whitelist()
def get_time_and_action_sheet(
	masters: list | str | None = None,
	status: str | None = None,
	search: str | None = None,
	season: str | None = None,
) -> dict:
	"""T&A rows with one cell per action, and the actions in sheet order; read in one query. `masters`: Action Masters, a list or JSON list."""
	if not frappe.has_permission(TIME_AND_ACTION, "read"):
		frappe.throw(_("Not permitted to read Time and Action"), frappe.PermissionError)
	masters = frappe.parse_json(masters) if isinstance(masters, str) else masters
	records = get_sheet_query(masters, status, search, season).run(as_dict=True)
	payload = group_sheet_rows(records)
	queue_starts = get_queue_starts()
	lots = {row["lot"] for row in payload["rows"] if row["against"] == LOT}
	cut_quantities = get_lot_cut_quantities(lots)
	progress = LotProgress(lots)
	for row in payload["rows"]:
		row["is_cutting_start"] = row["name"] in queue_starts
		row["cutting_qty"] = row["finishing_grn_qty"] = row["dispatched_qty"] = None
		is_ppo = row["against"] == PRODUCTION_ORDER
		row["lot"], row["ppo"] = (None, row["lot"]) if is_ppo else (row["lot"], None)
		if row["against"] == LOT:
			add_lot_progress(row, progress, cut_quantities)
		row["pending_qty"] = get_pending_qty(row["qty"], row["dispatched_qty"])
	return {
		**payload,
		"can_edit_cutting": bool(frappe.has_permission(TIME_AND_ACTION, "write")),
		"can_edit_allocation": is_allocation_edit_user(),
	}


def add_lot_progress(row: dict, progress: LotProgress, cut_quantities: dict) -> None:
	"""Cut, Finishing Plan GRN and dispatched pieces of a Lot row, and its quantity-based status."""
	lot = row["lot"]
	row["cutting_qty"] = cut_quantities.get(lot, 0)
	row["finishing_grn_qty"] = progress.packed_pieces.get(lot, 0)
	row["dispatched_qty"] = progress.dispatched_pieces.get(lot, 0)
	row["stage"] = progress.get_status(lot, row["stage"])


def get_sheet_query(masters=None, status=None, search=None, season=None):
	"""T&A x action rows with Lot and Action Master facts, honouring the user's T&A read permissions."""
	parent = frappe.qb.DocType(TIME_AND_ACTION)
	detail = frappe.qb.DocType(DETAIL)
	lot = frappe.qb.DocType(LOT)
	action_master = frappe.qb.DocType(ACTION_MASTER)
	filters = {"status": status} if status else {}
	if masters:
		filters["master"] = ["in", masters]
	query = (
		frappe.qb.get_query(TIME_AND_ACTION, fields=["name"], filters=filters, ignore_permissions=False)
		.inner_join(detail)
		.on(
			(detail.parent == parent.name)
			& (detail.parenttype == TIME_AND_ACTION)
			& (detail.parentfield == "details")
		)
		.left_join(lot)
		.on((parent.against == LOT) & (lot.name == parent.against_id))
		.left_join(action_master)
		.on(action_master.name == parent.master)
		.select(
			parent.against,
			parent.against_id.as_("lot"),
			parent.item,
			parent.sizes,
			parent.qty,
			parent.status,
			parent.delay,
			parent.rescheduled_delay,
			parent.start_date,
			parent.end_date,
			parent.master,
			action_master.description.as_("master_description"),
			action_master.fabric,
			action_master.product_type,
			action_master.emblishment,
			lot.season,
			lot.production_order,
			lot.assigned_person_name,
			*(parent[field] for field in CUTTING_FIELDS),
			detail.action,
			detail.lead_time,
			detail.date.as_("planned"),
			detail.rescheduled_date.as_("rescheduled"),
			detail.actual_date.as_("actual"),
			detail.date_diff.as_("diff"),
			detail.reason,
		)
		.orderby(parent.start_date)
		.orderby(parent.name)
		.orderby(detail.idx)
	)
	if search:
		pattern = f"%{search}%"
		query = query.where(
			parent.against_id.like(pattern) | parent.item.like(pattern) | parent.name.like(pattern)
		)
	if season:
		query = query.where(lot.season == season)
	return query


def group_sheet_rows(records: list[dict]) -> dict:
	"""One row per T&A with `steps` keyed by action, and the actions merged in each T&A's own order."""
	rows = {}
	sequences = {}
	for record in records:
		row = rows.setdefault(
			record.name, {**{field: record.get(field) for field in ROW_FIELDS}, "steps": {}}
		)
		row["steps"][record.action] = {field: record.get(field) for field in STEP_FIELDS}
		sequences.setdefault(record.name, []).append(record.action)
	for row in rows.values():
		row["stage"] = get_stage(row["steps"])
		row["is_completed"] = is_last_action_done(sequences[row["name"]], row["steps"])
	steps = [{"action": action} for action in merge_step_order(sequences.values())]
	return {"steps": steps, "rows": list(rows.values())}


def is_last_action_done(sequence: list[str], steps: dict) -> bool:
	"""A T&A is completed once its last action (by idx), whatever its name, has an actual date."""
	return bool(sequence and steps[sequence[-1]].get("actual"))


def get_completed_lots(lots) -> set[str]:
	"""Lots whose every non-Frozen Lot T&A has an actual date on its last action; the /web grids hide them by default."""
	done_by_lot = {}
	for owner in get_lot_steps(lots):
		done_by_lot.setdefault(owner.lot, []).append(is_last_action_done(owner.sequence, owner.steps))
	return {lot for lot, done in done_by_lot.items() if all(done)}


def get_lot_stages(lots) -> dict[str, str]:
	"""{lot: sheet Status} of each Lot's non-Frozen T&A, an In Progress one first; Lots without a T&A are left out."""
	stages = {}
	owners = get_lot_steps(lots)
	progress = LotProgress(owner.lot for owner in owners)
	for owner in sorted(owners, key=lambda owner: owner.status != "In Progress"):
		if owner.lot not in stages:
			stages[owner.lot] = progress.get_status(owner.lot, get_stage(owner.steps))
	return stages


def get_lot_steps(lots) -> list:
	"""Every non-Frozen Lot T&A of `lots` with its `steps` ({action: {actual}}) and action `sequence`, in two queries."""
	if not lots:
		return []
	owners = {
		row.name: frappe._dict(row, steps={}, sequence=[])
		for row in frappe.get_all(
			TIME_AND_ACTION,
			filters={"against": LOT, "against_id": ["in", list(lots)], "status": ["!=", "Frozen"]},
			fields=["name", "against_id as lot", "status"],
			order_by="creation desc",
		)
	}
	if not owners:
		return []
	for detail in frappe.get_all(
		DETAIL,
		filters={"parenttype": TIME_AND_ACTION, "parentfield": "details", "parent": ["in", list(owners)]},
		fields=["parent", "action", "actual_date as actual"],
		order_by="parent asc, idx asc",
	):
		owners[detail.parent].steps[detail.action] = {"actual": detail.actual}
		owners[detail.parent].sequence.append(detail.action)
	return list(owners.values())


def get_stage(steps: dict) -> str:
	"""Delivery plan status: `Dispatched` once DISPATCH has an actual date, else the stage of the first action without one."""
	by_key = {" ".join(action.split()).lower(): step for action, step in steps.items()}
	if by_key.get("dispatch", {}).get("actual"):
		return "Dispatched"
	pending = next((action for action, step in steps.items() if not step["actual"]), None)
	if not pending:
		return "Completed"
	return STAGE_LABELS.get(" ".join(pending.split()).lower(), f"Waiting for {pending}")


def merge_step_order(sequences) -> list[str]:
	"""Actions of every sequence once; an action new to the list lands right after the action it follows."""
	order = []
	for sequence in sequences:
		previous = None
		for action in sequence:
			if action not in order:
				order.insert(order.index(previous) + 1 if previous else len(order), action)
			previous = action
	return order


def get_completed_time_and_actions(names) -> set[str]:
	"""T&As whose last action (by idx) has an actual date, as `is_last_action_done` reads a sheet row."""
	last_actuals = {}
	for detail in frappe.get_all(
		DETAIL,
		filters={
			"parenttype": TIME_AND_ACTION,
			"parentfield": "details",
			"parent": ["in", list(names) or [""]],
		},
		fields=["parent", "actual_date"],
		order_by="parent asc, idx asc",
	):
		last_actuals[detail.parent] = detail.actual_date
	return {name for name, actual in last_actuals.items() if actual}


def get_sheet_tab_rows(against_ids=None) -> list:
	"""In Progress T&As as the Machine and Manual tabs take them (Machine also takes a T&A with no Cutting Type), with their
	pending qty; `is_pending`: on the tab with Show completed off (not fully dispatched, last action not done).
	`against_ids` narrows to those Lots' and Production Orders' T&As."""
	filters = {"status": OPEN_STATUS}
	if against_ids is not None:
		filters["against_id"] = ["in", list(against_ids) or [""]]
	rows = frappe.get_all(
		TIME_AND_ACTION,
		filters=filters,
		fields=["name", "against", "against_id", "item", "qty", "cutting_type"],
		order_by="name asc",
	)
	dispatched = LotProgress(row.against_id for row in rows if row.against == LOT).dispatched_pieces
	completed = get_completed_time_and_actions(row.name for row in rows)
	tab_rows = []
	for row in rows:
		tab = row.cutting_type or SHEET_TABS[0]
		if tab not in SHEET_TABS:
			continue
		is_lot = row.against == LOT
		dispatched_qty = dispatched.get(row.against_id, 0) if is_lot else 0
		pending_qty = get_pending_qty(row.qty, dispatched_qty)
		tab_rows.append(
			frappe._dict(
				name=row.name,
				tab=tab,
				lot=row.against_id if is_lot else None,
				ppo=None if is_lot else row.against_id,
				item=row.item,
				pending_qty=pending_qty,
				is_pending=not (dispatched_qty > 0 and pending_qty <= 0) and row.name not in completed,
			)
		)
	return tab_rows


def get_pending_counts(tab_rows) -> dict[str, int]:
	"""{tab: pending T&As}, the Machine and Manual tab badges."""
	counts = dict.fromkeys(SHEET_TABS, 0)
	for row in tab_rows:
		counts[row.tab] += row.is_pending
	return counts

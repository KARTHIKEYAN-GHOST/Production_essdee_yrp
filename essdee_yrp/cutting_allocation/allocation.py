"""Cutting Allocation on the T&A: per cutting type, T&As in priority order share one cutting queue."""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from essdee_yrp.cutting_allocation.schedule import CuttingRow, schedule_cutting_rows
from essdee_yrp.finishing_allocation.schedule import add_working_days
from essdee_yrp.leave_allocation.holidays import CUTTING_WORK_STATION_FIELDS, get_work_station_calendar
from essdee_yrp.time_and_action.holidays import get_company_holidays, get_holiday_calendar
from essdee_yrp.time_and_action.lot_progress import LotProgress

TIME_AND_ACTION = "SD YRP Time and Action"
LOT = "SD YRP Lot"
OPEN_STATUS = "In Progress"
SETTINGS = "SD YRP T and A Settings"
CUTTING_TYPES = ("Machine", "Manual")
INPUT_FIELDS = (
	"cutting_type",
	"cutting_priority",
	"cutting_target",
	"fixed_cutting_start_date",
)
NUMBER_FIELDS = ("cutting_priority", "cutting_target")
SNAPSHOT_FIELDS = (
	"cutting_duration",
	"planned_cutting_start_date",
	"planned_cutting_end_date",
	"planned_cutting_dispatch_date",
)
CUTTING_FIELDS = (*INPUT_FIELDS, *SNAPSHOT_FIELDS)


def is_allocation_edit_user() -> bool:
	"""The session user is the T and A Settings Allocation Edit User, the one user who edits the cutting sheets' Serial No
	and Finishing Allocation Starts; blank means nobody."""
	user = frappe.db.get_single_value(SETTINGS, "allocation_edit_user")
	return bool(user) and user == frappe.session.user


def check_allocation_edit_user(field_label: str):
	if not is_allocation_edit_user():
		frappe.throw(
			_("Only the Allocation Edit User of T and A Settings can edit {0}.").format(_(field_label)),
			frappe.PermissionError,
		)


def get_cutting_calendar(cutting_type: str):
	"""The cutting type's Work Station leave days, else the Cutting Holiday List, else the Company's."""
	work_station = frappe.db.get_single_value(SETTINGS, CUTTING_WORK_STATION_FIELDS[cutting_type])
	if work_station:
		return get_work_station_calendar(work_station)
	holiday_list = frappe.db.get_single_value(SETTINGS, "cutting_holiday_list")
	return get_holiday_calendar(holiday_list) if holiday_list else get_company_holidays()


def to_cutting_row(row) -> CuttingRow:
	"""Duration = the T&A's Planned Qty / Target."""
	return CuttingRow(flt(row.qty), flt(row.cutting_target))


def get_queue_start(chain, ahead, closed, calendar):
	"""The first scheduled row's typed start; a start left on a row `ahead` hands over to the working day after the closed rows' latest stored End, else the earliest left on a later row (the first row was re-prioritised)."""
	if not chain:
		return None
	first = chain[0]
	if first.fixed_cutting_start_date:
		return getdate(first.fixed_cutting_start_date)
	handed_over = [getdate(row.fixed_cutting_start_date) for row in ahead if row.fixed_cutting_start_date]
	if handed_over:
		return get_handed_over_start(
			first, [row for row in ahead if row.name in closed], handed_over, calendar
		)
	starts = [getdate(row.fixed_cutting_start_date) for row in chain if row.fixed_cutting_start_date]
	return min(starts) if starts else None


def get_handed_over_start(first, closed_ahead, handed_over, calendar):
	"""Closed rows ahead keep their dates, so the queue goes on after the last of them."""
	ends = [getdate(row.planned_cutting_end_date) for row in closed_ahead if row.planned_cutting_end_date]
	if ends:
		return add_working_days(max(ends), 1, calendar)
	return getdate(first.planned_cutting_start_date) if first.planned_cutting_start_date else min(handed_over)


def get_cutting_rows(cutting_type: str) -> list[dict]:
	"""Every T&A of a cutting type in priority order."""
	return frappe.get_all(
		TIME_AND_ACTION,
		filters={"cutting_type": cutting_type},
		fields=["name", "qty", "status", "against", "against_id", *CUTTING_FIELDS],
		order_by="cutting_priority asc, name asc",
	)


def split_queue(rows) -> tuple[list, list, set[str]]:
	"""(rows ahead of the first open one with a target, the chain from it on, closed names) of the queued rows in priority order.
	Closed T&As (get_closed_names) inside the chain still push the next ones; open ones without a target get no dates."""
	queued = [row for row in rows if flt(row.cutting_priority) > 0]
	closed = get_closed_names(queued)
	first = next(
		(index for index, row in enumerate(queued) if row.name not in closed and flt(row.cutting_target) > 0),
		len(queued),
	)
	return queued[:first], queued[first:], closed


def keep_start_on_first_row(rows, first_name, start):
	"""Only the queue's first row holds `fixed_cutting_start_date`; every other row of the type is cleared."""
	for row in rows:
		row.is_cutting_start = row.name == first_name
		value = start if row.is_cutting_start else None
		if (getdate(row.fixed_cutting_start_date) if row.fixed_cutting_start_date else None) != value:
			frappe.db.set_value(
				TIME_AND_ACTION, row.name, "fixed_cutting_start_date", value, update_modified=False
			)
			row.fixed_cutting_start_date = value


def schedule_cutting_type(cutting_type: str) -> list[dict]:
	"""Recompute and store every T&A of one cutting type; the single owner of the cutting dates.
	The first open queued T&A carries the typed start, the rest chain. Closed T&As keep their stored dates; priority 0 or blank stays out of the queue and gets only a duration."""
	rows = get_cutting_rows(cutting_type)
	ahead, chain, closed = split_queue(rows)
	calendar = get_cutting_calendar(cutting_type)
	start = get_queue_start(chain, ahead, closed, calendar)
	keep_start_on_first_row(rows, chain[0].name if chain else None, start)
	results = dict(
		zip(
			[row.name for row in chain],
			schedule_cutting_rows([to_cutting_row(row) for row in chain], start, calendar),
			strict=True,
		)
	)
	for row in rows:
		if row.name in closed:
			continue
		result = results.get(row.name) or schedule_cutting_rows([to_cutting_row(row)], None, calendar)[0]
		store_snapshot(row, result.duration, result.start_date, result.end_date, result.dispatch_date)
	return rows


def get_queue_starts() -> set[str]:
	"""Names of the T&As whose Start is typed: the first open queued T&A of each cutting type."""
	starts = set()
	for cutting_type in CUTTING_TYPES:
		_ahead, chain, _closed = split_queue(get_cutting_rows(cutting_type))
		starts.update(row.name for row in chain[:1])
	return starts


def store_snapshot(row, *values):
	"""Write changed computed fields without touching `modified`, so an open update editor stays current."""
	snapshot = dict(zip(SNAPSHOT_FIELDS, values, strict=True))
	snapshot["cutting_duration"] = flt(snapshot["cutting_duration"])
	changed = {
		field: value
		for field, value in snapshot.items()
		if value
		!= (getdate(row.get(field)) if row.get(field) and field != "cutting_duration" else row.get(field))
	}
	if changed:
		frappe.db.set_value(TIME_AND_ACTION, row.name, changed, update_modified=False)
	row.update(snapshot)


def reschedule(name: str, previous_type: str | None, current_type: str | None) -> list[dict]:
	"""Reschedule the cutting types a T&A left and joined; a T&A without a type loses its dates."""
	rows = []
	if not current_type:
		row = frappe.db.get_value(TIME_AND_ACTION, name, ["name", "qty", *CUTTING_FIELDS], as_dict=True)
		store_snapshot(row, None, None, None, None)
		rows.append(row)
	for cutting_type in dict.fromkeys(value for value in (previous_type, current_type) if value):
		rows.extend(schedule_cutting_type(cutting_type))
	return rows


def reschedule_changed(doc):
	"""T&A on_update: renumber like the /web save when the priority, type or status changed, and reschedule when a cutting input, the qty or the status changed."""
	before = doc.get_doc_before_save()
	if not any(doc.has_value_changed(field) for field in (*INPUT_FIELDS, "qty", "status")):
		return
	previous_type = before.cutting_type if before else None
	if any(doc.has_value_changed(field) for field in ("cutting_priority", "cutting_type", "status")):
		ranked = doc.has_value_changed("cutting_priority")
		resequence_changed(
			doc.name, previous_type, before.cutting_priority if before else 0, doc.cutting_type, ranked
		)
		doc.cutting_priority = frappe.db.get_value(TIME_AND_ACTION, doc.name, "cutting_priority")
	if previous_type or doc.cutting_type:
		reschedule(doc.name, previous_type, doc.cutting_type)


def get_pending_qty(qty, dispatched) -> float:
	"""Pieces of a T&A not yet dispatched."""
	return max(flt(qty) - flt(dispatched), 0)


def get_closed_names(rows) -> set[str]:
	"""T&As the sheet hides by default: not In Progress, last action done, or fully dispatched."""
	closed = {row.name for row in rows if row.status != OPEN_STATUS}
	names = [row.name for row in rows if row.name not in closed]
	if names:
		closed.update(
			frappe.db.sql_list(
				"""select detail.parent from `tabSD YRP Time and Action Detail` detail
				where detail.parenttype=%(doctype)s and detail.parentfield='details' and detail.parent in %(names)s
					and detail.actual_date is not null
					and detail.idx = (select max(last.idx) from `tabSD YRP Time and Action Detail` last
						where last.parent=detail.parent and last.parenttype=detail.parenttype and last.parentfield='details')""",
				{"doctype": TIME_AND_ACTION, "names": tuple(names)},
			)
		)
	closed.update(get_fully_dispatched(row for row in rows if row.name not in closed))
	return closed


def get_fully_dispatched(rows) -> set[str]:
	lot_rows = [row for row in rows if row.against == LOT]
	dispatched = LotProgress(row.against_id for row in lot_rows).dispatched_pieces
	return {
		row.name
		for row in lot_rows
		if flt(dispatched.get(row.against_id)) > 0
		and not get_pending_qty(row.qty, dispatched.get(row.against_id))
	}


def resequence_priorities(
	cutting_type: str, moved: str | None = None, previous_priority: float = 0, ranked: bool = False
) -> None:
	"""Renumber the open T&As of a cutting type 1..n in priority order; closed ones (get_closed_names) keep their number and are skipped.
	The `moved` T&A lands at the number it was given: before an equal one when it moved up (or joined), after it when it moved down.
	`ranked`: the moved T&A was given a number, so a typed 0 puts it first."""
	rows = frappe.get_all(
		TIME_AND_ACTION,
		filters={"cutting_type": cutting_type},
		or_filters=[["cutting_priority", ">", 0], *([["name", "=", moved]] if ranked and moved else [])],
		fields=["name", "cutting_priority", "status", "against", "against_id", "qty"],
	)
	closed = get_closed_names(rows)

	def position(row):
		tie = 0
		if row.name == moved:
			tie = 1 if 0 < flt(previous_priority) < flt(row.cutting_priority) else -1
		return (flt(row.cutting_priority), tie, row.name)

	open_rows = sorted((row for row in rows if row.name not in closed), key=position)
	for serial, row in enumerate(open_rows, start=1):
		if flt(row.cutting_priority) != serial:
			frappe.db.set_value(TIME_AND_ACTION, row.name, "cutting_priority", serial, update_modified=False)


def resequence_changed(
	name: str, previous_type: str | None, previous_priority: float, current_type: str | None, ranked: bool
):
	"""Renumber the queues a T&A left and joined; in the one it left it moved from `previous_priority`."""
	for cutting_type in dict.fromkeys(value for value in (previous_type, current_type) if value):
		moved_within = cutting_type == previous_type
		resequence_priorities(cutting_type, name, previous_priority if moved_within else 0, ranked)


def save_inputs(name: str, values: dict) -> list[dict]:
	"""Save cutting inputs of one T&A (without touching `modified`) and return the rescheduled rows; a blank number is 0.
	A priority or cutting type change renumbers the affected queues 1..n; a blank priority leaves the queue, a typed 0 goes first."""
	validate_inputs(values)
	previous = frappe.db.get_value(TIME_AND_ACTION, name, ["cutting_type", "cutting_priority"], as_dict=True)
	frappe.db.set_value(
		TIME_AND_ACTION,
		name,
		{field: flt(value) if field in NUMBER_FIELDS else value or None for field, value in values.items()},
		update_modified=False,
	)
	current_type = (values["cutting_type"] if "cutting_type" in values else previous.cutting_type) or None
	if "cutting_priority" in values or current_type != previous.cutting_type:
		ranked = values.get("cutting_priority") not in (None, "")
		resequence_changed(name, previous.cutting_type, previous.cutting_priority, current_type, ranked)
	return reschedule(name, previous.cutting_type, current_type)


def validate_inputs(values: dict):
	unknown = set(values) - set(INPUT_FIELDS)
	if unknown:
		frappe.throw(
			_("Only Cutting Allocation fields can be saved here: {0}").format(", ".join(sorted(unknown)))
		)
	if values.get("cutting_type") and values["cutting_type"] not in CUTTING_TYPES:
		frappe.throw(_("Cutting Type must be Machine or Manual."))
	if flt(values.get("cutting_target")) < 0:
		frappe.throw(_("{0} cannot be negative.").format(_("Cutting Target")))

"""Finishing Allocation date engine: the "Winter Finishing plan" sheet's Start and End WORKDAY.INTL formulas."""

from dataclasses import dataclass
from datetime import date, timedelta

from frappe.utils import getdate

from essdee_yrp.time_and_action.holidays import HolidayCalendar
from essdee_yrp.time_and_action.schedule import get_working_day_diff


@dataclass
class ScheduleRow:
	"""One allocation row: pieces, pieces per day, the dates it had when last saved (kept once Done), and a typed
	Start (`fixed_start`) that the chain never moves."""

	planned_qty: float
	target: float
	is_done: bool = False
	start_date: date | None = None
	end_date: date | None = None
	fixed_start: date | None = None


@dataclass(frozen=True)
class ScheduledRow:
	duration: float
	start_date: date | None
	end_date: date | None


def add_working_days(day: date, days: float, calendar: HolidayCalendar) -> date:
	"""Excel WORKDAY.INTL(day, days, 11, HOL): `days` truncated toward zero, then stepped over working days.
	Zero returns `day` even when it is a holiday; negative steps backwards."""
	remaining = int(days)
	step = timedelta(days=1 if remaining > 0 else -1)
	while remaining:
		day += step
		calendar.ensure_covers(day)
		if day not in calendar:
			remaining -= 1 if remaining > 0 else -1
	return day


def get_next_start(previous_end: date, previous_duration: float, calendar: HolidayCalendar) -> date:
	"""The sheet's chaining: same day after a row of under a day, else the next working day."""
	return previous_end if previous_duration < 1 else add_working_days(previous_end, 1, calendar)


def get_row_start(row, previous_end, previous_duration, first_start, calendar) -> date | None:
	"""A typed Start as it is, else chained from the row above, else the unit's first start date."""
	if row.fixed_start:
		return getdate(row.fixed_start)
	if previous_end:
		return get_next_start(previous_end, previous_duration, calendar)
	return first_start


def schedule_rows(rows: list[ScheduleRow], start_date, calendar: HolidayCalendar) -> list[ScheduledRow]:
	"""The sheet's formulas row by row: Duration = qty / target, End = WORKDAY.INTL(start, duration).
	The first open row starts on `start_date`. A later row starts on the
	previous row's end date when that row took under a day, else on WORKDAY.INTL(previous end, 1).
	Done rows keep their dates and, when they end on or after `start_date`, chain too. A row with a typed Start
	(`fixed_start`), Done or open, keeps it, ends `duration` later, and the rows below chain from it.
	Without `start_date` every open row above the first typed Start stays undated."""
	first_start = getdate(start_date) if start_date else None
	previous_end, previous_duration = None, 0.0
	results = []
	for row in rows:
		if not row.target or row.target <= 0:
			raise ValueError("Target must be greater than zero")
		duration = (row.planned_qty or 0) / row.target
		if row.is_done and row.start_date and not row.fixed_start:
			results.append(ScheduledRow(duration, row.start_date, row.end_date))
			if first_start and row.end_date and getdate(row.end_date) >= first_start:
				previous_end, previous_duration = getdate(row.end_date), duration
			continue
		start = get_row_start(row, previous_end, previous_duration, first_start, calendar)
		if not start:
			results.append(ScheduledRow(duration, None, None))
			continue
		end = add_working_days(start, duration, calendar)
		results.append(ScheduledRow(duration, start, end))
		previous_end, previous_duration = end, duration
	return results


def get_slip(revised_dispatch_date, frozen_dispatch_date, calendar: HolidayCalendar) -> int | None:
	"""Working days the revised dispatch date moved past the frozen one; negative when earlier."""
	if not revised_dispatch_date or not frozen_dispatch_date:
		return None
	return get_working_day_diff(revised_dispatch_date, frozen_dispatch_date, calendar)

from datetime import timedelta
from unittest import TestCase

import frappe
from frappe.utils import getdate

from essdee_yrp.finishing_allocation.schedule import ScheduleRow, add_working_days, get_slip, schedule_rows
from essdee_yrp.time_and_action.holidays import HolidayCalendar


def calendar(*holidays):
	"""Sundays of 2026-27 plus `holidays`, like a Holiday List with Sunday weekly offs."""
	day, end = getdate("2026-01-01"), getdate("2027-12-31")
	sundays = set()
	while day <= end:
		if day.weekday() == 6:
			sundays.add(day)
		day += timedelta(days=1)
	return HolidayCalendar(
		frozenset(sundays | {getdate(value) for value in holidays}), getdate("2026-01-01"), end
	)


def dates(results):
	return [(str(row.start_date), str(row.end_date)) for row in results]


class TestAddWorkingDays(TestCase):
	"""Excel WORKDAY.INTL(start, days, 11, HOL)."""

	def workday(self, start, days, *holidays):
		return str(add_working_days(getdate(start), days, calendar(*holidays)))

	def test_fractional_days_are_truncated(self):
		self.assertEqual(self.workday("2026-11-28", 0.1), "2026-11-28")
		self.assertEqual(self.workday("2026-11-28", 0.99), "2026-11-28")
		self.assertEqual(self.workday("2026-11-28", 1.72), "2026-11-30")
		self.assertEqual(self.workday("2026-09-08", 3), "2026-09-11")

	def test_zero_days_keeps_a_sunday_or_holiday_start(self):
		self.assertEqual(self.workday("2026-11-29", 0), "2026-11-29")
		self.assertEqual(self.workday("2026-12-02", 0.5, "2026-12-02"), "2026-12-02")

	def test_start_on_a_sunday_or_holiday_counts_from_the_next_working_day(self):
		self.assertEqual(self.workday("2026-11-29", 1), "2026-11-30")
		self.assertEqual(self.workday("2026-12-02", 1, "2026-12-02", "2026-12-03"), "2026-12-04")

	def test_holidays_and_sundays_are_skipped(self):
		self.assertEqual(
			self.workday("2026-11-06", 1, *[f"2026-11-{day:02d}" for day in range(7, 16)]), "2026-11-16"
		)

	def test_negative_days_step_back_and_truncate_toward_zero(self):
		self.assertEqual(self.workday("2026-11-30", -1), "2026-11-28")
		self.assertEqual(self.workday("2026-11-30", -1.7), "2026-11-28")
		self.assertEqual(self.workday("2026-11-30", -0.5), "2026-11-30")
		self.assertEqual(self.workday("2026-12-04", -2, "2026-12-03"), "2026-12-01")

	def test_running_past_the_holiday_list_fails_loudly(self):
		with self.assertRaises(frappe.ValidationError):
			add_working_days(getdate("2027-12-30"), 5, calendar())


class TestScheduleRows(TestCase):
	def test_row_under_a_day_lets_the_next_start_the_same_day(self):
		# Sheet rows 158-162: F0826-22/2 W D/N 2 (0.08 days) ends 28-11, so F0826-28 M R/N 2 and C0926-67 start 28-11;
		# C0926-67 takes 1.72 days, so F0926-51/3 starts the next working day after its end.
		rows = [
			ScheduleRow(3194, 12000),
			ScheduleRow(1000, 12000),
			ScheduleRow(210, 12000),
			ScheduleRow(10325, 6000),
			ScheduleRow(6180, 12000),
		]
		results = schedule_rows(rows, getdate("2026-11-28"), calendar())
		self.assertEqual(
			dates(results),
			[
				("2026-11-28", "2026-11-28"),
				("2026-11-28", "2026-11-28"),
				("2026-11-28", "2026-11-28"),
				("2026-11-28", "2026-11-30"),
				("2026-12-01", "2026-12-01"),
			],
		)
		self.assertAlmostEqual(results[3].duration, 10325 / 6000)

	def test_row_of_a_day_or_more_moves_the_next_to_the_next_working_day(self):
		rows = [ScheduleRow(30000, 10000), ScheduleRow(400, 5000), ScheduleRow(400, 5000)]
		results = schedule_rows(rows, getdate("2026-09-08"), calendar())
		self.assertEqual(
			dates(results),
			[
				("2026-09-08", "2026-09-11"),
				("2026-09-12", "2026-09-12"),
				("2026-09-12", "2026-09-12"),
			],
		)

	def test_exactly_one_day_is_not_under_a_day(self):
		results = schedule_rows(
			[ScheduleRow(12000, 12000), ScheduleRow(100, 12000)], getdate("2026-12-01"), calendar()
		)
		self.assertEqual(
			dates(results),
			[("2026-12-01", "2026-12-02"), ("2026-12-03", "2026-12-03")],
		)

	def test_done_row_of_a_day_or_more_moves_the_next_row_on(self):
		done = ScheduleRow(24000, 12000, True, getdate("2026-12-01"), getdate("2026-12-03"))
		results = schedule_rows([done, ScheduleRow(100, 12000)], getdate("2026-12-01"), calendar())
		self.assertEqual(dates(results)[1], ("2026-12-04", "2026-12-04"))

	def test_sundays_and_holidays_are_skipped(self):
		holidays = calendar(*[f"2026-11-{day:02d}" for day in range(7, 16)])
		results = schedule_rows(
			[ScheduleRow(1650, 12000), ScheduleRow(24000, 12000)], getdate("2026-11-06"), holidays
		)
		self.assertEqual(
			dates(results),
			[("2026-11-06", "2026-11-06"), ("2026-11-06", "2026-11-17")],
		)

	def test_first_start_on_a_sunday_stays_like_workday_intl(self):
		results = schedule_rows(
			[ScheduleRow(100, 1000), ScheduleRow(1500, 1000)], getdate("2026-11-29"), calendar()
		)
		self.assertEqual(
			dates(results),
			[("2026-11-29", "2026-11-29"), ("2026-11-29", "2026-11-30")],
		)

	def test_zero_quantity_row_ends_where_it_starts(self):
		results = schedule_rows(
			[ScheduleRow(0, 1000), ScheduleRow(2000, 1000)], getdate("2026-12-01"), calendar()
		)
		self.assertEqual(
			dates(results),
			[("2026-12-01", "2026-12-01"), ("2026-12-01", "2026-12-03")],
		)

	def test_typed_start_on_a_done_row_moves_it_and_the_rows_below_chain_from_it(self):
		done = ScheduleRow(
			2000, 1000, True, getdate("2026-10-01"), getdate("2026-10-03"), getdate("2026-12-10")
		)
		results = schedule_rows(
			[ScheduleRow(1000, 1000), done, ScheduleRow(500, 1000)], getdate("2026-12-01"), calendar()
		)
		self.assertEqual(
			dates(results),
			[("2026-12-01", "2026-12-02"), ("2026-12-10", "2026-12-12"), ("2026-12-14", "2026-12-14")],
		)

	def test_done_rows_before_the_first_start_keep_their_dates_and_do_not_chain(self):
		done = ScheduleRow(
			9000,
			1000,
			is_done=True,
			start_date=getdate("2026-10-01"),
			end_date=getdate("2026-10-09"),
		)
		results = schedule_rows(
			[done, ScheduleRow(500, 1000), ScheduleRow(1500, 1000)], getdate("2026-12-01"), calendar()
		)
		self.assertEqual(
			dates(results),
			[
				("2026-10-01", "2026-10-09"),
				("2026-12-01", "2026-12-01"),
				("2026-12-01", "2026-12-02"),
			],
		)

	def test_done_row_inside_the_plan_chains_from_its_end_like_the_sheet(self):
		# Sheet rows 148-155: Dispatched rows after F0826-33 end 22-11 to 25-11, so F0826-19 starts 25-11.
		done = [
			ScheduleRow(2200, 12000, True, getdate("2026-11-22"), getdate("2026-11-22")),
			ScheduleRow(2191, 12000, True, getdate("2026-11-23"), getdate("2026-11-23")),
			ScheduleRow(3455, 12000, True, getdate("2026-11-24"), getdate("2026-11-24")),
			ScheduleRow(1000, 12000, True, getdate("2026-11-25"), getdate("2026-11-25")),
		]
		rows = [ScheduleRow(25500, 12000), *done, ScheduleRow(1951, 12000)]
		results = schedule_rows(rows, getdate("2026-11-19"), calendar())
		self.assertEqual(dates(results)[0], ("2026-11-19", "2026-11-21"))
		self.assertEqual(dates(results)[-1], ("2026-11-25", "2026-11-25"))

	def test_reorder_recomputes_every_row(self):
		big, small = ScheduleRow(24000, 12000), ScheduleRow(1200, 12000)
		first = schedule_rows([big, small], getdate("2026-12-01"), calendar())
		swapped = schedule_rows([small, big], getdate("2026-12-01"), calendar())
		self.assertEqual(
			dates(first),
			[("2026-12-01", "2026-12-03"), ("2026-12-04", "2026-12-04")],
		)
		self.assertEqual(
			dates(swapped),
			[("2026-12-01", "2026-12-01"), ("2026-12-01", "2026-12-03")],
		)

	def test_target_must_be_positive(self):
		with self.assertRaises(ValueError):
			schedule_rows([ScheduleRow(100, 0)], getdate("2026-12-01"), calendar())

	def test_slip_is_working_days_between_frozen_and_revised(self):
		self.assertEqual(get_slip("2026-12-08", "2026-12-04", calendar()), 3)
		self.assertEqual(get_slip("2026-12-04", "2026-12-04", calendar()), 0)
		self.assertIsNone(get_slip("2026-12-04", None, calendar()))

	def test_without_a_first_start_open_rows_stay_blank_and_done_rows_keep_their_dates(self):
		done = ScheduleRow(1000, 1000, True, getdate("2026-10-01"), getdate("2026-10-01"))
		results = schedule_rows([done, ScheduleRow(2000, 1000), ScheduleRow(500, 1000)], None, calendar())
		self.assertEqual(
			dates(results),
			[("2026-10-01", "2026-10-01"), ("None", "None"), ("None", "None")],
		)
		self.assertEqual([row.duration for row in results], [1, 2, 0.5])

	def test_typed_start_stays_when_rows_above_change_and_rows_below_chain_from_it(self):
		typed = ScheduleRow(1200, 12000, fixed_start=getdate("2026-12-10"))
		for first in (ScheduleRow(24000, 12000), ScheduleRow(60000, 12000)):
			results = schedule_rows(
				[first, typed, ScheduleRow(6000, 6000)], getdate("2026-12-01"), calendar()
			)
			self.assertEqual(dates(results)[1:], [("2026-12-10", "2026-12-10"), ("2026-12-10", "2026-12-11")])

	def test_a_change_moves_only_the_auto_rows_down_to_the_next_typed_start(self):
		def schedule(first_target):
			rows = [
				ScheduleRow(24000, first_target),
				ScheduleRow(12000, 12000),
				ScheduleRow(12000, 12000, fixed_start=getdate("2026-12-21")),
				ScheduleRow(12000, 12000),
			]
			return dates(schedule_rows(rows, getdate("2026-12-01"), calendar()))

		before, after = schedule(12000), schedule(6000)
		self.assertEqual(before[1], ("2026-12-04", "2026-12-05"))
		self.assertEqual(after[1], ("2026-12-07", "2026-12-08"))
		self.assertEqual(before[2:], after[2:])
		self.assertEqual(after[2:], [("2026-12-21", "2026-12-22"), ("2026-12-23", "2026-12-24")])

	def test_typed_start_dates_its_rows_without_a_first_start(self):
		rows = [
			ScheduleRow(1000, 1000),
			ScheduleRow(1000, 1000, fixed_start=getdate("2026-12-10")),
			ScheduleRow(500, 1000),
		]
		self.assertEqual(
			dates(schedule_rows(rows, None, calendar())),
			[("None", "None"), ("2026-12-10", "2026-12-11"), ("2026-12-12", "2026-12-12")],
		)

import json
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from essdee_yrp.secondary_uom import ledger


def _dc_row(kg, rolls):
	return frappe._dict(
		delivered_quantity=kg,
		conversion_factor=1,
		secondary_quantities=json.dumps([{"uom": "Roll", "qty": rolls}]),
	)


def _movements(voucher_type, qty, dc_rows=(), balance=330, rolls=4):
	sle = frappe._dict(voucher_type=voucher_type, qty=-qty, qty_after_transaction=balance - qty)
	last = frappe._dict(qty_after_transaction=rolls)
	with (
		patch.object(ledger, "get_bucket_filters", return_value={}),
		patch.object(ledger, "get_last_entry", return_value=last),
		patch.object(ledger, "get_work_order_delivered_rows", return_value=list(dc_rows)),
	):
		return [(movement.uom, movement.qty) for movement in ledger.get_outgoing_movements(sle, ["Roll"])]


class TestCloseWritesOffTheWorkOrdersOwnRolls(UnitTestCase):
	def test_close_uses_the_rolls_its_delivery_challans_sent(self):
		self.assertEqual(_movements("YRP Work Order", 27, [_dc_row(30, 1)]), [("Roll", -1)])

	def test_close_sums_every_delivery_challan_of_the_work_order(self):
		rows = [_dc_row(30, 1), _dc_row(30, 2)]
		self.assertEqual(_movements("YRP Work Order", 20, rows), [("Roll", -1)])

	def test_close_that_empties_the_stock_takes_every_roll(self):
		self.assertEqual(
			_movements("YRP Work Order", 70, [_dc_row(100, 10)], balance=70, rolls=9), [("Roll", -9)]
		)

	def test_close_never_takes_more_rolls_than_in_stock(self):
		self.assertEqual(_movements("YRP Work Order", 27, [_dc_row(27, 9)], rolls=4), [("Roll", -4)])

	def test_a_leftover_under_one_roll_still_writes_off_one(self):
		self.assertEqual(_movements("YRP Work Order", 3, [_dc_row(100, 10)]), [("Roll", -1)])

	def test_never_more_than_a_fractional_balance(self):
		self.assertEqual(_movements("YRP Work Order", 3, [_dc_row(100, 10)], rolls=0.4), [("Roll", -0.4)])

	def test_without_delivered_rolls_close_rounds_the_location_share(self):
		self.assertEqual(_movements("YRP Work Order", 27), [("Roll", -1)])
		self.assertEqual(_movements("YRP Work Order", 41.25), [("Roll", -1)])
		self.assertEqual(_movements("YRP Work Order", 330), [("Roll", -4)])

	def test_other_issues_keep_the_exact_location_share(self):
		self.assertAlmostEqual(_movements("YRP Stock Entry", 27, [_dc_row(30, 1)])[0][1], -27 / 330 * 4)


def _close_sle(qty, detail="DEL-1"):
	return frappe._dict(voucher_type="YRP Work Order", voucher_no="WO-1", voucher_detail_no=detail, qty=-qty)


def _stored(qty, rolls):
	return json.dumps({"DEL-1": {"qty": qty, "quantities": [{"uom": "Roll", "qty": rolls}]}})


class TestCloseUsesTheEnteredRolls(UnitTestCase):
	def entered(self, sle, stored):
		with patch.object(ledger.frappe.db, "get_value", return_value=stored):
			movements = ledger.get_entered_close_movements(sle)
		return movements if movements is None else [(m.uom, m.qty) for m in movements]

	def test_entered_rolls_are_written_off(self):
		self.assertEqual(self.entered(_close_sle(27), _stored(27, 2)), [("Roll", -2)])

	def test_zero_entered_writes_off_nothing_instead_of_estimating(self):
		self.assertEqual(self.entered(_close_sle(27), _stored(27, 0)), [])

	def test_entry_for_another_qty_or_deliverable_falls_back_to_the_estimate(self):
		self.assertIsNone(self.entered(_close_sle(20), _stored(27, 2)))
		self.assertIsNone(self.entered(_close_sle(27, "DEL-2"), _stored(27, 2)))
		self.assertIsNone(self.entered(_close_sle(27), None))

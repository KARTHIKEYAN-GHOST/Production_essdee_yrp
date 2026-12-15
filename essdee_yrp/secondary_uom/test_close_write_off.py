import json
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from essdee_yrp.secondary_uom import ledger


def _movements(voucher_type, qty, balance=330, rolls=4, work_order_rolls=1):
	sle = frappe._dict(voucher_type=voucher_type, qty=-qty, qty_after_transaction=balance - qty)
	last = frappe._dict(qty_after_transaction=rolls)
	with (
		patch.object(ledger, "get_bucket_filters", return_value={}),
		patch.object(ledger, "get_last_entry", return_value=last),
		patch.object(ledger, "get_work_order_vouchers", return_value=["WO-1"]),
		patch.object(ledger, "get_work_order_secondary", return_value=work_order_rolls),
	):
		return [(movement.uom, movement.qty) for movement in ledger.get_outgoing_movements(sle, ["Roll"])]


class TestCloseTakesTheWorkOrdersOwnRolls(UnitTestCase):
	"""Like the kg: what the Work Order sent, less what its GRNs used and returned."""

	def test_close_takes_the_rolls_the_work_order_still_has_there(self):
		self.assertEqual(_movements("YRP Work Order", 27, work_order_rolls=2), [("Roll", -2)])

	def test_other_work_orders_rolls_at_the_supplier_are_not_touched(self):
		self.assertEqual(_movements("YRP Work Order", 27, rolls=10, work_order_rolls=1), [("Roll", -1)])

	def test_a_work_order_with_no_rolls_of_its_own_takes_none(self):
		self.assertEqual(_movements("YRP Work Order", 27, work_order_rolls=0), [])

	def test_whole_rolls_only_at_least_one(self):
		self.assertEqual(_movements("YRP Work Order", 27, work_order_rolls=0.3), [("Roll", -1)])
		self.assertEqual(_movements("YRP Work Order", 27, work_order_rolls=1.6), [("Roll", -2)])

	def test_never_more_than_the_supplier_holds(self):
		self.assertEqual(_movements("YRP Work Order", 27, rolls=2, work_order_rolls=3), [("Roll", -2)])
		self.assertEqual(_movements("YRP Work Order", 27, rolls=0.4, work_order_rolls=1), [("Roll", -0.4)])

	def test_close_that_empties_the_stock_takes_every_roll(self):
		self.assertEqual(
			_movements("YRP Work Order", 70, balance=70, rolls=9, work_order_rolls=2), [("Roll", -9)]
		)

	def test_other_issues_keep_the_exact_location_share(self):
		self.assertAlmostEqual(_movements("YRP Stock Entry", 27)[0][1], -27 / 330 * 4)


def _grn_movements(used, own_kg, own_rolls, supplier_kg=100, supplier_rolls=6, work_order="WO-A"):
	sle = frappe._dict(
		voucher_type="YRP Goods Received Note", qty=-used, qty_after_transaction=supplier_kg - used
	)
	last = frappe._dict(qty_after_transaction=supplier_rolls)
	with (
		patch.object(ledger, "get_bucket_filters", return_value={}),
		patch.object(ledger, "get_last_entry", return_value=last),
		patch.object(ledger, "get_grn_work_order", return_value=work_order),
		patch.object(ledger, "get_work_order_vouchers", return_value=["DC-A"]),
		patch.object(
			ledger, "get_work_order_entries_before", return_value=[frappe._dict(name="SLE-A", qty=own_kg)]
		),
		patch.object(ledger, "get_entries_secondary", return_value=own_rolls),
	):
		return [(movement.uom, movement.qty) for movement in ledger.get_outgoing_movements(sle, ["Roll"])]


class TestGRNUsesTheWorkOrdersOwnRolls(UnitTestCase):
	"""WO-A sent 10 kg in 1 Roll; WO-B's 90 kg in 5 Rolls sit at the same supplier."""

	def test_using_all_its_own_kg_uses_all_its_own_rolls(self):
		self.assertEqual(_grn_movements(10, own_kg=10, own_rolls=1), [("Roll", -1)])

	def test_using_half_its_own_kg_uses_half_its_own_rolls(self):
		self.assertEqual(_grn_movements(5, own_kg=10, own_rolls=1), [("Roll", -0.5)])

	def test_a_work_order_that_sent_no_rolls_uses_none(self):
		self.assertEqual(_grn_movements(10, own_kg=10, own_rolls=0), [])

	def test_never_more_than_its_own_rolls(self):
		self.assertEqual(_grn_movements(15, own_kg=10, own_rolls=1), [("Roll", -1)])

	def test_never_more_than_the_supplier_holds(self):
		self.assertEqual(_grn_movements(10, own_kg=10, own_rolls=3, supplier_rolls=2), [("Roll", -2)])

	def test_a_grn_that_empties_the_stock_takes_every_roll(self):
		self.assertEqual(_grn_movements(100, own_kg=10, own_rolls=1), [("Roll", -6)])

	def test_without_its_own_stock_there_it_takes_the_location_share(self):
		self.assertAlmostEqual(_grn_movements(10, own_kg=0, own_rolls=0)[0][1], -0.6)
		self.assertAlmostEqual(_grn_movements(10, own_kg=10, own_rolls=1, work_order=None)[0][1], -0.6)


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

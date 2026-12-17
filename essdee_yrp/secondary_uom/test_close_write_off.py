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


class TestItemsWithoutRollsAreSkipped(UnitTestCase):
	def test_an_item_with_no_managed_unit_runs_no_further_query(self):
		sle = frappe._dict(name="SLE-1", item="Thread", voucher_type="YRP Work Order", qty=-5)
		with (
			patch.object(ledger.frappe.db, "get_value", return_value=sle),
			patch.object(ledger, "get_variant_secondary_uoms", return_value=frappe._dict(mandatory=[])),
			patch.object(ledger, "is_negative_allowed") as negative,
			patch.object(ledger, "get_voucher_row") as row,
			patch.object(ledger, "is_close_write_off") as close,
		):
			self.assertEqual(ledger.make_secondary_entries("SLE-1"), [])
		negative.assert_not_called()
		row.assert_not_called()
		close.assert_not_called()

	def test_post_voucher_skips_unmanaged_items_before_paired_and_make(self):
		sles = [
			frappe._dict(name="SLE-OUT", item="Thread", qty=-5, creation="2026-12-17 10:00:00", paired_stock_ledger_entry="SLE-IN"),
			frappe._dict(name="SLE-IN", item="Thread", qty=5, creation="2026-12-17 10:00:00", paired_stock_ledger_entry="SLE-OUT"),
		]
		queries = []

		def get_all(doctype, **kwargs):
			queries.append((doctype, kwargs))
			if doctype == "YRP Stock Ledger Entry":
				return sles
			return []

		with (
			patch.object(ledger.frappe, "get_all", side_effect=get_all),
			patch.object(ledger, "get_variant_secondary_uoms", return_value=frappe._dict(mandatory=[])),
			patch.object(ledger, "make_secondary_entries") as make_entries,
		):
			ledger.post_voucher_secondary_entries("YRP Stock Entry", "STE-1")

		sle_queries = [kwargs for doctype, kwargs in queries if doctype == "YRP Stock Ledger Entry"]
		self.assertEqual(len(sle_queries), 1)
		self.assertIn("item", sle_queries[0]["fields"])
		secondary_queries = [kwargs for doctype, kwargs in queries if doctype == ledger.DOCTYPE]
		self.assertEqual(secondary_queries, [])
		make_entries.assert_not_called()

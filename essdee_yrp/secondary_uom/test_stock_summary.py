from unittest.mock import patch

import frappe
from frappe.model.document import Document
from frappe.tests import UnitTestCase

from essdee_yrp.essdee_yrp.doctype.sd_yrp_stock_summary import sd_yrp_stock_summary as summary

BALANCES = {"Roll": 3, "Bag": 0}
ROW = {"item": "Fabric-White", "item_name": "Fabric", "warehouse": "Store", "lot": "LOT-1"}


def _balance(bucket, at):
	return BALANCES[bucket.secondary_uom]


@patch.object(summary, "get_secondary_balance", side_effect=_balance)
@patch.object(summary, "get_variant_secondary_uoms", return_value=frappe._dict(mandatory=["Roll", "Bag"]))
class TestStockSummarySecondaryStock(UnitTestCase):
	def drafted_rows(self, entries):
		with patch.object(Document, "insert", autospec=True) as insert:
			summary.reconcile_secondary_stock("Store", entries)
		doc = insert.call_args.args[0]
		self.assertEqual(doc.warehouse, "Store")
		return [(row.item, row.secondary_uom, row.lot, row.qty) for row in doc.items]

	def test_lists_only_manage_stock_uoms_still_in_stock(self, _uoms, _balance):
		entries = summary.get_secondary_stock_rows([ROW], "Store")
		self.assertEqual(
			[(entry["item"], entry["secondary_uom"], entry["current_qty"]) for entry in entries],
			[("Fabric-White", "Roll", 3)],
		)
		self.assertEqual(entries[0]["lot"], "LOT-1")

	def test_reconcile_counts_each_entry_at_zero(self, _uoms, _balance):
		entry = {"item": "Fabric-White", "secondary_uom": "Roll", "lot": "LOT-1"}
		self.assertEqual(self.drafted_rows([entry]), [("Fabric-White", "Roll", "LOT-1", 0)])

	def test_reduce_counts_the_balance_less_the_reduction(self, _uoms, _balance):
		entry = {"item": "Fabric-White", "secondary_uom": "Roll", "lot": "LOT-1", "reduce_qty": 1}
		self.assertEqual(self.drafted_rows([entry]), [("Fabric-White", "Roll", "LOT-1", 2)])

	def test_reducing_more_than_in_stock_is_refused(self, _uoms, _balance):
		entry = {"item": "Fabric-White", "secondary_uom": "Roll", "reduce_qty": 4}
		with self.assertRaises(frappe.ValidationError):
			summary.reconcile_secondary_stock("Store", [entry])


@patch.object(summary, "get_secondary_balance", side_effect=_balance)
@patch.object(summary, "get_variant_secondary_uoms", return_value=frappe._dict(uoms=["Roll", "Bag"]))
class TestStockSummaryLotTransferCarriesSecondaryQty(UnitTestCase):
	def test_the_rows_rolls_move_with_it(self, _uoms, balance):
		self.assertEqual(
			summary.get_row_secondary_quantities(ROW),
			[{"uom": "Roll", "qty": 3}, {"uom": "Bag", "qty": 0}],
		)
		bucket = balance.call_args_list[0].args[0]
		self.assertEqual((bucket.lot, bucket.warehouse, bucket.item), ("LOT-1", "Store", "Fabric-White"))

	def test_a_negative_balance_moves_nothing(self, _uoms, _balance):
		with patch.dict(BALANCES, {"Roll": -2}):
			self.assertEqual(summary.get_row_secondary_quantities(ROW)[0], {"uom": "Roll", "qty": 0})

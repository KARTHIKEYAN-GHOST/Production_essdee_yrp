import json
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from essdee_yrp.secondary_uom import close
from essdee_yrp.secondary_uom.rule import SecondaryUOMs, validate_mandatory_quantities


def _rows():
	return [
		{
			"deliverable": "DEL-1",
			"item_variant": "Fabric-White",
			"qty": 27.0,
			"uom": "Kg",
			"quantities": [{"uom": "Roll", "work_order_qty": 4.0, "qty": 1.0}],
		}
	]


@patch.object(close, "get_close_secondary_rows", side_effect=lambda name: _rows())
@patch.object(close.frappe.db, "set_value")
class TestCloseSecondaryEntry(UnitTestCase):
	def test_entered_rolls_are_kept_with_the_qty_they_were_entered_for(self, set_value, _rows_):
		doc = frappe._dict(name="WO-1")
		doc.set = doc.__setitem__
		close.set_close_secondary_quantities(doc, {"DEL-1": [{"uom": "Roll", "qty": 3}]})
		stored = json.loads(set_value.call_args.args[3])
		self.assertEqual(stored, {"DEL-1": {"qty": 27.0, "quantities": [{"uom": "Roll", "qty": 3.0}]}})

	def test_more_than_the_supplier_holds_is_refused(self, set_value, _rows_):
		doc = frappe._dict(name="WO-1")
		with self.assertRaisesRegex(frappe.ValidationError, "has only 4.0 Roll"):
			close.set_close_secondary_quantities(doc, {"DEL-1": [{"uom": "Roll", "qty": 5}]})
		set_value.assert_not_called()

	def test_an_earlier_entry_prefills_only_for_the_same_qty(self, _set_value, _rows_):
		row = _rows()[0]
		close.apply_entered_quantities(row, {"qty": 27, "quantities": [{"uom": "Roll", "qty": 3}]})
		self.assertEqual(row["quantities"][0]["qty"], 3)
		row = _rows()[0]
		close.apply_entered_quantities(row, {"qty": 20, "quantities": [{"uom": "Roll", "qty": 3}]})
		self.assertEqual(row["quantities"][0]["qty"], 1.0)


class TestReopenRestoresWhatTheCloseTook(UnitTestCase):
	def test_reopen_row_may_carry_no_secondary_qty(self):
		rule = SecondaryUOMs([{"uom": "Roll", "is_mandatory": 1}])
		row = frappe.new_doc("YRP Stock Entry Detail")
		row.update({"idx": 1, "qty": 27, "against": "YRP Stock Ledger Entry"})
		validate_mandatory_quantities(row, [], rule)
		row.against = None
		with self.assertRaisesRegex(frappe.ValidationError, "enter Secondary Qty in Roll"):
			validate_mandatory_quantities(row, [], rule)


class TestCloseRowIsLimitedToTheWorkOrder(UnitTestCase):
	def row(self, work_order_rolls, supplier_rolls, estimate):
		plan = {
			"deliverable": frappe._dict(name="DEL-1", item_variant="Fabric-White"),
			"stock_quantity": 27.0,
			"stock_uom": "Kg",
			"dimensions": {},
			"balance_after": 3.0,
		}
		with (
			patch.object(close, "get_variant_secondary_uoms", return_value=frappe._dict(mandatory=["Roll"])),
			patch.object(
				close, "get_outgoing_movements", return_value=[frappe._dict(uom="Roll", qty=-estimate)]
			),
			patch.object(close, "get_work_order_secondary", return_value=work_order_rolls),
			patch.object(close, "get_secondary_balance", return_value=supplier_rolls),
		):
			return close.get_close_secondary_row(frappe._dict(name="WO-1"), "Supplier", plan, None, [])[
				"quantities"
			]

	def test_the_limit_is_this_work_orders_rolls_not_the_suppliers(self):
		self.assertEqual(self.row(1, 6, 3), [{"uom": "Roll", "work_order_qty": 1, "qty": 1}])

	def test_a_uom_the_work_order_has_none_of_is_left_out(self):
		self.assertEqual(self.row(0, 6, 0), [])

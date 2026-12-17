import json

import frappe
from frappe.tests.utils import FrappeTestCase

from essdee_yrp.fabric_store.documents import delivery_challan, goods_received_note

ENTRIES = [{"uom": "Kg", "qty": 2}, {"uom": "Box", "qty": 1}]


class TestWebSecondaryQuantities(FrappeTestCase):
	def test_delivery_challan_keeps_each_uom_qty(self):
		browser = {"qty": 5, "secondary_qty": 2, "secondary_quantities": json.dumps(ENTRIES)}
		row = delivery_challan._apply_browser_quantities({}, browser, "qty")
		self.assertEqual(json.loads(row["secondary_quantities"]), ENTRIES)

	def test_goods_received_note_keeps_each_uom_qty(self):
		browser = {"quantity": 5, "secondary_qty": 2, "secondary_quantities": ENTRIES}
		row = goods_received_note._copy_operator_values({"item_variant": "X"}, browser)
		self.assertEqual(json.loads(row["secondary_quantities"]), ENTRIES)

	def test_delivery_challan_merged_cells_add_each_uom(self):
		row = delivery_challan._apply_browser_quantities(
			{}, {"qty": 5, "secondary_quantities": json.dumps(ENTRIES)}, "qty"
		)
		browser = {"qty": 3, "secondary_quantities": [{"uom": "Kg", "qty": 1}, {"uom": "Box", "qty": 4}]}
		delivery_challan._add_browser_quantities(row, browser, "qty")
		self.assertEqual(row["qty"], 8)
		self.assertEqual(
			json.loads(row["secondary_quantities"]), [{"uom": "Kg", "qty": 3}, {"uom": "Box", "qty": 5}]
		)

	def test_negative_or_unnamed_entries_are_rejected(self):
		for entries in ([{"uom": "Kg", "qty": -1}], [{"qty": 1}], {"uom": "Kg"}):
			browser = {"qty": 5, "secondary_quantities": entries}
			self.assertRaises(
				frappe.ValidationError, delivery_challan._apply_browser_quantities, {}, browser, "qty"
			)

	def test_end_transit_uses_essdee_make_stock_in_entry_with_secondary_quantities(self):
		from unittest.mock import patch

		from essdee_yrp.fabric_store import web_workspace

		mapped = frappe._dict(name="STE-IN")
		with patch("essdee_yrp.secondary_uom.editor.make_stock_in_entry", return_value=mapped) as wrapper:
			result = web_workspace._mapped_transit_receipt("STE-OUT")

		wrapper.assert_called_once_with("STE-OUT")
		self.assertIs(result, mapped)


class TestLotTransferSecondaryQuantity(FrappeTestCase):
	def test_lot_transfer_row_records_each_manage_stock_uom(self):
		from essdee_yrp.secondary_uom.rule import apply_secondary_quantities, get_variant_secondary_uoms
		from essdee_yrp.secondary_uom.test_rule import _ensure_uom, _item

		for uom in ("Roll", "Bag"):
			_ensure_uom(uom)
		item = _item([{"uom": "Roll", "is_mandatory": 1}, {"uom": "Bag", "is_mandatory": 1}])
		item.insert(ignore_permissions=True)
		row = frappe.new_doc("SD YRP Lot Transfer Item")
		row.update({"item": item.name, "qty": 5, "idx": 1, "secondary_uom": "Bag", "secondary_qty": 3})
		rule = get_variant_secondary_uoms(row.item)
		apply_secondary_quantities(row, rule)
		self.assertEqual(
			json.loads(row.secondary_quantities), [{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 3}]
		)

		row.docstatus, row.secondary_qty = 1, 0
		self.assertRaises(frappe.ValidationError, apply_secondary_quantities, row, rule)

		row.secondary_quantities = json.dumps([{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 1}])
		row.secondary_uom, row.secondary_qty = "Roll", 2
		apply_secondary_quantities(row, rule)
		self.assertEqual(
			json.loads(row.secondary_quantities), [{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 1}]
		)

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from essdee_yrp.secondary_uom import returns
from essdee_yrp.secondary_uom.rule import SecondaryUOMs

KG_MANAGED = SecondaryUOMs([{"uom": "Kg", "is_mandatory": 1}])
ROLL_DEFAULT = SecondaryUOMs([{"uom": "Roll", "is_default": 1}])
RULES = {"Fabric-Red": KG_MANAGED, "Tape-White": ROLL_DEFAULT, "Button": SecondaryUOMs([])}
DC_VARIANTS = {"DCI-1": "Fabric-Red", "DCI-2": "Tape-White", "DCI-3": "Button"}
RETURNABLE = {"DCI-1": [{"uom": "Kg", "qty": 3}]}


@patch.object(returns, "get_returnable_secondary_by_row", return_value=RETURNABLE)
@patch.object(returns, "get_variant_secondary_uoms", side_effect=lambda variant: RULES[variant])
@patch.object(returns, "get_dc_item_variants", return_value=DC_VARIANTS)
class TestReturnSecondaryQuantities(FrappeTestCase):
	def test_popup_rows_carry_each_item_rule_and_returnable_secondary(self, _variants, _rules, _returnable):
		context = {
			"items": [
				{"delivery_challan_item": "DCI-1", "item_variant": "Fabric-Red"},
				{"delivery_challan_item": "DCI-3", "item_variant": "Button"},
			]
		}
		returns.add_return_secondary_rules(context, "DC-1")
		self.assertEqual(context["items"][0]["secondary_uoms"]["mandatory"], ["Kg"])
		self.assertEqual(context["items"][1]["secondary_uoms"]["uoms"], [])
		self.assertEqual(context["items"][0]["secondary_quantities"], [])
		self.assertEqual(context["items"][0]["returnable_secondary"], [{"uom": "Kg", "qty": 3}])
		self.assertEqual(context["items"][1]["returnable_secondary"], [])

	def test_returning_more_secondary_than_returnable_is_refused(self, _variants, _rules, _returnable):
		selected = [
			{
				"delivery_challan_item": "DCI-1",
				"return_quantity": 5,
				"secondary_quantities": [{"uom": "Kg", "qty": 3.5}],
			}
		]
		self.assertRaisesRegex(
			frappe.ValidationError,
			"only 3 Kg can be returned",
			returns.get_return_secondary_quantities,
			"DC-1",
			selected,
		)

	def test_sum_by_uom_adds_filled_entries_of_every_row(self, _variants, _rules, _returnable):
		rows = [
			frappe._dict(
				secondary_quantities=json.dumps([{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 0}])
			),
			frappe._dict(secondary_quantities=json.dumps([{"uom": "Roll", "qty": 1}])),
		]
		self.assertEqual(returns.sum_by_uom(rows), {"Roll": 3})

	def test_manage_stock_item_needs_secondary_qty(self, _variants, _rules, _returnable):
		selected = [{"delivery_challan_item": "DCI-1", "return_quantity": 5, "secondary_quantities": []}]
		self.assertRaisesRegex(
			frappe.ValidationError,
			"Fabric-Red: enter Secondary Qty in Kg",
			returns.get_return_secondary_quantities,
			"DC-1",
			selected,
		)

	def test_quantities_follow_the_dc_item_not_the_browser(self, _variants, _rules, _returnable):
		selected = [
			{
				"delivery_challan_item": "DCI-1",
				"item_variant": "Button",
				"return_quantity": 5,
				"secondary_quantities": [{"uom": "Kg", "qty": 2.5}],
			},
			{"delivery_challan_item": "DCI-2", "return_quantity": 3, "secondary_quantities": []},
			{"delivery_challan_item": "DCI-3", "return_quantity": 1},
			{"delivery_challan_item": "DCI-1", "return_quantity": 0},
		]
		self.assertEqual(
			returns.get_return_secondary_quantities("DC-1", selected),
			{"DCI-1": [{"uom": "Kg", "qty": 2.5}], "DCI-2": [{"uom": "Roll", "qty": 0}]},
		)

	def test_uom_outside_the_rule_is_refused(self, _variants, _rules, _returnable):
		selected = [
			{
				"delivery_challan_item": "DCI-1",
				"return_quantity": 5,
				"secondary_quantities": [{"uom": "Roll", "qty": 1}],
			}
		]
		self.assertRaisesRegex(
			frappe.ValidationError, "not allowed", returns.get_return_secondary_quantities, "DC-1", selected
		)

	def test_grn_rows_get_the_quantities_of_their_dc_item(self, _variants, _rules, _returnable):
		grn = frappe.new_doc("YRP Goods Received Note")
		grn.append("items", {"delivery_challan_item": "DCI-1"})
		grn.append("items", {"delivery_challan_item": "DCI-3"})
		returns.set_return_secondary_quantities(grn, {"DCI-1": [{"uom": "Kg", "qty": 2.5}]})
		self.assertEqual(json.loads(grn.items[0].secondary_quantities), [{"uom": "Kg", "qty": 2.5}])
		self.assertEqual((grn.items[0].secondary_uom, grn.items[0].secondary_qty), ("Kg", 2.5))
		self.assertFalse(grn.items[1].get("secondary_quantities"))

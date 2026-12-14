import json
from unittest.mock import patch

from frappe.tests import UnitTestCase

from essdee_yrp.essdee_yrp.doctype.sd_yrp_item_conversion import sd_yrp_item_conversion as conversion
from essdee_yrp.secondary_uom.rule import ENFORCED_ROW_DOCTYPES


def _details(values):
	return [
		{
			"items": [
				{
					"name": "Fabric",
					"attributes": {},
					"values": {"default": {"qty": 20, **values}},
					"default_uom": "Kg",
					"secondary_uom": "Roll",
				}
			]
		}
	]


@patch.object(conversion, "get_or_create_variant", return_value="Fabric-White")
class TestItemConversionSecondaryQuantities(UnitTestCase):
	def test_entered_quantities_are_stored_with_the_pair_derived_from_them(self, _variant):
		entries = [{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 3}]
		row = conversion.save_item_conversion_items(_details({"secondary_quantities": entries}))[0]
		self.assertEqual(json.loads(row["secondary_quantities"]), entries)
		self.assertEqual((row["secondary_uom"], row["secondary_qty"]), ("Bag", 3))

	def test_rows_without_entries_keep_the_legacy_pair(self, _variant):
		row = conversion.save_item_conversion_items(_details({"secondary_qty": 2}))[0]
		self.assertNotIn("secondary_quantities", row)
		self.assertEqual((row["secondary_uom"], row["secondary_qty"]), ("Roll", 2))

	def test_conversion_rows_must_carry_manage_stock_quantities(self, _variant):
		self.assertIn("SD YRP Item Conversion Detail", ENFORCED_ROW_DOCTYPES)

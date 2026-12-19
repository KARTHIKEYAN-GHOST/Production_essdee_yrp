from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from essdee_yrp.essdee_yrp.doctype.sd_yrp_fg_item_master import sd_yrp_fg_item_master

MODULE = "essdee_yrp.essdee_yrp.doctype.sd_yrp_fg_item_master.sd_yrp_fg_item_master"


class TestSDYRPFGItemMaster(FrappeTestCase):
	def test_new_item_has_hsn_before_insert(self):
		fg_item = frappe._dict(name1="_Test FG", brand=None, template="Single Item", hsn="61091000")
		template = MagicMock(uom_conversion_details=[], attributes=[], additional_parameters=[])
		item = MagicMock()
		hsn_at_insert = []
		item.insert.side_effect = lambda: hsn_at_insert.append(item.gst_hsn_code)
		with (
			patch(f"{MODULE}.frappe.get_doc", return_value=template),
			patch(f"{MODULE}.frappe.new_doc", return_value=item),
		):
			sd_yrp_fg_item_master.create_item(fg_item)
		self.assertEqual(hsn_at_insert, ["61091000"])

	def test_create_or_update_item_syncs_packaging_and_size_range(self):
		fg_item = MagicMock(
			item="ITEM-1",
			name1="_Test FG",
			brand="Essdee",
			template="Single Item",
			hsn="61091000",
			disabled=0,
			product_category="Lowers",
			size_range="45 - 80",
			pcs_per_box=5,
			box_per_carton=20,
			sizes=[],
		)
		item = MagicMock(name="ITEM-1", uoms=[])
		item.name = "ITEM-1"
		item.meta.get_field.return_value = True

		with (
			patch(f"{MODULE}.frappe.get_doc", return_value=item),
			patch(f"{MODULE}._ensure_size_mapping"),
			patch(f"{MODULE}._create_size_variants"),
		):
			result = sd_yrp_fg_item_master.create_or_update_item(fg_item)

		self.assertEqual(result, "ITEM-1")
		self.assertEqual(item.custom_size_range, "45 - 80")
		self.assertEqual(item.custom_pieces_per_box, 5)
		self.assertEqual(item.custom_box_per_carton, 20)
		self.assertEqual(item.custom_pieces_per_carton, 100)
		item.save.assert_called_once()

	def test_create_or_update_item_requires_box_per_carton_and_pcs_per_box_before_insert(self):
		for overrides, msg in [
			({"size_range": None}, "Size Range"),
			({"pcs_per_box": 0}, "Pieces Per Box"),
			({"box_per_carton": 0}, "Box Per Carton"),
		]:
			fg_item = MagicMock(
				item=None,
				name1="_Test FG",
				template="Single Item",
				size_range="45 - 80",
				pcs_per_box=5,
				box_per_carton=20,
			)
			for k, v in overrides.items():
				setattr(fg_item, k, v)
			with (
				patch(f"{MODULE}.create_item") as mock_create,
				self.assertRaisesRegex(frappe.ValidationError, msg),
			):
				sd_yrp_fg_item_master.create_or_update_item(fg_item)
			mock_create.assert_not_called()

	def test_create_size_variants_syncs_packaging_to_variants(self):
		item = MagicMock(dependent_attribute=None)
		item.name = "ITEM-1"
		item.meta.get_field.return_value = True
		item.get.side_effect = {
			"custom_pieces_per_box": 5,
			"custom_box_per_carton": 20,
			"custom_pieces_per_carton": 100,
		}.get
		sizes = [frappe._dict(attribute_value="45 cm"), frappe._dict(attribute_value="50 cm")]

		with (
			patch(f"{MODULE}._attribute_value", side_effect=lambda v: v),
			patch(f"{MODULE}.get_or_create_variant", side_effect=["ITEM-1-45 cm", "ITEM-1-50 cm"]),
			patch(f"{MODULE}.frappe.db.set_value") as mock_set_value,
		):
			sd_yrp_fg_item_master._create_size_variants(item, sizes)

		expected = {
			"custom_pieces_per_box": 5,
			"custom_box_per_carton": 20,
			"custom_pieces_per_carton": 100,
		}
		self.assertEqual(mock_set_value.call_count, 2)
		mock_set_value.assert_any_call("Item", "ITEM-1-45 cm", expected, update_modified=False)
		mock_set_value.assert_any_call("Item", "ITEM-1-50 cm", expected, update_modified=False)

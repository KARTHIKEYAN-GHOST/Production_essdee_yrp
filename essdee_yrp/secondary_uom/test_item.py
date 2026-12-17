from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from essdee_yrp.secondary_uom import item


def _template(rows, dependent_attribute=None):
	return frappe._dict(
		name="Fabric",
		dependent_attribute=dependent_attribute,
		secondary_uoms=[frappe._dict(row) for row in rows],
	)


def _variant(stage=None):
	return frappe.get_doc({"doctype": "Item", "variant_of": "Fabric", "dependent_attribute_value": stage})


class TestVariantTakesTheTemplateSecondaryUOMs(UnitTestCase):
	def _copy(self, template, variant):
		with patch.object(item.frappe, "get_cached_doc", return_value=template):
			item.copy_template_secondary_uoms(variant)
		return [(row.uom, row.stage) for row in variant.secondary_uoms]

	def test_variant_copies_every_row(self):
		template = _template([{"uom": "Roll", "is_default": 1, "is_mandatory": 1}, {"uom": "Bag"}])
		self.assertEqual(self._copy(template, _variant()), [("Roll", None), ("Bag", None)])

	def test_staged_variant_keeps_only_its_stage_unstaged(self):
		rows = [{"uom": "Roll", "stage": "Cut"}, {"uom": "Bag", "stage": "Stitch"}, {"uom": "Box"}]
		template = _template(rows, dependent_attribute="Stage")
		self.assertEqual(self._copy(template, _variant("Cut")), [("Roll", None)])
		self.assertEqual(self._copy(template, _variant("Pack")), [("Box", None)])

	def test_a_variant_with_its_own_rows_is_left_alone(self):
		variant = _variant()
		variant.append("secondary_uoms", {"uom": "Bag"})
		self.assertEqual(self._copy(_template([{"uom": "Roll"}]), variant), [("Bag", None)])


class TestAttributeDetailsCarryTheSecondaryRule(UnitTestCase):
	def test_item_and_each_stage_get_their_rule(self):
		template = _template(
			[{"uom": "Roll", "stage": "Cut", "is_mandatory": 1}, {"uom": "Bag", "is_default": 1}],
			dependent_attribute="Stage",
		)
		details = {"item": "Fabric", "dependent_attribute_details": {"attr_list": {"Cut": {}, "Pack": {}}}}
		with patch.object(item.frappe, "get_cached_doc", return_value=template):
			item.add_secondary_uoms(details)
		stages = details["dependent_attribute_details"]["attr_list"]
		self.assertEqual(stages["Cut"]["secondary_uoms"]["uoms"], ["Roll"])
		self.assertEqual(stages["Pack"]["secondary_uoms"]["uoms"], ["Bag"])
		self.assertEqual(details["secondary_uom"], "Roll")

	def test_desk_calls_reach_the_essdee_details(self):
		overrides = frappe.get_hooks("override_whitelisted_methods")
		self.assertEqual(
			overrides["yrp.yrp.doctype.yrp_item.yrp_item.get_attribute_details"],
			["essdee_yrp.secondary_uom.item.get_attribute_details"],
		)

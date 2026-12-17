from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from essdee_yrp.secondary_uom import grn
from essdee_yrp.secondary_uom.rule import SecondaryUOMs

RULE = {"uoms": ["Roll", "Bag"], "mandatory": ["Roll", "Bag"], "default": None, "primary": "Roll"}


def _details(rule=RULE):
	return [{"items": [{"name": "Fabric", "secondary_uom": "Roll", "secondary_uoms": dict(rule)}]}]


def _grn(*quantities):
	rows = [
		frappe._dict(idx=index, item_variant="Fabric-White", secondary_quantities=entries)
		for index, entries in enumerate(quantities, start=1)
	]
	return frappe._dict(against="YRP Work Order", against_id="WO-1", delivery_challan=None, items=rows)


class TestGRNShowsTheSentUnits(UnitTestCase):
	def test_rolls_sent_shows_only_rolls(self):
		item = grn.limit_item_details(_details(), {"Fabric": {"Roll"}})[0]["items"][0]
		self.assertEqual(item["secondary_uoms"]["uoms"], ["Roll"])
		self.assertEqual(item["secondary_uoms"]["mandatory"], ["Roll"])

	def test_bags_sent_shows_only_bags(self):
		item = grn.limit_item_details(_details(), {"Fabric": {"Bag"}})[0]["items"][0]
		self.assertEqual(item["secondary_uoms"]["uoms"], ["Bag"])
		self.assertEqual(item["secondary_uom"], "Bag")

	def test_both_sent_shows_both(self):
		item = grn.limit_item_details(_details(), {"Fabric": {"Roll", "Bag"}})[0]["items"][0]
		self.assertEqual(item["secondary_uoms"]["uoms"], ["Roll", "Bag"])

	def test_nothing_sent_keeps_every_unit(self):
		item = grn.limit_item_details(_details(), {})[0]["items"][0]
		self.assertEqual(item["secondary_uoms"]["uoms"], ["Roll", "Bag"])

	def test_a_unit_the_item_does_not_have_keeps_every_unit(self):
		item = grn.limit_item_details(_details(), {"Fabric": {"Box"}})[0]["items"][0]
		self.assertEqual(item["secondary_uoms"]["uoms"], ["Roll", "Bag"])

	def test_a_different_item_keeps_every_unit(self):
		item = grn.limit_item_details(_details(), {"Yarn": {"Bag"}})[0]["items"][0]
		self.assertEqual(item["secondary_uoms"]["uoms"], ["Roll", "Bag"])


@patch.object(grn, "get_item", lambda item_variant: item_variant.split("-")[0])
@patch.object(
	grn,
	"get_variant_secondary_uoms",
	return_value=SecondaryUOMs([{"uom": "Roll", "is_mandatory": 1}, {"uom": "Bag", "is_mandatory": 1}]),
)
class TestGRNRefusesUnitsNotSent(UnitTestCase):
	@patch.object(grn, "get_sent_secondary_uoms", return_value={"Fabric": {"Roll"}})
	def test_bags_when_only_rolls_were_sent_are_refused(self, _sent, _rule):
		doc = _grn([{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 2}])
		with self.assertRaisesRegex(frappe.ValidationError, "sent no Bag. Enter the Secondary Qty in Roll"):
			grn.validate_sent_secondary_uoms(doc)

	@patch.object(grn, "get_sent_secondary_uoms", return_value={"Fabric": {"Roll"}})
	def test_rolls_when_rolls_were_sent_pass(self, _sent, _rule):
		grn.validate_sent_secondary_uoms(_grn([{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 0}]))

	@patch.object(grn, "get_sent_secondary_uoms", return_value={"Fabric": {"Roll", "Bag"}})
	def test_both_sent_takes_both(self, _sent, _rule):
		grn.validate_sent_secondary_uoms(_grn([{"uom": "Roll", "qty": 1}, {"uom": "Bag", "qty": 2}]))

	@patch.object(grn, "get_sent_secondary_uoms", return_value={})
	def test_nothing_sent_takes_any_unit(self, _sent, _rule):
		grn.validate_sent_secondary_uoms(_grn([{"uom": "Bag", "qty": 2}]))

	@patch.object(grn, "get_sent_secondary_uoms", return_value={"Yarn": {"Bag"}})
	def test_a_different_item_takes_any_of_its_units(self, _sent, _rule):
		grn.validate_sent_secondary_uoms(_grn([{"uom": "Roll", "qty": 2}]))

	@patch.object(grn, "get_sent_secondary_uoms")
	def test_a_purchase_order_grn_is_not_checked(self, sent, _rule):
		doc = _grn([{"uom": "Bag", "qty": 2}])
		doc.against = "Purchase Order"
		grn.validate_sent_secondary_uoms(doc)
		sent.assert_not_called()


@patch.object(grn, "get_item", lambda item_variant: item_variant.split("-")[0])
@patch.object(grn.frappe, "get_all")
class TestSentUnitsComeFromTheChallans(UnitTestCase):
	def test_units_with_a_qty_on_any_challan_are_sent(self, get_all):
		get_all.side_effect = [
			["DC-1", "DC-2"],
			[
				{"item_variant": "Fabric-White", "secondary_quantities": '[{"uom": "Roll", "qty": 2}]'},
				{"item_variant": "Fabric-Red", "secondary_quantities": '[{"uom": "Bag", "qty": 1}]'},
				{"item_variant": "Yarn-Red", "secondary_quantities": '[{"uom": "Bag", "qty": 0}]'},
			],
		]
		self.assertEqual(grn.get_sent_secondary_uoms("WO-1"), {"Fabric": {"Roll", "Bag"}})

	def test_a_grn_from_one_challan_uses_only_that_challan(self, get_all):
		get_all.side_effect = [
			["DC-1"],
			[{"item_variant": "Yarn-Red", "secondary_quantities": '[{"uom": "Roll", "qty": 1}]'}],
		]
		self.assertEqual(grn.get_sent_secondary_uoms("WO-1", "DC-1"), {"Yarn": {"Roll"}})
		self.assertEqual(get_all.call_args_list[0].kwargs["filters"]["name"], "DC-1")

	def test_no_submitted_challan_sends_nothing(self, get_all):
		get_all.return_value = []
		self.assertEqual(grn.get_sent_secondary_uoms("WO-1"), {})

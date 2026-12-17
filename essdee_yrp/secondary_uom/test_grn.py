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


class TestGRNReloadSecondaryQuantities(UnitTestCase):
	def test_add_saved_secondary_quantities_keeps_summed_multi_uom_without_overwrite(self):
		saved = [
			frappe._dict(
				ref_docname="R1",
				received_type="Accepted",
				secondary_uom="Roll",
				secondary_qty=2,
				secondary_quantities='[{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 3}]',
			),
			frappe._dict(
				ref_docname="R1",
				received_type="Accepted",
				secondary_uom="Bag",
				secondary_qty=4,
				secondary_quantities='[{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 4}]',
			),
		]
		# Simulates yrp's _pending_receivable_rows summing secondary_qty into 6 under "Roll".
		details = [
			{
				"items": [
					{
						"name": "Fabric",
						"dimensions": {"received_type": "Accepted"},
						"values": {
							"default": {"ref_docname": "R1", "secondary_uom": "Roll", "secondary_qty": 6},
						},
					}
				]
			}
		]
		attr_details = {"item": "Fabric", "secondary_uom": "Roll", "secondary_uoms": dict(RULE)}
		with (
			patch("essdee_yrp.secondary_uom.grn.get_dimension_fieldnames", return_value=["received_type"]),
			patch("essdee_yrp.secondary_uom.editor.get_attribute_details", return_value=attr_details),
		):
			cell = grn.add_saved_secondary_quantities(details, saved)[0]["items"][0]["values"]["default"]

		self.assertEqual(cell["secondary_quantities"], [{"uom": "Roll", "qty": 2.0}, {"uom": "Bag", "qty": 7.0}])
		self.assertEqual((cell["secondary_uom"], cell["secondary_qty"]), ("Roll", 2.0))

	def test_add_saved_secondary_quantities_skips_rows_without_source(self):
		saved = [
			frappe._dict(
				ref_docname=None,
				delivery_challan_item=None,
				received_type="Accepted",
				secondary_uom="Roll",
				secondary_qty=5,
			)
		]
		details = [
			{
				"items": [
					{
						"name": "Fabric",
						"dimensions": {"received_type": "Accepted"},
						"values": {"default": {"ref_docname": None, "secondary_uom": "Roll", "secondary_qty": 0}},
					}
				]
			}
		]
		with (
			patch("essdee_yrp.secondary_uom.grn.get_dimension_fieldnames", return_value=["received_type"]),
			patch(
				"essdee_yrp.secondary_uom.editor.add_secondary_rules",
				side_effect=lambda grouped, config: grouped,
			),
		):
			cell = grn.add_saved_secondary_quantities(details, saved)[0]["items"][0]["values"]["default"]

		self.assertNotIn("secondary_quantities", cell)
		self.assertEqual(cell["secondary_qty"], 0)

	def test_add_saved_row_secondary_quantities_restores_multi_uom_for_draft_wo_grn(self):
		import json

		saved = [
			frappe._dict(
				ref_docname="R1",
				item_variant="Fabric-White",
				received_type="Accepted",
				secondary_uom="Roll",
				secondary_qty=2,
				secondary_quantities='[{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 3}]',
			),
			frappe._dict(
				ref_docname="R1",
				item_variant="Fabric-White",
				received_type="Accepted",
				secondary_uom="Bag",
				secondary_qty=4,
				secondary_quantities='[{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 4}]',
			),
		]
		rebuilt = [
			{
				"ref_docname": "R1",
				"item_variant": "Fabric-White",
				"received_type": "Accepted",
				"secondary_uom": "Roll",
				"secondary_qty": 6,
			}
		]
		with patch("essdee_yrp.secondary_uom.grn.get_dimension_fieldnames", return_value=["received_type"]):
			grn.add_saved_row_secondary_quantities(rebuilt, saved)

		self.assertEqual(
			json.loads(rebuilt[0]["secondary_quantities"]),
			[{"uom": "Roll", "qty": 2.0}, {"uom": "Bag", "qty": 7.0}],
		)
		self.assertEqual((rebuilt[0]["secondary_uom"], rebuilt[0]["secondary_qty"]), ("Roll", 2.0))


class TestGRNWorkOrderDefaultsCorrections(UnitTestCase):
	def test_get_work_order_defaults_regroups_and_limits_correction_item_details(self):
		from essdee_yrp.overrides import goods_received_note as grn_override

		base_defaults = {
			"items": [],
			"item_details": [],
			"correction_items": [{"item_variant": "Fabric-White", "work_order_correction": "WOC-1"}],
			"correction_item_details": [{"work_order_correction": "WOC-1", "item_details": []}],
		}
		grouped_corrections = [{"work_order_correction": "WOC-1", "item_details": _details()}]
		with (
			patch(
				"yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note.get_work_order_defaults",
				return_value=base_defaults,
			),
			patch.object(grn_override, "_only_default_received_type", side_effect=lambda rows: rows),
			patch.object(grn_override, "normalize_cutting_grn_row_indexes", side_effect=lambda rows: rows),
			patch.object(grn_override, "merge_work_order_receivable_rows", side_effect=lambda wo, rows: rows),
			patch.object(grn_override, "get_sent_secondary_uoms", return_value={"Fabric": {"Roll"}}),
			patch("essdee_yrp.secondary_uom.editor.group_items_for_ui", return_value=[]),
			patch(
				"essdee_yrp.secondary_uom.editor.group_correction_items_for_ui",
				return_value=grouped_corrections,
			) as group_corr,
		):
			defaults = grn_override.get_work_order_defaults("WO-1")

		group_corr.assert_called_once_with(base_defaults["correction_items"], "YRP Goods Received Note")
		item = defaults["correction_item_details"][0]["item_details"][0]["items"][0]
		self.assertEqual(item["secondary_uoms"]["uoms"], ["Roll"])
		self.assertEqual(item["secondary_uom"], "Roll")

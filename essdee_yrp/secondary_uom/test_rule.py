import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from yrp.stock.test_uom import _dependent_item_variant

from essdee_yrp.secondary_uom.rule import (
	SecondaryUOMs,
	apply_secondary_quantities,
	get_item_secondary_uoms,
	get_variant_secondary_uoms,
	get_variant_stage,
	normalize_secondary_quantities,
	validate_secondary_uom_rows,
)


def _ensure_uom(name):
	if not frappe.db.exists("UOM", name):
		frappe.get_doc({"doctype": "UOM", "uom_name": name, "enabled": 1}).insert(ignore_permissions=True)
	return name


def _rows(*specs):
	return [
		frappe._dict(uom=uom, is_default=default, is_mandatory=mandatory) for uom, default, mandatory in specs
	]


def _staged(*specs):
	return [
		frappe._dict(stage=stage, uom=uom, is_default=default, is_mandatory=mandatory)
		for stage, uom, default, mandatory in specs
	]


def _item(secondary_uoms, **extra):
	item_code = f"_Test Secondary UOM {frappe.generate_hash(length=8)}"
	return frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": item_code,
			"item_name": item_code,
			"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
			"stock_uom": "Kg",
			"is_stock_item": 1,
			"is_sales_item": 0,
			"secondary_uoms": secondary_uoms,
			**extra,
		}
	)


def _apply_rule(row):
	apply_secondary_quantities(row, get_variant_secondary_uoms(row.item_variant))


def _dc_row(item_code, entries=None, docstatus=0, delivered_quantity=5):
	row = frappe.new_doc("YRP Delivery Challan Item")
	row.update({"item_variant": item_code, "delivered_quantity": delivered_quantity, "idx": 1})
	if entries is not None:
		row.secondary_quantities = json.dumps(entries)
	row.docstatus = docstatus
	return row


class TestSecondaryUOMRule(FrappeTestCase):
	def test_rows_need_one_default_without_mandatory(self):
		self.assertRaises(frappe.ValidationError, validate_secondary_uom_rows, _rows(("Roll", 0, 0)))
		self.assertRaises(
			frappe.ValidationError, validate_secondary_uom_rows, _rows(("Roll", 1, 0), ("Bag", 1, 0))
		)
		validate_secondary_uom_rows(_rows(("Roll", 1, 0), ("Bag", 0, 0)))

	def test_mandatory_rules_out_default(self):
		validate_secondary_uom_rows(_rows(("Roll", 0, 1), ("Bag", 0, 1)))
		self.assertRaises(
			frappe.ValidationError, validate_secondary_uom_rows, _rows(("Roll", 0, 1), ("Bag", 1, 0))
		)

	def test_rejects_repeats_and_double_flags(self):
		for rows in (_rows(("Roll", 1, 0), ("Roll", 0, 0)), _rows(("Roll", 1, 1))):
			self.assertRaises(frappe.ValidationError, validate_secondary_uom_rows, rows)

	def test_stock_uom_may_be_secondary_for_stage_items(self):
		validate_secondary_uom_rows(_rows(("Kg", 1, 0)))

	def test_empty_table_is_allowed(self):
		validate_secondary_uom_rows([])

	def test_merged_rows_add_secondary_quantities_per_uom(self):
		from essdee_yrp.secondary_uom.rule import add_secondary_quantities

		target = frappe._dict(secondary_quantities=json.dumps([{"uom": "Roll", "qty": 2}]))
		add_secondary_quantities(
			target, {"secondary_quantities": [{"uom": "Roll", "qty": 1}, {"uom": "Bag", "qty": 4}]}
		)
		self.assertEqual(
			json.loads(target.secondary_quantities), [{"uom": "Roll", "qty": 3}, {"uom": "Bag", "qty": 4}]
		)
		self.assertEqual((target.secondary_uom, target.secondary_qty), ("Roll", 3))

	def test_each_manage_stock_uom_gets_its_own_entry(self):
		rule = SecondaryUOMs(_rows(("Roll", 0, 1), ("Bag", 0, 1), ("Box", 0, 0)))
		self.assertEqual(rule.uoms, ["Roll", "Bag"])
		self.assertEqual(
			normalize_secondary_quantities([], rule), [{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 0}]
		)
		entries = normalize_secondary_quantities([{"uom": "Bag", "qty": 2}, {"uom": "Roll", "qty": 1}], rule)
		self.assertEqual(entries, [{"uom": "Roll", "qty": 1}, {"uom": "Bag", "qty": 2}])
		self.assertRaises(
			frappe.ValidationError, normalize_secondary_quantities, [{"uom": "Box", "qty": 1}], rule
		)
		self.assertRaisesRegex(
			frappe.ValidationError,
			"cannot be negative",
			normalize_secondary_quantities,
			[{"uom": "Bag", "qty": -1}],
			rule,
		)

	def test_without_mandatory_only_the_default_is_recorded(self):
		rule = SecondaryUOMs(_rows(("Roll", 1, 0), ("Bag", 0, 0)))
		self.assertEqual(rule.uoms, ["Roll"])
		self.assertEqual(normalize_secondary_quantities([], rule), [{"uom": "Roll", "qty": 0}])
		self.assertEqual(
			normalize_secondary_quantities([{"uom": "Roll", "qty": 3}], rule), [{"uom": "Roll", "qty": 3}]
		)
		self.assertRaises(
			frappe.ValidationError, normalize_secondary_quantities, [{"uom": "Bag", "qty": 1}], rule
		)


class TestStageSecondaryUOMRule(FrappeTestCase):
	def test_each_stage_has_its_own_rule(self):
		stages = ["Cut", "Pack"]
		validate_secondary_uom_rows(
			_staged(("Cut", "Kg", 0, 1), ("Cut", "Roll", 0, 1), ("Pack", "Box", 1, 0), (None, "Kg", 1, 0)),
			stages,
		)
		for rows in (
			_staged(("Cut", "Kg", 0, 1), ("Cut", "Roll", 1, 0)),
			_staged(("Pack", "Box", 0, 0)),
			_staged(("Cut", "Kg", 1, 0), ("Cut", "Kg", 0, 0)),
			_staged(("Loose", "Kg", 1, 0)),
		):
			self.assertRaises(frappe.ValidationError, validate_secondary_uom_rows, rows, stages)

	def test_every_stage_needs_a_rule_once_any_is_set(self):
		stages = ["Cut", "Pack"]
		self.assertRaises(
			frappe.ValidationError, validate_secondary_uom_rows, _staged(("Cut", "Kg", 0, 1)), stages
		)
		validate_secondary_uom_rows(_staged(("Cut", "Kg", 0, 1), ("Pack", "Box", 1, 0)), stages)
		validate_secondary_uom_rows(_staged(("Cut", "Kg", 0, 1), (None, "Box", 1, 0)), stages)
		validate_secondary_uom_rows([], stages)

	def test_new_variant_keeps_only_its_stage_rows_unstaged(self):
		from essdee_yrp.secondary_uom.item import copy_template_secondary_uoms

		template = frappe._dict(
			dependent_attribute="Stage",
			secondary_uoms=_staged(("Cut", "Kg", 0, 1), ("Piece", "Kg", 0, 1), ("Piece", "Box", 0, 1)),
		)
		variant = frappe.new_doc("Item")
		variant.variant_of = "Template"
		variant.dependent_attribute_value = "Piece"
		with patch.object(frappe, "get_cached_doc", return_value=template):
			copy_template_secondary_uoms(variant)
		self.assertEqual(
			[(row.uom, row.stage) for row in variant.secondary_uoms], [("Kg", None), ("Box", None)]
		)
		validate_secondary_uom_rows(variant.secondary_uoms)

	def test_stage_needs_a_dependent_attribute(self):
		self.assertRaises(frappe.ValidationError, validate_secondary_uom_rows, _staged(("Cut", "Kg", 1, 0)))

	def test_unknown_mapping_skips_stage_membership(self):
		validate_secondary_uom_rows(_staged(("Loose", "Kg", 1, 0)), [])

	def test_stage_without_rows_uses_blank_stage_rows(self):
		item = frappe._dict(
			dependent_attribute="Stage",
			secondary_uoms=_staged(("Cut", "Kg", 0, 1), ("Cut", "Roll", 0, 1), (None, "Box", 1, 0)),
		)
		self.assertEqual(get_item_secondary_uoms(item, "Cut").mandatory, ["Kg", "Roll"])
		self.assertEqual(get_item_secondary_uoms(item, "Pack").default, "Box")
		self.assertEqual(
			get_item_secondary_uoms(
				frappe._dict(dependent_attribute="Stage", secondary_uoms=_staged(("Cut", "Kg", 1, 0))), "Pack"
			).uoms,
			[],
		)


class TestItemSecondaryUOMs(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for uom in ("Kg", "Roll", "Bag", "Box"):
			_ensure_uom(uom)

	def test_item_validates_table(self):
		self.assertRaises(frappe.ValidationError, _item([{"uom": "Roll"}]).insert, ignore_permissions=True)
		item = _item([{"uom": "Roll", "is_mandatory": 1}, {"uom": "Bag", "is_mandatory": 1}])
		item.insert(ignore_permissions=True)
		rule = get_variant_secondary_uoms(item.name)
		self.assertEqual(rule.mandatory, ["Roll", "Bag"])
		self.assertEqual(rule.primary, "Roll")
		self.assertIsNone(rule.default)

	def test_legacy_single_field_becomes_default_row(self):
		item = _item([], secondary_unit_of_measure="Roll").insert(ignore_permissions=True)
		self.assertIsNone(item.secondary_unit_of_measure)
		self.assertEqual([(row.uom, row.is_default) for row in item.secondary_uoms], [("Roll", 1)])

	def test_row_keeps_legacy_pair_derived_from_quantities(self):
		item = _item([{"uom": "Roll", "is_mandatory": 1}, {"uom": "Bag", "is_mandatory": 1}])
		item.insert(ignore_permissions=True)
		row = _dc_row(item.name, [{"uom": "Bag", "qty": 4}])
		_apply_rule(row)
		self.assertEqual(
			json.loads(row.secondary_quantities), [{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 4}]
		)
		self.assertEqual((row.secondary_uom, row.secondary_qty), ("Bag", 4))

	def test_legacy_row_pair_is_read_as_one_entry(self):
		item = _item([{"uom": "Roll", "is_default": 1}, {"uom": "Bag"}]).insert(ignore_permissions=True)
		row = _dc_row(item.name)
		row.secondary_uom, row.secondary_qty = "Roll", 7
		_apply_rule(row)
		self.assertEqual(json.loads(row.secondary_quantities), [{"uom": "Roll", "qty": 7}])

	def test_submitted_row_requires_a_manage_stock_qty(self):
		item = _item([{"uom": "Roll", "is_mandatory": 1}, {"uom": "Bag", "is_mandatory": 1}])
		item.insert(ignore_permissions=True)
		row = _dc_row(item.name, [{"uom": "Bag", "qty": 0}], docstatus=1)
		self.assertRaises(frappe.ValidationError, _apply_rule, row)
		_apply_rule(_dc_row(item.name, [{"uom": "Bag", "qty": 1}], docstatus=1))
		_apply_rule(_dc_row(item.name, [], docstatus=1, delivered_quantity=0))

	def test_optional_uom_is_never_required(self):
		item = _item([{"uom": "Roll", "is_default": 1}]).insert(ignore_permissions=True)
		row = _dc_row(item.name, [], docstatus=1)
		apply_secondary_quantities(row, SecondaryUOMs(item.secondary_uoms))
		self.assertEqual((row.secondary_uom, row.secondary_qty), ("Roll", 0))

	def test_legacy_pair_edit_switches_the_chosen_uom(self):
		item = _item([{"uom": "Roll", "is_mandatory": 1}, {"uom": "Bag", "is_mandatory": 1}])
		item.insert(ignore_permissions=True)
		row = _dc_row(item.name, [{"uom": "Roll", "qty": 2}])
		row.secondary_uom, row.secondary_qty = "Bag", 9
		_apply_rule(row)
		self.assertEqual(
			json.loads(row.secondary_quantities), [{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 9}]
		)

		row = _dc_row(item.name, [{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 5}])
		row.secondary_uom, row.secondary_qty = "Roll", 2
		_apply_rule(row)
		self.assertEqual(
			json.loads(row.secondary_quantities), [{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 5}]
		)
		row = _dc_row(item.name, [{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 5}], docstatus=1)
		row.secondary_uom, row.secondary_qty = "Roll", 0
		_apply_rule(row)
		self.assertEqual(
			json.loads(row.secondary_quantities), [{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 5}]
		)

	def test_saved_row_keeps_every_uom_when_only_quantities_change(self):
		from essdee_yrp.secondary_uom.rule import is_secondary_pair_edited

		item = _item([{"uom": "Roll", "is_mandatory": 1}, {"uom": "Bag", "is_mandatory": 1}])
		item.insert(ignore_permissions=True)
		row = _dc_row(item.name, [{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 0}])
		row.name, row.secondary_uom, row.secondary_qty = "saved-row", "Roll", 0
		saved = frappe._dict(
			secondary_quantities=row.secondary_quantities, secondary_uom="Roll", secondary_qty=0
		)
		with patch("frappe.db.get_value", return_value=saved):
			row.secondary_quantities = json.dumps([{"uom": "Roll", "qty": 3}, {"uom": "Bag", "qty": 1}])
			self.assertFalse(is_secondary_pair_edited(row))
			_apply_rule(row)
			self.assertEqual(
				json.loads(row.secondary_quantities), [{"uom": "Roll", "qty": 3}, {"uom": "Bag", "qty": 1}]
			)
			row.secondary_quantities = saved.secondary_quantities
			row.secondary_uom, row.secondary_qty = "Bag", 2
			self.assertTrue(is_secondary_pair_edited(row))

	def test_print_shows_each_secondary_uom_not_the_stored_list(self):
		row = frappe.new_doc("YRP Stock Entry Detail")
		row.secondary_quantities = json.dumps([{"uom": "Roll", "qty": 4.0}, {"uom": "Bag", "qty": 6.0}])
		self.assertEqual(row.get_formatted("secondary_quantities"), "Roll: 4, Bag: 6")
		row.secondary_quantities = json.dumps([{"uom": "Roll", "qty": 2.5}, {"uom": "Bag", "qty": 0}])
		self.assertEqual(row.get_formatted("secondary_quantities"), "Roll: 2.5")
		row.secondary_quantities = json.dumps([{"uom": "Roll", "qty": 0}])
		self.assertEqual(row.get_formatted("secondary_quantities"), "-")
		row.secondary_quantities = None
		self.assertEqual(row.get_formatted("secondary_quantities"), "-")
		self.assertEqual(frappe.get_meta("YRP Stock Entry Detail").get_field("secondary_qty").print_hide, 1)

	def test_default_only_item_rejects_another_uom(self):
		item = _item([{"uom": "Roll", "is_default": 1}, {"uom": "Bag"}]).insert(ignore_permissions=True)
		row = _dc_row(item.name, [{"uom": "Roll", "qty": 2}])
		row.secondary_uom, row.secondary_qty = "Bag", 3
		self.assertRaises(frappe.ValidationError, _apply_rule, row)

	def test_variant_follows_its_stage_rule(self):
		item, variant = _dependent_item_variant(_ensure_uom("Piece"), _ensure_uom("Box"))
		stage = get_variant_stage(item, variant.name)
		item.reload()
		item.append("secondary_uoms", {"stage": stage, "uom": "Roll", "is_mandatory": 1})
		item.append("secondary_uoms", {"stage": stage, "uom": "Bag", "is_mandatory": 1})
		item.save(ignore_permissions=True)
		frappe.clear_document_cache("Item", item.name)

		self.assertEqual(get_variant_secondary_uoms(variant.name).mandatory, ["Roll", "Bag"])
		self.assertEqual(get_item_secondary_uoms(item.name, "_Test Other Stage").default, "Piece")

		item.append("secondary_uoms", {"stage": "_Test Missing Stage", "uom": "Box", "is_default": 1})
		self.assertRaises(frappe.ValidationError, item.save, ignore_permissions=True)

	def test_apply_row_secondary_quantities_ignores_yrp_pair_reset_after_before_validate(self):
		from essdee_yrp.secondary_uom import editor, test_ledger
		from essdee_yrp.secondary_uom import rule as secondary_rule

		item = _item([{"uom": "Roll", "is_mandatory": 1}, {"uom": "Bag", "is_mandatory": 1}]).insert(
			ignore_permissions=True
		)
		# Simulate an existing item that still carries legacy secondary_unit_of_measure in DB.
		frappe.db.set_value("Item", item.name, "secondary_unit_of_measure", "Roll", update_modified=False)
		frappe.clear_document_cache("Item", item.name)

		warehouse = frappe.db.get_value("Warehouse", {"is_group": 0, "disabled": 0}, "name")
		entry = frappe.get_doc(
			{
				"doctype": "YRP Stock Entry",
				"purpose": "Material Receipt",
				"to_warehouse": warehouse,
				"items": [
					{
						"item": item.name,
						"qty": 10,
						"rate": 5,
						"uom": "Kg",
						"secondary_quantities": json.dumps([{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 4}]),
						"secondary_uom": "Bag",
						"secondary_qty": 4,
						**test_ledger._dimension_values(),
					}
				],
			}
		).insert(ignore_permissions=True)
		self.assertEqual((entry.items[0].secondary_uom, entry.items[0].secondary_qty), ("Bag", 4))

		# Re-saving runs before_validate (keep_entered_secondary_pairs) -> yrp apply_item_uom (resets secondary_uom to "Roll")
		# -> validate (apply_row_secondary_quantities). Bag: 4 must NOT be overwritten with Roll: 4, and
		# is_secondary_pair_edited must only run once (in before_validate), not again in validate.
		with patch.object(
			secondary_rule, "is_secondary_pair_edited", wraps=secondary_rule.is_secondary_pair_edited
		) as rule_pair_check:
			with patch.object(
				editor, "is_secondary_pair_edited", wraps=editor.is_secondary_pair_edited
			) as editor_pair_check:
				entry.save(ignore_permissions=True)

		self.assertEqual(
			json.loads(entry.items[0].secondary_quantities),
			[{"uom": "Roll", "qty": 0}, {"uom": "Bag", "qty": 4}],
		)
		self.assertEqual((entry.items[0].secondary_uom, entry.items[0].secondary_qty), ("Bag", 4))
		self.assertEqual(editor_pair_check.call_count, 1)
		self.assertEqual(rule_pair_check.call_count, 0)


class TestDraftGRNSecondaryQuantity(FrappeTestCase):
	def test_draft_grn_matrix_shows_the_saved_secondary_qty(self):
		from essdee_yrp.secondary_uom.grn import add_saved_secondary_quantities

		saved = [
			frappe._dict(ref_docname="R1", received_type="Accepted", secondary_uom="Kg", secondary_qty=4),
			frappe._dict(ref_docname="R1", received_type="Accepted", secondary_uom="Kg", secondary_qty=6),
		]
		details = [
			{
				"items": [
					{
						"dimensions": {"received_type": "Accepted"},
						"values": {"S": {"ref_docname": "R1"}, "M": {"ref_docname": "R2"}},
					}
				]
			}
		]
		with (
			patch("essdee_yrp.secondary_uom.grn.get_dimension_fieldnames", return_value=["received_type"]),
			patch(
				"essdee_yrp.secondary_uom.editor.add_secondary_rules",
				side_effect=lambda details, config: details,
			),
		):
			values = add_saved_secondary_quantities(details, saved)[0]["items"][0]["values"]
		self.assertEqual(values["S"]["secondary_quantities"], [{"uom": "Kg", "qty": 10}])
		self.assertNotIn("secondary_quantities", values["M"])

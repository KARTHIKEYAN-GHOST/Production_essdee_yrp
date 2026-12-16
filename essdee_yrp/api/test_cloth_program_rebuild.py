"""Rebuilds preserve GRN actual-Dia receipts and synced excess ownership."""

from unittest import TestCase
from unittest.mock import call, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt
from yrp.attribute_links import value as _attribute_value

from essdee_yrp import fabric_program, fabric_tracking
from essdee_yrp.api import cloth_program
from essdee_yrp.api.test_cloth_program import (
	_ensure_iav,
	_ensure_item,
	_ensure_process,
	_reset_cpd,
)
from essdee_yrp.fabric_program import allocate_added_weight
from essdee_yrp.print_helpers import get_cloth_program_print_data


class TestClothProgramRebuild(IntegrationTestCase):
	def setUp(self):
		self.dia14 = _ensure_iav("Dia", "ZZ TEST 14 Dia")
		self.actual_dia = _ensure_iav("Dia", "ZZ TEST 14.5 Dia")
		self.dia19 = _ensure_iav("Dia", "ZZ TEST 19 Dia")
		self.white = _ensure_iav("Colour", "ZZ TEST White")
		self.greige = _ensure_iav("Colour", "ZZ TEST Greige")
		self.yarn = _ensure_item("ZZ TEST Rebuild Yarn")
		self.cloth = _ensure_item("ZZ TEST Rebuild Cloth")
		cloth_item = frappe.get_doc("Item", self.cloth)
		if not cloth_item.has_variants:
			cloth_item.has_variants = 1
			cloth_item.variant_based_on = "Item Attribute"
			cloth_item.set(
				"attributes",
				[
					{"attribute": "Dia"},
					{"attribute": "Colour"},
				],
			)
			cloth_item.save(ignore_permissions=True)
		frappe.db.set_value("Item", self.cloth, "is_cloth_item", 1)
		frappe.db.delete(
			"SD YRP Item Yarn Ratio",
			{
				"parent": self.cloth,
				"parenttype": "Item",
				"parentfield": "yarn_ratio_details",
			},
		)
		frappe.clear_document_cache("Item", self.cloth)
		_reset_cpd(self.cloth)
		self.selection = {
			"cloth_item": self.cloth,
			"yarn_item": self.yarn,
			"knitting_process": _ensure_process("ZZ TEST Rebuild Knit", is_item_conversion=1),
			"dyeing_process": _ensure_process("ZZ TEST Rebuild Dye"),
			"compacting_process": None,
			"cloth_per_kg_yarn": 3.0,
			"greige_colour": self.greige,
		}
		self.lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": f"ZZ TEST {self._testMethodName}",
				"cloth_excess_percentage": 0,
			}
		).insert(ignore_permissions=True)
		demand = {
			(self.cloth, self.dia14, self.white): 496,
			(self.cloth, self.dia19, self.white): 327.6,
		}
		self.enterContext(patch.object(cloth_program, "compute_cloth_demand", return_value=demand))
		cloth_program.build_cloth_programs(self.lot.name, [self.selection])
		self.assertEqual(
			{dia: flt(row.weight) for dia, row in self._rows().items()},
			{self.dia14: 496, self.dia19: 328},
		)

	def _rows(self):
		return {
			_attribute_value(row.dia): row
			for row in frappe.get_all(
				"SD YRP Lot Fabric Program",
				filters={"parent": self.lot.name},
				fields=["name", "dia", "reference_item_variant", "weight", "received_weight"],
			)
		}

	def _receive(self, received19=30):
		self.lot.reload()
		rows = self._rows()
		ref14 = rows[self.dia14].reference_item_variant
		ref19 = rows[self.dia19].reference_item_variant
		self.assertTrue(ref14)
		self.assertTrue(ref19)
		fabric_tracking._bump_program_rows(
			self.lot,
			"lot_fabric_programs",
			"SD YRP Lot Fabric Program",
			self.cloth,
			{
				(_attribute_value(self.dia14), ref14): 30,
				(_attribute_value(self.actual_dia), ref14): 20,
				(_attribute_value(self.dia19), ref19): received19,
			},
			1,
			"received_weight",
		)
		actual = self._rows()[self.actual_dia]
		self.assertEqual((actual.reference_item_variant, flt(actual.weight)), (ref14, 0))

	def _assert_program(self, weight14, weight19, received19=30):
		rows = self._rows()
		self.assertEqual(
			{dia: (flt(row.weight), flt(row.received_weight)) for dia, row in rows.items()},
			{
				self.dia14: (weight14, 30),
				self.actual_dia: (0, 20),
				self.dia19: (weight19, received19),
			},
		)
		self.assertEqual(sum(flt(row.weight) for row in rows.values()), weight14 + weight19)

	def test_rebuild_preserves_actual_dia_receipts(self):
		self._receive()
		cloth_program.build_cloth_programs(self.lot.name, [self.selection])
		self._assert_program(496, 328)

	def test_recalculate_preserves_actual_dia_receipts(self):
		self._receive()
		cloth_program.recalculate_cloth_program(self.lot.name)
		self._assert_program(496, 328)

	def test_rebuild_reseeds_unreceived_rows_with_changed_excess(self):
		self._receive(received19=0)
		old_name = self._rows()[self.dia19].name
		cloth_program.build_cloth_programs(self.lot.name, [self.selection], excess_percentage=10)
		self._assert_program(546, 360, received19=0)
		self.assertNotEqual(self._rows()[self.dia19].name, old_name)
		self.assertFalse(frappe.db.exists("SD YRP Lot Fabric Program", old_name))

	def test_build_stores_popup_excess_for_the_next_build(self):
		self._receive()
		cloth_program.build_cloth_programs(self.lot.name, [self.selection], excess_percentage=5)
		self._assert_program(521, 344)
		self.lot.reload()
		self.assertEqual(flt(self.lot.cloth_excess_percentage), 5)
		context = cloth_program.get_cloth_program_context(self.lot.name)
		self.assertEqual(context["excess_percentage"], 5)

	def test_plan_rebuild_does_not_report_the_excess_as_drift(self):
		from essdee_yrp.fabric_plan import build_fabric_plan

		cloth_program.build_cloth_programs(self.lot.name, [self.selection], excess_percentage=10)
		self.lot.reload()
		frappe.clear_messages()
		build_fabric_plan(self.lot, self.lot.lot_fabric_details[0], raise_on_unreachable=False)
		self.assertEqual(frappe.get_message_log(), [])
		self.assertEqual(
			{dia: flt(row.weight) for dia, row in self._rows().items()}, {self.dia14: 546, self.dia19: 360}
		)

	def test_recalculate_uses_synced_excess(self):
		self._receive()
		cloth_program.build_cloth_programs(self.lot.name, [self.selection], excess_percentage=5)
		frappe.db.set_value("SD YRP Lot", self.lot.name, "cloth_excess_percentage", 7.5)
		cloth_program.recalculate_cloth_program(self.lot.name)
		self._assert_program(533, 352)
		self.lot.reload()
		self.assertEqual(flt(self.lot.cloth_excess_percentage), 7.5)

	def _add_old_fabric(self, received=0):
		old_cloth = _ensure_item("ZZ TEST Rebuild Old Cloth")
		self.lot.reload()
		self.lot.append("lot_fabric_details", {"cloth_item": old_cloth})
		self.lot.append(
			"lot_fabric_programs",
			{"cloth_item": old_cloth, "dia": self.dia14, "weight": 10, "received_weight": received},
		)
		self.lot.save(ignore_permissions=True)
		return old_cloth

	def _lot_cloths(self, table):
		return set(frappe.get_all(table, filters={"parent": self.lot.name}, pluck="cloth_item"))

	def test_rebuild_drops_fabric_the_ipd_no_longer_uses(self):
		old_cloth = self._add_old_fabric()
		cloth_program.build_cloth_programs(self.lot.name, [self.selection])
		self.assertEqual(self._lot_cloths("SD YRP Lot Fabric Detail"), {self.cloth})
		self.assertEqual(self._lot_cloths("SD YRP Lot Fabric Program"), {self.cloth})
		self.assertNotIn(old_cloth, self._lot_cloths("SD YRP Lot Fabric Step Ledger"))

	def test_recalculate_drops_fabric_the_ipd_no_longer_uses(self):
		self._add_old_fabric()
		cloth_program.recalculate_cloth_program(self.lot.name)
		self.assertEqual(self._lot_cloths("SD YRP Lot Fabric Detail"), {self.cloth})
		self.assertEqual(self._lot_cloths("SD YRP Lot Fabric Program"), {self.cloth})

	def test_rebuild_keeps_unused_fabric_with_receipts(self):
		old_cloth = self._add_old_fabric(received=5)
		cloth_program.build_cloth_programs(self.lot.name, [self.selection])
		self.assertEqual(self._lot_cloths("SD YRP Lot Fabric Detail"), {self.cloth, old_cloth})
		self.assertIn(old_cloth, self._lot_cloths("SD YRP Lot Fabric Program"))

	def test_route_additions_are_not_duplicated_on_actual_dia(self):
		self._receive()
		frappe.db.set_value(
			"SD YRP Lot",
			self.lot.name,
			"cloth_program_additions",
			frappe.as_json(
				{
					"routes": [
						{
							"cloth_item": self.cloth,
							"dia": self.dia14,
							"colour": self.white,
							"additional_weight": 4,
						}
					]
				}
			),
		)
		cloth_program.build_cloth_programs(self.lot.name, [self.selection], excess_percentage=5)
		self._assert_program(525, 344)
		frappe.db.set_value("SD YRP Lot", self.lot.name, "cloth_excess_percentage", 5)
		cloth_program.recalculate_cloth_program(self.lot.name)
		self._assert_program(525, 344)

	def test_final_pass_keeps_seeded_dia_changes_and_rows_without_reference(self):
		ref14 = self._rows()[self.dia14].reference_item_variant
		rows = [
			frappe._dict(
				name="seeded-dia-change",
				cloth_item=self.cloth,
				dia=self.actual_dia,
				reference_item_variant=ref14,
				weight=496,
			),
			frappe._dict(
				name="no-reference",
				cloth_item=self.cloth,
				dia=self.dia19,
				colour=self.white,
				reference_item_variant=None,
				weight=0,
			),
		]
		with (
			patch.object(self.lot, "save"),
			patch.object(cloth_program.attribute_db, "get_all", return_value=rows),
			patch.object(cloth_program.attribute_db, "set_value") as set_value,
		):
			cloth_program._update_cloth_program_quantities(
				self.lot,
				{self.cloth: {(self.dia14, self.white): 496, (self.dia19, self.white): 327.6}},
				10,
				{},
			)
		self.assertEqual(
			set_value.call_args_list,
			[
				call("SD YRP Lot Fabric Program", "seeded-dia-change", "weight", 546, update_modified=False),
				call("SD YRP Lot Fabric Program", "no-reference", "weight", 360, update_modified=False),
			],
		)


class TestClothProgramAddWeight(IntegrationTestCase):
	"""Add Weight totals per fabric type + colour, spread over Dias like MRP."""

	_rows = TestClothProgramRebuild._rows

	def setUp(self):
		TestClothProgramRebuild.setUp(self)
		by_type = {
			(self.cloth, self.dia14, self.white, "Main Fabric"): 496,
			(self.cloth, self.dia19, self.white, "Main Fabric"): 327.6,
		}
		self.enterContext(patch.object(fabric_program, "compute_cloth_demand", return_value=by_type))

	def _add_weight(self, weight):
		return [
			{
				"cloth_item": self.cloth,
				"fabric_type": "Main Fabric",
				"colour": self.white,
				"additional_weight": weight,
			}
		]

	def _weights(self):
		return {dia: flt(row.weight) for dia, row in self._rows().items()}

	def test_positive_add_weight_spreads_by_dia_share_and_persists(self):
		cloth_program.recalculate_cloth_program(self.lot.name, additions=self._add_weight(10))
		# 10 * 496/824 = 6.02 -> 6; 10 * 328/824 = 3.98 -> 3 + the leftover kg.
		self.assertEqual(self._weights(), {self.dia14: 502, self.dia19: 332})
		self.lot.reload()
		stored = frappe.parse_json(self.lot.cloth_program_additions)
		self.assertEqual([row["additional_weight"] for row in stored["totals"]], [10])
		self.assertEqual(sorted(row["additional_weight"] for row in stored["routes"]), [4, 6])
		cloth_program.build_cloth_programs(self.lot.name, [self.selection])
		self.assertEqual(self._weights(), {self.dia14: 502, self.dia19: 332})

	def test_negative_add_weight_reduces_by_the_same_rule(self):
		cloth_program.recalculate_cloth_program(self.lot.name, additions=self._add_weight(-10))
		self.assertEqual(self._weights(), {self.dia14: 490, self.dia19: 324})
		self.lot.reload()
		self.assertEqual(
			fabric_program.get_program_fabric_types(self.lot)[(self.cloth, self.dia19, self.white)][
				"Main Fabric"
			]["addition"],
			-4,
		)

	def test_add_weight_is_shown_on_the_program_and_print(self):
		cloth_program.recalculate_cloth_program(self.lot.name, additions=self._add_weight(-10))
		self.lot.reload()
		entry = fabric_program.fetch_fabric_program_details(self.lot)[0]
		self.assertEqual(entry["additions"], {"Main Fabric": {self.white: -10}})
		printed = get_cloth_program_print_data(self.lot.name)
		group = printed["tables"][0]["fabric_groups"][0]
		self.assertEqual((group["additions"], group["additional_total"]), ({self.white: -10}, -10))
		self.assertEqual(printed["tables"][0]["total"], 814)

	def _lot_state(self):
		return (
			frappe.db.get_value(
				"SD YRP Lot",
				self.lot.name,
				["cloth_excess_percentage", "cloth_program_additions", "modified"],
			),
			self._weights(),
		)

	def test_preview_shows_the_save_result_without_writing(self):
		before = self._lot_state()
		preview = cloth_program.get_cloth_program_preview(
			self.lot.name, excess_percentage=10, additions=self._add_weight(-10)
		)
		self.assertEqual(self._lot_state(), before)
		group = preview["tables"][0]["fabric_groups"][0]
		self.assertEqual(
			[(route["dia"], route["total"]) for route in group["routes"]],
			[("ZZ TEST 14 Dia", 540), ("ZZ TEST 19 Dia", 356)],
		)
		self.assertEqual((group["additions"], preview["extra_percentage"]), ({self.white: -10}, 10))
		self.assertEqual(preview["display_totals"]["program_weight"], 896)

		cloth_program.recalculate_cloth_program(
			self.lot.name, additions=self._add_weight(-10), excess_percentage=10
		)
		self.assertEqual(self._weights(), {self.dia14: 540, self.dia19: 356})
		self.lot.reload()
		self.assertEqual(flt(self.lot.cloth_excess_percentage), 10)

	def test_preview_defaults_to_the_saved_percentage_and_add_weight(self):
		cloth_program.recalculate_cloth_program(
			self.lot.name, additions=self._add_weight(10), excess_percentage=5
		)
		preview = cloth_program.get_cloth_program_preview(self.lot.name)
		self.assertEqual(preview["extra_percentage"], 5)
		self.assertEqual(preview["tables"][0]["fabric_groups"][0]["additions"], {self.white: 10})
		self.assertEqual(preview["display_totals"]["program_weight"], sum(self._weights().values()))

	def test_save_rejects_a_negative_percentage(self):
		with self.assertRaisesRegex(frappe.ValidationError, "negative"):
			cloth_program.recalculate_cloth_program(self.lot.name, excess_percentage=-1)

	def test_reduction_below_zero_fails_loudly(self):
		with self.assertRaisesRegex(frappe.ValidationError, "below 0"):
			cloth_program.recalculate_cloth_program(self.lot.name, additions=self._add_weight(-900))
		self.assertEqual(self._weights(), {self.dia14: 496, self.dia19: 328})

	def test_reduction_for_a_cloth_no_longer_demanded_is_ignored(self):
		additions = self._add_weight(-1)
		additions[0]["cloth_item"] = "ZZ TEST Dropped Cloth"
		cloth_program.recalculate_cloth_program(self.lot.name, additions=additions)
		self.assertEqual(self._weights(), {self.dia14: 496, self.dia19: 328})

	def test_zero_add_weight_clears_the_stored_additions(self):
		cloth_program.recalculate_cloth_program(self.lot.name, additions=self._add_weight(10))
		cloth_program.recalculate_cloth_program(self.lot.name, additions=self._add_weight(0))
		self.assertEqual(self._weights(), {self.dia14: 496, self.dia19: 328})
		self.lot.reload()
		self.assertEqual(frappe.parse_json(self.lot.cloth_program_additions)["routes"], [])

	def _cell(self, dia, weight):
		return {
			"cloth_item": self.cloth,
			"fabric_type": "Main Fabric",
			"colour": self.white,
			"dia": dia,
			"additional_weight": weight,
		}

	def _cell_edit(self, weight14, weight19):
		return {
			"totals": self._add_weight(weight14 + weight19),
			"cells": [self._cell(self.dia14, weight14), self._cell(self.dia19, weight19)],
		}

	def test_preview_shows_each_cell_addition(self):
		preview = cloth_program.get_cloth_program_preview(self.lot.name, additions=self._add_weight(10))
		group = preview["tables"][0]["fabric_groups"][0]
		self.assertEqual(
			[route["additions"] for route in group["routes"]], [{self.white: 6}, {self.white: 4}]
		)
		self.assertEqual(group["edited_colours"], [])

	def test_edited_cell_keeps_its_kg_and_persists(self):
		cloth_program.recalculate_cloth_program(self.lot.name, additions=self._cell_edit(6, 9))
		self.assertEqual(self._weights(), {self.dia14: 502, self.dia19: 337})
		self.lot.reload()
		stored = frappe.parse_json(self.lot.cloth_program_additions)
		self.assertEqual([row["additional_weight"] for row in stored["totals"]], [15])
		self.assertEqual(sorted(row["additional_weight"] for row in stored["cells"]), [6, 9])
		preview = cloth_program.get_cloth_program_preview(self.lot.name)
		group = preview["tables"][0]["fabric_groups"][0]
		self.assertEqual(
			[route["additions"] for route in group["routes"]], [{self.white: 6}, {self.white: 9}]
		)
		self.assertEqual((group["additions"], group["edited_colours"]), ({self.white: 15}, [self.white]))

	def test_build_and_recalculate_without_inputs_keep_cell_edits(self):
		cloth_program.recalculate_cloth_program(self.lot.name, additions=self._cell_edit(6, 9))
		cloth_program.recalculate_cloth_program(self.lot.name)
		self.assertEqual(self._weights(), {self.dia14: 502, self.dia19: 337})
		cloth_program.build_cloth_programs(self.lot.name, [self.selection])
		self.assertEqual(self._weights(), {self.dia14: 502, self.dia19: 337})
		self.lot.reload()
		self.assertEqual(
			fabric_program.get_program_fabric_types(self.lot)[(self.cloth, self.dia19, self.white)][
				"Main Fabric"
			]["addition"],
			9,
		)

	def test_totals_only_input_keeps_cells_when_the_colour_total_is_unchanged(self):
		cloth_program.recalculate_cloth_program(self.lot.name, additions=self._cell_edit(6, 9))
		cloth_program.recalculate_cloth_program(self.lot.name, additions=self._add_weight(15))
		self.assertEqual(self._weights(), {self.dia14: 502, self.dia19: 337})

	def test_new_colour_total_re_averages_its_cells(self):
		cloth_program.recalculate_cloth_program(self.lot.name, additions=self._cell_edit(6, 9))
		cloth_program.recalculate_cloth_program(self.lot.name, additions=self._add_weight(20))
		self.assertEqual(self._weights(), {self.dia14: 508, self.dia19: 336})
		self.lot.reload()
		self.assertEqual(frappe.parse_json(self.lot.cloth_program_additions)["cells"], [])
		cloth_program.recalculate_cloth_program(
			self.lot.name, additions={"totals": self._add_weight(10), "cells": []}
		)
		self.assertEqual(self._weights(), {self.dia14: 502, self.dia19: 332})

	def test_cell_below_zero_fails_loudly(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Add Weight -400 Kg .* below 0"):
			cloth_program.recalculate_cloth_program(self.lot.name, additions=self._cell_edit(5, -400))
		self.assertEqual(self._weights(), {self.dia14: 496, self.dia19: 328})

	def test_cell_of_a_dia_without_demand_is_dropped(self):
		additions = {
			"totals": self._add_weight(12),
			"cells": [self._cell(self.dia14, 5), self._cell(self.actual_dia, 7)],
		}
		cloth_program.recalculate_cloth_program(self.lot.name, additions=additions)
		self.assertEqual(self._weights(), {self.dia14: 501, self.dia19: 328})
		self.lot.reload()
		stored = frappe.parse_json(self.lot.cloth_program_additions)
		self.assertEqual([row["additional_weight"] for row in stored["totals"]], [5])


class TestAllocateAddedWeight(TestCase):
	def test_matches_mrp_largest_remainder_split(self):
		self.assertEqual(allocate_added_weight(10, [("14", 496), ("19", 328)]), {"14": 6, "19": 4})

	def test_ties_go_to_the_earlier_dia(self):
		self.assertEqual(allocate_added_weight(1, [("13", 5), ("14", 5)]), {"13": 1, "14": 0})

	def test_negative_total_takes_kg_off_the_same_way(self):
		self.assertEqual(allocate_added_weight(-10, [("14", 496), ("19", 328)]), {"14": -6, "19": -4})

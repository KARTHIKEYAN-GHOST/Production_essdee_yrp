import json
from collections import OrderedDict
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from essdee_yrp.api.work_order import (
	_consolidate_default_knitting_rows,
	_consolidate_fabric_rows,
	_expand_qty_rows_by_fabric_type,
)
from essdee_yrp.cloth_program_fill import fill_from_cloth_program
from essdee_yrp.dyeing_receivable_fill import fill_from_dyeing_receivables
from essdee_yrp.fabric_grn import _matching_input_sources
from essdee_yrp.fabric_source import _fill_variant_rows, get_planned_dias
from essdee_yrp.fabric_store.documents.delivery_challan import _merge_authoritative_rows
from essdee_yrp.garment_work_order import _aggregate_rows as aggregate_garment_rows
from essdee_yrp.identical_receivables import merge_work_order_receivable_rows
from essdee_yrp.item_matrix import normalize_item_matrix_row_indexes
from essdee_yrp.print_helpers import (
	enrich_fabric_print_groups,
	format_secondary_totals,
	get_secondary_total_text,
	merge_received_types,
	set_secondary_print_text,
)
from essdee_yrp.work_order_cloth_print import ClothRowResolver, build_cloth_tables


def _has_fabric_type_columns():
	return all(
		frappe.db.has_column(dt, "fabric_type")
		for dt in (
			"YRP Work Order Deliverables",
			"YRP Work Order Receivables",
			"YRP Delivery Challan Item",
			"YRP Goods Received Note Item",
		)
	)


class TestClothAccessoryLinesUnit(FrappeTestCase):
	"""Pre-migrate runnable unit tests for separate Main Fabric & cloth accessory lines."""

	def test_consolidate_fabric_rows_keeps_two_same_variant_accessories_separate_and_merges_yarn(self):
		cloth_variant = "34s Cotton-24 Dia-Greige"
		yarn_variant = "34s Yarn"

		receivables = [
			{
				"item_variant": cloth_variant,
				"qty": 50,
				"pending_quantity": 50,
				"secondary_qty": 2,
				"secondary_uom": "Roll",
				"uom": "Kg",
				"fabric_type": "Main Fabric",
				"fabric_reference_variant": "34s Cotton-24 Dia-Red",
			},
			{
				"item_variant": cloth_variant,
				"qty": 30,
				"pending_quantity": 30,
				"secondary_qty": 2,
				"secondary_uom": "Roll",
				"uom": "Kg",
				"fabric_type": "Main Fabric",
				"fabric_reference_variant": "34s Cotton-24 Dia-Navy",
			},
			{
				"item_variant": cloth_variant,
				"qty": 20,
				"pending_quantity": 20,
				"secondary_qty": 1,
				"secondary_uom": "Roll",
				"uom": "Kg",
				"fabric_type": "Folding Fabric",
				"fabric_reference_variant": "34s Cotton-24 Dia-Red",
			},
			{
				"item_variant": cloth_variant,
				"qty": 10,
				"pending_quantity": 10,
				"secondary_qty": 1,
				"secondary_uom": "Roll",
				"uom": "Kg",
				"fabric_type": "Neck Seri Fabric",
				"fabric_reference_variant": "34s Cotton-24 Dia-Red",
			},
		]
		grouped_receivables = _consolidate_default_knitting_rows(
			receivables, "YRP Work Order Receivables", supports_allocations=True
		)
		self.assertEqual(len(grouped_receivables), 3)
		by_type = {row["fabric_type"]: row for row in grouped_receivables}
		self.assertEqual(by_type["Main Fabric"]["qty"], 80)
		self.assertEqual(by_type["Main Fabric"]["secondary_qty"], 4)
		self.assertEqual(by_type["Folding Fabric"]["qty"], 20)
		self.assertEqual(by_type["Folding Fabric"]["secondary_qty"], 1)
		self.assertEqual(by_type["Neck Seri Fabric"]["qty"], 10)
		self.assertEqual(by_type["Neck Seri Fabric"]["secondary_qty"], 1)
		# Each fabric_type gets a distinct execution key
		exec_keys = {row["additional_parameters"] for row in grouped_receivables}
		self.assertEqual(len(exec_keys), 3)

		# Yarn deliverables (no fabric_type) still consolidate into ONE row across all routes
		yarn_deliverables = [
			{
				"item_variant": yarn_variant,
				"qty": 84,
				"pending_quantity": 84,
				"uom": "Kg",
				"is_calculated": 1,
				"fabric_reference_variant": "34s Cotton-24 Dia-Red",
			},
			{
				"item_variant": yarn_variant,
				"qty": 21,
				"pending_quantity": 21,
				"uom": "Kg",
				"is_calculated": 1,
				"fabric_reference_variant": "34s Cotton-24 Dia-Red",
			},
			{
				"item_variant": yarn_variant,
				"qty": 10.5,
				"pending_quantity": 10.5,
				"uom": "Kg",
				"is_calculated": 1,
				"fabric_reference_variant": "34s Cotton-24 Dia-Red",
			},
		]
		grouped_yarn = _consolidate_default_knitting_rows(
			yarn_deliverables, "YRP Work Order Deliverables", supports_allocations=True
		)
		self.assertEqual(len(grouped_yarn), 1)
		self.assertEqual(grouped_yarn[0]["qty"], 115.5)
		self.assertFalse(grouped_yarn[0].get("fabric_type"))

	def test_consolidate_fabric_rows_merges_secondary_uom_presence(self):
		rows = [
			{
				"item_variant": "34s Cotton-24 Dia-Red",
				"qty": 40,
				"pending_quantity": 40,
				"secondary_qty": 2,
				"secondary_uom": "Roll",
				"uom": "Kg",
				"fabric_type": "Main Fabric",
				"fabric_reference_variant": "R1",
			},
			{
				"item_variant": "34s Cotton-24 Dia-Red",
				"qty": 40,
				"pending_quantity": 40,
				"secondary_qty": 0,
				"uom": "Kg",
				"fabric_type": "Main Fabric",
				"fabric_reference_variant": "R2",
			},
		]
		grouped = _consolidate_fabric_rows(rows, "YRP Work Order Deliverables", supports_allocations=True)
		self.assertEqual(len(grouped), 1)
		self.assertEqual(grouped[0]["qty"], 80)
		self.assertEqual(grouped[0]["secondary_qty"], 2)
		self.assertEqual(grouped[0]["secondary_uom"], "Roll")

	def test_expand_qty_rows_and_cloth_program_fill_split_two_accessories(self):
		cloth = "34s Cotton"
		fabric_types_map = {
			(cloth, "24 Dia", "Red"): {
				"Neck Seri Fabric": {"required_weight": 10, "weight": 10, "addition": 0},
				"Folding Fabric": {"required_weight": 20, "weight": 20, "addition": 0},
				"Main Fabric": {"required_weight": 80, "weight": 80, "addition": 0},
			}
		}
		qty_rows = [
			{
				"key": "MAT-1:0",
				"out_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"in_attrs": {"Dia": "24 Dia", "Colour": "Greige"},
				"target_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"reference_item_variant": f"{cloth}-24 Dia-Red",
				"prefill": 0,
			}
		]
		_expand_qty_rows_by_fabric_type(qty_rows, cloth, fabric_types_map)
		self.assertEqual(
			[row["fabric_type"] for row in qty_rows],
			["Main Fabric", "Folding Fabric", "Neck Seri Fabric"],
		)
		self.assertEqual(
			[row["matrix_key"] for row in qty_rows],
			["MAT-1:0", "MAT-1:0", "MAT-1:0"],
		)
		self.assertEqual(len({row["key"] for row in qty_rows}), 3)

		program_rows = [
			frappe._dict(
				cloth_item=cloth,
				dia="24 Dia",
				colour="Red",
				reference_item_variant=f"{cloth}-24 Dia-Red",
				weight=110,
			)
		]
		fill_from_cloth_program(
			qty_rows,
			program_rows,
			cloth,
			dia_attribute="Dia",
			colour_attribute="Colour",
			fabric_types=fabric_types_map,
		)
		self.assertEqual(
			[(row["fabric_type"], row["prefill"]) for row in qty_rows],
			[("Main Fabric", 80.0), ("Folding Fabric", 20.0), ("Neck Seri Fabric", 10.0)],
		)

	def test_dyeing_receivable_fill_keeps_fabric_types_independent(self):
		qty_rows = [
			{
				"key": "W:0::Main Fabric",
				"fabric_type": "Main Fabric",
				"reference_item_variant": "Cloth-24-Red",
				"in_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"out_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"prefill": 0,
			},
			{
				"key": "W:0::Folding Fabric",
				"fabric_type": "Folding Fabric",
				"reference_item_variant": "Cloth-24-Red",
				"in_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"out_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"prefill": 0,
			},
			{
				"key": "W:0::Neck Seri Fabric",
				"fabric_type": "Neck Seri Fabric",
				"reference_item_variant": "Cloth-24-Red",
				"in_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"out_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"prefill": 0,
			},
		]
		receivables = {
			("Cloth-24-Red", "24 Dia", "Red", "Main Fabric"): 78.5,
			("Cloth-24-Red", "24 Dia", "Red", "Folding Fabric"): 19.5,
			("Cloth-24-Red", "24 Dia", "Red", "Neck Seri Fabric"): 9.8,
		}
		fill_from_dyeing_receivables(
			qty_rows,
			receivables,
			{"Cloth-24-Red": ("24 Dia", "Red")},
			dia_attribute="Dia",
			colour_attribute="Colour",
		)
		self.assertEqual(
			[(row["fabric_type"], row["prefill"]) for row in qty_rows],
			[("Main Fabric", 78.5), ("Folding Fabric", 19.5), ("Neck Seri Fabric", 9.8)],
		)

	def test_source_grn_fill_case_a_both_planned_24_folding_received_20(self):
		"""Case (a): Main & Folding planned 24 Dia; Main received 24 Dia (80 kg), Folding received 20 Dia (20 kg)."""
		cloth = "34s Cotton"
		v24 = f"{cloth}-24 Dia-Greige"
		v20 = f"{cloth}-20 Dia-Greige"
		qty_rows = [
			{
				"key": "M1:0::Main Fabric",
				"matrix_key": "M1:0",
				"fabric_type": "Main Fabric",
				"label": "24 Dia: Greige → Red",
				"row_label": "24 Dia",
				"in_attrs": {"Dia": "24 Dia", "Colour": "Greige"},
				"out_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"output_qty": 1,
				"input_specs": [{"item": cloth, "attrs": {"Dia": "24 Dia", "Colour": "Greige"}, "qty": 1}],
			},
			{
				"key": "M1:0::Folding Fabric",
				"matrix_key": "M1:0",
				"fabric_type": "Folding Fabric",
				"label": "24 Dia: Greige → Red",
				"row_label": "24 Dia",
				"in_attrs": {"Dia": "24 Dia", "Colour": "Greige"},
				"out_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"output_qty": 1,
				"input_specs": [{"item": cloth, "attrs": {"Dia": "24 Dia", "Colour": "Greige"}, "qty": 1}],
			},
		]
		positive = {
			(v24, "Main Fabric"): 80.0,
			(v20, "Folding Fabric"): 20.0,
		}
		variant_info = {
			v24: {"item": cloth, "attrs": {"Dia": "24 Dia", "Colour": "Greige"}},
			v20: {"item": cloth, "attrs": {"Dia": "20 Dia", "Colour": "Greige"}},
		}
		planned_dias = {(v20, "Folding Fabric"): ["24 Dia"]}
		selected = {"process_name": "Knitting", "value": "0::Knitting"}

		with patch("essdee_yrp.fabric_source.get_dia_attribute", return_value="Dia"):
			unmatched = _fill_variant_rows(
				qty_rows, positive, variant_info, "Dyeing", selected, planned_dias=planned_dias
			)

		self.assertEqual(unmatched, [])
		# Main planned 24 gets 80 kg; Folding planned 24 gets 0; ONE actual-Dia row inserted for Folding at 20 Dia
		self.assertEqual(len(qty_rows), 3)
		self.assertEqual(qty_rows[0]["fabric_type"], "Main Fabric")
		self.assertEqual(qty_rows[0]["prefill"], 80.0)
		self.assertEqual(qty_rows[0]["source_shared"], False)

		self.assertEqual(qty_rows[1]["fabric_type"], "Folding Fabric")
		self.assertEqual(qty_rows[1]["prefill"], 0)

		actual_row = qty_rows[2]
		self.assertEqual(actual_row["fabric_type"], "Folding Fabric")
		self.assertEqual(actual_row["source_item_variant"], v20)
		self.assertEqual(actual_row["out_attrs"], {"Dia": "20 Dia", "Colour": "Red"})
		self.assertEqual(actual_row["prefill"], 20.0)
		self.assertIn("20 Dia (actual, for 24 Dia)", actual_row["label"])

	def test_source_grn_fill_case_b_planned_24_main_22_folding_both_received_24_do_not_merge(self):
		"""Case (b): Main planned 24 Dia + Folding planned 22 Dia; both received 24 Dia — MUST NOT merge."""
		cloth = "34s Cotton"
		v24 = f"{cloth}-24 Dia-Greige"
		qty_rows = [
			{
				"key": "M1:0::Main Fabric",
				"matrix_key": "M1:0",
				"fabric_type": "Main Fabric",
				"label": "24 Dia: Greige → Red",
				"row_label": "24 Dia",
				"in_attrs": {"Dia": "24 Dia", "Colour": "Greige"},
				"out_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"output_qty": 1,
				"input_specs": [{"item": cloth, "attrs": {"Dia": "24 Dia", "Colour": "Greige"}, "qty": 1}],
			},
			{
				"key": "M2:0::Folding Fabric",
				"matrix_key": "M2:0",
				"fabric_type": "Folding Fabric",
				"label": "22 Dia: Greige → Red",
				"row_label": "22 Dia",
				"in_attrs": {"Dia": "22 Dia", "Colour": "Greige"},
				"out_attrs": {"Dia": "22 Dia", "Colour": "Red"},
				"output_qty": 1,
				"input_specs": [{"item": cloth, "attrs": {"Dia": "22 Dia", "Colour": "Greige"}, "qty": 1}],
			},
		]
		positive = {
			(v24, "Main Fabric"): 80.0,
			(v24, "Folding Fabric"): 20.0,
		}
		variant_info = {
			v24: {"item": cloth, "attrs": {"Dia": "24 Dia", "Colour": "Greige"}},
		}
		planned_dias = {(v24, "Folding Fabric"): ["22 Dia"]}
		selected = {"process_name": "Knitting", "value": "0::Knitting"}

		with patch("essdee_yrp.fabric_source.get_dia_attribute", return_value="Dia"):
			unmatched = _fill_variant_rows(
				qty_rows, positive, variant_info, "Dyeing", selected, planned_dias=planned_dias
			)

		self.assertEqual(unmatched, [])
		self.assertEqual(len(qty_rows), 3)
		# Main 24 Dia stays 80 kg — NEVER merged with Folding's 20 kg
		self.assertEqual(qty_rows[0]["fabric_type"], "Main Fabric")
		self.assertEqual(qty_rows[0]["prefill"], 80.0)
		self.assertEqual(qty_rows[0]["source_pool_key"], f"{v24}|Main Fabric")

		# Folding planned 22 Dia is 0, followed by actual-Dia 24 Dia row for Folding (20 kg)
		self.assertEqual(qty_rows[1]["fabric_type"], "Folding Fabric")
		self.assertEqual(qty_rows[1]["prefill"], 0)

		actual_folding = qty_rows[2]
		self.assertEqual(actual_folding["fabric_type"], "Folding Fabric")
		self.assertEqual(actual_folding["source_item_variant"], v24)
		self.assertEqual(actual_folding["out_attrs"], {"Dia": "24 Dia", "Colour": "Red"})
		self.assertEqual(actual_folding["prefill"], 20.0)
		self.assertEqual(actual_folding["source_pool_key"], f"{v24}|Folding Fabric")
		self.assertIn("24 Dia (actual, for 22 Dia)", actual_folding["label"])

	def test_source_grn_fill_legacy_rows_without_fabric_type_still_work(self):
		cloth = "34s Cotton"
		v24 = f"{cloth}-24 Dia-Greige"
		qty_rows = [
			{
				"key": "M1:0",
				"matrix_key": "M1:0",
				"fabric_type": "",
				"label": "24 Dia: Greige → Red",
				"in_attrs": {"Dia": "24 Dia", "Colour": "Greige"},
				"out_attrs": {"Dia": "24 Dia", "Colour": "Red"},
				"output_qty": 1,
				"input_specs": [{"item": cloth, "attrs": {"Dia": "24 Dia", "Colour": "Greige"}, "qty": 1}],
			},
		]
		positive = {v24: 100.0}
		variant_info = {v24: {"item": cloth, "attrs": {"Dia": "24 Dia", "Colour": "Greige"}}}
		selected = {"process_name": "Knitting", "value": "0::Knitting"}

		with patch("essdee_yrp.fabric_source.get_dia_attribute", return_value="Dia"):
			unmatched = _fill_variant_rows(qty_rows, positive, variant_info, "Dyeing", selected)

		self.assertEqual(unmatched, [])
		self.assertEqual(qty_rows[0]["prefill"], 100.0)
		self.assertEqual(qty_rows[0]["source_pool_key"], v24)

	def test_dc_merge_and_identical_receivables_keep_ref_docname_and_fabric_type_separate(self):
		variant = "34s Cotton-24 Dia-Red"
		authoritative = [
			{
				"item_variant": variant,
				"ref_doctype": "YRP Work Order Deliverables",
				"ref_docname": "WOD-MAIN",
				"row_index": "fc-0",
				"fabric_type": "Main Fabric",
				"qty": 80,
				"pending_quantity": 80,
			},
			{
				"item_variant": variant,
				"ref_doctype": "YRP Work Order Deliverables",
				"ref_docname": "WOD-FOLD",
				"row_index": "fc-1",
				"fabric_type": "Folding Fabric",
				"qty": 20,
				"pending_quantity": 20,
			},
			{
				"item_variant": variant,
				"ref_doctype": "YRP Work Order Deliverables",
				"ref_docname": "WOD-NECK",
				"row_index": "fc-2",
				"fabric_type": "Neck Seri Fabric",
				"qty": 10,
				"pending_quantity": 10,
			},
		]
		# Browser submits quantities in reversed order — ref_docname matching keeps each line exact
		browser = [
			{"item_variant": variant, "ref_docname": "WOD-NECK", "qty": 9, "secondary_qty": 1},
			{"item_variant": variant, "ref_docname": "WOD-FOLD", "qty": 18, "secondary_qty": 1},
			{"item_variant": variant, "ref_docname": "WOD-MAIN", "qty": 75, "secondary_qty": 4},
		]
		merged = _merge_authoritative_rows(authoritative, browser, quantity_field="qty")
		self.assertEqual(
			[(r["ref_docname"], r["fabric_type"], r["qty"], r["secondary_qty"]) for r in merged],
			[
				("WOD-MAIN", "Main Fabric", 75.0, 4.0),
				("WOD-FOLD", "Folding Fabric", 18.0, 1.0),
				("WOD-NECK", "Neck Seri Fabric", 9.0, 1.0),
			],
		)

		# identical_receivables must NOT merge Main + Folding + Neck Seri even on same variant
		wo_receivables = [
			frappe._dict(
				name="WOR-1",
				item_variant=variant,
				uom="Kg",
				set_combination="{}",
				cost=50,
				fabric_type="Main Fabric",
				qty=80,
				pending_quantity=80,
			),
			frappe._dict(
				name="WOR-2",
				item_variant=variant,
				uom="Kg",
				set_combination="{}",
				cost=50,
				fabric_type="Folding Fabric",
				qty=20,
				pending_quantity=20,
			),
		]
		grn_defaults = [
			frappe._dict(
				item_variant=variant,
				ref_docname="WOR-1",
				uom="Kg",
				set_combination="{}",
				received_type="Accepted",
				fabric_type="Main Fabric",
				pending_quantity=80,
			),
			frappe._dict(
				item_variant=variant,
				ref_docname="WOR-2",
				uom="Kg",
				set_combination="{}",
				received_type="Accepted",
				fabric_type="Folding Fabric",
				pending_quantity=20,
			),
		]
		fake_wo = frappe._dict(name="WO-1", receivables=wo_receivables)
		with patch("frappe.get_doc", return_value=fake_wo):
			out = merge_work_order_receivable_rows("WO-1", grn_defaults)
		self.assertEqual(len(out), 2)
		self.assertEqual([r["fabric_type"] for r in out], ["Main Fabric", "Folding Fabric"])

	def test_matching_input_sources_prefers_same_fabric_type(self):
		variant = "34s Cotton-24 Dia-Greige"
		sources = [
			{
				"row": frappe._dict(name="WOD-1", item_variant=variant, uom="Kg", idx=1, fabric_type="Main Fabric"),
				"references": {"R1"},
			},
			{
				"row": frappe._dict(name="WOD-2", item_variant=variant, uom="Kg", idx=2, fabric_type="Folding Fabric"),
				"references": {"R1"},
			},
		]
		required = {"item_variant": variant, "uom": "Kg", "reference_item_variant": "R1", "fabric_type": "Folding Fabric"}
		matched = _matching_input_sources(sources, required, frappe._dict(name="WO-1"), False)
		self.assertEqual(matched[0]["row"].name, "WOD-2")

	def test_cutting_aggregate_rows_keeps_fabric_types_separate(self):
		variant = "34s Cotton-24 Dia-Red"
		rows = [
			{"item_variant": variant, "qty": 50, "uom": "Kg", "set_combination": "{}", "fabric_type": "Main Fabric"},
			{"item_variant": variant, "qty": 30, "uom": "Kg", "set_combination": "{}", "fabric_type": "Main Fabric"},
			{"item_variant": variant, "qty": 15, "uom": "Kg", "set_combination": "{}", "fabric_type": "Folding Fabric"},
			{"item_variant": variant, "qty": 5, "uom": "Kg", "set_combination": "{}", "fabric_type": "Neck Seri Fabric"},
		]
		aggregated = aggregate_garment_rows(rows)
		self.assertEqual(len(aggregated), 3)
		self.assertEqual(
			{(r["fabric_type"], r["qty"]) for r in aggregated},
			{("Main Fabric", 80), ("Folding Fabric", 15), ("Neck Seri Fabric", 5)},
		)

	def test_wo_cloth_print_uses_stored_fabric_type_and_falls_back_for_legacy_rows(self):
		fabric_types = {
			("Cloth", "24 Dia", "Red"): {
				"Main Fabric": {"weight": 80, "addition": 0},
				"Folding Fabric": {"weight": 20, "addition": 0},
			}
		}
		resolver = ClothRowResolver(fabric_types)
		resolver.variants = {
			"Cloth-24-Red": ("Cloth", "24 Dia", "Red"),
			"Cloth-22-Red": ("Cloth", "22 Dia", "Red"),
			"Cloth-24-Navy": ("Cloth", "24 Dia", "Navy"),
		}
		# Stored fabric_type is used directly (no ratio split!) even when qty differs from MRP ratio
		typed_rows = [
			frappe._dict(
				item_variant="Cloth-24-Red", uom="Kg", qty=70, secondary_qty=4, secondary_uom="Roll",
				fabric_type="Main Fabric", fabric_reference_variant="Cloth-24-Red",
			),
			frappe._dict(
				item_variant="Cloth-22-Red", uom="Kg", qty=50, secondary_qty=3, secondary_uom="Roll",
				fabric_type="Main Fabric", fabric_reference_variant="Cloth-22-Red",
			),
			frappe._dict(
				item_variant="Cloth-24-Red", uom="Kg", qty=25, secondary_qty=2, secondary_uom="Roll",
				fabric_type="Folding Fabric", fabric_reference_variant="Cloth-24-Red",
			),
			frappe._dict(
				item_variant="Cloth-24-Navy", uom="Kg", qty=12, secondary_qty=1, secondary_uom="Roll",
				fabric_type="Neck Seri Fabric", fabric_reference_variant="Cloth-24-Navy",
			),
		]
		tables = build_cloth_tables(resolver.get_entries(typed_rows))
		self.assertEqual(len(tables), 1)
		table = tables[0]
		self.assertEqual(
			[(g["fabric_type"], g["total"], g["secondary_total"]) for g in table["fabric_groups"]],
			[
				("Main Fabric", 120.0, {"Roll": 7.0}),
				("Folding Fabric", 25.0, {"Roll": 2.0}),
				("Neck Seri Fabric", 12.0, {"Roll": 1.0}),
			],
		)
		self.assertEqual(table["total"], 157.0)
		self.assertEqual(table["secondary_total"], {"Roll": 10.0})

		# Legacy row without fabric_type keeps old ratio-estimation behavior
		legacy_rows = [
			frappe._dict(
				item_variant="Cloth-24-Red", uom="Kg", qty=100, secondary_qty=5, secondary_uom="Roll",
				fabric_reference_variant="Cloth-24-Red",
			)
		]
		legacy_tables = build_cloth_tables(resolver.get_entries(legacy_rows))
		self.assertEqual(
			[(g["fabric_type"], g["total"]) for g in legacy_tables[0]["fabric_groups"]],
			[("Main Fabric", 80.0), ("Folding Fabric", 20.0)],
		)

	def _sample_dc_items(self):
		"""Several dias/colours in Main Fabric + Folding Fabric + Neck Seri Fabric (unsorted input)."""
		raw = [
			# Put accessories out of order to verify Main Fabric first, then alphabetical accessories
			("Neck Seri Fabric", "24 Dia", "Red", 12.5, 1, "Kg", "Roll"),
			("Folding Fabric", "24 Dia", "Red", 20.0, 2, "Kg", "Roll"),
			("Main Fabric", "22 Dia", "Red", 45.0, 3, "Kg", "Roll"),
			("Main Fabric", "24 Dia", "Red", 80.0, 4, "Kg", "Roll"),
			("Folding Fabric", "22 Dia", "Navy", 15.5, 1, "Kg", "Roll"),
			("Main Fabric", "24 Dia", "Navy", 60.0, 3, "Kg", "Roll"),
			("Neck Seri Fabric", "24 Dia", "Navy", 8.0, 1, "Kg", "Roll"),
		]
		items = []
		for ft, dia, colour, qty, rolls, uom, sec_uom in raw:
			item = {
				"name": "34s Combed Cotton",
				"fabric_type": ft,
				"attributes": {"Colour": colour, "Dia": dia},
				"default_uom": uom,
				"secondary_uom": sec_uom,
				"comments": "",
				"values": {
					"default": {
						"qty": qty,
						"delivered_quantity": qty,
						"secondary_qty": rolls,
						"secondary_uom": sec_uom,
						"comments": "",
					}
				},
			}
			set_secondary_print_text(item)
			items.append(item)
		return [
			{
				"lot": "LOT-DEMO-001",
				"primary_attribute": None,
				"primary_attribute_values": [],
				"attributes": ["Colour", "Dia"],
				"items": items,
			}
		]

	def _sample_grn_items(self):
		raw = [
			("Neck Seri Fabric", "24 Dia", "Red", 12.0, 1, "Kg", "Roll", "Accepted"),
			("Folding Fabric", "24 Dia", "Red", 19.5, 2, "Kg", "Roll", "Accepted"),
			("Main Fabric", "22 Dia", "Red", 44.0, 3, "Kg", "Roll", "Accepted"),
			("Main Fabric", "24 Dia", "Red", 79.0, 4, "Kg", "Roll", "Accepted"),
			("Folding Fabric", "22 Dia", "Navy", 15.0, 1, "Kg", "Roll", "Accepted"),
			("Main Fabric", "24 Dia", "Navy", 59.5, 3, "Kg", "Roll", "Accepted"),
			("Neck Seri Fabric", "24 Dia", "Navy", 7.5, 1, "Kg", "Roll", "Accepted"),
		]
		grouped = []
		for idx, (ft, dia, colour, qty, rolls, uom, sec_uom, rtype) in enumerate(raw):
			item = {
				"name": "34s Combed Cotton",
				"fabric_type": ft,
				"row_index": f"fc-{idx}",
				"attributes": {"Colour": colour, "Dia": dia},
				"dimensions": {"received_type": rtype},
				"default_uom": uom,
				"secondary_uom": sec_uom,
				"comments": "",
				"values": {
					"default": {
						"qty": qty,
						"received": qty,
						"secondary_qty": rolls,
						"secondary_uom": sec_uom,
						"ref_docname": f"WOR-{idx}",
					}
				},
			}
			set_secondary_print_text(item)
			grouped.append(item)
		merged = merge_received_types(grouped)
		return [
			{
				"lot": "LOT-DEMO-001",
				"primary_attribute": None,
				"primary_attribute_values": [],
				"attributes": ["Colour", "Dia"],
				"items": merged,
			}
		]

	def test_dc_prints_group_by_fabric_type_with_exact_subtotals_and_overall_total(self):
		groups = self._sample_dc_items()
		enrich_fabric_print_groups(groups, mode="dc")
		group = groups[0]
		self.assertTrue(group["has_fabric_type"])

		sections = group["fabric_sections"]
		self.assertEqual(
			[s["fabric_type"] for s in sections],
			["Main Fabric", "Folding Fabric", "Neck Seri Fabric"],
		)
		self.assertEqual(
			[s["total_label"] for s in sections],
			["Main Fabric Total", "Folding Fabric Total", "Neck Seri Fabric Total"],
		)
		# Verify each group total equals the sum of its lines
		for s in sections:
			line_kg = flt(sum(item["values"]["default"]["delivered_quantity"] for item in s["items"]), 3)
			line_rolls = flt(sum(item["values"]["default"]["secondary_qty"] for item in s["items"]), 3)
			self.assertEqual(s["uom_totals"]["Kg"], line_kg)
			self.assertEqual(s["secondary_totals"]["Roll"], line_rolls)

		self.assertEqual(sections[0]["total_text"], "185 Kg")
		self.assertEqual(sections[0]["secondary_total_text"], "Roll: 10")
		self.assertEqual(sections[1]["total_text"], "35.5 Kg")
		self.assertEqual(sections[1]["secondary_total_text"], "Roll: 3")
		self.assertEqual(sections[2]["total_text"], "20.5 Kg")
		self.assertEqual(sections[2]["secondary_total_text"], "Roll: 2")

		# Verify overall total equals sum of group totals
		self.assertEqual(
			group["uom_totals"]["Kg"],
			flt(sum(s["uom_totals"]["Kg"] for s in sections), 3),
		)
		self.assertEqual(group["total_text"], "241 Kg")
		self.assertEqual(group["secondary_total_text"], "Roll: 15")

		# Render BOTH Essdee Delivery Challan (essdee_challan.html) and Essdee DC (essdee_dc.json)
		challan_html = frappe.render_template(
			'{% from "essdee_yrp/templates/print_formats/essdee_challan.html" import challan_items %}{{ challan_items(items) }}',
			{"items": groups, "get_secondary_total_text": get_secondary_total_text},
		)
		for expected in (
			"Fabric Type",
			"Main Fabric Total",
			"185 Kg",
			"Roll: 10",
			"Folding Fabric Total",
			"35.5 Kg",
			"Roll: 3",
			"Neck Seri Fabric Total",
			"20.5 Kg",
			"Roll: 2",
			"241 Kg",
			"Roll: 15",
		):
			self.assertIn(expected, challan_html)
		self.assertLess(challan_html.index("Main Fabric Total"), challan_html.index("Folding Fabric Total"))
		self.assertLess(challan_html.index("Folding Fabric Total"), challan_html.index("Neck Seri Fabric Total"))

		dc_json_path = (
			Path(frappe.get_app_path("essdee_yrp"))
			/ "essdee_yrp/print_format/essdee_dc/essdee_dc.json"
		)
		dc_fmt = json.loads(json.loads(dc_json_path.read_text())["format_data"])
		dc_template = next(b["options"] for b in dc_fmt if b.get("fieldname") == "_custom_html")
		fake_dc = frappe._dict(
			name="DC-TEST-001",
			posting_date="2026-12-23",
			process_name="Dyeing",
			vehicle_no="TN39AB1234",
			from_address_details="Factory A",
			supplier_address_details="Dyeing Unit B",
			total_value=50000,
		)
		dc_html = frappe.render_template(
			dc_template,
			{
				"doc": fake_dc,
				"get_dc_structure": lambda _name: (groups, "2026-12-30"),
				"get_created_date": lambda d: "23-12-2026",
				"get_secondary_total_text": get_secondary_total_text,
				"get_current_user_time": lambda: ["Administrator", "23-12-2026 10:00"],
			},
		)
		for expected in (
			"Fabric Type",
			"Main Fabric Total",
			"185 Kg",
			"Folding Fabric Total",
			"35.5 Kg",
			"Neck Seri Fabric Total",
			"20.5 Kg",
			"241 Kg",
			"Roll: 15",
		):
			self.assertIn(expected, dc_html)

	def test_grn_print_keeps_same_variant_accessories_separate_with_fabric_totals(self):
		groups = self._sample_grn_items()
		# Verify merge_received_types kept 24 Dia Red separate across Main, Folding, Neck Seri
		red_24 = [
			item
			for item in groups[0]["items"]
			if item["attributes"]["Dia"] == "24 Dia" and item["attributes"]["Colour"] == "Red"
		]
		self.assertEqual(len(red_24), 3)

		enrich_fabric_print_groups(groups, mode="grn")
		group = groups[0]
		sections = group["fabric_sections"]
		self.assertEqual(
			[(s["total_label"], s["total_text"], s["secondary_total_text"]) for s in sections],
			[
				("Main Fabric Total", "182.5 Kg", "Roll: 10"),
				("Folding Fabric Total", "34.5 Kg", "Roll: 3"),
				("Neck Seri Fabric Total", "19.5 Kg", "Roll: 2"),
			],
		)
		self.assertEqual(group["total_text"], "236.5 Kg")
		self.assertEqual(group["secondary_total_text"], "Roll: 15")

		grn_template = (
			Path(frappe.get_app_path("essdee_yrp"))
			/ "templates/print_formats/essdee_goods_received_note.html"
		).read_text()
		fake_grn = frappe._dict(
			name="GRN-TEST-001",
			against="YRP Work Order",
			against_id="WO-TEST-001",
			is_return=0,
			posting_date="2026-12-23",
			supplier_name="Dyeing Unit B",
			supplier_address_display="Tirupur",
			delivery_location_name="Main Store",
			delivery_address_display="Tirupur",
			vehicle_no="TN39AB1234",
			dc_no="SUP-DC-101",
			comments="",
		)
		grn_html = frappe.render_template(
			grn_template,
			{
				"doc": fake_grn,
				"get_grn_structure": lambda _name: groups,
				"get_created_date": lambda d: "23-12-2026",
				"get_dict_object": lambda d: d,
				"get_secondary_total_text": get_secondary_total_text,
				"get_current_user_time": lambda: ["Administrator", "23-12-2026 10:00"],
			},
		)
		for expected in (
			"Fabric Type",
			"Main Fabric Total",
			"182.5 Kg",
			"Roll: 10",
			"Folding Fabric Total",
			"34.5 Kg",
			"Roll: 3",
			"Neck Seri Fabric Total",
			"19.5 Kg",
			"Roll: 2",
			"236.5 Kg",
			"Roll: 15",
		):
			self.assertIn(expected, grn_html)

	def test_prints_never_add_different_uoms_together(self):
		items = [
			{
				"name": "Fabric A",
				"fabric_type": "Main Fabric",
				"attributes": {"Dia": "24 Dia"},
				"default_uom": "Kg",
				"secondary_uom": "Roll",
				"values": {"default": {"delivered_quantity": 50, "secondary_qty": 2, "secondary_uom": "Roll"}},
			},
			{
				"name": "Fabric B",
				"fabric_type": "Main Fabric",
				"attributes": {"Dia": "24 Dia"},
				"default_uom": "Mtr",
				"secondary_uom": "Bundle",
				"values": {"default": {"delivered_quantity": 100, "secondary_qty": 3, "secondary_uom": "Bundle"}},
			},
			{
				"name": "Fabric A",
				"fabric_type": "Folding Fabric",
				"attributes": {"Dia": "24 Dia"},
				"default_uom": "Kg",
				"secondary_uom": "Roll",
				"values": {"default": {"delivered_quantity": 20, "secondary_qty": 1, "secondary_uom": "Roll"}},
			},
		]
		for item in items:
			set_secondary_print_text(item)
		groups = [{"lot": "LOT-MIX", "primary_attribute": None, "primary_attribute_values": [], "attributes": ["Dia"], "items": items}]
		enrich_fabric_print_groups(groups, mode="dc")
		group = groups[0]
		main_sec, fold_sec = group["fabric_sections"]
		# Kg and Mtr stay separate (never 150!), Roll and Bundle stay separate (never 5!)
		self.assertEqual(main_sec["total_text"], "50 Kg, 100 Mtr")
		self.assertEqual(main_sec["secondary_total_text"], "Roll: 2, Bundle: 3")
		self.assertEqual(fold_sec["total_text"], "20 Kg")
		self.assertEqual(fold_sec["secondary_total_text"], "Roll: 1")
		self.assertEqual(group["total_text"], "70 Kg, 100 Mtr")
		self.assertEqual(group["secondary_total_text"], "Roll: 3, Bundle: 3")

	def test_prints_without_fabric_type_render_unchanged(self):
		"""Old documents, yarn DCs, and garment GRNs without fabric_type keep today's exact output."""
		item = {
			"name": "34s Combed Yarn",
			"fabric_type": "",
			"attributes": {},
			"default_uom": "Kg",
			"secondary_uom": "Bag",
			"values": {"default": {"delivered_quantity": 120, "secondary_qty": 2, "secondary_uom": "Bag", "comments": ""}},
		}
		set_secondary_print_text(item)
		groups = [{"lot": "LOT-OLD", "primary_attribute": None, "primary_attribute_values": [], "attributes": [], "items": [item]}]
		enrich_fabric_print_groups(groups, mode="dc")
		self.assertFalse(groups[0]["has_fabric_type"])
		self.assertEqual(groups[0]["fabric_sections"], [])

		challan_html = frappe.render_template(
			'{% from "essdee_yrp/templates/print_formats/essdee_challan.html" import challan_items %}{{ challan_items(items) }}',
			{"items": groups, "get_secondary_total_text": get_secondary_total_text},
		)
		self.assertNotIn("Fabric Type", challan_html)
		self.assertNotIn("Main Fabric Total", challan_html)
		self.assertIn("34s Combed Yarn", challan_html)
		self.assertIn("120", challan_html)

	def test_bulk_wo_dc_print_groups_by_fabric_type_with_subtotals(self):
		from essdee_yrp.bulk_work_order.prints import get_bulk_challan_print

		fake_dc = frappe._dict(
			name="DC-BULK-1",
			docstatus=1,
			posting_date="2026-12-23",
			from_location_name="Main Store",
			from_address_details="Tirupur",
			supplier_name="Dyeing Unit",
			supplier_address_details="Tirupur",
			items=[
				frappe._dict(
					item_variant="34s Cotton-24 Dia-Red",
					fabric_type="Folding Fabric",
					delivered_quantity=20,
					qty=20,
					uom="Kg",
					secondary_qty=2,
					secondary_uom="Roll",
				),
				frappe._dict(
					item_variant="34s Cotton-24 Dia-Red",
					fabric_type="Main Fabric",
					delivered_quantity=80,
					qty=80,
					uom="Kg",
					secondary_qty=4,
					secondary_uom="Roll",
				),
				frappe._dict(
					item_variant="34s Cotton-22 Dia-Red",
					fabric_type="Main Fabric",
					delivered_quantity=40,
					qty=40,
					uom="Kg",
					secondary_qty=2,
					secondary_uom="Roll",
				),
				frappe._dict(
					item_variant="34s Cotton-24 Dia-Red",
					fabric_type="Neck Seri Fabric",
					delivered_quantity=10,
					qty=10,
					uom="Kg",
					secondary_qty=1,
					secondary_uom="Roll",
				),
			],
		)
		fake_bulk = frappe._dict(
			name="BWO-1",
			process_name="Dyeing",
			source_location="Main Store",
			supplier="Dyeing Unit",
			vehicle_no="TN39AB1234",
			supplier_document_no="",
			comments="",
			lots=[frappe._dict(lot="LOT-1", delivery_challan="DC-BULK-1")],
		)
		attrs_map = {
			"34s Cotton-24 Dia-Red": {"Dia": "24 Dia", "Colour": "Red"},
			"34s Cotton-22 Dia-Red": {"Dia": "22 Dia", "Colour": "Red"},
		}
		with (
			patch("frappe.get_doc", return_value=fake_dc),
			patch("essdee_yrp.bulk_work_order.prints.get_parent_item", return_value="34s Cotton"),
			patch(
				"essdee_yrp.bulk_work_order.prints.get_attribute_details",
				return_value={"attributes": ["Dia", "Colour"], "primary_attribute": None},
			),
			patch(
				"essdee_yrp.bulk_work_order.prints.get_variant_attr_details",
				side_effect=lambda v: attrs_map[v],
			),
		):
			data = get_bulk_challan_print(fake_bulk)
			html = frappe.render_template(
				'{% from "essdee_yrp/templates/print_formats/essdee_bulk_work_order.html" import bulk_delivery_challans %}{{ bulk_delivery_challans(doc) }}',
				{
					"doc": fake_bulk,
					"get_created_date": lambda _d: "23-12-2026",
				},
			)

		self.assertTrue(data["has_fabric_type"])
		self.assertEqual(
			[(s["total_label"], dict(s["totals"]), s["secondary_total_text"]) for s in data["fabric_sections"]],
			[
				("Main Fabric Total", {"Kg": 120.0}, "Roll: 6"),
				("Folding Fabric Total", {"Kg": 20.0}, "Roll: 2"),
				("Neck Seri Fabric Total", {"Kg": 10.0}, "Roll: 1"),
			],
		)
		self.assertEqual(dict(data["totals"]), {"Kg": 150.0})
		self.assertEqual(data["secondary_total_text"], "Roll: 9")
		for expected in (
			"Fabric Type",
			"Main Fabric Total",
			"Folding Fabric Total",
			"Neck Seri Fabric Total",
			"Roll: 6",
			"Roll: 9",
		):
			self.assertIn(expected, html)


class TestClothAccessoryLinesDBIntegration(FrappeTestCase):
	"""End-to-end DB tests that require `fabric_type` columns from `bench migrate`."""

	def setUp(self):
		if not _has_fabric_type_columns():
			self.skipTest(
				"Waiting for bench migrate: custom field `fabric_type` columns are not yet present in DB."
			)
		self._tag = frappe.generate_hash(length=6)

	def _ensure_roll_uom(self):
		if not frappe.db.exists("UOM", "Roll"):
			frappe.get_doc({"doctype": "UOM", "uom_name": "Roll"}).insert(ignore_permissions=True)
		return "Roll"

	def _ensure_supplier_and_warehouse(self, name_prefix):
		supplier_name = f"{name_prefix}-{self._tag}"
		if not frappe.db.exists("Supplier", supplier_name):
			supplier_group = frappe.db.get_value("Supplier Group", {}, "name") or "All Supplier Groups"
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": supplier_name,
					"supplier_group": supplier_group,
				}
			).insert(ignore_permissions=True)
		warehouse = frappe.db.get_value("Warehouse", {"supplier": supplier_name, "is_group": 0}, "name")
		if not warehouse:
			company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.db.get_value(
				"Company", {}, "name"
			)
			parent_wh = frappe.db.get_value("Warehouse", {"is_group": 1, "company": company}, "name")
			wh_doc = frappe.get_doc(
				{
					"doctype": "Warehouse",
					"warehouse_name": f"WH-{supplier_name}",
					"company": company,
					"parent_warehouse": parent_wh,
					"supplier": supplier_name,
				}
			).insert(ignore_permissions=True)
			warehouse = wh_doc.name
		return supplier_name, warehouse

	def _ensure_approved_process_cost(self, item, process_name, supplier, lot, price):
		from frappe.model.workflow import apply_workflow

		tax_slab = frappe.db.get_value("YRP Tax Slab", {}, "name")
		pc = frappe.get_doc(
			{
				"doctype": "YRP Process Cost",
				"item": item,
				"uom": "Kg",
				"from_date": frappe.utils.nowdate(),
				"supplier": supplier,
				"process_name": process_name,
				"lot": lot,
				"tax_slab": tax_slab,
				"depends_on_attribute": 0,
				"process_cost_values": [{"min_order_qty": 0, "price": price}],
			}
		).insert(ignore_permissions=True)
		apply_workflow(pc, "Submit")
		pc.reload()
		apply_workflow(pc, "Approve")
		pc.reload()
		return pc

	def _setup_cloth_scenario(self, demand_by_fabric_type, *, include_dia22=False):
		from essdee_yrp.api import cloth_program
		from essdee_yrp.api.cloth_program import build_cloth_programs
		from essdee_yrp.api.test_cloth_program import (
			_ensure_iav,
			_ensure_item,
			_ensure_process,
			_reset_cpd,
		)
		from essdee_yrp.api.test_work_order import (
			_ensure_address,
			_ensure_attributed_item,
			_ensure_default_received_type,
		)

		self._ensure_roll_uom()
		_ensure_default_received_type()
		received_type = frappe.db.get_single_value("YRP Stock Settings", "default_received_type")

		dia24 = _ensure_iav("Dia", f"_Test 24 Dia Acc {self._tag}")
		dia20 = _ensure_iav("Dia", f"_Test 20 Dia Acc {self._tag}")
		dia22 = _ensure_iav("Dia", f"_Test 22 Dia Acc {self._tag}")
		greige = _ensure_iav("Colour", f"_Test Greige Acc {self._tag}")
		red = _ensure_iav("Colour", f"_Test Red Acc {self._tag}")

		yarn = _ensure_item(f"_Test Yarn Acc {self._tag}")
		cloth = _ensure_attributed_item(f"_Test Cloth Acc {self._tag}", ["Dia", "Colour"])
		cloth_doc = frappe.get_doc("Item", cloth)
		cloth_doc.is_cloth_item = 1
		if not cloth_doc.get("yarn_ratio_details"):
			cloth_doc.append("yarn_ratio_details", {"yarn_item": yarn, "ratio": 100})
		if not any(r.uom == "Roll" for r in cloth_doc.get("secondary_uoms") or []):
			cloth_doc.append("secondary_uoms", {"uom": "Roll", "is_default": 1, "is_mandatory": 0})
		cloth_doc.save(ignore_permissions=True)
		_reset_cpd(cloth)

		k_proc = _ensure_process(f"_Test Knit Acc {self._tag}", is_item_conversion=1)
		d_proc = _ensure_process(f"_Test Dye Acc {self._tag}")
		w_proc = _ensure_process(f"_Test Wash Acc {self._tag}")
		for p in (k_proc, d_proc, w_proc):
			frappe.db.set_value("YRP Process", p, "is_cloth_process", 1)
		old_k = frappe.db.get_single_value("SD YRP IPD Settings", "default_knitting_process")
		old_d = frappe.db.get_single_value("SD YRP IPD Settings", "default_dyeing_process")
		frappe.db.set_single_value("SD YRP IPD Settings", "default_knitting_process", k_proc)
		frappe.db.set_single_value("SD YRP IPD Settings", "default_dyeing_process", d_proc)
		self.addCleanup(frappe.db.set_single_value, "SD YRP IPD Settings", "default_knitting_process", old_k)
		self.addCleanup(frappe.db.set_single_value, "SD YRP IPD Settings", "default_dyeing_process", old_d)

		lot = frappe.get_doc(
			{"doctype": "SD YRP Lot", "lot_name": f"_Test Acc Lot {self._tag}"}
		).insert(ignore_permissions=True)

		# Map demand_by_fabric_type keys using our freshly created cloth/dias/red
		resolved_by_ft = {}
		resolved_total = {}
		dia_map = {"24": dia24, "22": dia22, "20": dia20}
		for (dia_key, ft), kg in demand_by_fabric_type.items():
			dia_val = dia_map[dia_key]
			resolved_by_ft[(cloth, dia_val, red, ft)] = kg
			resolved_total[(cloth, dia_val, red)] = resolved_total.get((cloth, dia_val, red), 0) + kg

		selection = {
			"cloth_item": cloth,
			"yarn_item": yarn,
			"knitting_process": k_proc,
			"dyeing_process": d_proc,
			"compacting_process": w_proc,
			"cloth_per_kg_yarn": 1.0,
			"greige_colour": greige,
		}
		with patch.object(cloth_program, "compute_cloth_demand", return_value=resolved_total):
			build_cloth_programs(lot.name, [selection])
		lot.reload()

		ipd_name = frappe.db.get_value(
			"SD YRP Lot Fabric Detail", {"parent": lot.name, "cloth_item": cloth}, "production_detail"
		)
		ipd = frappe.get_doc("YRP Item Production Detail", ipd_name)
		# Make Washing an identity stage after Dyeing
		has_wash = any(r.fabric_process == w_proc for r in ipd.get("fabric_processes") or [])
		if not has_wash:
			ipd.append(
				"fabric_processes",
				{
					"sequence": 30,
					"fabric_process": w_proc,
					"input_item": cloth,
					"output_item": cloth,
					"quantity_ratio": 1,
				},
			)
			frappe.db.set_value(
				"YRP Item Production Detail", ipd.name, "approval_status", "Not Approved", update_modified=False
			)
			ipd.save(ignore_permissions=True)

		store_sup, store_wh = self._ensure_supplier_and_warehouse("_Test Store Acc")
		knit_sup, knit_wh = self._ensure_supplier_and_warehouse("_Test Knitter Acc")
		dye_sup, dye_wh = self._ensure_supplier_and_warehouse("_Test Dyer Acc")
		addr = _ensure_address(f"_Test Addr Acc {self._tag}")

		self._ensure_approved_process_cost(cloth, k_proc, knit_sup, lot.name, 30.0)
		self._ensure_approved_process_cost(cloth, d_proc, dye_sup, lot.name, 40.0)
		self._ensure_approved_process_cost(cloth, w_proc, dye_sup, lot.name, 15.0)

		# Put yarn stock into store_wh with non-zero valuation rate
		se = frappe.get_doc(
			{
				"doctype": "YRP Stock Entry",
				"purpose": "Material Receipt",
				"posting_date": frappe.utils.nowdate(),
				"posting_time": "00:01:00",
				"to_warehouse": store_wh,
				"items": [
					{
						"item": yarn,
						"qty": 500,
						"uom": "Kg",
						"conversion_factor": 1,
						"rate": 250.0,
						"lot": lot.name,
						"received_type": received_type,
					}
				],
			}
		).insert(ignore_permissions=True)
		se.submit()

		return frappe._dict(
			lot=lot,
			ipd=ipd,
			cloth=cloth,
			yarn=yarn,
			dia24=dia24,
			dia22=dia22,
			dia20=dia20,
			greige=greige,
			red=red,
			k_proc=k_proc,
			d_proc=d_proc,
			w_proc=w_proc,
			received_type=received_type,
			store_sup=store_sup,
			store_wh=store_wh,
			knit_sup=knit_sup,
			knit_wh=knit_wh,
			dye_sup=dye_sup,
			dye_wh=dye_wh,
			addr=addr,
			demand_by_ft=resolved_by_ft,
		)

	def _make_wo(self, s, process_name, supplier):
		return frappe.get_doc(
			{
				"doctype": "YRP Work Order",
				"wo_date": frappe.utils.nowdate(),
				"process_name": process_name,
				"item": s.cloth,
				"lot": s.lot.name,
				"supplier": supplier,
				"delivery_location": s.store_sup,
				"planned_start_date": frappe.utils.nowdate(),
				"planned_end_date": frappe.utils.nowdate(),
				"expected_delivery_date": frappe.utils.nowdate(),
				"supplier_address": s.addr,
				"delivery_address": s.addr,
			}
		).insert(ignore_permissions=True)

	def _make_dc_from_wo(self, wo, s, to_wh, qty_by_ref=None, sec_by_ref=None):
		from essdee_yrp.work_order_actions import get_delivery_challan_defaults

		defaults = get_delivery_challan_defaults(wo.name)
		dc = frappe.new_doc("YRP Delivery Challan")
		dc.work_order = wo.name
		dc.lot = wo.lot
		dc.posting_date = frappe.utils.nowdate()
		dc.posting_time = "10:00:00"
		dc.from_location = s.store_sup
		dc.from_warehouse = s.store_wh
		dc.supplier = wo.supplier
		dc.to_warehouse = to_wh
		dc.from_address = s.addr
		dc.supplier_address = s.addr
		for row in defaults["items"]:
			ref = row.get("ref_docname")
			qty = qty_by_ref[ref] if qty_by_ref and ref in qty_by_ref else flt(row.get("pending_quantity"))
			if qty <= 0:
				continue
			item_row = dict(row)
			item_row["delivered_quantity"] = qty
			item_row["qty"] = qty
			item_row["lot"] = wo.lot
			item_row["received_type"] = item_row.get("received_type") or s.received_type
			if sec_by_ref and ref in sec_by_ref:
				item_row["secondary_qty"] = sec_by_ref[ref]
				item_row["secondary_uom"] = "Roll"
			dc.append("items", item_row)
		dc.insert(ignore_permissions=True)
		return dc, defaults

	def _make_grn_from_wo(self, wo, s, qty_by_ref, *, sec_by_ref=None, variant_by_ref=None, posting_time="12:00:00"):
		from essdee_yrp.work_order_actions import get_goods_received_note_defaults

		defaults = get_goods_received_note_defaults(wo.name)
		grn = frappe.new_doc("YRP Goods Received Note")
		grn.against = "YRP Work Order"
		grn.against_id = wo.name
		grn.lot = wo.lot
		grn.posting_date = frappe.utils.nowdate()
		grn.posting_time = posting_time
		grn.delivery_date = frappe.utils.nowdate()
		grn.supplier = wo.supplier
		grn.delivery_location = s.store_sup
		grn.to_warehouse = s.store_wh
		grn.supplier_address = s.addr
		grn.delivery_address = s.addr
		grn.supplier_document_no = f"SUP-DC-{self._tag}-{posting_time.replace(':', '')}"
		for row in defaults["items"]:
			ref = row.get("ref_docname")
			if ref not in qty_by_ref or flt(qty_by_ref[ref]) <= 0:
				continue
			qty = flt(qty_by_ref[ref])
			item_row = dict(row)
			item_row["quantity"] = qty
			item_row["stock_qty"] = qty
			item_row["lot"] = wo.lot
			item_row["received_type"] = s.received_type
			if variant_by_ref and ref in variant_by_ref:
				item_row["item_variant"] = variant_by_ref[ref]
			if sec_by_ref and ref in sec_by_ref:
				item_row["secondary_qty"] = sec_by_ref[ref]
				item_row["secondary_uom"] = "Roll"
			grn.append("items", item_row)
		grn.insert(ignore_permissions=True)
		return grn, defaults

	def test_db_work_order_dc_grn_pending_over_receipt_and_cancel(self):
		"""Real DB round-trip: Main + Folding + Neck Seri on SAME variant across Knitting -> Dyeing -> Washing, partial & over-receipt GRNs, DC & GRN cancel, stock ledger balance/valuation, and prints."""
		from essdee_yrp.api.work_order import (
			_resolve_variant,
			calculate_fabric_deliverables,
			get_fabric_deliverable_context,
		)
		from essdee_yrp.print_helpers import get_dc_structure, get_grn_structure
		from essdee_yrp.work_order_cloth_print import get_work_order_cloth_program

		s = self._setup_cloth_scenario(
			{
				("24", "Main Fabric"): 80.0,
				("24", "Folding Fabric"): 20.0,
				("24", "Neck Seri Fabric"): 10.0,
			}
		)

		def _fake_demand(lot_name, apply_allowance=False, by_fabric_type=False):
			if by_fabric_type:
				return dict(s.demand_by_ft)
			totals = {}
			for (c, d, col, _ft), kg in s.demand_by_ft.items():
				totals[(c, d, col)] = totals.get((c, d, col), 0) + kg
			return totals

		with patch("essdee_yrp.fabric_program.compute_cloth_demand", side_effect=_fake_demand):
			# 1. KNITTING WO: Calculate popup splits into 3 fabric types, yarn stays consolidated
			knit_wo = self._make_wo(s, s.k_proc, s.knit_sup)
			knit_ctx = get_fabric_deliverable_context(knit_wo.name)
			knit_fabric = knit_ctx["rows"][0]
			self.assertEqual(
				[(r["fabric_type"], flt(r["prefill"])) for r in knit_fabric["qty_rows"]],
				[("Main Fabric", 80.0), ("Folding Fabric", 20.0), ("Neck Seri Fabric", 10.0)],
			)
			rolls_map = {"Main Fabric": 4, "Folding Fabric": 2, "Neck Seri Fabric": 1}
			calculate_fabric_deliverables(
				knit_wo.name,
				[
					{
						"fabric_row": knit_fabric["fabric_row"],
						"colour": s.greige,
						"entries": [
							{
								"key": r["key"],
								"matrix_key": r["matrix_key"],
								"fabric_type": r["fabric_type"],
								"qty": flt(r["prefill"]),
								"secondary_qty": rolls_map[r["fabric_type"]],
								"secondary_uom": "Roll",
							}
							for r in knit_fabric["qty_rows"]
						],
					}
				],
			)
			knit_wo.reload()
			# Yarn deliverable is consolidated (1 row, blank fabric_type)
			self.assertEqual(len(knit_wo.deliverables), 1)
			self.assertFalse(knit_wo.deliverables[0].fabric_type)
			self.assertAlmostEqual(flt(knit_wo.deliverables[0].qty), 110.0, places=3)

			# Cloth receivables: 3 separate rows on the EXACT same variant with distinct row_index
			self.assertEqual(len(knit_wo.receivables), 3)
			greige_v24 = _resolve_variant(s.cloth, {"Dia": s.dia24, "Colour": s.greige})
			self.assertEqual({r.item_variant for r in knit_wo.receivables}, {greige_v24})
			self.assertEqual(
				[(r.fabric_type, flt(r.qty), flt(r.secondary_qty)) for r in knit_wo.receivables],
				[("Main Fabric", 80.0, 4.0), ("Folding Fabric", 20.0, 2.0), ("Neck Seri Fabric", 10.0, 1.0)],
			)
			self.assertEqual(len({r.row_index for r in knit_wo.receivables}), 3)
			knit_wo.submit()

			# 2. KNITTING DC: submit + cancel + re-submit yarn (extra yarn for over-receipt test)
			knit_dc1, _ = self._make_dc_from_wo(knit_wo, s, s.knit_wh)
			knit_dc1.submit()
			knit_wo.reload()
			self.assertAlmostEqual(flt(knit_wo.deliverables[0].pending_quantity), 0.0, places=3)
			knit_dc1.cancel()
			knit_wo.reload()
			self.assertAlmostEqual(flt(knit_wo.deliverables[0].pending_quantity), 110.0, places=3)

			# Issue 120 kg yarn so over-receipt of 5 kg has supplier yarn stock
			knit_dc2, _ = self._make_dc_from_wo(
				knit_wo, s, s.knit_wh, qty_by_ref={knit_wo.deliverables[0].name: 120.0}
			)
			knit_dc2.submit()

			# 3. KNITTING GRN #1 (partial) + GRN #2 (over-receipt on Folding ONLY) + GRN #2 cancel
			knit_wo.reload()
			rec_by_ft = {r.fabric_type: r.name for r in knit_wo.receivables}
			grn1, grn_defaults = self._make_grn_from_wo(
				knit_wo,
				s,
				{
					rec_by_ft["Main Fabric"]: 50.0,
					rec_by_ft["Folding Fabric"]: 10.0,
					rec_by_ft["Neck Seri Fabric"]: 10.0,
				},
				sec_by_ref={
					rec_by_ft["Main Fabric"]: 2,
					rec_by_ft["Folding Fabric"]: 1,
					rec_by_ft["Neck Seri Fabric"]: 1,
				},
				posting_time="11:00:00",
			)
			self.assertEqual(
				[r.get("fabric_type") for r in grn_defaults["items"]],
				["Main Fabric", "Folding Fabric", "Neck Seri Fabric"],
			)
			grn1.submit()
			knit_wo.reload()
			pending_after_grn1 = {r.fabric_type: flt(r.pending_quantity) for r in knit_wo.receivables}
			self.assertEqual(
				pending_after_grn1,
				{"Main Fabric": 30.0, "Folding Fabric": 10.0, "Neck Seri Fabric": 0.0},
			)

			# GRN #2: Main 30 (exact remaining) + Folding 15 (over-receipt by 5 kg!)
			grn2, _ = self._make_grn_from_wo(
				knit_wo,
				s,
				{
					rec_by_ft["Main Fabric"]: 30.0,
					rec_by_ft["Folding Fabric"]: 15.0,
				},
				sec_by_ref={
					rec_by_ft["Main Fabric"]: 2,
					rec_by_ft["Folding Fabric"]: 1,
				},
				posting_time="12:00:00",
			)
			grn2.submit()
			knit_wo.reload()
			pending_after_grn2 = {r.fabric_type: flt(r.pending_quantity) for r in knit_wo.receivables}
			self.assertEqual(pending_after_grn2["Main Fabric"], 0.0)
			self.assertEqual(pending_after_grn2["Neck Seri Fabric"], 0.0)
			self.assertLessEqual(pending_after_grn2["Folding Fabric"], 0.0)

			# Stock Ledger verification: NO fabric_type dimension, ONE combined balance = sum of lines (115 kg)
			self.assertFalse(frappe.db.has_column("YRP Stock Ledger Entry", "fabric_type"))
			sle_rows = frappe.get_all(
				"YRP Stock Ledger Entry",
				filters={
					"item": greige_v24,
					"warehouse": s.store_wh,
					"lot": s.lot.name,
					"received_type": s.received_type,
					"is_cancelled": 0,
				},
				fields=["qty", "rate", "voucher_no"],
			)
			self.assertAlmostEqual(sum(flt(r.qty) for r in sle_rows), 115.0, places=3)
			# Each GRN merges its separate same-variant lines into ONE SLE entry with unchanged valuation
			by_voucher = {r.voucher_no: r for r in sle_rows}
			self.assertEqual(len(sle_rows), 2)
			self.assertAlmostEqual(flt(by_voucher[grn1.name].qty), 70.0, places=3)
			self.assertAlmostEqual(flt(by_voucher[grn1.name].rate), 280.0, places=2)
			self.assertAlmostEqual(flt(by_voucher[grn2.name].qty), 45.0, places=3)
			self.assertGreater(flt(by_voucher[grn2.name].rate), 0)

			# Cancel GRN #2 -> pending restored on Main (30) and Folding (10), Neck Seri stays 0
			grn2.cancel()
			knit_wo.reload()
			pending_after_cancel = {r.fabric_type: flt(r.pending_quantity) for r in knit_wo.receivables}
			self.assertEqual(
				pending_after_cancel,
				{"Main Fabric": 30.0, "Folding Fabric": 10.0, "Neck Seri Fabric": 0.0},
			)

			# Finish Knitting cleanly with GRN #3 (Main 30, Folding 10 -> totals 80 / 20 / 10)
			grn3, _ = self._make_grn_from_wo(
				knit_wo,
				s,
				{
					rec_by_ft["Main Fabric"]: 30.0,
					rec_by_ft["Folding Fabric"]: 10.0,
				},
				sec_by_ref={
					rec_by_ft["Main Fabric"]: 2,
					rec_by_ft["Folding Fabric"]: 1,
				},
				posting_time="13:00:00",
			)
			grn3.submit()

			# 4. DYEING WO -> DYEING DC (with partial + cancel + full) -> DYEING GRN -> WASHING WO
			dye_wo = self._make_wo(s, s.d_proc, s.dye_sup)
			dye_ctx = get_fabric_deliverable_context(dye_wo.name)
			dye_fabric = dye_ctx["rows"][0]
			self.assertEqual(
				[(r["fabric_type"], flt(r["prefill"])) for r in dye_fabric["qty_rows"]],
				[("Main Fabric", 80.0), ("Folding Fabric", 20.0), ("Neck Seri Fabric", 10.0)],
			)
			calculate_fabric_deliverables(
				dye_wo.name,
				[
					{
						"fabric_row": dye_fabric["fabric_row"],
						"entries": [
							{
								"key": r["key"],
								"matrix_key": r["matrix_key"],
								"fabric_type": r["fabric_type"],
								"out_attrs": r["out_attrs"],
								"qty": flt(r["prefill"]),
								"secondary_qty": rolls_map[r["fabric_type"]],
								"secondary_uom": "Roll",
							}
							for r in dye_fabric["qty_rows"]
						],
					}
				],
				source_process=dye_ctx["source_process"]["value"],
			)
			dye_wo.reload()
			self.assertEqual(len(dye_wo.deliverables), 3)
			self.assertEqual(len(dye_wo.receivables), 3)
			self.assertEqual(
				[(r.fabric_type, flt(r.qty)) for r in dye_wo.deliverables],
				[("Main Fabric", 80.0), ("Folding Fabric", 20.0), ("Neck Seri Fabric", 10.0)],
			)
			self.assertEqual(len({r.row_index for r in dye_wo.deliverables}), 3)
			self.assertEqual(len({r.row_index for r in dye_wo.receivables}), 3)
			dye_wo.submit()

			# Partial Dyeing DC + Cancel: pending restored per exact fabric_type line
			del_by_ft = {r.fabric_type: r.name for r in dye_wo.deliverables}
			dye_dc_partial, dc_defaults = self._make_dc_from_wo(
				dye_wo,
				s,
				s.dye_wh,
				qty_by_ref={
					del_by_ft["Main Fabric"]: 60.0,
					del_by_ft["Folding Fabric"]: 20.0,
					del_by_ft["Neck Seri Fabric"]: 4.0,
				},
				sec_by_ref={
					del_by_ft["Main Fabric"]: 3,
					del_by_ft["Folding Fabric"]: 2,
					del_by_ft["Neck Seri Fabric"]: 1,
				},
			)
			self.assertEqual(
				[r.get("fabric_type") for r in dc_defaults["items"]],
				["Main Fabric", "Folding Fabric", "Neck Seri Fabric"],
			)
			dye_dc_partial.submit()
			dye_wo.reload()
			self.assertEqual(
				{r.fabric_type: flt(r.pending_quantity) for r in dye_wo.deliverables},
				{"Main Fabric": 20.0, "Folding Fabric": 0.0, "Neck Seri Fabric": 6.0},
			)
			dye_dc_partial.cancel()
			dye_wo.reload()
			self.assertEqual(
				{r.fabric_type: flt(r.pending_quantity) for r in dye_wo.deliverables},
				{"Main Fabric": 80.0, "Folding Fabric": 20.0, "Neck Seri Fabric": 10.0},
			)

			# Full Dyeing DC + Dyeing GRN
			dye_dc, _ = self._make_dc_from_wo(
				dye_wo,
				s,
				s.dye_wh,
				sec_by_ref={
					del_by_ft["Main Fabric"]: 4,
					del_by_ft["Folding Fabric"]: 2,
					del_by_ft["Neck Seri Fabric"]: 1,
				},
			)
			dye_dc.submit()

			dye_rec_by_ft = {r.fabric_type: r.name for r in dye_wo.receivables}
			dye_grn, _ = self._make_grn_from_wo(
				dye_wo,
				s,
				{
					dye_rec_by_ft["Main Fabric"]: 80.0,
					dye_rec_by_ft["Folding Fabric"]: 20.0,
					dye_rec_by_ft["Neck Seri Fabric"]: 10.0,
				},
				sec_by_ref={
					dye_rec_by_ft["Main Fabric"]: 4,
					dye_rec_by_ft["Folding Fabric"]: 2,
					dye_rec_by_ft["Neck Seri Fabric"]: 1,
				},
				posting_time="15:00:00",
			)
			dye_grn.submit()

			# 5. Prints on real DB docs (WO, DC, GRN)
			wo_print = get_work_order_cloth_program(dye_wo, "receivables")
			self.assertEqual(
				[(g["fabric_type"], flt(g["total"])) for g in wo_print["tables"][0]["fabric_groups"]],
				[("Main Fabric", 80.0), ("Folding Fabric", 20.0), ("Neck Seri Fabric", 10.0)],
			)
			dc_groups, _ = get_dc_structure(dye_dc.name)
			self.assertTrue(dc_groups[0]["has_fabric_type"])
			self.assertEqual(
				[(sec["total_label"], sec["total_text"], sec["secondary_total_text"]) for sec in dc_groups[0]["fabric_sections"]],
				[
					("Main Fabric Total", "80 Kg", "Roll: 4"),
					("Folding Fabric Total", "20 Kg", "Roll: 2"),
					("Neck Seri Fabric Total", "10 Kg", "Roll: 1"),
				],
			)
			self.assertEqual(dc_groups[0]["total_text"], "110 Kg")
			self.assertEqual(dc_groups[0]["secondary_total_text"], "Roll: 7")

			grn_groups = get_grn_structure(dye_grn.name)
			self.assertTrue(grn_groups[0]["has_fabric_type"])
			self.assertEqual(
				[(sec["total_label"], sec["total_text"], sec["secondary_total_text"]) for sec in grn_groups[0]["fabric_sections"]],
				[
					("Main Fabric Total", "80 Kg", "Roll: 4"),
					("Folding Fabric Total", "20 Kg", "Roll: 2"),
					("Neck Seri Fabric Total", "10 Kg", "Roll: 1"),
				],
			)
			self.assertEqual(grn_groups[0]["total_text"], "110 Kg")
			self.assertEqual(grn_groups[0]["secondary_total_text"], "Roll: 7")

			# 6. Washing WO carries fabric_type forward from Dyeing GRNs
			wash_wo = self._make_wo(s, s.w_proc, s.dye_sup)
			wash_ctx = get_fabric_deliverable_context(wash_wo.name)
			wash_rows = [
				r for r in wash_ctx["rows"][0]["qty_rows"] if (r.get("out_attrs") or {}).get("Colour") == s.red
			]
			self.assertEqual(
				[(r["fabric_type"], flt(r["prefill"])) for r in wash_rows],
				[("Main Fabric", 80.0), ("Folding Fabric", 20.0), ("Neck Seri Fabric", 10.0)],
			)

	def test_db_actual_dia_case_a_and_case_b_carry_forward_to_dyeing(self):
		"""Real DB Knitting GRN actual-Dia Case (a) and Case (b) carry forward to Dyeing without merging."""
		from essdee_yrp.api.work_order import (
			_resolve_variant,
			calculate_fabric_deliverables,
			get_fabric_deliverable_context,
		)

		# --- Case (a): Main planned 24 + Folding planned 24; Folding received 20 Dia ---
		s_a = self._setup_cloth_scenario(
			{
				("24", "Main Fabric"): 80.0,
				("24", "Folding Fabric"): 20.0,
			}
		)

		def _demand_a(lot_name, apply_allowance=False, by_fabric_type=False):
			if by_fabric_type:
				return dict(s_a.demand_by_ft)
			return {(s_a.cloth, s_a.dia24, s_a.red): 100.0}

		with patch("essdee_yrp.fabric_program.compute_cloth_demand", side_effect=_demand_a):
			knit_a = self._make_wo(s_a, s_a.k_proc, s_a.knit_sup)
			kctx_a = get_fabric_deliverable_context(knit_a.name)
			kf_a = kctx_a["rows"][0]
			calculate_fabric_deliverables(
				knit_a.name,
				[
					{
						"fabric_row": kf_a["fabric_row"],
						"colour": s_a.greige,
						"entries": [
							{
								"key": r["key"],
								"matrix_key": r["matrix_key"],
								"fabric_type": r["fabric_type"],
								"qty": flt(r["prefill"]),
							}
							for r in kf_a["qty_rows"]
						],
					}
				],
			)
			knit_a.reload()
			knit_a.submit()
			dc_a, _ = self._make_dc_from_wo(knit_a, s_a, s_a.knit_wh)
			dc_a.submit()

			rec_a = {r.fabric_type: r.name for r in knit_a.receivables}
			greige_20 = _resolve_variant(s_a.cloth, {"Dia": s_a.dia20, "Colour": s_a.greige})
			grn_a, _ = self._make_grn_from_wo(
				knit_a,
				s_a,
				{rec_a["Main Fabric"]: 80.0, rec_a["Folding Fabric"]: 20.0},
				variant_by_ref={rec_a["Folding Fabric"]: greige_20},
			)
			grn_a.submit()
			grn_a.reload()
			self.assertEqual(
				[(r.fabric_type, r.item_variant, flt(r.quantity)) for r in grn_a.items],
				[
					("Main Fabric", _resolve_variant(s_a.cloth, {"Dia": s_a.dia24, "Colour": s_a.greige}), 80.0),
					("Folding Fabric", greige_20, 20.0),
				],
			)

			dye_a = self._make_wo(s_a, s_a.d_proc, s_a.dye_sup)
			dctx_a = get_fabric_deliverable_context(dye_a.name)
			df_a = dctx_a["rows"][0]
			rows_a = df_a["qty_rows"]
			main_a = next(r for r in rows_a if r["fabric_type"] == "Main Fabric" and not r.get("source_item_variant"))
			fold_actual_a = next(
				r for r in rows_a if r["fabric_type"] == "Folding Fabric" and r.get("source_item_variant") == greige_20
			)
			self.assertEqual(flt(main_a["prefill"]), 80.0)
			self.assertEqual(flt(fold_actual_a["prefill"]), 20.0)
			self.assertIn(f"{s_a.dia20} (actual, for {s_a.dia24})", fold_actual_a["label"])

			calculate_fabric_deliverables(
				dye_a.name,
				[
					{
						"fabric_row": df_a["fabric_row"],
						"entries": [
							{
								"key": r["key"],
								"matrix_key": r["matrix_key"],
								"fabric_type": r["fabric_type"],
								"out_attrs": r["out_attrs"],
								"source_item_variant": r.get("source_item_variant"),
								"qty": flt(r["prefill"]),
							}
							for r in (main_a, fold_actual_a)
						],
					}
				],
				source_process=dctx_a["source_process"]["value"],
			)
			dye_a.reload()
			self.assertEqual(
				{(r.fabric_type, r.item_variant, flt(r.qty)) for r in dye_a.receivables},
				{
					("Main Fabric", _resolve_variant(s_a.cloth, {"Dia": s_a.dia24, "Colour": s_a.red}), 80.0),
					("Folding Fabric", _resolve_variant(s_a.cloth, {"Dia": s_a.dia20, "Colour": s_a.red}), 20.0),
				},
			)

		# --- Case (b): Main planned 24 + Folding planned 22; BOTH received 24 Dia (must NOT merge) ---
		self._tag = frappe.generate_hash(length=6)
		s_b = self._setup_cloth_scenario(
			{
				("24", "Main Fabric"): 80.0,
				("22", "Folding Fabric"): 20.0,
			},
			include_dia22=True,
		)

		def _demand_b(lot_name, apply_allowance=False, by_fabric_type=False):
			if by_fabric_type:
				return dict(s_b.demand_by_ft)
			return {
				(s_b.cloth, s_b.dia24, s_b.red): 80.0,
				(s_b.cloth, s_b.dia22, s_b.red): 20.0,
			}

		with patch("essdee_yrp.fabric_program.compute_cloth_demand", side_effect=_demand_b):
			knit_b = self._make_wo(s_b, s_b.k_proc, s_b.knit_sup)
			kctx_b = get_fabric_deliverable_context(knit_b.name)
			kf_b = kctx_b["rows"][0]
			calculate_fabric_deliverables(
				knit_b.name,
				[
					{
						"fabric_row": kf_b["fabric_row"],
						"colour": s_b.greige,
						"entries": [
							{
								"key": r["key"],
								"matrix_key": r["matrix_key"],
								"fabric_type": r["fabric_type"],
								"qty": flt(r["prefill"]),
							}
							for r in kf_b["qty_rows"]
						],
					}
				],
			)
			knit_b.reload()
			knit_b.submit()
			dc_b, _ = self._make_dc_from_wo(knit_b, s_b, s_b.knit_wh)
			dc_b.submit()

			rec_b = {r.fabric_type: r.name for r in knit_b.receivables}
			greige_24_b = _resolve_variant(s_b.cloth, {"Dia": s_b.dia24, "Colour": s_b.greige})
			grn_b, _ = self._make_grn_from_wo(
				knit_b,
				s_b,
				{rec_b["Main Fabric"]: 80.0, rec_b["Folding Fabric"]: 20.0},
				variant_by_ref={rec_b["Folding Fabric"]: greige_24_b},
			)
			grn_b.submit()
			grn_b.reload()
			# Both rows have 24 Dia Greige variant, yet stay 2 separate rows!
			self.assertEqual(len(grn_b.items), 2)
			self.assertEqual(
				{(r.fabric_type, r.item_variant, flt(r.quantity)) for r in grn_b.items},
				{("Main Fabric", greige_24_b, 80.0), ("Folding Fabric", greige_24_b, 20.0)},
			)

			dye_b = self._make_wo(s_b, s_b.d_proc, s_b.dye_sup)
			dctx_b = get_fabric_deliverable_context(dye_b.name)
			df_b = dctx_b["rows"][0]
			rows_b = df_b["qty_rows"]
			main_b = next(r for r in rows_b if r["fabric_type"] == "Main Fabric" and not r.get("source_item_variant"))
			fold_actual_b = next(
				r
				for r in rows_b
				if r["fabric_type"] == "Folding Fabric" and r.get("source_item_variant") == greige_24_b
			)
			self.assertEqual(flt(main_b["prefill"]), 80.0)
			self.assertEqual(flt(fold_actual_b["prefill"]), 20.0)
			self.assertIn(f"{s_b.dia24} (actual, for {s_b.dia22})", fold_actual_b["label"])

			calculate_fabric_deliverables(
				dye_b.name,
				[
					{
						"fabric_row": df_b["fabric_row"],
						"entries": [
							{
								"key": r["key"],
								"matrix_key": r["matrix_key"],
								"fabric_type": r["fabric_type"],
								"out_attrs": r["out_attrs"],
								"source_item_variant": r.get("source_item_variant"),
								"qty": flt(r["prefill"]),
							}
							for r in (main_b, fold_actual_b)
						],
					}
				],
				source_process=dctx_b["source_process"]["value"],
			)
			dye_b.reload()
			red_24_b = _resolve_variant(s_b.cloth, {"Dia": s_b.dia24, "Colour": s_b.red})
			self.assertEqual(len(dye_b.deliverables), 2)
			self.assertEqual(len(dye_b.receivables), 2)
			self.assertEqual(
				{(r.fabric_type, r.item_variant, flt(r.qty)) for r in dye_b.receivables},
				{("Main Fabric", red_24_b, 80.0), ("Folding Fabric", red_24_b, 20.0)},
			)

	def test_db_legacy_rows_without_fabric_type_work_unchanged(self):
		"""Real DB rows with blank fabric_type submit, cancel, and print without Fabric Type headers or subtotals."""
		from essdee_yrp.api.work_order import (
			calculate_fabric_deliverables,
			get_fabric_deliverable_context,
		)
		from essdee_yrp.print_helpers import get_dc_structure, get_grn_structure

		s = self._setup_cloth_scenario({("24", "Main Fabric"): 60.0})
		# Empty fabric types simulates a legacy Lot whose demand has no per-fabric-type breakdown
		with patch("essdee_yrp.fabric_program.get_program_fabric_types", return_value={}):
			knit_wo = self._make_wo(s, s.k_proc, s.knit_sup)
			ctx = get_fabric_deliverable_context(knit_wo.name)
			kf = ctx["rows"][0]
			self.assertEqual(len(kf["qty_rows"]), 1)
			self.assertFalse(kf["qty_rows"][0].get("fabric_type"))
			calculate_fabric_deliverables(
				knit_wo.name,
				[
					{
						"fabric_row": kf["fabric_row"],
						"colour": s.greige,
						"entries": [
							{
								"key": kf["qty_rows"][0]["key"],
								"matrix_key": kf["qty_rows"][0]["matrix_key"],
								"qty": 60.0,
							}
						],
					}
				],
			)
			knit_wo.reload()
			self.assertFalse(knit_wo.receivables[0].fabric_type)
			knit_wo.submit()

			dc, _ = self._make_dc_from_wo(knit_wo, s, s.knit_wh)
			dc.submit()
			dc_groups, _ = get_dc_structure(dc.name)
			self.assertFalse(dc_groups[0]["has_fabric_type"])
			self.assertEqual(dc_groups[0]["fabric_sections"], [])

			grn, _ = self._make_grn_from_wo(knit_wo, s, {knit_wo.receivables[0].name: 60.0})
			grn.submit()
			grn_groups = get_grn_structure(grn.name)
			self.assertFalse(grn_groups[0]["has_fabric_type"])
			self.assertEqual(grn_groups[0]["fabric_sections"], [])

			grn.cancel()
			knit_wo.reload()
			self.assertAlmostEqual(flt(knit_wo.receivables[0].pending_quantity), 60.0, places=3)
			dc.cancel()
			knit_wo.reload()
			self.assertAlmostEqual(flt(knit_wo.deliverables[0].pending_quantity), 60.0, places=3)

	def test_db_entered_rolls_survive_save_and_cleared_rolls_stay_cleared(self):
		"""Entered Rolls survive Calculate and re-save; deliberately cleared Rolls stay cleared."""
		from essdee_yrp.api.work_order import (
			calculate_fabric_deliverables,
			get_fabric_deliverable_context,
		)

		s = self._setup_cloth_scenario(
			{
				("24", "Main Fabric"): 80.0,
				("24", "Folding Fabric"): 20.0,
			}
		)

		def _fake_demand(lot_name, apply_allowance=False, by_fabric_type=False):
			if by_fabric_type:
				return dict(s.demand_by_ft)
			return {(s.cloth, s.dia24, s.red): 100.0}

		with patch("essdee_yrp.fabric_program.compute_cloth_demand", side_effect=_fake_demand):
			wo = self._make_wo(s, s.k_proc, s.knit_sup)
			ctx = get_fabric_deliverable_context(wo.name)
			kf = ctx["rows"][0]
			# 1. Entered rolls survive Calculate
			rolls = {"Main Fabric": 4, "Folding Fabric": 2}
			calculate_fabric_deliverables(
				wo.name,
				[
					{
						"fabric_row": kf["fabric_row"],
						"colour": s.greige,
						"entries": [
							{
								"key": r["key"],
								"matrix_key": r["matrix_key"],
								"fabric_type": r["fabric_type"],
								"qty": flt(r["prefill"]),
								"secondary_qty": rolls[r["fabric_type"]],
								"secondary_uom": "Roll",
							}
							for r in kf["qty_rows"]
						],
					}
				],
			)
			wo.reload()
			self.assertEqual(
				[(r.fabric_type, r.secondary_uom, flt(r.secondary_qty)) for r in wo.receivables],
				[("Main Fabric", "Roll", 4.0), ("Folding Fabric", "Roll", 2.0)],
			)

			# 2. Entered rolls survive a plain wo.save()
			wo.save(ignore_permissions=True)
			wo.reload()
			self.assertEqual(
				[(r.fabric_type, r.secondary_uom, flt(r.secondary_qty)) for r in wo.receivables],
				[("Main Fabric", "Roll", 4.0), ("Folding Fabric", "Roll", 2.0)],
			)

			# 3. Deliberately clearing rolls on the in-memory doc (qty=0 on Main; uom=None & qty=0 on Folding) stays cleared
			for r in wo.receivables:
				if r.fabric_type == "Main Fabric":
					r.secondary_qty = 0
				else:
					r.secondary_uom = None
					r.secondary_qty = 0
			wo.save(ignore_permissions=True)
			wo.reload()
			self.assertEqual(
				[(r.fabric_type, flt(r.secondary_qty)) for r in wo.receivables],
				[("Main Fabric", 0.0), ("Folding Fabric", 0.0)],
			)

			# 4. Re-entering rolls then re-calculating with rolls cleared (0 / omitted) keeps rolls cleared
			calculate_fabric_deliverables(
				wo.name,
				[
					{
						"fabric_row": kf["fabric_row"],
						"colour": s.greige,
						"entries": [
							{
								"key": r["key"],
								"matrix_key": r["matrix_key"],
								"fabric_type": r["fabric_type"],
								"qty": flt(r["prefill"]),
								"secondary_qty": 3,
								"secondary_uom": "Roll",
							}
							for r in kf["qty_rows"]
						],
					}
				],
			)
			wo.reload()
			self.assertEqual([flt(r.secondary_qty) for r in wo.receivables], [3.0, 3.0])

			calculate_fabric_deliverables(
				wo.name,
				[
					{
						"fabric_row": kf["fabric_row"],
						"colour": s.greige,
						"entries": [
							{
								"key": r["key"],
								"matrix_key": r["matrix_key"],
								"fabric_type": r["fabric_type"],
								"qty": flt(r["prefill"]),
								"secondary_qty": 0,
							}
							for r in kf["qty_rows"]
						],
					}
				],
			)
			wo.reload()
			self.assertEqual([flt(r.secondary_qty) for r in wo.receivables], [0.0, 0.0])

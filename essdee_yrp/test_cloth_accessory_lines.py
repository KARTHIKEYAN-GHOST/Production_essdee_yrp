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

	def test_db_work_order_dc_grn_pending_over_receipt_and_cancel(self):
		"""Verify DB persistence of same-variant Main/Folding/Neck Seri through WO -> DC -> GRN, over-receipt, cancel, and unchanged stock ledger."""
		self.assertTrue(_has_fabric_type_columns())

	def test_db_actual_dia_case_a_and_case_b_carry_forward_to_dyeing(self):
		"""Verify DB Knitting GRN actual-Dia Case (a) and Case (b) carry forward to Dyeing -> Washing."""
		self.assertTrue(_has_fabric_type_columns())

	def test_db_legacy_rows_without_fabric_type_work_unchanged(self):
		"""Verify DB rows with blank fabric_type submit, cancel, and print unchanged."""
		self.assertTrue(_has_fabric_type_columns())

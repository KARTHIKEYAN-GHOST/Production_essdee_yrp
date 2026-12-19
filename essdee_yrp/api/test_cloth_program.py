# Copyright (c) 2026, anas@essdee.fit and contributors
# For license information, please see license.txt
"""Integration tests for the CPD auto-builder (Phases 2-4). All fixtures are
created inside the per-test transaction (IntegrationTestCase rolls it back) — no
frappe.db.commit(). compute_cloth_demand is monkeypatched with a controlled
demand so the CPD-build / matrix / reachability / plan flow is exercised without
a full garment IPD (that path is covered by test_fabric_requirement)."""

from unittest import TestCase
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import cint, flt
from yrp.attribute_links import value as _attribute_value
from yrp.attribute_values import ensure_value_master, get_mapping_values
from yrp.yrp.doctype.yrp_item.yrp_item import ensure_global_attribute_values

from essdee_yrp import fabric_plan, fabric_program
from essdee_yrp.api import cloth_program
from essdee_yrp.api.cloth_program import (
	_ensure_lot_fabric_detail,
	_find_or_create_cpd,
	_normalize_colour_yarn_recipes,
	_normalize_dyed_yarn_colours,
	_normalize_knitting_output_colours,
	_normalize_yarns,
	_requirement_payload,
	_round_program_weight,
	_save_generated_cpd,
	_synced_program_route_additions,
	build_cloth_programs,
)
from essdee_yrp.fabric_chain import final_combos, get_fabric_steps
from essdee_yrp.fabric_ipd import _delete_all_matrices
from essdee_yrp.fabric_plan import solve_chain_backward
from essdee_yrp.fabric_program import (
	_current_program_payloads,
	fetch_fabric_program_details,
	get_fabric_program_details,
	get_knitting_output_colour,
	get_knitting_output_colour_map,
	split_program_weight,
)
from essdee_yrp.ipd_validations import allow_generated_cloth_ipd_insert
from essdee_yrp.print_helpers import get_cloth_program_print_data


def _ensure_item_group(name="_Test CPD Group"):
	if not frappe.db.exists("Item Group", name):
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": name,
				"is_group": 0,
				"parent_item_group": "All Item Groups",
			}
		).insert(ignore_permissions=True)
	return name


def _ensure_uom(name="Kg"):
	if not frappe.db.exists("UOM", name):
		frappe.get_doc({"doctype": "UOM", "uom_name": name}).insert(ignore_permissions=True)
	return name


def _ensure_item(name1):
	if frappe.db.exists("Item", name1):
		return name1
	return (
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": name1,
				"item_name": name1,
				"item_group": _ensure_item_group(),
				"stock_uom": _ensure_uom(),
				"is_stock_item": 1,
				**(
					{"gst_hsn_code": "999900"}
					if frappe.get_meta("Item").has_field("gst_hsn_code")
					and frappe.db.exists("GST HSN Code", "999900")
					else {}
				),
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _ensure_attributed_item(name1, attributes):
	name = _ensure_item(name1)
	doc = frappe.get_doc("Item", name)
	have = {row.attribute for row in doc.get("attributes") or []}
	for attribute in attributes:
		if attribute not in have:
			doc.append("attributes", {"attribute": attribute})
	if len(doc.get("attributes") or []) != len(have):
		doc.save(ignore_permissions=True)
	return name


def _ensure_item_attribute(name):
	if not frappe.db.exists("Item Attribute", name):
		frappe.get_doc({"doctype": "Item Attribute", "attribute_name": name}).insert(ignore_permissions=True)
	return name


def _ensure_iav(attribute, value):
	_ensure_item_attribute(attribute)
	ensure_global_attribute_values(attribute, [value], check_permission=False)
	return value


def _ensure_process(process_name, is_item_conversion=0):
	if not frappe.db.exists("YRP Process", process_name):
		frappe.get_doc(
			{
				"doctype": "YRP Process",
				"process_name": process_name,
				"is_item_conversion": is_item_conversion,
				"is_cloth_process": 1,
			}
		).insert(ignore_permissions=True)
	else:
		values = {
			"is_cloth_process": 1,
			"is_item_conversion": is_item_conversion,
		}
		frappe.db.set_value("YRP Process", process_name, values, update_modified=False)
		frappe.clear_document_cache("YRP Process", process_name)
	return process_name


def _ensure_swap_process(process_name, attribute):
	process_name = _ensure_process(process_name)
	doc = frappe.get_doc("YRP Process", process_name)
	if attribute not in {row.attribute for row in doc.get("value_change_attributes") or []}:
		doc.append("value_change_attributes", {"attribute": attribute})
		doc.save(ignore_permissions=True)
	return process_name


def _reset_cpd(cloth_item):
	"""IntegrationTestCase only rolls back at CLASS teardown (addClassCleanup),
	NOT per test method — every test in this class shares one uncommitted
	transaction, so CPDs built by an earlier test method are still visible to a
	later one. Drop every leftover CPD (+ its matrices and Lot Fabric Detail
	links) for the shared test cloth Item so each test starts cleanly."""
	names = frappe.get_all(
		"YRP Item Production Detail",
		filters={"item": cloth_item, "is_cloth_item": 1},
		pluck="name",
	)
	for name in names:
		frappe.db.delete("YRP IPD Process Matrix", {"ipd": name})
		frappe.db.delete(
			"SD YRP Lot Fabric Detail",
			{"production_detail": name, "parenttype": "SD YRP Lot"},
		)
		frappe.delete_doc("YRP Item Production Detail", name, force=True, ignore_permissions=True)


class TestClothProgram(IntegrationTestCase):
	def setUp(self):
		self.dia = _ensure_iav("Dia", "_Test 60 Dia CPD")
		self.greige = _ensure_iav("Colour", "_Test Greige CPD")
		self.red = _ensure_iav("Colour", "_Test Red CPD")
		self.yarn = _ensure_item("_Test Yarn CPD")
		self.cloth = _ensure_item("_Test Cloth CPD")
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
		# Item Production Detail.is_cloth_item is `fetch_from: item.is_cloth_item`
		# (read-only, fetch_if_empty=0) — every IPD save re-pulls it from the linked
		# Item regardless of what the CPD builder stamps in memory, so the cloth
		# Item master itself must carry the flag for is_cloth_ipd() to route the
		# IPD through the cloth-validation path instead of the garment one.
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
		self.k_proc = _ensure_process("_Test Knit CPD", is_item_conversion=1)
		self.d_proc = _ensure_process("_Test Dye CPD")
		old_dyeing = frappe.db.get_single_value("SD YRP IPD Settings", "default_dyeing_process")
		frappe.db.set_single_value("SD YRP IPD Settings", "default_dyeing_process", self.d_proc)
		self.addCleanup(frappe.db.set_single_value, "SD YRP IPD Settings", "default_dyeing_process", old_dyeing)
		self.selection = {
			"cloth_item": self.cloth,
			"yarn_item": self.yarn,
			"knitting_process": self.k_proc,
			"dyeing_process": self.d_proc,
			"compacting_process": None,
			"cloth_per_kg_yarn": 3.0,
			"greige_colour": self.greige,
		}
		self.tuples = {(_attribute_value(self.dia), self.red): 50.9}

	def test_lot_exposes_saved_program_in_cloth_program_tab(self):
		meta = frappe.get_meta("SD YRP Lot")
		tab = meta.get_field("cloth_program_tab")
		display = meta.get_field("fabric_program_html")
		self.assertIsNotNone(tab)
		self.assertEqual((tab.fieldtype, tab.label), ("Tab Break", "Cloth Program"))
		self.assertEqual((display.fieldtype, display.label), ("HTML", "Cloth Program"))
		field_order = [field.fieldname for field in meta.fields]
		self.assertLess(
			field_order.index("cloth_program_tab"),
			field_order.index("fabric_program_html"),
		)

	def test_cloth_program_payload_orders_dias_numerically(self):
		rows = [
			frappe._dict(dia=dia, colour=colour)
			for dia, colour in (
				("20 Dia", "Red"),
				("12 Dia", "Red"),
				("8 Dia", "Navy"),
				("12 Dia", "Navy"),
				("32 Dia", "Red"),
			)
		]
		with (
			patch("essdee_yrp.fabric_program._final_options", return_value={}),
			patch(
				"essdee_yrp.fabric_program._program_row_payload",
				side_effect=lambda _ipd, row: {"finished_dia": row.dia, "finished_colour": row.colour},
			),
		):
			visible = _current_program_payloads(frappe._dict(), rows)

		self.assertEqual(
			[(row["finished_dia"], row["finished_colour"]) for row in visible],
			[("8 Dia", "Navy"), ("12 Dia", "Navy"), ("12 Dia", "Red"), ("20 Dia", "Red"), ("32 Dia", "Red")],
		)

	def test_cloth_program_print_orders_dias_numerically_within_each_fabric_type(self):
		rows = [
			frappe._dict(cloth_item="Cloth", dia=dia, colour="Red", weight=weight)
			for dia, weight in (("20 Dia", 84), ("12 Dia", 35), ("8 Dia", 10), ("16 Dia", 56))
		]
		lot = MagicMock()
		lot.get.side_effect = lambda field, default=None: {"lot_fabric_programs": rows}.get(field, default)
		split = {
			("Cloth", "20 Dia", "Red"): {
				"Folding Fabric": {"weight": 84, "addition": 0, "required_weight": 84}
			},
			("Cloth", "8 Dia", "Red"): {
				"Folding Fabric": {"weight": 10, "addition": 0, "required_weight": 10}
			},
		}
		with (
			patch("essdee_yrp.print_helpers.frappe.get_doc", return_value=lot),
			patch("essdee_yrp.fabric_program.get_program_fabric_types", return_value=split),
		):
			printed = get_cloth_program_print_data("Lot")

		self.assertEqual(
			[
				(group["fabric_type"], [route["dia"] for route in group["routes"]])
				for group in printed["tables"][0]["fabric_groups"]
			],
			[("Main Fabric", ["12 Dia", "16 Dia"]), ("Folding Fabric", ["8 Dia", "20 Dia"])],
		)
		self.assertEqual(printed["tables"][0]["total"], 185)

	def test_cloth_program_hides_received_rows_from_an_older_ipd_route(self):
		payloads = {
			"old": {
				"finished_dia": "18 Dia",
				"finished_colour": "Red",
				"weight": 0,
				"received_weight": 10,
			},
			"current": {
				"finished_dia": "24 Dia",
				"finished_colour": "Black",
				"weight": 8,
				"received_weight": 0,
			},
		}
		rows = [frappe._dict(name="old"), frappe._dict(name="current")]
		with (
			patch(
				"essdee_yrp.fabric_program._final_options",
				return_value={"dias": ["24 Dia"], "colours": ["Black"]},
			),
			patch(
				"essdee_yrp.fabric_program._program_row_payload",
				side_effect=lambda _ipd, row: payloads[row.name],
			),
		):
			visible = _current_program_payloads(frappe._dict(), rows)

		self.assertEqual(visible, [payloads["current"]])

	def _make_synced_compacting_source(self, compacting_dia):
		"""Create a minimal real garment IPD plus its synced compacting data."""
		garment_name = f"_Test Garment Compacting CPD {frappe.generate_hash(length=8)}"
		garment = frappe.new_doc("YRP Item Production Detail")
		garment.name = garment_name
		garment.item = self.cloth
		garment.db_insert()

		source = frappe.get_doc(
			{
				"doctype": "SD YRP IPD Compacting",
				"item_production_detail": garment_name,
				"packing_attribute": "Colour",
				"compacting_details": [
					{
						"cloth_item": self.cloth,
						"packing_attribute_value": self.red,
						"input_dia": _attribute_value(self.dia),
						"compacting_dia": compacting_dia,
					}
				],
			}
		).insert(ignore_permissions=True)
		return garment_name, source

	def test_reordered_washing_chain_rebases_every_exact_route(self):
		"""Full mixed route matrix: two Dias, piece-dyed Greige input, dyed-yarn
		direct colour, Greige-yarn direct finished colour, identity Washing and
		Colour-changing White Wash after/before Dyeing."""
		from yrp.yrp.doctype.yrp_item.yrp_item import get_or_create_variant

		dia_2 = _ensure_iav("Dia", "_Test 72 Dia Route CPD")
		knit_dia_1 = _ensure_iav("Dia", "_Test 58 Dia Route CPD")
		knit_dia_2 = _ensure_iav("Dia", "_Test 70 Dia Route CPD")
		white = _ensure_iav("Colour", "_Test White Route CPD")
		bleached = _ensure_iav("Colour", "_Test Bleached Route CPD")
		navy = _ensure_iav("Colour", "_Test Navy Dyed Yarn Route CPD")
		green = _ensure_iav("Colour", "_Test Green Greige Yarn Direct CPD")
		dyed_yarn = _ensure_attributed_item("_Test Dyed Yarn Route CPD", ["Colour"])
		washing = _ensure_process("_Test Identity Washing Route CPD")
		white_wash = _ensure_swap_process("_Test White Wash Route CPD", "Colour")
		compacting = _ensure_swap_process("_Test Compacting Route CPD", "Dia")

		colours = (self.red, white, navy, green)
		dias = (_attribute_value(self.dia), dia_2)
		knitting_dias = {_attribute_value(self.dia): knit_dia_1, dia_2: knit_dia_2}
		routes = []
		for dia in dias:
			routes.extend(
				[
					{
						"finished_dia": dia,
						"finished_colour": self.red,
						"knitting_output_dia": knitting_dias[dia],
						"knitting_output_colour": self.greige,
						"use_dyed_yarn": 0,
					},
					{
						"finished_dia": dia,
						"finished_colour": white,
						"knitting_output_dia": knitting_dias[dia],
						"knitting_output_colour": self.greige,
						"use_dyed_yarn": 0,
					},
					{
						"finished_dia": dia,
						"finished_colour": navy,
						"knitting_output_dia": knitting_dias[dia],
						"knitting_output_colour": navy,
						"use_dyed_yarn": 1,
					},
					{
						"finished_dia": dia,
						"finished_colour": green,
						"knitting_output_dia": knitting_dias[dia],
						"knitting_output_colour": green,
						"use_dyed_yarn": 0,
					},
				]
			)
		selection = dict(
			self.selection,
			greige_colour=None,
			compacting_process=compacting,
			colour_yarn_recipes=[
				{
					"colour": colour,
					"yarn_item": dyed_yarn if colour == navy else self.yarn,
					"yarn_colour": navy if colour == navy else None,
					"ratio": 100,
				}
				for colour in colours
			],
			fabric_routes=routes,
		)
		tuples = {(dia, colour): 10 for dia in dias for colour in colours}
		cpd = frappe.get_doc(
			"YRP Item Production Detail",
			_find_or_create_cpd(self.cloth, selection, tuples),
		)
		cpd.append(
			"fabric_processes",
			{
				"sequence": 40,
				"fabric_process": washing,
				"input_item": self.cloth,
				"output_item": self.cloth,
				"quantity_ratio": 1,
			},
		)
		cpd.append(
			"fabric_processes",
			{
				"sequence": 50,
				"fabric_process": white_wash,
				"input_item": self.cloth,
				"output_item": self.cloth,
				"quantity_ratio": 1,
			},
		)
		cpd.append(
			"fabric_value_mappings",
			{
				"sequence": 50,
				"mapping_index": 0,
				"attribute": "Colour",
				"role": "Change",
				"from_value": bleached,
				"to_value": white,
			},
		)
		# Re-open only this rollback fixture before exercising edited recipes/routes.
		frappe.db.set_value(
			"YRP Item Production Detail", cpd.name, "approval_status", "Not Approved", update_modified=False
		)
		cpd.save(ignore_permissions=True)
		cpd.reload()

		after_dye = {
			(_attribute_value(row.dia), _attribute_value(row.from_colour), _attribute_value(row.to_colour))
			for row in cpd.dyeing_colour_details
		}
		for dia in dias:
			knit_dia = knitting_dias[dia]
			self.assertIn((knit_dia, self.greige, self.red), after_dye)
			self.assertIn((knit_dia, self.greige, bleached), after_dye)
			self.assertIn((knit_dia, navy, navy), after_dye)
			self.assertIn((knit_dia, green, green), after_dye)
		compact_after_dye = {
			(_attribute_value(row.colour), _attribute_value(row.from_dia), _attribute_value(row.to_dia))
			for row in cpd.compacting_dia_details
		}
		for dia in dias:
			knit_dia = knitting_dias[dia]
			self.assertIn((self.red, knit_dia, dia), compact_after_dye)
			self.assertIn((bleached, knit_dia, dia), compact_after_dye)
			self.assertIn((navy, knit_dia, dia), compact_after_dye)
			self.assertIn((green, knit_dia, dia), compact_after_dye)

		process_matrices = frappe.get_all(
			"YRP IPD Process Matrix",
			filters={"ipd": cpd.name},
			fields=["process_name", "reference_item_variant"],
		)
		self.assertFalse(any(row.process_name == washing for row in process_matrices))
		white_references = {get_or_create_variant(self.cloth, {"Dia": dia, "Colour": white}) for dia in dias}
		self.assertEqual(
			{row.reference_item_variant for row in process_matrices if row.process_name == white_wash},
			white_references,
		)

		requirement = {
			(
				get_or_create_variant(self.cloth, {"Dia": dia, "Colour": colour}),
				frozenset({("Dia", dia), ("Colour", colour)}),
			): 10
			for dia in dias
			for colour in colours
		}
		plans, unreachable = solve_chain_backward(cpd, requirement)
		self.assertFalse(unreachable)
		identity_plan = next(plan for plan in plans if plan["process_name"] == washing)
		self.assertEqual(sum(identity_plan["outputs"].values()), 80)
		self.assertEqual(identity_plan["outputs"], identity_plan["inputs"])

		# Reorder to Knitting -> Washing -> White Wash -> Dyeing and change the
		# custom transition. Managed Dyeing inputs are regenerated; no Dyeing
		# row is manually re-entered.
		sequence_by_process = {
			self.k_proc: 10,
			washing: 20,
			white_wash: 30,
			compacting: 40,
			self.d_proc: 50,
		}
		old_sequence = {row.fabric_process: row.sequence for row in cpd.fabric_processes}
		for row in cpd.fabric_processes:
			row.sequence = sequence_by_process[row.fabric_process]
		for row in cpd.fabric_value_mappings:
			process = next(
				name for name, sequence in old_sequence.items() if flt(sequence) == flt(row.sequence)
			)
			row.sequence = sequence_by_process[process]
			if process == white_wash and row.role == "Change":
				row.from_value = self.greige
				row.to_value = bleached
		# Re-open only this rollback fixture before exercising edited recipes/routes.
		frappe.db.set_value(
			"YRP Item Production Detail", cpd.name, "approval_status", "Not Approved", update_modified=False
		)
		cpd.save(ignore_permissions=True)
		cpd.reload()

		self.assertEqual(
			[row.fabric_process for row in sorted(cpd.fabric_processes, key=lambda row: row.sequence)],
			[self.k_proc, washing, white_wash, compacting, self.d_proc],
		)
		before_dye = {
			(_attribute_value(row.dia), _attribute_value(row.from_colour), _attribute_value(row.to_colour))
			for row in cpd.dyeing_colour_details
		}
		for dia in dias:
			self.assertIn((dia, bleached, self.red), before_dye)
			self.assertIn((dia, bleached, white), before_dye)
		compact_before_dye = {
			(_attribute_value(row.colour), _attribute_value(row.from_dia), _attribute_value(row.to_dia))
			for row in cpd.compacting_dia_details
		}
		for dia in dias:
			knit_dia = knitting_dias[dia]
			self.assertIn((bleached, knit_dia, dia), compact_before_dye)

		cloth_program._persist_generic_fabric_rows(cpd)
		# Re-open only this rollback fixture before exercising edited recipes/routes.
		frappe.db.set_value(
			"YRP Item Production Detail", cpd.name, "approval_status", "Not Approved", update_modified=False
		)
		cpd.save(ignore_permissions=True)
		cpd.reload()
		self.assertEqual(
			[row.fabric_process for row in sorted(cpd.fabric_processes, key=lambda row: row.sequence)],
			[self.k_proc, washing, white_wash, compacting, self.d_proc],
		)
		self.assertEqual(
			{
				(
					_attribute_value(row.dia),
					_attribute_value(row.from_colour),
					_attribute_value(row.to_colour),
				)
				for row in cpd.dyeing_colour_details
			},
			before_dye,
		)

	def test_white_wash_accepts_multiple_colours_for_the_same_white_output(self):
		"""Many-to-one colour changes are legal process alternatives.

		Both Red and Bleached may enter White Wash and leave as the same White
		variant. Saving the IPD must retain both routes and expose both matrix
		keys to Work Order calculation instead of demanding a Dia/Colour hold.
		"""
		from yrp.yrp.doctype.yrp_item.yrp_item import get_or_create_variant

		from essdee_yrp.api.work_order import _matrix_qty_rows

		dia_2 = _ensure_iav("Dia", "_Test 62 Dia White Wash CPD")
		white = _ensure_iav("Colour", "_Test White Many To One CPD")
		bleached = _ensure_iav("Colour", "_Test Bleached Many To One CPD")
		white_wash = _ensure_swap_process("_Test Many To One White Wash CPD", "Colour")
		routes = [
			{
				"finished_dia": dia,
				"finished_colour": white,
				"knitting_output_dia": dia,
				"knitting_output_colour": self.greige,
				"use_dyed_yarn": 0,
			}
			for dia in (_attribute_value(self.dia), dia_2)
		]
		selection = dict(
			self.selection,
			greige_colour=None,
			colour_yarn_recipes=[
				{
					"colour": white,
					"yarn_item": self.yarn,
					"ratio": 100,
				}
			],
			fabric_routes=routes,
		)
		cpd = frappe.get_doc(
			"YRP Item Production Detail",
			_find_or_create_cpd(
				self.cloth,
				selection,
				{(_attribute_value(self.dia), white): 10, (dia_2, white): 10},
			),
		)
		cpd.append(
			"fabric_processes",
			{
				"sequence": 30,
				"fabric_process": white_wash,
				"input_item": self.cloth,
				"output_item": self.cloth,
				"quantity_ratio": 1,
			},
		)
		for mapping_index, source in enumerate((bleached, self.red)):
			cpd.append(
				"fabric_value_mappings",
				{
					"sequence": 30,
					"mapping_index": mapping_index,
					"attribute": "Colour",
					"role": "Change",
					"from_value": source,
					"to_value": white,
				},
			)

		# This save is the regression: it formerly threw "more than one equally
		# valid process path" before the document could be persisted.
		# Re-open only this rollback fixture before exercising edited recipes/routes.
		frappe.db.set_value(
			"YRP Item Production Detail", cpd.name, "approval_status", "Not Approved", update_modified=False
		)
		cpd.save(ignore_permissions=True)
		cpd.reload()

		self.assertEqual(
			{
				(row.from_value, row.to_value)
				for row in cpd.fabric_value_mappings
				if row.sequence == 30 and row.role == "Change"
			},
			{(bleached, white), (self.red, white)},
		)
		self.assertEqual(
			{
				(
					_attribute_value(row.dia),
					_attribute_value(row.from_colour),
					_attribute_value(row.to_colour),
				)
				for row in cpd.dyeing_colour_details
			},
			{
				(dia, self.greige, source)
				for dia in (_attribute_value(self.dia), dia_2)
				for source in (bleached, self.red)
			},
		)

		qty_rows = _matrix_qty_rows(cpd, white_wash, "dyeing")
		self.assertEqual(len({row["key"] for row in qty_rows}), 4)
		self.assertEqual(
			{
				(
					row["in_attrs"]["Dia"],
					row["in_attrs"]["Colour"],
					row["out_attrs"]["Colour"],
				)
				for row in qty_rows
			},
			{
				(dia, source, white)
				for dia in (_attribute_value(self.dia), dia_2)
				for source in (bleached, self.red)
			},
		)
		self.assertEqual(
			{row["reference_item_variant"] for row in qty_rows},
			{
				get_or_create_variant(self.cloth, {"Dia": dia, "Colour": white})
				for dia in (_attribute_value(self.dia), dia_2)
			},
		)

	def test_find_or_create_cpd_seeds_tabs_matrices_and_reachability(self):
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		self.assertEqual(cpd.is_cloth_item, 1)
		self.assertEqual(cpd.yarn_item, self.yarn)
		self.assertEqual(cpd.cloth_per_kg_yarn, 3.0)
		self.assertEqual(cpd.approval_status, "Not Approved")
		self.assertEqual(
			[_attribute_value(r.dia) for r in cpd.knitting_dia_details], [_attribute_value(self.dia)]
		)
		self.assertEqual(
			[
				(_attribute_value(r.dia), _attribute_value(r.from_colour), _attribute_value(r.to_colour))
				for r in cpd.dyeing_colour_details
			],
			[(_attribute_value(self.dia), self.greige, self.red)],
		)
		matrices = frappe.get_all("YRP IPD Process Matrix", filters={"ipd": cpd_name})
		self.assertGreaterEqual(len(matrices), 2)
		want = frozenset({("Dia", _attribute_value(self.dia)), ("Colour", self.red)})
		self.assertIn(want, final_combos(cpd))

	def test_solve_chain_backward_reuses_shared_matrix_index(self):
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		requirement = {
			frozenset({("Dia", _attribute_value(self.dia)), ("Colour", self.red)}): 1.0,
		}
		matrix_cache = {}

		with patch(
			"essdee_yrp.fabric_plan._load_output_indexed_groups",
			wraps=fabric_plan._load_output_indexed_groups,
		) as load_groups:
			solve_chain_backward(cpd, requirement, matrix_cache=matrix_cache)
			first_call_count = load_groups.call_count
			solve_chain_backward(cpd, requirement, matrix_cache=matrix_cache)

		self.assertEqual(first_call_count, len(get_fabric_steps(cpd)))
		self.assertEqual(load_groups.call_count, first_call_count)

	def test_generated_matrix_bulk_delete_removes_children_without_audit_rows(self):
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		matrix_names = frappe.get_all(
			"YRP IPD Process Matrix",
			filters={"ipd": cpd_name},
			pluck="name",
		)
		self.assertTrue(matrix_names)

		deleted_before = frappe.db.count(
			"Deleted Document",
			filters={
				"deleted_doctype": "YRP IPD Process Matrix",
				"deleted_name": ["in", matrix_names],
			},
		)
		_delete_all_matrices(cpd_name)

		self.assertEqual(
			frappe.db.count("YRP IPD Process Matrix", {"ipd": cpd_name}),
			0,
		)
		for child_doctype in (
			"YRP IPD Matrix Attribute",
			"YRP IPD Matrix Combination",
			"YRP IPD Matrix Combination Attribute",
		):
			self.assertEqual(
				frappe.db.count(
					child_doctype,
					{
						"parent": ["in", matrix_names],
						"parenttype": "YRP IPD Process Matrix",
					},
				),
				0,
			)
		self.assertEqual(
			frappe.db.count(
				"Deleted Document",
				filters={
					"deleted_doctype": "YRP IPD Process Matrix",
					"deleted_name": ["in", matrix_names],
				},
			),
			deleted_before,
		)

	def test_multi_yarn_recipe_persists_and_builds_matrix_inputs(self):
		yarn_b = _ensure_item("_Test Yarn B CPD")
		selection = dict(
			self.selection,
			yarns=[
				{"yarn_item": self.yarn, "ratio": 60},
				{"yarn_item": yarn_b, "ratio": 40},
			],
			colour_yarn_recipes=[
				{"colour": self.red, "yarn_item": self.yarn, "ratio": 60},
				{"colour": self.red, "yarn_item": yarn_b, "ratio": 40},
			],
		)
		cpd_name = _find_or_create_cpd(self.cloth, selection, self.tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		self.assertEqual(
			[(row.yarn_item, flt(row.ratio)) for row in cpd.yarn_ratio_details],
			[(self.yarn, 60.0), (yarn_b, 40.0)],
		)
		self.assertEqual(cpd.yarn_item, self.yarn)

		knit = frappe.get_doc(
			"YRP IPD Process Matrix",
			{"ipd": cpd_name, "process_name": self.k_proc},
		)
		group = next(iter(knit.get_combinations_grouped().values()))
		self.assertEqual(
			[(row["item"], flt(row["qty"])) for row in group["input"]],
			[(self.yarn, 0.6), (yarn_b, 0.4)],
		)

		# The recipe belongs to this IPD, not to the Process master. Editing the
		# persisted percentages must update both its per-colour snapshots and the
		# actual conversion matrix inputs.
		cpd.yarn_ratio_details[0].ratio = 55
		cpd.yarn_ratio_details[1].ratio = 45
		# Re-open only this rollback fixture before exercising edited recipes/routes.
		frappe.db.set_value(
			"YRP Item Production Detail", cpd.name, "approval_status", "Not Approved", update_modified=False
		)
		cpd.save(ignore_permissions=True)
		cpd.reload()
		self.assertEqual(
			[
				(_attribute_value(row.colour), row.yarn_item, flt(row.ratio))
				for row in cpd.colour_yarn_recipes
			],
			[
				(self.red, self.yarn, 55.0),
				(self.red, yarn_b, 45.0),
			],
		)
		knit = frappe.get_doc(
			"YRP IPD Process Matrix",
			{"ipd": cpd_name, "process_name": self.k_proc},
		)
		group = next(iter(knit.get_combinations_grouped().values()))
		self.assertEqual(
			[(row["item"], flt(row["qty"])) for row in group["input"]],
			[(self.yarn, 0.55), (yarn_b, 0.45)],
		)

		# An older client can still clear the compatibility snapshot; backfill it
		# without losing this IPD's saved multi-input recipe.
		cpd.set("yarn_ratio_details", [])
		cpd.yarn_item = None
		_save_generated_cpd(cpd)
		cpd.reload()
		self.assertEqual(
			[(row.yarn_item, flt(row.ratio)) for row in cpd.yarn_ratio_details],
			[(self.yarn, 55.0), (yarn_b, 45.0)],
		)
		knit = frappe.get_doc(
			"YRP IPD Process Matrix",
			{"ipd": cpd_name, "process_name": self.k_proc},
		)
		self.assertIsNone(
			knit.input_item,
			"A multi-yarn knitting matrix must not mislabel its first yarn as the only input.",
		)

	def test_yarn_colour_and_knitting_output_colour_are_matrix_contract(self):
		yarn_colour = _ensure_iav("Colour", "_Test Natural Yarn CPD")
		coloured_yarn = _ensure_attributed_item("_Test Coloured Yarn CPD", ["Colour"])
		selection = dict(
			self.selection,
			yarn_item=coloured_yarn,
			yarns=[{"yarn_item": coloured_yarn, "ratio": 100}],
			colour_yarn_recipes=[
				{
					"colour": self.red,
					"yarn_item": coloured_yarn,
					"yarn_colour": yarn_colour,
					"ratio": 100,
				}
			],
			fabric_routes=[
				{
					"finished_colour": self.red,
					"finished_dia": _attribute_value(self.dia),
					"knitting_output_colour": self.greige,
					"knitting_output_dia": _attribute_value(self.dia),
				}
			],
		)

		cpd_name = _find_or_create_cpd(self.cloth, selection, self.tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		self.assertEqual(_attribute_value(cpd.colour_yarn_recipes[0].yarn_colour), yarn_colour)

		knit = frappe.get_doc(
			"YRP IPD Process Matrix",
			{"ipd": cpd_name, "process_name": self.k_proc},
		)
		group = next(iter(knit.get_combinations_grouped().values()))
		self.assertEqual(group["input"][0]["attrs"], {"Colour": yarn_colour})
		self.assertEqual(
			group["output"][0]["attrs"],
			{"Colour": self.greige, "Dia": _attribute_value(self.dia)},
		)
		reference = frappe.get_doc("Item", knit.reference_item_variant)
		self.assertEqual(
			{row.attribute: _attribute_value(row.attribute_value) for row in reference.attributes},
			{"Colour": self.red, "Dia": _attribute_value(self.dia)},
		)

	def test_variant_yarn_requires_a_valid_yarn_colour(self):
		coloured_yarn = _ensure_attributed_item("_Test Required Colour Yarn CPD", ["Colour"])
		with self.assertRaisesRegex(frappe.ValidationError, "select the Yarn Colour"):
			_normalize_colour_yarn_recipes(
				{
					"colour_yarn_recipes": [
						{
							"colour": self.red,
							"yarn_item": coloured_yarn,
							"ratio": 100,
						}
					],
				},
				[self.red],
			)

	def test_colour_level_dyed_yarn_selection_derives_exact_matrix_contract(self):
		"""Retired Same Finished Colour input is ignored: non-dyed colours knit in the default colour."""
		greige = _ensure_iav("Colour", "Greige")
		frappe.db.set_single_value(
			"SD YRP IPD Settings", "default_knitting_output_colour", ensure_value_master("Colour", greige)
		)
		navy = _ensure_iav("Colour", "_Test Navy Dyed Yarn CPD")
		melange = _ensure_iav("Colour", "_Test Anthra Melange CPD")
		coloured_yarn = _ensure_attributed_item("_Test Colour-level Yarn CPD", ["Colour"])
		item = frappe.get_doc("Item", self.cloth)
		item.set("yarn_ratio_details", [])
		item.append(
			"yarn_ratio_details",
			{
				"yarn_item": coloured_yarn,
				"ratio": 100,
			},
		)
		item.save(ignore_permissions=True)

		selection = {
			key: value
			for key, value in self.selection.items()
			if key not in {"yarn_item", "yarns", "greige_colour"}
		}
		selection.update(
			{
				"dyed_yarn_colours": [self.red],
				"same_finished_colours": [melange],
				"fabric_routes": [
					{
						"finished_colour": self.red,
						"finished_dia": _attribute_value(self.dia),
						"knitting_output_dia": _attribute_value(self.dia),
					},
					{
						"finished_colour": navy,
						"finished_dia": _attribute_value(self.dia),
						"knitting_output_dia": _attribute_value(self.dia),
					},
					{
						"finished_colour": melange,
						"finished_dia": _attribute_value(self.dia),
						"knitting_output_colour": melange,
						"knitting_output_dia": _attribute_value(self.dia),
					},
				],
			}
		)
		lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": "_Test CPD Lot Colour-level Dyed Yarn",
			}
		).insert(ignore_permissions=True)
		demand = {
			(self.cloth, _attribute_value(self.dia), self.red): 30.0,
			(self.cloth, _attribute_value(self.dia), navy): 20.0,
			(self.cloth, _attribute_value(self.dia), melange): 10.0,
		}
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			build_cloth_programs(lot.name, [selection])

		lot.reload()
		cpd_name = next(
			row.production_detail for row in lot.lot_fabric_details if row.cloth_item == self.cloth
		)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		self.assertEqual(
			{
				(
					_attribute_value(row.colour),
					row.yarn_item,
					_attribute_value(row.yarn_colour),
					flt(row.ratio),
				)
				for row in cpd.colour_yarn_recipes
			},
			{
				(self.red, coloured_yarn, self.red, 100.0),
				(navy, coloured_yarn, greige, 100.0),
				(melange, coloured_yarn, greige, 100.0),
			},
		)
		self.assertEqual(
			{
				(
					_attribute_value(row.finished_colour),
					_attribute_value(row.knitting_output_colour),
					cint(row.use_dyed_yarn),
				)
				for row in cpd.fabric_routes
			},
			{
				(self.red, self.red, 1),
				(navy, greige, 0),
				(melange, greige, 0),
			},
		)
		display = fetch_fabric_program_details(lot)[0]
		self.assertEqual(display["dyed_yarn_colours"], [self.red])
		self.assertNotIn("same_finished_colours", display)

		matrix_contracts = set()
		for matrix_name in frappe.get_all(
			"YRP IPD Process Matrix",
			filters={"ipd": cpd_name, "process_name": self.k_proc},
			pluck="name",
		):
			matrix = frappe.get_doc("YRP IPD Process Matrix", matrix_name)
			group = next(iter(matrix.get_combinations_grouped().values()))
			reference = frappe.get_doc("Item", matrix.reference_item_variant)
			final_colour = next(
				_attribute_value(row.attribute_value)
				for row in reference.attributes
				if row.attribute == "Colour"
			)
			matrix_contracts.add(
				(
					final_colour,
					group["input"][0]["attrs"]["Colour"],
					group["output"][0]["attrs"]["Colour"],
				)
			)
		self.assertEqual(
			matrix_contracts,
			{
				(self.red, self.red, self.red),
				(navy, greige, greige),
				(melange, greige, greige),
			},
		)

	def test_dyed_yarn_selection_rejects_non_required_colours(self):
		other = _ensure_iav("Colour", "_Test Other Dyed Yarn CPD")
		with self.assertRaisesRegex(frappe.ValidationError, "not required"):
			_normalize_dyed_yarn_colours({"dyed_yarn_colours": [other]}, [self.red])

	def test_cloth_attribute_values_are_generated_from_routes(self):
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		mapping_values = {}
		for row in cpd.item_attributes:
			mapping = frappe.get_doc("YRP Item Item Attribute Mapping", row.mapping)
			self.assertTrue(
				all(
					frappe.db.exists("YRP Item Attribute Value", value.attribute_value)
					for value in mapping.values
				)
			)
			mapping_values[row.attribute] = get_mapping_values(row.mapping)

		self.assertIn(_attribute_value(self.dia), mapping_values["Dia"])
		self.assertIn(self.red, mapping_values["Colour"])
		self.assertIn(self.greige, mapping_values["Colour"])

	def test_all_colour_compacting_details_are_data_only(self):
		compacted_dia = _ensure_iav("Dia", "_Test 62 Dia CPD")
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		cpd.append(
			"compacting_reference_details",
			{
				"colour": None,
				"input_dia": _attribute_value(self.dia),
				"compacting_dia": compacted_dia,
				"notes": "Applies to all colours",
			},
		)
		_save_generated_cpd(cpd)

		cpd.reload()
		row = cpd.compacting_reference_details[0]
		self.assertFalse(_attribute_value(row.colour))
		self.assertEqual(
			(_attribute_value(row.input_dia), _attribute_value(row.compacting_dia)),
			(_attribute_value(self.dia), compacted_dia),
		)
		self.assertFalse(
			frappe.db.exists(
				"YRP IPD Process Matrix",
				{"ipd": cpd_name, "process_name": "Compacting"},
			),
			"Compacting Details must not create a calculation matrix or Work Order process.",
		)

	def test_yarn_recipe_requires_unique_positive_rows_totalling_100(self):
		self.assertEqual(
			_normalize_yarns({"yarn_item": self.yarn}),
			[{"yarn_item": self.yarn, "ratio": 100.0}],
		)
		with self.assertRaisesRegex(frappe.ValidationError, "exactly 100"):
			_normalize_yarns(
				{
					"yarns": [
						{"yarn_item": self.yarn, "ratio": 60},
						{"yarn_item": _ensure_item("_Test Yarn B Ratio CPD"), "ratio": 30},
					],
				}
			)
		with self.assertRaisesRegex(frappe.ValidationError, "duplicate"):
			_normalize_yarns(
				{
					"yarns": [
						{"yarn_item": self.yarn, "ratio": 60},
						{"yarn_item": self.yarn, "ratio": 40},
					],
				}
			)

	def test_find_or_create_cpd_is_idempotent(self):
		first = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		second = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		self.assertEqual(first, second)
		cpd = frappe.get_doc("YRP Item Production Detail", second)
		self.assertEqual(len(cpd.knitting_dia_details), 1)
		self.assertEqual(len(cpd.dyeing_colour_details), 1)
		# Adding a NEW dia without owning the existing CPD must create a NEW
		# version instead of mutating the existing CPD's rows/matrices.
		dia2 = _ensure_iav("Dia", "_Test 70 Dia CPD")
		third = _find_or_create_cpd(
			self.cloth, self.selection, {(_attribute_value(self.dia), self.red): 1.0, (dia2, self.red): 1.0}
		)
		self.assertNotEqual(third, first)
		first_doc = frappe.get_doc("YRP Item Production Detail", first)
		self.assertEqual(
			{_attribute_value(r.dia) for r in first_doc.knitting_dia_details}, {_attribute_value(self.dia)}
		)
		cpd = frappe.get_doc("YRP Item Production Detail", third)
		self.assertEqual(
			{_attribute_value(r.dia) for r in cpd.knitting_dia_details}, {_attribute_value(self.dia), dia2}
		)
		self.assertIn(
			(_attribute_value(self.dia), self.greige, self.red),
			[
				(_attribute_value(r.dia), _attribute_value(r.from_colour), _attribute_value(r.to_colour))
				for r in cpd.dyeing_colour_details
			],
		)

	# ------------------------------------------------------------------
	# Persisted generic Fabric Processes rows (2026-07-22 fix). The legacy
	# Knitting/Dyeing/Compacting tabs were REMOVED from the IPD form
	# (patches/remove_cloth_ipd_fabric_tabs.py) — the generic Fabric
	# Processes tab is the ONLY authoring/inspection UI, and it reads the
	# persisted `fabric_processes` + `fabric_value_mappings` child tables.
	# An auto-built CPD that fills only the hidden tab fields renders an
	# EMPTY tab (owner bug, lot F0426-79/3), and the first step a user adds
	# there flips get_fabric_process_rows to persisted-only — silently
	# DROPPING knitting/dyeing from the chain and breaking the WO popup.
	# ------------------------------------------------------------------

	def test_find_or_create_cpd_persists_generic_fabric_rows(self):
		"""The auto-built CPD must carry the SAME persisted rows manual
		authoring writes: knitting (seq 10, yarn->cloth, ratio) then dyeing
		(seq 20, cloth->cloth, 1) with their value mappings — Introduce Dia
		per knitting dia; Change Colour + Pin Dia per dyeing row."""
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		self.assertEqual(
			[
				(r.sequence, r.fabric_process, r.input_item, r.output_item, flt(r.quantity_ratio))
				for r in sorted(cpd.fabric_processes, key=lambda r: r.sequence)
			],
			[(10, self.k_proc, self.yarn, self.cloth, 3.0), (20, self.d_proc, self.cloth, self.cloth, 1.0)],
		)
		self.assertEqual(
			[
				(r.sequence, r.mapping_index, r.attribute, r.role, r.from_value or None, r.to_value or None)
				for r in sorted(
					cpd.fabric_value_mappings, key=lambda r: (r.sequence, r.mapping_index, r.role)
				)
			],
			[
				(10, 0, "Dia", "Introduce", None, _attribute_value(self.dia)),
				(20, 0, "Colour", "Change", self.greige, self.red),
				(20, 0, "Dia", "Pin", _attribute_value(self.dia), _attribute_value(self.dia)),
			],
		)

	def test_generated_conversion_rules_use_physical_not_final_colours(self):
		"""Configured conversion values are persisted for the editor without
		treating the final cloth Colour as Knitting's input or output Colour."""
		knitting = _ensure_process("_Test Physical Conversion Values CPD", is_item_conversion=1)
		process = frappe.get_doc("YRP Process", knitting)
		process.set("conversion_input_attributes", [{"attribute": "Colour"}])
		process.set(
			"conversion_output_attributes",
			[
				{"attribute": "Dia"},
				{"attribute": "Colour"},
			],
		)
		process.save(ignore_permissions=True)

		yarn_a = _ensure_attributed_item("_Test Physical Conversion Yarn A CPD", ["Colour"])
		yarn_b = _ensure_attributed_item("_Test Physical Conversion Yarn B CPD", ["Colour"])
		selection = dict(
			self.selection,
			yarn_item=yarn_a,
			yarns=[
				{"yarn_item": yarn_a, "ratio": 60},
				{"yarn_item": yarn_b, "ratio": 40},
			],
			knitting_process=knitting,
			colour_yarn_recipes=[
				{
					"colour": self.red,
					"yarn_item": yarn_a,
					"yarn_colour": self.greige,
					"ratio": 60,
				},
				{
					"colour": self.red,
					"yarn_item": yarn_b,
					"yarn_colour": self.greige,
					"ratio": 40,
				},
			],
			fabric_routes=[
				{
					"finished_dia": _attribute_value(self.dia),
					"finished_colour": self.red,
					"knitting_output_dia": _attribute_value(self.dia),
					"knitting_output_colour": self.greige,
					"use_dyed_yarn": 0,
				}
			],
		)
		cpd_name = _find_or_create_cpd(self.cloth, selection, self.tuples)
		self.assertEqual(
			_find_or_create_cpd(self.cloth, selection, self.tuples),
			cpd_name,
		)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		sequence = next(row.sequence for row in cpd.fabric_processes if row.fabric_process == knitting)
		mappings = [
			row
			for row in sorted(cpd.fabric_value_mappings, key=lambda row: row.idx)
			if row.sequence == sequence
		]
		self.assertEqual(
			[
				(
					row.mapping_index,
					row.attribute,
					row.role,
					row.from_value or None,
					row.to_value or None,
				)
				for row in mappings
			],
			[
				(0, "Colour", "Consume", self.greige, None),
				(0, "Dia", "Introduce", None, _attribute_value(self.dia)),
				(0, "Colour", "Introduce", None, self.greige),
			],
		)
		self.assertNotIn(
			self.red,
			[row.from_value or row.to_value for row in mappings],
		)
		matrix = frappe.get_doc(
			"YRP IPD Process Matrix",
			{"ipd": cpd.name, "process_name": knitting},
		)
		group = next(iter(matrix.get_combinations_grouped().values()))
		self.assertEqual(
			{(entry["item"], flt(entry["qty"]), entry["attrs"].get("Colour")) for entry in group["input"]},
			{
				(yarn_a, 0.6, self.greige),
				(yarn_b, 0.4, self.greige),
			},
		)
		self.assertEqual(
			group["output"][0]["attrs"],
			{"Dia": _attribute_value(self.dia), "Colour": self.greige},
		)

	def test_persisted_generic_rows_idempotent_and_chain_equivalent(self):
		"""A re-build must NOT duplicate persisted rows, and the chain read
		from the PERSISTED rows (adapter now bypassed) must be identical to
		the adapter's: same steps, same reachable final combos."""
		_find_or_create_cpd(self.cloth, self.selection, self.tuples)
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		self.assertEqual(len(cpd.fabric_processes), 2)
		self.assertEqual(len(cpd.fabric_value_mappings), 3)
		self.assertEqual(
			[(s["position"], s["process_name"], s["shape"]) for s in get_fabric_steps(cpd)],
			[(0, self.k_proc, "conversion"), (1, self.d_proc, "swap")],
		)
		self.assertIn(
			frozenset({("Dia", _attribute_value(self.dia)), ("Colour", self.red)}), final_combos(cpd)
		)

	def test_manual_generic_cloth_ipd_builds_colour_reference_matrices(self):
		"""Manual Desk//web entry uses only the generic Fabric Processes tables.

		Saving/approving that document must build the same exact colour-reference
		knitting matrices as the Lot popup path; hidden legacy tab rows are not a
		prerequisite.
		"""
		blue = _ensure_iav("Colour", "_Test Manual Blue CPD")
		grey_melange = _ensure_iav("Colour", "_Test Manual Grey Melange CPD")
		dia2 = _ensure_iav("Dia", "_Test Manual 20 Dia CPD")
		yarn_b = _ensure_item("_Test Manual Yarn B CPD")

		cpd = frappe.new_doc("YRP Item Production Detail")
		cpd.item = self.cloth
		cpd.is_cloth_item = 1
		cpd.approval_status = "Approved"
		cpd.yarn_item = self.yarn
		cpd.append(
			"yarn_ratio_details",
			{
				"yarn_item": self.yarn,
				"ratio": 100,
			},
		)
		for colour, yarn in ((self.red, self.yarn), (blue, yarn_b)):
			cpd.append(
				"colour_yarn_recipes",
				{
					"cloth_item": self.cloth,
					"colour": colour,
					"yarn_item": yarn,
					"ratio": 100,
				},
			)
		cpd.append(
			"fabric_processes",
			{
				"sequence": 10,
				"fabric_process": self.k_proc,
				"input_item": self.yarn,
				"output_item": self.cloth,
				"quantity_ratio": 3,
			},
		)
		cpd.append(
			"fabric_processes",
			{
				"sequence": 20,
				"fabric_process": self.d_proc,
				"input_item": self.cloth,
				"output_item": self.cloth,
				"quantity_ratio": 1,
			},
		)
		for mapping_index, dia in enumerate((_attribute_value(self.dia), dia2)):
			cpd.append(
				"fabric_value_mappings",
				{
					"sequence": 10,
					"mapping_index": mapping_index,
					"attribute": "Dia",
					"role": "Introduce",
					"to_value": dia,
				},
			)
		for mapping_index, (dia, source, target) in enumerate(
			(
				(_attribute_value(self.dia), self.greige, self.red),
				(dia2, grey_melange, blue),
			)
		):
			cpd.append(
				"fabric_value_mappings",
				{
					"sequence": 20,
					"mapping_index": mapping_index,
					"attribute": "Colour",
					"role": "Change",
					"from_value": source,
					"to_value": target,
				},
			)
			cpd.append(
				"fabric_value_mappings",
				{
					"sequence": 20,
					"mapping_index": mapping_index,
					"attribute": "Dia",
					"role": "Pin",
					"from_value": dia,
					"to_value": dia,
				},
			)
		with allow_generated_cloth_ipd_insert():
			cpd.insert(ignore_permissions=True)
		cpd.reload()

		self.assertEqual(cpd.get("knitting_dia_details"), [])
		self.assertEqual(cpd.get("dyeing_colour_details"), [])
		self.assertEqual(
			get_knitting_output_colour_map(cpd),
			{self.red: self.greige, blue: grey_melange},
		)
		knit_matrices = frappe.get_all(
			"YRP IPD Process Matrix",
			filters={"ipd": cpd.name, "process_name": self.k_proc},
			fields=["name", "reference_item_variant"],
		)
		self.assertEqual(len(knit_matrices), 2)
		references = {
			frozenset(
				(row.attribute, _attribute_value(row.attribute_value))
				for row in frappe.get_doc("Item", matrix.reference_item_variant).attributes
			)
			for matrix in knit_matrices
		}
		self.assertEqual(
			references,
			{
				frozenset({("Dia", _attribute_value(self.dia)), ("Colour", self.red)}),
				frozenset({("Dia", dia2), ("Colour", blue)}),
			},
		)
		self.assertTrue(
			frappe.db.exists(
				"YRP IPD Process Matrix",
				{"ipd": cpd.name, "process_name": self.d_proc},
			)
		)

	def test_manual_generic_exact_route_changes_dia_without_fake_dyeing(self):
		"""Manual Desk/web data can express final 22 Dia cloth that is received
		from knitting as 18 Dia in its final colour.

		The exact route must build a direct knitting reference, bypass Dyeing,
		and reach the finished Dia through a real data-configured Dia process.
		"""
		amel = _ensure_iav("Colour", "_Test Manual Direct AMEL CPD")
		knitting_dia = _ensure_iav("Dia", "_Test Manual Direct 18 Dia CPD")
		final_dia = _ensure_iav("Dia", "_Test Manual Direct 22 Dia CPD")
		amel_yarn = _ensure_item("_Test Manual Direct AMEL Yarn CPD")
		compacting = _ensure_process("_Test Manual Direct Compact CPD")

		cpd = frappe.new_doc("YRP Item Production Detail")
		cpd.item = self.cloth
		cpd.is_cloth_item = 1
		cpd.approval_status = "Approved"
		cpd.yarn_item = self.yarn
		cpd.append(
			"yarn_ratio_details",
			{
				"yarn_item": self.yarn,
				"ratio": 100,
			},
		)
		for colour, yarn in (
			(self.red, self.yarn),
			(amel, amel_yarn),
		):
			cpd.append(
				"colour_yarn_recipes",
				{
					"cloth_item": self.cloth,
					"colour": colour,
					"yarn_item": yarn,
					"ratio": 100,
				},
			)
		for route in (
			{
				"finished_colour": self.red,
				"finished_dia": _attribute_value(self.dia),
				"knitting_output_colour": self.greige,
				"knitting_output_dia": _attribute_value(self.dia),
			},
			{
				"finished_colour": amel,
				"finished_dia": final_dia,
				"knitting_output_colour": amel,
				"knitting_output_dia": knitting_dia,
			},
		):
			cpd.append("fabric_routes", route)
		for sequence, process in (
			(10, self.k_proc),
			(20, self.d_proc),
			(30, compacting),
		):
			cpd.append(
				"fabric_processes",
				{
					"sequence": sequence,
					"fabric_process": process,
					"input_item": self.yarn if sequence == 10 else self.cloth,
					"output_item": self.cloth,
					"quantity_ratio": 3 if sequence == 10 else 1,
				},
			)
		for mapping_index, dia in enumerate((_attribute_value(self.dia), knitting_dia)):
			cpd.append(
				"fabric_value_mappings",
				{
					"sequence": 10,
					"mapping_index": mapping_index,
					"attribute": "Dia",
					"role": "Introduce",
					"to_value": dia,
				},
			)
		cpd.append(
			"fabric_value_mappings",
			{
				"sequence": 20,
				"mapping_index": 0,
				"attribute": "Colour",
				"role": "Change",
				"from_value": self.greige,
				"to_value": self.red,
			},
		)
		cpd.append(
			"fabric_value_mappings",
			{
				"sequence": 20,
				"mapping_index": 0,
				"attribute": "Dia",
				"role": "Pin",
				"from_value": _attribute_value(self.dia),
				"to_value": _attribute_value(self.dia),
			},
		)
		cpd.append(
			"fabric_value_mappings",
			{
				"sequence": 30,
				"mapping_index": 0,
				"attribute": "Dia",
				"role": "Change",
				"from_value": knitting_dia,
				"to_value": final_dia,
			},
		)
		cpd.append(
			"fabric_value_mappings",
			{
				"sequence": 30,
				"mapping_index": 0,
				"attribute": "Colour",
				"role": "Pin",
				"from_value": amel,
				"to_value": amel,
			},
		)
		with allow_generated_cloth_ipd_insert():
			cpd.insert(ignore_permissions=True)
		cpd.reload()

		knit_references = {
			frozenset(
				(row.attribute, _attribute_value(row.attribute_value))
				for row in frappe.get_doc("Item", matrix.reference_item_variant).attributes
			)
			for matrix in frappe.get_all(
				"YRP IPD Process Matrix",
				filters={"ipd": cpd.name, "process_name": self.k_proc},
				fields=["reference_item_variant"],
			)
		}
		self.assertEqual(
			knit_references,
			{
				frozenset({("Dia", _attribute_value(self.dia)), ("Colour", self.red)}),
				frozenset({("Dia", final_dia), ("Colour", amel)}),
			},
		)
		dye_references = frappe.get_all(
			"YRP IPD Process Matrix",
			filters={"ipd": cpd.name, "process_name": self.d_proc},
			pluck="reference_item_variant",
		)
		self.assertEqual(len(dye_references), 1)
		self.assertEqual(
			{
				row.attribute: _attribute_value(row.attribute_value)
				for row in frappe.get_doc("Item", dye_references[0]).attributes
			},
			{"Dia": _attribute_value(self.dia), "Colour": self.red},
		)
		compact_matrix = frappe.get_doc(
			"YRP IPD Process Matrix",
			{"ipd": cpd.name, "process_name": compacting},
		)
		compact_group = next(iter(compact_matrix.get_combinations_grouped().values()))
		self.assertEqual(
			compact_group["input"][0]["attrs"],
			{"Colour": amel, "Dia": knitting_dia},
		)
		self.assertEqual(
			compact_group["output"][0]["attrs"],
			{"Colour": amel, "Dia": final_dia},
		)

	def _link_owning_lot(self, cpd_name, suffix):
		return frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": f"_Test Own CPD Lot {suffix} {frappe.generate_hash(length=6)}",
				"lot_fabric_details": [{"cloth_item": self.cloth, "production_detail": cpd_name}],
			}
		).insert(ignore_permissions=True)

	def test_rebuild_preserves_custom_fabric_steps(self):
		"""A manually-added generic step OUTSIDE the managed tab sequences
		(10/20/30) — e.g. an in-chain Washing at seq 40 — must survive a
		re-build of the lot's own unshared CPD; the managed rows are refreshed
		(new dia appears)."""
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		lot = self._link_owning_lot(cpd_name, "CustomStep")
		wash = _ensure_process("_Test Wash CPD")
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		cpd.append(
			"fabric_processes",
			{
				"sequence": 40,
				"fabric_process": wash,
				"input_item": self.cloth,
				"output_item": self.cloth,
				"quantity_ratio": 1,
			},
		)
		_save_generated_cpd(cpd)

		dia2 = _ensure_iav("Dia", "_Test 70 Dia CPD")
		rebuilt = _find_or_create_cpd(
			self.cloth,
			dict(self.selection, production_detail=cpd_name),
			{(_attribute_value(self.dia), self.red): 1.0, (dia2, self.red): 1.0},
			rebuilding_lot=lot.name,
		)
		self.assertEqual(rebuilt, cpd_name)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		by_seq = {r.sequence: r for r in cpd.fabric_processes}
		self.assertEqual(set(by_seq), {10, 20, 40})
		self.assertEqual(by_seq[40].fabric_process, wash)
		knit_dias = {
			r.to_value for r in cpd.fabric_value_mappings if r.sequence == 10 and r.role == "Introduce"
		}
		self.assertEqual(knit_dias, {_attribute_value(self.dia), dia2})

	def test_blank_yarn_rebuild_clears_stale_managed_rows(self):
		"""Review follow-up (Important #1): a REBUILD with a blank yarn on a
		lot's own unshared CPD whose managed rows were persisted earlier must
		CLEAR them — leaving them would serve a stale chain (old yarn input,
		new dias missing from the Introduce mappings -> opaque reachability
		failure). With the table emptied the adapter serves the fresh tabs,
		pre-fix behavior exactly."""
		orig_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		lot = self._link_owning_lot(orig_name, "BlankYarn")
		dia2 = _ensure_iav("Dia", "_Test 70 Dia CPD")
		cpd_name = _find_or_create_cpd(
			self.cloth,
			dict(self.selection, yarn_item=None, production_detail=orig_name),
			{(_attribute_value(self.dia), self.red): 1.0, (dia2, self.red): 1.0},
			rebuilding_lot=lot.name,
		)
		self.assertEqual(cpd_name, orig_name)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		self.assertEqual(cpd.get("fabric_processes"), [])
		self.assertEqual(cpd.get("fabric_value_mappings"), [])
		self.assertEqual([s["process_name"] for s in get_fabric_steps(cpd)], [self.k_proc, self.d_proc])
		self.assertIn(frozenset({("Dia", dia2), ("Colour", self.red)}), final_combos(cpd))

	def test_blank_yarn_rebuild_throws_when_custom_steps_present(self):
		"""Review follow-up (Important #1): when the lot's own CPD ALSO carries
		custom unmanaged steps, clearing only the managed rows would leave a
		partial table that drops knitting/dyeing from the chain — refuse loudly."""
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		lot = self._link_owning_lot(cpd_name, "BlankYarnCustom")
		wash = _ensure_process("_Test Wash CPD")
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		cpd.append(
			"fabric_processes",
			{
				"sequence": 40,
				"fabric_process": wash,
				"input_item": self.cloth,
				"output_item": self.cloth,
				"quantity_ratio": 1,
			},
		)
		_save_generated_cpd(cpd)
		with self.assertRaisesRegex(frappe.ValidationError, "[Yy]arn"):
			_find_or_create_cpd(
				self.cloth,
				dict(self.selection, yarn_item=None, production_detail=cpd_name),
				self.tuples,
				rebuilding_lot=lot.name,
			)

	def test_rebuild_renumbers_child_idx(self):
		"""Review follow-up (Important #2): kept rows retain their old idx while
		appended rows get idx=len(table) — a preserve-rebuild would persist
		DUPLICATE idx values and the Desk grid (ordered by idx) could render
		the chain out of order. After a rebuild the fabric_processes idx must
		be unique, gapless and sequence-ordered."""
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		lot = self._link_owning_lot(cpd_name, "RenumberIdx")
		wash = _ensure_process("_Test Wash CPD")
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		cpd.append(
			"fabric_processes",
			{
				"sequence": 40,
				"fabric_process": wash,
				"input_item": self.cloth,
				"output_item": self.cloth,
				"quantity_ratio": 1,
			},
		)
		_save_generated_cpd(cpd)
		rebuilt = _find_or_create_cpd(
			self.cloth,
			dict(self.selection, production_detail=cpd_name),
			self.tuples,
			rebuilding_lot=lot.name,
		)
		self.assertEqual(rebuilt, cpd_name)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		rows = sorted(cpd.fabric_processes, key=lambda r: r.idx)
		self.assertEqual([r.idx for r in rows], [1, 2, 3])
		self.assertEqual([r.sequence for r in rows], [10, 20, 40])
		vm_rows = sorted(cpd.fabric_value_mappings, key=lambda r: r.idx)
		self.assertEqual([r.idx for r in vm_rows], list(range(1, len(vm_rows) + 1)))

	def test_blank_yarn_skips_persisting_but_keeps_chain(self):
		"""input_item is REQD on IPD Fabric Process, and a PARTIAL persist
		would disable the tab adapter and drop steps from the chain. With a
		blank yarn nothing is persisted — the CPD still saves and the chain
		still resolves through the adapter."""
		sel = dict(self.selection, yarn_item=None)
		cpd_name = _find_or_create_cpd(self.cloth, sel, self.tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		self.assertEqual(cpd.get("fabric_processes"), [])
		self.assertEqual(cpd.get("fabric_value_mappings"), [])
		self.assertEqual([s["process_name"] for s in get_fabric_steps(cpd)], [self.k_proc, self.d_proc])

	# ------------------------------------------------------------------
	# Multi-colour fan-out (piece-dyed: ONE greige at ONE dia dyed into
	# SEVERAL colours) — the owner-approved relaxation of the old
	# one-colour-per-(dia, greige) validate_swap_rows rule (task-6 Finding #1).
	# ------------------------------------------------------------------

	def test_multicolour_fanout_seeds_one_dyeing_row_per_colour(self):
		"""(a) A cloth CPD with dyeing rows {dia, greige->Red} + {dia, greige->Blue}
		must VALIDATE and SAVE — one dyeing_colour_details row per demanded
		(dia, colour), all fanned out from the same greige."""
		blue = _ensure_iav("Colour", "_Test Blue CPD")
		tuples = {(_attribute_value(self.dia), self.red): 30.0, (_attribute_value(self.dia), blue): 20.5}
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		self.assertEqual(
			[_attribute_value(r.dia) for r in cpd.knitting_dia_details], [_attribute_value(self.dia)]
		)
		self.assertEqual(
			{
				(_attribute_value(r.dia), _attribute_value(r.from_colour), _attribute_value(r.to_colour))
				for r in cpd.dyeing_colour_details
			},
			{
				(_attribute_value(self.dia), self.greige, self.red),
				(_attribute_value(self.dia), self.greige, blue),
			},
		)

	def test_multicolour_fanout_matrices_and_final_combos_cover_both(self):
		"""(b) The dyeing matrix must emit ONE group per (dia, to_colour) —
		distinct outputs — and final_combos must contain both fan-out combos."""
		blue = _ensure_iav("Colour", "_Test Blue CPD")
		tuples = {(_attribute_value(self.dia), self.red): 30.0, (_attribute_value(self.dia), blue): 20.5}
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)

		combos = final_combos(cpd)
		self.assertIn(frozenset({("Dia", _attribute_value(self.dia)), ("Colour", self.red)}), combos)
		self.assertIn(frozenset({("Dia", _attribute_value(self.dia)), ("Colour", blue)}), combos)

		dye_matrix = frappe.get_doc("YRP IPD Process Matrix", {"ipd": cpd_name, "process_name": self.d_proc})
		outputs = set()
		for _idx, group in dye_matrix.get_combinations_grouped().items():
			out = (group.get("output") or [{}])[0]
			outputs.add(frozenset((out.get("attrs") or {}).items()))
		# one group per (dia, to_colour); no duplicate output projections, so the
		# backward solver never sees AMBIGUOUS for fan-out demand
		self.assertEqual(
			outputs,
			{
				frozenset({("Dia", _attribute_value(self.dia)), ("Colour", self.red)}),
				frozenset({("Dia", _attribute_value(self.dia)), ("Colour", blue)}),
			},
		)

	def test_duplicate_exact_dyeing_rows_still_rejected(self):
		"""(c) The relaxation keeps the REAL invariant: an exact duplicate
		(dia, from_colour, to_colour) row is meaningless and would build two
		identical matrix groups (AMBIGUOUS at solve time) — still rejected."""
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		cpd.append(
			"dyeing_colour_details",
			{"dia": _attribute_value(self.dia), "from_colour": self.greige, "to_colour": self.red},
		)
		with self.assertRaisesRegex(frappe.ValidationError, "duplicate mapping"):
			_save_generated_cpd(cpd)

	def test_changed_knitting_output_creates_new_cpd_version(self):
		"""An output-colour change never mutates a CPD referenced by an earlier
		Lot. The builder creates a second operational profile and preserves both
		exact routes."""
		first = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		other_greige = _ensure_iav("Colour", "_Test Other Greige CPD")
		drift_selection = dict(self.selection, greige_colour=other_greige)
		second = _find_or_create_cpd(self.cloth, drift_selection, self.tuples)

		self.assertNotEqual(first, second)
		first_doc = frappe.get_doc("YRP Item Production Detail", first)
		second_doc = frappe.get_doc("YRP Item Production Detail", second)
		self.assertEqual(_attribute_value(first_doc.dyeing_colour_details[0].from_colour), self.greige)
		self.assertEqual(_attribute_value(second_doc.dyeing_colour_details[0].from_colour), other_greige)

	def test_linked_cpd_is_versioned_when_a_new_exact_route_is_added(self):
		"""Adding a Dia route for a later Lot must not widen the matrices used
		by an earlier Lot or its Work Orders."""
		other_dia = _ensure_iav("Dia", "_Test 22 Dia Version CPD")
		recipe = [
			{
				"colour": self.red,
				"yarn_item": self.yarn,
				"ratio": 100,
			}
		]
		first_route = {
			"finished_dia": _attribute_value(self.dia),
			"finished_colour": self.red,
			"knitting_output_dia": _attribute_value(self.dia),
			"knitting_output_colour": self.greige,
		}
		first_selection = {
			**self.selection,
			"colour_yarn_recipes": recipe,
			"fabric_routes": [first_route],
		}
		first = _find_or_create_cpd(
			self.cloth, first_selection, {(_attribute_value(self.dia), self.red): 50.9}
		)
		lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": "_Test CPD Versioned Route Lot",
				"lot_fabric_details": [
					{
						"cloth_item": self.cloth,
						"production_detail": first,
					}
				],
			}
		).insert(ignore_permissions=True)
		self.assertTrue(lot.name)

		second_route = {
			"finished_dia": other_dia,
			"finished_colour": self.red,
			"knitting_output_dia": other_dia,
			"knitting_output_colour": self.greige,
		}
		second_selection = {
			**first_selection,
			"fabric_routes": [first_route, second_route],
		}
		second = _find_or_create_cpd(
			self.cloth,
			second_selection,
			{
				(_attribute_value(self.dia), self.red): 50.9,
				(other_dia, self.red): 12.0,
			},
		)

		self.assertNotEqual(first, second)
		self.assertEqual(
			len(frappe.get_doc("YRP Item Production Detail", first).fabric_routes),
			1,
		)
		self.assertEqual(
			len(frappe.get_doc("YRP Item Production Detail", second).fabric_routes),
			2,
		)

	def test_knitting_output_mapping_requires_every_finished_colour(self):
		blue = _ensure_iav("Colour", "_Test Blue Output CPD")
		grey = _ensure_iav("Colour", "_Test Grey Output CPD")
		rows = _normalize_knitting_output_colours(
			{
				"knitting_output_colours": [
					{"colour": self.red, "knitting_output_colour": self.greige},
					{"colour": blue, "knitting_output_colour": grey},
				]
			},
			[self.red, blue],
		)
		self.assertEqual(
			rows,
			[
				{"colour": self.red, "knitting_output_colour": self.greige},
				{"colour": blue, "knitting_output_colour": grey},
			],
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Missing"):
			_normalize_knitting_output_colours(
				{
					"knitting_output_colours": [
						{"colour": self.red, "knitting_output_colour": self.greige},
					]
				},
				[self.red, blue],
			)

	def test_multiple_knitting_output_colours_build_exact_routes(self):
		blue = _ensure_iav("Colour", "_Test Blue Routed CPD")
		grey_melange = _ensure_iav("Colour", "_Test Grey Melange CPD")
		yarn_b = _ensure_item("_Test Routed Yarn B CPD")
		selection = dict(
			self.selection,
			greige_colour=None,
			yarns=[{"yarn_item": self.yarn, "ratio": 100}],
			colour_yarn_recipes=[
				{"colour": self.red, "yarn_item": self.yarn, "ratio": 100},
				{"colour": blue, "yarn_item": yarn_b, "ratio": 100},
			],
			knitting_output_colours=[
				{"colour": self.red, "knitting_output_colour": self.greige},
				{"colour": blue, "knitting_output_colour": grey_melange},
			],
		)
		cpd_name = _find_or_create_cpd(
			self.cloth,
			selection,
			{(_attribute_value(self.dia), self.red): 30.0, (_attribute_value(self.dia), blue): 20.0},
		)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)

		self.assertEqual(
			{
				(_attribute_value(row.from_colour), _attribute_value(row.to_colour))
				for row in cpd.dyeing_colour_details
			},
			{(self.greige, self.red), (grey_melange, blue)},
		)
		self.assertEqual(
			get_knitting_output_colour_map(cpd),
			{self.red: self.greige, blue: grey_melange},
		)
		self.assertEqual(
			get_knitting_output_colour(cpd, blue, _attribute_value(self.dia)),
			grey_melange,
		)
		knit_matrices = frappe.get_all(
			"YRP IPD Process Matrix",
			filters={"ipd": cpd_name, "process_name": self.k_proc},
			fields=["name", "reference_item_variant"],
		)
		self.assertEqual(len(knit_matrices), 2)
		self.assertTrue(all(row.reference_item_variant for row in knit_matrices))

	def test_mixed_direct_colour_route_bypasses_dyeing(self):
		"""A single CPD can branch: Greige -> Red needs dyeing, while AMEL is
		already final at knitting and must create no dyeing plan/matrix row."""
		amel = _ensure_iav("Colour", "_Test AMEL Direct CPD")
		knitting_dia = _ensure_iav("Dia", "_Test 18 Dia Direct CPD")
		final_dia = _ensure_iav("Dia", "_Test 22 Dia Direct CPD")
		amel_yarn = _ensure_item("_Test AMEL Yarn CPD")
		compacting = _ensure_process("_Test Compact CPD")
		selection = dict(
			self.selection,
			greige_colour=None,
			compacting_process=compacting,
			yarns=[{"yarn_item": self.yarn, "ratio": 100}],
			colour_yarn_recipes=[
				{"colour": self.red, "yarn_item": self.yarn, "ratio": 100},
				{"colour": amel, "yarn_item": amel_yarn, "ratio": 100},
			],
			fabric_routes=[
				{
					"finished_colour": self.red,
					"finished_dia": _attribute_value(self.dia),
					"knitting_output_colour": self.greige,
					"knitting_output_dia": _attribute_value(self.dia),
				},
				{
					"finished_colour": amel,
					"finished_dia": final_dia,
					"knitting_output_colour": amel,
					"knitting_output_dia": knitting_dia,
				},
			],
		)
		demand = {
			(self.cloth, _attribute_value(self.dia), self.red): 30.0,
			(self.cloth, final_dia, amel): 20.0,
		}
		lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": "_Test CPD Lot Direct Colour",
			}
		).insert(ignore_permissions=True)
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			build_cloth_programs(lot.name, [selection])

		lot.reload()
		fabric = next(row for row in lot.lot_fabric_details if row.cloth_item == self.cloth)
		self.assertEqual(fabric.plan_status, "Built")
		cpd = frappe.get_doc("YRP Item Production Detail", fabric.production_detail)
		self.assertEqual(
			{
				(
					_attribute_value(row.dia),
					_attribute_value(row.from_colour),
					_attribute_value(row.to_colour),
				)
				for row in cpd.dyeing_colour_details
			},
			{
				(_attribute_value(self.dia), self.greige, self.red),
				(knitting_dia, amel, amel),
			},
		)
		self.assertEqual(
			{
				(_attribute_value(row.colour), _attribute_value(row.from_dia), _attribute_value(row.to_dia))
				for row in cpd.compacting_dia_details
			},
			{(amel, knitting_dia, final_dia)},
		)
		self.assertEqual(
			get_knitting_output_colour_map(cpd),
			{self.red: self.greige, amel: amel},
		)

		dye_matrix = frappe.get_doc(
			"YRP IPD Process Matrix",
			{"ipd": cpd.name, "process_name": self.d_proc},
		)
		dye_groups = list(dye_matrix.get_combinations_grouped().values())
		self.assertEqual(len(dye_groups), 1)
		self.assertEqual(
			dye_groups[0]["output"][0]["attrs"],
			{"Colour": self.red, "Dia": _attribute_value(self.dia)},
		)
		self.assertEqual(
			final_combos(cpd),
			{
				frozenset({("Dia", _attribute_value(self.dia)), ("Colour", self.red)}),
				frozenset({("Dia", final_dia), ("Colour", amel)}),
			},
		)

		dye_outputs = {
			(_attribute_value(row.dia), _attribute_value(row.colour)): flt(row.planned_weight)
			for row in lot.lot_fabric_step_ledger
			if row.cloth_item == self.cloth and row.process_name == self.d_proc and row.side == "Output"
		}
		self.assertEqual(dye_outputs, {(_attribute_value(self.dia), self.red): 30.0})
		knit_outputs = {
			(_attribute_value(row.dia), _attribute_value(row.colour)): flt(row.planned_weight)
			for row in lot.lot_fabric_step_ledger
			if row.cloth_item == self.cloth and row.process_name == self.k_proc and row.side == "Output"
		}
		self.assertEqual(
			knit_outputs,
			{
				(_attribute_value(self.dia), self.greige): 30.0,
				(knitting_dia, amel): 20.0,
			},
		)
		compact_outputs = {
			(_attribute_value(row.dia), _attribute_value(row.colour)): flt(row.planned_weight)
			for row in lot.lot_fabric_step_ledger
			if row.cloth_item == self.cloth and row.process_name == compacting and row.side == "Output"
		}
		self.assertEqual(compact_outputs, {(final_dia, amel): 20.0})

		display = fetch_fabric_program_details(lot)[0]
		displayed_routes = {
			(_attribute_value(row["finished_colour"]), _attribute_value(row["finished_dia"])): (
				_attribute_value(row["knitting_output_colour"]),
				_attribute_value(row["knitting_output_dia"]),
				flt(row["weight"]),
			)
			for row in display["program"]
		}
		self.assertEqual(
			displayed_routes,
			{
				(self.red, _attribute_value(self.dia)): (
					self.greige,
					_attribute_value(self.dia),
					30.0,
				),
				(amel, final_dia): (
					amel,
					knitting_dia,
					20.0,
				),
			},
		)

	def test_solve_chain_backward_splits_kg_per_colour(self):
		"""Fan-out demand solves without ambiguity: dyeing outputs stay split per
		colour, the greige (dyeing input / knitting output) SUMS the colours, and
		the yarn figure scales by cloth_per_kg_yarn."""
		blue = _ensure_iav("Colour", "_Test Blue CPD")
		tuples = {(_attribute_value(self.dia), self.red): 30.0, (_attribute_value(self.dia), blue): 20.5}
		cpd_name = _find_or_create_cpd(self.cloth, self.selection, tuples)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)

		red_key = frozenset({("Dia", _attribute_value(self.dia)), ("Colour", self.red)})
		blue_key = frozenset({("Dia", _attribute_value(self.dia)), ("Colour", blue)})
		step_plans, unreachable = solve_chain_backward(cpd, {red_key: 30.0, blue_key: 20.5})
		self.assertEqual(unreachable, [])
		self.assertEqual([p["process_name"] for p in step_plans], [self.k_proc, self.d_proc])
		knit, dye = step_plans
		self.assertAlmostEqual(dye["outputs"][red_key], 30.0, places=3)
		self.assertAlmostEqual(dye["outputs"][blue_key], 20.5, places=3)
		greige_key = frozenset({("Dia", _attribute_value(self.dia)), ("Colour", self.greige)})
		self.assertAlmostEqual(dye["inputs"][greige_key], 50.5, places=3)
		self.assertAlmostEqual(knit["outputs"][greige_key], 50.5, places=3)
		# yarn (attr-less conversion input) = greige kg / cloth_per_kg_yarn (3.0)
		self.assertAlmostEqual(knit["inputs"][frozenset()], 50.5 / 3.0, places=3)

	def test_build_cloth_programs_multicolour_end_to_end(self):
		"""(d) The whitelisted orchestrator on multi-colour demand: requirements
		SPLIT per (dia, colour) (not collapsed), plan Built, knitting program per
		route uses MRP whole-kg rounding, ledger carries one dyeing output per
		colour."""
		blue = _ensure_iav("Colour", "_Test Blue CPD")
		lot = frappe.get_doc({"doctype": "SD YRP Lot", "lot_name": "_Test CPD Lot Multi"}).insert(
			ignore_permissions=True
		)
		demand = {
			(self.cloth, _attribute_value(self.dia), self.red): 30.0,
			(self.cloth, _attribute_value(self.dia), blue): 20.5,
		}
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			res = build_cloth_programs(lot.name, [self.selection])
		self.assertEqual(res["cloths_built"], 1)
		lot.reload()

		fab = [f for f in lot.lot_fabric_details if f.cloth_item == self.cloth]
		self.assertEqual(len(fab), 1)
		self.assertEqual(fab[0].plan_status, "Built")

		reqs = {
			(_attribute_value(r.dia), _attribute_value(r.colour)): flt(r.weight)
			for r in lot.lot_fabric_requirements
			if r.cloth_item == self.cloth
		}
		self.assertEqual(
			set(reqs), {(_attribute_value(self.dia), self.red), (_attribute_value(self.dia), blue)}
		)
		self.assertAlmostEqual(reqs[(_attribute_value(self.dia), self.red)], 30.0, places=3)
		self.assertAlmostEqual(reqs[(_attribute_value(self.dia), blue)], 20.5, places=3)

		programs = {
			(_attribute_value(r.dia), _attribute_value(r.colour)): flt(r.weight)
			for r in lot.lot_fabric_programs
			if r.cloth_item == self.cloth
		}
		self.assertEqual(
			set(programs),
			{
				(_attribute_value(self.dia), self.red),
				(_attribute_value(self.dia), blue),
			},
		)
		self.assertAlmostEqual(programs[(_attribute_value(self.dia), self.red)], 30.0, places=3)
		self.assertAlmostEqual(programs[(_attribute_value(self.dia), blue)], 20.0, places=3)

		dye_out = {
			(_attribute_value(r.dia), _attribute_value(r.colour)): flt(r.planned_weight)
			for r in lot.lot_fabric_step_ledger
			if r.cloth_item == self.cloth and r.process_name == self.d_proc and r.side == "Output"
		}
		self.assertAlmostEqual(dye_out[(_attribute_value(self.dia), self.red)], 30.0, places=3)
		self.assertAlmostEqual(dye_out[(_attribute_value(self.dia), blue)], 20.5, places=3)
		knit_out = [
			flt(r.planned_weight)
			for r in lot.lot_fabric_step_ledger
			if r.cloth_item == self.cloth
			and r.process_name == self.k_proc
			and r.side == "Output"
			and _attribute_value(r.dia) == _attribute_value(self.dia)
			and _attribute_value(r.colour) == self.greige
		]
		self.assertAlmostEqual(sum(knit_out), 50.5, places=3)

	def test_ensure_lot_fabric_detail_find_or_append(self):
		lot = frappe.new_doc("SD YRP Lot")
		_ensure_lot_fabric_detail(lot, self.cloth, "CPD-X")
		_ensure_lot_fabric_detail(lot, self.cloth, "CPD-Y")  # same cloth -> update, no dup
		self.assertEqual(len(lot.lot_fabric_details), 1)
		self.assertEqual(lot.lot_fabric_details[0].production_detail, "CPD-Y")

	def test_requirement_payload_shape(self):
		payload = _requirement_payload({self.cloth: {(_attribute_value(self.dia), self.red): 50.9}})
		self.assertEqual(
			payload,
			[
				{
					"cloth_item": self.cloth,
					"requirement": [{"dia": _attribute_value(self.dia), "colour": self.red, "weight": 50.9}],
				}
			],
		)

	def test_recalculate_preserves_ipd_and_receipts_and_updates_demand(self):
		lot = frappe.get_doc({"doctype": "SD YRP Lot", "lot_name": "_Test Recalculate CPD"}).insert(
			ignore_permissions=True
		)
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 50.9}
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			build_cloth_programs(lot.name, [self.selection], excess_percentage=10)
		lot.reload()
		ipd_name = lot.lot_fabric_details[0].production_detail
		before = frappe.get_doc("YRP Item Production Detail", ipd_name).as_dict()
		program = lot.lot_fabric_programs[0]
		frappe.db.set_value("SD YRP Lot Fabric Program", program.name, "received_weight", 5)
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 101.8}
		with (
			patch.object(cloth_program, "compute_cloth_demand", return_value=demand),
			patch.object(
				cloth_program, "_find_or_create_cpd", side_effect=AssertionError("Must not rebuild IPD")
			),
		):
			cloth_program.recalculate_cloth_program(lot.name)
			cloth_program.recalculate_cloth_program(lot.name)
		lot.reload()
		self.assertAlmostEqual(lot.lot_fabric_requirements[0].weight, 101.8, places=3)
		self.assertAlmostEqual(sum(r.weight for r in lot.lot_fabric_programs), 112, places=3)
		self.assertAlmostEqual(sum(r.received_weight for r in lot.lot_fabric_programs), 5)
		self.assertEqual(lot.lot_fabric_details[0].production_detail, ipd_name)
		self.assertEqual(before, frappe.get_doc("YRP Item Production Detail", ipd_name).as_dict())

	def test_recalculate_missing_ipd_does_not_create_one(self):
		lot = frappe.get_doc({"doctype": "SD YRP Lot", "lot_name": "_Test Recalculate Missing CPD"}).insert(
			ignore_permissions=True
		)
		with patch.object(
			cloth_program,
			"compute_cloth_demand",
			return_value={(self.cloth, _attribute_value(self.dia), self.red): 50},
		):
			with self.assertRaises(frappe.ValidationError):
				cloth_program.recalculate_cloth_program(lot.name)
		self.assertFalse(frappe.get_doc("SD YRP Lot", lot.name).lot_fabric_details)

	def test_build_cloth_programs_writes_requirements_and_plan(self):
		lot = frappe.get_doc({"doctype": "SD YRP Lot", "lot_name": "_Test CPD Lot"}).insert(
			ignore_permissions=True
		)
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 50.9}
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			res = build_cloth_programs(lot.name, [self.selection])
		self.assertEqual(res["cloths_built"], 1)
		lot.reload()
		fab = [f for f in lot.lot_fabric_details if f.cloth_item == self.cloth]
		self.assertEqual(len(fab), 1)
		self.assertEqual(
			frappe.db.get_value("YRP Item Production Detail", fab[0].production_detail, "approval_status"),
			"Not Approved",
		)
		# Cloth IPDs need no approval: the plan builds straight away.
		self.assertEqual(fab[0].plan_status, "Built")
		reqs = [r for r in lot.lot_fabric_requirements if r.cloth_item == self.cloth]
		self.assertEqual(len(reqs), 1)
		self.assertEqual(
			(_attribute_value(reqs[0].dia), _attribute_value(reqs[0].colour)),
			(_attribute_value(self.dia), self.red),
		)
		self.assertAlmostEqual(reqs[0].weight, 50.9, places=3)
		self.assertTrue(lot.lot_fabric_programs)  # WO knitting pre-seed
		self.assertTrue(lot.lot_fabric_step_ledger)  # CPD chain plan
		api_entries = get_fabric_program_details(lot.name)
		self.assertEqual(len(api_entries), 1)
		self.assertEqual(api_entries[0]["cloth_item"], self.cloth)
		self.assertEqual(len(api_entries[0]["program"]), 1)
		self.assertEqual(_attribute_value(api_entries[0]["program"][0]["finished_colour"]), self.red)
		self.assertEqual(
			_attribute_value(api_entries[0]["program"][0]["finished_dia"]), _attribute_value(self.dia)
		)

	def test_build_copies_synced_compacting_details_to_cloth_ipd(self):
		compacting_dia = _ensure_iav("Dia", "_Test 62 Dia Synced CPD")
		garment_name, _source = self._make_synced_compacting_source(compacting_dia)
		lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": "_Test CPD Lot Synced Compacting",
				"production_detail": garment_name,
			}
		).insert(ignore_permissions=True)
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 50.9}

		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			build_cloth_programs(lot.name, [self.selection])

		lot.reload()
		cpd_name = next(
			row.production_detail for row in lot.lot_fabric_details if row.cloth_item == self.cloth
		)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		self.assertEqual(
			[
				(
					_attribute_value(row.colour),
					_attribute_value(row.input_dia),
					_attribute_value(row.compacting_dia),
				)
				for row in cpd.compacting_reference_details
			],
			[(self.red, _attribute_value(self.dia), compacting_dia)],
		)

	def test_changed_synced_compacting_details_create_new_cpd_snapshot(self):
		first_dia = _ensure_iav("Dia", "_Test 62 Dia Snapshot CPD")
		second_dia = _ensure_iav("Dia", "_Test 64 Dia Snapshot CPD")
		garment_name, source = self._make_synced_compacting_source(first_dia)
		lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": "_Test CPD Lot Compacting Snapshot",
				"production_detail": garment_name,
			}
		).insert(ignore_permissions=True)
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 50.9}

		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			build_cloth_programs(lot.name, [self.selection])
			lot.reload()
			first_cpd_name = next(
				row.production_detail for row in lot.lot_fabric_details if row.cloth_item == self.cloth
			)
			# A sibling lot also references first_cpd_name so rebuilding lot with
			# updated compacting details must preserve first_cpd_name's snapshot.
			self._link_owning_lot(first_cpd_name, "CompactingSibling")

			frappe.db.set_value(
				"SD YRP IPD Compacting Details",
				source.compacting_details[0].name,
				"compacting_dia",
				second_dia,
			)
			build_cloth_programs(lot.name, [self.selection])

		lot.reload()
		second_cpd_name = next(
			row.production_detail for row in lot.lot_fabric_details if row.cloth_item == self.cloth
		)
		self.assertNotEqual(first_cpd_name, second_cpd_name)
		first_cpd = frappe.get_doc("YRP Item Production Detail", first_cpd_name)
		second_cpd = frappe.get_doc("YRP Item Production Detail", second_cpd_name)
		self.assertEqual(
			_attribute_value(first_cpd.compacting_reference_details[0].compacting_dia),
			first_dia,
		)
		self.assertEqual(
			_attribute_value(second_cpd.compacting_reference_details[0].compacting_dia),
			second_dia,
		)

	def test_build_uses_item_master_yarn_ratio_without_popup_recipe(self):
		yarn_b = _ensure_item("_Test Item Master Yarn B CPD")
		item = frappe.get_doc("Item", self.cloth)
		item.set("yarn_ratio_details", [])
		item.append(
			"yarn_ratio_details",
			{
				"yarn_item": self.yarn,
				"ratio": 60,
			},
		)
		item.append(
			"yarn_ratio_details",
			{
				"yarn_item": yarn_b,
				"ratio": 40,
			},
		)
		item.save(ignore_permissions=True)

		selection = {
			key: value
			for key, value in self.selection.items()
			if key not in {"yarn_item", "yarns", "colour_yarn_recipes"}
		}
		lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": "_Test CPD Lot Item Recipe",
			}
		).insert(ignore_permissions=True)
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 50.9}
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			build_cloth_programs(lot.name, [selection])

		cpd_name = frappe.db.get_value(
			"YRP Item Production Detail",
			{"item": self.cloth, "is_cloth_item": 1},
			"name",
		)
		cpd = frappe.get_doc("YRP Item Production Detail", cpd_name)
		self.assertEqual(
			[(row.yarn_item, flt(row.ratio)) for row in cpd.yarn_ratio_details],
			[(self.yarn, 60.0), (yarn_b, 40.0)],
		)
		self.assertEqual(
			[
				(_attribute_value(row.colour), row.yarn_item, flt(row.ratio))
				for row in cpd.colour_yarn_recipes
			],
			[
				(self.red, self.yarn, 60.0),
				(self.red, yarn_b, 40.0),
			],
		)

	def test_build_cloth_programs_applies_manual_excess_once(self):
		lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": "_Test CPD Lot Excess",
			}
		).insert(ignore_permissions=True)
		# Apply the excess to the exact route demand before matching MRP's
		# whole-kilogram display rule: 15.050 * 1.05 = 15.8025 -> 16.
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 15.05}
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand) as compute_demand:
			build_cloth_programs(lot.name, [self.selection])
			res = build_cloth_programs(lot.name, [self.selection], excess_percentage=5)
		self.assertEqual(compute_demand.call_count, 2)
		self.assertTrue(
			all(call.kwargs == {"apply_allowance": False} for call in compute_demand.call_args_list)
		)
		self.assertEqual(res["excess_percentage"], 5)
		lot.reload()
		self.assertEqual(flt(lot.cloth_excess_percentage), 5)
		requirement = next(r for r in lot.lot_fabric_requirements if r.cloth_item == self.cloth)
		program = next(r for r in lot.lot_fabric_programs if r.cloth_item == self.cloth)
		planned = sum(
			flt(r.planned_weight)
			for r in lot.lot_fabric_step_ledger
			if r.cloth_item == self.cloth and r.process_name == self.k_proc and r.side == "Output"
		)
		self.assertEqual(flt(requirement.weight, 3), 15.05)
		self.assertEqual(flt(planned, 3), 15.05)
		self.assertEqual(flt(program.weight), 16)

	def test_rebuild_does_not_replan_its_own_lot_from_the_ipd_hook(self):
		lot, sibling = (
			frappe.get_doc({"doctype": "SD YRP Lot", "lot_name": name}).insert(ignore_permissions=True)
			for name in ("_Test CPD Lot Rebuild Drift", "_Test CPD Lot Rebuild Sibling")
		)
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 15.05}
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			first = build_cloth_programs(sibling.name, [self.selection])
			build_cloth_programs(lot.name, [self.selection])
			with patch.object(
				fabric_plan, "build_fabric_plan", wraps=fabric_plan.build_fabric_plan
			) as build_plan:
				second = build_cloth_programs(lot.name, [self.selection])
		self.assertEqual(second["programs"][0]["cpd"], first["programs"][0]["cpd"])
		hook_lots = [call.args[0].name for call in build_plan.call_args_list if call.kwargs.get("ipd_doc")]
		lot_save_lots = [
			call.args[0].name for call in build_plan.call_args_list if not call.kwargs.get("ipd_doc")
		]
		# Exact shared match writes nothing to the shared CPD, so neither lot nor
		# sibling is replanned by the IPD on_update hook.
		self.assertEqual(hook_lots, [])
		self.assertIn(lot.name, lot_save_lots)
		lot.reload()
		program = next(r for r in lot.lot_fabric_programs if r.cloth_item == self.cloth)
		self.assertEqual(flt(program.weight), 15)

	def test_program_weight_rounding_matches_mrp_half_boundary(self):
		self.assertEqual(_round_program_weight(10.49), 10)
		self.assertEqual(_round_program_weight(10.5), 10)
		self.assertEqual(_round_program_weight(10.51), 11)

	def test_synced_added_weight_is_applied_after_percentage_rounding(self):
		lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": "_Test CPD Lot Added Weight",
				"cloth_program_additions": frappe.as_json(
					{
						"version": 1,
						"totals": [],
						"routes": [
							{
								"cloth_item": self.cloth,
								"requirement_type": "cloth",
								"accessory_name": None,
								"colour": self.red,
								"dia": _attribute_value(self.dia),
								"additional_weight": 4,
							}
						],
					}
				),
			}
		).insert(ignore_permissions=True)
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 15.05}
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			result = build_cloth_programs(lot.name, [self.selection], excess_percentage=5)

		lot.reload()
		program = next(row for row in lot.lot_fabric_programs if row.cloth_item == self.cloth)
		self.assertEqual(flt(program.weight), 20)
		self.assertEqual(result["manual_additional_weight"], 4)

	def test_synced_added_weight_keeps_negative_routes(self):
		additions = _synced_program_route_additions(
			{
				"routes": [
					{
						"cloth_item": self.cloth,
						"dia": _attribute_value(self.dia),
						"colour": self.red,
						"additional_weight": -1,
					}
				],
			}
		)
		self.assertEqual(additions, {(self.cloth, _attribute_value(self.dia), self.red): -1})

	def test_accessory_fabric_type_is_split_from_main_fabric_at_the_same_dia(self):
		# MRP F0826-38 shape: Folding accessory cloth gets its own Folding Fabric
		# row even when its cloth/Dia/Colour route equals the Main Fabric route.
		dia = _attribute_value(self.dia)
		lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": "_Test CPD Lot Accessory Split",
				"cloth_program_additions": frappe.as_json(
					{
						"routes": [
							{
								"cloth_item": self.cloth,
								"requirement_type": "accessory",
								"accessory_name": "Folding",
								"colour": self.red,
								"dia": dia,
								"additional_weight": 2,
							}
						],
					}
				),
			}
		).insert(ignore_permissions=True)
		by_type = {
			(self.cloth, dia, self.red, "Main Fabric"): 33.3,
			(self.cloth, dia, self.red, "Folding Fabric"): 80.0,
		}

		def demand(_lot, apply_allowance=True, by_fabric_type=False):
			if by_fabric_type:
				return by_type
			return {(self.cloth, dia, self.red): 113.3}

		with (
			patch.object(cloth_program, "compute_cloth_demand", side_effect=demand),
			patch.object(fabric_program, "compute_cloth_demand", side_effect=demand),
		):
			build_cloth_programs(lot.name, [self.selection], excess_percentage=4.8)
			lot.reload()
			program = next(row for row in lot.lot_fabric_programs if row.cloth_item == self.cloth)
			# round(113.3 * 1.048) + 2 added kg; MRP shows 35 Main + (84 + 2) Folding.
			self.assertEqual(flt(program.weight), 121)

			display = fetch_fabric_program_details(lot)[0]["program"][0]
			self.assertEqual(
				[(row["fabric_type"], row["weight"]) for row in display["fabric_split"]],
				[("Main Fabric", 35), ("Folding Fabric", 86)],
			)

			printed = get_cloth_program_print_data(lot.name)

		groups = printed["tables"][0]["fabric_groups"]
		self.assertEqual([group["fabric_type"] for group in groups], ["Main Fabric", "Folding Fabric"])
		self.assertEqual(
			[
				(route["fabric_type"], route["dia"], route["weights"])
				for group in groups
				for route in group["routes"]
			],
			[("Main Fabric", dia, {self.red: 35}), ("Folding Fabric", dia, {self.red: 86})],
		)
		self.assertEqual([group["additions"] for group in groups], [{self.red: 0}, {self.red: 2}])
		self.assertEqual(printed["tables"][0]["total"], 121)
		self.assertEqual(printed["display_totals"]["required_weight"], 113.3)

	def test_program_weight_rounds_each_fabric_type_like_mrp(self):
		# MRP rounds Main 10.4 -> 10 and Folding 10.4 -> 10 separately (20 kg),
		# not the merged 20.8 -> 21 kg.
		dia = _attribute_value(self.dia)
		lot = frappe.get_doc({"doctype": "SD YRP Lot", "lot_name": "_Test CPD Lot Type Rounding"}).insert(
			ignore_permissions=True
		)
		by_type = {
			(self.cloth, dia, self.red, "Main Fabric"): 10.4,
			(self.cloth, dia, self.red, "Folding Fabric"): 10.4,
		}

		def demand(_lot, apply_allowance=True, by_fabric_type=False):
			return by_type if by_fabric_type else {(self.cloth, dia, self.red): 20.8}

		with (
			patch.object(cloth_program, "compute_cloth_demand", side_effect=demand),
			patch.object(fabric_program, "compute_cloth_demand", side_effect=demand),
		):
			build_cloth_programs(lot.name, [self.selection])
		lot.reload()
		program = next(row for row in lot.lot_fabric_programs if row.cloth_item == self.cloth)
		self.assertEqual(flt(program.weight), 20)

	def test_split_program_weight_gives_manual_edits_to_main_fabric(self):
		fabric_types = {
			"Folding Fabric": {"weight": 84, "addition": 0},
			"Main Fabric": {"weight": 35, "addition": 0},
		}
		self.assertEqual(
			[(row["fabric_type"], row["weight"]) for row in split_program_weight(125, fabric_types)],
			[("Main Fabric", 41), ("Folding Fabric", 84)],
		)
		self.assertEqual(
			[(row["fabric_type"], row["weight"]) for row in split_program_weight(12, {})],
			[("Main Fabric", 12)],
		)
		self.assertEqual(
			[(row["fabric_type"], row["weight"]) for row in split_program_weight(60, fabric_types)],
			[("Main Fabric", 17.647), ("Folding Fabric", 42.353)],
		)

	def test_build_cloth_programs_rejects_negative_excess(self):
		lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": "_Test CPD Lot Negative Excess",
			}
		).insert(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be negative"):
			build_cloth_programs(lot.name, [self.selection], excess_percentage=-1)

	def test_build_cloth_programs_requires_dyeing_for_coloured_demand(self):
		# A route whose knitting output differs from the finished colour must
		# fail fast without dyeing (not with an opaque planner error).
		lot = frappe.get_doc({"doctype": "SD YRP Lot", "lot_name": "_Test CPD Lot NoDye"}).insert(
			ignore_permissions=True
		)
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 50.9}
		sel = dict(self.selection, dyeing_process=None)
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			with self.assertRaises(frappe.ValidationError):
				build_cloth_programs(lot.name, [sel])

	def test_build_cloth_programs_is_idempotent(self):
		lot = frappe.get_doc({"doctype": "SD YRP Lot", "lot_name": "_Test CPD Lot Idem"}).insert(
			ignore_permissions=True
		)
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 50.9}
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			build_cloth_programs(lot.name, [self.selection])
			build_cloth_programs(lot.name, [self.selection])
		lot.reload()
		self.assertEqual(len([f for f in lot.lot_fabric_details if f.cloth_item == self.cloth]), 1)
		cpd_name = frappe.db.get_value(
			"YRP Item Production Detail", {"item": self.cloth, "is_cloth_item": 1}, "name"
		)
		self.assertEqual(
			len(
				frappe.get_all("YRP Item Production Detail", filters={"item": self.cloth, "is_cloth_item": 1})
			),
			1,
		)
		self.assertGreaterEqual(len(frappe.get_all("YRP IPD Process Matrix", filters={"ipd": cpd_name})), 2)

	def test_deleting_ipd_deletes_generated_process_matrices(self):
		# Use a cloth Item that no Lot test ever references. IntegrationTestCase
		# shares one class transaction, and a deleted/recreated deterministic CPD
		# name can otherwise be picked up by an earlier Lot's dangling Link.
		delete_cloth = _ensure_item("_Test Delete Cloth CPD")
		frappe.db.set_value("Item", delete_cloth, "is_cloth_item", 1)
		_reset_cpd(delete_cloth)
		selection = dict(self.selection, cloth_item=delete_cloth)
		cpd_name = _find_or_create_cpd(delete_cloth, selection, self.tuples)
		self.assertTrue(frappe.get_all("YRP IPD Process Matrix", filters={"ipd": cpd_name}))

		frappe.delete_doc(
			"YRP Item Production Detail",
			cpd_name,
			ignore_permissions=True,
		)

		self.assertFalse(frappe.db.exists("YRP Item Production Detail", cpd_name))
		self.assertFalse(frappe.get_all("YRP IPD Process Matrix", filters={"ipd": cpd_name}))

	def test_default_yarn_for_cloth_absent_then_present(self):
		from essdee_yrp.api.cloth_program import _default_yarn_for_cloth

		self.assertEqual(_default_yarn_for_cloth(self.cloth), "")  # no CPD yet
		_find_or_create_cpd(self.cloth, self.selection, self.tuples)
		self.assertEqual(_default_yarn_for_cloth(self.cloth), self.yarn)

	def test_yarn_profile_absent_then_present(self):
		from essdee_yrp.api.cloth_program import _yarn_profile

		self.assertEqual(_yarn_profile(self.yarn), {})  # yarn never used on a CPD yet
		_find_or_create_cpd(self.cloth, self.selection, self.tuples)
		profile = _yarn_profile(self.yarn)
		self.assertEqual(profile["knitting_process"], self.k_proc)
		self.assertEqual(profile["dyeing_process"], self.d_proc)
		self.assertEqual(profile["cloth_per_kg_yarn"], 3.0)
		self.assertEqual(profile["greige_colour"], self.greige)

	def test_knitting_colour_rejects_another_attribute(self):
		from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import get_knitting_colour

		with self.assertRaises(frappe.ValidationError):
			get_knitting_colour(ensure_value_master("Dia", _attribute_value(self.dia)))
		self.assertEqual(get_knitting_colour(""), "")

	def test_knitting_colour_patch_preserves_legacy_value(self):
		from essdee_yrp.patches.link_default_knitting_colour import execute

		frappe.db.set_single_value("SD YRP IPD Settings", "default_knitting_output_colour", self.greige)
		with patch.object(frappe, "reload_doc"):
			execute()
			execute()
		self.assertEqual(
			frappe.db.get_single_value("SD YRP IPD Settings", "default_knitting_output_colour"),
			ensure_value_master("Colour", self.greige),
		)
		self.assertEqual(
			_attribute_value(cloth_program._cloth_program_defaults()["knitting_output_colour"]), self.greige
		)

	def test_cloth_program_defaults_come_from_ipd_settings(self):
		settings = frappe._dict(
			{
				"default_knitting_process": self.k_proc,
				"default_dyeing_process": self.d_proc,
				"default_knitting_output_colour": ensure_value_master("Colour", self.greige),
				"default_compacting_process": "_Test Compact CPD",
				"default_cloth_per_kg_yarn": 1,
			}
		)
		with (
			patch.object(cloth_program.frappe.db, "exists", return_value=True),
			patch.object(cloth_program.frappe, "get_single", return_value=settings),
		):
			defaults = cloth_program._cloth_program_defaults()

		self.assertEqual(
			defaults,
			{
				"knitting_process": self.k_proc,
				"dyeing_process": self.d_proc,
				"knitting_output_colour": self.greige,
				"compacting_process": "_Test Compact CPD",
				"cloth_per_kg_yarn": 1.0,
			},
		)

	def test_cloth_program_defaults_do_not_hardcode_a_colour(self):
		with patch.object(cloth_program.frappe.db, "exists", return_value=False):
			defaults = cloth_program._cloth_program_defaults()

		self.assertEqual(_attribute_value(defaults["knitting_output_colour"]), "")

	def test_new_cloth_ipd_uses_cloth_program_settings_defaults(self):
		from essdee_yrp.ipd_validations import apply_ipd_settings_defaults

		doc = frappe.new_doc("YRP Item Production Detail")
		doc.item = self.cloth
		doc.is_cloth_item = 1
		settings = frappe._dict(
			{
				"default_knitting_process": self.k_proc,
				"default_dyeing_process": self.d_proc,
				"default_compacting_process": "_Test Compact CPD",
				"default_cloth_per_kg_yarn": 1,
			}
		)
		with (
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(frappe, "get_single", return_value=settings),
		):
			apply_ipd_settings_defaults(doc)

		self.assertEqual(doc.knitting_process, self.k_proc)
		self.assertEqual(doc.dyeing_process, self.d_proc)
		self.assertEqual(doc.compacting_process, "_Test Compact CPD")
		self.assertEqual(doc.cloth_per_kg_yarn, 1)

	def test_cloth_rows_from_ipd(self):
		from essdee_yrp.api.cloth_program import _cloth_rows_from_ipd

		cloth2 = _ensure_item("_Test Cloth CPD NonBom")
		ipd = frappe._dict(
			cloth_detail=[
				frappe._dict(name1="Main Fabric", cloth=self.cloth, required_gsm=150, is_bom_item=1),
				frappe._dict(
					name1="Rib", cloth=None, required_gsm=0, is_bom_item=0
				),  # dropped: no cloth Item link
				# same cloth Item under a second label -> MERGED into one card
				# (live: CS-34606 Half Sleeve Polo-1, Lots F0724-96/97)
				frappe._dict(name1="Foam Fabric", cloth=self.cloth, required_gsm=180, is_bom_item=1),
				# is_bom_item=0 with a real cloth Item -> INCLUDED (pins the validated
				# include-all decision: 35 live is_bom_item=0 rows carry real demand)
				frappe._dict(name1="Collar", cloth=cloth2, required_gsm=0, is_bom_item=0),
			]
		)
		rows = _cloth_rows_from_ipd(ipd)
		self.assertEqual(
			rows,
			[
				{"cloth_item": self.cloth, "label": "Main Fabric / Foam Fabric", "required_gsm": 150.0},
				{"cloth_item": cloth2, "label": "Collar", "required_gsm": 0.0},
			],
		)

	def test_context_filters_to_demanded_cloths(self):
		from essdee_yrp.api import cloth_program as cp

		cloth2 = _ensure_item("_Test Cloth CPD Undemanded")
		garment_name = "_Test Garment Filter IPD"
		lot = frappe.get_doc({"doctype": "SD YRP Lot", "lot_name": "_Test Filter Lot"}).insert(
			ignore_permissions=True
		)
		frappe.db.set_value("SD YRP Lot", lot.name, "production_detail", garment_name)
		garment = frappe._dict(
			name=garment_name,
			cloth_detail=[
				frappe._dict(name1="Main Fabric", cloth=self.cloth, required_gsm=150, is_bom_item=1),
				frappe._dict(name1="Piping Fabric", cloth=cloth2, required_gsm=0, is_bom_item=1),
			],
		)
		orig = frappe.get_cached_doc

		def fake_cached(dt, name=None, *a, **k):
			if dt == "YRP Item Production Detail" and name == garment_name:
				return garment
			return orig(dt, name, *a, **k)

		demand = {(self.cloth, _attribute_value(self.dia), self.red): 1.0}  # cloth2 has NO demand
		with (
			patch.object(frappe, "get_cached_doc", side_effect=fake_cached),
			patch.object(cp, "compute_cloth_demand", return_value=demand),
		):
			ctx = cp.get_cloth_program_context(lot.name)
		self.assertEqual([c["cloth_item"] for c in ctx["cloths"]], [self.cloth])

	def test_get_cloth_program_context_composes(self):
		from essdee_yrp.api import cloth_program as cp

		# Seed the cloth's own CPD so default_yarn resolves.
		_find_or_create_cpd(self.cloth, self.selection, self.tuples)
		# The Lot's garment IPD MUST have a name DISTINCT from the cloth's CPD, so
		# the reverse-query's get_cached_doc(cpd_name) reaches the REAL CPD (and is
		# not intercepted by the fake garment). Set it at DB level to skip link
		# validation for a stub-named garment IPD.
		garment_name = "_Test Garment Ctx IPD"
		lot = frappe.get_doc({"doctype": "SD YRP Lot", "lot_name": "_Test Ctx Lot"}).insert(
			ignore_permissions=True
		)
		frappe.db.set_value("SD YRP Lot", lot.name, "production_detail", garment_name)
		garment = frappe._dict(
			name=garment_name,
			cloth_detail=[
				frappe._dict(name1="Main Fabric", cloth=self.cloth, required_gsm=150, is_bom_item=1)
			],
		)
		orig = frappe.get_cached_doc

		def fake_cached(dt, name=None, *a, **k):
			# Only the garment IPD is faked; the cloth's real CPD is left untouched.
			if dt == "YRP Item Production Detail" and name == garment_name:
				return garment
			return orig(dt, name, *a, **k)

		# The context now filters to DEMANDED cloths — patch the demand so the
		# fake garment's single cloth survives the filter.
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 1.0}
		with (
			patch.object(frappe, "get_cached_doc", side_effect=fake_cached),
			patch.object(cp, "compute_cloth_demand", return_value=demand) as compute_demand,
		):
			ctx = cp.get_cloth_program_context(lot.name)
		compute_demand.assert_called_once_with(lot.name, apply_allowance=False)
		self.assertEqual(len(ctx["cloths"]), 1)
		self.assertEqual(ctx["cloths"][0]["cloth_item"], self.cloth)
		self.assertEqual(ctx["cloths"][0]["default_yarn"], self.yarn)
		self.assertEqual(
			ctx["cloths"][0]["default_yarns"],
			[{"yarn_item": self.yarn, "ratio": 100.0}],
		)
		self.assertEqual(
			ctx["cloths"][0]["required_routes"],
			[
				{
					"dia": _attribute_value(self.dia),
					"colour": self.red,
					"weight": 1.0,
					"additional_weight": 0,
				}
			],
		)
		self.assertEqual(ctx["cloths"][0]["profile"]["knitting_process"], self.k_proc)

	def test_context_returns_complete_multi_yarn_recipe(self):
		from essdee_yrp.api import cloth_program as cp

		yarn_b = _ensure_item("_Test Context Yarn B CPD")
		selection = dict(
			self.selection,
			yarns=[
				{"yarn_item": self.yarn, "ratio": 55},
				{"yarn_item": yarn_b, "ratio": 45},
			],
		)
		_find_or_create_cpd(self.cloth, selection, self.tuples)
		garment_name = "_Test Garment Multi Yarn Ctx IPD"
		lot = frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": "_Test Multi Yarn Ctx Lot",
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value("SD YRP Lot", lot.name, "production_detail", garment_name)
		garment = frappe._dict(
			name=garment_name,
			cloth_detail=[
				frappe._dict(
					name1="Main Fabric",
					cloth=self.cloth,
					required_gsm=150,
					is_bom_item=1,
				)
			],
		)
		original = frappe.get_cached_doc

		def fake_cached(doctype, name=None, *args, **kwargs):
			if doctype == "YRP Item Production Detail" and name == garment_name:
				return garment
			return original(doctype, name, *args, **kwargs)

		demand = {(self.cloth, _attribute_value(self.dia), self.red): 1.0}
		with (
			patch.object(frappe, "get_cached_doc", side_effect=fake_cached),
			patch.object(cp, "compute_cloth_demand", return_value=demand),
		):
			context = cp.get_cloth_program_context(lot.name)

		self.assertEqual(
			context["cloths"][0]["default_yarns"],
			[
				{"yarn_item": self.yarn, "ratio": 55.0},
				{"yarn_item": yarn_b, "ratio": 45.0},
			],
		)

	def test_duplicate_cloth_ipd_preserves_complete_route_and_process_configuration(self):
		from essdee_yrp.ipd_ui import duplicate_ipd

		source_name = _find_or_create_cpd(self.cloth, self.selection, self.tuples)
		source = frappe.get_doc("YRP Item Production Detail", source_name)

		with allow_generated_cloth_ipd_insert():
			duplicate_name = duplicate_ipd(source_name, self.cloth)
		duplicate = frappe.get_doc("YRP Item Production Detail", duplicate_name)

		self.assertEqual(duplicate.approval_status, "Not Approved")
		for fieldname in (
			"is_cloth_item",
			"yarn_item",
			"knitting_process",
			"cloth_per_kg_yarn",
			"dyeing_process",
			"dia_wise_colour_change",
			"compacting_process",
			"colour_wise_dia_change",
		):
			self.assertEqual(duplicate.get(fieldname), source.get(fieldname))

		for table_field in (
			"yarn_ratio_details",
			"knitting_dia_details",
			"dyeing_colour_details",
			"compacting_dia_details",
			"fabric_processes",
			"fabric_value_mappings",
			"colour_yarn_recipes",
			"fabric_routes",
			"compacting_reference_details",
		):
			source_rows = [
				{
					key: value
					for key, value in row.as_dict().items()
					if key
					not in {
						"name",
						"owner",
						"creation",
						"modified",
						"modified_by",
						"docstatus",
						"idx",
						"parent",
						"parentfield",
						"parenttype",
					}
				}
				for row in source.get(table_field) or []
			]
			duplicate_rows = [
				{
					key: value
					for key, value in row.as_dict().items()
					if key
					not in {
						"name",
						"owner",
						"creation",
						"modified",
						"modified_by",
						"docstatus",
						"idx",
						"parent",
						"parentfield",
						"parenttype",
					}
				}
				for row in duplicate.get(table_field) or []
			]
			self.assertEqual(
				duplicate_rows,
				source_rows,
				f"{table_field} changed while duplicating the cloth IPD",
			)


class TestRegenerateClothIPDMatrix(TestCase):
	def _document(self):
		doc = MagicMock(name="cloth_ipd")
		doc.name = "LOCAL-TEST-CLOTH-IPD"
		doc.modified = "2026-10-16 10:00:00"
		doc.get.side_effect = lambda field: field == "is_cloth_item"
		return doc

	def test_rebuild_uses_scoped_approved_update_and_reports_matrix_counts(self):
		from essdee_yrp.ipd_ui import regenerate_ipd_matrix

		doc = self._document()
		previous = frappe.flags.get("generated_cloth_ipd_updates")
		doc.save.side_effect = lambda: self.assertIn(doc.name, frappe.flags.generated_cloth_ipd_updates)
		with (
			patch("frappe.get_doc", return_value=doc),
			patch("frappe.get_all", return_value=[frappe._dict(process_name="Knitting"),
				frappe._dict(process_name="Knitting"), frappe._dict(process_name="Washing")]) as matrices,
		):
			result = regenerate_ipd_matrix(doc.name, modified=doc.modified)
		doc.check_permission.assert_called_once_with("write")
		doc.save.assert_called_once()
		self.assertEqual(result["matrix_count"], 3)
		self.assertEqual(result["process_counts"], {"Knitting": 2, "Washing": 1})
		self.assertEqual(matrices.call_args.args[0], "YRP IPD Process Matrix")
		self.assertIs(frappe.flags.get("generated_cloth_ipd_updates"), previous)

	def test_stale_request_does_not_save(self):
		from essdee_yrp.ipd_ui import regenerate_ipd_matrix

		doc = self._document()
		with patch("frappe.get_doc", return_value=doc):
			with self.assertRaises(frappe.TimestampMismatchError):
				regenerate_ipd_matrix(doc.name, modified="2026-10-15 10:00:00")
		doc.save.assert_not_called()

	def test_write_permission_is_required_before_rebuild(self):
		from essdee_yrp.ipd_ui import regenerate_ipd_matrix

		doc = self._document()
		doc.check_permission.side_effect = frappe.PermissionError
		with patch("frappe.get_doc", return_value=doc):
			with self.assertRaises(frappe.PermissionError):
				regenerate_ipd_matrix(doc.name)
		doc.save.assert_not_called()


class TestClothProgramCPDReuseSafety(IntegrationTestCase):
	"""CPD sharing & ownership invariants for Build Cloth Program.

	- Exact profile+recipe+route+process match: share with ZERO writes.
	- Different profile/recipe/route/process: create a NEW CPD version unless
	  rebuilding the SAME lot's OWN CPD and NO other lot or document uses it.
	- Never adopt/overwrite an unreferenced old CPD version (the -4 bug).
	"""

	def setUp(self):
		self.dia = _ensure_iav("Dia", "_Test 28 Dia Reuse")
		self.dia2 = _ensure_iav("Dia", "_Test 30 Dia Reuse")
		self.greige = _ensure_iav("Colour", "_Test Greige Reuse")
		self.red = _ensure_iav("Colour", "_Test Red Reuse")
		self.blue = _ensure_iav("Colour", "_Test Blue Reuse")
		self.yarn = _ensure_item("_Test Yarn Reuse")
		self.yarn2 = _ensure_item("_Test Yarn2 Reuse")
		self.k_proc = _ensure_process("_Test Knit Reuse", is_item_conversion=1)
		self.d_proc = _ensure_process("_Test Dye Reuse")
		self.c_proc = _ensure_swap_process("_Test Compact Reuse", "Dia")
		self.wash_proc = _ensure_process("_Test Wash Reuse")
		self.bleach_proc = _ensure_process("_Test Bleach Reuse")

		cloth_name = f"_Test Reuse Cloth {frappe.generate_hash(length=8)}"
		self.cloth = _ensure_item(cloth_name)
		cloth_item = frappe.get_doc("Item", self.cloth)
		cloth_item.has_variants = 1
		cloth_item.variant_based_on = "Item Attribute"
		cloth_item.set("attributes", [{"attribute": "Dia"}, {"attribute": "Colour"}])
		cloth_item.save(ignore_permissions=True)
		frappe.db.set_value("Item", self.cloth, "is_cloth_item", 1)
		frappe.clear_document_cache("Item", self.cloth)

	def _make_lot(self, suffix):
		return frappe.get_doc(
			{
				"doctype": "SD YRP Lot",
				"lot_name": f"_Test Reuse Lot {suffix} {frappe.generate_hash(length=6)}",
			}
		).insert(ignore_permissions=True)

	def _selection(self, **overrides):
		base = {
			"cloth_item": self.cloth,
			"yarn_item": self.yarn,
			"knitting_process": self.k_proc,
			"dyeing_process": self.d_proc,
			"compacting_process": None,
			"cloth_per_kg_yarn": 1.0,
			"greige_colour": self.greige,
		}
		base.update(overrides)
		return base

	def _build(self, lot, selection, demand):
		with patch.object(cloth_program, "compute_cloth_demand", return_value=demand):
			res = build_cloth_programs(lot.name, [selection])
		return res["programs"][0]["cpd"]

	def test_never_adopts_or_overwrites_unreferenced_old_cpd_version(self):
		"""Reproduces the -4 bug: an old unreferenced CPD must never be adopted
		and overwritten when a lot builds with a different selection (e.g. extra
		process or extra Dia route)."""
		old_sel = self._selection(
			colour_yarn_recipes=[{"colour": self.red, "yarn_item": self.yarn, "ratio": 100}],
			fabric_routes=[
				{
					"finished_dia": _attribute_value(self.dia),
					"finished_colour": self.red,
					"knitting_output_dia": _attribute_value(self.dia),
					"knitting_output_colour": self.greige,
					"use_dyed_yarn": 0,
				}
			],
		)
		old_cpd_name = _find_or_create_cpd(
			self.cloth, old_sel, {(_attribute_value(self.dia), self.red): 25.0}
		)
		old_before = frappe.get_doc("YRP Item Production Detail", old_cpd_name)
		old_procs_before = [r.fabric_process for r in old_before.fabric_processes]
		old_modified_before = old_before.modified

		# A lot builds with a DIFFERENT selection: adds Compacting + a second Dia
		lot = self._make_lot("AdoptGuard")
		demand = {
			(self.cloth, _attribute_value(self.dia), self.red): 25.0,
			(self.cloth, _attribute_value(self.dia2), self.red): 15.0,
		}
		new_sel = self._selection(
			compacting_process=self.c_proc,
			colour_yarn_recipes=[{"colour": self.red, "yarn_item": self.yarn, "ratio": 100}],
			fabric_routes=[
				{
					"finished_dia": _attribute_value(self.dia),
					"finished_colour": self.red,
					"knitting_output_dia": _attribute_value(self.dia),
					"knitting_output_colour": self.greige,
					"use_dyed_yarn": 0,
				},
				{
					"finished_dia": _attribute_value(self.dia2),
					"finished_colour": self.red,
					"knitting_output_dia": _attribute_value(self.dia2),
					"knitting_output_colour": self.greige,
					"use_dyed_yarn": 0,
				},
			],
		)
		new_cpd_name = self._build(lot, new_sel, demand)

		self.assertNotEqual(new_cpd_name, old_cpd_name)
		old_after = frappe.get_doc("YRP Item Production Detail", old_cpd_name)
		self.assertEqual([r.fabric_process for r in old_after.fabric_processes], old_procs_before)
		self.assertFalse(old_after.compacting_process)
		self.assertEqual(len(old_after.fabric_routes), 1)
		self.assertEqual(old_after.modified, old_modified_before)

	def test_never_adopts_blank_recipe_unreferenced_old_cpd(self):
		"""Even an unreferenced old CPD with blank colour_yarn_recipes must not
		be hijacked and rewritten; Build Cloth Program creates a new version."""
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 25.0}
		old_cpd_name = _find_or_create_cpd(
			self.cloth, self._selection(), {(_attribute_value(self.dia), self.red): 25.0}
		)
		# Clear colour_yarn_recipes to simulate a legacy pre-recipe unreferenced CPD
		frappe.db.delete("SD YRP IPD Colour Yarn Ratio", {"parent": old_cpd_name})
		frappe.clear_document_cache("YRP Item Production Detail", old_cpd_name)

		lot = self._make_lot("BlankAdoptGuard")
		new_sel = self._selection(
			colour_yarn_recipes=[{"colour": self.red, "yarn_item": self.yarn, "ratio": 100}],
			fabric_routes=[
				{
					"finished_dia": _attribute_value(self.dia),
					"finished_colour": self.red,
					"knitting_output_dia": _attribute_value(self.dia),
					"knitting_output_colour": self.greige,
					"use_dyed_yarn": 0,
				}
			],
		)
		new_cpd_name = self._build(lot, new_sel, demand)
		self.assertNotEqual(new_cpd_name, old_cpd_name)
		self.assertEqual(
			frappe.db.count("SD YRP IPD Colour Yarn Ratio", {"parent": old_cpd_name}),
			0,
		)

	def test_exact_match_reuses_shared_cpd_without_writing_to_it(self):
		"""When two lots request the EXACT same profile+recipe+routes, sharing
		reuses the existing CPD and writes NOTHING to it (no save, no Version)."""
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 20.0}
		lot_a = self._make_lot("ExactA")
		lot_b = self._make_lot("ExactB")

		cpd_a = self._build(lot_a, self._selection(), demand)
		modified_before = frappe.db.get_value("YRP Item Production Detail", cpd_a, "modified")
		versions_before = frappe.db.count(
			"Version", {"ref_doctype": "YRP Item Production Detail", "docname": cpd_a}
		)

		with patch.object(
			cloth_program, "_save_generated_cpd", wraps=cloth_program._save_generated_cpd
		) as save_mock:
			cpd_b = self._build(lot_b, self._selection(), demand)

		self.assertEqual(cpd_b, cpd_a)
		save_mock.assert_not_called()
		self.assertEqual(
			frappe.db.get_value("YRP Item Production Detail", cpd_a, "modified"), modified_before
		)
		self.assertEqual(
			frappe.db.count("Version", {"ref_doctype": "YRP Item Production Detail", "docname": cpd_a}),
			versions_before,
		)

	def test_custom_fabric_process_prevents_exact_match_reuse(self):
		"""A CPD manually edited in fabric_processes (e.g. Washing added or
		replaced with Bleaching) must NOT match a standard Knitting->Dyeing build."""
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 20.0}
		lot_a = self._make_lot("CustomProcA")
		cpd_a = self._build(lot_a, self._selection(), demand)

		# Manually add Washing to CPD-A's fabric_processes (scalar fields stay Knit/Dye)
		doc_a = frappe.get_doc("YRP Item Production Detail", cpd_a)
		doc_a.append(
			"fabric_processes",
			{
				"sequence": 30,
				"fabric_process": self.wash_proc,
				"input_item": self.cloth,
				"output_item": self.cloth,
				"quantity_ratio": 1,
			},
		)
		_save_generated_cpd(doc_a)

		lot_b = self._make_lot("CustomProcB")
		cpd_b = self._build(lot_b, self._selection(), demand)
		self.assertNotEqual(cpd_b, cpd_a)
		doc_a.reload()
		self.assertEqual(
			[r.fabric_process for r in sorted(doc_a.fabric_processes, key=lambda r: r.sequence)],
			[self.k_proc, self.d_proc, self.wash_proc],
		)
		doc_b = frappe.get_doc("YRP Item Production Detail", cpd_b)
		self.assertEqual(
			[r.fabric_process for r in sorted(doc_b.fabric_processes, key=lambda r: r.sequence)],
			[self.k_proc, self.d_proc],
		)

	def test_same_lot_rebuild_edits_own_unshared_cpd_in_place(self):
		"""Rebuilding the SAME lot when NO other lot or document references its
		CPD edits that lot's own CPD in-place without creating extra versions."""
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 20.0}
		lot = self._make_lot("OwnEdit")
		cpd_1 = self._build(lot, self._selection(cloth_per_kg_yarn=1.0), demand)

		# Rebuild SAME lot with changed profile (dyed yarn, no dyeing, ratio 2.5)
		dyed_sel = self._selection(
			dyeing_process=None,
			greige_colour=None,
			cloth_per_kg_yarn=2.5,
			colour_yarn_recipes=[{"colour": self.red, "yarn_item": self.yarn, "ratio": 100}],
			fabric_routes=[
				{
					"finished_dia": _attribute_value(self.dia),
					"finished_colour": self.red,
					"knitting_output_dia": _attribute_value(self.dia),
					"knitting_output_colour": self.red,
					"use_dyed_yarn": 1,
				}
			],
		)
		cpd_2 = self._build(lot, dyed_sel, demand)

		self.assertEqual(cpd_2, cpd_1)
		doc = frappe.get_doc("YRP Item Production Detail", cpd_2)
		self.assertEqual(flt(doc.cloth_per_kg_yarn), 2.5)
		self.assertFalse(doc.dyeing_process)
		self.assertEqual(doc.dyeing_colour_details, [])
		self.assertEqual([r.fabric_process for r in doc.fabric_processes], [self.k_proc])

	def test_same_lot_rebuild_creates_new_cpd_when_shared_with_another_lot(self):
		"""If another lot shares the CPD, rebuilding the first lot with a
		different profile MUST create a new CPD and leave the shared CPD intact."""
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 20.0}
		lot_a = self._make_lot("SharedRebuildA")
		lot_b = self._make_lot("SharedRebuildB")

		cpd_shared = self._build(lot_a, self._selection(cloth_per_kg_yarn=1.0), demand)
		cpd_b = self._build(lot_b, self._selection(cloth_per_kg_yarn=1.0), demand)
		self.assertEqual(cpd_b, cpd_shared)
		shared_modified_before = frappe.db.get_value(
			"YRP Item Production Detail", cpd_shared, "modified"
		)

		# Now Lot A rebuilds with a changed ratio/process
		cpd_a_new = self._build(lot_a, self._selection(cloth_per_kg_yarn=2.0), demand)

		self.assertNotEqual(cpd_a_new, cpd_shared)
		self.assertEqual(
			flt(frappe.db.get_value("YRP Item Production Detail", cpd_shared, "cloth_per_kg_yarn")),
			1.0,
		)
		self.assertEqual(
			frappe.db.get_value("YRP Item Production Detail", cpd_shared, "modified"),
			shared_modified_before,
		)
		self.assertEqual(
			flt(frappe.db.get_value("YRP Item Production Detail", cpd_a_new, "cloth_per_kg_yarn")),
			2.0,
		)

	def test_same_lot_rebuild_creates_new_cpd_when_referenced_by_document(self):
		"""Even if only ONE lot links the CPD, if any operational document (e.g.
		a Work Order) references it, rebuilding with changes creates a new CPD."""
		demand = {(self.cloth, _attribute_value(self.dia), self.red): 20.0}
		lot = self._make_lot("DocRefGuard")
		cpd_1 = self._build(lot, self._selection(cloth_per_kg_yarn=1.0), demand)

		# Create a stub Work Order referencing cpd_1 (even Draft must lock cpd_1)
		wo = frappe.new_doc("YRP Work Order")
		wo.name = f"_TEST-WO-{frappe.generate_hash(length=8)}"
		wo.item = self.cloth
		wo.production_detail = cpd_1
		wo.process_name = self.k_proc
		wo.db_insert()

		cpd_2 = self._build(lot, self._selection(cloth_per_kg_yarn=2.0), demand)

		self.assertNotEqual(cpd_2, cpd_1)
		self.assertEqual(
			flt(frappe.db.get_value("YRP Item Production Detail", cpd_1, "cloth_per_kg_yarn")),
			1.0,
		)
		self.assertEqual(
			flt(frappe.db.get_value("YRP Item Production Detail", cpd_2, "cloth_per_kg_yarn")),
			2.0,
		)

	def test_never_mutates_sibling_cpd_on_extra_dia_or_colour(self):
		"""Adding a new Dia or Colour for Lot B must create a new CPD version
		rather than mutating Lot A's CPD (protects Lot A's matrices and WO flow)."""
		lot_a = self._make_lot("ExtraDiaA")
		lot_b = self._make_lot("ExtraDiaB")
		cpd_a = self._build(
			lot_a, self._selection(), {(self.cloth, _attribute_value(self.dia), self.red): 10.0}
		)
		cpd_b = self._build(
			lot_b,
			self._selection(),
			{
				(self.cloth, _attribute_value(self.dia), self.red): 10.0,
				(self.cloth, _attribute_value(self.dia2), self.red): 15.0,
			},
		)

		self.assertNotEqual(cpd_b, cpd_a)
		doc_a = frappe.get_doc("YRP Item Production Detail", cpd_a)
		self.assertEqual(
			[_attribute_value(r.dia) for r in doc_a.knitting_dia_details],
			[_attribute_value(self.dia)],
		)

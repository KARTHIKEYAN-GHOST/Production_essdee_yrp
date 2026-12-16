# Copyright (c) 2026, anas@essdee.fit and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt
from yrp.attribute_links import value as _attribute_value
from yrp.attribute_values import ensure_value_master

from essdee_yrp import fabric_program
from essdee_yrp.api import cloth_program
from essdee_yrp.api.test_cloth_program import (
	_ensure_attributed_item,
	_ensure_iav,
	_ensure_item,
	_ensure_process,
	_reset_cpd,
)


class TestSDYRPPOMaterialRequest(IntegrationTestCase):
	"""Yarn kg per Lot from its cloth program; submit writes Add Weight back."""

	def setUp(self):
		self.greige = _ensure_iav("Colour", "Greige")
		frappe.db.set_single_value(
			"SD YRP IPD Settings",
			"default_knitting_output_colour",
			ensure_value_master("Colour", self.greige),
		)
		self.dia = _ensure_iav("Dia", "ZZ TEST PMR 20 Dia")
		self.red = _ensure_iav("Colour", "ZZ TEST PMR Red")
		self.navy = _ensure_iav("Colour", "ZZ TEST PMR Navy")
		self.yarn = _ensure_attributed_item("ZZ TEST PMR Yarn", ["Colour"])
		frappe.db.set_value("Item", self.yarn, {"has_variants": 1, "variant_based_on": "Item Attribute"})
		frappe.clear_document_cache("Item", self.yarn)
		self.cloth = self._cloth_item()
		self.demand = {
			"lot_a": {self.red: 30, self.navy: 20},
			"lot_b": {self.navy: 40},
		}
		self.enterContext(patch.object(cloth_program, "compute_cloth_demand", side_effect=self._demand))
		self.enterContext(patch.object(fabric_program, "compute_cloth_demand", side_effect=self._demand))
		self.lot_a = self._built_lot("lot_a")
		self.lot_b = self._built_lot("lot_b")

	def _cloth_item(self):
		cloth = _ensure_item("ZZ TEST PMR Cloth")
		item = frappe.get_doc("Item", cloth)
		if not item.has_variants:
			item.has_variants = 1
			item.variant_based_on = "Item Attribute"
			item.set("attributes", [{"attribute": "Dia"}, {"attribute": "Colour"}])
		item.set("yarn_ratio_details", [{"yarn_item": self.yarn, "ratio": 100}])
		item.save(ignore_permissions=True)
		frappe.db.set_value("Item", cloth, "is_cloth_item", 1)
		frappe.clear_document_cache("Item", cloth)
		_reset_cpd(cloth)
		return cloth

	def _demand(self, lot_name, apply_allowance=True, by_fabric_type=False):
		key = "lot_a" if lot_name == self.__dict__.get("lot_a_name") else "lot_b"
		demand = {}
		for colour, kg in self.demand[key].items():
			route = (self.cloth, self.dia, colour)
			demand[(*route, "Main Fabric") if by_fabric_type else route] = kg
		return demand

	def _built_lot(self, key):
		lot = frappe.get_doc(
			{"doctype": "SD YRP Lot", "lot_name": f"ZZ TEST PMR {key} {self._testMethodName}"}
		).insert(ignore_permissions=True)
		if key == "lot_a":
			self.lot_a_name = lot.name
		selection = {
			"cloth_item": self.cloth,
			"knitting_process": _ensure_process("ZZ TEST PMR Knit", is_item_conversion=1),
			"dyeing_process": _ensure_process("ZZ TEST PMR Dye"),
			"compacting_process": None,
			"cloth_per_kg_yarn": 2.0,
			"dyed_yarn_colours": [self.red] if self.red in self.demand[key] else [],
			"fabric_routes": [
				{"finished_colour": colour, "finished_dia": self.dia, "knitting_output_dia": self.dia}
				for colour in self.demand[key]
			],
		}
		cloth_program.build_cloth_programs(lot.name, [selection])
		return lot.reload()

	def _fetched_request(self, *lots):
		doc = frappe.get_doc(
			{
				"doctype": "SD YRP PO Material Request",
				"lots": [{"lot": lot.name} for lot in lots],
			}
		)
		doc.fetch_yarns()
		return doc

	def _request(self, *lots):
		doc = self._fetched_request(*lots)
		for row in doc.cloth_programs:
			row.selected = 1
		doc.set_yarns()
		return doc

	def _yarns(self, doc):
		return {
			(row.lot, row.yarn_colour): flt(row.qty)
			for row in doc.yarns
			if frappe.db.get_value("Item", row.yarn_item, "variant_of") == self.yarn
		}

	def _set_addition(self, doc, lot, colour, weight):
		row = next(r for r in doc.cloth_programs if r.lot == lot.name and r.colour == colour)
		row.additional_weight = weight

	def test_fetch_yarns_lists_each_lot_cloth_program(self):
		doc = self._request(self.lot_a, self.lot_b)
		self.assertEqual(
			{
				(r.lot, r.cloth_item, r.fabric_type, r.colour, flt(r.program_weight))
				for r in doc.cloth_programs
			},
			{
				(self.lot_a.name, self.cloth, "Main Fabric", self.red, 30),
				(self.lot_a.name, self.cloth, "Main Fabric", self.navy, 20),
				(self.lot_b.name, self.cloth, "Main Fabric", self.navy, 40),
			},
		)

	def test_dyed_colour_needs_coloured_yarn_and_others_need_greige(self):
		doc = self._request(self.lot_a, self.lot_b)
		self.assertEqual(
			self._yarns(doc),
			{
				(self.lot_a.name, self.red): 15,
				(self.lot_a.name, self.greige): 10,
				(self.lot_b.name, self.greige): 20,
			},
		)

	def test_additional_weight_adds_yarn_on_save(self):
		doc = self._request(self.lot_a)
		self._set_addition(doc, self.lot_a, self.red, 10)
		doc.insert(ignore_permissions=True)
		self.assertEqual(self._yarns(doc)[(self.lot_a.name, self.red)], 20)
		row = next(r for r in doc.cloth_programs if r.colour == self.red)
		self.assertEqual(flt(row.program_weight), 40)

	def test_submit_writes_additional_weight_to_each_lot(self):
		doc = self._request(self.lot_a, self.lot_b)
		self._set_addition(doc, self.lot_a, self.red, 10)
		self._set_addition(doc, self.lot_b, self.navy, -4)
		doc.insert(ignore_permissions=True)
		doc.submit()
		for lot, weight, program in ((self.lot_a, 10, 60), (self.lot_b, -4, 36)):
			lot.reload()
			totals = frappe.parse_json(lot.cloth_program_additions)["totals"]
			self.assertIn(weight, [row["additional_weight"] for row in totals])
			self.assertEqual(sum(flt(r.weight) for r in lot.lot_fabric_programs), program)
			preview = cloth_program.get_cloth_program_preview(lot.name)
			self.assertEqual(preview["display_totals"]["program_weight"], program)

	def test_lot_cell_add_weight_flows_into_yarn_and_survives_submit(self):
		cell = {"cloth_item": self.cloth, "fabric_type": "Main Fabric", "colour": self.red}
		cloth_program.recalculate_cloth_program(
			self.lot_a.name,
			additions={
				"totals": [{**cell, "additional_weight": 10}],
				"cells": [{**cell, "dia": self.dia, "additional_weight": 10}],
			},
		)
		doc = self._request(self.lot_a)
		doc.insert(ignore_permissions=True)
		self.assertEqual(self._yarns(doc)[(self.lot_a.name, self.red)], 20)
		doc.submit()
		self.lot_a.reload()
		cells = frappe.parse_json(self.lot_a.cloth_program_additions)["cells"]
		self.assertEqual([(row["dia"], row["additional_weight"]) for row in cells], [(self.dia, 10)])
		self.assertEqual(sum(flt(r.weight) for r in self.lot_a.lot_fabric_programs), 60)

	def test_purchase_order_rows_are_lot_wise_yarn(self):
		doc = self._request(self.lot_a, self.lot_b)
		doc.insert(ignore_permissions=True)
		doc.submit()
		items = doc.get_purchase_order_items("ZZ Supplier", "2026-12-10")
		self.assertEqual(
			sorted((row["lot"], flt(row["qty"])) for row in items),
			sorted((row.lot, flt(row.qty)) for row in doc.yarns),
		)
		self.assertEqual({row["item"] for row in items}, {row.yarn_item for row in doc.yarns})
		self.assertEqual({row["delivery_date"] for row in items}, {"2026-12-10"})

	def test_purchase_order_needs_a_submitted_request(self):
		doc = self._request(self.lot_a)
		doc.insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			doc.get_purchase_order_items("ZZ Supplier", "2026-12-10")

	def test_make_purchase_order_returns_a_draft_with_the_yarn_rows(self):
		from essdee_yrp.essdee_yrp.doctype.sd_yrp_po_material_request.sd_yrp_po_material_request import (
			make_purchase_order,
		)

		doc = self._request(self.lot_a)
		doc.insert(ignore_permissions=True)
		doc.submit()
		supplier = frappe.db.get_value("Supplier", {}, "name")
		po = make_purchase_order(doc.name, supplier, "2026-12-10")
		self.assertEqual((po.doctype, po.docstatus, po.is_new()), ("Purchase Order", 0, True))
		self.assertEqual((po.is_yrp_managed, po.naming_series), (1, "YRP-PO-.YYYY.-"))
		self.assertTrue(po.get_onload().get("item_details"))

	def _untick(self, doc, lot, colour):
		for row in doc.cloth_programs:
			if row.lot == lot.name and row.colour == colour:
				row.selected = 0

	def test_fetch_yarns_ticks_no_colour(self):
		doc = self._fetched_request(self.lot_a, self.lot_b)
		self.assertEqual({row.selected for row in doc.cloth_programs}, {0})
		self.assertEqual(self._yarns(doc), {})

	def test_lot_added_after_fetch_starts_unticked(self):
		doc = self._request(self.lot_a)
		doc.append("lots", {"lot": self.lot_b.name})
		doc.validate()
		self.assertEqual({row.selected for row in doc.cloth_programs if row.lot == self.lot_b.name}, {0})
		self.assertEqual({row.selected for row in doc.cloth_programs if row.lot == self.lot_a.name}, {1})

	def test_unticked_colour_is_left_out_of_yarn_and_purchase_order(self):
		doc = self._request(self.lot_a, self.lot_b)
		self._untick(doc, self.lot_a, self.red)
		doc.insert(ignore_permissions=True)
		doc.reload()
		self.assertEqual(
			{(row.colour, row.selected) for row in doc.cloth_programs if row.lot == self.lot_a.name},
			{(self.red, 0), (self.navy, 1)},
		)
		expected = {(self.lot_a.name, self.greige): 10, (self.lot_b.name, self.greige): 20}
		self.assertEqual(self._yarns(doc), expected)
		doc.submit()
		items = doc.get_purchase_order_items("ZZ Supplier", "2026-12-10")
		self.assertEqual(sum(flt(row["qty"]) for row in items), sum(flt(row.qty) for row in doc.yarns))
		self.assertEqual(sum(flt(row["qty"]) for row in items if row["lot"] == self.lot_a.name), 10)

	def test_existing_rows_default_to_selected(self):
		meta = frappe.get_meta("SD YRP PO Material Request Cloth")
		self.assertEqual(meta.get_field("selected").default, "1")
		default = frappe.db.sql(
			"""select column_default from information_schema.columns
			where table_schema = database() and table_name = 'tabSD YRP PO Material Request Cloth'
			and column_name = 'selected'"""
		)[0][0]
		self.assertEqual(str(default).strip("'"), "1")

	def test_supplier_carries_to_the_purchase_order(self):
		from essdee_yrp.essdee_yrp.doctype.sd_yrp_po_material_request.sd_yrp_po_material_request import (
			make_purchase_order,
		)

		supplier = frappe.db.get_value("Supplier", {}, "name")
		doc = self._request(self.lot_a)
		doc.supplier = supplier
		doc.insert(ignore_permissions=True)
		doc.submit()
		self.assertEqual(make_purchase_order(doc.name, supplier, "2026-12-10").supplier, supplier)

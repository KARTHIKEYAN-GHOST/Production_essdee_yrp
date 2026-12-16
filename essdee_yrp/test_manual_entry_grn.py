import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt, nowdate
from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import GoodsReceivedNote

from essdee_yrp.api import test_work_order
from essdee_yrp.api.work_order import _resolve_variant
from essdee_yrp.fabric_grn import load_submitted_consumption_plan
from essdee_yrp.manual_entry_grn import (
	get_manual_consumption_context,
	get_manual_consumption_options,
	set_entered_quantities,
)
from essdee_yrp.overrides.goods_received_note import (
	EssdeeGoodsReceivedNote,
	_new_consumption_plan_kind,
	preview_consumed_materials,
)

OVERRIDES = "essdee_yrp.overrides.goods_received_note"


class TestManualEntryDyeingGrn(IntegrationTestCase):
	"""A Process with Is Manual Entry In GRN consumes only what the user enters."""

	def setUp(self):
		ipd, self.v = test_work_order.TestMultiYarnClothIPD._make_ipd(self)
		v = self.v
		self.greige = _resolve_variant(v["cloth"], {"Dia": v["dia"], "Colour": v["greige"]})
		self.red = _resolve_variant(v["cloth"], {"Dia": v["dia"], "Colour": v["red"]})
		self.work_order = test_work_order.TestMultiYarnClothIPD._make_work_order(self, ipd, v, v["dyeing"])
		self.work_order.db_set("cloth_execution_version", 0, update_modified=False)
		self.work_order.append(
			"deliverables",
			{"item_variant": self.greige, "qty": 100, "pending_quantity": 0, "uom": "Kg", "is_calculated": 1},
		)
		self.work_order.append(
			"receivables", {"item_variant": self.red, "qty": 100, "pending_quantity": 100, "uom": "Kg"}
		)
		self.work_order.save(ignore_permissions=True)
		self.deliverable = self.work_order.deliverables[0]
		self.set_manual(1)

	def set_manual(self, value):
		frappe.db.set_value("YRP Process", self.v["dyeing"], "is_manual_entry_in_grn", value)
		frappe.clear_document_cache("YRP Process", self.v["dyeing"])

	def make_grn(self, entries=()):
		grn = EssdeeGoodsReceivedNote(
			{
				"doctype": "YRP Goods Received Note",
				"against": "YRP Work Order",
				"against_id": self.work_order.name,
				"process_name": self.v["dyeing"],
				"from_warehouse": "_Test Supplier Warehouse",
				"posting_date": nowdate(),
				"posting_time": "12:00:00",
				"items": [
					{"name": "GRN-OUT-1", "item_variant": self.red, "quantity": 60, "stock_qty": 60},
					{"name": "GRN-OUT-2", "item_variant": self.red, "quantity": 20, "stock_qty": 20},
				],
			}
		)
		for entry in entries:
			grn.append("grn_deliverables", entry)
		return grn

	def submit_plan(self, grn, supplier_stock):
		with (
			patch(f"{OVERRIDES}._requires_versioned_cloth_lifecycle", return_value=False),
			patch(f"{OVERRIDES}._lock_work_order"),
			patch(f"{OVERRIDES}.validate_sewing_plan_quantity"),
			patch(f"{OVERRIDES}.validate_quality_inspection_passed"),
			patch("essdee_yrp.fabric_grn._supplier_stock", return_value=(supplier_stock, 12)),
			patch.object(GoodsReceivedNote, "before_submit") as base_submit,
		):
			grn.before_submit()
		base_submit.assert_called_once_with()
		return grn.flags.get("essdee_mapped_consumption")

	def test_flagged_process_selects_the_manual_planner(self):
		self.assertEqual(_new_consumption_plan_kind(self.make_grn()), "manual")

	def test_no_entered_inputs_submits_and_consumes_nothing_without_stock(self):
		grn = self.make_grn()

		plan = self.submit_plan(grn, supplier_stock=0)

		self.assertFalse(plan)
		self.assertEqual(grn.get("grn_deliverables"), [])

	def test_entered_inputs_are_consumed_exactly_across_the_outputs(self):
		grn = self.make_grn([{"item_variant": self.greige, "quantity": 40}])

		plan = self.submit_plan(grn, supplier_stock=50)

		self.assertAlmostEqual(sum(flt(row["quantity"]) for row in plan), 40, places=6)
		self.assertEqual({row["work_order_deliverable"] for row in plan}, {self.deliverable.name})
		by_output = {}
		for row in grn.grn_deliverables:
			by_output[row.goods_received_note_item] = by_output.get(row.goods_received_note_item, 0) + flt(
				row.quantity
			)
		self.assertAlmostEqual(by_output["GRN-OUT-1"], 30, places=6)
		self.assertAlmostEqual(by_output["GRN-OUT-2"], 10, places=6)
		self.assertEqual({row.lot for row in grn.grn_deliverables}, {self.work_order.lot})
		persisted = load_submitted_consumption_plan(grn)
		self.assertAlmostEqual(sum(row["stock_qty"] for row in persisted), 40, places=6)

	def test_entry_above_supplier_stock_is_rejected(self):
		grn = self.make_grn([{"item_variant": self.greige, "quantity": 40}])

		with self.assertRaisesRegex(frappe.ValidationError, "Need: 40, Stock: 25, Short: 15"):
			self.submit_plan(grn, supplier_stock=25)

	def test_entry_not_on_the_work_order_is_rejected(self):
		grn = self.make_grn([{"item_variant": self.red, "quantity": 5}])

		with self.assertRaisesRegex(frappe.ValidationError, "not an input of Work Order"):
			self.submit_plan(grn, supplier_stock=50)

	def test_draft_keeps_entries_and_drops_auto_calculated_rows(self):
		auto_row = {
			"item_variant": self.greige,
			"quantity": 535,
			"goods_received_note_item": "GRN-OUT-1",
			"work_order_deliverable": self.deliverable.name,
		}
		grn = self.make_grn([auto_row, {"item_variant": self.greige, "quantity": 12.5}])

		preview_consumed_materials(grn)

		self.assertEqual(len(grn.grn_deliverables), 1)
		row = grn.grn_deliverables[0]
		self.assertEqual(flt(row.quantity), 12.5)
		self.assertFalse(row.goods_received_note_item)
		self.assertEqual(row.work_order_deliverable, self.deliverable.name)
		self.assertEqual(row.uom, "Kg")
		self.assertEqual(flt(row.stock_qty), 12.5)
		self.assertEqual(row.lot, self.work_order.lot)
		self.assertEqual(json.loads(row.stock_dimensions)["lot"], self.work_order.lot)

	def test_process_without_the_flag_still_calculates(self):
		self.set_manual(0)
		grn = self.make_grn([{"item_variant": self.greige, "quantity": 1}])

		self.assertEqual(_new_consumption_plan_kind(grn), "fabric")
		plan = self.submit_plan(grn, supplier_stock=500)

		self.assertAlmostEqual(sum(flt(row["quantity"]) for row in plan), 80, places=3)

	def test_web_editor_lists_work_order_inputs_and_saves_entered_quantities(self):
		auto_row = {"item_variant": self.greige, "quantity": 535, "goods_received_note_item": "GRN-OUT-1"}
		grn = self.make_grn([auto_row])
		with patch("essdee_yrp.fabric_grn._supplier_stock", return_value=(18, 12)):
			context = get_manual_consumption_context(grn)

		self.assertTrue(context["enabled"])
		self.assertTrue(context["editable"])
		[option] = context["options"]
		self.assertEqual(option["work_order_deliverable"], self.deliverable.name)
		self.assertEqual(option["quantity"], 0)
		self.assertEqual(option["supplier_stock"], 18)

		set_entered_quantities(grn, [{"work_order_deliverable": self.deliverable.name, "quantity": 7}])

		[row] = grn.grn_deliverables
		self.assertEqual(
			(row.item_variant, flt(row.quantity), row.lot), (self.greige, 7, self.work_order.lot)
		)
		self.assertFalse(row.goods_received_note_item)

	def test_web_editor_is_off_for_a_calculated_process(self):
		self.set_manual(0)
		grn = self.make_grn([{"item_variant": self.greige, "quantity": 3}])

		self.assertEqual(get_manual_consumption_context(grn), {"enabled": False})
		set_entered_quantities(grn, [{"work_order_deliverable": self.deliverable.name, "quantity": 7}])
		self.assertEqual(flt(grn.grn_deliverables[0].quantity), 3)
		self.assertFalse(get_manual_consumption_options(self.work_order.name)["is_manual_entry"])

from contextlib import ExitStack
from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.utils import flt

from essdee_yrp.finishing import ocr, rebuild, views
from essdee_yrp.finishing import work_order as finishing_work_order
from essdee_yrp.finishing.parsing import json_object


class _Row(frappe._dict):
	def set(self, fieldname, value):
		self[fieldname] = value


class _FakeFinishingPlan(frappe._dict):
	doctype = "SD YRP Finishing Plan"

	def __init__(self, **kwargs):
		defaults = {
			"name": "FP-TEST-0001",
			"fp_status": "",
			"finishing_plan_details": [],
			"finishing_plan_reworked_details": [],
			"finishing_plan_grn_details": [],
			"finishing_old_lot_given_items": [],
			"dc_list": "{}",
			"lot_transfer_list": "{}",
			"return_grn_list": "{}",
			"pack_return_list": "{}",
			"ironing_excess_list": "{}",
		}
		defaults.update(kwargs)
		super().__init__(defaults)

	def set(self, fieldname, value):
		if isinstance(value, list):
			self[fieldname] = [_Row(row) for row in value]
		else:
			self[fieldname] = value

	def append(self, fieldname, value):
		self.setdefault(fieldname, []).append(_Row(value))

	def save(self, **_kwargs):
		views.before_save(self)
		return self


class _FinishingReworkHarness:
	def __init__(
		self,
		*,
		lot="F0926-51/2",
		item="TEST-ITEM",
		production_detail="TEST-IPD",
		packing_rows,
		stitching_rows,
		cutting_rows,
		rework_docs=None,
		rework_wo_grn_rows=None,
		existing_plan=None,
	):
		self.lot = lot
		self.item = item
		self.production_detail = production_detail
		self.packing_wo = _Row(
			name="WO-PACK-1",
			lot=lot,
			item=item,
			production_detail=production_detail,
			work_order_calculated_items=[_Row(r) for r in packing_rows],
		)
		self.stitching_wo = _Row(
			name="WO-STITCH-1",
			lot=lot,
			process_name="Stitching",
			is_internal_unit=0,
			work_order_calculated_items=[_Row(r) for r in stitching_rows],
		)
		self.cutting_wo = _Row(
			name="WO-CUT-1",
			lot=lot,
			process_name="Cutting",
			work_order_calculated_items=[_Row(r) for r in cutting_rows],
		)
		self.rework_docs = {doc.name: doc for doc in (rework_docs or [])}
		self.rework_wo_grn_rows = [_Row(r) for r in (rework_wo_grn_rows or [])]
		self.plans = {}
		if existing_plan is not None:
			self.plans[existing_plan.name] = existing_plan
		self.saved_plan = existing_plan

	def patch_all(self):
		stack = ExitStack()
		docs_wo = {
			self.packing_wo.name: self.packing_wo,
			self.stitching_wo.name: self.stitching_wo,
			self.cutting_wo.name: self.cutting_wo,
		}
		ipd = _Row(
			name=self.production_detail,
			primary_item_attribute="Size",
			packing_attribute="Colour",
			dependent_attribute="Stage",
			pack_out_stage="Packed",
			dependent_attribute_mapping=None,
			is_set_item=0,
			set_item_attribute=None,
		)
		stock_settings = _Row(
			default_received_type="Accepted",
			default_rejected_received_type="Rejected",
		)
		lot_doc = _Row(name=self.lot, lot_order_details=[])

		def get_single_value(doctype, fieldname):
			values = {
				("YRP Stock Settings", "default_received_type"): "Accepted",
				("YRP Stock Settings", "default_rejected_received_type"): "Rejected",
				("SD YRP MRP Settings", "finishing_inward_process"): "Stitching",
				("SD YRP IPD Settings", "default_cutting_process"): "Cutting",
			}
			return values.get((doctype, fieldname))

		def get_value(doctype, filters=None, fieldname=None, **_kwargs):
			if doctype == "SD YRP Finishing Plan":
				wo_name = filters.get("work_order") if isinstance(filters, dict) else None
				for name, plan in self.plans.items():
					if plan.work_order == wo_name:
						return name
				return None
			if doctype == "YRP Goods Received Note" and fieldname == "from_finishing":
				return 0
			return None

		def get_all(doctype, filters=None, **_kwargs):
			filters = filters or {}
			if doctype == "YRP Process Details":
				return []
			if doctype == "YRP Work Order":
				if filters.get("is_rework") == 1:
					return ["WO-RW-1"] if self.rework_wo_grn_rows else []
				proc_filter = filters.get("process_name")
				procs = proc_filter[1] if isinstance(proc_filter, list) else [proc_filter]
				result = []
				if "Stitching" in procs:
					result.append(self.stitching_wo.name)
				if "Cutting" in procs:
					result.append(self.cutting_wo.name)
				return result
			if doctype == "SD YRP GRN Rework Item":
				if filters.get("lot") == self.lot:
					return list(self.rework_docs.keys())
				return []
			if doctype == "YRP Goods Received Note":
				if filters.get("against_id") == ["in", ["WO-RW-1"]]:
					return ["GRN-RW-1"] if self.rework_wo_grn_rows else []
				return []
			if doctype == "YRP Goods Received Note Item":
				return list(self.rework_wo_grn_rows)
			if doctype == "YRP Delivery Challan":
				return []
			return []

		def get_doc(doctype, name=None, **_kwargs):
			if doctype == "YRP Work Order":
				return docs_wo[name]
			if doctype == "SD YRP GRN Rework Item":
				return self.rework_docs[name]
			if doctype == "SD YRP Finishing Plan":
				return self.plans[name]
			raise AssertionError(f"Unexpected get_doc({doctype!r}, {name!r})")

		def get_cached_doc(doctype, name=None, **_kwargs):
			if doctype == "YRP Item Production Detail":
				return ipd
			if doctype == "YRP Stock Settings":
				return stock_settings
			if doctype == "SD YRP Lot":
				return lot_doc
			raise AssertionError(f"Unexpected get_cached_doc({doctype!r}, {name!r})")

		def new_doc(doctype):
			assert doctype == "SD YRP Finishing Plan"
			plan = _FakeFinishingPlan(name="FP-TEST-0001")
			self.plans[plan.name] = plan
			self.saved_plan = plan
			return plan

		def attr_get_value(doctype, name, fieldname):
			if doctype == "YRP Item Production Detail":
				if fieldname == "packing_combo":
					return 6
				if isinstance(fieldname, list):
					return (0, "Colour", "Size", None)
			return None

		def variant_attrs(variant):
			parts = variant.split("-")
			return {"Colour": parts[-2], "Size": parts[-1]}

		stack.enter_context(patch.object(frappe.db, "get_single_value", side_effect=get_single_value))
		stack.enter_context(patch.object(frappe.db, "get_value", side_effect=get_value))
		stack.enter_context(patch.object(frappe, "get_all", side_effect=get_all))
		stack.enter_context(patch.object(frappe, "get_doc", side_effect=get_doc))
		stack.enter_context(patch.object(frappe, "get_cached_doc", side_effect=get_cached_doc))
		stack.enter_context(patch.object(frappe, "new_doc", side_effect=new_doc))
		stack.enter_context(
			patch.object(
				frappe,
				"get_meta",
				return_value=_Row(get_field=lambda _f: _Row(options="FP-")),
			)
		)
		stack.enter_context(
			patch.object(finishing_work_order.attribute_db, "get_value", side_effect=attr_get_value)
		)
		stack.enter_context(
			patch.object(rebuild.attribute_db, "get_cached_value", return_value="Cutting")
		)
		stack.enter_context(patch.object(ocr.attribute_db, "get_value", side_effect=attr_get_value))
		stack.enter_context(
			patch.object(finishing_work_order, "get_ipd_primary_values", return_value=["M"])
		)
		stack.enter_context(
			patch.object(
				finishing_work_order,
				"get_or_create_variant",
				side_effect=lambda item, attrs, **_kw: f"{item}-Packed-{attrs['Size']}",
			)
		)
		stack.enter_context(
			patch.object(finishing_work_order, "_attribute_value", side_effect=lambda value: value)
		)
		stack.enter_context(patch.object(finishing_work_order, "apply_auto_fp_status"))
		stack.enter_context(patch.object(rebuild, "apply_auto_fp_status"))
		stack.enter_context(patch.object(rebuild, "get_transferred_quantities", return_value={}))
		stack.enter_context(patch.object(ocr, "get_variant_attr_details", side_effect=variant_attrs))
		stack.enter_context(
			patch.object(
				ocr,
				"get_finishing_packing_summary",
				return_value=_Row(dynamic_ratio_packing=False, sizes={}),
			)
		)
		return stack


def _rework_snapshot(plan):
	return [
		(
			row.item_variant,
			json_object(row.set_combination),
			flt(row.quantity),
			flt(row.reworked_quantity),
			flt(row.rejected_qty),
		)
		for row in plan.finishing_plan_reworked_details
	]


def _detail_reworked_snapshot(plan):
	return {
		(row.item_variant, tuple(sorted(json_object(row.set_combination).items()))): flt(row.reworked)
		for row in plan.finishing_plan_details
	}


class TestFinishingPlanPreexistingRework(TestCase):
	def test_completed_rework_before_creation_fills_reworked_rejected_and_zero_ocr_pending(self):
		# Lot F0926-51/2 pattern: rework 239, reworked 185, rejected 54 -> OCR pending 0.
		variant = "ITEM-Navy-M"
		combo = '{"major_colour": "Navy"}'
		rework_doc = _Row(
			name="RW-1",
			lot="F0926-51/2",
			grn_number="GRN-STITCH-1",
			grn_rework_item_details=[
				_Row(
					item_variant=variant,
					set_combination=combo,
					quantity=239,
					reworked=185,
					rejection=54,
					completed=1,
				)
			],
			grn_reworked_item_details=[
				_Row(item_variant=variant, set_combination=combo, quantity=185)
			],
		)
		harness = _FinishingReworkHarness(
			lot="F0926-51/2",
			packing_rows=[{"item_variant": variant, "set_combination": combo, "quantity": 750}],
			stitching_rows=[
				{
					"item_variant": variant,
					"set_combination": combo,
					"quantity": 750,
					"delivered_quantity": 739,
					"received_qty": 739,
					"received_type_json": '{"Accepted": 500, "Misstitch": 239}',
				}
			],
			cutting_rows=[{"item_variant": variant, "set_combination": combo, "received_qty": 750}],
			rework_docs=[rework_doc],
		)
		with harness.patch_all():
			finishing_rows, rework_rows, _grn_rows, _inc = finishing_work_order._finishing_rows(
				harness.packing_wo
			)
			self.assertEqual(finishing_rows[0].get("reworked"), 185)
			self.assertEqual(
				(
					rework_rows[0]["quantity"],
					rework_rows[0]["reworked_quantity"],
					rework_rows[0]["rejected_qty"],
				),
				(239, 185, 54),
			)

			plan_name = finishing_work_order.create_or_refresh_finishing_plan(harness.packing_wo)
			plan = harness.plans[plan_name]
			ocr_data = ocr.get_ocr_details(plan)

		self.assertEqual(
			_rework_snapshot(plan),
			[(variant, {"major_colour": "Navy"}, 239.0, 185.0, 54.0)],
		)
		self.assertEqual(flt(plan.finishing_plan_details[0].reworked), 185.0)
		self.assertEqual(ocr_data["Item"]["pending"], 0)
		self.assertEqual(ocr_data["Item"]["rejected"], 54)

	def test_open_rework_stays_pending_and_draft_rejection_is_not_counted(self):
		variant = "ITEM-Navy-M"
		combo = '{"major_colour": "Navy"}'
		rework_doc = _Row(
			name="RW-OPEN-1",
			lot="LOT-OPEN",
			grn_number="GRN-STITCH-2",
			grn_rework_item_details=[
				_Row(
					item_variant=variant,
					set_combination=combo,
					quantity=50,
					reworked=0,
					rejection=12,
					completed=0,
				)
			],
			grn_reworked_item_details=[],
		)
		harness = _FinishingReworkHarness(
			lot="LOT-OPEN",
			packing_rows=[{"item_variant": variant, "set_combination": combo, "quantity": 200}],
			stitching_rows=[
				{
					"item_variant": variant,
					"set_combination": combo,
					"quantity": 200,
					"delivered_quantity": 200,
					"received_qty": 200,
					"received_type_json": '{"Accepted": 150, "Misstitch": 50}',
				}
			],
			cutting_rows=[{"item_variant": variant, "set_combination": combo, "received_qty": 200}],
			rework_docs=[rework_doc],
		)
		with harness.patch_all():
			plan_name = finishing_work_order.create_or_refresh_finishing_plan(harness.packing_wo)
			plan = harness.plans[plan_name]
			ocr_data = ocr.get_ocr_details(plan)

		self.assertEqual(
			_rework_snapshot(plan),
			[(variant, {"major_colour": "Navy"}, 50.0, 0.0, 0.0)],
		)
		self.assertEqual(flt(plan.finishing_plan_details[0].reworked), 0.0)
		self.assertEqual(ocr_data["Item"]["pending"], 50)
		self.assertEqual(ocr_data["Item"]["rejected"], 0)

	def test_partly_done_rework_fills_completed_and_reworked_and_leaves_balance_pending(self):
		variant = "ITEM-Navy-M"
		combo = '{"major_colour": "Navy"}'
		rework_doc = _Row(
			name="RW-PART-1",
			lot="LOT-PART",
			grn_number="GRN-STITCH-3",
			grn_rework_item_details=[
				_Row(
					item_variant=variant,
					set_combination=combo,
					quantity=60,
					reworked=40,
					rejection=20,
					completed=1,
				),
				_Row(
					item_variant=variant,
					set_combination=combo,
					quantity=40,
					reworked=15,
					rejection=5,
					completed=0,
				),
			],
			grn_reworked_item_details=[
				_Row(item_variant=variant, set_combination=combo, quantity=40),
				_Row(item_variant=variant, set_combination=combo, quantity=15),
			],
		)
		harness = _FinishingReworkHarness(
			lot="LOT-PART",
			packing_rows=[{"item_variant": variant, "set_combination": combo, "quantity": 300}],
			stitching_rows=[
				{
					"item_variant": variant,
					"set_combination": combo,
					"quantity": 300,
					"delivered_quantity": 300,
					"received_qty": 300,
					"received_type_json": '{"Accepted": 200, "Misstitch": 100}',
				}
			],
			cutting_rows=[{"item_variant": variant, "set_combination": combo, "received_qty": 300}],
			rework_docs=[rework_doc],
		)
		with harness.patch_all():
			plan_name = finishing_work_order.create_or_refresh_finishing_plan(harness.packing_wo)
			plan = harness.plans[plan_name]
			ocr_data = ocr.get_ocr_details(plan)

		self.assertEqual(
			_rework_snapshot(plan),
			[(variant, {"major_colour": "Navy"}, 100.0, 55.0, 20.0)],
		)
		self.assertEqual(flt(plan.finishing_plan_details[0].reworked), 55.0)
		self.assertEqual(ocr_data["Item"]["pending"], 25)
		self.assertEqual(ocr_data["Item"]["rejected"], 20)

	def test_no_rework_creates_no_rework_rows(self):
		variant = "ITEM-Navy-M"
		combo = '{"major_colour": "Navy"}'
		harness = _FinishingReworkHarness(
			lot="LOT-CLEAN",
			packing_rows=[{"item_variant": variant, "set_combination": combo, "quantity": 200}],
			stitching_rows=[
				{
					"item_variant": variant,
					"set_combination": combo,
					"quantity": 200,
					"delivered_quantity": 200,
					"received_qty": 200,
					"received_type_json": '{"Accepted": 200}',
				}
			],
			cutting_rows=[{"item_variant": variant, "set_combination": combo, "received_qty": 200}],
			rework_docs=[],
		)
		with harness.patch_all():
			plan_name = finishing_work_order.create_or_refresh_finishing_plan(harness.packing_wo)
			plan = harness.plans[plan_name]
			ocr_data = ocr.get_ocr_details(plan)

		self.assertEqual(plan.finishing_plan_reworked_details, [])
		self.assertEqual(flt(plan.finishing_plan_details[0].reworked), 0.0)
		self.assertEqual(ocr_data["Item"]["pending"], 0)

	def test_refresh_existing_plan_keeps_finished_rework_and_operational_quantities(self):
		variant = "ITEM-Navy-M"
		combo = '{"major_colour": "Navy"}'
		rework_doc = _Row(
			name="RW-EXISTING-1",
			lot="LOT-REFRESH",
			grn_number="GRN-STITCH-4",
			grn_rework_item_details=[
				_Row(
					item_variant=variant,
					set_combination=combo,
					quantity=239,
					reworked=185,
					rejection=54,
					completed=1,
				)
			],
			grn_reworked_item_details=[
				_Row(item_variant=variant, set_combination=combo, quantity=185)
			],
		)
		existing_plan = _FakeFinishingPlan(
			name="FP-EXISTING-1",
			lot="LOT-REFRESH",
			work_order="WO-PACK-1",
			item="TEST-ITEM",
			production_detail="TEST-IPD",
			pieces_per_box=6,
			finishing_plan_details=[
				_Row(
					item_variant=variant,
					set_combination=combo,
					delivered_quantity=739,
					inward_quantity=739,
					cutting_qty=750,
					accepted_qty=500,
					reworked=185,
					rejected_qty=0,
					dc_qty=120,
					return_qty=5,
					pack_return_qty=2,
					transferred_qty=10,
					ironing_excess=3,
					lot_transferred=0,
					return_dc_qty=0,
					pack_dc_qty=0,
					received_type_json='{"Accepted": 500, "Misstitch": 239}',
				)
			],
			finishing_plan_reworked_details=[
				_Row(
					item_variant=variant,
					set_combination=combo,
					quantity=239,
					reworked_quantity=185,
					rejected_qty=54,
				)
			],
			finishing_plan_grn_details=[
				_Row(item_variant="TEST-ITEM-Packed-M", quantity=20, dispatched=10)
			],
		)
		harness = _FinishingReworkHarness(
			lot="LOT-REFRESH",
			packing_rows=[{"item_variant": variant, "set_combination": combo, "quantity": 750}],
			stitching_rows=[
				{
					"item_variant": variant,
					"set_combination": combo,
					"quantity": 750,
					"delivered_quantity": 739,
					"received_qty": 739,
					"received_type_json": '{"Accepted": 500, "Misstitch": 239}',
				}
			],
			cutting_rows=[{"item_variant": variant, "set_combination": combo, "received_qty": 750}],
			rework_docs=[rework_doc],
			existing_plan=existing_plan,
		)
		reworked_at_status_check = []
		with harness.patch_all():
			with patch.object(
				finishing_work_order,
				"apply_auto_fp_status",
				side_effect=lambda fp: reworked_at_status_check.append(
					flt(fp.finishing_plan_details[0].reworked)
				),
			):
				plan_name = finishing_work_order.create_or_refresh_finishing_plan(harness.packing_wo)
			plan = harness.plans[plan_name]
			ocr_data = ocr.get_ocr_details(plan)

		self.assertEqual(plan_name, "FP-EXISTING-1")
		self.assertEqual(reworked_at_status_check, [185.0])
		self.assertEqual(
			_rework_snapshot(plan),
			[(variant, {"major_colour": "Navy"}, 239.0, 185.0, 54.0)],
		)
		detail = plan.finishing_plan_details[0]
		self.assertEqual(
			(
				flt(detail.reworked),
				flt(detail.dc_qty),
				flt(detail.return_qty),
				flt(detail.pack_return_qty),
				flt(detail.transferred_qty),
				flt(detail.ironing_excess),
			),
			(185.0, 120.0, 5.0, 2.0, 10.0, 3.0),
		)
		self.assertEqual(ocr_data["Item"]["pending"], 0)

	def test_created_plan_rework_rows_equal_rebuild_finishing_plan(self):
		v_done = "ITEM-Navy-M"
		c_done = '{"major_colour": "Navy"}'
		v_part = "ITEM-Black-M"
		c_part = '{"major_colour": "Black"}'
		v_clean = "ITEM-White-M"
		c_clean = '{"major_colour": "White"}'

		rework_doc = _Row(
			name="RW-PARITY-1",
			lot="LOT-PARITY",
			grn_number="GRN-STITCH-5",
			grn_rework_item_details=[
				_Row(
					item_variant=v_done,
					set_combination=c_done,
					quantity=239,
					reworked=185,
					rejection=54,
					completed=1,
				),
				_Row(
					item_variant=v_part,
					set_combination=c_part,
					quantity=80,
					reworked=30,
					rejection=10,
					completed=0,
				),
			],
			grn_reworked_item_details=[
				_Row(item_variant=v_done, set_combination=c_done, quantity=185),
				_Row(item_variant=v_part, set_combination=c_part, quantity=30),
			],
		)
		# Also include a rework Work Order receipt to verify full _collect_rework parity.
		rework_wo_grn_rows = [
			{
				"item_variant": v_part,
				"set_combination": c_part,
				"quantity": 10,
				"received_type": "Accepted",
			},
			{
				"item_variant": v_part,
				"set_combination": c_part,
				"quantity": 5,
				"received_type": "Rejected",
			},
		]
		harness = _FinishingReworkHarness(
			lot="LOT-PARITY",
			packing_rows=[
				{"item_variant": v_done, "set_combination": c_done, "quantity": 750},
				{"item_variant": v_part, "set_combination": c_part, "quantity": 200},
				{"item_variant": v_clean, "set_combination": c_clean, "quantity": 100},
			],
			stitching_rows=[
				{
					"item_variant": v_done,
					"set_combination": c_done,
					"quantity": 750,
					"delivered_quantity": 739,
					"received_qty": 739,
					"received_type_json": '{"Accepted": 500, "Misstitch": 239}',
				},
				{
					"item_variant": v_part,
					"set_combination": c_part,
					"quantity": 200,
					"delivered_quantity": 200,
					"received_qty": 200,
					"received_type_json": '{"Accepted": 120, "Oil Mark": 80}',
				},
				{
					"item_variant": v_clean,
					"set_combination": c_clean,
					"quantity": 100,
					"delivered_quantity": 100,
					"received_qty": 100,
					"received_type_json": '{"Accepted": 100}',
				},
			],
			cutting_rows=[
				{"item_variant": v_done, "set_combination": c_done, "received_qty": 750},
				{"item_variant": v_part, "set_combination": c_part, "received_qty": 200},
				{"item_variant": v_clean, "set_combination": c_clean, "received_qty": 100},
			],
			rework_docs=[rework_doc],
			rework_wo_grn_rows=rework_wo_grn_rows,
		)
		with harness.patch_all():
			plan_name = finishing_work_order.create_or_refresh_finishing_plan(harness.packing_wo)
			plan = harness.plans[plan_name]
			created_rework = _rework_snapshot(plan)
			created_detail_reworked = _detail_reworked_snapshot(plan)

			rebuild.rebuild_finishing_plan(plan_name, check_permission=False)
			rebuilt_rework = _rework_snapshot(plan)
			rebuilt_detail_reworked = _detail_reworked_snapshot(plan)

		self.assertEqual(created_rework, rebuilt_rework)
		self.assertEqual(created_detail_reworked, rebuilt_detail_reworked)

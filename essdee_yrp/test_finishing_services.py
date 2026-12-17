from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from essdee_yrp.finishing import closure
from essdee_yrp.finishing.closure import complete_audit, complete_ocr, request_audit
from essdee_yrp.finishing.grn import (
	_update_finishing_inward,
	_update_return_receipt,
	apply_goods_received_note,
)
from essdee_yrp.finishing.insights import fetch_rejected_quantity
from essdee_yrp.finishing.ocr import _empty_part, _empty_size, get_ocr_details, get_unaccountable_balance
from essdee_yrp.finishing.old_lot import (
	_apply_lot_transfer_to_finishing,
	_record_split_history,
	_reverse_split_history,
	create_lot_transfer,
	fetch_from_old_lot,
)
from essdee_yrp.finishing.old_lot_history import get_old_lot_received_rows
from essdee_yrp.finishing.packing_grn import _allocate_set_rows
from essdee_yrp.finishing.parsing import json_object
from essdee_yrp.finishing.rebuild import _apply_rework_receipt_rows
from essdee_yrp.finishing.reports import (
	apply_set_item_multiplier_to_packing_report,
)
from essdee_yrp.finishing.state import (
	get_finishing_plan_dict,
	get_finishing_plan_list,
)
from essdee_yrp.finishing.status import (
	compute_received_status,
	get_finishing_dispatch_totals,
	get_unaccountable_quantity,
)
from essdee_yrp.finishing.transactions import _normalize_dispatch_quantities


class TestFinishingServices(IntegrationTestCase):
	@patch("essdee_yrp.finishing.rebuild.rebuild_finishing_plan")
	def test_legacy_fetch_rejected_button_uses_complete_authoritative_rebuild(self, rebuild):
		fetch_rejected_quantity("FP-1")

		rebuild.assert_called_once_with("FP-1", check_permission=True)

	@patch("essdee_yrp.finishing.rebuild.rebuild_finishing_plan")
	@patch("essdee_yrp.finishing.grn._is_finishing_inward_process", return_value=True)
	@patch("essdee_yrp.finishing.grn.frappe.db.get_value", return_value="FP-1")
	def test_rework_grn_uses_authoritative_rebuild_instead_of_new_inward(
		self, _get_value, _is_finishing, rebuild
	):
		grn = _doc(
			name="GRN-REWORK-1",
			against="YRP Work Order",
			against_id="WO-REWORK-1",
			lot="LOT-1",
			process_name="Stitching",
			is_rework=1,
			includes_packing=0,
		)

		apply_goods_received_note(grn, cancelled=False)

		rebuild.assert_called_once_with("FP-1", check_permission=False)

	def test_rework_receipt_rows_clear_only_accepted_or_rejected_projection(self):
		key = ("VAR-1", (("major_colour", "Blue"),))
		items = {key: {"item_variant": "VAR-1"}}
		rework = {key: {"quantity": 5, "reworked_quantity": 1, "rejected_qty": 0}}
		rows = [
			_row(
				item_variant="VAR-1",
				quantity=3,
				received_type="Accepted",
				set_combination='{"major_colour":"Blue"}',
			),
			_row(
				item_variant="VAR-1",
				quantity=1,
				received_type="Rejected",
				set_combination='{"major_colour":"Blue"}',
			),
			_row(
				item_variant="VAR-1",
				quantity=1,
				received_type="Misstitch",
				set_combination='{"major_colour":"Blue"}',
			),
		]

		_apply_rework_receipt_rows(rows, items, rework, "Accepted", "Rejected")

		self.assertEqual(rework[key]["quantity"], 5)
		self.assertEqual(rework[key]["reworked_quantity"], 4)
		self.assertEqual(rework[key]["rejected_qty"], 1)

	def test_legacy_dispatch_grid_reads_only_positive_current_quantities(self):
		self.assertEqual(
			_normalize_dispatch_quantities(
				{
					"45 cm": {"packed": 4, "dispatched": 0, "cur_dispatch": 1},
					"50 cm": {"packed": 0, "dispatched": 0, "cur_dispatch": 0},
				}
			),
			{"45 cm": 1},
		)

	def test_legacy_packing_allocates_complete_sets_across_combinations(self):
		sepia = [
			_row(idx=1, set_combination='{"major_colour":"Sepia"}', delivered_quantity=12),
			_row(idx=2, set_combination='{"major_colour":"Sepia"}', delivered_quantity=12),
		]
		pista = [
			_row(idx=3, set_combination='{"major_colour":"Pista"}', delivered_quantity=12),
			_row(idx=4, set_combination='{"major_colour":"Pista"}', delivered_quantity=12),
		]

		allocations = _allocate_set_rows([*sepia, *pista], 20)

		self.assertEqual([quantity for _rows, quantity in allocations], [12, 8])
		self.assertTrue(all(len(rows) == 2 for rows, _quantity in allocations))

	def test_legacy_packing_does_not_reuse_a_combination_across_split_output_rows(self):
		red = [
			_row(name="RED-TOP", idx=1, set_combination='{"major_colour":"Red"}', delivered_quantity=12),
			_row(name="RED-BOTTOM", idx=2, set_combination='{"major_colour":"Red"}', delivered_quantity=12),
		]
		pista = [
			_row(name="PISTA-TOP", idx=3, set_combination='{"major_colour":"Pista"}', delivered_quantity=8),
			_row(
				name="PISTA-BOTTOM", idx=4, set_combination='{"major_colour":"Pista"}', delivered_quantity=8
			),
		]
		balances = {row.name: row.delivered_quantity for row in [*red, *pista]}

		first = _allocate_set_rows([*red, *pista], 10, balances)
		second = _allocate_set_rows([*red, *pista], 10, balances)

		self.assertEqual([quantity for _rows, quantity in first], [10])
		self.assertEqual([quantity for _rows, quantity in second], [2, 8])
		self.assertTrue(all(quantity == 0 for quantity in balances.values()))

	def test_legacy_double_encoded_set_combination_is_unwrapped(self):
		value = '"{\\"major_colour\\":\\"Green\\",\\"major_part\\":\\"Top\\"}"'

		self.assertEqual(
			json_object(value),
			{"major_colour": "Green", "major_part": "Top"},
		)

	def test_legacy_double_encoded_combination_builds_finishing_state(self):
		doc = _doc(
			finishing_plan_details=[
				_row(
					item_variant="VAR-1",
					set_combination='"{\\"major_colour\\":\\"Green\\"}"',
					accepted_qty=4,
				)
			]
		)

		indexed = get_finishing_plan_dict(doc)

		self.assertEqual(
			indexed[("VAR-1", (("major_colour", "Green"),))]["accepted_qty"],
			4,
		)

	@patch(
		"essdee_yrp.finishing.grn._received_type_defaults",
		return_value=("Accepted", "Rejected"),
	)
	def test_grn_finishing_inward_apply_and_cancel_are_symmetric(self, _defaults):
		doc = _doc(finishing_plan_details=[_row(item_variant="VAR-1", received_type_json='{"Accepted":2}')])
		grn = _doc(
			items=[
				_row(item_variant="VAR-1", received_type="Accepted", quantity=3),
				_row(item_variant="VAR-1", received_type="Rejected", quantity=1),
			]
		)

		_update_finishing_inward(doc, grn, cancelled=False)
		row = doc.finishing_plan_details[0]
		self.assertEqual(row["delivered_quantity"], 4)
		self.assertEqual(row["accepted_qty"], 3)
		self.assertEqual(frappe.parse_json(row["received_type_json"]), {"Accepted": 5, "Rejected": 1})
		self.assertEqual(doc.finishing_plan_reworked_details[0]["quantity"], 1)

		_update_finishing_inward(doc, grn, cancelled=True)
		row = doc.finishing_plan_details[0]
		self.assertEqual(row["delivered_quantity"], 0)
		self.assertEqual(row["accepted_qty"], 0)
		self.assertEqual(frappe.parse_json(row["received_type_json"]), {"Accepted": 2, "Rejected": 0})
		self.assertEqual(doc.finishing_plan_reworked_details[0]["quantity"], 0)

	@patch(
		"essdee_yrp.finishing.grn._received_type_defaults",
		return_value=("Accepted", "Rejected"),
	)
	def test_finishing_return_updates_return_and_rework_buckets(self, _defaults):
		doc = _doc(
			finishing_plan_details=[
				_row(
					item_variant="VAR-1",
					accepted_qty=10,
					dc_qty=10,
				)
			]
		)
		grn = _doc(
			name="GRN-RETURN",
			is_pack=0,
			from_finishing=1,
			items=[
				_row(item_variant="VAR-1", received_type="Accepted", quantity=2),
				_row(item_variant="VAR-1", received_type="Rejected", quantity=1),
			],
		)

		_update_return_receipt(doc, grn, cancelled=False)
		row = doc.finishing_plan_details[0]
		self.assertEqual(row["return_qty"], 2)
		self.assertEqual(row["accepted_qty"], 9)
		self.assertEqual(row["dc_qty"], 7)
		self.assertEqual(doc.finishing_plan_reworked_details[0]["rejected_qty"], 1)

		_update_return_receipt(doc, grn, cancelled=True)
		row = doc.finishing_plan_details[0]
		self.assertEqual(row["return_qty"], 0)
		self.assertEqual(row["accepted_qty"], 10)
		self.assertEqual(row["dc_qty"], 10)
		self.assertEqual(doc.finishing_plan_reworked_details[0]["rejected_qty"], 0)

	def test_set_item_dpr_multiplies_pieces_but_not_physical_boxes(self):
		packing = _row(
			size_pieces={"S": 50, "M": 25},
			total_pieces=75,
			total_boxes=15,
			pieces_per_box=5,
		)
		ipd = _row(
			is_set_item=1,
			set_item_combination_details=[
				_row(set_item_attribute_value="Top"),
				_row(set_item_attribute_value="Bottom"),
			],
		)

		result = apply_set_item_multiplier_to_packing_report(packing, ipd)

		self.assertEqual(result.size_pieces, {"S": 100.0, "M": 50.0})
		self.assertEqual(result.total_pieces, 150.0)
		self.assertEqual(result.total_boxes, 15)
		self.assertEqual(result.pieces_per_box, 5)

	def test_detail_state_round_trip_preserves_business_quantities(self):
		doc = _doc(
			finishing_plan_details=[
				_row(
					item_variant="VAR-1",
					set_combination='{"major_colour":"Blue"}',
					received_type_json='{"Accepted":12}',
					cutting_qty=20,
					delivered_quantity=12,
					ironing_excess=2,
				)
			]
		)
		indexed = get_finishing_plan_dict(doc)
		rows = get_finishing_plan_list(indexed)

		self.assertEqual(rows[0]["item_variant"], "VAR-1")
		self.assertEqual(rows[0]["cutting_qty"], 20)
		self.assertEqual(rows[0]["delivered_quantity"], 12)
		self.assertEqual(rows[0]["ironing_excess"], 2)
		self.assertEqual(frappe.parse_json(rows[0]["received_type_json"]), {"Accepted": 12})

	@patch("essdee_yrp.finishing.old_lot.apply_auto_fp_status")
	@patch("essdee_yrp.finishing.old_lot.frappe.get_doc")
	def test_lot_transfer_submit_and_cancel_are_symmetric(self, get_doc, _status):
		plan = _doc(
			name="FP-1",
			lot_transfer_list="{}",
			finishing_plan_details=[_row(item_variant="VAR-1", set_combination='{"major_colour":"Blue"}')],
		)
		transfer = _doc(
			name="LT-1",
			finishing_plan="FP-1",
			items=[
				_row(
					item="VAR-1",
					qty=4,
					set_combination='{"major_colour":"Blue"}',
				)
			],
		)
		get_doc.return_value = plan

		_apply_lot_transfer_to_finishing(transfer, cancelled=False)
		self.assertEqual(plan.finishing_plan_details[0]["lot_transferred"], 4)
		self.assertIn("LT-1", frappe.parse_json(plan.lot_transfer_list))

		_apply_lot_transfer_to_finishing(transfer, cancelled=True)
		self.assertEqual(plan.finishing_plan_details[0]["lot_transferred"], 0)
		self.assertNotIn("LT-1", frappe.parse_json(plan.lot_transfer_list))

	@patch("essdee_yrp.finishing.old_lot.apply_auto_fp_status")
	@patch("essdee_yrp.finishing.old_lot.frappe.get_doc")
	def test_old_lot_history_uses_source_side_single_source_of_truth(self, get_doc, _status):
		available = _row(
			source_fp="FP-SOURCE",
			source_lot="LOT-OLD",
			warehouse="WH-1",
			item_variant="VAR-1",
			balance_loose_piece=5,
			balance_loose_piece_set=2,
			transfer_loose_piece=3,
			transfer_loose_piece_set=1,
			lot_transfer=None,
		)
		destination = _doc(
			name="FP-DEST",
			lot="LOT-NEW",
			finishing_old_lot_items=[available],
			finishing_old_lot_received_items=[],
		)
		source = _doc(
			name="FP-SOURCE",
			delivery_location="WH-1",
			finishing_old_lot_given_items=[],
		)
		transfer = _doc(
			name="LT-1",
			finishing_plan="FP-DEST",
			items=[_row(to_lot="LOT-NEW")],
		)
		get_doc.side_effect = lambda _doctype, name: destination if name == "FP-DEST" else source
		contribution = {
			"source_fp": "FP-SOURCE",
			"source_lot": "LOT-OLD",
			"item_variant": "VAR-1",
			"colour": "Blue",
			"part": "Top",
			"set_combination": {"major_colour": "Blue", "major_part": "Top"},
			"size": "S",
			"loose_piece": 3,
			"loose_piece_set": 1,
		}

		_record_split_history(destination, transfer, [contribution])
		self.assertEqual(available.balance_loose_piece, 5)
		self.assertEqual(available.balance_loose_piece_set, 2)
		self.assertEqual(destination.finishing_old_lot_received_items, [])
		self.assertEqual(len(source.finishing_old_lot_given_items), 1)

		with patch(
			"essdee_yrp.finishing.old_lot.frappe.get_all",
			side_effect=[["FP-SOURCE"], []],
		):
			_reverse_split_history(transfer)
		self.assertEqual(source.finishing_old_lot_given_items, [])

	@patch("essdee_yrp.finishing.status.now", lambda: "2026-09-28 10:00:00")
	@patch("essdee_yrp.finishing.closure.frappe.get_doc")
	def test_complete_ocr_requires_completed_audit(self, get_doc):
		plan = _doc(name="FP-1", fp_status="Audit Completed", lot="LOT-1")
		get_doc.return_value = plan

		with (
			patch.object(closure.frappe, "get_roles", return_value=["System Manager"]),
			patch.object(
				closure,
				"close_linked_production_order_if_all_lots_audited",
			) as close_order,
		):
			result = complete_ocr("FP-1")

		self.assertEqual(result, {"fp_status": "OCR Completed"})
		self.assertEqual(plan.fp_status, "OCR Completed")
		self.assertEqual(plan.fp_status_since, "2026-09-28 10:00:00")
		close_order.assert_called_once_with("LOT-1")

	@patch("essdee_yrp.finishing.status.now", lambda: "2026-09-28 10:00:00")
	@patch("essdee_yrp.finishing.closure.frappe.get_doc")
	def test_complete_ocr_accepts_auto_closed_plan(self, get_doc):
		plan = _doc(name="FP-1", fp_status="Auto Closed", lot="LOT-1")
		get_doc.return_value = plan

		with (
			patch.object(closure.frappe, "get_roles", return_value=["System Manager"]),
			patch.object(
				closure,
				"close_linked_production_order_if_all_lots_audited",
			) as close_order,
		):
			result = complete_ocr("FP-1")

		self.assertEqual(result, {"fp_status": "OCR Completed"})
		self.assertEqual(plan.fp_status, "OCR Completed")
		self.assertEqual(plan.fp_status_since, "2026-09-28 10:00:00")
		close_order.assert_called_once_with("LOT-1")

	@patch("essdee_yrp.finishing.status.now", lambda: "2026-09-28 10:00:00")
	def test_audit_request_and_completion_capture_dates(self):
		plan = _doc(
			name="FP-1",
			fp_status="Dispatched",
			lot="LOT-1",
			audit_requested_date=None,
			audit_completed_date=None,
		)
		with (
			patch.object(closure.frappe, "get_doc", return_value=plan),
			patch.object(closure, "today", return_value="2026-09-28"),
		):
			request_audit("FP-1")
		self.assertEqual(plan.fp_status, "Ready for Audit")
		self.assertEqual(plan.fp_status_since, "2026-09-28 10:00:00")
		self.assertEqual(plan.audit_requested_date, "2026-09-28")

		with (
			patch.object(closure, "require_accounts_user_role"),
			patch.object(closure.frappe, "get_doc", return_value=plan),
			patch.object(closure, "today", return_value="2026-09-29"),
			patch.object(
				closure,
				"close_linked_production_order_if_all_lots_audited",
			) as close_order,
		):
			complete_audit("FP-1")
		self.assertEqual(plan.fp_status, "Audit Completed")
		self.assertEqual(plan.fp_status_since, "2026-09-28 10:00:00")
		self.assertEqual(plan.audit_completed_date, "2026-09-29")
		close_order.assert_called_once_with("LOT-1")

	@patch("essdee_yrp.finishing.closure.now", lambda: "2026-09-28 10:00:00")
	def test_daily_job_auto_closes_audits_older_than_30_days(self):
		with (
			patch.object(closure, "today", return_value="2026-09-28"),
			patch.object(
				closure.frappe,
				"get_all",
				return_value=["FP-OLD"],
			) as get_all,
			patch.object(closure.frappe.db, "set_value") as set_value,
		):
			self.assertEqual(
				closure.auto_close_audited_finishing_plans_after_30_days(),
				1,
			)
		get_all.assert_called_once_with(
			"SD YRP Finishing Plan",
			filters={
				"fp_status": "Audit Completed",
				"audit_completed_date": ("<", "2026-08-29"),
			},
			pluck="name",
		)
		self.assertEqual(set_value.call_args.args[:2], ("SD YRP Finishing Plan", "FP-OLD"))
		self.assertEqual(set_value.call_args.args[2]["fp_status"], "Auto Closed")
		self.assertEqual(set_value.call_args.args[2]["fp_status_since"], "2026-09-28 10:00:00")

	def test_destination_receipts_are_derived_from_source_history(self):
		destination = _doc(
			name="FP-DEST",
			finishing_old_lot_received_items=[],
		)
		given = _row(
			source_fp="FP-SOURCE",
			item_variant="VAR-1",
			size="S",
			loose_piece_given=8,
			lot_transfer=None,
		)
		with patch(
			"essdee_yrp.finishing.old_lot_history.frappe.get_all",
			side_effect=[
				[given],
				[_row(name="FP-SOURCE", lot="LOT-SOURCE")],
			],
		):
			received = get_old_lot_received_rows(destination)
		self.assertEqual(len(received), 1)
		self.assertEqual(received[0].source_lot, "LOT-SOURCE")
		self.assertEqual(received[0].loose_piece_taken, 8)

	@patch("essdee_yrp.finishing.status.get_set_item_parts_count", return_value=2)
	@patch("essdee_yrp.finishing.status.get_finishing_packing_summary")
	def test_legacy_set_dispatch_converts_boxes_to_component_pieces(self, packing_summary, _parts_count):
		packing_summary.return_value = frappe._dict(dynamic_ratio_packing=False)
		doc = _doc(
			pieces_per_box=5,
			finishing_plan_details=[_row(cutting_qty=200)],
			finishing_plan_grn_details=[_row(dispatched=10)],
		)

		totals = get_finishing_dispatch_totals(doc)

		self.assertEqual(totals.total_dispatched_pieces, 100)
		self.assertEqual(totals.dispatch_percentage, 50)

	@patch("essdee_yrp.finishing.status.get_set_item_parts_count", return_value=2)
	@patch("essdee_yrp.finishing.status.get_finishing_packing_summary")
	def test_dynamic_set_dispatch_converts_sets_to_component_pieces(self, packing_summary, _parts_count):
		packing_summary.return_value = frappe._dict(
			dynamic_ratio_packing=True,
			total_dispatched=100,
		)
		doc = _doc(finishing_plan_details=[_row(cutting_qty=200)])

		totals = get_finishing_dispatch_totals(doc)

		self.assertEqual(totals.total_dispatched_pieces, 200)
		self.assertEqual(totals.dispatch_percentage, 100)

	@patch("essdee_yrp.finishing.status.get_ocr_details")
	@patch("essdee_yrp.finishing.status.get_finishing_dispatch_totals")
	@patch("essdee_yrp.finishing.status.get_finishing_plan_total_cutting", return_value=100)
	@patch("essdee_yrp.finishing.status.frappe.get_cached_doc")
	def test_ocr_size_balances_cannot_cancel_for_fully_dispatched_status(
		self, get_settings, _total_cutting, dispatch_totals, ocr_details
	):
		part = _empty_part()
		for size, dispatched in (("S", 110), ("M", 90)):
			part["total"][size] = _empty_size()
			part["total"][size].update(sewing_received=100, dispatched_piece=dispatched)
		ocr_details.return_value = {"Item": part}
		get_settings.return_value = _row(
			partial_received_percentage=50,
			partially_dispatched_percentage=90,
		)
		dispatch_totals.return_value = _row(total_dispatched_pieces=98)
		doc = _doc(finishing_plan_details=[])

		self.assertEqual(sum(get_unaccountable_balance(values) for values in part["total"].values()), 0)
		self.assertEqual(get_unaccountable_quantity(doc), 20)
		self.assertEqual(compute_received_status(doc), "Dispatched")

	@patch("essdee_yrp.finishing.status.get_ocr_details")
	@patch("essdee_yrp.finishing.status.get_finishing_dispatch_totals")
	@patch("essdee_yrp.finishing.status.get_finishing_plan_total_cutting", return_value=100)
	@patch("essdee_yrp.finishing.status.frappe.get_cached_doc")
	def test_balanced_ocr_sizes_allow_fully_dispatched_status(
		self, get_settings, _total_cutting, dispatch_totals, ocr_details
	):
		part = _empty_part()
		for size in ("S", "M"):
			part["total"][size] = _empty_size()
			part["total"][size].update(
				sewing_received=100,
				old_lot=10,
				ironing_excess=2,
				dispatched_piece=98,
				rejected=3,
				loose_piece_set=1,
				loose_piece=4,
				pending=3,
				transferred=1,
				transferred_as_loose_piece=2,
			)
		ocr_details.return_value = {"Item": part}
		get_settings.return_value = _row(
			partial_received_percentage=50,
			partially_dispatched_percentage=90,
		)
		dispatch_totals.return_value = _row(total_dispatched_pieces=98)
		doc = _doc(finishing_plan_details=[])

		self.assertEqual(get_unaccountable_quantity(doc), 0)
		self.assertEqual(compute_received_status(doc), "Fully Dispatched")

	def test_unaccountable_balance_field_signs_match_production_api(self):
		fields = (
			("sewing_received", 1),
			("old_lot", 1),
			("ironing_excess", 1),
			("transferred", -1),
			("transferred_as_loose_piece", -1),
			("dispatched_piece", -1),
			("rejected", -1),
			("loose_piece_set", -1),
			("loose_piece", -1),
			("pending", -1),
		)
		for empty_values in (_empty_part, _empty_size):
			for field, expected in fields:
				with self.subTest(values=empty_values.__name__, field=field):
					values = empty_values()
					values[field] = 1
					self.assertEqual(get_unaccountable_balance(values), expected)

	@patch("essdee_yrp.finishing.status.get_ocr_details", side_effect=frappe.DoesNotExistError)
	@patch("essdee_yrp.finishing.status.get_finishing_dispatch_totals")
	@patch("essdee_yrp.finishing.status.get_finishing_plan_total_cutting", return_value=100)
	@patch("essdee_yrp.finishing.status.frappe.get_cached_doc")
	def test_fully_dispatched_status_propagates_ocr_errors(
		self, get_settings, _total_cutting, dispatch_totals, ocr_details
	):
		get_settings.return_value = _row(
			partial_received_percentage=50,
			partially_dispatched_percentage=90,
		)
		dispatch_totals.return_value = _row(total_dispatched_pieces=98)
		doc = _doc(finishing_plan_details=[])

		with self.assertRaises(frappe.DoesNotExistError):
			compute_received_status(doc)
		ocr_details.assert_called_once_with(doc)

	@patch("essdee_yrp.finishing.status.get_unaccountable_quantity", return_value=0)
	@patch("essdee_yrp.finishing.status.get_finishing_dispatch_totals")
	@patch("essdee_yrp.finishing.status.get_finishing_plan_total_cutting", return_value=100)
	@patch("essdee_yrp.finishing.status.frappe.get_cached_doc")
	def test_status_becomes_fully_dispatched_only_with_zero_ocr_balance(
		self, get_settings, _total_cutting, dispatch_totals, _unaccountable
	):
		get_settings.return_value = _row(
			partial_received_percentage=50,
			partially_dispatched_percentage=90,
		)
		dispatch_totals.return_value = _row(total_dispatched_pieces=98)
		doc = _doc(finishing_plan_details=[])

		self.assertEqual(compute_received_status(doc), "Fully Dispatched")

	@patch("essdee_yrp.finishing.status.get_unaccountable_quantity")
	@patch("essdee_yrp.finishing.status.get_finishing_dispatch_totals")
	@patch("essdee_yrp.finishing.status.get_finishing_plan_total_cutting", return_value=100)
	@patch("essdee_yrp.finishing.status.frappe.get_cached_doc")
	def test_dispatch_status_thresholds_match_production_api(
		self, get_settings, _total_cutting, dispatch_totals, unaccountable
	):
		doc = _doc(finishing_plan_details=[])
		cases = [
			(89.99, 90, 0, "Partially Dispatched"),
			(90, 90, 0, "Dispatched"),
			(97, 90, 0, "Dispatched"),
			(97.01, 90, 0, "Fully Dispatched"),
			(98, 90, 5, "Dispatched"),
			(10, None, 0, "Dispatched"),
		]
		for dispatched, threshold, balance, expected in cases:
			with self.subTest(dispatched=dispatched, threshold=threshold, unaccountable=balance):
				get_settings.return_value = _row(
					partial_received_percentage=50,
					partially_dispatched_percentage=threshold,
				)
				dispatch_totals.return_value = _row(total_dispatched_pieces=dispatched)
				unaccountable.return_value = balance

				self.assertEqual(compute_received_status(doc), expected)

	@patch("essdee_yrp.finishing.status.get_finishing_dispatch_totals")
	@patch("essdee_yrp.finishing.status.get_finishing_plan_total_cutting", return_value=100)
	@patch("essdee_yrp.finishing.status.frappe.get_cached_doc")
	def test_zero_status_thresholds_are_preserved(self, get_settings, _total_cutting, dispatch_totals):
		get_settings.return_value = _row(
			partial_received_percentage=0,
			partially_dispatched_percentage=0,
		)
		dispatch_totals.return_value = _row(total_dispatched_pieces=10)
		doc = _doc(finishing_plan_details=[])

		self.assertEqual(compute_received_status(doc), "Dispatched")

		dispatch_totals.return_value = _row(total_dispatched_pieces=0)
		doc = _doc(finishing_plan_details=[_row(delivered_quantity=1)])
		self.assertEqual(compute_received_status(doc), "Ready to Pack")


class TestFinishingOCRParity(TestCase):
	def setUp(self):
		self.attributes = {part: {"Part": part, "Colour": "Blue", "Size": "S"} for part in ("Top", "Bottom")}
		self.ipd = _doc(
			is_set_item=1,
			major_attribute_value="Top",
			item_attributes=[_row(attribute="Part", mapping="PARTS")],
			set_item_combination_details=[_row(set_item_attribute_value=part) for part in self.attributes],
		)
		self.packing = _row(dynamic_ratio_packing=False, sizes={})
		cached_docs = {
			"YRP Item Production Detail": self.ipd,
			"SD YRP Lot": _doc(lot_order_details=[]),
			"SD YRP MRP Settings": _row(partially_dispatched_percentage=90),
		}
		for target, kwargs in (
			("ocr.get_variant_attr_details", {"side_effect": self.attributes.__getitem__}),
			("ocr.attribute_db.get_value", {"return_value": (1, "Colour", "Size", "Part")}),
			("inward.get_mapping_values", {"return_value": ["Top", "Bottom"]}),
			("ocr.get_finishing_packing_summary", {"return_value": self.packing}),
			("status.get_finishing_packing_summary", {"return_value": self.packing}),
			("ocr.frappe.get_cached_doc", {"side_effect": lambda doctype, *args: cached_docs[doctype]}),
			("old_lot_history.frappe.get_all", {"return_value": []}),
		):
			patcher = patch(f"essdee_yrp.finishing.{target}", **kwargs)
			patcher.start()
			self.addCleanup(patcher.stop)
		self.doc = _doc(
			name="FP-1",
			production_detail="IPD-1",
			lot="LOT-1",
			pieces_per_box=1,
			finishing_plan_details=[
				_row(
					item_variant=part,
					set_combination='{"major_colour":"Blue"}',
					cutting_qty=100,
					delivered_quantity=100,
					return_qty=2,
				)
				for part in self.attributes
			],
			finishing_plan_grn_details=[_row(item_variant="Top", quantity=98, dispatched=98)],
		)

	def test_set_old_lot_given_loose_pieces_allow_fully_dispatched_status(self):
		self.doc.finishing_old_lot_given_items = [
			_row(item_variant="Top", set_combination='{"major_colour":"Blue"}', loose_piece_given=2)
		]
		self.assertEqual(get_unaccountable_quantity(self.doc), 0)
		self.assertEqual(compute_received_status(self.doc), "Fully Dispatched")

	def test_set_old_lot_receipts_do_not_inflate_loose_buckets(self):
		self.doc.name = None
		for row in self.doc.finishing_plan_details:
			row.lot_transferred = 3
		self.doc.finishing_plan_grn_details = [_row(item_variant="Top", quantity=101, dispatched=101)]
		self.doc.finishing_old_lot_received_items = [
			_row(
				item_variant=part,
				set_combination='{"major_colour":"Blue"}',
				loose_piece_taken=1,
				loose_piece_set_taken=2,
			)
			for part in self.attributes
		]
		self.assertEqual(get_unaccountable_quantity(self.doc), 0)
		for part, values in get_ocr_details(self.doc).items():
			self.assertEqual(values["old_lot"], 3)
			self.assertEqual(values["total"]["S"]["old_lot"], 3)
			colour = values["data"][f"Blue (Blue) @ {part}"]
			for target in (values, values["total"]["S"], colour["colour_total"], colour["values"]["S"]):
				self.assertEqual((target["loose_piece"], target["loose_piece_set"]), (2, 0))

	def test_old_lot_received_counts_only_as_inward_not_loose_and_source_subtracts_given(self):
		destination = _doc(
			name="FP-DEST",
			production_detail="IPD-1",
			lot="LOT-DEST",
			pieces_per_box=1,
			finishing_plan_details=[
				_row(
					item_variant="Top",
					set_combination='{"major_colour":"Blue"}',
					cutting_qty=100,
					delivered_quantity=100,
					lot_transferred=59,
					return_qty=0,
					pack_return_qty=0,
				)
			],
			finishing_plan_grn_details=[_row(item_variant="Top", quantity=159, dispatched=159)],
		)
		source = _doc(
			name="FP-SRC",
			production_detail="IPD-1",
			lot="LOT-SRC",
			pieces_per_box=1,
			finishing_plan_details=[
				_row(
					item_variant="Top",
					set_combination='{"major_colour":"Blue"}',
					cutting_qty=169,
					delivered_quantity=169,
					return_qty=10,
					pack_return_qty=59,
				)
			],
			finishing_plan_grn_details=[_row(item_variant="Top", quantity=100, dispatched=100)],
			finishing_old_lot_given_items=[
				_row(
					destination_fp="FP-DEST",
					item_variant="Top",
					set_combination='{"major_colour":"Blue"}',
					loose_piece_given=4,
					loose_piece_set_given=59,
				)
			],
		)
		given_lookup = [
			_row(
				source_fp="FP-SRC",
				item_variant="Top",
				set_combination='{"major_colour":"Blue"}',
				loose_piece_given=0,
				loose_piece_set_given=59,
				lot_transfer=None,
			)
		]
		with (
			patch("essdee_yrp.finishing.ocr.attribute_db.get_value", return_value=(0, "Colour", "Size", None)),
			patch(
				"essdee_yrp.finishing.old_lot_history.frappe.get_all",
				side_effect=[given_lookup, [_row(name="FP-SRC", lot="LOT-SRC")]],
			),
		):
			dest_ocr = get_ocr_details(destination)["Item"]
			dest_colour = dest_ocr["data"]["Blue"]
			self.assertEqual(dest_ocr["old_lot"], 59)
			self.assertEqual(dest_ocr["total"]["S"]["old_lot"], 59)
			self.assertEqual(dest_ocr["total_inward"], 159)
			for target in (
				dest_ocr,
				dest_ocr["total"]["S"],
				dest_colour["colour_total"],
				dest_colour["values"]["S"],
			):
				self.assertEqual((target["loose_piece"], target["loose_piece_set"]), (0, 0))
			self.assertEqual(get_unaccountable_quantity(destination), 0)

		with patch("essdee_yrp.finishing.ocr.attribute_db.get_value", return_value=(0, "Colour", "Size", None)):
			src_ocr = get_ocr_details(source)["Item"]
			src_colour = src_ocr["data"]["Blue"]
			for target in (
				src_ocr,
				src_ocr["total"]["S"],
				src_colour["colour_total"],
				src_colour["values"]["S"],
			):
				self.assertEqual((target["loose_piece"], target["loose_piece_set"]), (6, 0))
			self.assertEqual(src_ocr["transferred_as_loose_piece"], 63)
			self.assertEqual(src_ocr["total"]["S"]["transferred_as_loose_piece"], 63)
			self.assertEqual(get_unaccountable_quantity(source), 0)

	def test_rework_negative_pending_is_preserved(self):
		self.doc.finishing_plan_reworked_details = [
			_row(
				item_variant="Top",
				set_combination='{"major_colour":"Blue"}',
				quantity=10,
				reworked_quantity=5,
				rejected_qty=8,
			)
		]
		self.assertEqual(get_unaccountable_quantity(self.doc), 5)
		values = get_ocr_details(self.doc)["Top"]
		colour = values["data"]["Blue (Blue) @ Top"]
		for target in (values, values["total"]["S"], colour["colour_total"], colour["values"]["S"]):
			self.assertEqual(target["pending"], -3)

	def test_rework_missing_grid_colour_or_part_raises(self):
		for part, colour in (("Top", "Red"), ("Sleeve", "Blue")):
			with self.subTest(part=part, colour=colour):
				self.attributes["Rework"] = {"Part": part, "Colour": colour, "Size": "S"}
				self.doc.finishing_plan_reworked_details = [
					_row(item_variant="Rework", set_combination='{"major_colour":"Blue"}')
				]
				with self.assertRaises(KeyError):
					get_unaccountable_quantity(self.doc)

	def test_packing_missing_ipd_part_raises(self):
		self.doc.finishing_plan_details = self.doc.finishing_plan_details[:1]
		for dynamic in (False, True):
			with self.subTest(dynamic=dynamic):
				self.packing.dynamic_ratio_packing = dynamic
				with self.assertRaises(KeyError):
					get_unaccountable_quantity(self.doc)

	def test_dynamic_packing_totals_missing_ipd_part_raise_without_grn(self):
		self.doc.finishing_plan_details = self.doc.finishing_plan_details[:1]
		self.doc.finishing_plan_grn_details = []
		self.packing.update(dynamic_ratio_packing=True, total_packed_boxes=98, total_dispatched_boxes=98)
		with self.assertRaises(KeyError):
			get_unaccountable_quantity(self.doc)

	def test_packing_missing_size_cell_raises(self):
		self.attributes["Packed"] = {"Size": "M"}
		self.doc.finishing_plan_grn_details[0].item_variant = "Packed"
		with self.assertRaises(KeyError):
			get_unaccountable_quantity(self.doc)

	def test_zero_packing_rows_for_sizes_outside_the_plan_are_ignored(self):
		self.attributes["Placeholder"] = {"Part": "Top", "Colour": "Blue", "Size": "75 cm"}
		self.doc.finishing_plan_grn_details.append(_row(item_variant="Placeholder", quantity=0, dispatched=0))
		self.assertNotIn("75 cm", get_ocr_details(self.doc)["Top"]["total"])
		self.assertEqual(compute_received_status(self.doc), "Fully Dispatched")

	def test_set_packing_missing_mapping_raises(self):
		self.ipd.item_attributes = []
		with self.assertRaises(TypeError):
			get_unaccountable_quantity(self.doc)

	def test_destination_derived_receipts_exclude_unrelated_legacy_rows(self):
		self.doc.finishing_old_lot_received_items = [_row(item_variant="Bottom", loose_piece_taken=9)]
		given = _row(source_fp="FP-SOURCE", item_variant="Top", loose_piece_given=2)
		with patch(
			"essdee_yrp.finishing.old_lot_history.frappe.get_all",
			side_effect=[[given], [_row(name="FP-SOURCE", lot="LOT-SOURCE")]],
		):
			received = get_old_lot_received_rows(self.doc)
		self.assertEqual([(row.item_variant, row.loose_piece_taken) for row in received], [("Top", 2)])

	def test_cancelled_source_receipts_do_not_fall_back_to_legacy_rows(self):
		self.doc.finishing_old_lot_received_items = [_row(item_variant="Bottom", loose_piece_taken=9)]
		given = _row(source_fp="FP-SOURCE", item_variant="Top", lot_transfer="LT-CANCELLED")
		with patch(
			"essdee_yrp.finishing.old_lot_history.frappe.get_all",
			side_effect=[[given], [_row(name="FP-SOURCE", lot="LOT-SOURCE")], ["LT-CANCELLED"]],
		):
			self.assertEqual(get_old_lot_received_rows(self.doc), [])

	def test_destination_legacy_receipts_used_without_source_history(self):
		legacy = _row(item_variant="Bottom", loose_piece_taken=9)
		self.doc.finishing_old_lot_received_items = [legacy]
		self.assertEqual(get_old_lot_received_rows(self.doc), [legacy])


class TestOldLotStockCap(TestCase):
	def _make_plans(self, source_details, *, source_given=None):
		ipd = _doc(
			name="IPD-1",
			is_set_item=0,
			packing_attribute="Colour",
			primary_item_attribute="Size",
			set_item_attribute=None,
			major_attribute_value=None,
			stiching_out_stage="Stitching",
			packing_attribute_details=[_row(attribute_value="Black"), _row(attribute_value="Olive")],
		)
		dest = _doc(
			name="FP-DEST",
			item="Vest-7",
			lot="C0925-62",
			production_detail="IPD-1",
			fp_status="Dispatched",
			delivery_location="S-0171",
			lot_transfer_list="{}",
			finishing_plan_details=[
				_row(item_variant="Vest-7-Black-M", set_combination='{"major_colour":"Black"}'),
				_row(item_variant="Vest-7-Black-2XL", set_combination='{"major_colour":"Black"}'),
				_row(item_variant="Vest-7-Olive-M", set_combination='{"major_colour":"Olive"}'),
			],
		)
		source = _doc(
			name="FP-SRC",
			item="Vest-7",
			lot="C0925-58/1",
			production_detail="IPD-1",
			fp_status="OCR Completed",
			delivery_location="S-0171",
			finishing_plan_details=source_details,
			finishing_old_lot_given_items=list(source_given or []),
		)
		attrs = {
			"Vest-7-Black-M": {"Colour": "Black", "Size": "M"},
			"Vest-7-Black-2XL": {"Colour": "Black", "Size": "2XL"},
			"Vest-7-Olive-M": {"Colour": "Olive", "Size": "M"},
		}
		return ipd, dest, source, attrs

	def test_fetch_from_old_lot_omits_variant_with_zero_real_stock(self):
		ipd, dest, source, attrs = self._make_plans(
			[
				_row(item_variant="Vest-7-Black-M", return_qty=0, pack_return_qty=61),
				_row(item_variant="Vest-7-Olive-M", return_qty=0, pack_return_qty=27),
			]
		)
		docs = {"FP-DEST": dest, "FP-SRC": source}
		with (
			patch("essdee_yrp.finishing.old_lot.frappe.get_doc", side_effect=lambda _dt, name: docs[name]),
			patch("essdee_yrp.finishing.old_lot.frappe.get_cached_doc", return_value=ipd),
			patch("essdee_yrp.finishing.old_lot.frappe.get_all", return_value=["FP-SRC"]),
			patch("essdee_yrp.finishing.old_lot._warehouse_for_supplier", return_value="S-0171"),
			patch("essdee_yrp.finishing.old_lot.get_variant_attr_details", side_effect=attrs.__getitem__),
			patch("essdee_yrp.finishing.old_lot.frappe.db.get_single_value", return_value="Accepted"),
			patch("essdee_yrp.finishing.old_lot.frappe.db.get_value", return_value="Main Unit"),
			patch("essdee_yrp.finishing.old_lot.get_old_lot_accessories", return_value=[]),
			patch("essdee_yrp.finishing.views.get_ipd_primary_values", return_value=["M", "2XL"]),
			patch("yrp.stock.utils.get_stock_balance", return_value=0),
		):
			result = fetch_from_old_lot("FP-DEST")

		self.assertEqual(result["data"], [])

	def test_fetch_from_old_lot_caps_balances_at_real_stock(self):
		ipd, dest, source, attrs = self._make_plans(
			[
				_row(item_variant="Vest-7-Black-M", return_qty=0, pack_return_qty=61),
				_row(item_variant="Vest-7-Black-2XL", return_qty=0, pack_return_qty=174),
				_row(item_variant="Vest-7-Olive-M", return_qty=10, pack_return_qty=8),
			]
		)
		docs = {"FP-DEST": dest, "FP-SRC": source}
		stock_by_variant = {
			"Vest-7-Black-M": 0,
			"Vest-7-Black-2XL": 6,
			"Vest-7-Olive-M": 14,
		}
		with (
			patch("essdee_yrp.finishing.old_lot.frappe.get_doc", side_effect=lambda _dt, name: docs[name]),
			patch("essdee_yrp.finishing.old_lot.frappe.get_cached_doc", return_value=ipd),
			patch("essdee_yrp.finishing.old_lot.frappe.get_all", return_value=["FP-SRC"]),
			patch("essdee_yrp.finishing.old_lot._warehouse_for_supplier", return_value="S-0171"),
			patch("essdee_yrp.finishing.old_lot.get_variant_attr_details", side_effect=attrs.__getitem__),
			patch("essdee_yrp.finishing.old_lot.frappe.db.get_single_value", return_value="Accepted"),
			patch("essdee_yrp.finishing.old_lot.frappe.db.get_value", return_value="Main Unit"),
			patch("essdee_yrp.finishing.old_lot.get_old_lot_accessories", return_value=[]),
			patch("essdee_yrp.finishing.views.get_ipd_primary_values", return_value=["M", "2XL"]),
			patch(
				"yrp.stock.utils.get_stock_balance",
				side_effect=lambda item, warehouse, **kwargs: stock_by_variant[item],
			) as stock_balance,
		):
			result = fetch_from_old_lot("FP-DEST")

		self.assertEqual(len(result["data"]), 1)
		inward = result["data"][0]["old_lot_inward"]["data"]
		# Black-M has 0 stock -> 0 offered; Black-2XL capped from 174 to 6
		self.assertEqual(inward["Black"]["values"]["M"]["balance_loose_piece"], 0)
		self.assertEqual(inward["Black"]["values"]["M"]["balance_loose_piece_set"], 0)
		self.assertEqual(inward["Black"]["values"]["2XL"]["balance_loose_piece"], 0)
		self.assertEqual(inward["Black"]["values"]["2XL"]["balance_loose_piece_set"], 6)
		# Olive-M has loose=10 + loose_set=8 = 18 > stock=14 -> capped so sum == 14
		olive_m = inward["Olive"]["values"]["M"]
		self.assertEqual(olive_m["balance_loose_piece"], 10)
		self.assertEqual(olive_m["balance_loose_piece_set"], 4)
		self.assertLessEqual(
			olive_m["balance_loose_piece"] + olive_m["balance_loose_piece_set"],
			14,
		)
		for call in stock_balance.call_args_list:
			self.assertEqual(call.kwargs.get("lot"), "C0925-58/1")
			self.assertEqual(call.kwargs.get("received_type"), "Accepted")

	def test_create_lot_transfer_rejects_transfer_exceeding_real_stock(self):
		ipd, dest, source, _attrs = self._make_plans(
			[_row(item_variant="Vest-7-Black-M", return_qty=0, pack_return_qty=61)]
		)
		docs = {"FP-DEST": dest, "FP-SRC": source}
		payload = [
			{
				"source_fp": "FP-SRC",
				"lot": "C0925-58/1",
				"warehouse": "S-0171",
				"old_lot_inward": {
					"data": {
						"Black": {
							"set_combination": "Black",
							"values": {
								"M": {
									"transfer_loose_piece": 0,
									"transfer_loose_piece_set": 10,
								}
							},
						}
					}
				},
			}
		]
		with (
			patch("essdee_yrp.finishing.old_lot.frappe.get_doc", side_effect=lambda _dt, name: docs[name]),
			patch("essdee_yrp.finishing.old_lot.frappe.get_cached_doc", return_value=ipd),
			patch("essdee_yrp.finishing.old_lot.frappe.db.get_single_value", return_value="Accepted"),
			patch("essdee_yrp.finishing.old_lot.frappe.db.get_value", return_value="Piece"),
			patch("essdee_yrp.finishing.old_lot.frappe.db.sql"),
			patch("essdee_yrp.finishing.old_lot._warehouse_for_supplier", return_value="S-0171"),
			patch("essdee_yrp.finishing.old_lot.build_variant_attributes", return_value={}),
			patch("essdee_yrp.finishing.old_lot.get_or_create_variant", return_value="Vest-7-Black-M"),
			patch("essdee_yrp.finishing.old_lot.frappe.new_doc") as new_doc,
			patch("yrp.stock.utils.get_stock_balance", return_value=2),
		):
			with self.assertRaises(frappe.ValidationError) as ctx:
				create_lot_transfer(payload, "Vest-7", "IPD-1", "C0925-62", "FP-DEST")

		message = str(ctx.exception)
		self.assertIn("C0925-58/1", message)
		self.assertIn("Black", message)
		self.assertIn("M", message)
		self.assertIn("2", message)
		new_doc.assert_not_called()


def _row(**values):
	defaults = {
		"cutting_qty": 0,
		"inward_quantity": 0,
		"delivered_quantity": 0,
		"accepted_qty": 0,
		"dc_qty": 0,
		"lot_transferred": 0,
		"ironing_excess": 0,
		"reworked": 0,
		"return_qty": 0,
		"pack_return_qty": 0,
		"return_dc_qty": 0,
		"pack_dc_qty": 0,
		"transferred_qty": 0,
		"rejected_qty": 0,
		"set_combination": "{}",
		"received_type_json": "{}",
		"item_variant": None,
		"dispatched": 0,
		"quantity": 0,
		"reworked_quantity": 0,
		"loose_piece_given": 0,
		"loose_piece_set_given": 0,
		"loose_piece_taken": 0,
		"loose_piece_set_taken": 0,
		"received_type": None,
		"item": None,
		"qty": 0,
		"to_lot": None,
		"lot_transfer": None,
	}
	defaults.update(values)
	return frappe._dict(defaults)


def _doc(**values):
	defaults = {
		"production_detail": None,
		"lot": None,
		"work_order": None,
		"pieces_per_box": 0,
		"finishing_plan_details": [],
		"finishing_plan_grn_details": [],
		"finishing_plan_reworked_details": [],
		"finishing_old_lot_given_items": [],
		"finishing_old_lot_received_items": [],
		"name": None,
		"is_pack": 0,
		"from_finishing": 0,
		"return_grn_list": "{}",
		"pack_return_list": "{}",
	}
	defaults.update(values)
	doc = frappe._dict(defaults)
	doc.get = lambda key, default=None: doc[key] if key in doc else default
	doc.set = lambda key, value: doc.__setitem__(key, value)
	doc.append = lambda key, value: _append(doc, key, value)
	doc.save = lambda **_kwargs: doc
	doc.check_permission = lambda *_args, **_kwargs: None
	return doc


def _append(doc, key, value):
	row = _row(**value)
	doc.setdefault(key, []).append(row)
	return row

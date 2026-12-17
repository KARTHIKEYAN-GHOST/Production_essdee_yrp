from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from essdee_yrp.work_order_close import (
	_validate_internal_transfers_complete,
	close_work_order,
	get_work_order_output_allocations,
	post_close_valuation,
)


class TestWorkOrderClose(UnitTestCase):
	def setUp(self):
		# flt(..., precision) reads the rounding method; load it before tests mock frappe.db.sql.
		frappe.get_system_settings("rounding_method")
		precision = patch("essdee_yrp.work_order_close.get_stock_qty_precision", return_value=3)
		precision.start()
		self.addCleanup(precision.stop)

	def _manager_close_doc(self):
		row = frappe._dict(
			name="WOD-1",
			idx=1,
			item_variant="INPUT-VARIANT",
			uom="Piece",
			qty=5000,
			pending_quantity=-500,
			stock_update=5200,
			valuation_rate=0,
			rate=0,
		)
		doc = frappe._dict(
			name="WO-1",
			doctype="YRP Work Order",
			docstatus=1,
			open_status="Open",
			supplier="SUPPLIER-1",
			deliverables=[row],
			sd_close_reason=None,
		)
		doc.save = MagicMock()
		doc.check_permission = MagicMock()
		doc.add_comment = MagicMock()
		return doc, row

	def test_selected_reason_is_stored_only_in_essdee_fields(self):
		doc = frappe._dict(
			name="WO-1",
			docstatus=1,
			open_status="Open",
			sd_close_reason=None,
		)
		doc.save = MagicMock()
		doc.check_permission = MagicMock()
		with (
			patch.object(frappe.db, "sql"),
			patch.object(frappe, "get_doc", return_value=doc),
			patch("essdee_yrp.work_order_close._is_wo_close_manager", return_value=False),
			patch("essdee_yrp.work_order_close._apply_close_details") as apply_details,
			patch.object(frappe, "msgprint"),
		):
			result = close_work_order(
				"WO-1",
				sd_close_reason="Others",
				close_other_reason="Production stopped",
				close_remarks="Reviewed",
			)

		apply_details.assert_called_once_with(
			doc,
			"Close Request",
			None,
			"Production stopped",
			"Reviewed",
		)
		self.assertEqual(doc.sd_close_reason, "Others")
		doc.save.assert_called_once_with(ignore_permissions=True)
		self.assertEqual(result, {"status": "Close Request", "deducted_qty": 0.0})

	def test_base_desk_close_reason_argument_is_an_input_alias(self):
		doc = frappe._dict(
			name="WO-1",
			docstatus=1,
			open_status="Open",
			sd_close_reason=None,
		)
		doc.save = MagicMock()
		doc.check_permission = MagicMock()
		with (
			patch.object(frappe.db, "sql"),
			patch.object(frappe, "get_doc", return_value=doc),
			patch("essdee_yrp.work_order_close._is_wo_close_manager", return_value=False),
			patch("essdee_yrp.work_order_close._apply_close_details"),
			patch.object(frappe, "msgprint"),
		):
			close_work_order("WO-1", close_reason="Sewing Shortage")

		self.assertEqual(doc.sd_close_reason, "Sewing Shortage")

	def _request_doc(self, is_internal_unit=0):
		doc = frappe._dict(
			name="WO-1", docstatus=1, open_status="Open", sd_close_reason=None,
			is_internal_unit=is_internal_unit, supplier="SUPPLIER-1",
		)
		doc.save = MagicMock()
		doc.check_permission = MagicMock()
		return doc

	def test_bulk_close_closes_every_order_directly_without_approver_role(self):
		for internal in (0, 1):
			with self.subTest(internal=internal):
				doc = self._request_doc(is_internal_unit=internal)
				frappe.flags.work_order_bulk_close = True
				self.addCleanup(setattr, frappe.flags, "work_order_bulk_close", None)
				with (
					patch.object(frappe.db, "sql"),
					patch.object(frappe, "get_doc", return_value=doc),
					patch("essdee_yrp.work_order_close._is_wo_close_manager", return_value=False) as manager,
					patch(
						"essdee_yrp.work_order_close._validate_wo_close",
						side_effect=frappe.ValidationError("No GRN"),
					),
				):
					with self.assertRaisesRegex(frappe.ValidationError, "No GRN"):
						close_work_order("WO-1", sd_close_reason="NA")
				manager.assert_not_called()
				doc.save.assert_not_called()

	def test_single_close_without_approver_role_creates_a_close_request(self):
		for internal in (0, 1):
			with self.subTest(internal=internal):
				doc = self._request_doc(is_internal_unit=internal)
				frappe.flags.work_order_bulk_close = None
				with (
					patch.object(frappe.db, "sql"),
					patch.object(frappe, "get_doc", return_value=doc),
					patch("essdee_yrp.work_order_close._is_wo_close_manager", return_value=False),
					patch.object(frappe, "msgprint") as message,
				):
					result = close_work_order("WO-1", sd_close_reason="NA")
				self.assertEqual(result["status"], "Close Request")
				self.assertTrue(message.called)

	def test_close_requires_internal_transfers_to_be_complete(self):
		for doctype, label in (("YRP Delivery Challan", "Delivery Challan DC-1"), ("YRP Goods Received Note", "GRN DC-1")):
			with self.subTest(doctype=doctype):
				def get_all(name, filters=None, **kwargs):
					return ["DC-1"] if name == doctype and filters.get("transfer_complete") == 0 else []

				with patch.object(frappe, "get_all", side_effect=get_all):
					with self.assertRaisesRegex(frappe.ValidationError, label):
						_validate_internal_transfers_complete("WO-1")

	def test_invalid_fixed_reason_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			close_work_order("WO-1", sd_close_reason="Arbitrary free text")

	def test_close_requires_authoritative_work_order_write_permission(self):
		doc = frappe._dict(name="WO-1", docstatus=1, open_status="Open")
		doc.check_permission = MagicMock(side_effect=frappe.PermissionError("Not permitted"))
		with (
			patch.object(frappe.db, "sql"),
			patch.object(frappe, "get_doc", return_value=doc),
			patch("essdee_yrp.work_order_close._is_wo_close_manager") as manager,
		):
			with self.assertRaises(frappe.PermissionError):
				close_work_order("WO-1", sd_close_reason="NA")

		manager.assert_not_called()

	@patch("essdee_yrp.work_order_close.has_close_valuation", return_value=False)
	def test_manager_close_reduces_unreturned_excess_at_actual_fifo_value(self, _has_close_valuation):
		doc, row = self._manager_close_doc()
		ledger_result = {
			"entries": {
				"wo-close:WOD-1": {
					"sle": "SLE-EXCESS-IN",
					"rate": 13,
					"value": 3900,
				}
			}
		}

		def record_usage(_doc, plan):
			plan["audit_row"] = frappe._dict(name="WO-EXCESS-1")

		with (
			patch.object(frappe.db, "sql") as sql,
			patch.object(frappe, "get_doc", return_value=doc),
			patch("essdee_yrp.work_order_close._is_wo_close_manager", return_value=True),
			patch("essdee_yrp.work_order_close._validate_wo_close"),
			patch("essdee_yrp.work_order_close._validate_internal_transfers_complete"),
			patch("essdee_yrp.work_order_close._apply_close_details"),
			patch(
				"essdee_yrp.work_order_close._stock_dimension_values",
				return_value={"lot": "LOT-1", "received_type": "Accepted"},
			),
			patch(
				"essdee_yrp.work_order_close.get_work_order_output_allocations",
				return_value=[_output("SLE-OUTPUT-1", "OUTPUT-VARIANT", 400, 20)],
			),
			patch(
				"essdee_yrp.work_order_close._record_excess_usage",
				side_effect=record_usage,
			),
			patch(
				"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan._get_warehouse_for_supplier",
				return_value="WH-1",
			),
			patch(
				"yrp.stock.utils.get_conversion_factor",
				return_value={"conversion_factor": 1, "stock_uom": "Piece"},
			),
			patch("yrp.stock.utils.get_stock_balance", return_value=(300, 12)),
			patch(
				"yrp.stock.stock_ledger.make_sl_entries",
				return_value=ledger_result,
			) as make_entries,
			patch("essdee_yrp.secondary_uom.ledger.post_voucher_secondary_entries"),
			patch("yrp.stock.stock_ledger.enqueue_voucher_repost") as enqueue_repost,
			patch("yrp.stock.utils.close_voucher_reservations") as close_reservations,
			patch(
				"yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment.register_production_links"
			) as register_links,
			patch(
				"yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment.create_adjustment"
			) as create_adjustment,
			patch("essdee_yrp.work_order_close.nowdate", return_value="2026-08-26"),
			patch("essdee_yrp.work_order_close.nowtime", return_value="17:30:00"),
		):
			result = close_work_order("WO-1", sd_close_reason="Sewing Shortage")

		self.assertIn("FOR UPDATE", sql.call_args.args[0])
		posted = make_entries.call_args.args[0]
		self.assertEqual(len(posted), 1)
		self.assertEqual(posted[0]["qty"], -300)
		self.assertEqual(posted[0]["outgoing_rate"], 12)
		self.assertTrue(make_entries.call_args.kwargs["return_details"])
		self.assertTrue(make_entries.call_args.kwargs["force_inline"])
		self.assertEqual(row.stock_update, 5500)
		self.assertEqual(result, {"status": "Close", "deducted_qty": 300.0})
		doc.save.assert_called_once_with(ignore_permissions=True)
		close_reservations.assert_called_once_with("YRP Work Order", "WO-1")
		enqueue_repost.assert_called_once()
		self.assertEqual(
			register_links.call_args.args[2][0]["consumption_sle"],
			"SLE-EXCESS-IN",
		)
		allocation = create_adjustment.call_args.kwargs["allocations"][0]
		self.assertEqual(allocation["target_sle"], "SLE-OUTPUT-1")
		self.assertEqual(allocation["difference"], 3900)
		self.assertEqual(allocation["new_rate"], 29.75)

	def test_manager_close_caps_write_off_at_the_supplier_balance(self):
		doc, row = self._manager_close_doc()
		ledger_result = {"entries": {"wo-close:WOD-1": {"sle": "SLE-1", "rate": 12, "value": 12}}}
		with ExitStack() as stack:
			for context in _close_patches(doc, balance=(1, 12)):
				stack.enter_context(context)
			stack.enter_context(
				patch("yrp.stock.utils.get_conversion_factor", return_value={"conversion_factor": 1})
			)
			make_entries = stack.enter_context(
				patch("yrp.stock.stock_ledger.make_sl_entries", return_value=ledger_result)
			)
			result = close_work_order("WO-1", sd_close_reason="Sewing Shortage")

		self.assertEqual(make_entries.call_args.args[0][0]["qty"], -1)
		self.assertEqual(row.stock_update, 5201)
		self.assertEqual(result, {"status": "Close", "deducted_qty": 1.0})

	def test_output_allocations_read_every_regular_grn_output_receipt(self):
		with patch.object(frappe.db, "sql", return_value=[]) as sql:
			get_work_order_output_allocations(frappe._dict(name="WO-1"))

		query = sql.call_args.args[0]
		for condition in (
			"sle.qty AS allocation_weight",
			"sle.is_cancelled = 0",
			"sle.qty > 0",
			"g.docstatus = 1",
			"g.is_return = 0",
			"g.is_rework = 0",
			"item.parentfield = 'items'",
		):
			self.assertIn(condition, query)
		self.assertNotIn("grn_deliverables", query)
		self.assertEqual(sql.call_args.args[1], ("WO-1",))

	def test_close_valuation_spreads_total_leftover_over_all_outputs_by_qty(self):
		plans = [
			{
				"ledger_detail": {"sle": f"SLE-WRITE-OFF-{index}", "value": value},
				"stock_quantity": quantity,
				"audit_row": frappe._dict(name=f"AUDIT-{index}"),
				"dimensions": {"lot": "LOT-1"},
			}
			for index, value, quantity in ((1, 3000, 6), (2, 2510, 2))
		]
		outputs = [_output("SLE-A", "PANEL-M", 8, 10), _output("SLE-B", "PANEL-L", 16, 10)]
		svc = "yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment"
		with (
			patch(f"{svc}.register_production_links") as register_links,
			patch(f"{svc}.create_adjustment") as create_adjustment,
		):
			post_close_valuation(
				frappe._dict(doctype="YRP Work Order", name="WO-1"), plans, outputs, "2026-12-08"
			)

		allocations = create_adjustment.call_args.kwargs["allocations"]
		by_target = {}
		for allocation in allocations:
			by_target[allocation["target_sle"]] = by_target.get(allocation["target_sle"], 0) + allocation["difference"]
		self.assertAlmostEqual(by_target["SLE-A"], 5510 / 3)
		self.assertAlmostEqual(by_target["SLE-B"], 5510 * 2 / 3)
		self.assertAlmostEqual(allocations[0]["new_rate"], 10 + 1000 / 8)
		self.assertEqual(len(register_links.call_args.args[2]), 4)
		self.assertEqual(create_adjustment.call_args.kwargs["idempotency_key"], "YRP Work Order:WO-1:close:SLE-WRITE-OFF-1")

	def test_close_writes_off_leftover_of_work_order_without_output_receipts(self):
		doc, row = self._manager_close_doc()
		ledger_result = {"entries": {"wo-close:WOD-1": {"sle": "SLE-WRITE-OFF", "rate": 12, "value": 2400}}}

		def record_usage(_doc, plan):
			plan["audit_row"] = frappe._dict(name="WO-EXCESS-1")

		with ExitStack() as stack:
			for target, kwargs in (
				("essdee_yrp.work_order_close._is_wo_close_manager", {"return_value": True}),
				("essdee_yrp.work_order_close._validate_wo_close", {}),
				("essdee_yrp.work_order_close._validate_internal_transfers_complete", {}),
				("essdee_yrp.work_order_close._apply_close_details", {}),
				("essdee_yrp.work_order_close.get_work_order_output_allocations", {"return_value": []}),
				("essdee_yrp.work_order_close.has_close_valuation", {"return_value": False}),
				(
					"essdee_yrp.work_order_close._stock_dimension_values",
					{"return_value": {"lot": "LOT-1", "received_type": "Accepted"}},
				),
				("essdee_yrp.work_order_close._record_excess_usage", {"side_effect": record_usage}),
				(
					"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan._get_warehouse_for_supplier",
					{"return_value": "WH-1"},
				),
				(
					"yrp.stock.utils.get_conversion_factor",
					{"return_value": {"conversion_factor": 1, "stock_uom": "Piece"}},
				),
				("yrp.stock.utils.get_stock_balance", {"return_value": (200, 12)}),
				("yrp.stock.stock_ledger.enqueue_voucher_repost", {}),
				("yrp.stock.utils.close_voucher_reservations", {}),
				("essdee_yrp.work_order_close.nowdate", {"return_value": "2026-08-26"}),
				("essdee_yrp.work_order_close.nowtime", {"return_value": "17:30:00"}),
			):
				stack.enter_context(patch(target, **kwargs))
			stack.enter_context(patch.object(frappe.db, "sql"))
			stack.enter_context(patch.object(frappe, "get_doc", return_value=doc))
			make_entries = stack.enter_context(
				patch("yrp.stock.stock_ledger.make_sl_entries", return_value=ledger_result)
			)
			svc = "yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment"
			register_links = stack.enter_context(patch(f"{svc}.register_production_links"))
			create_adjustment = stack.enter_context(patch(f"{svc}.create_adjustment"))
			result = close_work_order("WO-1", sd_close_reason="Sewing Shortage")

		self.assertEqual(make_entries.call_args.args[0][0]["qty"], -200)
		self.assertEqual(row.stock_update, 5400)
		self.assertEqual(result, {"status": "Close", "deducted_qty": 200.0})
		self.assertEqual(register_links.call_args.args[2], [])
		self.assertEqual(create_adjustment.call_args.kwargs["allocations"], [])
		comment = doc.add_comment.call_args.args
		self.assertEqual(comment[0], "Comment")
		self.assertIn("without cost allocation (no output received on this Work Order)", comment[1])
		self.assertIn("INPUT-VARIANT", comment[1])

	def test_close_carries_unconsumed_accessory_value_into_every_received_output(self):
		doc, row = self._manager_close_doc()
		ledger_result = {"entries": {"wo-close:WOD-1": {"sle": "SLE-UNSEWN", "rate": 13, "value": 3900}}}

		def record_usage(_doc, plan):
			plan["audit_row"] = frappe._dict(name="WO-EXCESS-1")

		with ExitStack() as stack:
			for target, kwargs in (
				("essdee_yrp.work_order_close._is_wo_close_manager", {"return_value": True}),
				("essdee_yrp.work_order_close._validate_wo_close", {}),
				("essdee_yrp.work_order_close._validate_internal_transfers_complete", {}),
				("essdee_yrp.work_order_close._apply_close_details", {}),
				("essdee_yrp.work_order_close.has_close_valuation", {"return_value": False}),
				(
					"essdee_yrp.work_order_close._stock_dimension_values",
					{"return_value": {"lot": "LOT-1", "received_type": "Accepted"}},
				),
				("essdee_yrp.work_order_close._record_excess_usage", {"side_effect": record_usage}),
				(
					"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan._get_warehouse_for_supplier",
					{"return_value": "WH-1"},
				),
				(
					"yrp.stock.utils.get_conversion_factor",
					{"return_value": {"conversion_factor": 1, "stock_uom": "Piece"}},
				),
				("yrp.stock.utils.get_stock_balance", {"return_value": (300, 12)}),
				("yrp.stock.stock_ledger.enqueue_voucher_repost", {}),
				("yrp.stock.utils.close_voucher_reservations", {}),
				("essdee_yrp.work_order_close.nowdate", {"return_value": "2026-08-26"}),
				("essdee_yrp.work_order_close.nowtime", {"return_value": "17:30:00"}),
			):
				stack.enter_context(patch(target, **kwargs))
			stack.enter_context(patch.object(frappe.db, "sql", side_effect=_unconsumed_accessory_sql))
			stack.enter_context(patch.object(frappe, "get_doc", return_value=doc))
			make_entries = stack.enter_context(
				patch("yrp.stock.stock_ledger.make_sl_entries", return_value=ledger_result)
			)
			svc = "yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment"
			register_links = stack.enter_context(patch(f"{svc}.register_production_links"))
			create_adjustment = stack.enter_context(patch(f"{svc}.create_adjustment"))
			result = close_work_order("WO-1", sd_close_reason="Sewing Shortage")

		self.assertEqual(make_entries.call_args.args[0][0]["qty"], -300)
		self.assertEqual(row.stock_update, 5500)
		self.assertEqual(result, {"status": "Close", "deducted_qty": 300.0})
		links = register_links.call_args.args[2]
		self.assertEqual([link["output_receipt_sle"] for link in links], ["SLE-M", "SLE-L"])
		self.assertEqual([link["consumption_sle"] for link in links], ["SLE-UNSEWN"] * 2)
		allocations = create_adjustment.call_args.kwargs["allocations"]
		self.assertEqual([round(row["difference"], 2) for row in allocations], [1733.33, 2166.67])
		self.assertAlmostEqual(sum(row["difference"] for row in allocations), 3900)
		self.assertEqual([round(row["quantity"], 2) for row in allocations], [133.33, 166.67])

	def test_close_leaves_pieces_the_packing_unit_holds_as_another_stage(self):
		doc, row = self._manager_close_doc()
		with (
			patch.object(frappe.db, "sql"),
			patch.object(frappe, "get_doc", return_value=doc),
			patch("essdee_yrp.work_order_close._is_wo_close_manager", return_value=True),
			patch("essdee_yrp.work_order_close._validate_wo_close"),
			patch("essdee_yrp.work_order_close._validate_internal_transfers_complete"),
			patch("essdee_yrp.work_order_close._apply_close_details"),
			patch(
				"essdee_yrp.work_order_close.get_job_worker_stock_variant",
				return_value="INPUT-VARIANT-LOOSE-PIECE",
			),
			patch(
				"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan._get_warehouse_for_supplier",
				return_value="WH-1",
			),
			patch("yrp.stock.utils.get_stock_balance") as get_balance,
			patch("yrp.stock.stock_ledger.make_sl_entries", return_value={"entries": {}}) as make_entries,
			patch("essdee_yrp.work_order_close.nowdate", return_value="2026-08-26"),
			patch("essdee_yrp.work_order_close.nowtime", return_value="17:30:00"),
			patch("yrp.stock.stock_ledger.enqueue_voucher_repost"),
			patch("yrp.stock.utils.close_voucher_reservations"),
			patch(
				"yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment.register_production_links"
			),
			patch(
				"yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment.create_adjustment"
			),
		):
			result = close_work_order("WO-1", sd_close_reason="Sewing Shortage")

		get_balance.assert_not_called()
		self.assertEqual(make_entries.call_args.args[0], [])
		self.assertEqual(row.stock_update, 5200)
		self.assertEqual(result, {"status": "Close", "deducted_qty": 0})

	def test_close_skips_float_residual_and_keeps_real_leftover(self):
		doc, residual = self._manager_close_doc()
		residual.update(qty=1.33, pending_quantity=0.13, stock_update=1.2)
		leftover = frappe._dict(residual, name="WOD-2", idx=2, qty=1.0, pending_quantity=0, stock_update=0.9)
		doc.deliverables = [residual, leftover]
		with (
			patch.object(frappe.db, "sql"),
			patch.object(frappe, "get_doc", return_value=doc),
			patch("essdee_yrp.work_order_close._is_wo_close_manager", return_value=True),
			patch("essdee_yrp.work_order_close._validate_wo_close"),
			patch("essdee_yrp.work_order_close._validate_internal_transfers_complete"),
			patch("essdee_yrp.work_order_close._apply_close_details"),
			patch("essdee_yrp.work_order_close.get_work_order_output_allocations", return_value=[]),
			patch("essdee_yrp.work_order_close._stock_dimension_values", return_value={}),
			patch(
				"essdee_yrp.work_order_close.get_job_worker_stock_variant",
				side_effect=lambda _doc, item: item,
			),
			patch("essdee_yrp.work_order_close._record_excess_usage"),
			patch("essdee_yrp.work_order_close.has_close_valuation", return_value=True),
			patch(
				"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan._get_warehouse_for_supplier",
				return_value="WH-1",
			),
			patch("yrp.stock.utils.get_stock_balance", return_value=(10, 5)),
			patch("yrp.stock.utils.get_conversion_factor", return_value={"conversion_factor": 1}),
			patch(
				"yrp.stock.stock_ledger.make_sl_entries",
				return_value={"entries": {"wo-close:WOD-2": {"sle": "SLE-2", "value": 0.5}}},
			) as make_entries,
			patch("yrp.stock.stock_ledger.enqueue_voucher_repost"),
			patch("yrp.stock.utils.close_voucher_reservations"),
		):
			close_work_order("WO-1", sd_close_reason="Cutting Shortage")

		entries = make_entries.call_args.args[0]
		self.assertEqual([entry["voucher_detail_no"] for entry in entries], ["WOD-2"])
		self.assertEqual(entries[0]["qty"], -0.1)
		self.assertEqual(residual.stock_update, 1.2)

	def test_repeated_close_with_no_excess_is_a_read_only_success(self):
		doc = frappe._dict(
			name="WO-CLOSED",
			docstatus=1,
			open_status="Close",
			deliverables=[],
		)
		doc.check_permission = MagicMock()

		def sql(query, *args, **kwargs):
			return [[0]] if "COALESCE(SUM(qty)" in query else []

		with (
			patch.object(frappe.db, "sql", side_effect=sql),
			patch.object(frappe, "get_doc", return_value=doc),
			patch("yrp.stock.stock_ledger.make_sl_entries") as make_entries,
		):
			result = close_work_order("WO-CLOSED", sd_close_reason="NA")

		self.assertEqual(result, {"status": "Close", "deducted_qty": 0.0})
		make_entries.assert_not_called()

	def test_manager_close_propagates_stock_period_rejection_before_save(self):
		doc, _row = self._manager_close_doc()
		with (
			patch.object(frappe.db, "sql"),
			patch.object(frappe, "get_doc", return_value=doc),
			patch("essdee_yrp.work_order_close._is_wo_close_manager", return_value=True),
			patch("essdee_yrp.work_order_close._validate_wo_close"),
			patch("essdee_yrp.work_order_close._validate_internal_transfers_complete"),
			patch(
				"essdee_yrp.work_order_close._stock_dimension_values",
				return_value={"lot": "LOT-1", "received_type": "Accepted"},
			),
			patch(
				"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan._get_warehouse_for_supplier",
				return_value="WH-1",
			),
			patch(
				"yrp.stock.utils.get_conversion_factor",
				return_value={"conversion_factor": 1, "stock_uom": "Piece"},
			),
			patch("yrp.stock.utils.get_stock_balance", return_value=(300, 12)),
			patch(
				"yrp.stock.stock_ledger.make_sl_entries",
				side_effect=frappe.ValidationError("Stock valuation period is closed"),
			),
			patch("essdee_yrp.work_order_close.nowdate", return_value="2026-08-26"),
			patch("essdee_yrp.work_order_close.nowtime", return_value="17:30:00"),
		):
			with self.assertRaisesRegex(frappe.ValidationError, "period is closed"):
				close_work_order("WO-1", sd_close_reason="Sewing Shortage")

		doc.save.assert_not_called()


def _output(sle, item, qty, rate):
	return frappe._dict(output_receipt_sle=sle, output_voucher="GRN-1", output_item=item, allocation_weight=qty, rate=rate)


def _unconsumed_accessory_sql(query, *args, **kwargs):
	if "sle.qty AS allocation_weight" in query:
		return [_output(f"SLE-{size}", f"GARMENT-{size}", qty, 50) for size, qty in (("M", 4), ("L", 5))]
	return []


def _record_excess_usage(_doc, plan):
	plan["audit_row"] = frappe._dict(name=f"AUDIT-{plan['deliverable'].name}")
	return plan["audit_row"]


def _work_order(rows):
	doc = frappe._dict(
		name="WO-TEST",
		doctype="YRP Work Order",
		docstatus=1,
		open_status="Open",
		supplier="SUPPLIER-1",
		deliverables=rows,
	)
	doc.save = MagicMock()
	doc.check_permission = MagicMock()
	return doc


def _close_patches(doc, *, balance=(20, 20), has_close_valuation=False):
	return (
		patch.object(frappe.db, "sql"),
		patch("essdee_yrp.work_order_close.has_close_valuation", return_value=has_close_valuation),
		patch("essdee_yrp.work_order_close.frappe.get_doc", return_value=doc),
		patch("essdee_yrp.work_order_close._is_wo_close_manager", return_value=True),
		patch("essdee_yrp.work_order_close._validate_wo_close"),
		patch("essdee_yrp.work_order_close._validate_internal_transfers_complete"),
		patch("essdee_yrp.work_order_close._apply_close_details"),
		patch(
			"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan._get_warehouse_for_supplier",
			return_value="SUPPLIER-WH",
		),
		patch(
			"essdee_yrp.work_order_close._stock_dimension_values",
			return_value={"received_type": "Accepted"},
		),
		patch("yrp.stock.utils.get_stock_balance", return_value=balance),
		patch("yrp.stock.stock_ledger.enqueue_voucher_repost"),
		patch("yrp.stock.utils.close_voucher_reservations"),
		patch(
			"essdee_yrp.work_order_close.get_work_order_output_allocations",
			return_value=[_output("SLE-OUTPUT", "OUTPUT-ITEM", 10, 30)],
		),
		patch(
			"essdee_yrp.work_order_close._record_excess_usage",
			side_effect=_record_excess_usage,
		),
		patch(
			"yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment.register_production_links"
		),
		patch(
			"yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment.create_adjustment"
		),
		patch("essdee_yrp.work_order_close.nowdate", return_value="2026-08-11"),
		patch("essdee_yrp.work_order_close.nowtime", return_value="10:00:00"),
	)


class TestEssdeeWorkOrderClose(UnitTestCase):
	def setUp(self):
		# flt(..., precision) reads the rounding method; load it before tests mock frappe.db.sql.
		frappe.get_system_settings("rounding_method")
		precision = patch("essdee_yrp.work_order_close.get_stock_qty_precision", return_value=3)
		precision.start()
		self.addCleanup(precision.stop)

	def test_close_caps_duplicate_rows_at_their_shared_balance(self):
		rows = [
			frappe._dict(
				name="DEL-1",
				idx=1,
				item_variant="YARN-BLUE",
				qty=8,
				pending_quantity=0,
				stock_update=0,
				uom="Kg",
				valuation_rate=20,
				rate=0,
			),
			frappe._dict(
				name="DEL-2",
				idx=2,
				item_variant="YARN-BLUE",
				qty=8,
				pending_quantity=0,
				stock_update=0,
				uom="Kg",
				valuation_rate=20,
				rate=0,
			),
		]
		doc = _work_order(rows)
		with ExitStack() as stack:
			for context in _close_patches(doc, balance=(10, 20)):
				stack.enter_context(context)
			stack.enter_context(patch(
				"yrp.stock.utils.get_conversion_factor",
				return_value={"conversion_factor": 1, "stock_uom": "Kg"},
			))
			make_sl_entries = stack.enter_context(patch("yrp.stock.stock_ledger.make_sl_entries"))
			make_sl_entries.return_value = {
				"entries": {
					f"wo-close:{name}": {"sle": f"SLE-{name}", "value": 20 * qty, "rate": 20}
					for name, qty in (("DEL-1", 8), ("DEL-2", 2))
				}
			}
			result = close_work_order("WO-TEST", sd_close_reason="NA")

		self.assertEqual([entry["qty"] for entry in make_sl_entries.call_args.args[0]], [-8, -2])
		self.assertEqual(rows[0].stock_update, 8)
		self.assertEqual(rows[1].stock_update, 2)
		self.assertEqual(result, {"status": "Close", "deducted_qty": 10.0})

	def test_close_uses_stock_uom_and_actual_fifo_value_for_adjustment(self):
		row = frappe._dict(
			name="DEL-1",
			idx=1,
			item_variant="YARN-CONE",
			qty=8,
			pending_quantity=0,
			stock_update=0,
			uom="Cone",
			valuation_rate=18,
			rate=0,
		)
		doc = _work_order([row])
		with ExitStack() as stack:
			for context in _close_patches(doc):
				stack.enter_context(context)
			stack.enter_context(patch(
				"yrp.stock.utils.get_conversion_factor",
				return_value={"conversion_factor": 2, "stock_uom": "Kg"},
			))
			make_sl_entries = stack.enter_context(
				patch("yrp.stock.stock_ledger.make_sl_entries")
			)
			create_adjustment = stack.enter_context(patch(
				"yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment.create_adjustment"
			))
			make_sl_entries.return_value = {
				"entries": {
					"wo-close:DEL-1": {
						"sle": "SLE-EXCESS-1",
						"qty": 16,
						"value": 352,
						"rate": 22,
					}
				}
			}
			result = close_work_order("WO-TEST", sd_close_reason="NA")

		entry = make_sl_entries.call_args.args[0][0]
		self.assertEqual(entry["qty"], -16)
		self.assertEqual(entry["uom"], "Kg")
		self.assertTrue(make_sl_entries.call_args.kwargs["return_details"])
		self.assertTrue(make_sl_entries.call_args.kwargs["force_inline"])
		self.assertEqual(row.stock_update, 8)
		self.assertEqual(result, {"status": "Close", "deducted_qty": 16.0})
		allocation = create_adjustment.call_args.kwargs["allocations"][0]
		self.assertEqual(allocation["source_sle"], "SLE-EXCESS-1")
		self.assertEqual(allocation["difference"], 352)
		# A close after a reopen must not reuse the reversed adjustment's key.
		self.assertEqual(
			create_adjustment.call_args.kwargs["idempotency_key"], "YRP Work Order:WO-TEST:close:SLE-EXCESS-1"
		)

	def test_close_after_reopen_posts_stock_but_keeps_the_first_close_valuation(self):
		row = frappe._dict(
			name="DEL-1",
			idx=1,
			item_variant="YARN-CONE",
			qty=8,
			pending_quantity=0,
			stock_update=0,
			uom="Cone",
			valuation_rate=18,
			rate=0,
		)
		doc = _work_order([row])
		svc = "yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment"
		with ExitStack() as stack:
			for context in _close_patches(doc, has_close_valuation=True):
				stack.enter_context(context)
			stack.enter_context(patch(
				"yrp.stock.utils.get_conversion_factor",
				return_value={"conversion_factor": 1, "stock_uom": "Cone"},
			))
			make_sl_entries = stack.enter_context(patch("yrp.stock.stock_ledger.make_sl_entries"))
			register_links = stack.enter_context(patch(f"{svc}.register_production_links"))
			create_adjustment = stack.enter_context(patch(f"{svc}.create_adjustment"))
			make_sl_entries.return_value = {
				"entries": {"wo-close:DEL-1": {"sle": "SLE-RECLOSE", "qty": 8, "value": 144, "rate": 18}}
			}
			result = close_work_order("WO-TEST", sd_close_reason="NA")

		self.assertEqual(make_sl_entries.call_args.args[0][0]["qty"], -8)
		self.assertEqual(row.stock_update, 8)
		self.assertEqual(result, {"status": "Close", "deducted_qty": 8.0})
		register_links.assert_not_called()
		create_adjustment.assert_not_called()

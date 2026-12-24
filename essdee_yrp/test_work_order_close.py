from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase
from frappe.utils import flt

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
			patch.object(frappe.db, "sql", return_value=[]) as sql,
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

		self.assertTrue(any("FOR UPDATE" in call.args[0] for call in sql.call_args_list))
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
			stack.enter_context(patch.object(frappe.db, "sql", return_value=[]))
			stack.enter_context(patch.object(frappe, "get_doc", return_value=doc))
			make_entries = stack.enter_context(
				patch("yrp.stock.stock_ledger.make_sl_entries", return_value=ledger_result)
			)
			stack.enter_context(patch("essdee_yrp.secondary_uom.ledger.post_voucher_secondary_entries"))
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
			stack.enter_context(patch("essdee_yrp.secondary_uom.ledger.post_voucher_secondary_entries"))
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
			patch.object(frappe.db, "sql", return_value=[]),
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
			patch("essdee_yrp.secondary_uom.ledger.post_voucher_secondary_entries"),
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
			patch.object(frappe.db, "sql", return_value=[]),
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
			patch("essdee_yrp.secondary_uom.ledger.post_voucher_secondary_entries"),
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
			patch.object(frappe.db, "sql", return_value=[]),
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
		patch.object(frappe.db, "sql", return_value=[]),
		patch("essdee_yrp.secondary_uom.ledger.post_voucher_secondary_entries"),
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


class TestWorkOrderCloseStockEntries(frappe.tests.IntegrationTestCase):
	"""Integration tests for Stock Entries against a Work Order on close/reopen/re-close."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		real_get_single_value = frappe.db.get_single_value

		def get_single_value(doctype, fieldname, *args, **kwargs):
			if doctype == "YRP Settings" and fieldname == "work_order_closing_approver_role":
				return "System Manager"
			if doctype == "YRP Settings" and fieldname == "apply_stock_adjustment":
				return 1
			return real_get_single_value(doctype, fieldname, *args, **kwargs)

		patcher = patch.object(frappe.db, "get_single_value", side_effect=get_single_value)
		patcher.start()
		cls.addClassCleanup(patcher.stop)
		bundle_patcher = patch("essdee_yrp.cutting.movement.validate_movement_required")
		bundle_patcher.start()
		cls.addClassCleanup(bundle_patcher.stop)

	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)

	def _setup_wo_with_grns(self, grn_qtys=(4, 6), deliverable_qty=10, pending_qty=10):
		from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _get_warehouse_for_supplier
		from yrp.yrp.doctype.yrp_purchase_invoice.test_yrp_purchase_invoice import (
			_work_order_for_invoice,
			_work_order_grn,
		)
		from yrp.yrp.doctype.yrp_work_order.yrp_work_order import _stock_dimension_values

		wo = _work_order_for_invoice(qty=sum(grn_qtys) or 5)
		warehouses = frappe.get_all("Warehouse", filters={"supplier": wo.supplier, "disabled": 0}, pluck="name")
		for extra in warehouses[1:]:
			frappe.db.set_value("Warehouse", extra, "disabled", 1)
		supplier_wh = _get_warehouse_for_supplier(wo.supplier)
		row = wo.deliverables[0]
		frappe.db.set_value(
			"YRP Work Order Deliverables",
			row.name,
			{"qty": deliverable_qty, "pending_quantity": 0, "stock_update": 0},
		)
		grns = [_work_order_grn(wo, qty=qty) for qty in grn_qtys]
		frappe.db.set_value(
			"YRP Work Order Deliverables",
			row.name,
			{"pending_quantity": pending_qty, "stock_update": 0},
		)
		wo.reload()
		dims = _stock_dimension_values(wo, wo.deliverables[0])
		return wo, supplier_wh, grns, dims

	def _warehouse(self, label):
		from yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.test_yrp_stock_valuation_adjustment import (
			_warehouse,
		)

		return _warehouse(label)

	def _item_and_uom(self, suffix):
		item = f"_Test WO SE Item {suffix} {frappe.generate_hash(length=6)}"
		if not frappe.db.exists("Item", item):
			uom = "Nos" if frappe.db.exists("UOM", "Nos") else (frappe.db.get_value("UOM", {"enabled": 1}, "name") or "Nos")
			hsn = frappe.db.get_value("GST HSN Code", {}, "name") or "610910"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": item,
					"item_name": item,
					"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups",
					"stock_uom": uom,
					"is_stock_item": 1,
					"gst_hsn_code": hsn,
				}
			).insert(ignore_permissions=True)
		return item, frappe.db.get_value("Item", item, "stock_uom")

	def _submit_se(self, purpose, items, *, from_warehouse=None, to_warehouse=None, against=None, against_id=None, skip_transit=0, outgoing_stock_entry=None, posting_time=None):
		se = frappe.new_doc("YRP Stock Entry")
		se.update(
			{
				"purpose": purpose,
				"from_warehouse": from_warehouse,
				"to_warehouse": to_warehouse,
				"against": against,
				"against_id": against_id,
				"skip_transit": skip_transit,
				"outgoing_stock_entry": outgoing_stock_entry,
			}
		)
		if posting_time:
			se.edit_posting_date_and_time = 1
			se.posting_time = posting_time
		for row in items:
			se.append("items", row)
		se.insert(ignore_permissions=True)
		se.submit()
		return se

	def _run_close_svas(self, work_order):
		from yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment import (
			process_adjustment,
		)

		svas = frappe.get_all(
			"YRP Stock Valuation Adjustment",
			filters={
				"source_doctype": "YRP Work Order",
				"source_name": work_order,
				"adjustment_type": "Work Order Excess Usage",
				"docstatus": 1,
				"status": ["not in", ["Completed", "Reversed"]],
			},
			pluck="name",
			order_by="creation asc",
		)
		with patch.object(frappe.db, "commit"):
			for name in svas:
				process_adjustment(name)
		return svas

	def _grn_adjustment_total(self, grns):
		names = [grn.name for grn in grns]
		return flt(
			frappe.db.sql(
				"""
				SELECT COALESCE(SUM(valuation_adjustment_value), 0)
				FROM `tabYRP Stock Ledger Entry`
				WHERE voucher_type = 'YRP Goods Received Note'
				  AND voucher_no IN %s
				  AND is_cancelled = 0
				  AND qty > 0
				""",
				(tuple(names),),
			)[0][0]
		)

	def _close_with_mocked_enqueue(self, work_order):
		with patch(
			"yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment.enqueue_adjustment"
		):
			return close_work_order(work_order, sd_close_reason="NA")

	def test_material_issue_and_consumed_use_exact_fifo_value_and_split_across_grns(self):
		wo, _supplier_wh, grns, dims = self._setup_wo_with_grns(grn_qtys=(4, 6))
		store_wh = self._warehouse("WO Close Store A")
		cone, uom = self._item_and_uom("ConeA")
		# Two FIFO layers: 2 @ 40 = 80 and 3 @ 60 = 180 -> 4 issued takes 2@40 + 2@60 = 200.
		self._submit_se("Material Receipt", [{"item": cone, "qty": 2, "uom": uom, "rate": 40, **dims}], to_warehouse=store_wh, posting_time="08:00:00")
		self._submit_se("Material Receipt", [{"item": cone, "qty": 3, "uom": uom, "rate": 60, **dims}], to_warehouse=store_wh, posting_time="08:01:00")
		mi = self._submit_se(
			"Material Issue",
			[{"item": cone, "qty": 4, "uom": uom, "rate": 999, **dims}],
			from_warehouse=store_wh,
			against="YRP Work Order",
			against_id=wo.name,
			posting_time="08:02:00",
		)
		# Remaining 1 @ 60 consumed via Material Consumed.
		mc = self._submit_se(
			"Material Consumed",
			[{"item": cone, "qty": 1, "uom": uom, "rate": 10, **dims}],
			from_warehouse=store_wh,
			against="YRP Work Order",
			against_id=wo.name,
			posting_time="08:03:00",
		)
		# Verify SE.total_amount deliberately differs from ledger FIFO value (200 + 60 = 260).
		self.assertNotAlmostEqual(flt(mi.total_amount), 200.0)

		self._close_with_mocked_enqueue(wo.name)
		svas = self._run_close_svas(wo.name)
		self.assertEqual(len(svas), 1)
		self.assertAlmostEqual(self._grn_adjustment_total(grns), 260.0, places=2)
		self.assertAlmostEqual(self._grn_adjustment_total([grns[0]]), 104.0, places=2)
		self.assertAlmostEqual(self._grn_adjustment_total([grns[1]]), 156.0, places=2)
		links = frappe.get_all(
			"YRP Stock Valuation Production Link",
			filters={"source_doctype": "YRP Work Order", "source_name": wo.name, "active": 1},
			fields=["consumption_sle", "output_receipt_sle"],
		)
		self.assertEqual(len(links), 4)
		mi_sle = frappe.db.get_value("YRP Stock Ledger Entry", {"voucher_no": mi.name, "is_cancelled": 0}, "name")
		mc_sle = frappe.db.get_value("YRP Stock Ledger Entry", {"voucher_no": mc.name, "is_cancelled": 0}, "name")
		self.assertEqual({row.consumption_sle for row in links}, {mi_sle, mc_sle})

	def test_alternative_lot_transfer_initial_and_topup_excluded_while_real_issue_included(self):
		wo, supplier_wh, grns, dims = self._setup_wo_with_grns(grn_qtys=(10,))
		store_wh = self._warehouse("WO Close AltLot Store")
		garment, g_uom = self._item_and_uom("AltGarment")
		sticker, s_uom = self._item_and_uom("AltSticker")
		target_lot = wo.lot
		parent_lot = frappe.db.get_value("SD YRP Lot", {"name": ["!=", target_lot]}, "name")
		self.assertTrue(parent_lot)
		parent_dims = {**dims, "lot": parent_lot}

		# Stock parent lot garments at supplier warehouse & stickers at store warehouse.
		self._submit_se("Material Receipt", [{"item": garment, "qty": 15, "uom": g_uom, "rate": 100, **parent_dims}], to_warehouse=supplier_wh, posting_time="08:00:00")
		self._submit_se("Material Receipt", [{"item": sticker, "qty": 10, "uom": s_uom, "rate": 5, **dims}], to_warehouse=store_wh, posting_time="08:01:00")

		# Initial alternative-lot transfer (stored in reduce_stock_entry) + top-up transfer (NOT in reduce_stock_entry).
		initial_issue = self._submit_se(
			"Material Issue",
			[{"item": garment, "qty": 10, "uom": g_uom, "rate": 100, **parent_dims}],
			from_warehouse=supplier_wh,
			against="YRP Work Order",
			against_id=wo.name,
			posting_time="08:02:00",
		)
		frappe.db.set_value("YRP Work Order", wo.name, "reduce_stock_entry", initial_issue.name, update_modified=False)
		# Top-up transfer: same supplier warehouse + parent transferred_lot, NOT in reduce_stock_entry!
		self._submit_se(
			"Material Issue",
			[{"item": garment, "qty": 5, "uom": g_uom, "rate": 100, **parent_dims}],
			from_warehouse=supplier_wh,
			against="YRP Work Order",
			against_id=wo.name,
			posting_time="08:03:00",
		)
		# Genuine Material Issue on the SAME packing Work Order (stickers from store warehouse).
		self._submit_se(
			"Material Issue",
			[{"item": sticker, "qty": 10, "uom": s_uom, "rate": 5, **dims}],
			from_warehouse=store_wh,
			against="YRP Work Order",
			against_id=wo.name,
			posting_time="08:04:00",
		)

		real_get_value = frappe.db.get_value

		def get_value_with_transferred_lot(doctype, filters=None, fieldname=None, *args, **kwargs):
			if doctype == "SD YRP Lot" and filters == target_lot and fieldname == "transferred_lot":
				return parent_lot
			return real_get_value(doctype, filters, fieldname, *args, **kwargs)

		with patch.object(frappe.db, "get_value", side_effect=get_value_with_transferred_lot):
			self._close_with_mocked_enqueue(wo.name)
		self._run_close_svas(wo.name)
		# Only the 10 * 5 = 50 sticker issue is added; initial (1000) and top-up (500) alt-lot issues are excluded.
		self.assertAlmostEqual(self._grn_adjustment_total(grns), 50.0, places=2)

	def test_send_to_warehouse_five_cases_and_reopen_reclose(self):
		from yrp.stock.utils import get_conversion_factor, get_stock_balance

		from essdee_yrp.work_order_reopen import reopen_work_order

		# Case 1: Fully consumed via GRN -> 0 written off, 0 added.
		wo1, wh1, grns1, dims1 = self._setup_wo_with_grns(grn_qtys=(10,), deliverable_qty=10, pending_qty=10)
		store1 = self._warehouse("WO Close C1 Store")
		row1 = wo1.deliverables[0]
		uom1 = get_conversion_factor(row1.item_variant, row1.uom).get("stock_uom") or row1.uom
		self._submit_se("Material Receipt", [{"item": row1.item_variant, "qty": 10, "uom": uom1, "rate": 20, **dims1}], to_warehouse=store1, posting_time="08:00:00")
		self._submit_se("Send to Warehouse", [{"item": row1.item_variant, "qty": 10, "uom": uom1, "rate": 20, **dims1}], from_warehouse=store1, to_warehouse=wh1, against="YRP Work Order", against_id=wo1.name, skip_transit=1, posting_time="08:01:00")
		# Simulate GRN consuming all 10 (stock_update = 10, supplier stock reduced by 10).
		self._submit_se("Material Issue", [{"item": row1.item_variant, "qty": 10, "uom": uom1, "rate": 20, **dims1}], from_warehouse=wh1, posting_time="08:02:00")
		frappe.db.set_value("YRP Work Order Deliverables", row1.name, "stock_update", 10)
		res1 = self._close_with_mocked_enqueue(wo1.name)
		self.assertAlmostEqual(res1["deducted_qty"], 0.0)
		self._run_close_svas(wo1.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns1), 0.0)

		# Case 2: Partly consumed (10 arrived, 7 consumed, plus 5 of another WO in the same bucket) -> only 3 written off!
		wo2, wh2, grns2, dims2 = self._setup_wo_with_grns(grn_qtys=(10,), deliverable_qty=10, pending_qty=10)
		store2 = self._warehouse("WO Close C2 Store")
		row2 = wo2.deliverables[0]
		uom2 = get_conversion_factor(row2.item_variant, row2.uom).get("stock_uom") or row2.uom
		self._submit_se("Material Receipt", [{"item": row2.item_variant, "qty": 10, "uom": uom2, "rate": 20, **dims2}], to_warehouse=store2, posting_time="08:10:00")
		self._submit_se("Send to Warehouse", [{"item": row2.item_variant, "qty": 10, "uom": uom2, "rate": 20, **dims2}], from_warehouse=store2, to_warehouse=wh2, against="YRP Work Order", against_id=wo2.name, skip_transit=1, posting_time="08:11:00")
		# Another WO also has 5 in the same bucket at supplier wh2.
		self._submit_se("Material Receipt", [{"item": row2.item_variant, "qty": 5, "uom": uom2, "rate": 20, **dims2}], to_warehouse=wh2, posting_time="08:12:00")
		# GRN consumed 7 from wh2.
		self._submit_se("Material Issue", [{"item": row2.item_variant, "qty": 7, "uom": uom2, "rate": 20, **dims2}], from_warehouse=wh2, posting_time="08:13:00")
		frappe.db.set_value("YRP Work Order Deliverables", row2.name, "stock_update", 7)
		res2 = self._close_with_mocked_enqueue(wo2.name)
		self.assertAlmostEqual(res2["deducted_qty"], 3.0)
		self.assertAlmostEqual(flt(get_stock_balance(row2.item_variant, wh2, **dims2)), 5.0)
		self._run_close_svas(wo2.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns2), 60.0, places=2)

		# Case 3: Item NOT in deliverables -> written off and allocated, restored on reopen, not double-counted on re-close.
		wo3, wh3, grns3, dims3 = self._setup_wo_with_grns(grn_qtys=(5,), deliverable_qty=5, pending_qty=5)
		store3 = self._warehouse("WO Close C3 Store")
		extra_item, extra_uom = self._item_and_uom("NonDelivC3")
		self._submit_se("Material Receipt", [{"item": extra_item, "qty": 4, "uom": extra_uom, "rate": 25, **dims3}], to_warehouse=store3, posting_time="08:20:00")
		self._submit_se("Send to Warehouse", [{"item": extra_item, "qty": 4, "uom": extra_uom, "rate": 25, **dims3}], from_warehouse=store3, to_warehouse=wh3, against="YRP Work Order", against_id=wo3.name, skip_transit=1, posting_time="08:21:00")
		res3 = self._close_with_mocked_enqueue(wo3.name)
		self.assertAlmostEqual(res3["deducted_qty"], 4.0)
		self.assertAlmostEqual(flt(get_stock_balance(extra_item, wh3, **dims3)), 0.0)
		self._run_close_svas(wo3.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns3), 100.0, places=2)
		# Reopen restores 4 at 0 value; re-close writes off 4 again without doubling GRN adjustment.
		reopen_res = reopen_work_order(wo3.name)
		self.assertAlmostEqual(reopen_res["restored_qty"], 4.0)
		self.assertAlmostEqual(flt(get_stock_balance(extra_item, wh3, **dims3)), 4.0)
		reclose_res = self._close_with_mocked_enqueue(wo3.name)
		self.assertAlmostEqual(reclose_res["deducted_qty"], 4.0)
		self.assertAlmostEqual(flt(get_stock_balance(extra_item, wh3, **dims3)), 0.0)
		self._run_close_svas(wo3.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns3), 100.0, places=2)

		# Case 4: Mix of DC (4 delivered -> pending=6) + SE (6 arrived) - GRN consumed (7) = 3 leftover.
		wo4, wh4, grns4, dims4 = self._setup_wo_with_grns(grn_qtys=(10,), deliverable_qty=10, pending_qty=6)
		store4 = self._warehouse("WO Close C4 Store")
		row4 = wo4.deliverables[0]
		uom4 = get_conversion_factor(row4.item_variant, row4.uom).get("stock_uom") or row4.uom
		self._submit_se("Material Receipt", [{"item": row4.item_variant, "qty": 4, "uom": uom4, "rate": 30, **dims4}], to_warehouse=wh4, posting_time="08:30:00")
		self._submit_se("Material Receipt", [{"item": row4.item_variant, "qty": 6, "uom": uom4, "rate": 30, **dims4}], to_warehouse=store4, posting_time="08:31:00")
		self._submit_se("Send to Warehouse", [{"item": row4.item_variant, "qty": 6, "uom": uom4, "rate": 30, **dims4}], from_warehouse=store4, to_warehouse=wh4, against="YRP Work Order", against_id=wo4.name, skip_transit=1, posting_time="08:32:00")
		self._submit_se("Material Issue", [{"item": row4.item_variant, "qty": 7, "uom": uom4, "rate": 30, **dims4}], from_warehouse=wh4, posting_time="08:33:00")
		frappe.db.set_value("YRP Work Order Deliverables", row4.name, "stock_update", 7)
		res4 = self._close_with_mocked_enqueue(wo4.name)
		self.assertAlmostEqual(res4["deducted_qty"], 3.0)
		self._run_close_svas(wo4.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns4), 90.0, places=2)

		# Case 5: Still in transit (skip_transit=0) -> 0 written off; after Receive at Warehouse -> written off on re-close!
		wo5, wh5, grns5, dims5 = self._setup_wo_with_grns(grn_qtys=(5,), deliverable_qty=5, pending_qty=5)
		store5 = self._warehouse("WO Close C5 Store")
		transit_item, t_uom = self._item_and_uom("TransitC5")
		self._submit_se("Material Receipt", [{"item": transit_item, "qty": 6, "uom": t_uom, "rate": 15, **dims5}], to_warehouse=store5, posting_time="08:40:00")
		send_se = self._submit_se("Send to Warehouse", [{"item": transit_item, "qty": 6, "uom": t_uom, "rate": 15, **dims5}], from_warehouse=store5, to_warehouse=wh5, against="YRP Work Order", against_id=wo5.name, skip_transit=0, posting_time="08:41:00")
		res5_before = self._close_with_mocked_enqueue(wo5.name)
		self.assertAlmostEqual(res5_before["deducted_qty"], 0.0)
		self._run_close_svas(wo5.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns5), 0.0)
		# Now receive 4 of the 6 at supplier WH, reopen and re-close -> only the 4 arrived are written off (60).
		self._submit_se(
			"Receive at Warehouse",
			[{"item": transit_item, "qty": 4, "uom": t_uom, "rate": 15, "against_stock_entry": send_se.name, "ste_detail": send_se.items[0].name, **dims5}],
			from_warehouse=store5,
			to_warehouse=wh5,
			outgoing_stock_entry=send_se.name,
			posting_time="08:42:00",
		)
		reopen_work_order(wo5.name)
		res5_after = self._close_with_mocked_enqueue(wo5.name)
		self.assertAlmostEqual(res5_after["deducted_qty"], 4.0)
		self._run_close_svas(wo5.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns5), 60.0, places=2)

	def test_post_close_material_issue_is_allowed_and_picked_up_on_reopen_reclose_without_double_counting(self):
		from essdee_yrp.work_order_reopen import reopen_work_order

		wo, _wh, grns, dims = self._setup_wo_with_grns(grn_qtys=(10,))
		store_wh = self._warehouse("WO Close PostClose Store")
		cone, uom = self._item_and_uom("PostCloseCone")
		self._submit_se("Material Receipt", [{"item": cone, "qty": 10, "uom": uom, "rate": 30, **dims}], to_warehouse=store_wh, posting_time="08:00:00")
		self._submit_se("Material Issue", [{"item": cone, "qty": 4, "uom": uom, "rate": 30, **dims}], from_warehouse=store_wh, against="YRP Work Order", against_id=wo.name, posting_time="08:01:00")

		self._close_with_mocked_enqueue(wo.name)
		self._run_close_svas(wo.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns), 120.0, places=2)

		# Post-close Material Issue MUST succeed (no block).
		self._submit_se("Material Issue", [{"item": cone, "qty": 2, "uom": uom, "rate": 30, **dims}], from_warehouse=store_wh, against="YRP Work Order", against_id=wo.name, posting_time="08:02:00")

		reopen_work_order(wo.name)
		self._close_with_mocked_enqueue(wo.name)
		self._run_close_svas(wo.name)
		# Total = 120 (first close) + 60 (post-close SE) = 180; first SE NOT double-counted.
		self.assertAlmostEqual(self._grn_adjustment_total(grns), 180.0, places=2)

	def test_material_receipt_against_work_order_is_never_added(self):
		wo, supplier_wh, grns, dims = self._setup_wo_with_grns(grn_qtys=(5,))
		item, uom = self._item_and_uom("ManualReceipt")
		self._submit_se(
			"Material Receipt",
			[{"item": item, "qty": 5, "uom": uom, "rate": 50, **dims}],
			to_warehouse=supplier_wh,
			against="YRP Work Order",
			against_id=wo.name,
			posting_time="08:00:00",
		)
		res = self._close_with_mocked_enqueue(wo.name)
		self.assertAlmostEqual(res["deducted_qty"], 0.0)
		self._run_close_svas(wo.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns), 0.0)

	def test_legacy_missing_downstream_lineage_skips_se_valuation_and_comments(self):
		from yrp.stock.utils import get_stock_balance

		wo, supplier_wh, grns, dims = self._setup_wo_with_grns(grn_qtys=(10,), deliverable_qty=10, pending_qty=10)
		store_wh = self._warehouse("WO Close Legacy Store")
		next_wh = self._warehouse("WO Close Legacy Next")
		cone, cone_uom = self._item_and_uom("LegacyCone")
		extra, extra_uom = self._item_and_uom("LegacyTransfer")

		# Material Issue + Send to Warehouse leftover against this WO.
		self._submit_se("Material Receipt", [{"item": cone, "qty": 5, "uom": cone_uom, "rate": 40, **dims}], to_warehouse=store_wh, posting_time="08:00:00")
		mi = self._submit_se("Material Issue", [{"item": cone, "qty": 5, "uom": cone_uom, "rate": 40, **dims}], from_warehouse=store_wh, against="YRP Work Order", against_id=wo.name, posting_time="08:01:00")
		self._submit_se("Material Receipt", [{"item": extra, "qty": 4, "uom": extra_uom, "rate": 25, **dims}], to_warehouse=store_wh, posting_time="08:02:00")
		se_tx = self._submit_se("Send to Warehouse", [{"item": extra, "qty": 4, "uom": extra_uom, "rate": 25, **dims}], from_warehouse=store_wh, to_warehouse=supplier_wh, against="YRP Work Order", against_id=wo.name, skip_transit=1, posting_time="08:03:00")

		# Move the GRN output downstream via Send to Warehouse, then clear paired_stock_ledger_entry to simulate legacy missing lineage.
		grn_sle = frappe.db.get_value(
			"YRP Stock Ledger Entry",
			{"voucher_type": "YRP Goods Received Note", "voucher_no": grns[0].name, "is_cancelled": 0, "qty": [">", 0]},
			["name", "item", "warehouse", "uom", "lot", "received_type"],
			as_dict=True,
		)
		downstream_tx = self._submit_se(
			"Send to Warehouse",
			[{"item": grn_sle.item, "qty": 4, "uom": grn_sle.uom, "rate": 10, "lot": grn_sle.lot, "received_type": grn_sle.received_type}],
			from_warehouse=grn_sle.warehouse,
			to_warehouse=next_wh,
			skip_transit=1,
			posting_time="23:50:00",
		)
		downstream_out_sle = frappe.db.get_value(
			"YRP Stock Ledger Entry",
			{"voucher_type": "YRP Stock Entry", "voucher_no": downstream_tx.name, "is_cancelled": 0, "qty": ["<", 0]},
			"name",
		)
		frappe.db.set_value("YRP Stock Ledger Entry", downstream_out_sle, "paired_stock_ledger_entry", None, update_modified=False)

		res = self._close_with_mocked_enqueue(wo.name)
		self.assertEqual(res["status"], "Close")
		# Transfer SE stock write-off still happened; only its valuation (and Material Issue valuation) was skipped.
		self.assertAlmostEqual(res["deducted_qty"], 4.0)
		self.assertAlmostEqual(flt(get_stock_balance(extra, supplier_wh, **dims)), 0.0)
		svas = frappe.get_all(
			"YRP Stock Valuation Adjustment",
			filters={"source_doctype": "YRP Work Order", "source_name": wo.name, "docstatus": 1},
			fields=["name", "status"],
		)
		self.assertEqual(svas, [])
		self.assertEqual(frappe.db.get_value("YRP Stock Ledger Entry", grn_sle.name, "valuation_is_stale"), 0)
		comments = frappe.get_all(
			"Comment",
			filters={"reference_doctype": "YRP Work Order", "reference_name": wo.name},
			pluck="content",
		)
		joined = "\n".join(comments)
		self.assertIn(downstream_out_sle, joined)
		self.assertIn(mi.name, joined)
		self.assertIn(se_tx.name, joined)

	def test_reclose_values_new_dc_leftovers_without_double_counting(self):
		from yrp.stock.utils import get_conversion_factor

		from essdee_yrp.work_order_reopen import reopen_work_order

		def submit_dc_to_supplier(wo, store_wh, supplier_wh, qty, dims, uom, posting_time):
			dc = frappe.new_doc("YRP Delivery Challan")
			dc.update(
				{
					"work_order": wo.name,
					"lot": wo.lot,
					"item": wo.item,
					"from_location": wo.delivery_location,
					"from_warehouse": store_wh,
					"from_address": wo.delivery_address,
					"supplier": wo.supplier,
					"to_warehouse": supplier_wh,
					"supplier_address": wo.supplier_address,
				}
			)
			dc.append(
				"items",
				{
					"item_variant": wo.deliverables[0].item_variant,
					"qty": qty,
					"uom": uom,
					"lot": dims["lot"],
					"received_type": dims["received_type"],
					"ref_doctype": "YRP Work Order Deliverables",
					"ref_docname": wo.deliverables[0].name,
				},
			)
			dc.insert(ignore_permissions=True)
			dc.submit()
			return dc

		# (a) Close with ONLY a Material Issue, reopen, new DC leftover, re-close -> new DC leftover valued once.
		wo_a, wh_a, grns_a, dims_a = self._setup_wo_with_grns(grn_qtys=(10,), deliverable_qty=10, pending_qty=10)
		store_a = self._warehouse("WO Close Reclose A Store")
		cone_a, cone_uom_a = self._item_and_uom("RecloseConeA")
		row_a = wo_a.deliverables[0]
		deliv_uom_a = get_conversion_factor(row_a.item_variant, row_a.uom).get("stock_uom") or row_a.uom
		self._submit_se("Material Receipt", [{"item": cone_a, "qty": 2, "uom": cone_uom_a, "rate": 50, **dims_a}], to_warehouse=store_a, posting_time="08:00:00")
		self._submit_se("Material Issue", [{"item": cone_a, "qty": 2, "uom": cone_uom_a, "rate": 50, **dims_a}], from_warehouse=store_a, against="YRP Work Order", against_id=wo_a.name, posting_time="08:01:00")
		self._close_with_mocked_enqueue(wo_a.name)
		self._run_close_svas(wo_a.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns_a), 100.0, places=2)

		reopen_work_order(wo_a.name)
		wo_a.reload()
		self._submit_se("Material Receipt", [{"item": row_a.item_variant, "qty": 4, "uom": deliv_uom_a, "rate": 25, **dims_a}], to_warehouse=store_a, posting_time="08:02:00")
		submit_dc_to_supplier(wo_a, store_a, wh_a, 4, dims_a, deliv_uom_a, "08:03:00")
		self._close_with_mocked_enqueue(wo_a.name)
		self._run_close_svas(wo_a.name)
		# 100 (Material Issue) + 100 (new 4 @ 25 DC leftover) = 200.
		self.assertAlmostEqual(self._grn_adjustment_total(grns_a), 200.0, places=2)

		# (b) Close with DC leftover + Material Issue, reopen, re-close with nothing new -> nothing added.
		wo_b, wh_b, grns_b, dims_b = self._setup_wo_with_grns(grn_qtys=(10,), deliverable_qty=10, pending_qty=10)
		store_b = self._warehouse("WO Close Reclose B Store")
		cone_b, cone_uom_b = self._item_and_uom("RecloseConeB")
		row_b = wo_b.deliverables[0]
		deliv_uom_b = get_conversion_factor(row_b.item_variant, row_b.uom).get("stock_uom") or row_b.uom
		self._submit_se("Material Receipt", [{"item": cone_b, "qty": 2, "uom": cone_uom_b, "rate": 50, **dims_b}], to_warehouse=store_b, posting_time="08:10:00")
		self._submit_se("Material Issue", [{"item": cone_b, "qty": 2, "uom": cone_uom_b, "rate": 50, **dims_b}], from_warehouse=store_b, against="YRP Work Order", against_id=wo_b.name, posting_time="08:11:00")
		self._submit_se("Material Receipt", [{"item": row_b.item_variant, "qty": 3, "uom": deliv_uom_b, "rate": 20, **dims_b}], to_warehouse=store_b, posting_time="08:12:00")
		submit_dc_to_supplier(wo_b, store_b, wh_b, 3, dims_b, deliv_uom_b, "08:13:00")
		self._close_with_mocked_enqueue(wo_b.name)
		self._run_close_svas(wo_b.name)
		# 100 (Material Issue) + 60 (3 @ 20 DC leftover) = 160.
		self.assertAlmostEqual(self._grn_adjustment_total(grns_b), 160.0, places=2)

		reopen_work_order(wo_b.name)
		self._close_with_mocked_enqueue(wo_b.name)
		new_svas = self._run_close_svas(wo_b.name)
		self.assertEqual(new_svas, [])
		self.assertAlmostEqual(self._grn_adjustment_total(grns_b), 160.0, places=2)

		# (c) Reopen again + new DC (4 @ 30 = 120) -> only the new DC's 120 is added (total 280; restored 3 @ 0 NOT doubled).
		reopen_work_order(wo_b.name)
		wo_b.reload()
		self._submit_se("Material Receipt", [{"item": row_b.item_variant, "qty": 4, "uom": deliv_uom_b, "rate": 30, **dims_b}], to_warehouse=store_b, posting_time="08:14:00")
		submit_dc_to_supplier(wo_b, store_b, wh_b, 4, dims_b, deliv_uom_b, "08:15:00")
		self._close_with_mocked_enqueue(wo_b.name)
		self._run_close_svas(wo_b.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns_b), 280.0, places=2)


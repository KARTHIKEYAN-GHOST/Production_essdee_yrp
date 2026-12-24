from unittest.mock import patch

import frappe
from frappe.utils import flt

from essdee_yrp import test_work_order_close as _wo_close_tests
from essdee_yrp.valuation_tree.graph import ValuationGraph
from essdee_yrp.valuation_tree.ledger import LedgerReader
from essdee_yrp.valuation_tree.rates import RateBuildUp
from essdee_yrp.work_order_reopen import reopen_work_order
from yrp.yrp.doctype.yrp_purchase_invoice.test_yrp_purchase_invoice import (
	_purchase_invoice,
	_work_order_grn,
)
from yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment import (
	process_adjustment,
)


def _run_pending_svas():
	"""Run all Queued/Calculating/Applying SVAs created by a cancel in creation order."""
	ran = []
	for _ in range(30):
		pending = frappe.get_all(
			"YRP Stock Valuation Adjustment",
			filters={"docstatus": 1, "status": ["in", ["Queued", "Calculating", "Applying"]]},
			pluck="name",
			order_by="creation asc, name asc",
		)
		if not pending:
			break
		for name in pending:
			process_adjustment(name)
			if name not in ran:
				ran.append(name)
	return ran


def _grn_receipt_sle(grn_name):
	return frappe.db.get_value(
		"YRP Stock Ledger Entry",
		{
			"voucher_type": "YRP Goods Received Note",
			"voucher_no": grn_name,
			"is_cancelled": 0,
			"qty": [">", 0],
		},
		["name", "item", "warehouse", "uom", "qty", "rate", "valuation_adjustment_value", "lot", "received_type"],
		as_dict=True,
	)


class TestCancelValuationCorrectionEssdee(frappe.tests.IntegrationTestCase):
	"""Essdee Work Order close, reopen, GRN/PI cancel, and Valuation Tree reconciliation tests."""

	setUpClass = _wo_close_tests.TestWorkOrderCloseStockEntries.setUpClass
	_setup_wo_with_grns = _wo_close_tests.TestWorkOrderCloseStockEntries._setup_wo_with_grns
	_warehouse = _wo_close_tests.TestWorkOrderCloseStockEntries._warehouse
	_item_and_uom = _wo_close_tests.TestWorkOrderCloseStockEntries._item_and_uom
	_submit_se = _wo_close_tests.TestWorkOrderCloseStockEntries._submit_se
	_run_close_svas = _wo_close_tests.TestWorkOrderCloseStockEntries._run_close_svas
	_close_with_mocked_enqueue = _wo_close_tests.TestWorkOrderCloseStockEntries._close_with_mocked_enqueue
	_grn_adjustment_total = _wo_close_tests.TestWorkOrderCloseStockEntries._grn_adjustment_total

	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)
		patches = [
			patch(
				"yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment.enqueue_adjustment"
			),
			patch.object(frappe.db, "commit"),
		]
		for p in patches:
			p.start()
			self.addCleanup(p.stop)

	def _assert_tree_reconciles(self, receipt_sle_name, lot_item, *, allow_missing_leaf=False):
		reader = LedgerReader()
		graph = ValuationGraph(reader)
		node = graph.node(receipt_sle_name)
		sle = reader.sle(receipt_sle_name)
		ledger_val = flt(sle.qty) * flt(sle.rate) + flt(sle.valuation_adjustment_value)
		self.assertAlmostEqual(flt(node["value"]), ledger_val, delta=0.01)
		self.assertEqual(node["pending"], [])
		self.assertAlmostEqual(flt(node["own"].get("unexplained", 0)), 0.0, delta=0.01)
		buildup = RateBuildUp(graph, reader, lot_item, [receipt_sle_name]).build()
		if not allow_missing_leaf:
			self.assertFalse(buildup["has_unattributed"], f"Tree has unattributed value: {buildup}")
		self.assertAlmostEqual(flt(buildup["root_total"]), ledger_val, delta=0.01)
		return node, buildup

	def test_cancel_one_of_two_wo_grns_respreads_close_cost_and_tree_reconciles(self):
		"""Case 3A: cancelling 1 of 2 WO GRNs re-spreads 100% of leftover + Material Issue onto the remaining GRN."""
		from yrp.stock.utils import get_conversion_factor

		wo, supplier_wh, grns, dims = self._setup_wo_with_grns(grn_qtys=(4, 6), deliverable_qty=10, pending_qty=0)
		store_wh = self._warehouse("Case3A Store")
		row = wo.deliverables[0]
		uom = get_conversion_factor(row.item_variant, row.uom).get("stock_uom") or row.uom
		cone, cone_uom = self._item_and_uom("Case3ACone")

		# 5 leftover deliverable @ 20 = 100 + 3 Material Issue @ 50 = 150 -> total close cost 250.
		self._submit_se("Material Receipt", [{"item": row.item_variant, "qty": 5, "uom": uom, "rate": 20, **dims}], to_warehouse=supplier_wh, posting_time="08:00:00")
		self._submit_se("Material Receipt", [{"item": cone, "qty": 3, "uom": cone_uom, "rate": 50, **dims}], to_warehouse=store_wh, posting_time="08:01:00")
		self._submit_se("Material Issue", [{"item": cone, "qty": 3, "uom": cone_uom, "rate": 50, **dims}], from_warehouse=store_wh, against="YRP Work Order", against_id=wo.name, posting_time="08:02:00")

		self._close_with_mocked_enqueue(wo.name)
		self._run_close_svas(wo.name)
		# Before cancel: GRN-1 (4/10) has 100, GRN-2 (6/10) has 150.
		self.assertAlmostEqual(self._grn_adjustment_total([grns[0]]), 100.0, delta=0.01)
		self.assertAlmostEqual(self._grn_adjustment_total([grns[1]]), 150.0, delta=0.01)

		# Reopen WO (Essdee business rule: GRN cancel requires open WO) and cancel GRN-1.
		reopen_work_order(wo.name)
		grn1 = frappe.get_doc("YRP Goods Received Note", grns[0].name)
		grn1.cancel()

		ran = _run_pending_svas()
		self.assertEqual(len(ran), 1)
		self.assertEqual(frappe.db.get_value("YRP Stock Valuation Adjustment", ran[0], "status"), "Completed")

		# Now 100% of close cost (250) sits on GRN-2!
		self.assertAlmostEqual(self._grn_adjustment_total([grns[1]]), 250.0, delta=0.01)

		# Valuation Tree on GRN-2 reconciles to 0.00!
		sle2 = _grn_receipt_sle(grns[1].name)
		self._assert_tree_reconciles(sle2.name, wo.item)

	def test_cancel_last_wo_grn_after_reopen_restores_leftover_to_reopen_receipt(self):
		"""Case 3B-i (Q1): cancelling the last GRN after reopen restores close write-off value to the 0-rate reopen receipt."""
		from yrp.stock.utils import get_conversion_factor

		wo, supplier_wh, grns, dims = self._setup_wo_with_grns(grn_qtys=(5,), deliverable_qty=5, pending_qty=0)
		row = wo.deliverables[0]
		uom = get_conversion_factor(row.item_variant, row.uom).get("stock_uom") or row.uom

		# 5 leftover @ 30 = 150
		self._submit_se("Material Receipt", [{"item": row.item_variant, "qty": 5, "uom": uom, "rate": 30, **dims}], to_warehouse=supplier_wh, posting_time="08:00:00")
		self._close_with_mocked_enqueue(wo.name)
		self._run_close_svas(wo.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns), 150.0, delta=0.01)

		reopen_res = reopen_work_order(wo.name)
		reopen_se = reopen_res["stock_entry"]
		self.assertTrue(reopen_se)
		reopen_sle = frappe.db.get_value(
			"YRP Stock Ledger Entry",
			{"voucher_type": "YRP Stock Entry", "voucher_no": reopen_se, "is_cancelled": 0, "qty": [">", 0]},
			["name", "rate", "valuation_adjustment_value"],
			as_dict=True,
		)
		self.assertAlmostEqual(flt(reopen_sle.rate), 0.0)

		# Cancel the last GRN!
		grn = frappe.get_doc("YRP Goods Received Note", grns[0].name)
		grn.cancel()
		ran = _run_pending_svas()
		self.assertEqual(len(ran), 1)
		self.assertEqual(frappe.db.get_value("YRP Stock Valuation Adjustment", ran[0], "status"), "Completed")

		# Reopen receipt SLE now carries the full 150 value!
		restored_overlay = flt(
			frappe.db.get_value("YRP Stock Ledger Entry", reopen_sle.name, "valuation_adjustment_value")
		)
		self.assertAlmostEqual(restored_overlay, 150.0, delta=0.01)

		# Explicit comment posted on Work Order
		comments = frappe.get_all(
			"Comment", filters={"reference_doctype": "YRP Work Order", "reference_name": wo.name}, pluck="content"
		)
		self.assertTrue(any(reopen_se in c and "150.00" in c for c in comments))

		# Valuation tree on reopen receipt reconciles to 0.00!
		self._assert_tree_reconciles(reopen_sle.name, wo.item)

	def test_cancel_last_wo_grn_with_material_issue_logs_comment_and_reclose_absorbs(self):
		"""Case 3B-ii (Q1): cancelling the last GRN with a Material Issue logs WO comment, deactivates link, and replacement GRN + re-close picks it up once."""
		wo, _supplier_wh, grns, dims = self._setup_wo_with_grns(grn_qtys=(5,), deliverable_qty=5, pending_qty=5)
		store_wh = self._warehouse("Case3Bii Store")
		cone, cone_uom = self._item_and_uom("Case3BiiCone")

		self._submit_se("Material Receipt", [{"item": cone, "qty": 4, "uom": cone_uom, "rate": 45, **dims}], to_warehouse=store_wh, posting_time="08:00:00")
		mi = self._submit_se("Material Issue", [{"item": cone, "qty": 4, "uom": cone_uom, "rate": 45, **dims}], from_warehouse=store_wh, against="YRP Work Order", against_id=wo.name, posting_time="08:01:00")

		self._close_with_mocked_enqueue(wo.name)
		self._run_close_svas(wo.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns), 180.0, delta=0.01)

		reopen_work_order(wo.name)
		grn = frappe.get_doc("YRP Goods Received Note", grns[0].name)
		grn.cancel()
		_run_pending_svas()

		# Comment on WO mentions Material Issue and ₹180.00
		comments = frappe.get_all(
			"Comment", filters={"reference_doctype": "YRP Work Order", "reference_name": wo.name}, pluck="content"
		)
		self.assertTrue(any(mi.name in c and "180.00" in c for c in comments))

		# Replacement GRN + re-close absorbs Material Issue exactly once!
		frappe.db.set_value("YRP Work Order Deliverables", wo.deliverables[0].name, "pending_quantity", 0)
		wo.reload()
		replacement = _work_order_grn(wo, qty=5)
		frappe.db.set_value("YRP Work Order Deliverables", wo.deliverables[0].name, "pending_quantity", 5)
		self._close_with_mocked_enqueue(wo.name)
		self._run_close_svas(wo.name)
		self.assertAlmostEqual(self._grn_adjustment_total([replacement]), 180.0, delta=0.01)
		self._assert_tree_reconciles(_grn_receipt_sle(replacement.name).name, wo.item)

	def test_cancel_wo_material_issue_removes_value_and_tree_reconciles(self):
		"""Case 2: cancelling a Material Issue allocated at WO close takes its value out of the GRN; tree reconciles to 0.00."""
		from yrp.stock.utils import get_conversion_factor

		wo, supplier_wh, grns, dims = self._setup_wo_with_grns(grn_qtys=(5,), deliverable_qty=5, pending_qty=0)
		store_wh = self._warehouse("Case2 Store")
		row = wo.deliverables[0]
		uom = get_conversion_factor(row.item_variant, row.uom).get("stock_uom") or row.uom
		cone, cone_uom = self._item_and_uom("Case2Cone")

		self._submit_se("Material Receipt", [{"item": row.item_variant, "qty": 2, "uom": uom, "rate": 25, **dims}], to_warehouse=supplier_wh, posting_time="08:00:00")
		self._submit_se("Material Receipt", [{"item": cone, "qty": 3, "uom": cone_uom, "rate": 40, **dims}], to_warehouse=store_wh, posting_time="08:01:00")
		mi = self._submit_se("Material Issue", [{"item": cone, "qty": 3, "uom": cone_uom, "rate": 40, **dims}], from_warehouse=store_wh, against="YRP Work Order", against_id=wo.name, posting_time="08:02:00")

		self._close_with_mocked_enqueue(wo.name)
		self._run_close_svas(wo.name)
		self.assertAlmostEqual(self._grn_adjustment_total(grns), 170.0, delta=0.01)

		mi.reload()
		mi.cancel()
		ran = _run_pending_svas()
		self.assertEqual(len(ran), 1)
		self.assertEqual(frappe.db.get_value("YRP Stock Valuation Adjustment", ran[0], "status"), "Completed")

		# Only leftover (50) remains; Material Issue (120) removed!
		self.assertAlmostEqual(self._grn_adjustment_total(grns), 50.0, delta=0.01)
		self._assert_tree_reconciles(_grn_receipt_sle(grns[0].name).name, wo.item)

	def test_pi_rules_preserved_and_downstream_transfer_cancel_with_pi_works(self):
		"""Case 4: GRN with submitted PI still blocked; downstream transfer cancel works; later PI cancel reverses cleanly."""
		wo, _supplier_wh, grns, _dims = self._setup_wo_with_grns(grn_qtys=(10,), deliverable_qty=10, pending_qty=10)
		grn = grns[0]
		grn_sle = _grn_receipt_sle(grn.name)
		next_wh = self._warehouse("Case4 Next")

		# Transfer 4 pcs out of GRN warehouse (after GRN posting time)
		tx = self._submit_se(
			"Send to Warehouse",
			[{"item": grn_sle.item, "qty": 4, "uom": grn_sle.uom, "rate": grn_sle.rate, "lot": grn_sle.lot, "received_type": grn_sle.received_type}],
			from_warehouse=grn_sle.warehouse,
			to_warehouse=next_wh,
			skip_transit=1,
			posting_time="23:50:00",
		)

		# Submit PI with +20/pc rate increase (+200 total -> 120 on GRN wh, 80 on next_wh)
		frappe.db.set_value("YRP Process", wo.process_name, "item", grn.items[0].item_variant)
		pi = _purchase_invoice("YRP Work Order", wo.supplier, grn, approved=False, use_host_projection=True)
		if pi.get("essdee_items"):
			pi.essdee_items[0].rate = flt(pi.essdee_items[0].rate) + 20
		else:
			pi.items[0].rate = flt(pi.items[0].rate) + 20
		pi.save(ignore_permissions=True)
		frappe.get_attr("yrp.yrp.doctype.yrp_purchase_invoice.yrp_purchase_invoice.approve_invoice")(
			pi.name, "Test approval"
		)
		pi.reload()
		pi.submit()
		pi_svas = frappe.get_all(
			"YRP Stock Valuation Adjustment",
			filters={"source_doctype": pi.doctype, "source_name": pi.name, "docstatus": 1},
			pluck="name",
		)
		self.assertEqual(len(pi_svas), 1)
		process_adjustment(pi_svas[0])

		# Existing rule: GRN with submitted PI CANNOT be cancelled!
		frappe.db.savepoint("before_pi_grn_cancel")
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc("YRP Goods Received Note", grn.name).cancel()
		frappe.db.rollback(save_point="before_pi_grn_cancel")

		# Downstream transfer CAN be cancelled immediately without reversing PI!
		tx.reload()
		tx.cancel()
		_run_pending_svas()

		# Full +200 PI value is now back at GRN warehouse; PI is still valid and active!
		self.assertAlmostEqual(
			flt(frappe.db.get_value("YRP Stock Ledger Entry", grn_sle.name, "valuation_adjustment_value")),
			200.0,
			delta=0.01,
		)

		# Later PI cancel creates reversal of the original PI SVA cleanly (linearity: SVA + delta - rev == 0)!
		pi.reload()
		pi.cancel()
		revs = frappe.get_all(
			"YRP Stock Valuation Adjustment",
			filters={"source_doctype": pi.doctype, "source_name": pi.name, "adjustment_type": "Reversal", "docstatus": 1},
			pluck="name",
		)
		self.assertEqual(len(revs), 1)
		process_adjustment(revs[0])
		self.assertAlmostEqual(
			flt(frappe.db.get_value("YRP Stock Ledger Entry", grn_sle.name, "valuation_adjustment_value")),
			0.0,
			delta=0.01,
		)
		self._assert_tree_reconciles(grn_sle.name, wo.item, allow_missing_leaf=True)

	def test_valuation_tree_reconciles_to_zero_after_dc_cancel_with_fifo_shift(self):
		"""Valuation Tree stays at Difference 0.00 after Cancel FIFO Shift SVA."""
		wo, _supplier_wh, grns, dims = self._setup_wo_with_grns(grn_qtys=(10, 10), deliverable_qty=20, pending_qty=20)
		store_wh = self._warehouse("TreeFifo Store")
		dest_wh = self._warehouse("TreeFifo Dest")
		rw_wh = self._warehouse("TreeFifo RW")

		sle1 = _grn_receipt_sle(grns[0].name)
		sle2 = _grn_receipt_sle(grns[1].name)
		# Give GRN-2 a distinct base rate so cancelling a DC shifts RW's FIFO layer!
		frappe.db.set_value("YRP Stock Ledger Entry", sle2.name, "rate", flt(sle1.rate) + 25, update_modified=False)
		from yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment import (
			_replay_target_bucket,
		)
		_replay_target_bucket(frappe.get_doc("YRP Stock Ledger Entry", sle2.name))

		# Close WO with a Material Issue (+200 split 100/100 across GRN-1 and GRN-2)
		cone, cone_uom = self._item_and_uom("TreeFifoCone")
		self._submit_se("Material Receipt", [{"item": cone, "qty": 4, "uom": cone_uom, "rate": 50, **dims}], to_warehouse=store_wh, posting_time="08:00:00")
		self._submit_se("Material Issue", [{"item": cone, "qty": 4, "uom": cone_uom, "rate": 50, **dims}], from_warehouse=store_wh, against="YRP Work Order", against_id=wo.name, posting_time="08:01:00")

		# DC-1 takes 10 (from GRN-1), then RW takes 5 (from GRN-2)
		dc1 = self._submit_se(
			"Send to Warehouse",
			[{"item": sle1.item, "qty": 10, "uom": sle1.uom, "rate": sle1.rate, "lot": sle1.lot, "received_type": sle1.received_type}],
			from_warehouse=sle1.warehouse,
			to_warehouse=dest_wh,
			skip_transit=1,
			posting_time="23:50:00",
		)
		rw = self._submit_se(
			"Send to Warehouse",
			[{"item": sle1.item, "qty": 5, "uom": sle1.uom, "rate": sle1.rate, "lot": sle1.lot, "received_type": sle1.received_type}],
			from_warehouse=sle1.warehouse,
			to_warehouse=rw_wh,
			skip_transit=1,
			posting_time="23:51:00",
		)
		self._close_with_mocked_enqueue(wo.name)
		self._run_close_svas(wo.name)

		# Cancel DC-1 -> RW shifts from GRN-2 to GRN-1 (Cancel FIFO Shift created!)
		dc1.reload()
		dc1.cancel()
		ran = _run_pending_svas()
		self.assertEqual(len(ran), 1)
		self.assertEqual(frappe.db.get_value("YRP Stock Valuation Adjustment", ran[0], "status"), "Completed")
		self.assertTrue(
			frappe.db.exists(
				"YRP Stock Valuation Adjustment",
				{
					"adjustment_type": "Cancel FIFO Shift",
					"source_doctype": dc1.doctype,
					"source_name": dc1.name,
					"status": "Completed",
				},
			)
		)

		# Valuation Tree on RW receipt SLE reconciles to 0.00!
		rw_in = frappe.db.get_value(
			"YRP Stock Ledger Entry",
			{"voucher_type": rw.doctype, "voucher_no": rw.name, "is_cancelled": 0, "qty": [">", 0]},
			"name",
		)
		self._assert_tree_reconciles(rw_in, wo.item)

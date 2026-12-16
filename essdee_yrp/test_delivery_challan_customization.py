from contextlib import ExitStack
from pathlib import Path
import threading
import traceback
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from essdee_yrp.concurrency_test_support import commit_connection
from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import DeliveryChallan

from essdee_yrp import hooks
from essdee_yrp.cutting.movement import (
	_overlay_source_rows,
)
from essdee_yrp.delivery_challan_hooks import (
	before_validate,
	create_return_grn,
	sync_cutting_plan_received_cloth,
)
from essdee_yrp import delivery_challan_hooks as dc_hooks
from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan import (
	fetch_received_cloth,
)
from essdee_yrp.item_matrix import normalize_item_matrix_row_indexes
from essdee_yrp.overrides.delivery_challan import EssdeeDeliveryChallan


class TestExactSourceDeliveryChallanConcurrency(FrappeTestCase):
	"""Committed fixtures prove MariaDB current reads across real connections."""

	def _insert_fixture(self, quantities=(6, 6)):
		suffix = frappe.generate_hash(length=8)
		production_detail, item = frappe.db.get_value(
			"YRP Item Production Detail",
			{"is_cloth_item": 1},
			["name", "item"],
		)
		item_doc = frappe.get_doc("Item", item)
		uom = item_doc.stock_uom
		supplier = frappe.db.get_value("Supplier", {}, "name")
		warehouse = frappe.db.get_value(
			"Warehouse",
			{"is_group": 0, "disabled": 0},
			"name",
		)
		address = frappe.db.get_value("Address", {}, "name")
		received_type = frappe.db.get_single_value(
			"YRP Stock Settings", "default_received_type"
		)
		knitting = frappe.db.get_single_value(
			"SD YRP IPD Settings", "default_knitting_process"
		)
		dyeing = frappe.db.get_single_value(
			"SD YRP IPD Settings", "default_dyeing_process"
		)
		for label, value in {
			"production detail": production_detail,
			"item": item,
			"supplier": supplier,
			"warehouse": warehouse,
			"address": address,
			"received type": received_type,
			"knitting process": knitting,
			"dyeing process": dyeing,
		}.items():
			self.assertTrue(value, f"Missing test prerequisite: {label}")

		lot = frappe.new_doc("SD YRP Lot")
		lot.name = f"_Test Exact DC Lot {suffix}"
		lot.lot_name = lot.name
		lot.db_insert()

		source_work_order = frappe.new_doc("YRP Work Order")
		source_work_order.name = f"_Test Exact DC Source WO {suffix}"
		source_work_order.docstatus = 1
		source_work_order.naming_series = "WO-"
		source_work_order.wo_date = frappe.utils.nowdate()
		source_work_order.planned_start_date = frappe.utils.nowdate()
		source_work_order.planned_end_date = frappe.utils.nowdate()
		source_work_order.expected_delivery_date = frappe.utils.nowdate()
		source_work_order.open_status = "Open"
		source_work_order.cloth_execution_version = 1
		source_work_order.lot = lot.name
		source_work_order.production_detail = production_detail
		source_work_order.process_name = knitting
		source_work_order.item = item
		source_work_order.supplier = supplier
		source_work_order.delivery_location = supplier
		source_work_order.supplier_address = address
		source_work_order.delivery_address = address
		source_work_order.db_insert()

		receivable = frappe.new_doc("YRP Work Order Receivables")
		receivable.name = f"_Test Exact DC WOR {suffix}"
		receivable.parent = source_work_order.name
		receivable.parenttype = "YRP Work Order"
		receivable.parentfield = "receivables"
		receivable.docstatus = 1
		receivable.item_variant = item
		receivable.qty = 10
		receivable.pending_quantity = 0
		receivable.uom = uom
		receivable.additional_parameters = '{"f":"SOURCE-EXECUTION"}'
		receivable.db_insert()

		source_grn = frappe.new_doc("YRP Goods Received Note")
		source_grn.name = f"_Test Exact DC GRN {suffix}"
		source_grn.docstatus = 1
		source_grn.against = "YRP Work Order"
		source_grn.against_id = source_work_order.name
		source_grn.to_warehouse = warehouse
		source_grn.supplier = supplier
		source_grn.db_insert()

		source_item = frappe.new_doc("YRP Goods Received Note Item")
		source_item.name = f"_Test Exact DC GRNI {suffix}"
		source_item.parent = source_grn.name
		source_item.parenttype = "YRP Goods Received Note"
		source_item.parentfield = "items"
		source_item.docstatus = 1
		source_item.item_variant = item
		source_item.quantity = 10
		source_item.stock_qty = 10
		source_item.uom = uom
		source_item.stock_uom = uom
		source_item.conversion_factor = 1
		source_item.ref_doctype = "YRP Work Order Receivables"
		source_item.ref_docname = receivable.name
		if source_item.meta.get_field("lot"):
			source_item.lot = lot.name
		if source_item.meta.get_field("received_type"):
			source_item.received_type = received_type
		source_item.db_insert()

		from essdee_yrp.fabric_source import prepare_source_pool

		pool = prepare_source_pool(
			lot.name,
			production_detail,
			knitting,
		)
		self.assertEqual(len(pool["buckets"]), 1)
		bucket_key = next(iter(pool["buckets"]))

		target_work_order = frappe.new_doc("YRP Work Order")
		target_work_order.name = f"_Test Exact DC Target WO {suffix}"
		target_work_order.docstatus = 1
		target_work_order.naming_series = "WO-"
		target_work_order.wo_date = frappe.utils.nowdate()
		target_work_order.planned_start_date = frappe.utils.nowdate()
		target_work_order.planned_end_date = frappe.utils.nowdate()
		target_work_order.expected_delivery_date = frappe.utils.nowdate()
		target_work_order.open_status = "Open"
		target_work_order.cloth_execution_version = 1
		target_work_order.lot = lot.name
		target_work_order.production_detail = production_detail
		target_work_order.process_name = dyeing
		target_work_order.fabric_source_process = knitting
		target_work_order.fabric_source_process_step = f"0::{knitting}"
		target_work_order.item = item
		target_work_order.supplier = supplier
		target_work_order.delivery_location = supplier
		target_work_order.supplier_address = address
		target_work_order.delivery_address = address
		target_work_order.db_insert()

		deliverable = frappe.new_doc("YRP Work Order Deliverables")
		deliverable.name = f"_Test Exact DC WOD {suffix}"
		deliverable.parent = target_work_order.name
		deliverable.parenttype = "YRP Work Order"
		deliverable.parentfield = "deliverables"
		deliverable.docstatus = 1
		deliverable.item_variant = item
		deliverable.qty = 10
		deliverable.pending_quantity = 10
		deliverable.uom = uom
		deliverable.source_grn = source_grn.name
		deliverable.source_grn_item = source_item.name
		deliverable.is_calculated = 1
		deliverable.additional_parameters = frappe.as_json(
			{"f": "TARGET-EXECUTION", "s": bucket_key}
		)
		if deliverable.meta.get_field("lot"):
			deliverable.lot = lot.name
		if deliverable.meta.get_field("received_type"):
			deliverable.received_type = received_type
		deliverable.db_insert()

		delivery_challans = []
		for index, quantity in enumerate(quantities, 1):
			dc = frappe.new_doc("YRP Delivery Challan")
			dc.name = f"_Test Exact DC {suffix}-{index}"
			dc.naming_series = "DC-.YYYY.-"
			dc.work_order = target_work_order.name
			dc.posting_date = frappe.utils.nowdate()
			dc.posting_time = frappe.utils.nowtime()
			dc.supplier = supplier
			dc.from_location = supplier
			dc.from_address = address
			dc.supplier_address = address
			dc.from_warehouse = warehouse
			dc.to_warehouse = warehouse
			dc.lot = lot.name
			dc.process_name = dyeing
			dc.production_detail = production_detail
			dc.item = item
			dc.append(
				"items",
				{
					"item_variant": item,
					"qty": quantity,
					"delivered_quantity": quantity,
					"uom": uom,
					"stock_uom": uom,
					"conversion_factor": 1,
					"ref_doctype": "YRP Work Order Deliverables",
					"ref_docname": deliverable.name,
					"additional_parameters": deliverable.additional_parameters,
					"lot": lot.name,
					"received_type": received_type,
				},
			)
			dc.db_insert()
			for row in dc.items:
				row.db_insert()
			delivery_challans.append(dc.name)

		commit_connection()
		return frappe._dict(
			lot=lot.name,
			source_work_order=source_work_order.name,
			receivable=receivable.name,
			source_grn=source_grn.name,
			source_item=source_item.name,
			target_work_order=target_work_order.name,
			deliverable=deliverable.name,
			delivery_challans=delivery_challans,
		)

	def _cleanup_fixture(self, fixture):
		frappe.db.rollback()
		for table, names in (
			("YRP Delivery Challan Item", fixture.delivery_challans),
			("YRP Delivery Challan", fixture.delivery_challans),
			("YRP Work Order Deliverables", [fixture.deliverable]),
			("YRP Work Order", [fixture.target_work_order]),
			("YRP Goods Received Note Item", [fixture.source_item]),
			("YRP Goods Received Note", [fixture.source_grn]),
			("YRP Work Order Receivables", [fixture.receivable]),
			("YRP Work Order", [fixture.source_work_order]),
			("SD YRP Lot", [fixture.lot]),
		):
			if table == "YRP Delivery Challan Item":
				frappe.db.delete(table, {"parent": ["in", names]})
			else:
				frappe.db.delete(table, {"name": ["in", names]})
		commit_connection()

	def _dc_patches(self):
		stack = ExitStack()
		stack.enter_context(
			patch.object(dc_hooks, "requires_exact_source_lifecycle", return_value=True)
		)
		for method in (
			"validate_stock_available",
			"make_stock_ledger_entries",
			"make_repost_action",
			"update_work_order_reservations",
		):
			stack.enter_context(patch.object(EssdeeDeliveryChallan, method, return_value=None))
		# Piece tracking has its own committed concurrency suite. This fixture has
		# no garment calculated-item projection; keep this test on DC source locks.
		stack.enter_context(
			patch(
				"essdee_yrp.work_order_piece_tracking.rebuild_work_order_piece_tracking",
				return_value={},
			)
		)
		return stack

	def _run_concurrent_submits(self, fixture):
		barrier = threading.Barrier(2)
		results = []
		result_lock = threading.Lock()

		def submit(name):
			frappe.init(site="erp-migration-test.site")
			frappe.connect()
			frappe.set_user("Administrator")
			try:
				doc = frappe.get_doc("YRP Delivery Challan", name)
				# Establish the old repeatable-read snapshot before either submit.
				frappe.db.get_value(
					"YRP Work Order Deliverables",
					fixture.deliverable,
					"pending_quantity",
				)
				barrier.wait(timeout=10)
				doc.submit()
				commit_connection()
				outcome = (name, "submitted", "")
			except Exception as exc:
				frappe.db.rollback()
				outcome = (name, "failed", f"{exc}\n{traceback.format_exc()}")
			finally:
				frappe.destroy()
			with result_lock:
				results.append(outcome)

		with self._dc_patches():
			threads = [
				threading.Thread(target=submit, args=(name,), daemon=True)
				for name in fixture.delivery_challans
			]
			for thread in threads:
				thread.start()
			for thread in threads:
				thread.join(timeout=20)
			self.assertTrue(all(not thread.is_alive() for thread in threads), "DC submit deadlock")
		return results

	def test_concurrent_exact_dc_submits_use_post_lock_current_state(self):
		fixture = self._insert_fixture()
		try:
			results = self._run_concurrent_submits(fixture)
			submitted = [row for row in results if row[1] == "submitted"]
			failed = [row for row in results if row[1] == "failed"]
			self.assertEqual(len(submitted), 1, results)
			self.assertEqual(len(failed), 1, results)
			self.assertIn("exact source GRN row", failed[0][2])
			self.assertEqual(
				frappe.db.get_value(
					"YRP Work Order Deliverables",
					fixture.deliverable,
					"pending_quantity",
				),
				4,
			)
		finally:
			self._cleanup_fixture(fixture)

	def test_overlapping_exact_dc_submits_finish_without_deadlock(self):
		fixture = self._insert_fixture(quantities=(4, 4))
		try:
			results = self._run_concurrent_submits(fixture)
			self.assertEqual([row[1] for row in results].count("submitted"), 2, results)
			self.assertEqual(
				frappe.db.get_value(
					"YRP Work Order Deliverables",
					fixture.deliverable,
					"pending_quantity",
				),
				2,
			)
		finally:
			self._cleanup_fixture(fixture)

	def test_exact_dc_cancel_releases_bucket_for_next_dispatch(self):
		fixture = self._insert_fixture()
		first, second = fixture.delivery_challans
		try:
			with self._dc_patches():
				frappe.get_doc("YRP Delivery Challan", first).submit()
				commit_connection()
				with self.assertRaisesRegex(frappe.ValidationError, "exact source GRN row"):
					frappe.get_doc("YRP Delivery Challan", second).submit()
				frappe.db.rollback()
				frappe.get_doc("YRP Delivery Challan", first).cancel()
				commit_connection()
				frappe.get_doc("YRP Delivery Challan", second).submit()
				commit_connection()
			self.assertEqual(
				frappe.db.get_value(
					"YRP Work Order Deliverables",
					fixture.deliverable,
					"pending_quantity",
				),
				4,
			)
		finally:
			self._cleanup_fixture(fixture)

	def test_existing_keyed_dc_ignores_new_item_and_lot_work_orders(self):
		fixture = self._insert_fixture(quantities=(6,))
		target = frappe.get_doc("YRP Work Order", fixture.target_work_order)
		item_lot_work_order = frappe.copy_doc(target)
		item_lot_work_order.name = f"{target.name}-ITEM-LOT"
		item_lot_work_order.cloth_execution_version = 0
		item_lot_work_order.docstatus = 1
		item_lot_work_order.db_insert()
		consumed = frappe.copy_doc(target.deliverables[0])
		consumed.name = f"{fixture.deliverable}-ITEM-LOT"
		consumed.parent = item_lot_work_order.name
		consumed.source_grn = None
		consumed.source_grn_item = None
		consumed.additional_parameters = None
		consumed.pending_quantity = 0
		consumed.docstatus = 1
		consumed.db_insert()
		commit_connection()
		try:
			with self._dc_patches():
				frappe.get_doc("YRP Delivery Challan", fixture.delivery_challans[0]).submit()
				commit_connection()
			self.assertEqual(
				frappe.db.get_value("YRP Work Order Deliverables", fixture.deliverable, "pending_quantity"),
				4,
			)
		finally:
			frappe.db.rollback()
			frappe.db.delete("YRP Work Order Deliverables", {"name": consumed.name})
			frappe.db.delete("YRP Work Order", {"name": item_lot_work_order.name})
			commit_connection()
			self._cleanup_fixture(fixture)

	def test_source_grn_cancel_and_exact_dc_submit_serialize_on_the_lot(self):
		fixture = self._insert_fixture(quantities=(4,))
		barrier = threading.Barrier(2)
		results = []
		result_lock = threading.Lock()

		def record(outcome):
			with result_lock:
				results.append(outcome)

		def cancel_source():
			frappe.init(site="erp-migration-test.site")
			frappe.connect()
			frappe.set_user("Administrator")
			try:
				from essdee_yrp.overrides.goods_received_note import (
					_guard_source_grn_allocations,
					_lock_versioned_cloth_lot,
					_lock_work_order,
				)

				doc = frappe.get_doc("YRP Goods Received Note", fixture.source_grn)
				# Force the old snapshot before the shared Lot lock, as a Desk request can.
				frappe.db.get_value(
					"YRP Work Order Deliverables", fixture.deliverable, "pending_quantity"
				)
				barrier.wait(timeout=10)
				_lock_versioned_cloth_lot(doc, persisted=True)
				_lock_work_order(doc.against_id)
				_guard_source_grn_allocations(doc)
				frappe.db.set_value(
					"YRP Goods Received Note", doc.name, "docstatus", 2, update_modified=False
				)
				commit_connection()
				record(("cancel", "succeeded", ""))
			except Exception as exc:
				frappe.db.rollback()
				record(("cancel", "failed", f"{exc}\n{traceback.format_exc()}"))
			finally:
				frappe.destroy()

		def submit_dc():
			frappe.init(site="erp-migration-test.site")
			frappe.connect()
			frappe.set_user("Administrator")
			try:
				doc = frappe.get_doc("YRP Delivery Challan", fixture.delivery_challans[0])
				frappe.db.get_value(
					"YRP Work Order Deliverables", fixture.deliverable, "pending_quantity"
				)
				barrier.wait(timeout=10)
				doc.submit()
				commit_connection()
				record(("dc", "succeeded", ""))
			except Exception as exc:
				frappe.db.rollback()
				record(("dc", "failed", f"{exc}\n{traceback.format_exc()}"))
			finally:
				frappe.destroy()

		try:
			with self._dc_patches():
				threads = [
					threading.Thread(target=cancel_source, daemon=True),
					threading.Thread(target=submit_dc, daemon=True),
				]
				for thread in threads:
					thread.start()
				for thread in threads:
					thread.join(timeout=20)
				self.assertTrue(all(not thread.is_alive() for thread in threads), results)

			self.assertEqual([row[1] for row in results].count("succeeded"), 1, results)
			self.assertEqual([row[1] for row in results].count("failed"), 1, results)
			failed = next(row for row in results if row[1] == "failed")
			self.assertTrue(
				"consumed by downstream" in failed[2]
				or "source GRN row" in failed[2]
				or "no longer available" in failed[2],
				results,
			)
		finally:
			# Restore the direct test cancellation marker before shared cleanup.
			frappe.db.set_value(
				"YRP Goods Received Note", fixture.source_grn, "docstatus", 1, update_modified=False
			)
			commit_connection()
			self._cleanup_fixture(fixture)

	def test_concurrent_knitting_grns_rebuild_from_post_lock_current_receipts(self):
		fixture = self._insert_fixture(quantities=())
		suffix = frappe.generate_hash(length=6)
		grns = []
		items = []
		for index, quantity in enumerate((2, 3), 1):
			grn = frappe.new_doc("YRP Goods Received Note")
			grn.name = f"_Test Concurrent Knit GRN {suffix}-{index}"
			grn.against = "YRP Work Order"
			grn.against_id = fixture.source_work_order
			grn.to_warehouse = frappe.db.get_value(
				"YRP Goods Received Note", fixture.source_grn, "to_warehouse"
			)
			grn.db_insert()
			item = frappe.new_doc("YRP Goods Received Note Item")
			item.name = f"_Test Concurrent Knit GRNI {suffix}-{index}"
			item.parent = grn.name
			item.parenttype = "YRP Goods Received Note"
			item.parentfield = "items"
			item.item_variant, item.uom, item.stock_uom = frappe.db.get_value(
				"YRP Goods Received Note Item",
				fixture.source_item,
				["item_variant", "uom", "stock_uom"],
			)
			item.quantity = quantity
			item.stock_qty = quantity
			item.conversion_factor = 1
			item.ref_doctype = "YRP Work Order Receivables"
			item.ref_docname = fixture.receivable
			if item.meta.get_field("lot"):
				item.lot = fixture.lot
			if item.meta.get_field("received_type"):
				item.received_type = frappe.db.get_single_value(
					"YRP Stock Settings", "default_received_type"
				)
			item.db_insert()
			grns.append(grn.name)
			items.append(item.name)
		commit_connection()

		barrier = threading.Barrier(2)
		counts = []
		outcomes = []
		result_lock = threading.Lock()

		def rebuild(name):
			frappe.init(site="erp-migration-test.site")
			frappe.connect()
			frappe.set_user("Administrator")
			try:
				from essdee_yrp.fabric_substitution import _rebuild_lot_fabric_conversions
				from essdee_yrp.overrides.goods_received_note import _lock_versioned_cloth_lot

				doc = frappe.get_doc("YRP Goods Received Note", name)
				frappe.db.get_value("YRP Goods Received Note", fixture.source_grn, "docstatus")
				barrier.wait(timeout=10)
				_lock_versioned_cloth_lot(doc, persisted=True)
				frappe.db.set_value(
					"YRP Goods Received Note", name, "docstatus", 1, update_modified=False
				)
				_rebuild_lot_fabric_conversions(fixture.lot, already_locked=True)
				commit_connection()
				outcome = (name, "succeeded", "")
			except Exception as exc:
				frappe.db.rollback()
				outcome = (name, "failed", f"{exc}\n{traceback.format_exc()}")
			finally:
				frappe.destroy()
			with result_lock:
				outcomes.append(outcome)

		def capture(receipts, _process):
			with result_lock:
				counts.append(len(receipts))
			return []

		try:
			with (
				patch("essdee_yrp.fabric_substitution.build_conversion_rows", side_effect=capture),
				patch("essdee_yrp.fabric_substitution._replace_conversion_rows"),
			):
				threads = [threading.Thread(target=rebuild, args=(name,), daemon=True) for name in grns]
				for thread in threads:
					thread.start()
				for thread in threads:
					thread.join(timeout=20)
				self.assertTrue(all(not thread.is_alive() for thread in threads), outcomes)

			self.assertEqual([row[1] for row in outcomes], ["succeeded", "succeeded"])
			# The fixture already has one submitted receipt: first rebuild sees 2;
			# the waiter must current-read all 3 after acquiring the Lot.
			self.assertEqual(sorted(counts), [2, 3])
		finally:
			frappe.db.delete("YRP Goods Received Note Item", {"name": ["in", items]})
			frappe.db.delete("YRP Goods Received Note", {"name": ["in", grns]})
			commit_connection()
			self._cleanup_fixture(fixture)

	def test_concurrent_grn_pending_updates_use_post_lock_current_receivable(self):
		fixture = self._insert_fixture(quantities=())
		frappe.db.set_value(
			"YRP Work Order Receivables",
			fixture.receivable,
			"pending_quantity",
			10,
			update_modified=False,
		)
		commit_connection()
		barrier = threading.Barrier(2)
		outcomes = []
		result_lock = threading.Lock()

		def receive(quantity):
			frappe.init(site="erp-migration-test.site")
			frappe.connect()
			frappe.set_user("Administrator")
			try:
				from essdee_yrp.overrides.goods_received_note import (
					_get_current_locked_work_order,
					_lock_versioned_cloth_lot,
					_lock_work_order,
					_update_versioned_cloth_receivables,
				)

				doc = frappe.get_doc("YRP Goods Received Note", fixture.source_grn)
				doc.items[0].quantity = quantity
				# Freeze the old snapshot at 10 before either transaction takes the Lot.
				frappe.db.get_value(
					"YRP Work Order Receivables", fixture.receivable, "pending_quantity"
				)
				barrier.wait(timeout=10)
				_lock_versioned_cloth_lot(doc, persisted=True)
				_lock_work_order(doc.against_id)
				current = _get_current_locked_work_order(doc.against_id)
				_update_versioned_cloth_receivables(doc, current)
				commit_connection()
				outcome = (quantity, "succeeded", "")
			except Exception as exc:
				frappe.db.rollback()
				outcome = (quantity, "failed", f"{exc}\n{traceback.format_exc()}")
			finally:
				frappe.destroy()
			with result_lock:
				outcomes.append(outcome)

		try:
			threads = [threading.Thread(target=receive, args=(qty,), daemon=True) for qty in (4, 3)]
			for thread in threads:
				thread.start()
			for thread in threads:
				thread.join(timeout=20)
			self.assertTrue(all(not thread.is_alive() for thread in threads), outcomes)
			self.assertEqual([row[1] for row in outcomes], ["succeeded", "succeeded"])
			self.assertEqual(
				frappe.utils.flt(
					frappe.db.get_value(
						"YRP Work Order Receivables", fixture.receivable, "pending_quantity"
					)
				),
				3,
			)
		finally:
			self._cleanup_fixture(fixture)


class TestDeliveryChallanCustomization(FrappeTestCase):
	def test_exact_dc_lot_lock_uses_work_order_authority(self):
		doc = frappe._dict(
			doctype="YRP Delivery Challan",
			work_order="WO-EXACT-1",
			lot="LOT-FORGED",
		)

		with (
			patch.object(dc_hooks.frappe.db, "get_value", return_value="LOT-AUTHORITATIVE"),
			patch.object(dc_hooks.frappe.db, "sql") as sql,
		):
			locked = dc_hooks.lock_transaction_lots(doc)

		self.assertEqual(locked, "LOT-AUTHORITATIVE")
		self.assertEqual(doc.lot, "LOT-AUTHORITATIVE")
		self.assertEqual(sql.call_args.args[1], ("LOT-AUTHORITATIVE",))

	def test_exact_dc_submit_updates_the_locked_current_pending_counter(self):
		target = frappe._dict(
			name="WOD-EXACT-1",
			item_variant="CLOTH-ACTUAL-34",
			set_combination={},
			pending_quantity=6,
		)
		target.db_set = MagicMock()
		work_order = frappe._dict(deliverables=[target])
		work_order.set_status = MagicMock()
		work_order.db_set = MagicMock()
		doc = EssdeeDeliveryChallan(
			{
				"doctype": "YRP Delivery Challan",
				"work_order": "WO-EXACT-1",
				"items": [
					{
						"ref_doctype": "YRP Work Order Deliverables",
						"ref_docname": target.name,
						"item_variant": target.item_variant,
						"set_combination": {},
						"qty": 4,
						"delivered_quantity": 4,
					}
				],
			}
		)
		doc.flags.cloth_execution_locked_work_order = work_order

		doc.update_work_order_deliverables()

		self.assertEqual(target.pending_quantity, 2)
		target.db_set.assert_called_once_with("pending_quantity", 2.0, update_modified=False)

	def test_exact_dc_cancel_updates_the_locked_current_pending_counter(self):
		target = frappe._dict(
			name="WOD-EXACT-1",
			item_variant="CLOTH-ACTUAL-34",
			set_combination={},
			pending_quantity=2,
		)
		target.db_set = MagicMock()
		work_order = frappe._dict(deliverables=[target])
		work_order.set_status = MagicMock()
		work_order.db_set = MagicMock()
		doc = EssdeeDeliveryChallan(
			{
				"doctype": "YRP Delivery Challan",
				"work_order": "WO-EXACT-1",
				"items": [
					{
						"ref_doctype": "YRP Work Order Deliverables",
						"ref_docname": target.name,
						"item_variant": target.item_variant,
						"set_combination": {},
						"qty": 4,
						"delivered_quantity": 4,
					}
				],
			}
		)
		doc.flags.cloth_execution_locked_work_order = work_order

		doc.update_work_order_deliverables(cancel=True)

		self.assertEqual(target.pending_quantity, 6)
		target.db_set.assert_called_once_with("pending_quantity", 6.0, update_modified=False)

	def test_exact_dc_also_updates_correction_deliverables(self):
		work_order = frappe._dict(deliverables=[])
		doc = EssdeeDeliveryChallan({"doctype": "YRP Delivery Challan", "work_order": "WO-EXACT-1", "items": []})
		doc.flags.cloth_execution_locked_work_order = work_order
		for cancel in (False, True):
			with patch.object(EssdeeDeliveryChallan, "update_correction_deliverables") as update:
				doc.update_work_order_deliverables(cancel=cancel)
			update.assert_called_once_with(cancel=cancel)

	def test_exact_dc_validate_runs_after_all_base_validation(self):
		doc = EssdeeDeliveryChallan({"doctype": "YRP Delivery Challan"})
		events = []

		with (
			patch.object(
				DeliveryChallan,
				"validate",
				autospec=True,
				side_effect=lambda _doc: events.append("base"),
			),
			patch.object(
				dc_hooks,
				"validate_exact_source_limits",
				side_effect=lambda _doc: events.append("exact"),
			),
		):
			doc.validate()

		self.assertEqual(events, ["base", "exact"])

	def test_exact_dc_submit_locks_lot_before_base_lifecycle(self):
		doc = EssdeeDeliveryChallan(
			{"doctype": "YRP Delivery Challan", "work_order": "WO-EXACT-1"}
		)
		events = []

		with (
			patch.object(dc_hooks, "qualifies_cloth_transaction", return_value=True),
			patch.object(
				dc_hooks,
				"lock_transaction_lots",
				side_effect=lambda _doc: events.append("lot"),
			),
			patch.object(
				DeliveryChallan,
				"submit",
				autospec=True,
				side_effect=lambda target: events.append(
					"base" if target.flags.cloth_execution_lot_locked else "unlocked"
				),
			),
		):
			doc.submit()

		self.assertEqual(events, ["lot", "base"])

	def test_exact_dc_cancel_locks_lot_before_base_lifecycle(self):
		doc = EssdeeDeliveryChallan(
			{"doctype": "YRP Delivery Challan", "work_order": "WO-EXACT-1"}
		)
		events = []

		with (
			patch.object(dc_hooks, "qualifies_cloth_transaction", return_value=True),
			patch.object(
				dc_hooks,
				"lock_transaction_lots",
				side_effect=lambda _doc: events.append("lot"),
			),
			patch.object(
				DeliveryChallan,
				"cancel",
				autospec=True,
				side_effect=lambda target: events.append(
					"base" if target.flags.cloth_execution_lot_locked else "unlocked"
				),
			),
		):
			doc.cancel()

		self.assertEqual(events, ["lot", "base"])

	def test_exact_dc_before_submit_rejects_lifecycle_bypass(self):
		doc = EssdeeDeliveryChallan(
			{"doctype": "YRP Delivery Challan", "work_order": "WO-EXACT-1"}
		)

		with (
			patch.object(dc_hooks, "qualifies_cloth_transaction", return_value=True),
			self.assertRaisesRegex(frappe.ValidationError, "Lot lock"),
		):
			doc.before_submit()

	def test_unqualified_dc_submit_keeps_base_lifecycle_unchanged(self):
		doc = EssdeeDeliveryChallan(
			{"doctype": "YRP Delivery Challan", "work_order": "WO-LEGACY-1"}
		)

		with (
			patch.object(dc_hooks, "qualifies_cloth_transaction", return_value=False),
			patch.object(DeliveryChallan, "submit", autospec=True) as base_submit,
			patch.object(dc_hooks, "lock_transaction_lots") as lock_lots,
		):
			doc.submit()

		base_submit.assert_called_once_with(doc)
		lock_lots.assert_not_called()

	def test_dc_submit_and_cancel_hooks_rebuild_linked_cutting_plans(self):
		doc = frappe._dict(work_order="WO-CUTTING")
		plan = frappe._dict(name="CP-1")
		with (
			patch.object(frappe, "get_all", return_value=["CP-1"]),
			patch.object(frappe, "get_doc", return_value=plan),
			patch(
				"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.rebuild_received_cloth"
			) as rebuild,
		):
			sync_cutting_plan_received_cloth(doc)
		rebuild.assert_called_once_with(plan)

	def test_custom_return_matrix_uses_authoritative_base_endpoints(self):
		source = (Path(frappe.get_app_path("essdee_yrp")) / "public/js/delivery_challan.js").read_text(
			encoding="utf-8"
		)
		component = (
			Path(frappe.get_app_path("essdee_yrp")) / "public/js/DeliveryChallan/ReturnItemsMatrix.vue"
		).read_text(encoding="utf-8")
		self.assertIn("Return Whole Bundles", source)
		self.assertIn("get_return_delivery_items", source)
		self.assertIn("essdee_yrp.delivery_challan_hooks.create_return_grn", source)
		self.assertNotIn('fieldtype: "Table"', source)
		self.assertIn("returnable_quantity", component)
		self.assertIn("selectAll", component)

	def test_return_wrapper_preserves_base_validation(self):
		with patch(
			"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan.create_return_grn",
			return_value="GRN-RETURN-1",
		) as base_return:
			name = create_return_grn(
				"DC-1",
				[{"delivery_challan_item": "DCI-1", "return_quantity": 2}],
				"Accepted",
			)
		self.assertEqual(name, "GRN-RETURN-1")
		base_return.assert_called_once()

	def test_secondary_quantity_uses_the_base_inline_dc_matrix(self):
		app_path = Path(frappe.get_app_path("essdee_yrp"))
		source = (app_path / "public/js/delivery_challan.js").read_text(encoding="utf-8")
		plugins = (app_path / "public/js/vue_plugins.js").read_text(encoding="utf-8")
		base_editor = (
			Path(frappe.get_app_path("yrp")) / "public/js/WorkOrder/WorkOrderItemEditor.vue"
		).read_text(encoding="utf-8")
		base_matrix = (
			Path(frappe.get_app_path("yrp")) / "public/js/Stock/components/ItemDimensionFetch.vue"
		).read_text(encoding="utf-8")

		self.assertNotIn("mount_secondary_quantity_editor", source)
		self.assertNotIn("DeliverySecondaryQuantity", plugins)
		self.assertIn("name: 'secondary_qty'", base_editor)
		self.assertIn("inline_edit: true", base_editor)
		self.assertIn("on_inline_table_field_change", base_matrix)

	def test_manual_source_property_setter_is_packaged(self):
		name = "YRP Delivery Challan-from_location-fetch_from"
		fixture = frappe.parse_json(
			(Path(frappe.get_app_path("essdee_yrp")) / "fixtures" / "property_setter.json").read_text(
				encoding="utf-8"
			)
		)
		setter = next(row for row in fixture if row.get("name") == name)
		self.assertEqual(
			(
				setter["doc_type"],
				setter["field_name"],
				setter["property"],
				setter["value"],
			),
			("YRP Delivery Challan", "from_location", "fetch_from", ""),
		)
		property_fixture = next(row for row in hooks.fixtures if row["dt"] == "Property Setter")
		self.assertIn(name, property_fixture["filters"][0][2])

	def test_site_uses_essdee_delivery_challan_controller(self):
		self.assertIsInstance(frappe.new_doc("YRP Delivery Challan"), EssdeeDeliveryChallan)

	def test_same_location_and_warehouse_delivery_is_allowed(self):
		doc = EssdeeDeliveryChallan(
			{
				"doctype": "YRP Delivery Challan",
				"docstatus": 1,
				"from_location": "SAME-LOCATION",
				"supplier": "SAME-LOCATION",
				"from_warehouse": "SAME-WAREHOUSE",
				"to_warehouse": "SAME-WAREHOUSE",
				"items": [
					{
						"doctype": "YRP Delivery Challan Item",
						"item_variant": "SAME-WAREHOUSE-ITEM",
						"qty": 1,
					}
				],
			}
		)

		doc.validate_items()
		doc.compute_internal_unit()

		self.assertEqual(doc.is_internal_unit, 0)

		doc.items[0].item_variant = ""
		with self.assertRaisesRegex(frappe.ValidationError, "Item Variant is required"):
			doc.validate_items()

		doc.items[0].item_variant = "SAME-WAREHOUSE-ITEM"
		doc.items[0].qty = 0
		with self.assertRaisesRegex(frappe.ValidationError, "Qty must be greater than zero"):
			doc.validate_items()

	def test_same_warehouse_delivery_builds_balanced_stock_legs(self):
		doc = EssdeeDeliveryChallan(
			{
				"doctype": "YRP Delivery Challan",
				"name": "DC-SAME-WAREHOUSE-1",
				"posting_date": "2026-08-28",
				"posting_time": "12:00:00",
				"from_warehouse": "SAME-WAREHOUSE",
				"to_warehouse": "SAME-WAREHOUSE",
				"items": [
					{
						"doctype": "YRP Delivery Challan Item",
						"item_variant": "SAME-WAREHOUSE-ITEM",
						"uom": "Nos",
						"stock_uom": "Nos",
						"qty": 5,
						"stock_qty": 5,
						"rate": 12.5,
						"valuation_rate": 12.5,
					}
				],
			}
		)

		with (
			patch("yrp.stock.dimensions.get_dimension_fieldnames", return_value=[]),
			patch("yrp.stock.stock_ledger.make_sl_entries") as make_sl_entries,
		):
			doc.make_stock_ledger_entries()

		entries = make_sl_entries.call_args.args[0]
		self.assertEqual(len(entries), 2)
		self.assertEqual([row["warehouse"] for row in entries], ["SAME-WAREHOUSE"] * 2)
		self.assertEqual([row["qty"] for row in entries], [-5, 5])
		self.assertEqual(
			[row["_transfer_role"] for row in entries],
			["outgoing", "incoming"],
		)
		self.assertEqual(entries[0]["_transfer_key"], entries[1]["_transfer_key"])
		make_sl_entries.assert_called_once_with(entries, cancel=False)

	def test_same_location_delivery_updates_work_order_and_cutting_plan(self):
		doc = EssdeeDeliveryChallan(
			{
				"doctype": "YRP Delivery Challan",
				"work_order": "WO-SAME-LOCATION",
				"from_location": "MACHINE-CUTTING",
				"supplier": "MACHINE-CUTTING",
				"from_warehouse": "MACHINE-CUTTING-WAREHOUSE",
				"to_warehouse": "MACHINE-CUTTING-WAREHOUSE",
				"items": [
					{
						"doctype": "YRP Delivery Challan Item",
						"item_variant": "CUTTING-CLOTH",
						"qty": 4,
						"delivered_quantity": 4,
					}
				],
			}
		)
		doc.compute_internal_unit()
		self.assertEqual(doc.is_internal_unit, 0)

		deliverable = frappe._dict(pending_quantity=10)
		deliverable.db_set = MagicMock()
		work_order = frappe._dict(deliverables=[deliverable])
		with (
			patch(
				"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan.frappe.get_doc",
				return_value=work_order,
			),
			patch(
				"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan._find_matching_row",
				return_value=deliverable,
			),
			patch("yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan._update_work_order_status"),
		):
			doc.update_work_order_deliverables()

		deliverable.db_set.assert_called_once_with("pending_quantity", 6.0, update_modified=False)

		cloth_row = frappe._dict(
			cloth_item_variant="CUTTING-CLOTH",
			weight=0,
			used_weight=1.5,
		)
		cutting_plan = MagicMock()
		cutting_plan.work_order = doc.work_order
		cutting_plan.cutting_plan_cloth_details = [cloth_row]
		with (
			patch(
				"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan._get_submitted_cutting_plan",
				return_value=cutting_plan,
			),
			patch(
				"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.frappe.get_all",
				return_value=["DC-SAME-LOCATION"],
			),
			patch(
				"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.frappe.get_value",
				return_value=(
					doc.is_internal_unit,
					doc.from_location,
					doc.supplier,
				),
			),
			patch(
				"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.frappe.get_doc",
				return_value=doc,
			),
		):
			fetch_received_cloth("CP-SAME-LOCATION")

		self.assertEqual(cloth_row.weight, 4)
		self.assertEqual(cloth_row.balance_weight, 2.5)
		cutting_plan.save.assert_called_once_with(ignore_permissions=True)

	def test_desk_clears_source_when_work_order_changes(self):
		source = (
			Path(frappe.get_app_path("essdee_yrp")) / "public" / "js" / "delivery_challan.js"
		).read_text(encoding="utf-8")

		self.assertIn("work_order(frm)", source)
		self.assertIn('from_location: ""', source)
		self.assertIn('from_warehouse: ""', source)

	def test_work_order_defaults_cannot_refill_manual_source_fields(self):
		doc = EssdeeDeliveryChallan({"doctype": "YRP Delivery Challan"})

		def apply_base_defaults(target):
			target.from_location = target.from_location or "WORK-ORDER-DELIVERY-LOCATION"
			target.from_warehouse = target.from_warehouse or "WORK-ORDER-DELIVERY-WAREHOUSE"

		for from_location, from_warehouse in (
			("", ""),
			("SELECTED-LOCATION", ""),
			("SELECTED-LOCATION", "SELECTED-WAREHOUSE"),
		):
			with self.subTest(
				from_location=from_location,
				from_warehouse=from_warehouse,
			):
				doc.from_location = from_location
				doc.from_warehouse = from_warehouse
				with patch.object(
					DeliveryChallan,
					"set_missing_values",
					autospec=True,
					side_effect=apply_base_defaults,
				):
					doc.set_missing_values()

				self.assertEqual(doc.from_location, from_location)
				self.assertEqual(doc.from_warehouse, from_warehouse)

	def test_specialized_service_can_resolve_its_explicit_source_warehouse(self):
		doc = EssdeeDeliveryChallan(
			{
				"doctype": "YRP Delivery Challan",
				"from_finishing": 1,
				"from_location": "FINISHING-LOCATION",
			}
		)

		def apply_base_defaults(target):
			target.from_warehouse = "FINISHING-WAREHOUSE"

		with patch.object(
			DeliveryChallan,
			"set_missing_values",
			autospec=True,
			side_effect=apply_base_defaults,
		):
			doc.set_missing_values()

		self.assertEqual(doc.from_location, "FINISHING-LOCATION")
		self.assertEqual(doc.from_warehouse, "FINISHING-WAREHOUSE")

	def test_production_api_fields_are_essdee_custom_fields(self):
		meta = frappe.get_meta("YRP Delivery Challan", cached=False)
		expected = {
			"actual_date": ("Date", None),
			"additional_goods_value": ("Currency", None),
			"allow_non_bundle": ("Check", None),
			"cut_panel_movement": ("Link", "SD YRP Cut Panel Movement"),
			"from_address": ("Link", "Address"),
			"from_address_details": ("Small Text", None),
			"from_finishing": ("Check", None),
			"from_location_name": ("Data", None),
			"includes_packing": ("Check", None),
			"letter_head": ("Link", "Letter Head"),
			"loose_piece_dc": ("Check", None),
			"pack_piece_dc": ("Check", None),
			"supplier_address": ("Link", "Address"),
			"supplier_address_details": ("Small Text", None),
			"supplier_name": ("Data", None),
		}

		for fieldname, definition in expected.items():
			with self.subTest(fieldname=fieldname):
				field = meta.get_field(fieldname)
				self.assertIsNotNone(field)
				self.assertEqual((field.fieldtype, field.options), definition)
				self.assertTrue(
					frappe.db.exists(
						"Custom Field",
						{
							"dt": "YRP Delivery Challan",
							"fieldname": fieldname,
							"module": "Essdee YRP",
						},
					)
				)

	def test_approved_field_attributes(self):
		meta = frappe.get_meta("YRP Delivery Challan", cached=False)

		from_location = meta.get_field("from_location")
		self.assertEqual(from_location.reqd, 1)
		self.assertFalse(from_location.read_only)
		self.assertFalse(from_location.fetch_from)
		self.assertTrue(frappe.db.exists("Property Setter", "YRP Delivery Challan-from_location-fetch_from"))
		self.assertEqual(meta.get_field("is_internal_unit").read_only, 1)
		self.assertFalse(meta.get_field("is_internal_unit").fetch_from)
		self.assertEqual(meta.get_field("is_rework").read_only, 1)
		self.assertEqual(meta.get_field("is_rework").fetch_from, "work_order.is_rework")

		lot = meta.get_field("lot")
		self.assertEqual(
			(lot.reqd, lot.read_only, lot.fetch_from, lot.fetch_if_empty),
			(1, 0, None, 0),
		)

		ste_transferred = meta.get_field("ste_transferred")
		self.assertEqual(ste_transferred.depends_on, "eval: doc.is_internal_unit")
		self.assertEqual(str(ste_transferred.precision), "9")
		self.assertEqual(
			meta.get_field("transfer_complete").depends_on,
			"eval: doc.is_internal_unit",
		)
		self.assertEqual(meta.get_field("vehicle_no").allow_on_submit, 1)

	def test_better_base_attributes_are_preserved(self):
		parent = frappe.get_meta("YRP Delivery Challan", cached=False)
		child = frappe.get_meta("YRP Delivery Challan Item", cached=False)

		self.assertEqual(parent.get_field("naming_series").options, "DC-.YYYY.-")
		self.assertEqual(parent.get_field("comments").fieldtype, "Small Text")
		self.assertEqual(parent.get_field("supplier").fetch_from, "to_warehouse.supplier")
		self.assertEqual(str(parent.get_field("total_delivered_qty").precision), "9")
		self.assertEqual(str(child.get_field("pending_quantity").precision), "9")
		self.assertEqual(str(child.get_field("secondary_qty").precision), "3")

	def test_work_order_context_is_enforced_server_side(self):
		doc = frappe.new_doc("YRP Delivery Challan")
		doc.work_order = "TEST-WO"
		doc.is_internal_unit = 0
		# Warm the real metadata before patching Database.get_value. Meta loading
		# itself uses that method and must not receive the test Work Order row.
		frappe.get_meta("YRP Work Order")

		with patch(
			"essdee_yrp.delivery_challan_hooks.frappe.db.get_value",
			return_value=frappe._dict(
				is_internal_unit=1,
				is_rework=1,
				lot="LOT-001",
				includes_packing=1,
			),
		):
			before_validate(doc)

		# Transaction routing is computed by base Delivery Challan from both
		# endpoints; the Work Order's supplier-only flag must not overwrite it.
		self.assertEqual(doc.is_internal_unit, 0)
		self.assertEqual(doc.is_rework, 1)
		self.assertEqual(doc.lot, "LOT-001")
		self.assertEqual(doc.includes_packing, 1)

	def test_cutting_dc_sizes_share_one_logical_row(self):
		variants = {
			"BOTTOM-LEFT-45": frappe._dict(
				name="BOTTOM-LEFT-45",
				variant_of="Maze Capri Set R.N.S",
				attributes=[
					frappe._dict(attribute="Stage", attribute_value="Cut"),
					frappe._dict(attribute="Panel", attribute_value="Bottom Front Left"),
					frappe._dict(attribute="Colour", attribute_value="Dark Grey"),
					frappe._dict(attribute="Size", attribute_value="45 cm"),
				],
			),
			"BOTTOM-LEFT-50": frappe._dict(
				name="BOTTOM-LEFT-50",
				variant_of="Maze Capri Set R.N.S",
				attributes=[
					frappe._dict(attribute="Stage", attribute_value="Cut"),
					frappe._dict(attribute="Panel", attribute_value="Bottom Front Left"),
					frappe._dict(attribute="Colour", attribute_value="Dark Grey"),
					frappe._dict(attribute="Size", attribute_value="50 cm"),
				],
			),
		}
		item = frappe._dict(name="Maze Capri Set R.N.S", primary_attribute="Size")

		def get_cached_doc(doctype, name):
			self.assertEqual(doctype, "Item")
			return variants.get(name, item)

		rows = [
			frappe._dict(
				item_variant=variant,
				lot="C0826-57",
				received_type="Accepted",
				set_combination={"major_part": "Bottom", "major_colour": "Dark Grey"},
			)
			for variant in variants
		]
		with (
			patch(
				"essdee_yrp.item_matrix.frappe.get_cached_doc",
				side_effect=get_cached_doc,
			),
			patch(
				"essdee_yrp.item_matrix.get_dimension_fieldnames",
				return_value=["lot", "received_type"],
			),
		):
			normalized = normalize_item_matrix_row_indexes(rows)

		self.assertEqual(len({row.row_index for row in normalized}), 1)

	def test_cpm_display_indexes_replace_work_order_indexes(self):
		source_rows = [
			{
				"item_variant": variant,
				"qty": 10,
				"row_index": source_index,
				"table_index": source_index,
				"conversion_factor": 1,
				"set_combination": {},
			}
			for variant, source_index in (("BOTTOM-LEFT-45", 11), ("BOTTOM-LEFT-50", 12))
		]
		movement_rows = [
			frappe._dict(
				item_variant=variant,
				qty=qty,
				row_index=3,
				table_index=2,
				set_combination={},
			)
			for variant, qty in (("BOTTOM-LEFT-45", 12), ("BOTTOM-LEFT-50", 18))
		]

		overlaid = _overlay_source_rows(
			source_rows,
			movement_rows,
			target_doctype="YRP Delivery Challan",
		)

		self.assertEqual([row.qty for row in overlaid], [12, 18])
		self.assertEqual({row.row_index for row in overlaid}, {3})
		self.assertEqual({row.table_index for row in overlaid}, {2})


class TestDeliveryChallanItemDetailsOnload(FrappeTestCase):
	"""A cut-panel DC groups its matrix once, without the base grouping or the draft excess adapter."""

	def onload(self, **fields):
		doc = EssdeeDeliveryChallan(
			{"doctype": "YRP Delivery Challan", "docstatus": 0, "items": [{"item_variant": "V-S", "qty": 2}], **fields}
		)
		grouped = [{"items": [{"values": {"S": {"qty": 2, "pending_quantity": 0}}}]}]
		with (
			patch(
				"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan.DeliveryChallan.get_item_details_for_ui",
				return_value=grouped,
			) as base,
			patch("essdee_yrp.secondary_uom.editor.group_items_for_ui", return_value=grouped) as group,
			patch("essdee_yrp.item_matrix.normalize_item_matrix_row_indexes", side_effect=lambda rows: rows),
			patch("essdee_yrp.print_helpers.get_dc_grn_letter_head", return_value="LH"),
		):
			doc.run_method("onload")
		return doc, base.call_count, group.call_count

	def test_cut_panel_dc_groups_once_without_excess_adapter(self):
		doc, base_calls, group_calls = self.onload(cut_panel_movement="CPM-1")

		self.assertEqual((base_calls, group_calls), (0, 1))
		self.assertEqual(doc.get_onload("item_details")[0]["items"][0]["values"]["S"]["pending_quantity"], 0)
		self.assertEqual(doc.letter_head, "LH")

	def test_plain_draft_dc_groups_with_secondary_quantities_and_excess_adapter(self):
		doc, base_calls, group_calls = self.onload()

		self.assertEqual((base_calls, group_calls), (0, 1))
		self.assertIsNone(doc.get_onload("item_details")[0]["items"][0]["values"]["S"]["pending_quantity"])
		self.assertEqual(doc.letter_head, "LH")

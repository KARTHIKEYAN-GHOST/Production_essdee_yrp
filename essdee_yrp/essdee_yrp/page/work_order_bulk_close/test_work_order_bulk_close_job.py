from unittest import TestCase
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase
from yrp.stock.utils import get_conversion_factor, get_stock_balance
from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _get_warehouse_for_supplier
from yrp.yrp.doctype.yrp_purchase_invoice.test_yrp_purchase_invoice import (
	_work_order_for_invoice,
	_work_order_grn,
)
from yrp.yrp.doctype.yrp_work_order.yrp_work_order import _stock_dimension_values

from essdee_yrp.essdee_yrp.page.work_order_bulk_close import work_order_bulk_close as endpoint


class TestBulkCloseEnqueueAndJob(TestCase):
	def test_close_work_orders_enqueues_long_background_job_without_live_closing(self):
		with (
			patch.object(frappe, "has_permission"),
			patch.object(endpoint.frappe, "enqueue", return_value=MagicMock(id="job-1")) as enqueue,
			patch.object(endpoint, "close_work_order") as close_live,
		):
			result = endpoint.close_work_orders(
				["WO-1", "WO-2", "WO-3"],
				close_reason="Others",
				close_other_reason="Stopped",
				close_remarks="Batch close",
			)

		close_live.assert_not_called()
		enqueue.assert_called_once()
		args, kwargs = enqueue.call_args
		self.assertEqual(args[0], endpoint.run_bulk_close_work_orders)
		self.assertEqual(kwargs["queue"], "long")
		self.assertGreaterEqual(kwargs["timeout"], 4 * 60 * 60)
		self.assertTrue(kwargs["deduplicate"])
		self.assertTrue(kwargs["job_id"])
		self.assertEqual(kwargs["work_orders"], ["WO-1", "WO-2", "WO-3"])
		self.assertEqual(kwargs["close_reason"], "Others")
		self.assertEqual(kwargs["close_other_reason"], "Stopped")
		self.assertEqual(kwargs["close_remarks"], "Batch close")
		self.assertTrue(result["queued"])
		self.assertFalse(result["already_queued"])
		self.assertEqual(result["count"], 3)
		self.assertIn("Closing 3 Work Orders in the background", result["message"])

	def test_close_work_orders_deduplicates_identical_double_click(self):
		job_ids = []

		def capture_enqueue(*args, **kwargs):
			job_ids.append(kwargs["job_id"])
			return None if len(job_ids) > 1 else MagicMock(id=kwargs["job_id"])

		with (
			patch.object(frappe, "has_permission"),
			patch.object(endpoint.frappe, "enqueue", side_effect=capture_enqueue),
		):
			first = endpoint.close_work_orders(["WO-2", "WO-1"], close_reason="NA")
			second = endpoint.close_work_orders(["WO-1", "WO-2"], close_reason="NA")

		self.assertEqual(job_ids[0], job_ids[1])
		self.assertFalse(first["already_queued"])
		self.assertTrue(second["already_queued"])
		self.assertIn("background", second["message"].lower())

	def test_close_work_orders_validates_reason_and_selection_before_enqueue(self):
		with (
			patch.object(frappe, "has_permission"),
			patch.object(endpoint.frappe, "enqueue") as enqueue,
		):
			with self.assertRaises(frappe.ValidationError):
				endpoint.close_work_orders([], close_reason="NA")
			with self.assertRaises(frappe.ValidationError):
				endpoint.close_work_orders(["WO-1"], close_reason="")
			with self.assertRaises(frappe.ValidationError):
				endpoint.close_work_orders(["WO-1"], close_reason="Others", close_other_reason="")
		enqueue.assert_not_called()

	def test_approve_close_requests_enqueues_long_background_job_without_live_closing(self):
		with (
			patch.object(endpoint, "_is_wo_close_manager", return_value=True),
			patch.object(endpoint.frappe, "enqueue", return_value=MagicMock(id="job-approve")) as enqueue,
			patch.object(endpoint, "close_work_order") as close_live,
		):
			result = endpoint.approve_close_requests(["WO-1", "WO-2"])

		close_live.assert_not_called()
		enqueue.assert_called_once()
		args, kwargs = enqueue.call_args
		self.assertEqual(args[0], endpoint.run_approve_close_requests)
		self.assertEqual(kwargs["queue"], "long")
		self.assertGreaterEqual(kwargs["timeout"], 4 * 60 * 60)
		self.assertTrue(kwargs["deduplicate"])
		self.assertTrue(kwargs["job_id"])
		self.assertEqual(kwargs["work_orders"], ["WO-1", "WO-2"])
		self.assertTrue(result["queued"])
		self.assertEqual(result["count"], 2)
		self.assertIn("background", result["message"].lower())

	def test_console_helper_is_plain_non_whitelisted_and_supports_enqueue_option(self):
		self.assertNotIn(endpoint.run_bulk_close_work_orders, frappe.whitelisted)
		self.assertNotIn(endpoint.run_approve_close_requests, frappe.whitelisted)

		with patch.object(endpoint.frappe, "enqueue", return_value=MagicMock(id="console-job")) as enqueue:
			queued = endpoint.run_bulk_close_work_orders(
				["WO-10", "WO-11"],
				close_reason="NA",
				close_remarks="Console batch",
				user="manager@example.com",
				enqueue=True,
			)

		enqueue.assert_called_once()
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		self.assertEqual(enqueue.call_args.kwargs["user"], "manager@example.com")
		self.assertTrue(queued["queued"])

	def test_job_closes_good_orders_commits_independently_skips_failing_and_notifies(self):
		good_doc = MagicMock(docstatus=1, open_status="Open")
		bad_doc = MagicMock(docstatus=1, open_status="Open")
		effects = [
			{"status": "Close"},
			frappe.ValidationError("<b>DC-1</b> is not completed"),
			{"status": "Close"},
		]
		notification_doc = MagicMock()
		notification_doc.name = "NOTIF-1"

		with (
			patch.object(frappe.db, "savepoint") as savepoint,
			patch.object(frappe.db, "rollback") as rollback,
			patch.object(frappe.db, "commit") as commit,
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(frappe, "get_doc", side_effect=[good_doc, bad_doc, good_doc]),
			patch.object(frappe, "new_doc", return_value=notification_doc) as new_doc,
			patch.object(endpoint, "close_work_order", side_effect=effects),
			patch.object(frappe, "clear_messages"),
			patch.object(frappe, "publish_realtime") as publish_realtime,
		):
			result = endpoint.run_bulk_close_work_orders(
				["WO-1", "WO-2", "WO-3"],
				close_reason="NA",
				user="planner@example.com",
				commit_each=True,
			)

		self.assertEqual([row["work_order"] for row in result["results"]], ["WO-1", "WO-3"])
		self.assertEqual(result["failed"], [{"work_order": "WO-2", "error": "DC-1 is not completed"}])
		self.assertEqual(result["summary"], "Closed 2 of 3; 1 skipped.")

		# Per-WO savepoint + commit for good WOs, savepoint rollback ONLY for the failing WO
		self.assertEqual(savepoint.call_count, 3)
		rollback.assert_called_once_with(save_point="work_order_bulk_close_2")
		# 2 commits for the 2 closed WOs + 1 commit for Notification Log
		self.assertEqual(commit.call_count, 3)

		# Notification Log created for the user who started it
		new_doc.assert_called_once_with("Notification Log")
		self.assertEqual(notification_doc.for_user, "planner@example.com")
		self.assertIn("Closed 2 of 3; 1 skipped.", notification_doc.subject)
		self.assertIn("WO-2", notification_doc.email_content)
		self.assertIn("DC-1 is not completed", notification_doc.email_content)
		notification_doc.insert.assert_called_once_with(ignore_permissions=True)

		# Realtime msgprint + completion event sent to the starting user
		events = {call.args[0]: call for call in publish_realtime.call_args_list}
		self.assertIn("msgprint", events)
		self.assertIn(endpoint.BULK_CLOSE_DONE_EVENT, events)
		self.assertEqual(events["msgprint"].kwargs["user"], "planner@example.com")
		self.assertIn("Closed 2 of 3; 1 skipped.", events["msgprint"].args[1]["message"])
		self.assertIn("WO-2", events["msgprint"].args[1]["message"])
		done_payload = events[endpoint.BULK_CLOSE_DONE_EVENT].args[1]
		self.assertEqual(done_payload["summary"], "Closed 2 of 3; 1 skipped.")
		self.assertEqual(done_payload["closed"], ["WO-1", "WO-3"])
		self.assertEqual(done_payload["failed"], [{"work_order": "WO-2", "error": "DC-1 is not completed"}])


class TestBulkCloseJobLive(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def _keep_one_supplier_warehouse(self, supplier):
		warehouses = frappe.get_all("Warehouse", filters={"supplier": supplier, "disabled": 0}, pluck="name")
		for warehouse in warehouses[1:]:
			frappe.db.set_value("Warehouse", warehouse, "disabled", 1)

	def _closable_work_order(self):
		work_order = _work_order_for_invoice(qty=5)
		row = work_order.deliverables[0]
		self._keep_one_supplier_warehouse(work_order.supplier)
		warehouse = _get_warehouse_for_supplier(work_order.supplier)
		dimensions = _stock_dimension_values(work_order, row)
		stock_uom = get_conversion_factor(row.item_variant, row.uom).get("stock_uom") or row.uom
		receipt = frappe.new_doc("YRP Stock Entry")
		receipt.update({"purpose": "Material Receipt", "to_warehouse": warehouse})
		receipt.append(
			"items", {"item": row.item_variant, "qty": 3, "uom": stock_uom, "rate": 7, **dimensions}
		)
		receipt.insert(ignore_permissions=True)
		receipt.submit()
		frappe.db.set_value("YRP Work Order Deliverables", row.name, "pending_quantity", 2)
		_work_order_grn(work_order, qty=3)
		work_order.reload()
		return work_order, {"item": row.item_variant, "warehouse": warehouse, "dimensions": dimensions}

	def _balance(self, bucket):
		return frappe.utils.flt(
			get_stock_balance(bucket["item"], bucket["warehouse"], **bucket["dimensions"])
		)

	def test_live_job_closes_valid_orders_skips_unclosable_and_logs_notification(self):
		good_1, bucket_1 = self._closable_work_order()
		bad_wo, _bucket_bad = self._closable_work_order()
		good_2, bucket_2 = self._closable_work_order()

		# Disable all active warehouses for bad_wo's supplier so closing bad_wo fails validation.
		for wh in frappe.get_all("Warehouse", filters={"supplier": bad_wo.supplier, "disabled": 0}, pluck="name"):
			frappe.db.set_value("Warehouse", wh, "disabled", 1)

		opening_1 = self._balance(bucket_1)
		opening_2 = self._balance(bucket_2)

		with patch.object(frappe, "publish_realtime") as publish_realtime:
			result = endpoint.run_bulk_close_work_orders(
				[good_1.name, bad_wo.name, good_2.name],
				close_reason="NA",
				close_remarks="Live batch test",
				user="Administrator",
			)

		self.assertEqual([row["work_order"] for row in result["results"]], [good_1.name, good_2.name])
		self.assertEqual([row["work_order"] for row in result["failed"]], [bad_wo.name])
		self.assertIn("No active Warehouse found", result["failed"][0]["error"])
		self.assertEqual(result["summary"], "Closed 2 of 3; 1 skipped.")

		# Good WOs closed in DB with leftover stock written off; bad WO still Open.
		self.assertEqual(frappe.db.get_value("YRP Work Order", good_1.name, "open_status"), "Close")
		self.assertEqual(frappe.db.get_value("YRP Work Order", good_2.name, "open_status"), "Close")
		self.assertEqual(frappe.db.get_value("YRP Work Order", bad_wo.name, "open_status"), "Open")
		self.assertAlmostEqual(self._balance(bucket_1), opening_1 - 3)
		self.assertAlmostEqual(self._balance(bucket_2), opening_2 - 3)

		# Notification Log exists for Administrator with summary and skipped WO reason.
		notif = frappe.get_all(
			"Notification Log",
			filters={"for_user": "Administrator", "subject": ["like", "%Closed 2 of 3; 1 skipped.%"]},
			fields=["name", "subject", "email_content", "description"],
			order_by="creation desc",
			limit=1,
		)
		self.assertTrue(notif, "Expected a Notification Log entry for Administrator")
		self.assertIn(bad_wo.name, notif[0].email_content or "")
		self.assertIn("No active Warehouse found", notif[0].email_content or "")

		# Realtime notifications were emitted.
		events = [call.args[0] for call in publish_realtime.call_args_list]
		self.assertIn("msgprint", events)
		self.assertIn(endpoint.BULK_CLOSE_DONE_EVENT, events)

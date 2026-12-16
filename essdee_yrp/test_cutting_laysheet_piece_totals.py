from types import SimpleNamespace
from unittest import TestCase

from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet.sd_yrp_cutting_laysheet import (
	SDYRPCuttingLaySheet,
)


def laysheet(total_pieces, is_manual_entry=0, bundles=()):
	return SimpleNamespace(
		is_manual_entry=is_manual_entry,
		total_no_of_pieces=total_pieces,
		total_used_weight=0,
		piece_weight=0,
		cutting_laysheet_bundles=[SimpleNamespace(quantity=qty) for qty in bundles],
	)


class TestCuttingLaySheetPieceTotals(TestCase):
	def test_marker_lay_recomputes_pieces_after_ply_edit(self):
		doc = laysheet(total_pieces=125)
		SDYRPCuttingLaySheet.set_piece_totals(doc, total_bits=10, ratio_sum=25, used_weight=29.325)
		self.assertEqual(doc.total_no_of_pieces, 250)
		self.assertEqual(doc.total_used_weight, 29.325)
		self.assertAlmostEqual(doc.piece_weight, 29.325 / 250)

	def test_manual_lay_counts_bundle_pieces(self):
		doc = laysheet(total_pieces=0, is_manual_entry=1, bundles=(30, 20))
		SDYRPCuttingLaySheet.set_piece_totals(doc, total_bits=0, ratio_sum=0, used_weight=10)
		self.assertEqual(doc.total_no_of_pieces, 50)
		self.assertAlmostEqual(doc.piece_weight, 0.2)

	def test_lay_without_pieces_clears_old_piece_weight(self):
		doc = laysheet(total_pieces=250)
		doc.piece_weight = 0.1173
		SDYRPCuttingLaySheet.set_piece_totals(doc, total_bits=0, ratio_sum=25, used_weight=29.325)
		self.assertEqual((doc.total_no_of_pieces, doc.piece_weight), (0, 0))


class TestLaySheetRevertGuard(TestCase):
	def test_bundles_moved_by_any_later_voucher_block_revert(self):
		from unittest.mock import patch

		import frappe

		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet.sd_yrp_cutting_laysheet import (
			has_moved_bundles,
		)

		with patch.object(frappe.db, "sql", return_value=[("CBML-LATER",)]) as sql:
			self.assertTrue(has_moved_bundles("CLS-1"))
		query, values = sql.call_args.args
		self.assertIn("transformed = 1", query)
		self.assertIn("own.is_collapsed = 1", query)
		self.assertEqual(values, {"laysheet": "CLS-1"})
		with patch.object(frappe.db, "sql", return_value=[]):
			self.assertFalse(has_moved_bundles("CLS-1"))

	def test_cancel_is_blocked_after_bundles_moved(self):
		from unittest.mock import MagicMock, patch

		import frappe

		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet import sd_yrp_cutting_laysheet as module

		doc = MagicMock(status="Label Printed", goods_received_note="GRN-1")
		with (
			patch.object(frappe, "get_doc", return_value=doc),
			patch.object(frappe, "get_roles", return_value=["System Manager"]),
			patch.object(module, "_lock_cutting_laysheet"),
			patch.object(module, "has_moved_bundles", return_value=True),
			patch.object(module, "update_cloth_stock") as update_cloth_stock,
			self.assertRaisesRegex(frappe.ValidationError, "moved"),
		):
			module.cancel_laysheet("CLS-1")
		update_cloth_stock.assert_not_called()


class TestLaySheetCancelRecalculation(TestCase):
	def test_cancelled_status_is_saved_before_the_plan_recalculates(self):
		from unittest.mock import MagicMock, patch

		import frappe

		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet import sd_yrp_cutting_laysheet as module
		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan import sd_yrp_cutting_plan as plan_module

		doc = MagicMock(status="Label Printed", goods_received_note=None, cutting_plan="CP-1")
		calls = []
		with (
			patch.object(frappe, "get_doc", return_value=doc),
			patch.object(frappe, "get_roles", return_value=["System Manager"]),
			patch.object(module, "_lock_cutting_laysheet"),
			patch.object(module, "has_moved_bundles", return_value=False),
			patch.object(
				module,
				"_save_laysheet_terminal_transition",
				side_effect=lambda d: calls.append(("save", d.status)),
			),
			patch.object(
				plan_module, "calculate_laysheets", side_effect=lambda cp: calls.append(("calc", cp))
			),
			patch.object(
				module, "update_cutting_plan_dates", side_effect=lambda cp: calls.append(("dates", cp))
			),
		):
			module.cancel_laysheet("CLS-1")
		self.assertEqual(calls, [("save", "Cancelled"), ("calc", "CP-1"), ("dates", "CP-1")])

	def test_cancelling_non_label_printed_laysheet_skips_plan_recalculation(self):
		from unittest.mock import MagicMock, patch

		import frappe

		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet import sd_yrp_cutting_laysheet as module
		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan import sd_yrp_cutting_plan as plan_module

		for previous_status in ("Started", "Completed", "Bundles Generated", "Approval Pending"):
			with self.subTest(previous_status=previous_status):
				doc = MagicMock(
					status=previous_status,
					goods_received_note=None,
					cutting_plan="CP-1",
					cutting_order=None,
				)
				with (
					patch.object(frappe, "get_doc", return_value=doc),
					patch.object(frappe, "get_roles", return_value=["System Manager"]),
					patch.object(module, "_lock_cutting_laysheet"),
					patch.object(module, "has_moved_bundles", return_value=False),
					patch.object(module, "_save_laysheet_terminal_transition") as save_transition,
					patch.object(plan_module, "calculate_laysheets") as calc_plan,
					patch.object(module, "update_cutting_plan_dates") as update_dates,
				):
					module.cancel_laysheet("CLS-1")
				self.assertEqual(doc.status, "Cancelled")
				save_transition.assert_called_once_with(doc)
				calc_plan.assert_not_called()
				update_dates.assert_not_called()

	def test_cancelling_cutting_order_laysheet_recalculates_only_when_label_printed(self):
		from unittest.mock import MagicMock, patch

		import frappe

		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet import sd_yrp_cutting_laysheet as module

		for previous_status, should_recalc in (
			("Approval Pending", False),
			("Completed", False),
			("Label Printed", True),
		):
			with self.subTest(previous_status=previous_status):
				doc = MagicMock(
					status=previous_status,
					goods_received_note=None,
					cutting_plan=None,
					cutting_order="CO-1",
				)
				with (
					patch.object(frappe, "get_doc", return_value=doc),
					patch.object(frappe, "get_roles", return_value=["System Manager"]),
					patch.object(module, "_lock_cutting_laysheet"),
					patch.object(module, "has_moved_bundles", return_value=False),
					patch.object(module, "_save_laysheet_terminal_transition"),
					patch.object(module, "calculate_cutting_order_laysheets") as calc_order,
				):
					module.cancel_laysheet("CLS-1")
				self.assertEqual(doc.status, "Cancelled")
				if should_recalc:
					calc_order.assert_called_once_with("CO-1")
				else:
					calc_order.assert_not_called()

	def test_plan_recalculation_is_enqueued_after_commit(self):
		from unittest.mock import patch

		import frappe

		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan import sd_yrp_cutting_plan as plan_module

		with (
			patch.object(plan_module, "_get_submitted_cutting_plan"),
			patch.object(plan_module, "get_phantom_panels", return_value=[]),
			patch.object(frappe, "enqueue") as enqueue,
		):
			plan_module.calculate_laysheets("CP-1")
		self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])


class TestLaySheetCancelCompletedPlan(TestCase):
	"""End-to-end DB checks on a Completed Cutting Plan using rollback savepoints."""

	def _find_completed_plan_and_source_laysheet(self):
		import frappe

		rows = frappe.db.sql(
			"""
			SELECT cp.name, ls.name
			FROM `tabSD YRP Cutting Plan` cp
			JOIN `tabSD YRP Cutting LaySheet` ls ON ls.cutting_plan = cp.name
			JOIN `tabSD YRP Cutting Marker` cm ON cm.name = ls.cutting_marker AND cm.docstatus = 1
			WHERE cp.docstatus = 1 AND cp.cp_status = 'Completed'
				AND IFNULL(cp.completed_items_json, '') != ''
			ORDER BY cp.lay_no ASC, cp.creation DESC
			LIMIT 1
			"""
		)
		return rows[0] if rows else (None, None)

	def _insert_test_laysheet(self, source_laysheet_name, status):
		import frappe

		source = frappe.get_doc("SD YRP Cutting LaySheet", source_laysheet_name)
		ls = frappe.copy_doc(source)
		ls.name = f"CLS-TEST-{frappe.generate_hash(length=8)}"
		ls.docstatus = 0
		ls.status = status
		ls.goods_received_note = None
		ls.reverted = 0
		ls.cutting_bulk_lay_sheet = None
		ls.lay_no = (frappe.db.get_value("SD YRP Cutting Plan", source.cutting_plan, "lay_no") or 1) + 1
		ls.set("cutting_laysheet_details", [])
		ls.set("cutting_laysheet_accessory_details", [])
		ls.set("cutting_laysheet_bundles", [])
		ls.set("cutting_laysheet_manual_items", [])
		ls.set_user_and_timestamp()
		ls.db_insert()
		return ls.name

	def _run_enqueued_inline(self, method, *args, **kwargs):
		import frappe

		target = kwargs.get("target")
		target_kwargs = kwargs.get("target_kwargs") or {}
		if target:
			frappe.get_attr(target)(**target_kwargs)

	def test_cancelling_non_label_printed_laysheet_keeps_completed_plan_completed(self):
		from unittest.mock import patch

		import frappe

		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet.sd_yrp_cutting_laysheet import (
			cancel_laysheet,
		)

		plan_name, source_ls = self._find_completed_plan_and_source_laysheet()
		if not plan_name:
			self.skipTest("No Completed Cutting Plan with a submitted Cutting Marker is available")

		for status in ("Approval Pending", "Completed"):
			with self.subTest(previous_status=status):
				frappe.set_user("Administrator")
				sp = f"cancel_non_lp_{status.lower().replace(' ', '_')}"
				frappe.db.savepoint(sp)
				try:
					before_status, before_completed_json = frappe.db.get_value(
						"SD YRP Cutting Plan", plan_name, ["cp_status", "completed_items_json"]
					)
					self.assertEqual(before_status, "Completed")
					ls_name = self._insert_test_laysheet(source_ls, status)
					with patch("essdee_yrp.cutting.laysheet_jobs.frappe.enqueue", side_effect=self._run_enqueued_inline):
						cancel_laysheet(ls_name)
					self.assertEqual(
						frappe.db.get_value("SD YRP Cutting LaySheet", ls_name, "status"), "Cancelled"
					)
					after_status, after_completed_json = frappe.db.get_value(
						"SD YRP Cutting Plan", plan_name, ["cp_status", "completed_items_json"]
					)
					self.assertEqual(after_status, "Completed")
					self.assertEqual(after_completed_json, before_completed_json)
				finally:
					frappe.db.rollback(save_point=sp)

	def test_cancelling_label_printed_laysheet_still_recalculates_completed_plan(self):
		from unittest.mock import patch

		import frappe

		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet.sd_yrp_cutting_laysheet import (
			cancel_laysheet,
		)

		plan_name, source_ls = self._find_completed_plan_and_source_laysheet()
		if not plan_name:
			self.skipTest("No Completed Cutting Plan with a submitted Cutting Marker is available")

		frappe.set_user("Administrator")
		sp = "cancel_lp_completed_plan"
		frappe.db.savepoint(sp)
		try:
			self.assertEqual(
				frappe.db.get_value("SD YRP Cutting Plan", plan_name, "cp_status"), "Completed"
			)
			ls_name = self._insert_test_laysheet(source_ls, "Label Printed")
			with patch("essdee_yrp.cutting.laysheet_jobs.frappe.enqueue", side_effect=self._run_enqueued_inline):
				cancel_laysheet(ls_name)
			self.assertEqual(
				frappe.db.get_value("SD YRP Cutting LaySheet", ls_name, "status"), "Cancelled"
			)
			after_status = frappe.db.get_value("SD YRP Cutting Plan", plan_name, "cp_status")
			self.assertNotEqual(after_status, "Completed")
		finally:
			frappe.db.rollback(save_point=sp)

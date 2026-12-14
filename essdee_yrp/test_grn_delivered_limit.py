from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from essdee_yrp import test_stitching_grn_delivered_allowance as stitching_fixtures
from essdee_yrp.garment_grn import calculate_stitching_consumption_plan
from essdee_yrp.grn_delivered_limit import get_over_receipt_lines, validate_receipt_within_delivered
from essdee_yrp.test_stitching_grn_delivered_allowance import COMBINATION, _received, _work_order

IN_STOCK = {"TSHIRT-Front-Black-60": 1000, "TSHIRT-Sleeve-Black-60": 2000, "LABEL-60": 1000}


def _calculated(item_variant, delivered, received, set_combination=COMBINATION):
	return frappe._dict(
		item_variant=item_variant,
		set_combination=set_combination,
		quantity=delivered,
		delivered_quantity=delivered,
		received_qty=received,
	)


def _stage_of(item_variant):
	return {"Stage": "Cut" if item_variant.startswith("CUT-") else "Piece"}


def _stitching_work_order(received=0):
	work_order = _work_order()
	work_order.item = "TSHIRT"
	work_order.work_order_calculated_items = [_calculated("TSHIRT-Black-60", 100, received)]
	return work_order


class TestGrnDeliveredLimit(UnitTestCase):
	"""Submit order: delivered limit on Calculated Items first, then the input stock check."""

	def setUp(self):
		stitching_fixtures.TestStitchingGrnDeliveredAllowance.setUp(self)
		patcher = patch(
			"essdee_yrp.grn_delivered_limit.get_parent_item",
			side_effect=lambda variant: "LABEL" if variant.startswith("LABEL") else "TSHIRT",
		)
		patcher.start()
		self.addCleanup(patcher.stop)
		for target, kwargs in (
			("get_piece_stage", {"return_value": ("Stage", "Piece")}),
			("get_variant_attr_details", {"side_effect": _stage_of}),
		):
			patcher = patch(f"essdee_yrp.grn_delivered_limit.{target}", **kwargs)
			patcher.start()
			self.addCleanup(patcher.stop)
		self.ipd_item = patch("essdee_yrp.grn_delivered_limit.get_product_item", return_value="TSHIRT")
		self.ipd_item.start()
		self.addCleanup(self.ipd_item.stop)

	def _submit(self, rows, stock, work_order=None):
		"""Run the submit sequence: delivered limit, then the stitching plan with stock check."""
		work_order = work_order or _stitching_work_order()
		grn = frappe._dict(
			against_id="WO-STITCH-1", items=rows, flags=frappe._dict(), from_warehouse="SUPPLIER-WH"
		)
		with (
			patch("essdee_yrp.garment_grn._is_stitching_garment_grn", return_value=True),
			patch("essdee_yrp.garment_grn.frappe.get_doc", return_value=work_order),
			patch("essdee_yrp.grn_delivered_limit.frappe.get_doc", return_value=work_order),
			patch("essdee_yrp.grn_delivered_limit._wo_excess_percentage", return_value=0),
			patch(
				"yrp.stock.utils.get_stock_balance",
				side_effect=lambda variant, *_args, **_kwargs: (stock.get(variant, 0), 1),
			),
			patch("essdee_yrp.fabric_grn.get_stock_qty_precision", return_value=3),
			self.assertRaises(frappe.ValidationError) as raised,
		):
			calculate_plan = lambda: calculate_stitching_consumption_plan(grn)  # noqa: E731
			validate_receipt_within_delivered(grn, calculate_plan)
			calculate_plan()
			raise frappe.ValidationError("submitted")
		return str(raised.exception)

	def test_over_receipt_all_received_types_gives_one_line_without_panel_lines(self):
		message = self._submit([_received(100), _received(10, "Oil Mark")], {"LABEL-60": 1000})

		self.assertEqual(message, "Black-60: 100 delivered, only 100 can be received")

	def test_over_receipt_after_earlier_receipts_names_what_is_left(self):
		message = self._submit([_received(61)], IN_STOCK, _stitching_work_order(received=40))

		self.assertEqual(
			message,
			"Black-60: 100 delivered, 40 already received, only 60 more can be received (this GRN: 61)",
		)

	def test_over_receipt_keeps_accessory_stock_lines(self):
		message = self._submit([_received(110)], {})

		self.assertEqual(
			message,
			"Black-60: 100 delivered, only 100 can be received<br>LABEL-60 - Need: 110, Stock: 0, Short: 110",
		)

	def test_within_delivered_with_short_panels_keeps_stock_error(self):
		stock = {**IN_STOCK, "TSHIRT-Front-Black-60": 50}

		message = self._submit([_received(90)], stock)

		self.assertEqual(message, "TSHIRT-Front-Black-60 - Need: 90, Stock: 50, Short: 40")

	def test_within_delivered_accessory_shortage_is_unchanged(self):
		message = self._submit([_received(90)], {**IN_STOCK, "LABEL-60": 10})

		self.assertEqual(message, "LABEL-60 - Need: 90, Stock: 10, Short: 80")

	def test_receipt_up_to_delivered_passes(self):
		self.assertEqual(self._submit([_received(100)], IN_STOCK), "submitted")


class TestGrnDeliveredLimitMatching(UnitTestCase):
	"""Only rows with the Calculated Item's own variant and set combination are capped."""

	def setUp(self):
		TestGrnDeliveredLimit.setUp(self)

	def _lines(self, work_order, rows):
		grn = frappe._dict(items=rows)
		with patch("essdee_yrp.grn_delivered_limit._wo_excess_percentage", return_value=5):
			return get_over_receipt_lines(grn, work_order)

	def test_panel_process_rows_do_not_match_piece_calculated_items(self):
		work_order = frappe._dict(
			name="WO-PRINT-1",
			work_order_calculated_items=[_calculated("VEST-Wine-S", 140, 0, '{"major_colour":"Wine"}')],
		)
		panel_row = frappe._dict(
			name="ROW-1",
			item_variant="VEST-Front-Wine-S",
			quantity=500,
			set_combination='{\n "major_colour": "Wine"\n}',
		)

		self.assertEqual(self._lines(work_order, [panel_row]), ([], set()))

	def test_piece_row_matches_on_normalised_set_combination_with_excess(self):
		work_order = frappe._dict(
			name="WO-STITCH-1",
			work_order_calculated_items=[_calculated("TSHIRT-Black-60", 100, 0, '{"major_colour": "Black"}')],
		)
		within = frappe._dict(
			name="ROW-1", item_variant="TSHIRT-Black-60", quantity=105, set_combination=COMBINATION
		)
		over = frappe._dict(within, quantity=106)

		self.assertEqual(self._lines(work_order, [within]), ([], set()))
		self.assertEqual(
			self._lines(work_order, [over]),
			(["Black-60: 100 delivered, only 105 can be received"], {"ROW-1"}),
		)

	def test_other_set_part_is_not_matched(self):
		work_order = frappe._dict(
			name="WO-STITCH-1",
			work_order_calculated_items=[
				_calculated("SET-Top-Black-60", 100, 0, '{"major_colour":"Black","major_part":"Top"}')
			],
		)
		row = frappe._dict(
			name="ROW-1",
			item_variant="SET-Top-Black-60",
			quantity=150,
			set_combination='{"major_colour":"Black","major_part":"Bottom"}',
		)

		self.assertEqual(self._lines(work_order, [row]), ([], set()))

	def test_cut_stage_match_is_left_to_the_stock_check(self):
		work_order = frappe._dict(
			name="WO-FUSING-1",
			work_order_calculated_items=[_calculated("CUT-Front-Black-60", 100, 0)],
		)
		row = frappe._dict(
			name="ROW-1", item_variant="CUT-Front-Black-60", quantity=150, set_combination=COMBINATION
		)

		self.assertEqual(self._lines(work_order, [row]), ([], set()))

	def test_cut_stage_over_receipt_keeps_old_stock_error(self):
		work_order = _stitching_work_order()
		with patch("essdee_yrp.grn_delivered_limit.get_piece_stage", return_value=("Stage", "Pack")):
			message = TestGrnDeliveredLimit._submit(self, [_received(110)], {"LABEL-60": 1000}, work_order)

		self.assertEqual(
			message,
			"TSHIRT-Front-Black-60 - Need: 110, Stock: 0, Short: 110<br>"
			"TSHIRT-Sleeve-Black-60 - Need: 220, Stock: 0, Short: 220",
		)

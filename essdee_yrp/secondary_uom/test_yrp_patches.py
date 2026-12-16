import json
from contextlib import ExitStack
from unittest.mock import patch

from frappe import _dict
from frappe.tests import UnitTestCase
from yrp.stock import dimensions, save_stock_items, stock_ledger, uom
from yrp.stock.test_save_stock_items import SHIRT_DETAILS, _patched_item_master, _shirt_row
from yrp.yrp_stock import web_reports

from essdee_yrp.secondary_uom import editor, ledger, yrp_patches


def _group_rows(rows, parent_doctype, secondary_uom, secondary_uoms=None):
	details = {**SHIRT_DETAILS, "secondary_uom": secondary_uom, "secondary_uoms": secondary_uoms}
	with ExitStack() as stack:
		for patcher in _patched_item_master():
			stack.enter_context(patcher)
		for target in (
			"yrp.yrp.doctype.yrp_item.yrp_item.get_attribute_details",
			"essdee_yrp.secondary_uom.editor.get_attribute_details",
		):
			stack.enter_context(patch(target, return_value=details))
		return editor.group_items_for_ui(rows, parent_doctype)[0]["items"][0]


class TestYRPPatchesApplied(UnitTestCase):
	def test_yrp_functions_are_left_as_they_are(self):
		self.assertEqual(save_stock_items.group_items_for_ui.__module__, "yrp.stock.save_stock_items")
		self.assertEqual(uom.apply_item_uom.__module__, "yrp.stock.uom")
		self.assertFalse(hasattr(stock_ledger.make_sl_entries, "__wrapped__"))
		self.assertNotIn(yrp_patches.SECONDARY_LEDGER, dimensions.STOCK_DOCTYPES)
		self.assertNotIn(
			"secondary_quantities", save_stock_items.PARENT_CHILD_MAP["YRP Stock Entry"]["value_fields"]
		)

	def test_stock_balance_lists_secondary_qty_after_balance_qty(self):
		columns = list(web_reports.STATIC_COLUMNS)
		self.assertEqual(columns[columns.index("bal_qty") + 1], "secondary_qty")
		with patch.object(web_reports, "get_stock_dimensions", return_value=[]):
			self.assertIn(yrp_patches.SECONDARY_LEDGER, web_reports.stock_balance_dependency_doctypes())

	def test_stock_summary_uses_the_stock_balance_with_secondary_qty(self):
		from yrp.yrp_stock.report.yrp_stock_balance import yrp_stock_balance

		from essdee_yrp.essdee_yrp.doctype.sd_yrp_stock_summary import sd_yrp_stock_summary

		self.assertIs(sd_yrp_stock_summary.stock_balance, yrp_stock_balance.execute)
		self.assertTrue(hasattr(yrp_stock_balance.execute, "__wrapped__"))


class TestSecondaryStockEditor(UnitTestCase):
	def test_stock_reconciliation_offers_secondary_qty(self):
		entry = _group_rows(
			[_shirt_row(item_field="item", secondary_uom="Kg")], "YRP Stock Reconciliation", "Kg"
		)

		self.assertEqual(entry["secondary_uom"], "Kg")
		self.assertEqual(entry["values"]["S"]["secondary_uom"], "Kg")

	def test_chosen_secondary_uom_round_trips_through_the_editor(self):
		rule = {"uoms": ["Roll", "Bag"], "mandatory": ["Roll", "Bag"], "default": None, "primary": "Roll"}
		row = _shirt_row(
			secondary_uom="Bag", secondary_qty=4, secondary_quantities='[{"uom": "Bag", "qty": 4}]'
		)
		entry = _group_rows([row], "YRP Delivery Challan", "Roll", rule)

		self.assertEqual(entry["secondary_uoms"], rule)
		expected = [{"uom": "Bag", "qty": 4}]
		self.assertEqual(entry["values"]["S"]["secondary_quantities"], expected)
		with ExitStack() as stack:
			for patcher in _patched_item_master():
				stack.enter_context(patcher)
			saved = editor.ungroup_items_from_ui(
				[{**SHIRT_DETAILS, "items": [entry]}], "YRP Delivery Challan"
			)
		self.assertEqual(json.loads(saved[0]["secondary_quantities"]), expected)

	def test_staged_item_offers_its_stage_rule(self):
		cut = {"uoms": ["Kg"], "mandatory": ["Kg"], "default": None, "primary": "Kg"}
		details = {
			**SHIRT_DETAILS,
			"dependent_attribute": "Colour",
			"dependent_attribute_details": {"attr_list": {"Red": {"secondary_uoms": cut}, "Blue": {}}},
		}
		self.assertEqual(editor.get_stage_secondary_rule(details, {"Colour": "Red"}), cut)
		self.assertIsNone(editor.get_stage_secondary_rule(details, {"Colour": "Blue"}))


class TestSecondaryTransferPairing(UnitTestCase):
	def test_incoming_leg_reuses_outgoing_entries_and_written_sles_are_skipped(self):
		sles = [
			_dict(name="DONE", qty=-1, paired_stock_ledger_entry=None),
			_dict(name="OUT", qty=-2, paired_stock_ledger_entry="IN"),
			_dict(name="IN", qty=2, paired_stock_ledger_entry="OUT"),
		]
		out_entries = [_dict(name="OUT-entry", secondary_uom="Roll", qty=-2)]

		def get_all(doctype, filters=None, **kwargs):
			if doctype == "YRP Stock Ledger Entry":
				return sles
			if kwargs.get("pluck"):
				return ["DONE"]
			return out_entries if filters.get("stock_ledger_entry") == "OUT" else []

		calls = []
		with (
			patch.object(ledger.frappe, "get_all", side_effect=get_all),
			patch.object(
				ledger,
				"make_secondary_entries",
				side_effect=lambda name, paired=None, allow_negative=False: calls.append((name, paired)),
			),
		):
			ledger.post_voucher_secondary_entries("YRP Stock Entry", "STE-1")

		self.assertEqual(calls, [("OUT", None), ("IN", out_entries)])

	def test_essdee_posting_writes_the_voucher_secondary_entries(self):
		entries = [{"voucher_type": "YRP Stock Entry", "voucher_no": "STE-1"}]
		with (
			patch("yrp.stock.stock_ledger.make_sl_entries", return_value="posted"),
			patch.object(ledger, "post_voucher_secondary_entries") as post,
			patch.object(ledger, "cancel_secondary_entries") as cancel,
		):
			self.assertEqual(ledger.make_sl_entries(entries), "posted")
			ledger.make_sl_entries(entries, cancel=True)
		post.assert_called_once_with("YRP Stock Entry", "STE-1", allow_negative=False)
		cancel.assert_called_once_with("YRP Stock Entry", "STE-1", allow_negative=False)


class TestCompletionSecondaryQuantities(UnitTestCase):
	def _complete(self, purpose, against, source_row, qty):
		import frappe

		entry = frappe.new_doc("YRP Stock Entry")
		entry.purpose = purpose
		entry.append("items", {"against": against, "against_id_detail": "SRC-1", "qty": qty})
		with patch.object(yrp_patches.frappe, "get_doc", return_value=source_row):
			yrp_patches.set_linked_secondary_quantities(entry)
		return entry.items[0]

	def test_dc_completion_carries_the_pending_share_of_the_dc_row(self):
		dc_row = _dict(delivered_quantity=10, secondary_quantities=json.dumps([{"uom": "Bag", "qty": 4}]))
		row = self._complete("DC Completion", "YRP Delivery Challan Item", dc_row, 5)
		self.assertEqual(json.loads(row.secondary_quantities), [{"uom": "Bag", "qty": 2.0}])

	def test_grn_completion_carries_the_pending_share_of_the_grn_row(self):
		grn_row = _dict(quantity=8, secondary_quantities=json.dumps([{"uom": "Kg", "qty": 4}]))
		row = self._complete("GRN Completion", "YRP Goods Received Note Item", grn_row, 8)
		self.assertEqual(json.loads(row.secondary_quantities), [{"uom": "Kg", "qty": 4.0}])

	def test_other_purposes_are_left_alone(self):
		dc_row = _dict(delivered_quantity=10, secondary_quantities=json.dumps([{"uom": "Bag", "qty": 4}]))
		row = self._complete("Material Transfer", "YRP Delivery Challan Item", dc_row, 5)
		self.assertFalse(row.get("secondary_quantities"))

	def test_reopen_receipt_puts_back_what_the_close_wrote_off(self):
		import frappe

		entry = frappe.new_doc("YRP Stock Entry")
		entry.purpose = "Material Receipt"
		entry.append("items", {"against": "YRP Stock Ledger Entry", "against_id_detail": "SLE-1", "qty": 5})
		written_off = [_dict(secondary_uom="Roll", qty=-0.5)]
		with patch.object(yrp_patches.frappe, "get_all", return_value=written_off) as get_all:
			yrp_patches.set_linked_secondary_quantities(entry)
		self.assertEqual(get_all.call_args.kwargs["filters"]["stock_ledger_entry"], "SLE-1")
		self.assertEqual(json.loads(entry.items[0].secondary_quantities), [{"uom": "Roll", "qty": 0.5}])


class TestSecondaryDimensionFields(UnitTestCase):
	def test_ledger_and_reconciliation_get_the_stock_dimensions(self):
		from essdee_yrp.secondary_uom import dimensions as secondary_dimensions

		configured = [
			{"fieldname": "lot", "dimension_doctype": "SD YRP Lot", "label": "Lot", "is_production_group": 1},
			{
				"fieldname": "received_type",
				"dimension_doctype": "YRP Received Type",
				"label": "Type",
				"is_production_group": 0,
			},
		]
		with (
			patch("yrp.stock.dimensions.get_stock_dimensions", return_value=configured),
			patch.object(secondary_dimensions, "create_custom_fields") as create,
			patch.object(secondary_dimensions, "delete_removed_dimension_fields") as delete,
		):
			secondary_dimensions.create_secondary_dimension_fields()

		fields = create.call_args.args[0]
		required = {
			doctype: {field["fieldname"]: field["reqd"] for field in rows} for doctype, rows in fields.items()
		}
		self.assertEqual(required["YRP Secondary Stock Ledger Entry"], {"lot": 1, "received_type": 1})
		self.assertEqual(required["YRP Secondary Stock Reconciliation Item"], {"lot": 0, "received_type": 0})
		self.assertEqual(required["YRP Secondary Stock Reconciliation"], {"lot": 0})
		delete.assert_called_once_with({"lot", "received_type"})

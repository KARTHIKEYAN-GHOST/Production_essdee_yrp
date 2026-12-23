"""Tests for Delivery Challan 'Fetch from other Lot' automatic Lot Transfer on submit."""

from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.utils import flt

from essdee_yrp.delivery_challan_hooks import (
	cancel_other_lot_transfer,
	execute_other_lot_transfer,
	validate_other_lot_fetch,
)
from essdee_yrp.fabric_store.documents.delivery_challan import (
	DELIVERY_CHALLAN_EDITOR_FIELDS,
	DELIVERY_CHALLAN_FIELDS,
	DELIVERY_CHALLAN_RECORD_FIELDS,
)


class TestDeliveryChallanOtherLotValidation(TestCase):
	def make_dc(self, **overrides):
		meta = frappe.get_meta("YRP Delivery Challan")
		doc = frappe._dict(
			name="DC-TEST-001",
			docstatus=0,
			work_order="WO-TEST-1",
			lot="LOT-TARGET",
			from_warehouse="WH-MAIN",
			posting_date="2026-12-22",
			posting_time="11:00:00",
			fetch_from_other_lot=1,
			source_lot="LOT-SRC",
			other_lot_transfer=None,
			items=[
				frappe._dict(
					item_variant="Cotton Yarn",
					qty=25.0,
					delivered_quantity=25.0,
					uom="Kg",
					received_type="Accepted",
				)
			],
			correction_items=[],
		)
		doc.update(overrides)
		doc.meta = meta
		return doc

	def test_fields_are_registered_on_delivery_challan_and_web_contract(self):
		meta = frappe.get_meta("YRP Delivery Challan")
		for fieldname in ("fetch_from_other_lot", "source_lot", "other_lot_transfer"):
			self.assertIsNotNone(meta.get_field(fieldname), f"Missing custom field {fieldname}")
			self.assertIn(fieldname, DELIVERY_CHALLAN_FIELDS)
		self.assertIn("fetch_from_other_lot", DELIVERY_CHALLAN_EDITOR_FIELDS)
		self.assertIn("source_lot", DELIVERY_CHALLAN_EDITOR_FIELDS)
		self.assertNotIn("other_lot_transfer", DELIVERY_CHALLAN_EDITOR_FIELDS)
		self.assertIn("other_lot_transfer", DELIVERY_CHALLAN_RECORD_FIELDS)

	def test_toggle_off_clears_source_lot_and_skips_transfer(self):
		doc = self.make_dc(fetch_from_other_lot=0, source_lot="LOT-SRC")
		validate_other_lot_fetch(doc)
		self.assertIsNone(doc.source_lot)
		with patch("frappe.new_doc") as new_doc:
			execute_other_lot_transfer(doc)
			execute_other_lot_transfer(self.make_dc(docstatus=0, fetch_from_other_lot=1))
		new_doc.assert_not_called()

	def test_cancel_helper_skips_missing_or_already_cancelled_transfer(self):
		with patch("frappe.get_doc") as get_doc:
			cancel_other_lot_transfer(self.make_dc(other_lot_transfer=None))
		get_doc.assert_not_called()

		already_cancelled = frappe._dict(docstatus=2)
		already_cancelled.cancel = lambda: self.fail("should not cancel already-cancelled transfer")
		with (
			patch("frappe.db.exists", return_value=True),
			patch("frappe.get_doc", return_value=already_cancelled),
		):
			cancel_other_lot_transfer(self.make_dc(other_lot_transfer="LT-001"))

	def test_validation_rejects_missing_or_same_lot_or_missing_warehouse_or_zero_qty(self):
		with self.assertRaises(frappe.ValidationError):
			validate_other_lot_fetch(self.make_dc(source_lot=""))
		with patch("frappe.db.exists", return_value=True):
			with self.assertRaises(frappe.ValidationError):
				validate_other_lot_fetch(self.make_dc(source_lot="LOT-TARGET"))
			with self.assertRaises(frappe.ValidationError):
				validate_other_lot_fetch(self.make_dc(from_warehouse=""))
			with self.assertRaises(frappe.ValidationError):
				validate_other_lot_fetch(
					self.make_dc(
						items=[frappe._dict(item_variant="Cotton Yarn", qty=0, delivered_quantity=0, uom="Kg")]
					)
				)


class TestDeliveryChallanOtherLotTransferIntegration(TestCase):
	"""End-to-end DB test rolled back on teardown so live yrp.site data stays clean."""

	def tearDown(self):
		frappe.db.rollback()

	def _find_wo_and_funded_source(self):
		"""Find an open Knitting WO and a different Lot with positive stock of the deliverable item."""
		rows = frappe.db.sql(
			"""
			SELECT wo.name, wo.lot, wo.supplier, wo.supplier_address,
				d.item_variant, d.uom, d.pending_quantity, d.name AS deliverable_name,
				sle.warehouse AS from_warehouse, sle.lot AS source_lot,
				sle.received_type, SUM(sle.qty) AS balance,
				w.supplier AS from_location
			FROM `tabYRP Work Order` wo
			JOIN `tabYRP Work Order Deliverables` d ON d.parent = wo.name
			JOIN `tabYRP Stock Ledger Entry` sle
				ON sle.item = d.item_variant
				AND sle.is_cancelled = 0
				AND sle.lot != wo.lot
			JOIN `tabWarehouse` w ON w.name = sle.warehouse AND w.disabled = 0 AND ifnull(w.supplier, '') != ''
			WHERE wo.docstatus = 1 AND wo.process_name = 'Knitting' AND d.pending_quantity >= 10
			GROUP BY wo.name, d.name, sle.warehouse, sle.lot, sle.received_type
			HAVING balance >= 10
			LIMIT 1
			""",
			as_dict=True,
		)
		return rows[0] if rows else None

	def test_save_creates_and_submits_lot_transfer_and_allows_dc_submit_without_duplicates(self):
		ctx = self._find_wo_and_funded_source()
		if not ctx:
			self.skipTest("No open Knitting Work Order with funded alternate Lot stock available.")

		from_location = ctx.from_location
		from_warehouse = ctx.from_warehouse
		source_lot = ctx.source_lot
		received_type = ctx.received_type or "Accepted"
		from_address = frappe.db.get_value(
			"Dynamic Link",
			{"parenttype": "Address", "link_doctype": "Supplier", "link_name": from_location},
			"parent",
		)
		to_warehouse = frappe.db.get_value("Warehouse", {"supplier": ctx.supplier, "disabled": 0}, "name")
		supplier_address = ctx.supplier_address or frappe.db.get_value(
			"Dynamic Link",
			{"parenttype": "Address", "link_doctype": "Supplier", "link_name": ctx.supplier},
			"parent",
		)

		from yrp.stock.utils import get_stock_balance

		qty_to_transfer = 5.0
		posting_date = frappe.utils.today()
		src_before = flt(
			get_stock_balance(
				ctx.item_variant,
				from_warehouse,
				posting_date=posting_date,
				posting_time="23:59:59",
				lot=source_lot,
				received_type=received_type,
			)
		)
		tgt_before = flt(
			get_stock_balance(
				ctx.item_variant,
				from_warehouse,
				posting_date=posting_date,
				posting_time="23:59:59",
				lot=ctx.lot,
				received_type=received_type,
			)
		)

		# Create and SAVE (draft) Delivery Challan with fetch_from_other_lot=1.
		dc = frappe.new_doc("YRP Delivery Challan")
		dc.work_order = ctx.name
		dc.edit_posting_date_and_time = 1
		dc.posting_date = posting_date
		dc.posting_time = "23:50:00"
		dc.from_location = from_location
		dc.from_warehouse = from_warehouse
		dc.from_address = from_address
		dc.supplier = ctx.supplier
		dc.to_warehouse = to_warehouse
		dc.supplier_address = supplier_address
		dc.fetch_from_other_lot = 1
		dc.source_lot = source_lot
		dc.append(
			"items",
			{
				"item_variant": ctx.item_variant,
				"qty": qty_to_transfer,
				"delivered_quantity": qty_to_transfer,
				"uom": ctx.uom,
				"lot": ctx.lot,
				"received_type": received_type,
				"ref_doctype": "YRP Work Order Deliverables",
				"ref_docname": ctx.deliverable_name,
			},
		)
		dc.insert()

		# 1. Draft save must NOT create a Lot Transfer or move stock yet.
		self.assertFalse(dc.other_lot_transfer)
		self.assertEqual(
			frappe.db.count("SD YRP Lot Transfer", {"comments": ["like", f"%{dc.name}%"]}),
			0,
		)
		src_after_save = flt(
			get_stock_balance(
				ctx.item_variant,
				from_warehouse,
				posting_date=posting_date,
				posting_time="23:59:59",
				lot=source_lot,
				received_type=received_type,
			)
		)
		self.assertAlmostEqual(src_after_save, src_before, places=3)

		# 2. Re-saving draft DC still must NOT create a Lot Transfer.
		dc.comments = "Updated comment on draft before submit"
		dc.save()
		self.assertFalse(dc.other_lot_transfer)
		self.assertEqual(
			frappe.db.count("SD YRP Lot Transfer", {"comments": ["like", f"%{dc.name}%"]}),
			0,
		)

		# 3. Submitting DC creates & submits the Lot Transfer, then submits the DC using transferred stock.
		dc.submit()
		self.assertEqual(dc.docstatus, 1)
		self.assertTrue(dc.other_lot_transfer)
		lt = frappe.get_doc("SD YRP Lot Transfer", dc.other_lot_transfer)
		self.assertEqual(lt.docstatus, 1)
		self.assertEqual(len(lt.items), 1)
		self.assertEqual(lt.items[0].item, ctx.item_variant)
		self.assertEqual(lt.items[0].from_lot, source_lot)
		self.assertEqual(lt.items[0].to_lot, ctx.lot)
		self.assertEqual(lt.items[0].warehouse, from_warehouse)
		self.assertEqual(flt(lt.items[0].qty), qty_to_transfer)
		self.assertEqual(
			frappe.db.count("SD YRP Lot Transfer", {"comments": ["like", f"%{dc.name}%"]}),
			1,
		)

		# 4. Stock moved out of source_lot and consumed/moved by the submitted DC.
		src_after_submit = flt(
			get_stock_balance(
				ctx.item_variant,
				from_warehouse,
				posting_date=posting_date,
				posting_time="23:59:59",
				lot=source_lot,
				received_type=received_type,
			)
		)
		tgt_after_submit = flt(
			get_stock_balance(
				ctx.item_variant,
				from_warehouse,
				posting_date=posting_date,
				posting_time="23:59:59",
				lot=ctx.lot,
				received_type=received_type,
			)
		)
		self.assertAlmostEqual(src_after_submit, src_before - qty_to_transfer, places=3)
		expected_after_submit = tgt_before + qty_to_transfer if from_warehouse == to_warehouse else tgt_before
		self.assertAlmostEqual(tgt_after_submit, expected_after_submit, places=3)

		# 5. Cancelling the DC automatically cancels the linked Lot Transfer and restores both Lots' stock.
		dc.reload()
		dc.cancel()
		self.assertEqual(dc.docstatus, 2)
		lt.reload()
		self.assertEqual(lt.docstatus, 2)
		src_after_cancel = flt(
			get_stock_balance(
				ctx.item_variant,
				from_warehouse,
				posting_date=posting_date,
				posting_time="23:59:59",
				lot=source_lot,
				received_type=received_type,
			)
		)
		tgt_after_cancel = flt(
			get_stock_balance(
				ctx.item_variant,
				from_warehouse,
				posting_date=posting_date,
				posting_time="23:59:59",
				lot=ctx.lot,
				received_type=received_type,
			)
		)
		self.assertAlmostEqual(src_after_cancel, src_before, places=3)
		self.assertAlmostEqual(tgt_after_cancel, tgt_before, places=3)

		# 6. Amending (via web command, which uses copy_doc) and resubmitting clears the cancelled transfer link
		#    and creates one fresh Lot Transfer without double-moving stock.
		from essdee_yrp.fabric_store.documents.delivery_challan import execute_delivery_challan_command

		amended_ws = execute_delivery_challan_command(dc.name, "amend")
		amended = frappe.get_doc("YRP Delivery Challan", amended_ws["record"]["name"])
		self.assertEqual(amended.docstatus, 0)
		self.assertEqual(amended.amended_from, dc.name)
		self.assertFalse(amended.other_lot_transfer)
		self.assertEqual(amended.fetch_from_other_lot, 1)
		self.assertEqual(amended.source_lot, source_lot)
		amended.submit()
		self.assertEqual(amended.docstatus, 1)
		self.assertTrue(amended.other_lot_transfer)
		self.assertNotEqual(amended.other_lot_transfer, lt.name)
		lt2 = frappe.get_doc("SD YRP Lot Transfer", amended.other_lot_transfer)
		self.assertEqual(lt2.docstatus, 1)
		src_after_amend_submit = flt(
			get_stock_balance(
				ctx.item_variant,
				from_warehouse,
				posting_date=posting_date,
				posting_time="23:59:59",
				lot=source_lot,
				received_type=received_type,
			)
		)
		self.assertAlmostEqual(src_after_amend_submit, src_before - qty_to_transfer, places=3)

		amended.reload()
		amended.cancel()
		lt2.reload()
		self.assertEqual(lt2.docstatus, 2)
		src_after_amend_cancel = flt(
			get_stock_balance(
				ctx.item_variant,
				from_warehouse,
				posting_date=posting_date,
				posting_time="23:59:59",
				lot=source_lot,
				received_type=received_type,
			)
		)
		self.assertAlmostEqual(src_after_amend_cancel, src_before, places=3)

	def test_insufficient_stock_in_source_lot_raises_negative_stock_error(self):
		ctx = self._find_wo_and_funded_source()
		if not ctx:
			self.skipTest("No open Knitting Work Order available.")
		from yrp.stock.stock_ledger import NegativeStockError

		from_address = frappe.db.get_value(
			"Dynamic Link",
			{"parenttype": "Address", "link_doctype": "Supplier", "link_name": ctx.from_location},
			"parent",
		)
		to_warehouse = frappe.db.get_value("Warehouse", {"supplier": ctx.supplier, "disabled": 0}, "name")
		supplier_address = ctx.supplier_address or frappe.db.get_value(
			"Dynamic Link",
			{"parenttype": "Address", "link_doctype": "Supplier", "link_name": ctx.supplier},
			"parent",
		)
		dc = frappe.new_doc("YRP Delivery Challan")
		dc.work_order = ctx.name
		dc.edit_posting_date_and_time = 1
		dc.posting_date = frappe.utils.today()
		dc.posting_time = "23:50:00"
		dc.from_location = ctx.from_location
		dc.from_warehouse = ctx.from_warehouse
		dc.from_address = from_address
		dc.supplier = ctx.supplier
		dc.to_warehouse = to_warehouse
		dc.supplier_address = supplier_address
		dc.fetch_from_other_lot = 1
		dc.source_lot = ctx.source_lot
		dc.append(
			"items",
			{
				"item_variant": ctx.item_variant,
				"qty": flt(ctx.balance) + 500.0,
				"delivered_quantity": flt(ctx.balance) + 500.0,
				"uom": ctx.uom,
				"lot": ctx.lot,
				"received_type": ctx.received_type or "Accepted",
				"ref_doctype": "YRP Work Order Deliverables",
				"ref_docname": ctx.deliverable_name,
			},
		)
		dc.insert()
		self.assertFalse(dc.other_lot_transfer)
		with self.assertRaises(NegativeStockError):
			dc.submit()

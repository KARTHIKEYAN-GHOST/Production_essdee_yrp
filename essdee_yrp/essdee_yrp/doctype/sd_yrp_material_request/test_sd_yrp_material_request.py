"""Tests for SD YRP Material Request (against/against_id, standalone, WO partial/full DCs, cancel cascades)."""

from unittest import TestCase

import frappe
from frappe.utils import today

from essdee_yrp.fabric_store.documents.delivery_challan import preview_delivery_challan_source
from essdee_yrp.fabric_store.documents.material_request import (
	amend_material_request,
	cancel_material_request,
	get_material_request_defaults,
	get_material_request_workspace,
	get_mr_remaining_summary,
	get_work_order_material_requests,
	save_material_request,
	submit_material_request,
	validate_dc_against_material_request,
)
from essdee_yrp.fabric_store.documents.work_order import get_work_order_workspace


class TestSDYRPMaterialRequest(TestCase):
	"""End-to-end DB tests rolled back on teardown so live yrp.site data stays untouched."""

	def tearDown(self):
		frappe.db.rollback()

	def _find_funded_open_wo(self):
		rows = frappe.db.sql(
			"""
			SELECT wo.name, wo.lot, wo.supplier, wo.supplier_address,
				d.name AS deliverable_name, d.item_variant, d.uom, d.pending_quantity,
				sle.warehouse AS from_warehouse, sle.received_type, SUM(sle.qty) AS balance,
				w.supplier AS from_location
			FROM `tabYRP Work Order` wo
			JOIN `tabYRP Work Order Deliverables` d ON d.parent = wo.name
			JOIN `tabYRP Stock Ledger Entry` sle
				ON sle.item = d.item_variant
				AND sle.lot = wo.lot
				AND sle.is_cancelled = 0
			JOIN `tabWarehouse` w ON w.name = sle.warehouse AND w.disabled = 0 AND ifnull(w.supplier, '') != ''
			WHERE wo.docstatus = 1
				AND ifnull(wo.open_status, 'Open') != 'Close'
				AND ifnull(wo.is_rework, 0) = 0
				AND ifnull(wo.cloth_execution_version, 0) = 0
				AND d.pending_quantity >= 10
			GROUP BY wo.name, d.name, sle.warehouse, sle.received_type
			HAVING balance >= 10
			ORDER BY wo.creation DESC
			LIMIT 1
			""",
			as_dict=True,
		)
		return rows[0] if rows else None

	def _dc_addresses(self, ctx):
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
		return from_address, to_warehouse, supplier_address

	def test_standalone_and_lot_against_material_requests(self):
		lot = frappe.db.get_value("SD YRP Lot", {"status": "Open"}, "name")
		item = frappe.db.get_value("Item", {"disabled": 0}, "name")
		if not lot or not item:
			self.skipTest("Need an open Lot and Item on yrp.site.")

		# Standalone Material Request (against blank)
		ws_standalone = save_material_request(
			{
				"posting_date": today(),
				"against": "",
				"against_id": "",
				"comments": "Standalone request",
				"items": [{"item_variant": item, "requested_qty": 12}],
			},
			submit=True,
		)
		self.assertEqual(ws_standalone["record"]["against"], "")
		self.assertEqual(ws_standalone["record"]["against_id"], "")
		self.assertEqual(ws_standalone["record"]["docstatus"], 1)
		self.assertFalse(ws_standalone["permissions"]["can_create_dc"])

		# Against SD YRP Lot
		ws_lot = save_material_request(
			{
				"posting_date": today(),
				"against": "SD YRP Lot",
				"against_id": lot,
				"items": [{"item_variant": item, "requested_qty": 25}],
			},
			submit=True,
		)
		self.assertEqual(ws_lot["record"]["against"], "SD YRP Lot")
		self.assertEqual(ws_lot["record"]["against_id"], lot)
		self.assertEqual(ws_lot["record"]["lot"], lot)
		self.assertEqual(ws_lot["record"]["docstatus"], 1)

	def test_work_order_multiple_mrs_partial_and_full_dcs_and_cancel_cascade(self):
		ctx = self._find_funded_open_wo()
		if not ctx:
			self.skipTest("No funded open Work Order available on yrp.site.")

		defaults = get_material_request_defaults(against="YRP Work Order", against_id=ctx.name)
		self.assertEqual(defaults["record"]["against"], "YRP Work Order")
		self.assertEqual(defaults["record"]["against_id"], ctx.name)
		target_row = next(r for r in defaults["items"] if r["ref_docname"] == ctx.deliverable_name)

		ws1 = save_material_request(
			{
				"against": "YRP Work Order",
				"against_id": ctx.name,
				"posting_date": today(),
				"comments": "First Material Request",
				"items": [{**target_row, "requested_qty": 6}],
			}
		)
		mr1_name = ws1["record"]["name"]
		self.assertEqual(ws1["record"]["docstatus"], 0)
		self.assertEqual(ws1["items"][0]["requested_qty"], 6.0)
		self.assertFalse(ws1["permissions"]["can_create_dc"])

		# Draft MR cannot create DC
		with self.assertRaises(frappe.ValidationError):
			preview_delivery_challan_source(ctx.name, {"material_request": mr1_name})

		# Edit items on Draft: add an extra non-deliverable Item, then revert back and edit requested_qty 6 -> 8
		extra_item = frappe.db.get_value("Item", {"disabled": 0, "name": ["!=", ctx.item_variant]}, "name")
		if extra_item:
			ws_edited_items = save_material_request(
				{
					"posting_date": today(),
					"comments": "Edited items",
					"items": [
						{**target_row, "requested_qty": 6},
						{"item_variant": extra_item, "lot": ctx.lot, "requested_qty": 5},
					],
				},
				name=mr1_name,
				expected_modified=ws1["record"]["modified"],
			)
			self.assertEqual(len(ws_edited_items["items"]), 2)
			ws1 = ws_edited_items

		ws1 = save_material_request(
			{
				"posting_date": today(),
				"comments": "Edited qty",
				"items": [{**target_row, "requested_qty": 8}],
			},
			name=mr1_name,
			expected_modified=ws1["record"]["modified"],
		)
		self.assertEqual(ws1["items"][0]["requested_qty"], 8.0)

		ws1 = submit_material_request(mr1_name, ws1["record"]["modified"])
		self.assertEqual(ws1["record"]["docstatus"], 1)
		self.assertTrue(ws1["permissions"]["can_create_dc"])

		# Second MR for the same Work Order
		ws2 = save_material_request(
			{
				"against": "YRP Work Order",
				"against_id": ctx.name,
				"posting_date": today(),
				"items": [{**target_row, "requested_qty": 2}],
			},
			submit=True,
		)
		mr2_name = ws2["record"]["name"]
		wo_mrs = get_work_order_material_requests(ctx.name)
		self.assertIn(mr1_name, {r["name"] for r in wo_mrs})
		self.assertIn(mr2_name, {r["name"] for r in wo_mrs})

		wo_ws = get_work_order_workspace(ctx.name)
		self.assertIn("create_material_request", wo_ws["capabilities"])
		self.assertIn("material_requests", wo_ws["related"])

		from_address, to_warehouse, supplier_address = self._dc_addresses(ctx)

		def make_dc(qty, posting_time, submit_dc=True):
			dc = frappe.new_doc("YRP Delivery Challan")
			dc.work_order = ctx.name
			dc.material_request = mr1_name
			dc.edit_posting_date_and_time = 1
			dc.posting_date = today()
			dc.posting_time = posting_time
			dc.from_location = ctx.from_location
			dc.from_warehouse = ctx.from_warehouse
			dc.from_address = from_address
			dc.supplier = ctx.supplier
			dc.to_warehouse = to_warehouse
			dc.supplier_address = supplier_address
			dc.append(
				"items",
				{
					"item_variant": ctx.item_variant,
					"qty": qty,
					"delivered_quantity": qty,
					"uom": ctx.uom,
					"lot": ctx.lot,
					"received_type": ctx.received_type or "Accepted",
					"ref_doctype": "YRP Work Order Deliverables",
					"ref_docname": ctx.deliverable_name,
				},
			)
			dc.insert()
			if submit_dc:
				dc.submit()
			return dc

		# Partial DC #1 (3 of 8) -> remaining 5
		preview1 = preview_delivery_challan_source(ctx.name, {"material_request": mr1_name})
		self.assertEqual(preview1["record"]["material_request"], mr1_name)
		dc1 = make_dc(3, "23:40:00")

		# Partial DC #2 (4 of remaining 5) -> remaining 1
		dc2 = make_dc(4, "23:45:00")
		ws1_mid = get_material_request_workspace(mr1_name)
		self.assertEqual(ws1_mid["items"][0]["remaining_qty"], 1.0)
		self.assertTrue(ws1_mid["permissions"]["can_create_dc"])

		# Final DC #3 delivering ABOVE remaining qty (2 > 1 remaining) is allowed; more DCs & Stock Entries remain allowed while MR is submitted
		dc3 = make_dc(2, "23:48:00")
		ws1_full = get_material_request_workspace(mr1_name)
		self.assertTrue(ws1_full["record"]["is_fulfilled"])
		self.assertTrue(ws1_full["permissions"]["can_create_dc"])
		self.assertTrue(ws1_full["permissions"]["can_create_stock_entry"])
		preview_more = preview_delivery_challan_source(ctx.name, {"material_request": mr1_name})
		self.assertEqual(preview_more["record"]["material_request"], mr1_name)

		# Cancelling dc3 restores remaining qty & keeps DC creation enabled
		dc3.reload()
		dc3.cancel()
		ws1_reopened = get_material_request_workspace(mr1_name)
		self.assertFalse(ws1_reopened["record"]["is_fulfilled"])
		self.assertTrue(ws1_reopened["permissions"]["can_create_dc"])

		# Cancelling MR #1 is blocked while submitted dc1 & dc2 exist
		with self.assertRaisesRegex(frappe.ValidationError, "Delivery Challan"):
			cancel_material_request(mr1_name, ws1_reopened["record"]["modified"])
		self.assertEqual(frappe.db.get_value("SD YRP Material Request", mr1_name, "docstatus"), 1)

		# After cancelling dc1 & dc2, MR #1 can be cancelled cleanly
		dc1.reload()
		dc1.cancel()
		dc2.reload()
		dc2.cancel()
		ws1_clear = get_material_request_workspace(mr1_name)
		cancelled_ws = cancel_material_request(mr1_name, ws1_clear["record"]["modified"])
		self.assertEqual(cancelled_ws["record"]["docstatus"], 2)

		# Amending cancelled MR #1 creates a clean draft
		amended_ws = amend_material_request(mr1_name, cancelled_ws["record"]["modified"])
		self.assertEqual(amended_ws["record"]["docstatus"], 0)
		self.assertEqual(amended_ws["record"]["amended_from"], mr1_name)

	def test_multi_item_mr_blocks_dc_only_when_every_item_is_fully_covered(self):
		mr_name = "_TEST-MR-MULTI"
		wo_name = "_TEST-WO-MULTI"
		frappe.db.sql(
			"""insert into `tabSD YRP Material Request`
			(name, docstatus, against, against_id, lot, posting_date)
			values (%s, 1, 'YRP Work Order', %s, 'LOT-M', %s)""",
			(mr_name, wo_name, today()),
		)
		for idx, (ref, item, qty) in enumerate(
			[("D-A", "Yarn-A", 100), ("D-B", "Accessory-B", 50)], start=1
		):
			frappe.db.sql(
				"""insert into `tabSD YRP Material Request Item`
				(name, parent, parenttype, parentfield, idx, ref_docname, item_variant, lot, uom, requested_qty)
				values (%s, %s, 'SD YRP Material Request', 'items', %s, %s, %s, 'LOT-M', 'Nos', %s)""",
				(f"{mr_name}-{idx}", mr_name, idx, ref, item, qty),
			)

		frappe.db.sql(
			"""insert into `tabYRP Delivery Challan`
			(name, docstatus, work_order, lot, material_request, posting_date)
			values ('_TEST-DC-M1', 1, %s, 'LOT-M', %s, %s)""",
			(wo_name, mr_name, today()),
		)
		frappe.db.sql(
			"""insert into `tabYRP Delivery Challan Item`
			(name, parent, parenttype, parentfield, idx, ref_docname, item_variant, lot, qty, delivered_quantity)
			values ('_TEST-DCI-M1', '_TEST-DC-M1', 'YRP Delivery Challan', 'items', 1, 'D-A', 'Yarn-A', 'LOT-M', 100, 100)""",
		)

		s1 = get_mr_remaining_summary(mr_name)
		self.assertTrue(s1["has_remaining"])
		self.assertFalse(s1["is_fulfilled"])
		self.assertEqual(s1["rem_by_ref"]["D-A"], 0.0)
		self.assertEqual(s1["rem_by_ref"]["D-B"], 50.0)

		# While Item B still has remaining qty, creating another DC (even delivering above requested qty) is allowed
		fake_dc_b = frappe._dict(
			name=None,
			docstatus=0,
			work_order=wo_name,
			lot="LOT-M",
			material_request=mr_name,
			items=[frappe._dict(ref_docname="D-B", item_variant="Accessory-B", lot="LOT-M", qty=70, delivered_quantity=70)],
		)
		fake_dc_b.is_new = lambda: True
		validate_dc_against_material_request(fake_dc_b)

		frappe.db.sql(
			"""insert into `tabYRP Delivery Challan`
			(name, docstatus, work_order, lot, material_request, posting_date)
			values ('_TEST-DC-M2', 1, %s, 'LOT-M', %s, %s)""",
			(wo_name, mr_name, today()),
		)
		frappe.db.sql(
			"""insert into `tabYRP Delivery Challan Item`
			(name, parent, parenttype, parentfield, idx, ref_docname, item_variant, lot, qty, delivered_quantity)
			values ('_TEST-DCI-M2', '_TEST-DC-M2', 'YRP Delivery Challan', 'items', 1, 'D-B', 'Accessory-B', 'LOT-M', 50, 50)""",
		)

		s2 = get_mr_remaining_summary(mr_name)
		self.assertFalse(s2["has_remaining"])
		self.assertTrue(s2["is_fulfilled"])
		# Additional DCs remain allowed while the MR is submitted
		validate_dc_against_material_request(fake_dc_b)

	def test_cancelling_work_order_cancels_submitted_material_requests_and_dcs(self):
		ctx = self._find_funded_open_wo()
		if not ctx:
			self.skipTest("No funded open Work Order available on yrp.site.")

		existing_dcs = frappe.db.count("YRP Delivery Challan", {"work_order": ctx.name, "docstatus": 1})
		existing_grns = frappe.db.count(
			"YRP Goods Received Note", {"against": "YRP Work Order", "against_id": ctx.name, "docstatus": 1}
		)
		if existing_dcs or existing_grns:
			self.skipTest("Selected WO already has unrelated submitted DCs/GRNs.")

		defaults = get_material_request_defaults(against="YRP Work Order", against_id=ctx.name)
		target_row = next(r for r in defaults["items"] if r["ref_docname"] == ctx.deliverable_name)
		ws = save_material_request(
			{
				"against": "YRP Work Order",
				"against_id": ctx.name,
				"posting_date": today(),
				"items": [{**target_row, "requested_qty": 3}],
			},
			submit=True,
		)
		mr_name = ws["record"]["name"]

		from_address, to_warehouse, supplier_address = self._dc_addresses(ctx)
		dc = frappe.new_doc("YRP Delivery Challan")
		dc.work_order = ctx.name
		dc.material_request = mr_name
		dc.edit_posting_date_and_time = 1
		dc.posting_date = today()
		dc.posting_time = "23:40:00"
		dc.from_location = ctx.from_location
		dc.from_warehouse = ctx.from_warehouse
		dc.from_address = from_address
		dc.supplier = ctx.supplier
		dc.to_warehouse = to_warehouse
		dc.supplier_address = supplier_address
		dc.append(
			"items",
			{
				"item_variant": ctx.item_variant,
				"qty": 3,
				"delivered_quantity": 3,
				"uom": ctx.uom,
				"lot": ctx.lot,
				"received_type": ctx.received_type or "Accepted",
				"ref_doctype": "YRP Work Order Deliverables",
				"ref_docname": ctx.deliverable_name,
			},
		)
		dc.insert()
		dc.submit()

		# Cancelling WO is blocked while MR still has a submitted DC
		wo = frappe.get_doc("YRP Work Order", ctx.name)
		with self.assertRaisesRegex(frappe.ValidationError, "Delivery Challan"):
			wo.cancel()

		# Once the DC is cancelled, cancelling WO cancels the MR and WO cleanly
		dc.reload()
		dc.cancel()
		wo.reload()
		wo.cancel()
		self.assertEqual(wo.docstatus, 2)
		self.assertEqual(frappe.db.get_value("SD YRP Material Request", mr_name, "docstatus"), 2)
		self.assertEqual(frappe.db.get_value("YRP Delivery Challan", dc.name, "docstatus"), 2)

	def test_work_order_material_request_stock_entry_prefill_partial_full_and_cancel_cascade(self):
		from essdee_yrp.fabric_store.web_workspace import get_stock_operation_editor, save_stock_operation

		ctx = self._find_funded_open_wo()
		if not ctx:
			self.skipTest("No funded open Work Order available on yrp.site.")

		defaults = get_material_request_defaults(against="YRP Work Order", against_id=ctx.name)
		target_row = next(r for r in defaults["items"] if r["ref_docname"] == ctx.deliverable_name)
		ws = save_material_request(
			{
				"against": "YRP Work Order",
				"against_id": ctx.name,
				"posting_date": today(),
				"items": [{**target_row, "requested_qty": 6}],
			}
		)
		mr_name = ws["record"]["name"]
		self.assertFalse(ws["permissions"]["can_create_stock_entry"])

		# Draft MR cannot open Stock Entry editor
		with self.assertRaises(frappe.ValidationError):
			get_stock_operation_editor("stock_entry", source_context={"material_request": mr_name})

		ws = submit_material_request(mr_name, ws["record"]["modified"])
		self.assertTrue(ws["permissions"]["can_create_stock_entry"])

		# Prefilled Stock Entry editor carries material_request, WO against, lot & Accepted received_type defaults
		editor = get_stock_operation_editor("stock_entry", source_context={"material_request": mr_name})
		self.assertEqual(editor["defaults"]["material_request"], mr_name)
		self.assertEqual(editor["defaults"]["against"], "YRP Work Order")
		self.assertEqual(editor["defaults"]["against_id"], ctx.name)
		self.assertEqual(editor["default_dimensions"].get("lot"), ctx.lot)
		self.assertEqual(editor["default_dimensions"].get("received_type"), "Accepted")
		self.assertTrue(editor["item_groups"])

		# Prefilled items carry MR lot and default Accepted received_type; user edits qty to 2 for a partial Stock Entry
		editor_groups = editor["item_groups"]
		first_item = editor_groups[0]["items"][0]
		self.assertEqual(first_item["dimensions"].get("lot"), ctx.lot)
		self.assertEqual(first_item["dimensions"].get("received_type"), "Accepted")
		if ctx.received_type and ctx.received_type != "Accepted":
			first_item["dimensions"]["received_type"] = ctx.received_type
		for size_key, cell in (first_item.get("values") or {}).items():
			if isinstance(cell, dict) and cell.get("qty"):
				cell["qty"] = 2
				break

		saved_se1 = save_stock_operation(
			"stock_entry",
			{
				**editor["defaults"],
				"purpose": "Material Issue",
				"from_warehouse": ctx.from_warehouse,
				"to_warehouse": "",
				"edit_posting_date_and_time": 1,
				"posting_date": today(),
				"posting_time": "23:40:00",
				"item_details": editor_groups,
			},
			submit=True,
		)
		se1_name = saved_se1["record"]["name"]
		ws_mid = get_material_request_workspace(mr_name)
		self.assertEqual(ws_mid["items"][0]["delivered_qty"], 2.0)
		self.assertEqual(ws_mid["items"][0]["remaining_qty"], 4.0)
		self.assertEqual(ws_mid["record"]["stock_entry_count"], 1)
		self.assertEqual(ws_mid["stock_entries"][0]["name"], se1_name)
		self.assertTrue(ws_mid["permissions"]["can_create_stock_entry"])
		self.assertTrue(ws_mid["permissions"]["can_create_dc"])

		# Stock Entry #2 delivering 5 (> 4 remaining) is allowed and fulfills MR
		se2 = frappe.new_doc("YRP Stock Entry")
		se2.purpose = "Material Issue"
		se2.against = "YRP Work Order"
		se2.against_id = ctx.name
		se2.material_request = mr_name
		se2.edit_posting_date_and_time = 1
		se2.posting_date = today()
		se2.posting_time = "23:45:00"
		se2.from_warehouse = ctx.from_warehouse
		se2.append(
			"items",
			{
				"item": ctx.item_variant,
				"qty": 5,
				"uom": ctx.uom,
				"lot": ctx.lot,
				"received_type": ctx.received_type or "Accepted",
			},
		)
		se2.insert()
		se2.submit()
		ws_full = get_material_request_workspace(mr_name)
		self.assertTrue(ws_full["record"]["is_fulfilled"])
		self.assertTrue(ws_full["permissions"]["can_create_stock_entry"])
		self.assertTrue(ws_full["permissions"]["can_create_dc"])
		# Creating another Stock Entry after reaching requested qty is still allowed and pre-fills requested items
		editor_more = get_stock_operation_editor("stock_entry", source_context={"material_request": mr_name})
		self.assertEqual(editor_more["defaults"]["material_request"], mr_name)
		self.assertTrue(editor_more["item_groups"])

		# Cancelling se2 reopens remaining qty
		se2.reload()
		se2.cancel()
		ws_reopened = get_material_request_workspace(mr_name)
		self.assertFalse(ws_reopened["record"]["is_fulfilled"])
		self.assertTrue(ws_reopened["permissions"]["can_create_stock_entry"])

		# Cancelling MR is blocked while submitted se1 exists
		with self.assertRaisesRegex(frappe.ValidationError, "Stock Entry"):
			cancel_material_request(mr_name, ws_reopened["record"]["modified"])
		self.assertEqual(frappe.db.get_value("SD YRP Material Request", mr_name, "docstatus"), 1)

		# After cancelling se1, MR cancels cleanly
		se1_doc = frappe.get_doc("YRP Stock Entry", se1_name)
		se1_doc.cancel()
		ws_clear = get_material_request_workspace(mr_name)
		cancelled_ws = cancel_material_request(mr_name, ws_clear["record"]["modified"])
		self.assertEqual(cancelled_ws["record"]["docstatus"], 2)

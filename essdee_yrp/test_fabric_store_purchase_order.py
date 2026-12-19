from unittest import TestCase
from unittest.mock import MagicMock, patch

import frappe

from essdee_yrp.fabric_store.documents.purchase_order import (
	_approval_state,
	_capability_candidates,
	_related_documents,
	execute_purchase_order_command,
	get_purchase_order_default_dimensions,
	get_purchase_order_editor,
	get_purchase_order_workspace,
	save_purchase_order_document,
)


class TestFabricStorePurchaseOrder(TestCase):
	def test_editor_duplicate_returns_unsaved_copy_with_items(self):
		source = self.make_document(docstatus=1)
		source.naming_series = "PUR-ORD-.YYYY.-"
		duplicate = self.make_document(docstatus=0)
		duplicate.name = None
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order._get_purchase_order", return_value=source),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.new_doc", return_value=duplicate),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.has_permission", return_value=True),
			patch("essdee_yrp.fabric_store.documents.purchase_order.group_items_for_ui", return_value=[{"copy": "items"}]),
			patch("essdee_yrp.fabric_store.documents.purchase_order.get_stock_dimensions_for_ui", return_value=[]),
			patch("essdee_yrp.fabric_store.documents.purchase_order.get_effective_fields", return_value=[]),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.db.get_single_value", return_value=0),
		):
			editor = get_purchase_order_editor(source={"duplicate_from": source.name})

		self.assertEqual(editor["name"], "")
		self.assertEqual(editor["values"]["naming_series"], source.naming_series)
		self.assertEqual(editor["values"]["supplier"], source.supplier)
		self.assertEqual(editor["item_groups"], [{"copy": "items"}])
		self.assertEqual(
			editor["item_filters"],
			{
				"disabled": 0,
				"variant_of": ["is", "not set"],
				"is_purchase_item": 1,
			},
		)
		self.assertTrue(editor["permissions"]["can_create_item_price"])

	def test_default_dimensions_prefill_received_type_from_stock_settings(self):
		frappe_api = MagicMock()
		frappe_api.db.get_single_value.return_value = "Accepted"
		received_type = [{"fieldname": "lot"}, {"fieldname": "received_type"}]

		self.assertEqual(get_purchase_order_default_dimensions(received_type, frappe_api), {"received_type": "Accepted"})
		frappe_api.db.get_single_value.assert_called_once_with("YRP Stock Settings", "default_received_type")
		self.assertEqual(get_purchase_order_default_dimensions([{"fieldname": "lot"}], frappe_api), {})
		frappe_api.db.get_single_value.return_value = None
		self.assertEqual(get_purchase_order_default_dimensions(received_type, frappe_api), {})

	def test_plain_item_round_trips_through_shared_purchase_order_grouping(self):
		from yrp.stock.save_stock_items import group_items_for_ui, ungroup_items_from_ui

		meta = MagicMock()
		meta.get_field.side_effect = lambda fieldname: frappe._dict(
			fieldname=fieldname,
			fieldtype="Float" if fieldname not in {"uom", "tax"} else "Data",
		)
		plain_doc = frappe._dict(name="PLAIN-ITEM", attributes=[])
		attribute_details = {
			"item": "PLAIN-ITEM",
			"attributes": [],
			"primary_attribute": "",
			"primary_attribute_values": [],
			"dependent_attribute": "",
			"default_uom": "Nos",
		}
		with (
			patch("yrp.stock.save_stock_items.get_dimension_fieldnames", return_value=[]),
			patch("yrp.stock.save_stock_items.frappe.get_meta", return_value=meta),
			patch("yrp.stock.save_stock_items.frappe.get_doc", return_value=plain_doc),
			patch("yrp.yrp.doctype.yrp_item.yrp_item.get_parent_item", return_value="PLAIN-ITEM"),
			patch("yrp.yrp.doctype.yrp_item.yrp_item.get_attribute_details", return_value=attribute_details),
		):
			grouped = group_items_for_ui(
				[{"item_code": "PLAIN-ITEM", "qty": 3, "uom": "Nos", "row_index": 0}],
				"Purchase Order",
			)

		self.assertEqual(grouped[0]["primary_attribute"], "")
		self.assertEqual(grouped[0]["items"][0]["name"], "PLAIN-ITEM")
		self.assertEqual(grouped[0]["items"][0]["values"]["default"]["qty"], 3)
		with (
			patch("yrp.stock.save_stock_items.get_dimension_fieldnames", return_value=[]),
			patch("yrp.stock.save_stock_items.frappe.get_meta", return_value=meta),
			patch("yrp.stock.save_stock_items._resolve_or_create_variant", return_value="PLAIN-ITEM"),
		):
			rows = ungroup_items_from_ui(grouped, "Purchase Order")

		self.assertEqual(rows[0]["item_code"], "PLAIN-ITEM")
		self.assertEqual(rows[0]["qty"], 3)
	def make_document(self, *, docstatus=1, status="To Receive", open_status="Open"):
		doc = frappe._dict(
			doctype="Purchase Order",
			name="YRP-PO-1",
			docstatus=docstatus,
			modified="2026-10-06 10:00:00",
			status=status,
			open_status=open_status,
			is_yrp_managed=1,
			supplier="SUPPLIER-1",
			total_qty=12,
			total=1200,
			total_discount=60,
			net_total=1140,
			total_tax=57,
			total_taxes_and_charges=57,
			grand_total=1197,
			items=[frappe._dict(item_code="ITEM-S", qty=12, rate=100, tax=5, row_index=0)],
			sd_lot=[frappe._dict(lot="LOT-1")],
		)
		doc.check_permission = MagicMock()
		doc.meta = MagicMock()
		doc.meta.fields = [
			frappe._dict(fieldname="supplier", label="Supplier", fieldtype="Link", options="Supplier", hidden=0, read_only=0, reqd=1),
			frappe._dict(fieldname="grand_total", label="Grand Total", fieldtype="Currency", hidden=0, read_only=1, reqd=0),
			frappe._dict(fieldname="sd_lot", label="Linked Lots", fieldtype="Table MultiSelect", hidden=0, read_only=0, reqd=0),
		]
		doc.meta.get_field.side_effect = lambda fieldname: next(
			(field for field in doc.meta.fields if field.fieldname == fieldname),
			None,
		)
		return doc

	def permission_side_effect(self, doctype, ptype="read", **_kwargs):
		if doctype == "YRP Delivery Challan" and ptype == "create":
			return False
		return True

	def test_workspace_returns_effective_fields_controller_totals_and_item_matrix(self):
		doc = self.make_document()
		groups = [{"items": [{"name": "ITEM", "values": {"S": {"qty": 12, "rate": 100, "tax": 5}}}]}]
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order._get_purchase_order", return_value=doc),
			patch("essdee_yrp.fabric_store.documents.common.get_permitted_fields", return_value=["supplier", "grand_total"]),
			patch("essdee_yrp.fabric_store.documents.common.frappe.has_permission", side_effect=self.permission_side_effect),
			patch("essdee_yrp.fabric_store.documents.common.get_document_print_formats", return_value=[]),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.has_permission", side_effect=self.permission_side_effect),
			patch("essdee_yrp.fabric_store.documents.purchase_order.group_items_for_ui", return_value=groups),
			patch("essdee_yrp.fabric_store.documents.purchase_order.get_purchase_order_defaults", return_value={"items": [{"quantity": 2}]}),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.get_roles", return_value=["Purchase Manager"]),
		):
			workspace = get_purchase_order_workspace(doc.name)

		self.assertEqual(workspace["fields"][0]["fieldname"], "supplier")
		self.assertEqual(workspace["matrices"], {"items": groups})
		self.assertEqual(
			{total["fieldname"]: total["value"] for total in workspace["totals"]},
			{
				"total_qty": 12,
				"total": 1200,
				"total_discount": 60,
				"net_total": 1140,
				"total_tax": 57,
				"total_taxes_and_charges": 57,
				"grand_total": 1197,
			},
		)
		self.assertIn("close", workspace["capabilities"])
		self.assertIn("create_goods_received_note", workspace["capabilities"])
		self.assertNotIn("create_delivery_challan", workspace["capabilities"])
		self.assertEqual(workspace["linked_lots"], ["LOT-1"])

	def test_web_adapter_keeps_authoritative_supplier_notification_capabilities(self):
		doc = self.make_document()
		adapter = MagicMock()
		adapter.frappe.has_permission.return_value = True
		adapter._permission_flags.return_value = {"can_create": True}
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.get_roles", return_value=[]),
			patch(
				"essdee_yrp.fabric_store.documents.purchase_order.get_supplier_notification_capabilities",
				return_value={"sms": True, "whatsapp": True},
			) as notifications,
		):
			capabilities = _capability_candidates(doc, {}, {"can_create": False}, adapter)

		notifications.assert_called_once_with(
			doc,
			"Purchase Order",
			hidden_statuses={"Closed", "Cancelled", "Partially Cancelled"},
		)
		self.assertTrue(capabilities["prepare_sms"]["eligible"])
		self.assertTrue(capabilities["prepare_whatsapp"]["eligible"])

	def test_related_documents_use_exact_purchase_order_links(self):
		doc = self.make_document()
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.has_permission", return_value=True),
			patch(
				"essdee_yrp.fabric_store.documents.purchase_order.frappe.get_all",
				side_effect=[["DC-PO-1"], ["GRN-PO-1"]],
			) as get_all,
			patch(
				"essdee_yrp.fabric_store.documents.purchase_order.frappe.get_list",
				side_effect=[
					[frappe._dict(name="DC-PO-1", docstatus=1)],
					[frappe._dict(name="GRN-PO-1", docstatus=0)],
				],
			) as get_list,
		):
			related = _related_documents(doc)

		self.assertEqual(related["delivery_challans"][0]["name"], "DC-PO-1")
		self.assertEqual(related["goods_received_notes"][0]["name"], "GRN-PO-1")
		self.assertEqual(get_all.call_args_list[0].kwargs["filters"], {"purchase_order": doc.name})
		self.assertEqual(
			get_all.call_args_list[1].kwargs["filters"],
			{"against": "Purchase Order", "against_id": doc.name},
		)
		self.assertEqual(get_list.call_args_list[0].kwargs["filters"], {"name": ["in", ["DC-PO-1"]]})
		self.assertEqual(get_list.call_args_list[1].kwargs["filters"], {"name": ["in", ["GRN-PO-1"]]})

	def test_related_documents_are_not_suppressed_by_web_adapter(self):
		doc = self.make_document(status="Completed")
		adapter = MagicMock()
		adapter.frappe.has_permission.return_value = True
		with patch(
			"essdee_yrp.fabric_store.documents.purchase_order._permission_filtered_related_rows",
			side_effect=[[{"name": "DC-PO-1", "docstatus": 1}], [{"name": "GRN-PO-1", "docstatus": 1}]],
		) as related_rows:
			related = _related_documents(doc, adapter)

		self.assertEqual(related["delivery_challans"][0]["name"], "DC-PO-1")
		self.assertEqual(related["goods_received_notes"][0]["name"], "GRN-PO-1")
		self.assertEqual(
			related_rows.call_args_list[1].args,
			("YRP Goods Received Note", {"against": "Purchase Order", "against_id": doc.name}),
		)

	def test_approval_capabilities_follow_pending_state_role_and_live_request(self):
		doc = self.make_document(docstatus=0, status="Pending Approval")
		doc.is_development = 1
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order._get_purchase_order", return_value=doc),
			patch("essdee_yrp.fabric_store.documents.purchase_order.get_workspace_base") as base,
			patch("essdee_yrp.fabric_store.documents.purchase_order.group_items_for_ui", return_value=[]),
			patch("essdee_yrp.fabric_store.documents.purchase_order.get_live_request", return_value=None),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.get_roles", return_value=["System Manager"]),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.has_permission", return_value=True),
		):
			base.side_effect = lambda _doc, **kwargs: {
				"record": {"doctype": "Purchase Order", "name": doc.name, "docstatus": 0, "status": "Draft", "modified": doc.modified},
				"fields": [], "totals": [],
				"permissions": {"can_read": True, "can_create": True, "can_write": True, "can_submit": True, "can_cancel": False, "can_amend": False, "can_print": False},
				"capabilities": {
					name: {key: value for key, value in spec.items() if key not in {"permission", "eligible"}}
					for name, spec in kwargs["capabilities"].items()
					if spec.get("eligible", True)
				},
				"print_formats": [],
			}
			workspace = get_purchase_order_workspace(doc.name)

		self.assertTrue(workspace["approval"]["pending_approval"])
		for capability in ["send_approval_request", "approve", "reject"]:
			self.assertIn(capability, workspace["capabilities"])

	def test_send_request_hidden_without_production_order_or_development(self):
		doc = self.make_document(docstatus=0, status="Pending Approval")
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order.get_live_request", return_value=None),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.get_roles", return_value=["System Manager"]),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.has_permission", return_value=True),
		):
			blocked = _approval_state(doc)
			blocked_capabilities = _capability_candidates(doc, blocked, {"can_create": False})
			doc.production_orders = [frappe._dict(production_order="PPO-1")]
			linked_capabilities = _capability_candidates(doc, _approval_state(doc), {"can_create": False})

		self.assertIn("Development", blocked["send_blocked_reason"])
		self.assertFalse(blocked_capabilities["send_approval_request"]["eligible"])
		self.assertTrue(blocked_capabilities["approve"]["eligible"])
		self.assertTrue(linked_capabilities["send_approval_request"]["eligible"])

	def test_close_capability_follows_configured_manager_role(self):
		doc = self.make_document()
		for roles, eligible in ((["Stock User"], True), (["Purchase Manager"], False)):
			with (
				patch("yrp.attribute_links.get_single_value", return_value="Stock User"),
				patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.get_roles", return_value=roles),
				patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.has_permission", return_value=True),
				patch(
					"essdee_yrp.fabric_store.documents.purchase_order.get_supplier_notification_capabilities",
					return_value={"sms": False, "whatsapp": False},
				),
			):
				capabilities = _capability_candidates(doc, {}, {})

			self.assertEqual(capabilities["close"]["eligible"], eligible)

	def test_live_request_and_missing_approver_role_remove_approval_actions(self):
		doc = self.make_document(docstatus=0, status="Pending Approval")
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order._get_purchase_order", return_value=doc),
			patch("essdee_yrp.fabric_store.documents.purchase_order.get_workspace_base") as base,
			patch("essdee_yrp.fabric_store.documents.purchase_order.group_items_for_ui", return_value=[]),
			patch("essdee_yrp.fabric_store.documents.purchase_order.get_live_request", return_value=frappe._dict(name="REQ-1", status="Pending")),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.get_roles", return_value=["Purchase User"]),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.has_permission", return_value=True),
		):
			base.side_effect = lambda _doc, **kwargs: {
				"record": {}, "fields": [], "totals": [], "permissions": {},
				"capabilities": {
					name: spec for name, spec in kwargs["capabilities"].items() if spec.get("eligible", True)
				},
				"print_formats": [],
			}
			workspace = get_purchase_order_workspace(doc.name)

		for capability in ["save", "submit", "send_approval_request", "approve", "reject"]:
			self.assertNotIn(capability, workspace["capabilities"])

	def test_pending_approval_never_exposes_plain_submit(self):
		doc = self.make_document(docstatus=0, status="Pending Approval")
		capabilities = _capability_candidates(
			doc,
			{"pending_approval": True, "live_request": None},
			{"can_create": False},
		)

		self.assertFalse(capabilities["submit"]["eligible"])
		self.assertTrue(capabilities["save"]["eligible"])

	def test_forged_submit_is_rejected_before_insert(self):
		doc = MagicMock()
		doc.doctype = "Purchase Order"
		doc.name = "YRP-PO-NEW"
		doc.docstatus = 0
		doc.get.side_effect = lambda key, default=None: getattr(doc, key, default)

		def permissions(_doctype, ptype="read", **_kwargs):
			if ptype == "submit":
				raise frappe.PermissionError
			return True

		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.has_permission", side_effect=permissions),
			patch("essdee_yrp.fabric_store.documents.purchase_order.frappe.new_doc", return_value=doc),
			self.assertRaises(frappe.PermissionError),
		):
			save_purchase_order_document(
				{"supplier": "SUPPLIER-1", "item_details": [{"items": [{"name": "ITEM"}]}]},
				submit=True,
			)

		doc.insert.assert_not_called()
		doc.submit.assert_not_called()

	def test_save_defaults_item_procurement_details_from_visible_header(self):
		rows = [
			{
				"item_code": "ITEM-S",
				"qty": 4,
				"schedule_date": None,
				"expected_delivery_date": None,
				"delivery_location": None,
			}
		]
		doc = MagicMock()
		doc.doctype = "Purchase Order"
		doc.name = "YRP-PO-NEW"
		doc.docstatus = 0
		doc.get.side_effect = lambda key, default=None: getattr(doc, key, default)
		adapter = MagicMock()
		adapter.frappe.has_permission.return_value = True
		adapter.frappe.new_doc.return_value = doc
		adapter.ungroup_items_from_ui.return_value = rows
		adapter.get_purchase_order_workspace.return_value = {"record": {"name": doc.name}}

		save_purchase_order_document(
			{
				"naming_series": "PUR-ORD-.YYYY.-",
				"supplier": "SUPPLIER-1",
				"transaction_date": "2026-10-05",
				"schedule_date": "2026-10-14",
				"default_delivery_location": "S-0005",
				"set_warehouse": "S-0005",
				"item_details": [{"items": [{"name": "ITEM", "values": {"default": {"qty": 4}}}]}],
			},
			_adapter=adapter,
		)

		self.assertEqual(rows[0]["delivery_location"], "S-0005")
		self.assertEqual(rows[0]["schedule_date"], "2026-10-14")
		self.assertEqual(rows[0]["expected_delivery_date"], "2026-10-14")
		self.assertEqual(doc.update.call_args.args[0]["naming_series"], "PUR-ORD-.YYYY.-")

	def test_save_explains_hidden_item_required_by_with_item_and_dates(self):
		rows = [
			{
				"item_code": "Yarn 34's GL-Greige",
				"qty": 60,
				"schedule_date": "2026-09-10",
				"expected_delivery_date": "2026-09-10",
				"delivery_location": "S-0005",
			}
		]
		doc = MagicMock()
		doc.doctype = "Purchase Order"
		doc.name = "PO-2627-1083"
		doc.docstatus = 0
		doc.get.side_effect = lambda key, default=None: getattr(doc, key, default)
		adapter = MagicMock()
		adapter.frappe.has_permission.return_value = True
		adapter.frappe.new_doc.return_value = doc
		adapter.ungroup_items_from_ui.return_value = rows

		with self.assertRaisesRegex(
			frappe.ValidationError,
			"Yarn 34's GL-Greige.*10-09-2026.*05-10-2026.*Required By",
		):
			save_purchase_order_document(
				{
					"supplier": "SUPPLIER-1",
					"transaction_date": "2026-10-05",
					"schedule_date": "2026-10-14",
					"default_delivery_location": "S-0005",
					"set_warehouse": "S-0005",
					"item_details": [{"items": [{"name": "Yarn 34's GL", "values": {"default": {"qty": 60}}}]}],
				},
				_adapter=adapter,
			)

		doc.insert.assert_not_called()

	def test_forged_approve_is_rejected_by_authoritative_approval_service(self):
		doc = self.make_document(docstatus=0, status="Pending Approval")
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order._get_purchase_order", return_value=doc),
			patch("essdee_yrp.fabric_store.documents.purchase_order.approve_purchase_order", side_effect=frappe.PermissionError),
			self.assertRaises(frappe.PermissionError),
		):
				execute_purchase_order_command(doc.name, "approve", expected_modified=doc.modified)

	def test_reject_requires_and_forwards_an_audit_reason(self):
		doc = self.make_document(docstatus=0, status="Pending Approval")
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order._get_purchase_order", return_value=doc),
			patch("essdee_yrp.fabric_store.documents.purchase_order.reject_purchase_order") as reject,
			patch(
				"essdee_yrp.fabric_store.documents.purchase_order.get_purchase_order_workspace",
				return_value={"record": {"name": doc.name}},
			),
			self.assertRaises(frappe.ValidationError),
		):
			execute_purchase_order_command(
				doc.name,
				"reject",
				{"reason": "   "},
				expected_modified=doc.modified,
			)

		reject.assert_not_called()
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order._get_purchase_order", return_value=doc),
			patch("essdee_yrp.fabric_store.documents.purchase_order.reject_purchase_order") as reject,
			patch(
				"essdee_yrp.fabric_store.documents.purchase_order.get_purchase_order_workspace",
				return_value={"record": {"name": doc.name}},
			),
		):
			execute_purchase_order_command(
				doc.name,
				"reject",
				{"reason": "Rate exceeds the approved budget"},
				expected_modified=doc.modified,
			)

		reject.assert_called_once_with(doc.name, reason="Rate exceeds the approved budget")

	def test_send_approval_request_reaches_approval_service_not_notification_dispatch(self):
		doc = self.make_document(docstatus=0, status="Pending Approval")
		refreshed = {"record": {"name": doc.name, "status": "Pending Approval"}}
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order._get_purchase_order", return_value=doc),
			patch("essdee_yrp.fabric_store.documents.purchase_order.send_purchase_order_request") as send_request,
			patch("essdee_yrp.fabric_store.documents.purchase_order.send_supplier_notification") as notify,
			patch("essdee_yrp.fabric_store.documents.purchase_order.get_purchase_order_workspace", return_value=refreshed),
		):
			result = execute_purchase_order_command(
				doc.name,
				"send_approval_request",
				expected_modified=doc.modified,
			)

		send_request.assert_called_once_with(doc.name)
		notify.assert_not_called()
		self.assertEqual(result, refreshed)

	def test_close_reopen_and_linked_lots_delegate_to_domain_services(self):
		doc = self.make_document()
		refreshed = {"record": {"name": doc.name}}
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order._get_purchase_order", return_value=doc),
			patch("essdee_yrp.fabric_store.documents.purchase_order.close_purchase_order") as close,
			patch("essdee_yrp.fabric_store.documents.purchase_order.reopen_purchase_order") as reopen,
			patch("essdee_yrp.fabric_store.documents.purchase_order.update_po_lot_links") as update_lots,
			patch("essdee_yrp.fabric_store.documents.purchase_order.get_purchase_order_workspace", return_value=refreshed),
		):
			self.assertEqual(execute_purchase_order_command(doc.name, "close", expected_modified=doc.modified), refreshed)
			self.assertEqual(execute_purchase_order_command(doc.name, "reopen", expected_modified=doc.modified), refreshed)
			self.assertEqual(
				execute_purchase_order_command(
					doc.name,
					"update_linked_lots",
					{"add_lots": ["LOT-2"], "remove_lots": ["LOT-1"], "comment": "Change mill lot"},
					expected_modified=doc.modified,
				),
				refreshed,
			)

		close.assert_called_once_with(doc.name)
		reopen.assert_called_once_with(doc.name)
		update_lots.assert_called_once_with(
			doc.name,
			add_lots=["LOT-2"],
			remove_lots=["LOT-1"],
			comment="Change mill lot",
		)

	def test_notification_commands_delegate_to_existing_supplier_services(self):
		doc = self.make_document()
		prepared = {"channel": "sms", "context": {"templates": [{"name": "PO"}]}}
		sent = {"channel": "whatsapp", "result": {"ok": True}}
		with (
			patch("essdee_yrp.fabric_store.documents.purchase_order._get_purchase_order", return_value=doc),
			patch("essdee_yrp.fabric_store.documents.purchase_order.prepare_supplier_notification", return_value=prepared) as prepare,
			patch("essdee_yrp.fabric_store.documents.purchase_order.send_supplier_notification", return_value=sent) as send,
		):
			self.assertEqual(
				execute_purchase_order_command(doc.name, "prepare_sms", expected_modified=doc.modified),
				prepared,
			)
			payload = {"template_name": "po_ready", "language_code": "en", "mobile_no": "9944405056"}
			self.assertEqual(
				execute_purchase_order_command(doc.name, "send_whatsapp", payload, doc.modified),
				sent,
			)

		prepare.assert_called_once_with(
			doc,
			"Purchase Order",
			"sms",
			hidden_statuses={"Closed", "Cancelled", "Partially Cancelled"},
		)
		send.assert_called_once_with(
			doc,
			"Purchase Order",
			"whatsapp",
			payload,
			hidden_statuses={"Closed", "Cancelled", "Partially Cancelled"},
		)

	def _draft_po_mock(self, **initial):
		state = {
			"doctype": "Purchase Order",
			"name": "YRP-PO-2026-00109",
			"docstatus": 0,
			"modified": "2026-12-19 14:28:39",
			"company": "Essdee Knitting Mills Private Limited",
			"supplier": "Sree Bhairavar Print Pack",
			"supplier_address": "Sree Bhairavar Print Pack-Billing",
			"supplier_gstin": "33AEMFS5475H1ZM",
			"taxes_and_charges": "Input GST In-state - EKMPL",
			"taxes": [
				{"account_head": "Input CGST - EKMPL", "rate": 2.5, "gst_tax_type": "cgst"},
				{"account_head": "Input SGST - EKMPL", "rate": 2.5, "gst_tax_type": "sgst"},
			],
		}
		state.update(initial)
		doc = MagicMock()
		doc.doctype = state["doctype"]
		doc.name = state["name"]
		doc.docstatus = state["docstatus"]
		doc.modified = state["modified"]
		doc.get.side_effect = lambda key, default=None: state.get(key, default)
		doc.set.side_effect = lambda key, value: state.__setitem__(key, value)
		doc.update.side_effect = lambda values: state.update(values)
		return doc, state

	def test_save_refreshes_gst_and_taxes_when_draft_supplier_changes(self):
		doc, state = self._draft_po_mock()
		adapter = MagicMock()
		adapter.frappe.has_permission.return_value = True
		adapter._get_supported_document.return_value = doc
		adapter.ungroup_items_from_ui.return_value = [{"item_code": "FAB-1", "qty": 10}]
		adapter.get_purchase_order_workspace.return_value = {"record": {"name": doc.name}}
		adapter.get_supplier_party_details.return_value = {
			"supplier_address": "Texline Fab-Billing",
			"supplier_gstin": "24AAXFT7372F1ZL",
			"gst_category": "Registered Regular",
			"place_of_supply": "33-Tamil Nadu",
			"tax_category": "",
			"taxes_and_charges": "Input GST Out-state - EKMPL",
			"taxes": [{"account_head": "Input IGST - EKMPL", "rate": 5.0}],
		}

		save_purchase_order_document(
			{
				"supplier": "Texline Fab",
				"company": "Essdee Knitting Mills Private Limited",
				"transaction_date": "2026-12-19",
				"item_details": [{"items": [{"name": "FAB-1", "values": {"default": {"qty": 10}}}]}],
			},
			name=doc.name,
			expected_modified=doc.modified,
			_adapter=adapter,
		)

		self.assertEqual(state["supplier_address"], "Texline Fab-Billing")
		self.assertEqual(state["supplier_gstin"], "24AAXFT7372F1ZL")
		self.assertEqual(state["taxes_and_charges"], "Input GST Out-state - EKMPL")
		self.assertEqual(state["taxes"], [{"account_head": "Input IGST - EKMPL", "rate": 5.0}])
		doc.save.assert_called_once()

	def test_save_heals_stale_gstin_and_instate_taxes_for_interstate_supplier(self):
		doc, state = self._draft_po_mock(
			supplier="Texline Fab",
			supplier_address="Texline Fab-Billing",
			supplier_gstin="33AEMFS5475H1ZM",
		)
		adapter = MagicMock()
		adapter.frappe.has_permission.return_value = True
		adapter._get_supported_document.return_value = doc
		adapter.ungroup_items_from_ui.return_value = [{"item_code": "FAB-1", "qty": 10}]
		adapter.get_purchase_order_workspace.return_value = {"record": {"name": doc.name}}
		adapter.get_supplier_party_details.return_value = {
			"supplier_address": "Texline Fab-Billing",
			"supplier_gstin": "24AAXFT7372F1ZL",
			"taxes_and_charges": "Input GST Out-state - EKMPL",
			"taxes": [{"account_head": "Input IGST - EKMPL", "rate": 5.0}],
		}

		save_purchase_order_document(
			{
				"supplier": "Texline Fab",
				"company": "Essdee Knitting Mills Private Limited",
				"transaction_date": "2026-12-19",
				"item_details": [{"items": [{"name": "FAB-1", "values": {"default": {"qty": 10}}}]}],
			},
			name=doc.name,
			expected_modified=doc.modified,
			_adapter=adapter,
		)

		self.assertEqual(state["supplier_gstin"], "24AAXFT7372F1ZL")
		self.assertEqual(state["taxes_and_charges"], "Input GST Out-state - EKMPL")
		self.assertEqual(state["taxes"], [{"account_head": "Input IGST - EKMPL", "rate": 5.0}])

	def test_save_preserves_custom_compatible_tax_template_when_supplier_unchanged(self):
		custom_taxes = [{"account_head": "Input IGST - EKMPL", "rate": 5.0, "gst_tax_type": "igst"}]
		doc, state = self._draft_po_mock(
			supplier="Texline Fab",
			supplier_address="Texline Fab-Billing",
			supplier_gstin="24AAXFT7372F1ZL",
			taxes_and_charges="Input GST RCM Out-state - EKMPL",
			taxes=custom_taxes,
		)
		adapter = MagicMock()
		adapter.frappe.has_permission.return_value = True
		adapter._get_supported_document.return_value = doc
		adapter.ungroup_items_from_ui.return_value = [{"item_code": "FAB-1", "qty": 10}]
		adapter.get_purchase_order_workspace.return_value = {"record": {"name": doc.name}}
		adapter.get_supplier_party_details.return_value = {
			"supplier_address": "Texline Fab-Billing",
			"supplier_gstin": "24AAXFT7372F1ZL",
			"taxes_and_charges": "Input GST Out-state - EKMPL",
			"taxes": [{"account_head": "Input IGST - EKMPL", "rate": 5.0}],
		}

		save_purchase_order_document(
			{
				"supplier": "Texline Fab",
				"company": "Essdee Knitting Mills Private Limited",
				"transaction_date": "2026-12-19",
				"item_details": [{"items": [{"name": "FAB-1", "values": {"default": {"qty": 10}}}]}],
			},
			name=doc.name,
			expected_modified=doc.modified,
			_adapter=adapter,
		)

		self.assertEqual(state["taxes_and_charges"], "Input GST RCM Out-state - EKMPL")
		self.assertEqual(state["taxes"], custom_taxes)

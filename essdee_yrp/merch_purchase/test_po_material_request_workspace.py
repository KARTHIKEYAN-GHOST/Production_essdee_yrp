import frappe
from frappe.utils import flt

from essdee_yrp.api.duplicate import build_duplicate_values
from essdee_yrp.essdee_yrp.doctype.sd_yrp_po_material_request.sd_yrp_po_material_request import (
	make_purchase_order,
)
from essdee_yrp.essdee_yrp.doctype.sd_yrp_po_material_request.test_sd_yrp_po_material_request import (
	TestSDYRPPOMaterialRequest,
)
from essdee_yrp.fabric_store.documents.purchase_order import (
	get_purchase_order_editor,
	save_purchase_order_document,
)
from essdee_yrp.fabric_store.web_workspace import change_document_status
from essdee_yrp.merch_purchase import po_material_request_workspace as workspace


class TestPOMaterialRequestWorkspace(TestSDYRPPOMaterialRequest):
	def _values(self, *lots):
		doc = self._request(*lots)
		return {
			"posting_date": "2026-12-03",
			"lots": [{"lot": lot.name} for lot in lots],
			"cloth_programs": [row.as_dict() for row in doc.cloth_programs],
		}

	def test_preview_is_read_only_and_uses_add_weight_for_yarn(self):
		values = self._values(self.lot_a)
		row = next(row for row in values["cloth_programs"] if row["colour"] == self.red)
		row["additional_weight"] = 10
		before = frappe.db.count("SD YRP PO Material Request")
		preview = workspace.preview_po_material_request(values)
		self.assertEqual(frappe.db.count("SD YRP PO Material Request"), before)
		self.assertEqual(self._preview_yarn_qty(preview, self.lot_a.name, self.red), 20)

	def _preview_yarn_qty(self, preview, lot, colour):
		return sum(
			flt(row["qty"]) for row in preview["yarns"] if row["lot"] == lot and row["yarn_colour"] == colour
		)

	def test_save_new_update_and_stale_modified_guard(self):
		values = self._values(self.lot_a)
		saved = workspace.save_po_material_request(values)
		name = saved["record"]["name"]
		red = next(row for row in values["cloth_programs"] if row["colour"] == self.red)
		red["additional_weight"] = 10
		updated = workspace.save_po_material_request(values, name, saved["record"]["modified"])
		self.assertEqual(self._preview_yarn_qty(updated, self.lot_a.name, self.red), 20)
		with self.assertRaises(frappe.TimestampMismatchError):
			workspace.save_po_material_request(values, name, "2000-01-01 00:00:00")

	def test_fetch_yarns_resets_add_weight_to_lot_saved_values(self):
		values = self._values(self.lot_a)
		next(row for row in values["cloth_programs"] if row["colour"] == self.red)["additional_weight"] = 7
		saved = workspace.save_po_material_request(values)
		saved = workspace.submit_po_material_request(saved["record"]["name"], saved["record"]["modified"])
		fetched = workspace.fetch_po_material_request_yarns({"lots": [{"lot": self.lot_a.name}]})
		red_row = next(row for row in fetched["cloth_programs"] if row["colour"] == self.red)
		self.assertEqual(flt(red_row["additional_weight"]), 7)

	def test_submit_cancel_and_delete_draft(self):
		values = self._values(self.lot_a, self.lot_b)
		next(
			row
			for row in values["cloth_programs"]
			if row["lot"] == self.lot_a.name and row["colour"] == self.red
		)["additional_weight"] = 10
		draft = workspace.save_po_material_request(values)
		submitted = workspace.submit_po_material_request(draft["record"]["name"], draft["record"]["modified"])
		self.assertEqual(submitted["record"]["docstatus"], 1)
		self.assertEqual(submitted["permissions"]["can_cancel"], True)
		self.lot_a.reload()
		additions = frappe.parse_json(self.lot_a.cloth_program_additions)["totals"]
		self.assertIn(10, [flt(row["additional_weight"]) for row in additions if row["colour"] == self.red])
		cancelled = workspace.cancel_po_material_request(
			submitted["record"]["name"], submitted["record"]["modified"]
		)
		self.assertEqual(cancelled["record"]["docstatus"], 2)
		to_delete = workspace.save_po_material_request(self._values(self.lot_a))
		self.assertTrue(
			workspace.delete_po_material_request(
				to_delete["record"]["name"], to_delete["record"]["modified"]
			)["deleted"]
		)
		with self.assertRaises(frappe.PermissionError):
			workspace.delete_po_material_request(cancelled["record"]["name"], cancelled["record"]["modified"])

	def test_capability_permissions_and_purchase_order_source_prefill(self):
		capabilities = workspace.get_po_material_request_list_capabilities()
		self.assertTrue(capabilities["can_read"])
		self.assertTrue(capabilities["can_create"])
		request = workspace.save_po_material_request(self._values(self.lot_a))
		submitted = workspace.submit_po_material_request(
			request["record"]["name"], request["record"]["modified"]
		)
		supplier = frappe.db.get_value("Supplier", {}, "name")
		payload = get_purchase_order_editor(
			source={
				"po_material_request": submitted["record"]["name"],
				"delivery_location": supplier,
				"delivery_date": "2026-12-10",
			}
		)
		self.assertTrue(payload["item_groups"])
		rows = [row for group in payload["item_groups"] for row in group.get("items", [])]
		self.assertEqual(
			sorted((row["dimensions"]["lot"], flt(row["values"]["default"]["qty"])) for row in rows),
			sorted((row["lot"], flt(row["qty"])) for row in submitted["yarns"]),
		)
		self.assertEqual(payload["values"]["default_delivery_location"], supplier)
		self.assertEqual(payload["values"]["schedule_date"], "2026-12-10")

	def test_save_keeps_the_ticked_colours_and_supplier(self):
		supplier = frappe.db.get_value("Supplier", {}, "name")
		values = {**self._values(self.lot_a), "supplier": supplier}
		next(row for row in values["cloth_programs"] if row["colour"] == self.red)["selected"] = 0
		saved = workspace.save_po_material_request(values)
		reloaded = workspace.get_po_material_request_workspace(saved["record"]["name"])
		self.assertEqual(reloaded["record"]["supplier"], supplier)
		self.assertEqual(
			{(row["colour"], row["selected"]) for row in reloaded["cloth_programs"]},
			{(self.red, 0), (self.navy, 1)},
		)
		self.assertEqual(self._preview_yarn_qty(reloaded, self.lot_a.name, self.red), 0)
		self.assertEqual(self._preview_yarn_qty(reloaded, self.lot_a.name, self.greige), 10)

	def test_rows_without_a_selection_default_to_ticked(self):
		values = self._values(self.lot_a)
		for row in values["cloth_programs"]:
			row.pop("selected", None)
		preview = workspace.preview_po_material_request(values)
		self.assertEqual({row["selected"] for row in preview["cloth_programs"]}, {1})
		self.assertEqual(self._preview_yarn_qty(preview, self.lot_a.name, self.red), 15)

	def test_submit_and_save_need_a_draft(self):
		draft = workspace.save_po_material_request(self._values(self.lot_a))
		submitted = workspace.submit_po_material_request(draft["record"]["name"], draft["record"]["modified"])
		name, modified = submitted["record"]["name"], submitted["record"]["modified"]
		with self.assertRaises(frappe.PermissionError):
			workspace.submit_po_material_request(name, modified)
		with self.assertRaises(frappe.PermissionError):
			workspace.save_po_material_request(self._values(self.lot_a), name, modified)

	def test_user_without_access_cannot_preview_or_write(self):
		values = self._values(self.lot_a)
		draft = workspace.save_po_material_request(values)
		frappe.set_user("Guest")
		try:
			for call in (
				lambda: workspace.preview_po_material_request(values),
				lambda: workspace.fetch_po_material_request_yarns(values),
				lambda: workspace.save_po_material_request(values),
				lambda: workspace.get_po_material_request_workspace(draft["record"]["name"]),
				lambda: workspace.get_po_material_request_purchase_orders([draft["record"]["name"]]),
				lambda: workspace.submit_po_material_request(
					draft["record"]["name"], draft["record"]["modified"]
				),
			):
				with self.assertRaises(frappe.PermissionError):
					call()
			self.assertEqual(
				workspace.get_po_material_request_list_capabilities(),
				{"can_read": False, "can_create": False},
			)
		finally:
			frappe.set_user("Administrator")

	def test_amend_cancelled_request_keeps_ticks_add_weight_and_sets_amended_from(self):
		supplier = frappe.db.get_value("Supplier", {}, "name")
		values = {**self._values(self.lot_a, self.lot_b), "supplier": supplier}
		for row in values["cloth_programs"]:
			if row["lot"] == self.lot_a.name and row["colour"] == self.red:
				row["selected"] = 0
				row["additional_weight"] = 10
			if row["lot"] == self.lot_b.name and row["colour"] == self.navy:
				row["additional_weight"] = -4
		draft = workspace.save_po_material_request(values)
		submitted = workspace.submit_po_material_request(draft["record"]["name"], draft["record"]["modified"])
		cancelled = workspace.cancel_po_material_request(
			submitted["record"]["name"], submitted["record"]["modified"]
		)
		self.assertTrue(cancelled["permissions"]["can_amend"])
		original_name = cancelled["record"]["name"]
		original_modified = cancelled["record"]["modified"]

		amended = workspace.amend_po_material_request(original_name, original_modified)
		self.assertEqual(amended["record"]["name"], f"{original_name}-1")
		self.assertEqual(amended["record"]["docstatus"], 0)
		self.assertEqual(amended["record"]["amended_from"], original_name)
		self.assertEqual(amended["record"]["supplier"], supplier)
		self.assertEqual(str(amended["record"]["posting_date"]), "2026-12-03")
		self.assertEqual([row["lot"] for row in amended["lots"]], [self.lot_a.name, self.lot_b.name])
		self.assertEqual({row["docstatus"] for row in amended["cloth_programs"]}, {0})
		self.assertEqual({row["docstatus"] for row in amended["yarns"]}, {0})
		self.assertEqual(
			{
				(row["lot"], row["colour"], row["selected"], flt(row["additional_weight"]))
				for row in amended["cloth_programs"]
			},
			{
				(self.lot_a.name, self.red, 0, 10),
				(self.lot_a.name, self.navy, 1, 0),
				(self.lot_b.name, self.navy, 1, -4),
			},
		)
		self.assertEqual(self._preview_yarn_qty(amended, self.lot_a.name, self.red), 0)
		self.assertEqual(self._preview_yarn_qty(amended, self.lot_a.name, self.greige), 10)
		self.assertEqual(self._preview_yarn_qty(amended, self.lot_b.name, self.greige), 18)

		# Original cancelled document is unchanged.
		original = frappe.get_doc("SD YRP PO Material Request", original_name)
		self.assertEqual(original.docstatus, 2)
		self.assertEqual(str(original.modified), str(original_modified))
		self.assertEqual(original.supplier, supplier)
		self.assertEqual([row.lot for row in original.lots], [self.lot_a.name, self.lot_b.name])

		# The new draft can be edited, saved and submitted as usual.
		edited_values = {
			"posting_date": str(amended["record"]["posting_date"]),
			"supplier": amended["record"]["supplier"],
			"lots": [{"lot": row["lot"]} for row in amended["lots"]],
			"cloth_programs": [dict(row) for row in amended["cloth_programs"]],
		}
		next(
			row
			for row in edited_values["cloth_programs"]
			if row["lot"] == self.lot_a.name and row["colour"] == self.red
		)["selected"] = 1
		saved = workspace.save_po_material_request(
			edited_values, amended["record"]["name"], amended["record"]["modified"]
		)
		self.assertEqual(self._preview_yarn_qty(saved, self.lot_a.name, self.red), 20)
		resubmitted = workspace.submit_po_material_request(
			saved["record"]["name"], saved["record"]["modified"]
		)
		self.assertEqual(resubmitted["record"]["docstatus"], 1)
		self.assertEqual(resubmitted["record"]["amended_from"], original_name)

	def test_amend_refuses_draft_submitted_and_stale_modified(self):
		draft = workspace.save_po_material_request(self._values(self.lot_a))
		with self.assertRaises(frappe.PermissionError):
			workspace.amend_po_material_request(draft["record"]["name"], draft["record"]["modified"])
		submitted = workspace.submit_po_material_request(draft["record"]["name"], draft["record"]["modified"])
		with self.assertRaises(frappe.PermissionError):
			workspace.amend_po_material_request(submitted["record"]["name"], submitted["record"]["modified"])
		cancelled = workspace.cancel_po_material_request(
			submitted["record"]["name"], submitted["record"]["modified"]
		)
		with self.assertRaises(frappe.TimestampMismatchError):
			workspace.amend_po_material_request(cancelled["record"]["name"], "2000-01-01 00:00:00")

	def test_user_without_amend_permission_cannot_amend(self):
		draft = workspace.save_po_material_request(self._values(self.lot_a))
		submitted = workspace.submit_po_material_request(draft["record"]["name"], draft["record"]["modified"])
		cancelled = workspace.cancel_po_material_request(
			submitted["record"]["name"], submitted["record"]["modified"]
		)
		email = "zz-pmr-read-only@example.com"
		if not frappe.db.exists("User", email):
			user = frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "PMR Read Only",
					"enabled": 1,
					"user_type": "System User",
					"roles": [{"role": "Purchase User"}],
				}
			)
			user.insert(ignore_permissions=True)
		frappe.set_user(email)
		try:
			loaded = workspace.get_po_material_request_workspace(cancelled["record"]["name"])
			self.assertFalse(loaded["permissions"]["can_amend"])
			with self.assertRaises(frappe.PermissionError):
				workspace.amend_po_material_request(cancelled["record"]["name"], cancelled["record"]["modified"])
		finally:
			frappe.set_user("Administrator")

	def _po_defaults(self):
		company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
		delivery_location = frappe.db.get_value(
			"Supplier", {"is_company_location": 1, "disabled": 0}, "name"
		)
		warehouse = (
			frappe.db.get_value(
				"Warehouse",
				{"supplier": delivery_location, "is_group": 0, "disabled": 0},
				"name",
			)
			if delivery_location
			else None
		) or frappe.db.get_value("Warehouse", {"is_group": 0, "disabled": 0, "company": company}, "name")
		supplier = frappe.db.get_value("Supplier", {"disabled": 0}, "name") or frappe.db.get_value(
			"Supplier", {}, "name"
		)
		return company, warehouse, supplier, delivery_location or supplier

	def _save_po_from_request(self, request_name, *, delivery_date="2026-12-28"):
		company, warehouse, supplier, delivery_location = self._po_defaults()
		editor = get_purchase_order_editor(
			source={
				"po_material_request": request_name,
				"delivery_location": delivery_location,
				"delivery_date": delivery_date,
			}
		)
		self.assertEqual(editor["values"].get("po_material_request"), request_name)
		item_groups = editor["item_groups"]
		for group in item_groups:
			for item in group.get("items") or []:
				for val in (item.get("values") or {}).values():
					if not flt(val.get("rate")):
						val["rate"] = 100
		values = {
			**editor["values"],
			"naming_series": "YRP-PO-.YYYY.-",
			"supplier": editor["values"].get("supplier") or supplier,
			"company": editor["values"].get("company") or company,
			"transaction_date": "2026-12-23",
			"schedule_date": delivery_date,
			"default_delivery_location": delivery_location,
			"set_warehouse": warehouse,
			"item_details": item_groups,
		}
		saved = save_purchase_order_document(values)
		return frappe.get_doc("Purchase Order", saved["record"]["name"])

	def test_purchase_order_link_field_workspace_list_lifecycle_and_copy_rules(self):
		# Custom field metadata check
		field = frappe.get_meta("Purchase Order", cached=False).get_field("po_material_request")
		self.assertIsNotNone(field)
		self.assertEqual(field.fieldtype, "Data")
		self.assertTrue(field.read_only)
		self.assertTrue(field.no_copy)

		# Request without any PO -> purchase_orders is []
		req_empty = workspace.save_po_material_request(self._values(self.lot_a))
		self.assertEqual(req_empty["purchase_orders"], [])

		# Submitted request -> Desk make_purchase_order sets po_material_request
		_, _, supplier, delivery_location = self._po_defaults()
		req_values = {**self._values(self.lot_a), "supplier": supplier}
		draft = workspace.save_po_material_request(req_values)
		submitted = workspace.submit_po_material_request(draft["record"]["name"], draft["record"]["modified"])
		req_name = submitted["record"]["name"]
		self.assertEqual(submitted["purchase_orders"], [])

		desk_po = make_purchase_order(req_name, delivery_location, "2026-12-28")
		self.assertEqual(desk_po.po_material_request, req_name)

		# /web editor save stores po_material_request and appears in workspace as Draft
		po1 = self._save_po_from_request(req_name)
		self.assertEqual(po1.po_material_request, req_name)
		loaded = workspace.get_po_material_request_workspace(req_name)
		self.assertEqual(
			[(row["name"], row["docstatus"], row["status"]) for row in loaded["purchase_orders"]],
			[(po1.name, 0, "Draft")],
		)
		self.assertEqual(str(loaded["purchase_orders"][0]["transaction_date"]), "2026-12-23")

		# Editing the Draft PO keeps po_material_request
		po1_editor = get_purchase_order_editor(po1.name)
		save_purchase_order_document(
			{**po1_editor["values"], "comments": "Edited", "item_details": po1_editor["item_groups"]},
			name=po1.name,
			expected_modified=po1_editor["modified"],
		)
		po1.reload()
		self.assertEqual(po1.po_material_request, req_name)
		self.assertEqual(po1.comments, "Edited")

		# Submit PO -> workspace shows submitted status
		po1.flags.ignore_validate = False
		po1.submit()
		po1.reload()
		loaded = workspace.get_po_material_request_workspace(req_name)
		self.assertEqual(loaded["purchase_orders"][0]["name"], po1.name)
		self.assertEqual(loaded["purchase_orders"][0]["docstatus"], 1)
		self.assertNotEqual(loaded["purchase_orders"][0]["status"], "Cancelled")

		# Cancelling a PO Material Request that has a submitted PO is NOT blocked
		submitted_latest = workspace.get_po_material_request_workspace(req_name)
		cancelled_req = workspace.cancel_po_material_request(
			req_name, submitted_latest["record"]["modified"]
		)
		self.assertEqual(cancelled_req["record"]["docstatus"], 2)

		# Duplicate vs Amend of a PO
		# 1. /web duplicate_from does NOT carry po_material_request
		dup_editor = get_purchase_order_editor(source={"duplicate_from": po1.name})
		self.assertFalse(dup_editor["values"].get("po_material_request"))
		# 2. Generic duplicate (no_copy) does NOT carry po_material_request
		dup_values = build_duplicate_values("Purchase Order", po1.name)
		self.assertFalse(dup_values.get("po_material_request"))
		# 3. Cancel PO1 -> workspace shows Cancelled PO; Amend PO1 -> keeps po_material_request & shows two POs newest first
		po1.cancel()
		po1.reload()
		loaded = workspace.get_po_material_request_workspace(req_name)
		self.assertEqual(
			[(row["name"], row["docstatus"], row["status"]) for row in loaded["purchase_orders"]],
			[(po1.name, 2, "Cancelled")],
		)

		amended_po_payload = change_document_status("Purchase Order", po1.name, "amend", str(po1.modified))
		po2 = frappe.get_doc("Purchase Order", amended_po_payload["record"]["name"])
		self.assertEqual(po2.po_material_request, req_name)
		self.assertEqual(po2.amended_from, po1.name)

		# Two POs returned newest first in both _workspace and batch list endpoint
		loaded = workspace.get_po_material_request_workspace(req_name)
		self.assertEqual([row["name"] for row in loaded["purchase_orders"]], [po2.name, po1.name])
		self.assertEqual([row["docstatus"] for row in loaded["purchase_orders"]], [0, 2])

		batch = workspace.get_po_material_request_purchase_orders([req_name, req_empty["record"]["name"]])
		self.assertEqual([row["name"] for row in batch[req_name]], [po2.name, po1.name])
		self.assertEqual(batch[req_empty["record"]["name"]], [])

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from essdee_yrp import garment_work_order
from essdee_yrp.garment_bom_matrix import clear_generated_matrices
from essdee_yrp.ipd_approved_edits import APPROVED_EDIT_FIELDS
from essdee_yrp.merch import ipd_workspace as workspace
from essdee_yrp.merch.ipd.fields import DOCTYPE
from essdee_yrp.merch.ipd_test_support import SAMPLES, make_user, rolled_back

APPROVED = SAMPLES["panel_wise"]
WRITER = "_test_ipd_merch@example.com"
LOCKED = "Revert Approval before editing"


def unused_process(doc):
	used = {row.process_name for row in doc.ipd_processes}
	return frappe.get_all("YRP Process", filters={"name": ["not in", list(used)]}, pluck="name", limit=1)[0]


def toggled_mapping(values):
	"""Flip "Based on Other Attribute Mapping"; Size Wise Packing needs no assortment."""
	if values.get("based_on_other_attribute_mapping"):
		return {"based_on_other_attribute_mapping": 0}
	return {"based_on_other_attribute_mapping": 1, "packing_mode": "Size Wise Packing"}


def modified(name):
	return str(frappe.db.get_value(DOCTYPE, name, "modified"))


class TestApprovedIpdEdits(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_user(WRITER, ["Merchandiser"])
		if frappe.db.get_value(DOCTYPE, APPROVED, "approval_status") != "Approved":
			raise AssertionError(f"{APPROVED} must be Approved for these tests")

	def tearDown(self):
		frappe.set_user("Administrator")

	def approved_doc(self):
		return frappe.get_doc(DOCTYPE, APPROVED)

	def assert_locked(self, doc, changed=None):
		pattern = f"{LOCKED}.*Changed: .*{changed}" if changed else LOCKED
		with self.assertRaisesRegex(frappe.ValidationError, pattern):
			doc.save()

	def test_approved_capabilities_and_allowed_fields(self):
		frappe.set_user(WRITER)
		payload = workspace.get_ipd_editor(APPROVED)
		approved_edits = payload["capabilities"]["approved_edits"]
		self.assertTrue(approved_edits["allowed"])
		self.assertEqual(approved_edits["label"], "Edit")
		self.assertFalse(payload["capabilities"]["edit"]["allowed"])
		self.assertEqual(
			set(approved_edits["fields"]),
			{
				"ipd_processes",
				"emblishment_details_json",
				"packing_attribute_details",
				"based_on_other_attribute_mapping",
				"packing_mode",
				"packing_size_details",
				"packing_assortment_attributes",
				"packing_assortment_json",
				"packing_combo",
			},
		)
		self.assertEqual(set(approved_edits["fields"]), set(APPROVED_EDIT_FIELDS))

	def test_editing_adding_and_removing_process_rows_keeps_ipd_approved(self):
		with rolled_back("approved_processes"):
			doc = self.approved_doc()
			stage = doc.ipd_processes[0].in_stage
			process = unused_process(doc)
			doc.append("ipd_processes", {"process_name": process, "in_stage": stage, "out_stage": stage})
			doc.save()
			saved = frappe.get_doc(DOCTYPE, APPROVED)
			self.assertEqual(saved.approval_status, "Approved")
			self.assertEqual(saved.ipd_processes[-1].process_name, process)

			# Edit an existing saved row
			second = unused_process(saved)
			saved.ipd_processes[-1].process_name = second
			saved.save()
			edited = frappe.get_doc(DOCTYPE, APPROVED)
			self.assertEqual(edited.ipd_processes[-1].process_name, second)
			self.assertEqual(edited.approval_status, "Approved")

			# Remove a saved row
			original_count = len(edited.ipd_processes)
			edited.ipd_processes.pop()
			edited.save()
			removed = frappe.get_doc(DOCTYPE, APPROVED)
			self.assertEqual(len(removed.ipd_processes), original_count - 1)
			self.assertEqual(removed.approval_status, "Approved")

	def test_embellishment_edit_add_and_remove_are_allowed(self):
		with rolled_back("approved_embellishment"):
			doc = self.approved_doc()
			details = json.loads(doc.emblishment_details_json)
			process = next(iter(details))
			details[process] = [*details[process], "Back"] if "Back" not in details[process] else []
			doc.emblishment_details_json = json.dumps(details)
			doc.save()
			saved = frappe.get_doc(DOCTYPE, APPROVED)
			self.assertEqual(json.loads(saved.emblishment_details_json)[process], details[process])
			self.assertEqual(saved.approval_status, "Approved")

			# Add a new embellishment process
			added_process = unused_process(saved)
			details[added_process] = ["Front"]
			saved.emblishment_details_json = json.dumps(details)
			saved.save()
			with_added = frappe.get_doc(DOCTYPE, APPROVED)
			self.assertIn(added_process, json.loads(with_added.emblishment_details_json))
			self.assertEqual(with_added.approval_status, "Approved")

			# Remove an embellishment process
			del details[added_process]
			with_added.emblishment_details_json = json.dumps(details)
			with_added.save()
			with_removed = frappe.get_doc(DOCTYPE, APPROVED)
			self.assertNotIn(added_process, json.loads(with_removed.emblishment_details_json))
			self.assertEqual(with_removed.approval_status, "Approved")

	def test_other_changes_stay_locked(self):
		with rolled_back("approved_locked"):
			doc = self.approved_doc()
			doc.description = "changed"
			doc.append("ipd_processes", {"process_name": unused_process(doc)})
			self.assert_locked(doc, "Description")

			doc = self.approved_doc()
			doc.approval_status = "Not Approved"
			doc.append("ipd_processes", {"process_name": unused_process(doc)})
			self.assert_locked(doc, "Approval Status")

			doc = self.approved_doc()
			doc.auto_calculate = 0 if doc.auto_calculate else 1
			self.assert_locked(doc, "Auto Calculate")

			doc = self.approved_doc()
			doc.packing_attribute_no = (doc.packing_attribute_no or 0) + 1
			self.assert_locked(doc, "Packing Attribute No")

			doc = self.approved_doc()
			doc.is_same_packing_attribute = 0 if doc.is_same_packing_attribute else 1
			self.assert_locked(doc, "Is Same Packing Attribute")

			doc = self.approved_doc()
			doc.emblishment_details_json = json.dumps(["invalid"])
			self.assert_locked(doc, "Emblishment")

			doc = self.approved_doc()
			if doc.packing_attribute_details:
				doc.packing_attribute_details.pop()
				self.assert_locked(doc, "Packing Attribute Details")

	def test_unchanged_save_stays_locked(self):
		self.assert_locked(self.approved_doc())

	def test_web_editor_edits_and_removes_process_rows(self):
		frappe.set_user(WRITER)
		payload = workspace.get_ipd_editor(APPROVED)
		rows = payload["values"]["ipd_processes"]
		stage = rows[0]["in_stage"]
		with rolled_back("approved_web_processes"):
			process = unused_process(self.approved_doc())
			result = workspace.save_ipd(
				{"ipd_processes": [*rows, {"process_name": process, "in_stage": stage}]},
				APPROVED,
				modified(APPROVED),
			)
			added = result["values"]["ipd_processes"][-1]
			self.assertEqual((added["process_name"], added["out_stage"]), (process, stage))
			self.assertEqual(result["record"]["approval_status"], "Approved")

			# Remove the newly added row via /web
			trimmed = workspace.save_ipd(
				{"ipd_processes": result["values"]["ipd_processes"][:-1]},
				APPROVED,
				result["record"]["modified"],
			)
			self.assertEqual(len(trimmed["values"]["ipd_processes"]), len(rows))
			self.assertEqual(trimmed["record"]["approval_status"], "Approved")

	def test_web_editor_refuses_locked_fields_and_combinations(self):
		frappe.set_user(WRITER)
		values = workspace.get_ipd_editor(APPROVED)["values"]
		for fieldname, patch_values in (
			("description", {"description": "x"}),
			("auto_calculate", {"auto_calculate": 0 if values["auto_calculate"] else 1}),
			("packing_attribute_no", {"packing_attribute_no": (values["packing_attribute_no"] or 0) + 1}),
			("stiching_item_detail", {"stiching_item_detail": values["stiching_item_detail"]}),
			(
				"panel_wise_consumption_matrix_json",
				{"panel_wise_consumption_matrix_json": values["panel_wise_consumption_matrix_json"]},
			),
		):
			with self.subTest(fieldname=fieldname):
				with self.assertRaisesRegex(frappe.ValidationError, "Approved IPDs are read only"):
					workspace.save_ipd(patch_values, APPROVED, modified(APPROVED))

	def test_packing_mapping_and_combo_changes_keep_ipd_approved(self):
		with rolled_back("approved_packing"):
			doc = self.approved_doc()
			doc.update(toggled_mapping(doc))
			if doc.based_on_other_attribute_mapping and doc.packing_mode == "Size Wise Packing":
				expected_combo = 1
			else:
				expected_combo = (doc.packing_combo or 0) + 1
				doc.packing_combo = expected_combo
			doc.save()
			saved = frappe.get_doc(DOCTYPE, APPROVED)
			self.assertEqual(saved.packing_combo, expected_combo)
			self.assertEqual(saved.based_on_other_attribute_mapping, doc.based_on_other_attribute_mapping)
			self.assertEqual(saved.approval_status, "Approved")

	def test_packing_attribute_quantity_only_edits_when_auto_calculate_off(self):
		with rolled_back("approved_packing_qty_only"):
			doc = self.approved_doc()
			if not doc.packing_attribute_details:
				self.skipTest("Sample IPD needs packing_attribute_details rows")
			frappe.db.set_value(
				DOCTYPE,
				APPROVED,
				{
					"auto_calculate": 0,
					"based_on_other_attribute_mapping": 0,
					"packing_combo": len(doc.packing_attribute_details) * 2,
				},
			)
			for row in doc.packing_attribute_details:
				frappe.db.set_value(
					"SD YRP Item Production Detail Packing Attribute Detail", row.name, "quantity", 2
				)
			frappe.clear_document_cache(DOCTYPE, APPROVED)

			doc = self.approved_doc()
			doc.packing_attribute_details[0].quantity = 5
			doc.packing_combo = len(doc.packing_attribute_details) * 2 + 3
			doc.save()
			saved = frappe.get_doc(DOCTYPE, APPROVED)
			self.assertEqual(saved.packing_combo, doc.packing_combo)
			self.assertEqual(saved.packing_attribute_details[0].quantity, 5)
			self.assertEqual(saved.approval_status, "Approved")

			# Editing quantity when auto_calculate is ON stays blocked
			frappe.db.set_value(DOCTYPE, APPROVED, "auto_calculate", 1)
			frappe.clear_document_cache(DOCTYPE, APPROVED)
			doc = self.approved_doc()
			doc.packing_attribute_details[0].quantity = 9
			self.assert_locked(doc, "Packing Attribute Details")

	def test_web_editor_saves_packing_mapping_and_combo(self):
		frappe.set_user(WRITER)
		payload = workspace.get_ipd_editor(APPROVED)
		values = payload["values"]
		with rolled_back("approved_web_packing"):
			result = workspace.save_ipd(
				toggled_mapping(values),
				APPROVED,
				modified(APPROVED),
			)
			self.assertEqual(
				result["values"]["based_on_other_attribute_mapping"],
				0 if values["based_on_other_attribute_mapping"] else 1,
			)
			self.assertEqual(result["record"]["approval_status"], "Approved")

	def test_saving_approved_ipd_automatically_regenerates_process_matrix(self):
		with rolled_back("approved_auto_regenerate"):
			doc = self.approved_doc()
			self.assertTrue(doc.cutting_process)
			variants = garment_work_order._garment_reference_variants(doc)
			self.assertTrue(variants, f"{APPROVED} must have finished-stage variants for matrix test")

			# Clear existing cutting matrices first so we prove save regenerates them.
			clear_generated_matrices(doc)
			self.assertEqual(
				frappe.db.count(
					"YRP IPD Process Matrix",
					{"ipd": APPROVED, "process_name": doc.cutting_process, "docstatus": ["<", 2]},
				),
				0,
			)

			# Save an allowed edit via doc.save()
			stage = doc.ipd_processes[0].in_stage
			doc.append(
				"ipd_processes", {"process_name": unused_process(doc), "in_stage": stage, "out_stage": stage}
			)
			doc.save()
			desk_count = frappe.db.count(
				"YRP IPD Process Matrix",
				{"ipd": APPROVED, "process_name": doc.cutting_process, "docstatus": ["<", 2]},
			)
			self.assertGreater(desk_count, 0)

			# Clear again and save via /web workspace.save_ipd as a Merchandiser
			clear_generated_matrices(frappe.get_doc(DOCTYPE, APPROVED))
			self.assertEqual(
				frappe.db.count(
					"YRP IPD Process Matrix",
					{"ipd": APPROVED, "process_name": doc.cutting_process, "docstatus": ["<", 2]},
				),
				0,
			)
			frappe.set_user(WRITER)
			values = workspace.get_ipd_editor(APPROVED)["values"]
			workspace.save_ipd(
				{"ipd_processes": values["ipd_processes"][:-1]},
				APPROVED,
				modified(APPROVED),
			)
			web_count = frappe.db.count(
				"YRP IPD Process Matrix",
				{"ipd": APPROVED, "process_name": doc.cutting_process, "docstatus": ["<", 2]},
			)
			self.assertEqual(web_count, desk_count)

	def test_saving_approved_ipd_without_variants_does_not_fail(self):
		with (
			rolled_back("approved_no_variants"),
			patch.object(garment_work_order, "_garment_reference_variants", return_value=[]),
		):
			doc = self.approved_doc()
			stage = doc.ipd_processes[0].in_stage
			doc.append(
				"ipd_processes", {"process_name": unused_process(doc), "in_stage": stage, "out_stage": stage}
			)
			doc.save()
			self.assertEqual(frappe.db.get_value(DOCTYPE, APPROVED, "approval_status"), "Approved")

	def test_web_editor_refuses_edits_without_write(self):
		reader = "_test_ipd_reader@example.com"
		make_user(reader, ["Merch User"])
		if frappe.has_permission(DOCTYPE, "write", user=reader):
			self.skipTest("Merch User can write IPDs on this site")
		frappe.set_user(reader)
		with self.assertRaises(frappe.PermissionError):
			workspace.save_ipd({"packing_combo": 3}, APPROVED, modified(APPROVED))

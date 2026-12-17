import json
from contextlib import nullcontext
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt, nowdate
from yrp.stock.utils import get_stock_balance
from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _get_warehouse_for_supplier
from yrp.yrp.doctype.yrp_goods_received_note.test_purchase_order_grn import (
	_address,
	_default_received_type,
	_process,
	_process_cost,
	_supplier,
	_supplier_warehouse,
	_test_item_variant,
)
from yrp.yrp.doctype.yrp_item.yrp_item import get_parent_item
from yrp.yrp.doctype.yrp_purchase_invoice.test_yrp_purchase_invoice import (
	_own_production_group_dimensions,
)

from essdee_yrp.work_order_actions import get_work_order_action_context
from essdee_yrp.work_order_material_receipt import (
	create_material_receipt,
	get_material_receipt_rows,
	get_secondary_quantities,
)


def _second_item():
	first = get_parent_item(_test_item_variant())
	name = frappe.db.sql(
		"""
		SELECT name FROM `tabItem`
		WHERE is_stock_item = 1 AND COALESCE(has_variants, 0) = 0
			AND COALESCE(variant_of, '') = '' AND COALESCE(dependent_attribute, '') = ''
			AND name != %s
		ORDER BY creation LIMIT 1
		""",
		first,
	)
	return name[0][0]


def _deliverable(item, qty, index):
	uom = frappe.db.get_value("Item", get_parent_item(item), "stock_uom") or "Piece"
	return {"item_variant": item, "qty": qty, "uom": uom, "table_index": 0, "row_index": index}


def _linked_address(supplier):
	address = frappe.get_doc("Address", _address(f"_Test MR WO Supplier Address {frappe.generate_hash(length=6)}"))
	address.append("links", {"link_doctype": "Supplier", "link_name": supplier})
	address.save(ignore_permissions=True)
	return address.name


def _work_order(submit=True):
	item_variant = _test_item_variant()
	parent_item = get_parent_item(item_variant)
	dimensions = _own_production_group_dimensions(parent_item)
	supplier = _supplier(f"_Test MR WO Supplier {frappe.generate_hash(length=6)}")
	delivery_location = _supplier(f"_Test MR WO Delivery {frappe.generate_hash(length=6)}")
	process_name = _process("_Test PI WO Process")
	for party, label in ((supplier, "Supplier"), (delivery_location, "Delivery")):
		if not frappe.db.exists("Warehouse", {"supplier": party, "disabled": 0}):
			_supplier_warehouse(party, f"_Test MR WO {label} WH {frappe.generate_hash(length=6)}")
	_process_cost(process_name, parent_item, supplier, dimensions)
	uom = frappe.db.get_value("Item", parent_item, "stock_uom") or "Piece"
	wo = frappe.get_doc(
		{
			"doctype": "YRP Work Order",
			"supplier": supplier,
			"delivery_location": delivery_location,
			"planned_end_date": nowdate(),
			"supplier_address": _linked_address(supplier),
			"delivery_address": _address(f"_Test MR WO Delivery Address {frappe.generate_hash(length=6)}"),
			"process_name": process_name,
			"item": parent_item,
			**dimensions,
			"deliverables": [_deliverable(item_variant, 5, 0), _deliverable(_second_item(), 4, 1)],
			"receivables": [
				{"item_variant": item_variant, "qty": 5, "uom": uom, "cost": 12, "table_index": 0, "row_index": 0}
			],
			"work_order_calculated_items": [
				{"item_variant": item_variant, "quantity": 5, "received_qty": 0, "billed_qty": 0, "set_combination": {}}
			],
		}
	)
	host_validator = (
		patch("essdee_yrp.work_order_hooks.validate_lot_process_selection")
		if "essdee_yrp" in frappe.get_installed_apps()
		else nullcontext()
	)
	with host_validator:
		wo.insert(ignore_permissions=True)
		if submit:
			wo.submit()
	return wo


class TestWorkOrderMaterialReceipt(IntegrationTestCase):
	"""Material Receipt + same-location DC from a submitted Work Order; all rolled back."""

	def setUp(self):
		frappe.set_user("Administrator")

	def _payload(self, work_order):
		return get_material_receipt_rows(work_order.name)["rows"]

	def _balance(self, work_order, row):
		warehouse = _get_warehouse_for_supplier(work_order.supplier)
		return flt(
			get_stock_balance(
				row.item_variant,
				warehouse,
				lot=work_order.lot,
				received_type=row.received_type or _default_received_type(),
			)
		)

	def test_rows_prefill_pending_quantity_and_supplier_warehouse(self):
		work_order = _work_order()
		result = get_material_receipt_rows(work_order.name)
		self.assertEqual(result["warehouse"], _get_warehouse_for_supplier(work_order.supplier))
		self.assertEqual(
			[(row["deliverable"], row["qty"]) for row in result["rows"]],
			[(row.name, row.pending_quantity) for row in work_order.deliverables],
		)
		self.assertTrue(all(flt(row["rate"]) >= 0 for row in result["rows"]))

	def test_fully_delivered_row_prefills_its_deliverable_quantity(self):
		work_order = _work_order()
		work_order.deliverables[0].db_set("pending_quantity", 0)
		rows = self._payload(work_order)
		self.assertEqual(rows[0]["qty"], 5)

	def test_submit_receives_at_supplier_and_delivers_through_a_same_location_dc(self):
		work_order = _work_order()
		kept, deleted = work_order.deliverables
		opening = self._balance(work_order, kept)
		deleted_opening = self._balance(work_order, deleted)
		rows = self._payload(work_order)
		rows[0].update({"qty": 3, "rate": 0})

		result = create_material_receipt(work_order.name, [rows[0]])

		receipt = frappe.get_doc("YRP Stock Entry", result["stock_entry"])
		warehouse = _get_warehouse_for_supplier(work_order.supplier)
		self.assertEqual((receipt.purpose, receipt.docstatus), ("Material Receipt", 1))
		self.assertEqual((receipt.to_warehouse, receipt.to_supplier), (warehouse, work_order.supplier))
		self.assertEqual((receipt.against, receipt.against_id), ("YRP Work Order", work_order.name))
		self.assertEqual(len(receipt.items), 1)
		self.assertEqual((receipt.items[0].item, flt(receipt.items[0].qty)), (kept.item_variant, 3))
		self.assertEqual((flt(receipt.items[0].rate), receipt.items[0].allow_zero_valuation_rate), (0, 1))
		self.assertEqual(receipt.items[0].lot, work_order.lot)
		self.assertIn(result["delivery_challan"], receipt.comments)

		challan = frappe.get_doc("YRP Delivery Challan", result["delivery_challan"])
		self.assertEqual(challan.docstatus, 1)
		self.assertEqual(challan.work_order, work_order.name)
		self.assertEqual((challan.from_location, challan.supplier), (work_order.supplier, work_order.supplier))
		self.assertEqual((challan.from_warehouse, challan.to_warehouse), (warehouse, warehouse))
		self.assertEqual(challan.allow_non_bundle, 1)
		self.assertEqual([(row.ref_docname, flt(row.qty)) for row in challan.items], [(kept.name, 3)])
		self.assertIn(receipt.name, challan.comments)

		work_order.reload()
		self.assertEqual(flt(work_order.deliverables[0].pending_quantity), 2)
		self.assertEqual(flt(work_order.deliverables[1].pending_quantity), 4)
		self.assertAlmostEqual(self._balance(work_order, kept), opening + 3)
		self.assertAlmostEqual(self._balance(work_order, deleted), deleted_opening)

	def test_positive_rate_is_kept_on_the_receipt(self):
		work_order = _work_order()
		rows = self._payload(work_order)
		rows[1].update({"qty": 4, "rate": 12.5})
		result = create_material_receipt(work_order.name, rows)
		receipt = frappe.get_doc("YRP Stock Entry", result["stock_entry"])
		self.assertEqual([flt(row.rate) for row in receipt.items][1], 12.5)
		self.assertEqual(receipt.items[1].allow_zero_valuation_rate, 0)

	def test_zero_quantity_is_refused_and_nothing_is_created(self):
		work_order = _work_order()
		rows = self._payload(work_order)
		rows[0]["qty"] = 0
		with self.assertRaisesRegex(frappe.ValidationError, "Quantity must be greater than zero"):
			create_material_receipt(work_order.name, rows)
		self.assertFalse(
			frappe.db.exists("YRP Stock Entry", {"against": "YRP Work Order", "against_id": work_order.name})
		)
		self.assertFalse(frappe.db.exists("YRP Delivery Challan", {"work_order": work_order.name}))

	def test_negative_rate_is_refused(self):
		work_order = _work_order()
		rows = self._payload(work_order)
		rows[0]["rate"] = -1
		with self.assertRaisesRegex(frappe.ValidationError, "Rate cannot be negative"):
			create_material_receipt(work_order.name, rows)

	def test_at_least_one_row_is_required(self):
		work_order = _work_order()
		with self.assertRaisesRegex(frappe.ValidationError, "at least one row"):
			create_material_receipt(work_order.name, [])

	def test_row_from_another_work_order_is_refused(self):
		work_order = _work_order()
		rows = self._payload(work_order)
		rows[0]["deliverable"] = "not-a-deliverable"
		with self.assertRaisesRegex(frappe.ValidationError, "not a deliverable"):
			create_material_receipt(work_order.name, rows)

	def test_draft_work_order_has_no_material_receipt_option(self):
		work_order = _work_order(submit=False)
		self.assertFalse(get_work_order_action_context(work_order.name)["can_create_material_receipt"])
		with self.assertRaisesRegex(frappe.ValidationError, "must be submitted and open"):
			get_material_receipt_rows(work_order.name)

	def test_submitted_work_order_offers_material_receipt(self):
		work_order = _work_order()
		self.assertTrue(get_work_order_action_context(work_order.name)["can_create_material_receipt"])

	def test_web_command_creates_both_documents(self):
		from essdee_yrp.fabric_store.documents.work_order import execute_work_order_command

		work_order = _work_order()
		rows = execute_work_order_command(work_order.name, "get_material_receipt_rows")["rows"]
		result = execute_work_order_command(work_order.name, "create_material_receipt", {"rows": rows[:1]})
		self.assertEqual(result["record"]["name"], work_order.name)
		self.assertEqual(
			frappe.db.get_value("YRP Stock Entry", result["material_receipt"]["stock_entry"], "docstatus"), 1
		)
		self.assertEqual(
			frappe.db.get_value("YRP Delivery Challan", result["material_receipt"]["delivery_challan"], "docstatus"),
			1,
		)
		self.assertIn("create_material_receipt", result["capabilities"])


class TestMaterialReceiptCarriesEverySecondaryUnit(IntegrationTestCase):
	def test_each_unit_is_taken_for_the_received_share(self):
		deliverable = frappe._dict(
			qty=10, secondary_quantities='[{"uom": "Roll", "qty": 4}, {"uom": "Bag", "qty": 6}]'
		)
		self.assertEqual(
			json.loads(get_secondary_quantities(deliverable, 5)),
			[{"uom": "Roll", "qty": 2}, {"uom": "Bag", "qty": 3}],
		)

	def test_a_deliverable_without_units_sends_none(self):
		self.assertEqual(get_secondary_quantities(frappe._dict(qty=10), 5), "[]")

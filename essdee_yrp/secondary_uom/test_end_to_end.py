import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt
from yrp.stock.utils import get_conversion_factor
from yrp.yrp.doctype.yrp_delivery_challan.test_internal_unit_transfer import (
	_item_uom,
	_make_dc,
	_make_wo,
	_neutral_production_group_dimensions,
	_non_company_supplier,
)
from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import _get_warehouse_for_supplier
from yrp.yrp.doctype.yrp_goods_received_note.test_purchase_order_grn import _default_received_type
from yrp.yrp.doctype.yrp_item.yrp_item import get_parent_item
from yrp.yrp.doctype.yrp_purchase_invoice.test_yrp_purchase_invoice import _work_order_for_invoice
from yrp.yrp.doctype.yrp_work_order.yrp_work_order import _stock_dimension_values

from essdee_yrp.delivery_challan_hooks import create_return_grn
from essdee_yrp.secondary_uom import test_ledger, yrp_patches
from essdee_yrp.secondary_uom.ledger import DOCTYPE
from essdee_yrp.secondary_uom.rule import SecondaryQuantitiesRow
from essdee_yrp.secondary_uom.test_rule import _ensure_uom, _item
from essdee_yrp.work_order_close import close_work_order
from essdee_yrp.work_order_reopen import reopen_work_order

ROW_DOCTYPES = (
	"YRP Delivery Challan Item",
	"YRP Goods Received Note Item",
	"YRP Stock Entry Detail",
	"YRP Stock Reconciliation Item",
	"YRP Stock Update Detail",
)


def _warehouse(prefix):
	return (
		frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": f"{prefix} {frappe.generate_hash(length=8)}",
				"company": frappe.db.get_value("Company", {}, "name"),
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _bucket_balance(item, warehouse):
	entry = frappe.get_all(
		DOCTYPE,
		filters={"item": item, "warehouse": warehouse, "is_cancelled": 0},
		fields=["qty_after_transaction"],
		order_by="posting_datetime desc, creation desc",
		limit=1,
	)
	return flt(entry[0].qty_after_transaction) if entry else 0


class TestSecondaryTransfer(FrappeTestCase):
	"""A warehouse transfer moves secondary stock out of one warehouse and into the other."""

	_submit = test_ledger.TestSecondaryStockLedger._submit
	_entries = test_ledger.TestSecondaryStockLedger._entries

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_ensure_uom("Roll")
		cls.item = _item([{"uom": "Roll", "is_mandatory": 1}]).insert(ignore_permissions=True).name
		cls.warehouse = _warehouse("_Test Secondary Source")
		cls.target = _warehouse("_Test Secondary Target")
		cls.dimensions = test_ledger._dimension_values()

	def _balance(self, warehouse):
		entry = frappe.get_all(
			DOCTYPE,
			filters={"item": self.item, "warehouse": warehouse, "is_cancelled": 0},
			fields=["qty_after_transaction"],
			order_by="posting_datetime desc, creation desc",
			limit=1,
		)
		return flt(entry[0].qty_after_transaction) if entry else 0

	def test_transfer_moves_secondary_stock_and_cancel_restores(self):
		self._submit("Material Receipt", 100, 20, "to_warehouse")
		transfer = frappe.get_doc(
			{
				"doctype": "YRP Stock Entry",
				"purpose": "Send to Warehouse",
				"skip_transit": 1,
				"from_warehouse": self.warehouse,
				"to_warehouse": self.target,
				"posting_date": frappe.utils.today(),
				"posting_time": frappe.utils.nowtime(),
				"items": [
					{
						"item": self.item,
						"qty": 50,
						"rate": 5,
						"uom": "Kg",
						"secondary_uom": "Roll",
						"secondary_qty": 8,
						"row_index": 0,
						"table_index": 0,
						**self.dimensions,
					}
				],
			}
		).insert(ignore_permissions=True)
		transfer.submit()

		self.assertEqual((self._balance(self.warehouse), self._balance(self.target)), (12, 8))
		legs = self._entries(transfer.name)
		self.assertEqual(sorted(flt(leg.qty) for leg in legs), [-8, 8])

		transfer.cancel()
		self.assertEqual((self._balance(self.warehouse), self._balance(self.target)), (20, 0))


class TestItemConversionMovesSecondaryStock(FrappeTestCase):
	"""Converting one item into another moves its Rolls; cancel puts them back."""

	_submit = test_ledger.TestSecondaryStockLedger._submit

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_ensure_uom("Roll")
		cls.item = _item([{"uom": "Roll", "is_mandatory": 1}]).insert(ignore_permissions=True).name
		cls.to_item = _item([{"uom": "Roll", "is_mandatory": 1}]).insert(ignore_permissions=True).name
		cls.warehouse = _warehouse("_Test Secondary Conversion")
		cls.dimensions = test_ledger._dimension_values()

	def _balance(self, item):
		return _bucket_balance(item, self.warehouse)

	def _row(self, item, qty, rolls):
		return {
			"item": item,
			"qty": qty,
			"rate": 5,
			"uom": "Kg",
			"secondary_quantities": json.dumps([{"uom": "Roll", "qty": rolls}]),
			**self.dimensions,
		}

	def test_conversion_moves_rolls_and_cancel_restores(self):
		self._submit("Material Receipt", 100, 20, "to_warehouse")
		conversion = frappe.get_doc(
			{
				"doctype": "SD YRP Item Conversion",
				"warehouse": self.warehouse,
				"from_item": self.item,
				"to_item": self.to_item,
				"posting_date": frappe.utils.today(),
				"posting_time": frappe.utils.nowtime(),
				"from_items": [self._row(self.item, 50, 10)],
				"to_items": [self._row(self.to_item, 48, 10)],
			}
		).insert(ignore_permissions=True)
		conversion.submit()
		self.assertEqual((self._balance(self.item), self._balance(self.to_item)), (10, 10))

		conversion.cancel()
		self.assertEqual((self._balance(self.item), self._balance(self.to_item)), (20, 0))


def _manage_rolls(item_variant):
	"""Make Roll a Manage Stock UOM of the variant's Item for this (rolled back) test."""
	parent = get_parent_item(item_variant)
	frappe.get_doc("Item", parent).append("secondary_uoms", {"uom": "Roll", "is_mandatory": 1}).db_insert()
	frappe.clear_document_cache("Item", parent)


class TestWorkOrderCloseAndReopenMoveRolls(FrappeTestCase):
	"""Close takes the Work Order's Rolls at the supplier; reopen brings them back."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_ensure_uom("Roll")
		real_get_single_value = frappe.db.get_single_value

		def get_single_value(doctype, fieldname, *args, **kwargs):
			if doctype == "YRP Settings" and fieldname == "work_order_closing_approver_role":
				return "System Manager"
			return real_get_single_value(doctype, fieldname, *args, **kwargs)

		for patcher in (
			patch.object(frappe.db, "get_single_value", side_effect=get_single_value),
			patch("essdee_yrp.cutting.movement.validate_movement_required"),
		):
			patcher.start()
			cls.addClassCleanup(patcher.stop)

	def _work_order_with_rolls_at_supplier(self, rolls):
		work_order = _work_order_for_invoice(qty=5)
		row = work_order.deliverables[0]
		_manage_rolls(row.item_variant)
		warehouses = frappe.get_all(
			"Warehouse", filters={"supplier": work_order.supplier, "disabled": 0}, pluck="name"
		)
		for extra in warehouses[1:]:
			frappe.db.set_value("Warehouse", extra, "disabled", 1)
		warehouse = _get_warehouse_for_supplier(work_order.supplier)
		stock_uom = get_conversion_factor(row.item_variant, row.uom).get("stock_uom") or row.uom
		receipt = frappe.new_doc("YRP Stock Entry")
		receipt.update(
			{
				"purpose": "Material Receipt",
				"to_warehouse": warehouse,
				"against": "YRP Work Order",
				"against_id": work_order.name,
			}
		)
		receipt.append(
			"items",
			{
				"item": row.item_variant,
				"qty": 3,
				"uom": stock_uom,
				"rate": 7,
				"secondary_quantities": json.dumps([{"uom": "Roll", "qty": rolls}]),
				**_stock_dimension_values(work_order, row),
			},
		)
		receipt.insert(ignore_permissions=True)
		receipt.submit()
		frappe.db.set_value("YRP Work Order Deliverables", row.name, "pending_quantity", 2)
		self._grn(work_order, qty=1, rolls=1)
		work_order.reload()
		return work_order, row.item_variant, warehouse

	def _grn(self, work_order, qty, rolls):
		receivable = work_order.receivables[0]
		grn = frappe.get_doc(
			{
				"doctype": "YRP Goods Received Note",
				"supplier_document_no": "_TEST-SUP-DOC",
				"against": "YRP Work Order",
				"against_id": work_order.name,
				"to_warehouse": _get_warehouse_for_supplier(work_order.delivery_location),
				"supplier_address": work_order.supplier_address,
				"delivery_address": work_order.delivery_address,
				"items": [
					{
						"item_variant": receivable.item_variant,
						"quantity": qty,
						"uom": receivable.uom,
						"rate": receivable.cost,
						"ref_doctype": "YRP Work Order Receivables",
						"ref_docname": receivable.name,
						"received_type": frappe.db.get_single_value(
							"YRP Stock Settings", "default_received_type"
						),
						"secondary_quantities": json.dumps([{"uom": "Roll", "qty": rolls}]),
					}
				],
			}
		)
		grn.insert(ignore_permissions=True)
		grn.submit()

	def test_close_takes_the_rolls_and_reopen_restores_them(self):
		work_order, item, warehouse = self._work_order_with_rolls_at_supplier(rolls=3)
		self.assertEqual(_bucket_balance(item, warehouse), 3)

		close_work_order(work_order.name, sd_close_reason="NA")
		self.assertEqual(_bucket_balance(item, warehouse), 0)

		reopen_work_order(work_order.name)
		self.assertEqual(_bucket_balance(item, warehouse), 3)


def _warehouse_rolls(warehouse):
	return sum(
		flt(qty)
		for qty in frappe.get_all(
			DOCTYPE, filters={"warehouse": warehouse, "is_cancelled": 0, "secondary_uom": "Roll"}, pluck="qty"
		)
	)


class TestDeliveryChallanReturnBringsRollsBack(FrappeTestCase):
	"""A DC sends Rolls to the supplier; its return GRN brings them back; cancel undoes it."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_ensure_uom("Roll")
		_default_received_type()

	def _seed(self, item_variant, warehouse, qty, rolls):
		receipt = frappe.get_doc(
			{
				"doctype": "YRP Stock Entry",
				"purpose": "Material Receipt",
				"to_warehouse": warehouse,
				"items": [
					{
						"item": item_variant,
						"qty": qty,
						"uom": _item_uom(item_variant),
						"conversion_factor": 1,
						"rate": 10,
						"secondary_quantities": json.dumps([{"uom": "Roll", "qty": rolls}]),
						**_neutral_production_group_dimensions(get_parent_item(item_variant)),
					}
				],
			}
		)
		receipt.insert(ignore_permissions=True)
		receipt.submit()

	def test_return_brings_rolls_back_and_cancel_undoes_it(self):
		from_location = _non_company_supplier("_T_Secondary_Return_From")
		supplier = _non_company_supplier("_T_Secondary_Return_To")
		work_order, from_warehouse, to_warehouse, item_variant, uom = _make_wo(
			from_location, supplier, qty=10
		)
		_manage_rolls(item_variant)
		self._seed(item_variant, from_warehouse, 20, rolls=8)

		challan = _make_dc(work_order, from_warehouse, to_warehouse, item_variant, uom, qty=10)
		challan.items[0].secondary_quantities = json.dumps([{"uom": "Roll", "qty": 5}])
		challan.save()
		challan.submit()
		self.assertEqual((_warehouse_rolls(from_warehouse), _warehouse_rolls(to_warehouse)), (3, 5))

		name = create_return_grn(
			challan.name,
			[
				{
					"delivery_challan_item": challan.items[0].name,
					"return_quantity": 4,
					"secondary_quantities": [{"uom": "Roll", "qty": 2}],
				}
			],
		)
		return_grn = frappe.get_doc("YRP Goods Received Note", name)
		self.assertEqual(json.loads(return_grn.items[0].secondary_quantities), [{"uom": "Roll", "qty": 2}])
		return_grn.submit()
		self.assertEqual(return_grn.to_warehouse, from_warehouse)
		self.assertEqual((_warehouse_rolls(from_warehouse), _warehouse_rolls(to_warehouse)), (5, 3))

		return_grn.cancel()
		self.assertEqual((_warehouse_rolls(from_warehouse), _warehouse_rolls(to_warehouse)), (3, 5))


class TestEssdeeOwnsSecondaryUOMSetup(FrappeTestCase):
	def test_rows_store_secondary_quantities_hidden_and_label_first_uom(self):
		for doctype in (*ROW_DOCTYPES, "YRP Stock Reservation Entry"):
			meta = frappe.get_meta(doctype)
			field = meta.get_field("secondary_quantities")
			self.assertTrue(field and field.hidden, doctype)
			self.assertEqual(meta.get_field("secondary_qty").label, "Secondary Qty (First UOM)")

	def test_masters_keep_secondary_uoms_in_a_table(self):
		for doctype in ("Item", "Item Group", "YRP Item Master Template"):
			meta = frappe.get_meta(doctype)
			self.assertEqual(meta.get_field("secondary_uoms").options, "YRP Item Secondary UOM")
			self.assertTrue(meta.get_field("secondary_unit_of_measure").hidden, doctype)

	def test_secondary_doctypes_belong_to_essdee(self):
		for doctype in (
			"YRP Item Secondary UOM",
			"YRP Secondary Stock Ledger Entry",
			"YRP Secondary Stock Reconciliation",
			"YRP Secondary Stock Reconciliation Item",
		):
			self.assertEqual(frappe.db.get_value("DocType", doctype, "module"), "Essdee YRP")

	def test_rows_print_secondary_quantities(self):
		for doctype in ROW_DOCTYPES:
			self.assertTrue(
				issubclass(frappe.get_doc({"doctype": doctype}).__class__, SecondaryQuantitiesRow)
			)

	def test_item_group_rejects_repeated_secondary_uoms(self):
		_ensure_uom("Roll")
		group = frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": f"_Test Secondary Group {frappe.generate_hash(length=8)}",
				"parent_item_group": frappe.db.get_value("Item Group", {"is_group": 1}, "name"),
				"secondary_uoms": [{"uom": "Roll", "is_default": 1}, {"uom": "Roll", "is_default": 0}],
			}
		)
		self.assertRaises(frappe.ValidationError, group.insert, ignore_permissions=True)

	def test_item_master_template_prefills_and_validates_the_table(self):
		_ensure_uom("Roll")
		template = frappe.get_doc(
			{
				"doctype": "YRP Item Master Template",
				"secondary_unit_of_measure": "Roll",
				"secondary_uoms": [{"uom": "Roll", "is_default": 1}],
			}
		)
		item = frappe.new_doc("Item")
		template.prefill_item(item)
		self.assertEqual([row.uom for row in item.secondary_uoms], ["Roll"])
		self.assertFalse(item.get("secondary_unit_of_measure"))
		hooks = frappe.get_hooks("doc_events")["YRP Item Master Template"]["validate"]
		self.assertIn("essdee_yrp.secondary_uom.item.validate_item_master_template", hooks)

	def test_cancel_ignores_secondary_ledger_links(self):
		self.assertIn(yrp_patches.SECONDARY_LEDGER, frappe.get_hooks("ignore_links_on_delete"))

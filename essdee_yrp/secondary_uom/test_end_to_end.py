import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from essdee_yrp.secondary_uom import test_ledger, yrp_patches
from essdee_yrp.secondary_uom.ledger import DOCTYPE
from essdee_yrp.secondary_uom.rule import SecondaryQuantitiesRow
from essdee_yrp.secondary_uom.test_rule import _ensure_uom, _item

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
		from yrp.yrp.doctype.yrp_item_master_template import yrp_item_master_template as template

		self.assertEqual(template.PREFILL_TABLES["secondary_uoms"], "secondary_uoms")
		self.assertNotIn("secondary_unit_of_measure", template.PREFILL_FIELDS)
		hooks = frappe.get_hooks("doc_events")["YRP Item Master Template"]["validate"]
		self.assertIn("essdee_yrp.secondary_uom.item.validate_item_master_template", hooks)

	def test_cancel_ignores_secondary_ledger_links(self):
		self.assertIn(yrp_patches.SECONDARY_LEDGER, frappe.get_hooks("ignore_links_on_delete"))

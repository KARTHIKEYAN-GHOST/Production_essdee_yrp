import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_datetime
from yrp.stock.dimensions import get_dimension_fieldnames, get_production_group
from yrp.stock.shortage import get_stock_qty_precision

from essdee_yrp.secondary_uom.ledger import (
	cancel_secondary_entries,
	get_secondary_balance,
	make_reconciliation_entries,
)
from essdee_yrp.secondary_uom.reconciliation import get_secondary_stock
from essdee_yrp.secondary_uom.rule import get_variant_secondary_uoms


class YRPSecondaryStockReconciliation(Document):
	"""A count of Secondary Qty: submit writes Secondary Stock Ledger Entries only, never main stock."""

	def validate(self):
		if not self.items:
			frappe.throw(_("Add at least one item, or use Get Items."))
		seen = {}
		for row in self.items:
			self.validate_row(row, seen)
		self.keep_changed_rows()

	def keep_changed_rows(self):
		precision = get_stock_qty_precision()
		changed = [row for row in self.items if flt(row.difference, precision)]
		if not changed:
			frappe.throw(_("No Secondary Qty was changed."))
		self.set("items", changed)
		for index, row in enumerate(changed, start=1):
			row.idx = index

	def validate_row(self, row, seen):
		if row.secondary_uom not in get_variant_secondary_uoms(row.item).mandatory:
			frappe.throw(
				_("Row {0}: {1} is not a Manage Stock Secondary UOM of {2}.").format(
					row.idx, row.secondary_uom, row.item
				)
			)
		if flt(row.qty) < 0:
			frappe.throw(_("Row {0}: Counted Qty cannot be negative.").format(row.idx))
		key = (
			row.item,
			row.secondary_uom,
			*(row.get(fieldname) or "" for fieldname in get_dimension_fieldnames()),
		)
		if key in seen:
			frappe.throw(
				_("Row {0}: {1} in {2} is already counted in row {3}.").format(
					row.idx, row.item, row.secondary_uom, seen[key]
				)
			)
		seen[key] = row.idx
		bucket = frappe._dict({**row.as_dict(), "warehouse": self.warehouse})
		row.current_qty = get_secondary_balance(bucket, self.posting_datetime)
		row.difference = flt(row.qty) - flt(row.current_qty)

	@property
	def posting_datetime(self):
		return get_datetime(f"{self.posting_date} {self.posting_time or '00:00:00'}")

	def on_submit(self):
		make_reconciliation_entries(self)

	def before_cancel(self):
		self.ignore_linked_doctypes = ("YRP Secondary Stock Ledger Entry",)

	def on_cancel(self):
		cancel_secondary_entries(self.doctype, self.name)

	@frappe.whitelist()
	def get_stock_items(self):
		"""Fill the table with each Manage Stock secondary balance in the Warehouse (and Lot), counted as it stands."""
		lot = get_production_group()
		stock = get_secondary_stock(self.warehouse, self.get(lot["fieldname"]) if lot else None)
		self.set("items", [])
		for bucket in stock:
			for quantity in bucket["quantities"]:
				self.append(
					"items",
					{
						"item": bucket["item"],
						"item_name": bucket["item_name"],
						"secondary_uom": quantity["uom"],
						"current_qty": quantity["qty"],
						"qty": quantity["qty"],
						"difference": 0,
						"stock_qty": bucket["bal_qty"],
						"stock_uom": bucket["stock_uom"],
						**{fieldname: bucket.get(fieldname) for fieldname in get_dimension_fieldnames()},
					},
				)
		if not self.items:
			frappe.msgprint(_("No stock with Manage Stock secondary UOMs here."))

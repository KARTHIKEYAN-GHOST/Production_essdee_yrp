# Copyright (c) 2026, Essdee and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

ALLOWED_AGAINST_DOCTYPES = (
	"YRP Work Order",
	"YRP Production Order",
	"SD YRP Lot",
	"SD YRP Bulk Work Order",
	"SD YRP Cutting Plan",
	"SD YRP Sewing Plan",
	"SD YRP Finishing Plan",
)


def resolve_against_context(against: str | None, against_id: str | None) -> dict:
	"""Validate `(against, against_id)` and return normalized `{lot, item, process_name, supplier, supplier_name}`."""
	against = (against or "").strip()
	against_id = (against_id or "").strip()
	if not against:
		return {"lot": None, "item": None, "process_name": None, "supplier": None, "supplier_name": None}
	if against not in ALLOWED_AGAINST_DOCTYPES:
		frappe.throw(_("Unsupported Against document type: {0}.").format(against))
	if not against_id:
		frappe.throw(_("Against ID is required when Against is set to {0}.").format(against))
	if not frappe.db.exists(against, against_id):
		frappe.throw(_("{0} {1} does not exist.").format(against, against_id))

	meta = frappe.get_meta(against)
	want = [fn for fn in ("docstatus", "open_status", "lot", "item", "process_name", "supplier", "supplier_name") if fn == "docstatus" or meta.has_field(fn)]
	values = frappe.db.get_value(against, against_id, want, as_dict=True) or {}
	if cint(values.get("docstatus")) == 2:
		frappe.throw(_("Cannot create or update a Material Request against cancelled {0} {1}.").format(against, against_id))
	if against == "YRP Work Order" and values.get("open_status") == "Close":
		frappe.throw(_("Cannot create or update a Material Request for closed Work Order {0}.").format(against_id))

	lot = against_id if against == "SD YRP Lot" else values.get("lot")
	supplier = values.get("supplier")
	supplier_name = values.get("supplier_name") or (
		frappe.db.get_value("Supplier", supplier, "supplier_name") if supplier else None
	)
	return {
		"lot": lot or None,
		"item": values.get("item") or None,
		"process_name": values.get("process_name") or None,
		"supplier": supplier or None,
		"supplier_name": supplier_name or supplier or None,
	}


class SDYRPMaterialRequest(Document):
	"""Material Request raised against a Work Order, other production document, or standalone.

	Separate from `SD YRP PO Material Request`. Supports multiple Material Requests per
	Work Order and multiple partial Delivery Challans per submitted Work Order Material Request.
	"""

	def validate(self):
		self.against = (self.against or "").strip()
		self.against_id = (self.against_id or "").strip() if self.against else None
		context = resolve_against_context(self.against, self.against_id)
		self.lot = context["lot"]
		self.item = context["item"]
		self.process_name = context["process_name"]
		self.supplier = context["supplier"]
		self.supplier_name = context["supplier_name"]

		if self.against == "YRP Work Order" and self.against_id:
			self._validate_work_order_items()
		else:
			self._validate_generic_items()

	def _validate_work_order_items(self):
		deliverables = frappe.get_all(
			"YRP Work Order Deliverables",
			filters={"parent": self.against_id, "parenttype": "YRP Work Order"},
			fields=["name", "item_variant", "lot", "uom", "pending_quantity", "set_combination"],
			order_by="idx asc",
			limit_page_length=0,
		)
		by_ref = {row.name: row for row in deliverables}
		by_item_lot: dict[tuple[str, str], list] = {}
		by_item: dict[str, list] = {}
		for row in deliverables:
			by_item_lot.setdefault((row.item_variant, row.lot or self.lot or ""), []).append(row)
			by_item.setdefault(row.item_variant, []).append(row)

		used_refs: set[str] = {
			row.ref_docname
			for row in (self.get("items") or [])
			if row.ref_docname and row.ref_docname in by_ref and flt(row.requested_qty) > 0
		}
		cleaned = []
		for row in self.get("items") or []:
			qty = flt(row.requested_qty)
			if qty < 0:
				frappe.throw(
					_("Row {0}: Requested Qty cannot be negative for {1}.").format(
						row.idx, row.item_variant or _("Item")
					)
				)
			if qty == 0:
				continue
			if not row.item_variant:
				frappe.throw(_("Row {0}: Item is required.").format(row.idx))
			target = by_ref.get(row.ref_docname) if row.ref_docname else None
			if target and target.item_variant != row.item_variant:
				target = None
			if not target:
				candidates = by_item_lot.get((row.item_variant, row.lot or self.lot or "")) or by_item.get(row.item_variant) or []
				target = next((cand for cand in candidates if cand.name not in used_refs), None)
			if target and target.item_variant == row.item_variant:
				row.ref_docname = target.name
				used_refs.add(target.name)
				row.uom = row.uom or target.uom
				row.lot = row.lot or target.lot or self.lot
				row.pending_qty = flt(target.pending_quantity)
				if not row.set_combination and target.set_combination:
					row.set_combination = target.set_combination
			else:
				row.ref_docname = None
				row.pending_qty = 0
				row.uom = row.uom or frappe.db.get_value("Item", row.item_variant, "stock_uom") or None
				row.lot = row.lot or self.lot
			row.requested_qty = flt(qty, 3)
			cleaned.append(row)

		if not cleaned:
			frappe.throw(_("Enter a Requested Qty greater than zero for at least one item."))
		self.set("items", cleaned)

	def _validate_generic_items(self):
		cleaned = []
		for row in self.get("items") or []:
			qty = flt(row.requested_qty)
			if qty < 0:
				frappe.throw(
					_("Row {0}: Requested Qty cannot be negative for {1}.").format(
						row.idx, row.item_variant or _("Item")
					)
				)
			if qty == 0:
				continue
			if not row.item_variant:
				frappe.throw(_("Row {0}: Item is required.").format(row.idx))
			if not row.uom:
				row.uom = frappe.db.get_value("Item", row.item_variant, "stock_uom") or None
			row.lot = row.lot or self.lot
			row.requested_qty = flt(qty, 3)
			cleaned.append(row)

		if not cleaned:
			frappe.throw(_("Enter a Requested Qty greater than zero for at least one item."))
		self.set("items", cleaned)

	def before_cancel(self):
		"""Block cancelling this Material Request while any non-cancelled DC or Stock Entry exists against it."""
		active_dcs = []
		active_ses = []
		if frappe.db.has_column("YRP Delivery Challan", "material_request"):
			active_dcs = frappe.get_all(
				"YRP Delivery Challan",
				filters={"material_request": self.name, "docstatus": ["in", [0, 1]]},
				pluck="name",
				order_by="creation desc",
			)
		if frappe.db.has_column("YRP Stock Entry", "material_request"):
			active_ses = frappe.get_all(
				"YRP Stock Entry",
				filters={"material_request": self.name, "docstatus": ["in", [0, 1]]},
				pluck="name",
				order_by="creation desc",
			)

		if active_dcs or active_ses:
			parts = []
			if active_dcs:
				label = _("Delivery Challan") if len(active_dcs) == 1 else _("Delivery Challans")
				parts.append(f"{label} ({', '.join(active_dcs)})")
			if active_ses:
				label = _("Stock Entry") if len(active_ses) == 1 else _("Stock Entries")
				parts.append(f"{label} ({', '.join(active_ses)})")
			frappe.throw(
				_(
					"Cannot cancel Material Request {0} because {1} already created from it. "
					"Please cancel them first."
				).format(frappe.bold(self.name), " and ".join(parts))
			)

		ignored = list(getattr(self, "ignore_linked_doctypes", None) or ())
		for dt in ("YRP Delivery Challan", "YRP Stock Entry"):
			if dt not in ignored:
				ignored.append(dt)
		self.ignore_linked_doctypes = tuple(ignored)

"""Essdee-only Goods Received Note transaction modes.

Base YRP owns ordinary receipts. A Finishing return GRN is different: it
restores a Work Order deliverable and moves stock from the Finishing warehouse
to the selected destination/received-type bucket. Keeping that branch here
prevents Essdee fields such as ``is_return`` from leaking into base YRP.
"""

import json
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt
from yrp import attribute_links as attribute_db
from yrp.attribute_links import value as _attribute_value
from yrp.stock.dimensions import get_dimension_fieldnames
from yrp.stock.utils import get_last_sle_rate
from yrp.utils import get_variant_attr_details, update_if_string_instance
from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import (
	_get_warehouse_for_supplier,
	_normal_json,
	_sle_base,
	_update_work_order_status,
)
from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import (
	GoodsReceivedNote,
	_find_matching_receivable,
	_wo_excess_percentage,
)

from essdee_yrp.cloth_execution import qualifies_cloth_transaction
from essdee_yrp.finishing.loose_piece import get_loose_piece_stock_variant
from essdee_yrp.identical_receivables import (
	merge_grn_receivable_rows,
	merge_work_order_receivable_rows,
	split_identical_receivable_rows,
)
from essdee_yrp.secondary_uom.grn import (
	add_saved_row_secondary_quantities,
	add_saved_secondary_quantities,
	get_grn_sent_secondary_uoms,
	get_sent_secondary_uoms,
	limit_item_details,
	validate_sent_secondary_uoms,
)
from essdee_yrp.secondary_uom.ledger import make_sl_entries
from essdee_yrp.sewing.plan import is_sewing_work_order

QTY_TOLERANCE = 0.0001
STOCK_ROW_TABLES = ("items", "correction_items")
STOCK_ROW_FIELDS = (
	"item_variant",
	"quantity",
	"stock_qty",
	"conversion_factor",
	"rate",
	"amount",
	"secondary_qty",
	"received_type",
	"freight_amount",
)


class EssdeeGoodsReceivedNote(GoodsReceivedNote):
	"""Use base YRP normally; specialize only an Essdee return GRN."""

	def get_item_details_for_ui(self):
		details = self.get_grouped_item_details()
		return limit_item_details(details, get_grn_sent_secondary_uoms(self)) if self.docstatus == 0 else details

	def get_grouped_item_details(self):
		empty_draft_rows = get_empty_draft_rows(self)
		if empty_draft_rows is not None:
			from essdee_yrp.secondary_uom.editor import group_items_for_ui

			return group_items_for_ui(empty_draft_rows, "YRP Goods Received Note")
		if self.get("additional_grn") and self.against == "YRP Work Order":
			from essdee_yrp.secondary_uom.editor import group_items_for_ui

			rows = [frappe._dict(row.as_dict()) for row in self.items]
			for row in rows:
				row.max_receivable_quantity = -1
			return group_items_for_ui(normalize_cutting_grn_row_indexes(rows), "YRP Goods Received Note")
		display_rows = self.get("items") or []
		if (
			self.docstatus == 0
			and self.against == "YRP Work Order"
			and self.against_id
			and display_rows
			and not self.get("is_return")
		):
			work_order = frappe.get_doc("YRP Work Order", self.against_id)
			from essdee_yrp.fabric_grn import get_actual_dia_context, get_saved_actual_dia_rows

			context = get_actual_dia_context(work_order.name)
			actual_dia_enabled = context.get("enabled") and _is_standard_cloth_grn(self)
			display_rows = _selected_draft_receivable_rows(
				self, display_rows, include_actual_dia=actual_dia_enabled
			)
			actual_rows = (
				get_saved_actual_dia_rows(self, work_order, planned_rows=display_rows)
				if actual_dia_enabled
				else []
			)
			if actual_rows:
				display_rows = _order_actual_dia_display_rows(
					[*display_rows, *actual_rows], work_order
				)
		if self.get("includes_packing"):
			# A fixed-ratio packing receipt can split one size across many Work
			# Order Receivable references. Those rows must remain separate in the
			# transaction, but the submitted Desk matrix is one logical packed SKU
			# row with the split quantities added together.
			from essdee_yrp.secondary_uom.editor import group_items_for_ui

			return group_items_for_ui(
				aggregate_packing_grn_rows_for_ui(display_rows),
				"YRP Goods Received Note",
			)
		display_rows = merge_grn_receivable_rows(self, display_rows)
		if not (self.get("cutting_laysheet") or self.get("allow_non_bundle") or self.get("additional_grn")):
			if display_rows is not self.get("items"):
				from essdee_yrp.secondary_uom.editor import group_items_for_ui

				return group_items_for_ui(display_rows, "YRP Goods Received Note")
			return add_saved_secondary_quantities(super().get_item_details_for_ui(), self.get("items"))

		# Cutting and collapsed-bundle GRNs can inherit a different Work Order
		# row_index for every size. Rebuild the display indexes from the actual
		# logical SKU so the document renders one size matrix row, as it did in
		# production_api, without mutating saved transaction rows.
		from essdee_yrp.secondary_uom.editor import group_items_for_ui

		return group_items_for_ui(
			normalize_cutting_grn_row_indexes(display_rows),
			"YRP Goods Received Note",
		)

	def sync_vue_item_details(self):
		super().sync_vue_item_details()
		# Secondary quantities follow yrp's flattened rows before they are split.
		self.sync_secondary_editors()
		if getattr(self, "_action", None) in ("save", "submit"):
			split_identical_receivable_rows(self)

	def submit(self):
		_lock_versioned_cloth_lot(self)
		return super().submit()

	def cancel(self):
		_lock_versioned_cloth_lot(self, persisted=True)
		return super().cancel()

	def before_update_after_submit(self):
		self.validate_stock_rows_unchanged()

	def validate_stock_rows_unchanged(self):
		"""Block stock row edits after submit; the ledger and source pending were posted from them."""
		before = self.get_doc_before_save()
		for table in STOCK_ROW_TABLES:
			old_rows = {row.name: row for row in before.get(table) or []}
			new_rows = {row.name: row for row in self.get(table) or []}
			if old_rows.keys() != new_rows.keys():
				frappe.throw(
					_("Rows in {0} cannot be added or removed after submission.").format(_(table)),
					frappe.UpdateAfterSubmitError,
				)
			for name, row in new_rows.items():
				changed = [
					field
					for field in STOCK_ROW_FIELDS
					if row.get_value(field) != old_rows[name].get_value(field)
				]
				if changed:
					frappe.throw(
						_("Row #{0}: {1} cannot be changed after submission.").format(
							row.idx, ", ".join(changed)
						),
						frappe.UpdateAfterSubmitError,
					)

	def validate(self):
		_stamp_grn_doc_fabric_types(self)
		super().validate()
		from essdee_yrp.fabric_grn import validate_actual_dia_rows, validate_dia_locked_receipt_rows

		validate_dia_locked_receipt_rows(self)
		validate_actual_dia_rows(self)
		validate_sent_secondary_uoms(self)
		if self.docstatus == 0:
			preview_consumed_materials(self)

	def validate_against(self):
		from essdee_yrp.sewing.closed_work_order import (
			is_closed_sewing_grn,
			validate_closed_sewing_grn,
		)

		if is_closed_sewing_grn(self):
			validate_closed_sewing_grn(self)
			return
		if self._is_essdee_return():
			_validate_direct_finishing_return_against(self)
			return
		return super().validate_against()

	@property
	def is_from_external_supplier(self):
		if not self.supplier:
			return False
		return not frappe.db.get_value("Supplier", self.supplier, "is_company_location")

	def validate_supplier_document_no(self):
		if self.is_from_external_supplier and not cstr(self.supplier_document_no).strip():
			frappe.throw(
				_("Supplier Document No is mandatory to submit a GRN from Supplier {0}.").format(
					frappe.bold(self.supplier)
				),
				title=_("Supplier Document No Missing"),
			)

	def set_missing_values(self):
		super().set_missing_values()
		if not self._is_essdee_return():
			return
		work_order = frappe.get_cached_doc("YRP Work Order", self.against_id)
		self.process_name = self.process_name or work_order.process_name
		self.item = self.item or work_order.item
		self.production_detail = self.production_detail or work_order.production_detail
		self.from_warehouse = self.from_warehouse or _get_warehouse_for_supplier(self.supplier)
		self.to_warehouse = self.to_warehouse or _get_warehouse_for_supplier(self.delivery_location)
		self.freight_charges = 0

	def set_item_defaults(self):
		super().set_item_defaults()
		_set_purchase_order_row_uom(self)
		_set_dynamic_packing_piece_uom(self)

	def before_submit(self):
		self.validate_supplier_document_no()
		qualified_cloth = _requires_versioned_cloth_lifecycle(self)
		if qualified_cloth:
			if not self.flags.get("cloth_execution_lot_locked"):
				frappe.throw(_("Versioned cloth GRN submit requires the Lot lock."))
			self.flags.aggregate_physical_receipts = True
			from essdee_yrp.fabric_grn import validate_actual_dia_rows

			validate_actual_dia_rows(self)
		if self.get("additional_grn"):
			from essdee_yrp.additional_grn import validate_receivables, validate_submit_role

			validate_submit_role()
			validate_receivables(self)
			self.set("grn_deliverables", [])
		if self.get("against") == "YRP Work Order" and self.get("against_id"):
			# One lock covers sewing caps, source-pending checks, deterministic plan
			# calculation, and the later Work Order stock-update transition.
			_lock_work_order(self.against_id)
			if qualified_cloth:
				self.flags.cloth_execution_locked_work_order = _get_current_locked_work_order(
					self.against_id
				)
		validate_sewing_plan_quantity(self)
		validate_quality_inspection_passed(self)
		plan_kind = _new_consumption_plan_kind(self)
		if plan_kind:
			from essdee_yrp.grn_delivered_limit import validate_receipt_within_delivered

			if plan_kind == "fabric" and qualified_cloth:
				from essdee_yrp.fabric_grn import calculate_consumption_plan

				def calculate_plan():
					return calculate_consumption_plan(
						self,
						work_order_doc=self.flags.cloth_execution_locked_work_order,
					)
			else:

				def calculate_plan():
					return _calculate_new_consumption_plan(self, plan_kind)

			validate_receipt_within_delivered(self, calculate_plan)
			plan = calculate_plan()
			# A manual-entry process consumes only what the user entered, possibly nothing.
			if (
				not plan
				and plan_kind != "manual"
				and any(flt(row.get("stock_qty") or row.get("quantity")) > 0 for row in self.get("items") or [])
			):
				frappe.throw(_empty_consumption_plan_message(self, plan_kind))
			from essdee_yrp.fabric_grn import load_submitted_consumption_plan, populate_grn_deliverables

			populate_grn_deliverables(self, plan)
			self.mapped_stock_update_state = 0
			# Cancel subtracts the rounded saved rows, so submit must add the same quantities.
			self.flags.essdee_mapped_consumption = load_submitted_consumption_plan(self)
		if _has_complete_mapped_consumption(self):
			_validate_mapped_consumption_ownership(self)
			if not self.flags.get("essdee_mapped_consumption"):
				from essdee_yrp.fabric_grn import load_submitted_consumption_plan

				self.mapped_stock_update_state = 0
				self.flags.essdee_mapped_consumption = load_submitted_consumption_plan(self)
		return super().before_submit()

	def before_cancel(self):
		from essdee_yrp.finishing.grn import validate_packing_cancellation

		validate_packing_cancellation(self)
		qualified_cloth = _requires_versioned_cloth_lifecycle(self, persisted=True)
		if qualified_cloth:
			if not self.flags.get("cloth_execution_lot_locked"):
				frappe.throw(_("Versioned cloth GRN cancel requires the Lot lock."))
			self.flags.aggregate_physical_receipts = _submitted_receipts_are_grouped(self)
			_lock_work_order(self.against_id)
			self.flags.cloth_execution_locked_work_order = _get_current_locked_work_order(
				self.against_id
			)
			_guard_source_grn_allocations(self)
		if _has_complete_mapped_consumption(self):
			if not qualified_cloth:
				_lock_work_order(self.against_id)
			_validate_mapped_consumption_ownership(self)
			if frappe.db.get_value("YRP Work Order", self.against_id, "open_status") == "Close":
				frappe.throw(
					_("Reopen Work Order {0} before cancelling Goods Received Note {1}.").format(
						self.against_id, self.name
					)
				)
			from essdee_yrp.fabric_grn import load_submitted_consumption_plan

			self.flags.essdee_mapped_consumption = load_submitted_consumption_plan(self)
		return super().before_cancel()

	def on_submit(self):
		plan = self.flags.get("essdee_mapped_consumption")
		apply_update = bool(plan and _claim_mapped_stock_update_transition(self, target_state=1))
		if plan and not apply_update:
			return
		super().on_submit()
		if apply_update:
			from essdee_yrp.fabric_grn import apply_work_order_stock_update

			kwargs = {}
			if self.flags.get("cloth_execution_locked_work_order"):
				kwargs["work_order_doc"] = self.flags.cloth_execution_locked_work_order
			apply_work_order_stock_update(self.against_id, plan, **kwargs)
		self._enqueue_repost_if_mapped()

	def on_cancel(self):
		plan = self.flags.get("essdee_mapped_consumption")
		apply_update = bool(plan and _claim_mapped_stock_update_transition(self, target_state=-1))
		if plan and not apply_update:
			return
		super().on_cancel()
		if apply_update:
			from essdee_yrp.fabric_grn import apply_work_order_stock_update

			kwargs = {"cancel": True}
			if self.flags.get("cloth_execution_locked_work_order"):
				kwargs["work_order_doc"] = self.flags.cloth_execution_locked_work_order
			apply_work_order_stock_update(self.against_id, plan, **kwargs)
		self._enqueue_repost_if_mapped()

	def validate_items(self):
		"""Allow every Essdee GRN to use one physical warehouse as both endpoints.

		Like an in-place Essdee Delivery Challan, a GRN may be required to advance
		production lineage without a physical warehouse change.  Keep base YRP's
		complete validation when the endpoints differ.  When they match, omit only
		the warehouse-inequality rejection and retain the mandatory warehouse,
		item, and positive-quantity gates.
		"""
		same_warehouse = bool(self.from_warehouse and self.from_warehouse == self.to_warehouse)
		if not same_warehouse:
			return super().validate_items()

		self.validate_has_received_quantity()
		if self.against == "YRP Work Order" and not self.from_warehouse:
			frappe.throw(_("From Warehouse is required."))
		if not self.to_warehouse:
			frappe.throw(_("To Warehouse is required."))
		for row in (self.get("items") or []) + (self.get("correction_items") or []):
			if not row.item_variant:
				frappe.throw(_("Row {0}: Item Variant is required.").format(row.idx))
			if flt(row.quantity) <= 0:
				frappe.throw(_("Row {0}: Quantity must be greater than zero.").format(row.idx))

	def validate_source_pending(self):
		if self.get("additional_grn"):
			from essdee_yrp.additional_grn import validate_receivables

			return validate_receivables(self)
		if self.flags.get("cloth_execution_locked_work_order"):
			return _validate_versioned_cloth_receivables(
				self, self.flags.cloth_execution_locked_work_order
			)
		if not self._is_essdee_return():
			return super().validate_source_pending()
		_validate_return_quantities(self)

	def validate_against_work_order_pending(self):
		from essdee_yrp.fabric_grn import is_calculable_fabric_grn
		from essdee_yrp.finishing.grn import is_finishing_plan_grn, map_finishing_plan_receivables
		from essdee_yrp.garment_grn import _is_stitching_garment_grn

		if is_finishing_plan_grn(self):
			return map_finishing_plan_receivables(self)
		if _is_stitching_garment_grn(self):
			return self.validate_stitching_work_order_pending()
		if not is_calculable_fabric_grn(self):
			return super().validate_against_work_order_pending()
		work_order = frappe.get_doc("YRP Work Order", self.against_id)
		if not work_order.get("production_detail") or not cint(
			frappe.db.get_value(
				"YRP Item Production Detail", work_order.production_detail, "is_cloth_item"
			)
		):
			return super().validate_against_work_order_pending()
		_validate_versioned_cloth_receivables(self, work_order)
		self.validate_against_correction_pending(_wo_excess_percentage(self.against_id))

	def validate_stitching_work_order_pending(self):
		"""Base checks ordered qty; a Stitching receipt is capped by its delivered panels."""
		from essdee_yrp.garment_grn import validate_stitching_receivable_allowance

		work_order = frappe.get_doc("YRP Work Order", self.against_id)
		allowances = validate_stitching_receivable_allowance(self, work_order)
		receivables = {row.name: row for row in work_order.get("receivables") or []}
		for row in self.items:
			target = receivables.get(row.ref_docname)
			if not target:
				continue
			row.ref_doctype = "YRP Work Order Receivables"
			row.pending_quantity = target.pending_quantity
			if row.ref_docname in allowances:
				row.max_receivable_quantity = max(allowances[row.ref_docname], 0)
		self.validate_against_correction_pending(_wo_excess_percentage(self.against_id))

	def update_source_pending(self, cancel=False):
		if self.flags.get("cloth_execution_locked_work_order"):
			_update_versioned_cloth_receivables(
				self,
				self.flags.cloth_execution_locked_work_order,
				cancel=cancel,
			)
			self.update_correction_receivables(cancel=cancel)
			return
		if not self._is_essdee_return():
			return super().update_source_pending(cancel=cancel)
		_update_returned_deliverables(self, cancel=cancel)

	def make_stock_ledger_entries(self, cancel=False):
		if not self._is_essdee_return():
			return super().make_stock_ledger_entries(cancel=cancel)
		make_sl_entries(
			_return_stock_ledger_entries(self, cancel=cancel),
			cancel=cancel,
			force_inline=True,
		)

	def _is_essdee_return(self):
		return bool(
			self.against == "YRP Work Order"
			and self.against_id
			and self.get("is_return")
			and self.get("from_finishing")
			and not self.get("delivery_challan")
		)

	def _enqueue_repost_if_mapped(self):
		if not _has_complete_mapped_consumption(self):
			return
		from yrp.stock.stock_ledger import enqueue_voucher_repost

		enqueue_voucher_repost(self)


def _lock_work_order(work_order):
	frappe.db.sql(
		"SELECT name FROM `tabYRP Work Order` WHERE name=%s FOR UPDATE",
		(work_order,),
	)


def _is_standard_cloth_grn(doc):
	return bool(
		doc.get("against") == "YRP Work Order"
		and doc.get("against_id")
		and not any(
			doc.get(fieldname)
			for fieldname in (
				"is_return",
				"is_rework",
				"additional_grn",
				"includes_packing",
				"from_closed_wo_sewing_details",
			)
		)
	)


def _requires_versioned_cloth_lifecycle(doc, *, persisted=False):
	"""Classify new keyed transactions and their saved cancellation shape."""
	if not _is_standard_cloth_grn(doc):
		return False
	try:
		if qualifies_cloth_transaction(doc):
			return True
	except frappe.DoesNotExistError:
		if not persisted:
			return False
	if not persisted:
		return False
	return cint(
		frappe.db.get_value(
			"YRP Work Order", doc.against_id, "cloth_execution_version"
		)
	) == 1


def _lock_versioned_cloth_lot(doc, *, persisted=False):
	"""Enter the shared Lot-first order for Knitting, Dyeing and Washing."""
	from essdee_yrp.fabric_substitution import lock_lot_for_default_knitting_grn

	context = lock_lot_for_default_knitting_grn(doc)
	if context:
		return context.lot
	if not _requires_versioned_cloth_lifecycle(doc, persisted=persisted):
		return None
	lot = frappe.db.get_value("YRP Work Order", doc.against_id, "lot")
	if not lot:
		frappe.throw(_("A versioned cloth Goods Received Note requires a Lot lock."))
	frappe.db.sql(
		"SELECT name FROM `tabSD YRP Lot` WHERE name=%s FOR UPDATE",
		(lot,),
	)
	doc.flags.cloth_execution_lot_locked = lot
	return lot


def _get_current_locked_work_order(work_order):
	"""Overlay current-read locked counters onto a possibly stale Desk document."""
	doc = frappe.get_doc("YRP Work Order", work_order)
	for table, fieldnames, rows in (
		(
			"YRP Work Order Deliverables",
			("pending_quantity", "stock_update"),
			doc.get("deliverables") or [],
		),
		(
			"YRP Work Order Receivables",
			("pending_quantity",),
			doc.get("receivables") or [],
		),
	):
		current = {
			row.name: row
			for row in frappe.db.sql(
				f"""
				SELECT name, {', '.join(fieldnames)}
				FROM `tab{table}`
				WHERE parent=%s
				ORDER BY idx, name
				FOR UPDATE
				""",
				(work_order,),
				as_dict=True,
			)
		}
		for row in rows:
			values = current.get(row.name)
			if values:
				for fieldname in fieldnames:
					row.set(fieldname, values.get(fieldname))
	return doc


def _submitted_receipts_are_grouped(grn):
	"""Recover the immutable submitted receipt shape from saved output links."""
	outputs_by_sle = defaultdict(set)
	for row in grn.get("grn_deliverables") or []:
		if row.get("output_receipt_sle") and row.get("goods_received_note_item"):
			outputs_by_sle[row.output_receipt_sle].add(row.goods_received_note_item)
	return any(len(outputs) > 1 for outputs in outputs_by_sle.values())


def _validate_versioned_cloth_receivables(grn, work_order):
	"""Link physical receipts while retaining uncapped planned pending weight."""
	for row in grn.get("items") or []:
		target = _find_matching_receivable(work_order.receivables, row)
		if not target:
			frappe.throw(
				_("Row {0}: no matching Work Order Receivable found for {1}.").format(
					row.idx, row.item_variant
				)
			)
		row.ref_doctype = "YRP Work Order Receivables"
		row.ref_docname = target.name
		row.pending_quantity = target.pending_quantity
		row.max_receivable_quantity = None


def _update_versioned_cloth_receivables(grn, work_order, *, cancel=False):
	"""Apply every physical Dia split to the same current locked WO snapshot."""
	totals = defaultdict(float)
	for row in grn.get("items") or []:
		target = _find_matching_receivable(work_order.receivables, row)
		if target:
			totals[target.name] += flt(row.quantity)
	targets = {row.name: row for row in work_order.get("receivables") or []}
	for name, qty in totals.items():
		target = targets[name]
		pending = (
			flt(target.pending_quantity) + qty
			if cancel
			else flt(target.pending_quantity) - qty
		)
		target.pending_quantity = flt(pending)
		target.db_set("pending_quantity", target.pending_quantity, update_modified=False)
	if totals:
		_update_work_order_status(work_order.name)


def _guard_source_grn_allocations(grn):
	"""Block source cancellation once a submitted downstream DC consumed it."""
	item_names = [row.name for row in grn.get("items") or [] if row.get("name")]
	if not item_names:
		return
	rows = frappe.db.sql(
		"""
		SELECT d.name, d.parent, d.source_grn_item, d.qty,
			d.pending_quantity, d.stock_update
		FROM `tabYRP Work Order Deliverables` d
		JOIN `tabYRP Work Order` wo ON wo.name = d.parent
		WHERE d.source_grn_item IN %(items)s
			AND wo.docstatus = 1
			AND wo.cloth_execution_version = 1
		ORDER BY d.parent, d.idx, d.name
		FOR UPDATE
		""",
		{"items": tuple(item_names)},
		as_dict=True,
	)
	used = [
		row
		for row in rows
		if flt(row.qty) - flt(row.pending_quantity) > QTY_TOLERANCE
		or flt(row.stock_update) > QTY_TOLERANCE
	]
	if used:
		first = used[0]
		frappe.throw(
			_(
				"Cannot cancel Goods Received Note {0}: source row {1} is already "
				"consumed by downstream Work Order {2}. Cancel the downstream flow first."
			).format(grn.name, first.source_grn_item, first.parent)
		)


def _set_purchase_order_row_uom(grn):
	"""Use the linked Purchase Order row's UOM instead of the Item master's current UOM.

	Item master UOMs can change after a Purchase Order is submitted. Keeping each
	PO-linked GRN row on its PO row's UOM, stock_uom, and conversion_factor
	preserves PO-to-GRN consistency, while unlinked rows and non-PO GRNs keep
	base YRP's Item-master resolution.
	"""
	if grn.get("against") != "Purchase Order":
		return
	linked_rows = [
		row
		for row in (grn.get("items") or [])
		if row.get("ref_docname")
		and (not row.get("ref_doctype") or row.get("ref_doctype") == "Purchase Order Item")
	]
	if not linked_rows:
		return

	ref_names = list(dict.fromkeys(row.ref_docname for row in linked_rows))
	filters = {"name": ["in", ref_names]}
	if grn.get("against_id"):
		filters["parent"] = grn.against_id
	po_rows = {
		po_row.name: po_row
		for po_row in frappe.get_all(
			"Purchase Order Item",
			filters=filters,
			fields=["name", "uom", "stock_uom", "conversion_factor"],
			limit_page_length=0,
		)
	}
	for row in linked_rows:
		po_row = po_rows.get(row.ref_docname)
		if not po_row or not po_row.get("uom"):
			continue
		row.uom = po_row.uom
		row.stock_uom = po_row.get("stock_uom") or po_row.uom
		row.conversion_factor = flt(po_row.get("conversion_factor")) or 1.0
		row.stock_qty = flt(row.quantity) * flt(row.conversion_factor)


def _set_dynamic_packing_piece_uom(grn):
	"""Keep current dynamic output quantities in Pieces, not legacy Boxes.

	Version 2 stores physical boxes exclusively in ``packing_batches`` and stores
	the per-size output quantities as physical pieces. Base still validates the
	Item master first; this scoped business adapter changes only the transaction
	label/conversion after that authoritative validation.
	"""
	from essdee_yrp.dynamic_packing import is_dynamic_packing_grn

	if not is_dynamic_packing_grn(grn):
		return
	piece_uom = attribute_db.get_value("SD YRP Lot", grn.get("lot"), "packing_uom")
	if not piece_uom:
		frappe.throw(_("Packing UOM is required on Lot {0}.").format(grn.get("lot")))
	for row in grn.get("items") or []:
		stock_uom = row.get("stock_uom") or piece_uom
		if stock_uom != piece_uom:
			frappe.throw(
				_("Dynamic packing requires Lot packing UOM {0} to match stock UOM {1} for {2}.").format(
					piece_uom, stock_uom, row.item_variant
				)
			)
		row.uom = piece_uom
		row.stock_uom = piece_uom
		row.conversion_factor = 1
		row.stock_qty = flt(row.quantity)
		row.amount = flt(row.stock_qty) * flt(row.rate)


def _new_consumption_plan_kind(grn):
	"""Return the exact Essdee planner for a regular new Work Order receipt."""
	if (
		grn.get("against") != "YRP Work Order"
		or not grn.get("against_id")
		or grn.get("is_return")
		or grn.get("is_rework")
		or grn.get("additional_grn")
		or grn.get("from_closed_wo_sewing_details")
	):
		return None
	from essdee_yrp.folding_lot import is_folding_lot

	if is_folding_lot(frappe.db.get_value("YRP Work Order", grn.against_id, "lot")):
		return "folding"
	if grn.get("cutting_laysheet"):
		return "cutting"
	from essdee_yrp.manual_entry_grn import is_manual_entry_grn

	if is_manual_entry_grn(grn):
		return "manual"
	if grn.get("includes_packing"):
		return "packing"

	from essdee_yrp.garment_grn import (
		_is_identity_garment_grn,
		_is_stitching_garment_grn,
		_is_stitching_packing_grn,
	)

	if _is_stitching_garment_grn(grn):
		return "stitching"
	if _is_stitching_packing_grn(grn):
		return "stitching_packing"

	if _is_identity_garment_grn(grn):
		return "identity"
	from essdee_yrp.fabric_grn import is_calculable_fabric_grn

	return "fabric" if is_calculable_fabric_grn(grn) else None


def preview_consumed_materials(grn):
	"""Show the inputs Submit will consume on the draft, like Production API.

	Submit recalculates under the Work Order lock and checks supplier stock, so
	the preview skips that check and never blocks a draft save.
	"""
	plan_kind = _new_consumption_plan_kind(grn)
	if not plan_kind or plan_kind == "cutting":
		return
	if plan_kind == "manual":
		from essdee_yrp.manual_entry_grn import prepare_manual_entries

		return prepare_manual_entries(grn)
	from essdee_yrp.fabric_grn import populate_grn_deliverables

	message_count = len(frappe.local.message_log)
	grn.flags.skip_input_stock_check = True
	try:
		plan = _calculate_new_consumption_plan(grn, plan_kind)
	except frappe.ValidationError as error:
		del frappe.local.message_log[message_count:]
		grn.set("grn_deliverables", [])
		frappe.msgprint(
			_("Consumed Materials could not be calculated yet, so Submit will fail: {0}").format(error),
			indicator="orange",
			alert=True,
		)
		return
	finally:
		grn.flags.skip_input_stock_check = False
	populate_grn_deliverables(grn, plan)


def _calculate_new_consumption_plan(grn, plan_kind):
	if plan_kind == "manual":
		from essdee_yrp.manual_entry_grn import calculate_manual_consumption_plan

		return calculate_manual_consumption_plan(
			grn, work_order_doc=grn.flags.get("cloth_execution_locked_work_order")
		)
	if plan_kind == "folding":
		from essdee_yrp.folding_lot import calculate_folding_consumption_plan

		return calculate_folding_consumption_plan(grn)
	if plan_kind == "cutting":
		from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet.sd_yrp_cutting_laysheet import (
			calculate_cutting_consumption_plan,
		)

		return calculate_cutting_consumption_plan(grn)
	if plan_kind == "packing":
		from essdee_yrp.finishing.packing_grn import (
			calculate_packing_consumption_plan,
		)

		return calculate_packing_consumption_plan(grn)
	if plan_kind == "identity":
		from essdee_yrp.garment_grn import calculate_identity_consumption_plan

		return calculate_identity_consumption_plan(grn)
	if plan_kind == "stitching":
		from essdee_yrp.garment_grn import calculate_stitching_consumption_plan

		return calculate_stitching_consumption_plan(grn)
	if plan_kind == "stitching_packing":
		from essdee_yrp.garment_grn import calculate_stitching_packing_consumption_plan

		return calculate_stitching_packing_consumption_plan(grn)
	from essdee_yrp.fabric_grn import calculate_consumption_plan

	return calculate_consumption_plan(grn)


def _empty_consumption_plan_message(grn, plan_kind: str) -> str:
	"""Explain an empty deterministic plan in operator language.

	This validation is intentionally self-contained: it reports the exact receipt
	rows and source context that are still on screen, so a user can repair the
	Work Order/IPD mapping without interpreting planner internals.
	"""

	received = []
	for position, row in enumerate(grn.get("items") or [], start=1):
		quantity = flt(row.get("stock_qty") or row.get("quantity"))
		if quantity <= 0:
			continue
		dimensions = row.get("stock_dimensions") or {}
		if isinstance(dimensions, str):
			try:
				dimensions = json.loads(dimensions)
			except (TypeError, ValueError):
				dimensions = {}
		dimension_text = ", ".join(
			f"{str(key).replace('_', ' ').title()} {value}"
			for key, value in (dimensions or {}).items()
			if value not in (None, "")
		)
		identity = row.get("item_variant") or row.get("item") or "item not set"
		details = f", {dimension_text}" if dimension_text else ""
		received.append(f"row {row.get('idx') or position}: {identity}{details}, qty {quantity:g}")

	process = grn.get("process_name") or "not set"
	production_detail = grn.get("production_detail") or "not set"
	planner = str(plan_kind or "mapped").replace("_", " ")
	guidance = {
		"cutting": (
			f"a submitted Cutting Lay Sheet for Work Order {grn.get('against_id') or 'not set'} with positive used cloth or accessory weights",
			"the selected Cutting Lay Sheet has no positive consumed cloth or accessory rows to allocate",
			"open the selected Cutting Lay Sheet, record its actual used cloth and accessory weights, then recalculate the lay sheet and this receipt",
		),
		"packing": (
			f"a packing BOM and packing setup in Item Production Detail {production_detail} that covers every received output",
			"the packing setup could not resolve all received outputs to their garment and accessory inputs",
			"review the packing setup, assortment and packing BOM mappings, then click Calculate again",
		),
		"identity": (
			"one exact Work Order deliverable input for each received identity item, plus any configured accessory inputs",
			"the receipt was not recognized as an identity receipt with positive rows that map to Work Order deliverables",
			"correct the received item, dimensions, and Work Order deliverable mapping, then click Calculate again",
		),
		"stitching": (
			"one exact Work Order receivable plus its stitching input rows for each received garment",
			"the received garments could not be matched uniquely to their receivable references and stitching inputs",
			"correct the Work Order receivable references and stitching input mapping, then click Calculate again",
		),
		"stitching packing": (
			"Work Order garment rows for each received size plus their stitching and packing input rows",
			"the received boxes could not be matched to delivered garment rows and their panel or accessory inputs",
			"correct the Work Order calculated items and deliverables for this lot, then click Calculate again",
		),
		"fabric": (
			f"a process input mapping for {process} in Item Production Detail {production_detail}",
			"none of the Work Order input rows matched every received item and stock dimension",
			"select the correct source and Item Production Detail, correct the process input mapping, then click Calculate again",
		),
	}
	if planner == "fabric" and str(process).strip().lower() == "cutting":
		expected, actual, fix = (
			f"a Cutting Lay Sheet source, or a process input mapping for Cutting in Item Production Detail {production_detail}",
			"neither a matching Cutting Lay Sheet output nor a matching Work Order input row was found",
			"select the correct Cutting Lay Sheet or correct the Cutting process input mapping, then click Calculate again",
		)
	else:
		expected, actual, fix = guidance.get(
			planner,
			(
				f"an input route for process {process} in Item Production Detail {production_detail}",
				"no configured Work Order input route matched these received items",
				"review the source and process mapping, then click Calculate again",
			),
		)

	return _(
		"Cannot submit this GRN because its received items are not expected by the selected Work Order setup. "
		"Received on this GRN: {received}. Work Order details: Work Order {work_order}, process {process}, "
		"Item Production Detail {production_detail}. Why this GRN is blocked: {actual}. "
		"Expected from the Work Order: {expected}. How to fix: {fix}, then submit again."
	).format(
		received="; ".join(received) or "no positive received rows",
		work_order=grn.get("against_id") or "not set",
		process=process,
		production_detail=production_detail,
		expected=expected,
		actual=actual,
		fix=fix,
	)


def _has_complete_mapped_consumption(grn):
	from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import (
		has_mapped_grn_deliverables,
	)

	return bool(
		grn.get("against") == "YRP Work Order" and grn.get("against_id") and has_mapped_grn_deliverables(grn)
	)


def _validate_mapped_consumption_ownership(grn):
	"""Validate Essdee-owned links before base mapped valuation starts."""
	from yrp.stock.utils import get_conversion_factor
	from yrp.yrp.doctype.yrp_work_order.yrp_work_order import _stock_dimension_values

	items = {row.name: row for row in grn.get("items") or []}
	work_order = frappe.get_doc("YRP Work Order", grn.against_id)
	deliverables = {row.name: row for row in work_order.get("deliverables") or []}
	dimension_fields = get_dimension_fieldnames()
	mapped_outputs = set()
	for row in grn.get("grn_deliverables") or []:
		output = items.get(row.get("goods_received_note_item"))
		if not output:
			frappe.throw(_("GRN Deliverable row {0} is not owned by this receipt.").format(row.idx))
		mapped_outputs.add(output.name)
		if row.get("received_item_variant") != output.item_variant:
			frappe.throw(
				_("GRN Deliverable row {0} received variant does not match its output row.").format(row.idx)
			)

		source = deliverables.get(row.get("work_order_deliverable"))
		if not source:
			frappe.throw(
				_("GRN Deliverable row {0} is not linked to a Deliverable owned by Work Order {1}.").format(
					row.idx, work_order.name
				)
			)
		if row.item_variant != source.item_variant or row.uom != source.uom:
			frappe.throw(
				_("GRN Deliverable row {0} input item/UOM does not match Work Order Deliverable {1}.").format(
					row.idx, source.name
				)
			)

		conversion = get_conversion_factor(source.item_variant, source.uom)
		expected_factor = flt(conversion.get("conversion_factor")) or 1
		expected_stock_uom = conversion.get("stock_uom") or source.uom
		if (
			(row.get("stock_uom") or row.uom) != expected_stock_uom
			or abs((flt(row.get("conversion_factor")) or 1) - expected_factor) > QTY_TOLERANCE
			or abs(flt(row.stock_qty) - flt(row.quantity) * expected_factor) > QTY_TOLERANCE
		):
			frappe.throw(_("GRN Deliverable row {0} has an invalid stock-UOM conversion.").format(row.idx))

		raw_dimensions = row.get("stock_dimensions") or {}
		if isinstance(raw_dimensions, str):
			try:
				raw_dimensions = frappe.parse_json(raw_dimensions)
			except TypeError, ValueError:
				frappe.throw(_("GRN Deliverable row {0} has invalid Stock Dimensions.").format(row.idx))
		if not isinstance(raw_dimensions, dict):
			frappe.throw(_("GRN Deliverable row {0} has invalid Stock Dimensions.").format(row.idx))
		actual_dimensions = {
			fieldname: (
				row.get(fieldname) if row.get(fieldname) not in (None, "") else raw_dimensions.get(fieldname)
			)
			for fieldname in dimension_fields
		}
		expected_dimensions = _stock_dimension_values(work_order, source)
		mismatched = [
			fieldname
			for fieldname in dimension_fields
			if (actual_dimensions.get(fieldname) or None) != (expected_dimensions.get(fieldname) or None)
		]
		if mismatched:
			frappe.throw(
				_(
					"GRN Deliverable row {0} Stock Dimensions do not match Work Order Deliverable {1}: {2}."
				).format(row.idx, source.name, ", ".join(mismatched))
			)

	positive_outputs = {
		row.name for row in grn.get("items") or [] if flt(row.get("stock_qty") or row.get("quantity")) > 0
	}
	missing_outputs = positive_outputs - mapped_outputs
	if missing_outputs:
		frappe.throw(_("Every positive received row requires exact mapped consumption."))


def _claim_mapped_stock_update_transition(grn, *, target_state):
	"""Claim one submit/cancel bookkeeping transition under the Work Order lock."""
	current_state = cint(
		frappe.db.get_value(
			grn.doctype,
			grn.name,
			"mapped_stock_update_state",
			for_update=True,
		)
	)
	if target_state == 1 and current_state != 0:
		return False
	if target_state == -1 and current_state == -1:
		return False
	frappe.db.set_value(
		grn.doctype,
		grn.name,
		"mapped_stock_update_state",
		target_state,
		update_modified=False,
	)
	grn.mapped_stock_update_state = target_state
	return True


def _validate_direct_finishing_return_against(grn):
	docstatus, open_status = frappe.db.get_value(
		"YRP Work Order", grn.against_id, ["docstatus", "open_status"]
	)
	if docstatus != 1:
		frappe.throw(_("Work Order {0} must be submitted.").format(grn.against_id))
	if open_status == "Close":
		frappe.throw(_("Work Order {0} is closed.").format(grn.against_id))
	if not grn.get("supplier") or not grn.get("delivery_location"):
		frappe.throw(_("From Location and Delivery Location are required for a finishing return."))


@frappe.whitelist()
def get_work_order_defaults(work_order, delivery_challan=None):
	"""Return base GRN defaults with Essdee's logical size-row indexes.

	Migrated garment Work Orders can retain one source ``row_index`` per exact
	Item Variant.  A fresh GRN must still show the parent SKU once with every
	size across that row.  Normalize only copied response rows; the Work Order
	and its saved receivable references remain untouched.
	"""
	from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import (
		get_work_order_defaults as get_base_work_order_defaults,
	)

	from essdee_yrp.secondary_uom.editor import group_correction_items_for_ui, group_items_for_ui

	defaults = get_base_work_order_defaults(work_order, delivery_challan)
	items = _only_default_received_type(defaults.get("items") or [])
	_stamp_receivable_fabric_types(items, work_order)
	_stamp_correction_receivable_fabric_types(defaults.get("correction_items") or [])
	items = normalize_cutting_grn_row_indexes(items)
	items = merge_work_order_receivable_rows(work_order, items)
	defaults["items"] = items
	sent = get_sent_secondary_uoms(work_order, delivery_challan)
	defaults["item_details"] = limit_item_details(
		group_items_for_ui(items, "YRP Goods Received Note"),
		sent,
	)
	correction_details = group_correction_items_for_ui(
		defaults.get("correction_items") or [], "YRP Goods Received Note"
	)
	for block in correction_details:
		block["item_details"] = limit_item_details(block.get("item_details") or [], sent)
	defaults["correction_item_details"] = correction_details
	return defaults


BUILDER_SOURCE_FIELDS = (
	"is_return",
	"is_rework",
	"includes_packing",
	"cutting_laysheet",
	"cut_panel_movement",
	"from_closed_wo_sewing_details",
	"from_finishing",
)


def get_empty_draft_rows(grn):
	"""Zero-quantity source rows for a saved draft that has no receipt rows yet.

	Returns None when the GRN already has rows or its rows come from a builder.
	"""
	if grn.get("items") or grn.get("correction_items"):
		return None
	return get_draft_source_rows(grn)


def get_missing_draft_receivable_rows(grn):
	"""Zero-quantity Work Order receivable rows a saved draft no longer carries."""
	if grn.get("against") != "YRP Work Order" or grn.get("additional_grn") or not grn.get("items"):
		return []
	saved = {row.get("ref_docname") for row in grn.get("items")}
	return [row for row in get_draft_source_rows(grn) or [] if row.get("ref_docname") not in saved]


def get_draft_source_rows(grn):
	"""Zero-quantity source rows a draft offers; None when a builder owns its rows."""
	if grn.docstatus != 0 or not grn.get("against_id"):
		return None
	if any(grn.get(fieldname) for fieldname in BUILDER_SOURCE_FIELDS):
		return None
	from yrp.stock.dimensions import apply_dimension_defaults
	from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import (
		_apply_dimension_values_to_rows,
		_get_production_group_dimensions,
		_pending_purchase_order_rows,
		_pending_receivable_rows,
	)

	source = frappe.get_doc(grn.against, grn.against_id)
	if grn.against == "Purchase Order":
		rows = _pending_purchase_order_rows(source, existing_rows=[])
	elif grn.get("additional_grn"):
		from essdee_yrp.additional_grn import get_receivable_rows

		return get_receivable_rows(source)
	else:
		delivery_challan = (
			frappe.get_doc("YRP Delivery Challan", grn.delivery_challan)
			if grn.get("delivery_challan")
			else None
		)
		rows = _pending_receivable_rows(source, existing_rows=[], delivery_challan=delivery_challan)
		_stamp_receivable_fabric_types(rows, source)
		rows = normalize_cutting_grn_row_indexes(_only_default_received_type(rows))
		rows = merge_grn_receivable_rows(grn, rows)
	_apply_dimension_values_to_rows(rows, _get_production_group_dimensions(source))
	apply_dimension_defaults(rows)
	return rows


def _default_received_type():
	return frappe.db.get_single_value("YRP Stock Settings", "default_received_type")


def _only_default_received_type(rows):
	"""Initial GRN matrices show the configured default split only.

	The base Vue editor already exposes ``+ Received Type`` actions for every
	other configured type, so pre-creating zero rows adds noise without enabling
	any operation.
	"""
	default = _default_received_type()
	if not default:
		return rows
	return [row for row in rows or [] if not row.get("received_type") or row.get("received_type") == default]


def _order_actual_dia_display_rows(rows, work_order):
	"""Keep each receivable's planned Dia before its physical Dia splits.

	Base draft rows use WO indexes with Received Type suffixes; saved splits use
	GRN indexes. The shared matrix grouper sorts those indexes, so reindex display
	copies together rather than mixing the two namespaces or changing saved rows.
	"""
	receivables = {row.name: (index, row.item_variant) for index, row in enumerate(work_order.receivables)}

	def sort_key(row):
		index, planned_item = receivables.get(row.get("ref_docname"), (len(receivables), None))
		return index, row.get("item_variant") != planned_item

	return [dict(row, row_index=index) for index, row in enumerate(sorted(rows, key=sort_key))]


def _selected_draft_receivable_rows(grn, existing_rows, *, include_actual_dia=False):
	"""Rebuild a draft using only Received Types the operator actually saved."""
	from yrp.stock.dimensions import apply_dimension_defaults
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import (
		_apply_dimension_values_to_rows,
		_get_production_group_dimensions,
	)
	from yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note import (
		_pending_receivable_rows,
	)

	work_order = frappe.get_doc("YRP Work Order", grn.against_id)
	delivery_challan = (
		frappe.get_doc("YRP Delivery Challan", grn.delivery_challan) if grn.delivery_challan else None
	)
	rows = _pending_receivable_rows(
		work_order,
		existing_rows=existing_rows,
		delivery_challan=delivery_challan,
	)
	default = _default_received_type()
	planned_items = (
		{row.name: row.item_variant for row in work_order.get("receivables") or []}
		if include_actual_dia else {}
	)
	selected = {
		(
			row.get("ref_docname"),
			planned_items.get(row.get("ref_docname"), row.get("item_variant")),
			row.get("delivery_challan_item"),
			row.get("received_type") or default or "",
		)
		for row in existing_rows
	}
	# Every receivable keeps its default Received Type row, even at zero, so
	# removing a saved split never drops the planned row from the draft.
	rows = [
		row
		for row in rows
		if (row.get("received_type") or default or "") == (default or "")
		or (
			row.get("ref_docname"),
			row.get("item_variant"),
			row.get("delivery_challan_item"),
			row.get("received_type") or default or "",
		)
		in selected
	]
	_apply_dimension_values_to_rows(rows, _get_production_group_dimensions(work_order))
	apply_dimension_defaults(rows)
	_stamp_receivable_fabric_types(rows, work_order)
	add_saved_row_secondary_quantities(rows, existing_rows)
	return rows


def _stamp_receivable_fabric_types(rows, work_order):
	if not rows:
		return
	if isinstance(work_order, str):
		if not frappe.db.has_column("YRP Work Order Receivables", "fabric_type"):
			return
		by_name = {
			row.name: row.fabric_type
			for row in frappe.get_all(
				"YRP Work Order Receivables",
				filters={"parent": work_order, "parenttype": "YRP Work Order"},
				fields=["name", "fabric_type"],
			)
			if row.get("fabric_type")
		}
	else:
		by_name = {
			row.name: row.get("fabric_type")
			for row in work_order.get("receivables") or []
			if row.get("name") and row.get("fabric_type")
		}
	if not by_name:
		return
	for row in rows:
		ft = by_name.get(row.get("ref_docname"))
		if ft and not row.get("fabric_type"):
			row["fabric_type"] = ft


def _stamp_correction_receivable_fabric_types(rows):
	if not rows or not frappe.db.has_column("YRP Work Order Receivables", "fabric_type"):
		return
	ref_names = sorted({row.get("ref_docname") for row in rows if row.get("ref_docname")})
	if not ref_names:
		return
	by_name = {
		row.name: row.fabric_type
		for row in frappe.get_all(
			"YRP Work Order Receivables",
			filters={"name": ["in", ref_names]},
			fields=["name", "fabric_type"],
		)
		if row.get("fabric_type")
	}
	for row in rows:
		ft = by_name.get(row.get("ref_docname"))
		if ft and not row.get("fabric_type"):
			row["fabric_type"] = ft


def _stamp_grn_doc_fabric_types(doc):
	if not frappe.db.has_column("YRP Work Order Receivables", "fabric_type"):
		return
	all_rows = list(doc.get("items") or []) + list(doc.get("correction_items") or [])
	ref_names = sorted(
		{
			row.ref_docname
			for row in all_rows
			if row.get("ref_doctype") == "YRP Work Order Receivables"
			and row.get("ref_docname")
			and not row.get("fabric_type")
		}
	)
	if not ref_names:
		return
	by_name = {
		row.name: row.fabric_type
		for row in frappe.get_all(
			"YRP Work Order Receivables",
			filters={"name": ["in", ref_names]},
			fields=["name", "fabric_type"],
		)
		if row.get("fabric_type")
	}
	for row in all_rows:
		ft = by_name.get(row.get("ref_docname"))
		if ft and not row.get("fabric_type"):
			row.fabric_type = ft


def normalize_cutting_grn_row_indexes(rows):
	"""Return cutting GRN rows with one index per logical SKU/received-type.

	The primary item attribute (Size in the cutting flow) is deliberately omitted
	from the key.  All sizes for the same panel/colour/set combination therefore
	share one row_index and render across the matrix columns.  Stock dimensions
	other than Received Type remain part of the key so distinct stock buckets are
	not accidentally merged.  Received Type itself gets a separate indexed row;
	the Vue editor combines those rows into its Accepted/Rejected splits.
	"""
	from yrp.stock.dimensions import get_dimension_fieldnames

	dimension_fields = get_dimension_fieldnames()
	logical_indexes = {}
	normalized = []
	for position, source in enumerate(rows or []):
		row = frappe._dict(source if isinstance(source, dict) else source.as_dict())
		variant_name = row.get("item_variant")
		if not variant_name:
			row.row_index = f"cutting-{position:04d}"
			normalized.append(row)
			continue

		variant = frappe.get_cached_doc("Item", variant_name)
		parent_item = frappe.get_cached_doc("Item", (variant.variant_of or variant.name))
		primary_attribute = parent_item.get("primary_attribute")
		attributes = tuple(
			sorted(
				(attribute.attribute, _attribute_value(attribute.attribute_value))
				for attribute in (variant.get("attributes") or [])
				if attribute.attribute != primary_attribute
			)
		)
		dimensions = tuple(
			(fieldname, row.get(fieldname)) for fieldname in dimension_fields if fieldname != "received_type"
		)
		key = (
			(variant.variant_of or variant.name),
			attributes,
			_canonical_json(row.get("set_combination")),
			dimensions,
			row.get("received_type") or "",
			row.get("fabric_type") or "",
		)
		if key not in logical_indexes:
			logical_indexes[key] = len(logical_indexes)
		row.row_index = f"cutting-{logical_indexes[key]:04d}"
		normalized.append(row)
	return normalized


def aggregate_packing_grn_rows_for_ui(rows):
	"""Collapse only the read model for split fixed-ratio packing outputs.

	The stored child rows retain their immutable Work Order Receivable links.
	Rows with the same logical SKU, exact size, dimensions, and combination are
	added for the submitted matrix so repeated source allocations cannot overwrite
	one another in ``group_items_for_ui``.
	"""
	from essdee_yrp.secondary_uom.rule import add_secondary_quantities

	normalized = normalize_cutting_grn_row_indexes(rows)
	groups = {}
	ordered_keys = []
	sum_fields = (
		"quantity",
		"stock_qty",
		"amount",
		"pending_quantity",
		"max_receivable_quantity",
	)
	for source in normalized:
		key = (
			source.get("row_index"),
			source.get("item_variant"),
			source.get("received_type"),
			source.get("uom"),
			source.get("stock_uom"),
			flt(source.get("conversion_factor")),
			_canonical_json(source.get("set_combination")),
		)
		if key not in groups:
			groups[key] = frappe._dict(source)
			for fieldname in sum_fields:
				groups[key][fieldname] = 0
			ordered_keys.append(key)
		else:
			add_secondary_quantities(groups[key], source)
		target = groups[key]
		for fieldname in sum_fields:
			target[fieldname] = flt(target.get(fieldname)) + flt(source.get(fieldname))

	result = []
	for key in ordered_keys:
		row = groups[key]
		if flt(row.stock_qty):
			row.rate = flt(row.amount) / flt(row.stock_qty)
		result.append(row)
	return result


def get_sewing_plan_receipt_quantities(work_order, supplier, exclude_grn=None):
	"""Return Checking Output allowed and already received quantities, or None when uncapped."""
	if not work_order or not frappe.db.exists("SD YRP Sewing Plan", {"work_order": work_order}):
		return None
	if supplier and frappe.db.exists(
		"SD YRP GRN Quantity Validation Exempt Supplier",
		{
			"parent": "SD YRP MRP Settings",
			"parenttype": "SD YRP MRP Settings",
			"parentfield": "grn_quantity_validation_exempt_suppliers",
			"supplier": supplier,
		},
	):
		return None
	checking_type = frappe.db.get_single_value("SD YRP MRP Settings", "type_wise_diff_summary")
	if not checking_type:
		return None

	allowed = {
		row.variant: flt(row.qty)
		for row in frappe.db.sql(
			"""
				select detail.item_variant as variant, sum(detail.quantity) as qty
				from `tabSD YRP Sewing Plan Detail` detail
				join `tabSD YRP Sewing Plan Entry Detail` entry on detail.parent = entry.name
				join `tabSD YRP Sewing Plan` plan on entry.sewing_plan = plan.name
				where plan.work_order = %(work_order)s
				  and entry.input_type = %(checking_type)s
				group by detail.item_variant
			""",
			{"work_order": work_order, "checking_type": checking_type},
			as_dict=True,
		)
	}
	received = {
		row.variant: flt(row.qty)
		for row in frappe.db.sql(
			"""
				select item.item_variant as variant,
				       sum(item.quantity * if(grn.is_return, -1, 1)) as qty
				from `tabYRP Goods Received Note Item` item
				join `tabYRP Goods Received Note` grn on item.parent = grn.name
				where grn.against = 'YRP Work Order'
				  and grn.against_id = %(work_order)s
				  and grn.docstatus = 1
				  and grn.name != %(grn_name)s
				group by item.item_variant
			""",
			{"work_order": work_order, "grn_name": exclude_grn or ""},
			as_dict=True,
		)
	}
	return allowed, received


def get_sewing_plan_remaining_quantities(work_order, supplier, exclude_grn=None):
	"""Return remaining Checking Output per variant, or None when the Work Order is uncapped."""
	quantities = get_sewing_plan_receipt_quantities(work_order, supplier, exclude_grn)
	if quantities is None:
		return None
	allowed, received = quantities
	return {
		variant: allowed.get(variant, 0) - received.get(variant, 0)
		for variant in allowed.keys() | received.keys()
	}


def validate_sewing_plan_quantity(grn):
	"""Cap stitching receipts at committed Checking Output, per variant."""
	if (
		grn.get("against") != "YRP Work Order"
		or grn.get("is_return")
		or grn.get("avoid_sewing_plan_qty")
		or not grn.get("against_id")
	):
		return
	quantities = get_sewing_plan_receipt_quantities(grn.against_id, grn.get("supplier"), grn.name)
	if quantities is None:
		return
	allowed, already_received = quantities

	this_grn = defaultdict(float)
	for item in grn.get("items") or []:
		if flt(item.get("quantity")) > 0:
			this_grn[item.get("item_variant")] += flt(item.get("quantity"))

	def format_quantity(value):
		return "%g" % flt(value)

	mismatches = []
	for variant, quantity in this_grn.items():
		cap = allowed.get(variant, 0)
		received = already_received.get(variant, 0)
		running_total = received + quantity
		if flt(running_total, 3) > flt(cap, 3):
			mismatches.append(
				_(
					"{0} &mdash; Checking Output: {1}, Already received: {2}, This GRN: {3}, Over by: {4}"
				).format(
					variant,
					format_quantity(cap),
					format_quantity(received),
					format_quantity(quantity),
					format_quantity(running_total - cap),
				)
			)

	if mismatches:
		frappe.throw(
			"<br>".join(mismatches),
			title=_("Sewing Plan Qty Mismatch"),
		)


def validate_quality_inspection_passed(grn):
	"""Require a submitted Pass inspection of the GRN's own sewing Work Order for every colour/size received."""
	if grn.get("against") != "YRP Work Order" or grn.get("is_return") or not grn.get("against_id"):
		return
	work_order = _get_inspection_work_order(grn.against_id)
	if not is_sewing_work_order(work_order):
		return
	inspected = get_passed_inspection_combinations(grn.against_id)
	missing = [
		combination
		for combination in dict.fromkeys(_received_colour_sizes(grn, work_order.production_detail))
		if combination not in inspected
	]
	if missing:
		frappe.throw(
			_(
				"A passed quality inspection has not been submitted for these colour/size combinations"
				" of Work Order {0} (Lot {1}):<br>{2}<br>"
				"A quality inspection with result Pass must be submitted for each combination before receiving."
			).format(
				grn.against_id,
				grn.get("lot"),
				"<br>".join(f"{colour} / {size}" for colour, size in missing),
			),
			title=_("Passed Quality Inspection Missing"),
		)


def validate_work_order_has_passed_inspection(work_order_name):
	"""Reject starting a receipt for a sewing Work Order that has no passed inspection of its own."""
	if not is_sewing_work_order(_get_inspection_work_order(work_order_name)):
		return
	if not get_passed_inspection_combinations(work_order_name):
		frappe.throw(
			_(
				"Work Order {0} has no submitted Essdee Quality Inspection with result Pass."
				" Submit a passed inspection for this Work Order before receiving."
			).format(work_order_name),
			title=_("Passed Quality Inspection Missing"),
		)


def _get_inspection_work_order(work_order_name):
	return frappe.db.get_value(
		"YRP Work Order",
		work_order_name,
		["process_name", "is_rework", "production_detail"],
		as_dict=True,
	) or frappe._dict()


def get_passed_inspection_combinations(work_order_name) -> set[tuple[str, str]]:
	"""Return selected (colour, size) pairs of submitted Pass inspections against this Work Order only."""
	return {
		(row.colour, row.size)
		for row in frappe.db.sql(
			"""
				select colour.colour, size.size
				from `tabSD YRP Essdee Quality Inspection Colour` colour
				join `tabSD YRP Essdee Quality Inspection Size` size on size.parent = colour.parent
				join `tabSD YRP Essdee Quality Inspection` inspection on inspection.name = colour.parent
				where inspection.against = 'YRP Work Order'
				  and inspection.against_id = %(work_order)s
				  and inspection.docstatus = 1
				  and inspection.result = 'Pass'
				  and colour.selected = 1
				  and size.selected = 1
			""",
			{"work_order": work_order_name},
			as_dict=True,
		)
	}


def _received_colour_sizes(grn, ipd_name):
	"""Yield (colour, size) per received row the way Production API pairs inspection rows."""
	ipd = frappe.db.get_value(
		"YRP Item Production Detail",
		ipd_name,
		["is_set_item", "packing_attribute", "primary_item_attribute", "set_item_attribute", "major_attribute_value"],
		as_dict=True,
	)
	for item in grn.get("items") or []:
		if flt(item.get("quantity")) <= 0:
			continue
		attributes = get_variant_attr_details(item.get("item_variant"))
		size = attributes.get(ipd.primary_item_attribute)
		colour = (update_if_string_instance(item.get("set_combination")) or {}).get("major_colour")
		if not colour and not cint(ipd.is_set_item):
			colour = attributes.get(ipd.packing_attribute)
		if cint(ipd.is_set_item) and attributes.get(ipd.set_item_attribute) != _attribute_value(
			ipd.major_attribute_value
		):
			part_colour = attributes.get(ipd.packing_attribute)
			colour = f"{part_colour}({colour})" if part_colour and colour else None
		# Rows without a colour or size (accessories) are not inspected.
		if colour and size:
			yield colour, size


def _canonical_json(value):
	if not value:
		return "{}"
	if isinstance(value, str):
		value = frappe.parse_json(value)
	return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _validate_return_quantities(grn):
	work_order = frappe.get_doc("YRP Work Order", grn.against_id)
	quantities = defaultdict(float)
	deliverables = {}
	for row in grn.get("items") or []:
		deliverable = _find_deliverable(work_order, row)
		if not deliverable:
			frappe.throw(
				_("Row {0}: no matching Work Order Deliverable found for {1}.").format(
					row.idx, row.item_variant
				)
			)
		row.ref_doctype = "YRP Work Order Deliverables"
		row.ref_docname = deliverable.name
		quantities[deliverable.name] += flt(row.quantity)
		deliverables[deliverable.name] = deliverable

	for name, quantity in quantities.items():
		deliverable = deliverables[name]
		delivered = max(flt(deliverable.qty) - flt(deliverable.pending_quantity), 0)
		if quantity > delivered + QTY_TOLERANCE:
			frappe.throw(
				_("Return qty {0} exceeds delivered qty {1} for {2}.").format(
					quantity, delivered, deliverable.item_variant
				)
			)


def _update_returned_deliverables(grn, *, cancel):
	work_order = frappe.get_doc("YRP Work Order", grn.against_id)
	quantities = defaultdict(float)
	for row in grn.get("items") or []:
		deliverable = _find_deliverable(work_order, row)
		if deliverable:
			quantities[deliverable.name] += flt(row.quantity)

	for deliverable in work_order.get("deliverables") or []:
		quantity = quantities.get(deliverable.name)
		if not quantity:
			continue
		pending = (
			flt(deliverable.pending_quantity) - quantity
			if cancel
			else flt(deliverable.pending_quantity) + quantity
		)
		# Over-delivery keeps pending negative, as the Delivery Challan stores it.
		if pending > flt(deliverable.qty) + QTY_TOLERANCE:
			frappe.throw(_("Returned pending quantity is invalid for {0}.").format(deliverable.item_variant))
		deliverable.db_set("pending_quantity", flt(pending), update_modified=False)
	_update_work_order_status(work_order.name)


def _return_stock_ledger_entries(grn, *, cancel=False):
	if not grn.from_warehouse or not grn.to_warehouse:
		frappe.throw(_("From Warehouse and To Warehouse are required for a return GRN."))
	default_received_type = frappe.db.get_single_value("YRP Stock Settings", "default_received_type")
	dimension_fields = get_dimension_fieldnames()
	entries = []
	for row in grn.get("items") or []:
		quantity = flt(row.stock_qty) or flt(row.quantity)
		if quantity <= 0:
			continue
		incoming = _sle_base(grn, row)
		outgoing = dict(incoming)
		outgoing["item"] = get_loose_piece_stock_variant(grn, row.item_variant)
		if "received_type" in outgoing:
			outgoing["received_type"] = default_received_type
		dimensions = {fieldname: outgoing.get(fieldname) for fieldname in dimension_fields}
		rate = 0
		if not cancel:
			rate, _matched_bucket = get_last_sle_rate(
				outgoing["item"],
				warehouse=grn.from_warehouse,
				**dimensions,
			)
			# Pack return moves zero-valued Loose Piece stock at zero, as Ironing Excess does.
			if flt(rate) <= 0 and not cint(grn.get("is_pack")):
				frappe.throw(
					_("No source valuation rate is available for {0} in {1}.").format(
						outgoing["item"], grn.from_warehouse
					)
				)
		transfer_key = f"{grn.name}:{row.name}:finishing-return"
		entries.extend(
			[
				{
					**outgoing,
					"warehouse": grn.from_warehouse,
					"qty": -quantity,
					"rate": 0,
					"outgoing_rate": flt(rate),
					"_transfer_key": transfer_key,
					"_transfer_role": "outgoing",
				},
				{
					**incoming,
					"warehouse": grn.to_warehouse,
					"qty": quantity,
					"rate": 0,
					"_transfer_key": transfer_key,
					"_transfer_role": "incoming",
				},
			]
		)
	return entries


def _find_deliverable(work_order, source_row):
	if source_row.get("ref_doctype") == "YRP Work Order Deliverables" and source_row.get("ref_docname"):
		for row in work_order.get("deliverables") or []:
			if row.name == source_row.ref_docname:
				if _return_deliverable_matches(row, source_row, _normal_json):
					return row
				frappe.throw(
					_(
						"Row {0}: referenced Work Order Deliverable {1} does not match the returned item/UOM/combination."
					).format(source_row.idx, source_row.ref_docname)
				)
		return None

	candidates = [
		row
		for row in work_order.get("deliverables") or []
		if _return_deliverable_matches(row, source_row, _normal_json)
	]
	if len(candidates) == 1:
		return candidates[0]
	if len(candidates) > 1:
		frappe.throw(
			_(
				"Row {0}: returned item {1} matches multiple Work Order Deliverables; reload the return to restore its exact reference."
			).format(source_row.idx, source_row.item_variant)
		)
	return None


def _return_deliverable_matches(deliverable, source_row, normal_json):
	return bool(
		deliverable.item_variant == source_row.item_variant
		and (not source_row.get("uom") or deliverable.get("uom") == source_row.get("uom"))
		and normal_json(deliverable.get("set_combination")) == normal_json(source_row.get("set_combination"))
	)

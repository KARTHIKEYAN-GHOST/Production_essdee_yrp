from collections import deque
from contextlib import contextmanager

import frappe
from frappe import _

from essdee_yrp.bulk_work_order import create_calculated_work_order
from essdee_yrp.secondary_uom.editor import group_items_for_ui


@frappe.whitelist()
def preview_lot(bulk_name, row_name):
	"""Deliverables and receivables the row's Work Order has, or will have after submit."""
	bulk = frappe.get_doc("SD YRP Bulk Work Order", bulk_name)
	bulk.check_permission("read")
	row = next((row for row in bulk.lots if row.name == row_name), None)
	if not row:
		frappe.throw(_("Row {0} is not in {1}.").format(row_name, bulk_name))
	work_order = get_bulk_lot_work_order(bulk, row)
	if not work_order:
		frappe.throw(_("Row {0} (Lot {1}): click Calculate first.").format(row.idx, row.lot))
	return {
		"work_order": row.work_order,
		"deliverable_details": group_items_for_ui(work_order.deliverables, "YRP Work Order Deliverables"),
		"receivable_details": group_items_for_ui(work_order.receivables, "YRP Work Order Receivables"),
		"calculated_items": [
			{"item_variant": item.item_variant, "quantity": item.quantity}
			for item in work_order.work_order_calculated_items
		],
	}


def get_bulk_lot_work_order(bulk, row):
	"""The row's real Work Order after submit; before it, an in-memory calculated preview."""
	if row.work_order:
		work_order = frappe.get_doc("YRP Work Order", row.work_order)
		work_order.check_permission("read")
		return work_order
	if not row.calc_input:
		return None
	with savepoint_state() as rollback:
		try:
			work_order = create_calculated_work_order(bulk, row)
		finally:
			rollback()
	frappe.clear_document_cache("YRP Work Order", work_order.name)
	work_order.name = _("Preview {0}").format(row.lot)
	return work_order


@contextmanager
def savepoint_state():
	"""Yield a rollback to this point that also drops the commit callbacks and realtime events queued since."""
	name = f"bulk_{frappe.generate_hash(length=10)}"
	callbacks = (frappe.db.before_commit, frappe.db.after_commit, frappe.db.after_rollback)
	queued = [list(callback._functions) for callback in callbacks]
	realtime_log = getattr(frappe.local, "_realtime_log", None)
	realtime_queued = list(realtime_log) if realtime_log is not None else None
	frappe.db.savepoint(name)

	def rollback():
		frappe.db.rollback(save_point=name)
		for callback, functions in zip(callbacks, queued, strict=True):
			callback._functions = deque(functions)
		if realtime_queued is not None:
			frappe.local._realtime_log = realtime_queued
		elif hasattr(frappe.local, "_realtime_log"):
			del frappe.local._realtime_log

	yield rollback

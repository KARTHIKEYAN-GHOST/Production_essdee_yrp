"""Default Sewing SAM on Stitching YRP Work Orders from IPD / Active OB Sheet."""

from __future__ import annotations

import frappe
from frappe.utils import flt


def sync_work_order_sewing_sam(doc, method=None):
	if (doc.get("process_name") or "").strip() != "Stitching":
		return
	if not frappe.get_meta("YRP Work Order").has_field("sewing_sam"):
		return
	if flt(doc.get("sewing_sam")) > 0:
		return

	sam = 0.0
	if doc.get("production_detail") and frappe.get_meta("YRP Item Production Detail").has_field("sewing_sam"):
		sam = flt(frappe.db.get_value("YRP Item Production Detail", doc.production_detail, "sewing_sam"))
	if sam <= 0 and doc.get("item"):
		sam = flt(
			frappe.db.get_value(
				"SD YRP Operation Bulletin",
				{"item": doc.item, "is_active": 1},
				"total_sam",
			)
		)
	if sam > 0:
		doc.sewing_sam = sam

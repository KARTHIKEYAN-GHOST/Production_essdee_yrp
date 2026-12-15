"""Valuation-aware Essdee Work Order close lifecycle."""

import frappe
from frappe import _
from frappe.utils import escape_html, flt, nowdate, nowtime
from yrp.stock.job_worker_variant import get_job_worker_stock_variant
from yrp.stock.shortage import get_stock_qty_precision
from yrp.yrp.doctype.yrp_work_order.yrp_work_order import (
	_apply_close_details,
	_get_wo_close_approver_role,
	_is_wo_close_manager,
	_stock_dimension_values,
	_validate_wo_close,
)

QTY_TOLERANCE = 0.000001
SD_CLOSE_REASONS = (
	"NA",
	"Cutting Shortage",
	"Printing Shortage",
	"Sewing Shortage",
	"Sewing Missing",
	"Others",
)


@frappe.whitelist()
def close_work_order(
	work_order,
	sd_close_reason=None,
	close_reason=None,
	close_other_reason=None,
	close_remarks=None,
	secondary_quantities=None,
):
	"""Close with full actual excess usage or fail without clipping stock.

	secondary_quantities: {deliverable: [{uom, qty}]} left at the supplier, entered on close.
	"""
	from yrp.stock.stock_ledger import enqueue_voucher_repost, make_sl_entries
	from yrp.stock.utils import close_voucher_reservations
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import (
		_get_warehouse_for_supplier,
	)

	from essdee_yrp.secondary_uom.close import set_close_secondary_quantities
	from essdee_yrp.work_order_correction import write_off_correction_stock

	selected_reason, other_reason = _validate_close_reason(
		sd_close_reason or close_reason, close_other_reason
	)
	frappe.db.sql(
		"SELECT name FROM `tabYRP Work Order` WHERE name=%s FOR UPDATE",
		(work_order,),
	)
	doc = frappe.get_doc("YRP Work Order", work_order)
	doc.check_permission("write")
	if doc.docstatus != 1:
		frappe.throw(_("Only submitted Work Orders can be closed."))
	if doc.open_status == "Close":
		return _close_result(doc.name, "Close")
	set_close_secondary_quantities(doc, secondary_quantities)

	# Bulk Close closes directly; its endpoint owns the permission check.
	is_bulk_close = bool(frappe.flags.get("work_order_bulk_close"))
	if not is_bulk_close and not _is_wo_close_manager(throw_if_missing=True):
		if doc.open_status == "Close Request":
			approver_role = _get_wo_close_approver_role()
			frappe.throw(_("Only users with role {0} can approve close requests.").format(approver_role))
		_apply_close_details(
			doc,
			"Close Request",
			None,
			other_reason,
			close_remarks,
		)
		doc.sd_close_reason = selected_reason
		doc.save(ignore_permissions=True)
		if not frappe.flags.get("suppress_work_order_close_alert"):
			frappe.msgprint(_("Close Request has been submitted for approval."), alert=True)
		return {"status": "Close Request", "deducted_qty": 0.0}

	_validate_wo_close(doc)
	_validate_internal_transfers_complete(doc.name)
	warehouse = _get_warehouse_for_supplier(doc.supplier)
	if not warehouse:
		frappe.throw(_("No active Warehouse found for supplier {0}.").format(doc.supplier))

	posting_date = nowdate()
	posting_time = nowtime()
	excess_plans = get_close_write_offs(doc, warehouse, posting_date, posting_time)
	entries = [
		{
			"item": plan["deliverable"].item_variant,
			"warehouse": warehouse,
			"uom": plan["stock_uom"],
			"voucher_type": doc.doctype,
			"voucher_no": doc.name,
			"voucher_detail_no": plan["deliverable"].name,
			"posting_date": posting_date,
			"posting_time": posting_time,
			"qty": -plan["stock_quantity"],
			"rate": 0,
			"outgoing_rate": plan["outgoing_rate"],
			"is_cancelled": 0,
			"_result_key": plan["result_key"],
			**plan["dimensions"],
		}
		for plan in excess_plans
	]

	ledger_result = make_sl_entries(entries, return_details=True, force_inline=True)
	for plan in excess_plans:
		detail = ledger_result["entries"].get(plan["result_key"])
		if not detail:
			frappe.throw(
				_("Could not calculate actual excess-usage value for {0}.").format(
					plan["deliverable"].item_variant
				)
			)
		plan["ledger_detail"] = detail
		_record_excess_usage(doc, plan)
		plan["deliverable"].stock_update = flt(plan["deliverable"].stock_update) + flt(plan["quantity"])

	_apply_close_details(doc, "Close", None, other_reason, close_remarks)
	doc.sd_close_reason = selected_reason
	doc.closed_by = frappe.session.user
	doc.is_delivered = 1
	doc.total_quantity = 0
	doc.save(ignore_permissions=True)
	write_off_correction_stock(doc)
	outputs = get_work_order_output_allocations(doc) if excess_plans else []
	if excess_plans and not outputs:
		doc.add_comment("Comment", _get_write_off_comment(excess_plans))

	if not has_close_valuation(doc.name):
		post_close_valuation(doc, excess_plans, outputs, posting_date)
	close_voucher_reservations("YRP Work Order", doc.name)
	enqueue_voucher_repost(
		frappe._dict(
			doctype=doc.doctype,
			name=doc.name,
			posting_date=posting_date,
			posting_time=posting_time,
		)
	)
	return {
		"status": "Close",
		"deducted_qty": round(sum(flt(plan["stock_quantity"]) for plan in excess_plans), 3),
	}


def get_close_write_offs(doc, warehouse, posting_date, posting_time):
	"""One plan per Deliverable leftover the supplier still holds, capped at its stock balance."""
	from yrp.stock.utils import get_conversion_factor, get_stock_balance

	plans = []
	remaining_by_bucket = {}
	precision = get_stock_qty_precision()
	for row in doc.get("deliverables") or []:
		reduce_qty = flt(flt(row.qty) - flt(row.pending_quantity) - flt(row.stock_update), precision)
		if reduce_qty <= 0:
			continue
		if get_job_worker_stock_variant(doc, row.item_variant) != row.item_variant:
			# The unit holds these as another stage (Loose Piece); they stay for later lots.
			continue
		conversion = get_conversion_factor(row.item_variant, row.uom)
		factor = flt(conversion.get("conversion_factor")) or 1
		dimensions = _stock_dimension_values(doc, row)
		bucket = (row.item_variant, warehouse, tuple(sorted(dimensions.items())))
		if bucket not in remaining_by_bucket:
			balance, valuation_rate = get_stock_balance(
				row.item_variant,
				warehouse,
				posting_date=posting_date,
				posting_time=posting_time,
				with_valuation_rate=True,
				**dimensions,
			)
			remaining_by_bucket[bucket] = {"qty": max(flt(balance), 0), "valuation_rate": flt(valuation_rate)}

		bucket_balance = remaining_by_bucket[bucket]
		# Write off what the supplier still holds, capped at the balance.
		reduce_stock_qty = min(reduce_qty * factor, bucket_balance["qty"])
		if reduce_stock_qty <= QTY_TOLERANCE:
			continue
		bucket_balance["qty"] -= reduce_stock_qty
		plans.append(
			{
				"result_key": f"wo-close:{row.name}",
				"deliverable": row,
				"quantity": reduce_stock_qty / factor,
				"stock_quantity": reduce_stock_qty,
				"stock_uom": conversion.get("stock_uom") or row.uom,
				"dimensions": dimensions,
				"outgoing_rate": flt(row.valuation_rate or row.rate or bucket_balance["valuation_rate"]),
				"balance_after": bucket_balance["qty"],
			}
		)
	return plans


def has_close_valuation(work_order):
	"""True when an earlier close already moved this Work Order's excess value into its outputs."""
	return bool(
		frappe.db.sql(
			"""
			SELECT 1
			FROM `tabYRP Stock Valuation Adjustment` adjustment
			WHERE adjustment.source_doctype = 'YRP Work Order'
			  AND adjustment.source_name = %(work_order)s
			  AND adjustment.adjustment_type = 'Work Order Excess Usage'
			  AND adjustment.docstatus = 1
			  AND NOT EXISTS (
				SELECT 1
				FROM `tabYRP Stock Valuation Adjustment` reversal
				WHERE reversal.reversal_of = adjustment.name AND reversal.docstatus = 1
			  )
			LIMIT 1
			""",
			{"work_order": work_order},
		)
	)


def post_close_valuation(doc, excess_plans, outputs, posting_date):
	"""Spread every close write-off's actual value over all received outputs by received qty."""
	from yrp.yrp_stock.doctype.yrp_stock_valuation_adjustment.yrp_stock_valuation_adjustment import (
		create_adjustment,
		register_production_links,
	)

	adjustment_allocations = []
	production_links = []
	weights = sum(flt(output.allocation_weight) for output in outputs)
	for plan in excess_plans if weights > 0 else []:
		detail = plan["ledger_detail"]
		dimensions = frappe.as_json(plan["dimensions"])
		assigned_value = 0.0
		assigned_qty = 0.0
		for index, output in enumerate(outputs):
			share = flt(output.allocation_weight) / weights
			is_last = index == len(outputs) - 1
			value_share = flt(detail["value"]) - assigned_value if is_last else flt(detail["value"]) * share
			qty_share = flt(plan["stock_quantity"]) - assigned_qty if is_last else flt(plan["stock_quantity"]) * share
			assigned_value += value_share
			assigned_qty += qty_share
			adjustment_allocations.append(
				{
					"source_row": plan["audit_row"].name,
					"source_sle": detail["sle"],
					"target_sle": output.output_receipt_sle,
					"item": output.output_item,
					"quantity": qty_share,
					"old_rate": flt(output.rate),
					"new_rate": flt(output.rate) + value_share / flt(output.allocation_weight),
					"difference": value_share,
					"allocation_weight": output.allocation_weight,
					"stock_dimensions": dimensions,
				}
			)
			production_links.append(
				{
					"consumption_sle": detail["sle"],
					"output_receipt_sle": output.output_receipt_sle,
					"source_row": plan["audit_row"].name,
					"input_quantity": qty_share,
					"allocation_weight": output.allocation_weight,
					"stock_dimensions": dimensions,
				}
			)

	close_key = adjustment_allocations[0]["source_sle"] if adjustment_allocations else 1
	register_production_links(doc.doctype, doc.name, production_links)
	create_adjustment(
		adjustment_type="Work Order Excess Usage",
		source_doctype=doc.doctype,
		source_name=doc.name,
		effective_date=posting_date,
		allocations=adjustment_allocations,
		idempotency_key=f"{doc.doctype}:{doc.name}:close:{close_key}",
	)


def _validate_internal_transfers_complete(work_order):
	"""Internal-unit DCs and GRNs must finish their transfer before the Work Order closes."""
	for doctype, filters, message in (
		(
			"YRP Delivery Challan",
			{"work_order": work_order},
			_(
				"Delivery Challan {0} is not completed. Please complete the Delivery Challan before Close Work Order."
			),
		),
		(
			"YRP Goods Received Note",
			{"against": "YRP Work Order", "against_id": work_order},
			_("GRN {0} is not completed. Please complete the GRN before Close Work Order."),
		),
	):
		pending = frappe.get_all(
			doctype,
			filters={**filters, "docstatus": 1, "is_internal_unit": 1, "transfer_complete": 0},
			pluck="name",
			limit=1,
		)
		if pending:
			frappe.throw(message.format(pending[0]))


def _validate_close_reason(selected_reason, close_other_reason):
	selected_reason = (selected_reason or "").strip()
	if selected_reason not in SD_CLOSE_REASONS:
		frappe.throw(_("Select a valid SD Close Reason."))
	other_reason = (close_other_reason or "").strip()
	if selected_reason == "Others" and not other_reason:
		frappe.throw(_("Enter the other close reason."))
	if selected_reason != "Others":
		other_reason = ""
	return selected_reason, other_reason


def get_work_order_output_allocations(work_order):
	"""Active output receipts of the Work Order's regular submitted GRNs (no return, rework or correction rows), weighted by qty."""
	return frappe.db.sql(
		"""
		SELECT sle.name AS output_receipt_sle, sle.voucher_no AS output_voucher,
		       sle.item AS output_item, sle.qty AS allocation_weight, sle.rate
		FROM `tabYRP Stock Ledger Entry` sle
		INNER JOIN `tabYRP Goods Received Note` g ON g.name = sle.voucher_no
		INNER JOIN `tabYRP Goods Received Note Item` item ON item.name = sle.voucher_detail_no
		WHERE sle.voucher_type = 'YRP Goods Received Note'
		  AND sle.is_cancelled = 0
		  AND sle.qty > 0
		  AND g.docstatus = 1
		  AND g.against = 'YRP Work Order'
		  AND g.against_id = %s
		  AND g.is_return = 0
		  AND g.is_rework = 0
		  AND item.parent = g.name
		  AND item.parentfield = 'items'
		ORDER BY g.posting_date, g.posting_time, g.creation, sle.creation, sle.name
		""",
		(work_order.name,),
		as_dict=True,
	)


def _get_write_off_comment(excess_plans):
	lines = [
		_("Row {0}: {1} {2} {3}").format(
			plan["deliverable"].idx,
			escape_html(plan["deliverable"].item_variant),
			f"{round(flt(plan['stock_quantity']), 3):g}",
			plan["stock_uom"],
		)
		for plan in excess_plans
	]
	return "<br>".join(
		[_("Leftover written off without cost allocation (no output received on this Work Order):"), *lines]
	)


def _record_excess_usage(work_order, plan):
	"""Persist the exact consumed quantity, SLE, dimensions, and actual value."""
	deliverable = plan["deliverable"]
	detail = plan["ledger_detail"]
	row = work_order.append(
		"work_order_excess_usage_items",
		{
			"item_variant": deliverable.item_variant,
			"excess_quantity": plan["quantity"],
			"rate": detail["rate"],
			"actual_value": detail["value"],
			"uom": deliverable.uom,
			"stock_quantity": plan["stock_quantity"],
			"stock_uom": plan["stock_uom"],
			"work_order_deliverable": deliverable.name,
			"source_sle": detail["sle"],
			"stock_dimensions": frappe.as_json(plan["dimensions"]),
		},
	)
	plan["audit_row"] = row
	return row


def _close_result(work_order, status):
	deducted = abs(
		flt(
			frappe.db.sql(
				"""
				SELECT COALESCE(SUM(qty), 0)
				FROM `tabYRP Stock Ledger Entry`
				WHERE voucher_type = 'YRP Work Order'
				  AND voucher_no = %s
				  AND is_cancelled = 0
				""",
				(work_order,),
			)[0][0]
		)
	)
	return {"status": status, "deducted_qty": round(deducted, 3)}

"""Stock Entry valuation, re-close bucket tracking, and lineage checks for Work Order close."""

import frappe
from frappe import _
from frappe.utils import escape_html, flt
from yrp.stock.dimensions import get_dimension_fieldnames, get_valuation_dimensions
from yrp.stock.job_worker_variant import get_job_worker_stock_variant

QTY_TOLERANCE = 0.000001
LINEAGE_BUCKET_CHUNK_SIZE = 50
LINEAGE_STOCK_ENTRY_PURPOSES = frozenset(
	{"Send to Warehouse", "Receive at Warehouse", "DC Completion", "GRN Completion"}
)


def bucket_key(item, warehouse, dimensions):
	return (item, warehouse, tuple(sorted((k, v or None) for k, v in (dimensions or {}).items())))


def get_bucket_balance(
	remaining_by_bucket,
	bucket,
	item,
	warehouse,
	dimensions,
	posting_date,
	posting_time,
	get_stock_balance,
):
	if bucket not in remaining_by_bucket:
		balance, valuation_rate = get_stock_balance(
			item,
			warehouse,
			posting_date=posting_date,
			posting_time=posting_time,
			with_valuation_rate=True,
			**dimensions,
		)
		remaining_by_bucket[bucket] = {
			"qty": max(flt(balance), 0),
			"valuation_rate": flt(valuation_rate),
		}
	return remaining_by_bucket[bucket]


def get_last_close_valuation_creation(work_order):
	"""Creation timestamp of the latest active Work Order Excess Usage adjustment."""
	rows = frappe.db.sql(
		"""
		SELECT adjustment.creation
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
		ORDER BY adjustment.creation DESC, adjustment.name DESC
		LIMIT 1
		""",
		{"work_order": work_order},
	)
	return rows[0][0] if rows else None


def get_new_work_order_stock_buckets_since(work_order, warehouse, since):
	"""Buckets that received new stock at the supplier for this Work Order after `since` (DC or Stock Entry)."""
	if not since:
		return set()
	rows = frappe.db.sql(
		"""
		SELECT sle.*
		FROM `tabYRP Stock Ledger Entry` sle
		LEFT JOIN `tabYRP Delivery Challan` dc
		  ON sle.voucher_type = 'YRP Delivery Challan' AND dc.name = sle.voucher_no
		LEFT JOIN `tabYRP Stock Entry` se
		  ON sle.voucher_type = 'YRP Stock Entry' AND se.name = sle.voucher_no
		LEFT JOIN `tabYRP Delivery Challan` comp_dc
		  ON se.purpose = 'DC Completion'
		 AND se.against = 'YRP Delivery Challan'
		 AND comp_dc.name = se.against_id
		LEFT JOIN `tabYRP Stock Entry` out_se
		  ON se.purpose = 'Receive at Warehouse'
		 AND out_se.name = se.outgoing_stock_entry
		WHERE sle.is_cancelled = 0
		  AND sle.qty > 0
		  AND sle.warehouse = %(warehouse)s
		  AND sle.creation > %(since)s
		  AND (
			(dc.docstatus = 1 AND dc.work_order = %(work_order)s)
			OR (se.docstatus = 1 AND comp_dc.docstatus = 1 AND comp_dc.work_order = %(work_order)s)
			OR (
				se.docstatus = 1
				AND se.purpose = 'Send to Warehouse'
				AND se.against = 'YRP Work Order'
				AND se.against_id = %(work_order)s
			)
			OR (
				se.docstatus = 1
				AND se.purpose = 'Receive at Warehouse'
				AND (
					(se.against = 'YRP Work Order' AND se.against_id = %(work_order)s)
					OR (
						out_se.docstatus = 1
						AND out_se.purpose = 'Send to Warehouse'
						AND out_se.against = 'YRP Work Order'
						AND out_se.against_id = %(work_order)s
					)
				)
			)
		  )
		""",
		{"work_order": work_order, "warehouse": warehouse, "since": since},
		as_dict=True,
	)
	if not rows:
		return set()
	dim_fields = get_dimension_fieldnames()
	return {
		bucket_key(row.item, warehouse, {fn: row.get(fn) for fn in dim_fields})
		for row in rows
	}


def build_transfer_stock_entry_write_offs(
	doc,
	warehouse,
	posting_date,
	posting_time,
	precision,
	bucket_state,
	get_stock_balance,
):
	"""Return (entries, plans) for unconsumed stock arrived via Send/Receive Stock Entries against the WO."""
	arrived_rows = _get_arrived_transfer_stock_entries(doc.name, warehouse)
	if not arrived_rows:
		return [], []

	dim_fields = get_dimension_fieldnames()
	grouped = _group_arrived_transfers(doc, warehouse, arrived_rows, dim_fields)
	if not grouped:
		return [], []

	grn_consumed = _get_wo_grn_consumed_by_bucket(doc.name, warehouse, dim_fields)
	unreversed_close = _get_unreversed_close_qty_by_bucket(doc.name, warehouse, dim_fields)

	entries = []
	plans = []
	for index, (bucket, group) in enumerate(grouped.items(), start=1):
		leftover = _transfer_bucket_leftover(
			bucket, group["arrived_qty"], bucket_state, grn_consumed, unreversed_close, precision
		)
		if leftover <= QTY_TOLERANCE:
			continue

		balance = get_bucket_balance(
			bucket_state.remaining,
			bucket,
			group["item"],
			warehouse,
			group["dimensions"],
			posting_date,
			posting_time,
			get_stock_balance,
		)
		reduce_stock_qty = min(leftover, balance["qty"])
		if reduce_stock_qty <= QTY_TOLERANCE:
			continue

		deliv_infos = bucket_state.deliverable_rows.get(bucket) or []
		primary_deliv = deliv_infos[0] if deliv_infos else None
		factor = primary_deliv["factor"] if primary_deliv else 1.0
		voucher_detail_no = primary_deliv["row"].name if primary_deliv else group["detail_no"]
		uom = primary_deliv["row"].uom if primary_deliv else group["uom"]
		stock_uom = primary_deliv["stock_uom"] if primary_deliv else group["uom"]

		result_key = f"wo-close-se:{index}"
		entries.append(
			{
				"item": group["item"],
				"warehouse": warehouse,
				"uom": stock_uom,
				"voucher_type": doc.doctype,
				"voucher_no": doc.name,
				"voucher_detail_no": voucher_detail_no,
				"posting_date": posting_date,
				"posting_time": posting_time,
				"qty": -reduce_stock_qty,
				"rate": 0,
				"outgoing_rate": flt(balance["valuation_rate"]),
				"is_cancelled": 0,
				"_result_key": result_key,
				**group["dimensions"],
			}
		)
		plans.append(
			{
				"result_key": result_key,
				"deliverable": primary_deliv["row"] if primary_deliv else None,
				"item_variant": group["item"],
				"uom": uom,
				"quantity": reduce_stock_qty / factor,
				"stock_quantity": reduce_stock_qty,
				"stock_uom": stock_uom,
				"dimensions": group["dimensions"],
				"bucket": bucket,
				"is_transfer_se": True,
				"stock_entries": sorted(group["stock_entries"]),
			}
		)
		balance["qty"] -= reduce_stock_qty

	return entries, plans


def get_consumed_stock_entry_plans(doc, warehouse):
	"""Unallocated Material Issue / Material Consumed SLEs against this WO, excluding alt-lot transfers."""
	rows = frappe.db.sql(
		"""
		SELECT sle.*
		FROM `tabYRP Stock Ledger Entry` sle
		INNER JOIN `tabYRP Stock Entry` se ON se.name = sle.voucher_no
		WHERE sle.voucher_type = 'YRP Stock Entry'
		  AND sle.is_cancelled = 0
		  AND sle.qty < 0
		  AND sle.paired_stock_ledger_entry IS NULL
		  AND se.docstatus = 1
		  AND se.against = 'YRP Work Order'
		  AND se.against_id = %(work_order)s
		  AND se.purpose IN ('Material Issue', 'Material Consumed')
		  AND NOT EXISTS (
			SELECT 1
			FROM `tabYRP Stock Valuation Production Link` link
			WHERE link.consumption_sle = sle.name
			  AND link.source_doctype = 'YRP Work Order'
			  AND link.source_name = %(work_order)s
			  AND link.active = 1
		  )
		ORDER BY sle.posting_datetime, sle.creation, sle.name
		""",
		{"work_order": doc.name},
		as_dict=True,
	)
	if not rows:
		return []

	dim_fields = get_dimension_fieldnames()
	transferred_lot = frappe.db.get_value("SD YRP Lot", doc.lot, "transferred_lot") if doc.get("lot") else None
	plans = []
	for row in rows:
		# _transfer_alternative_stock always issues from parent transferred_lot at the supplier warehouse.
		if transferred_lot and row.get("lot") == transferred_lot and row.warehouse == warehouse:
			continue
		stock_qty = abs(flt(row.qty))
		value = abs(flt(row.stock_value_difference))
		if stock_qty <= QTY_TOLERANCE or value <= QTY_TOLERANCE:
			continue
		plans.append(
			{
				"source_row": row.voucher_detail_no or row.name,
				"stock_entry": row.voucher_no,
				"item_variant": row.item,
				"stock_quantity": stock_qty,
				"stock_uom": row.uom,
				"dimensions": {fn: row.get(fn) for fn in dim_fields},
				"ledger_detail": {
					"sle": row.name,
					"qty": stock_qty,
					"value": value,
					"rate": value / stock_qty,
				},
			}
		)
	return plans


def find_missing_downstream_lineage(outputs):
	"""Walk downstream consumption from output receipts using process_adjustment rules; return first missing SLE."""
	output_sles = list(dict.fromkeys(o.output_receipt_sle for o in (outputs or []) if o.get("output_receipt_sle")))
	if not output_sles:
		return None

	val_dims = tuple(get_valuation_dimensions())
	dim_cols = "".join(f", `{d}`" for d in val_dims)
	visited_receipts = set()
	visited_outgoings = set()
	frontier = output_sles

	while frontier:
		batch = [sle for sle in frontier if sle not in visited_receipts]
		frontier = []
		if not batch:
			break
		visited_receipts.update(batch)

		receipts = frappe.db.sql(
			f"""
			SELECT name, item, warehouse, posting_datetime{dim_cols}
			FROM `tabYRP Stock Ledger Entry`
			WHERE name IN %(names)s AND is_cancelled = 0 AND qty > 0
			""",
			{"names": tuple(batch)},
			as_dict=True,
		)
		if not receipts:
			continue

		outgoings = _get_downstream_outgoings_for_receipts(receipts, val_dims, visited_outgoings)
		if not outgoings:
			continue

		links_by_out = _get_active_production_links_map(outgoings)
		valid_paired = _get_valid_paired_receipt_set(outgoings)

		for out in outgoings:
			links = links_by_out.get(out.name)
			if links:
				if sum(max(flt(link.allocation_weight), 0) for link in links) <= 0:
					return out.name
				for link in links:
					if link.output_receipt_sle not in visited_receipts:
						frontier.append(link.output_receipt_sle)
				continue
			if out.paired_stock_ledger_entry and out.paired_stock_ledger_entry in valid_paired:
				if out.paired_stock_ledger_entry not in visited_receipts:
					frontier.append(out.paired_stock_ledger_entry)
				continue
			if _outgoing_requires_persisted_lineage(out):
				return out.name

	return None


def get_skipped_lineage_comment(plans, missing_sle):
	lines = []
	for plan in plans:
		value = flt((plan.get("ledger_detail") or {}).get("value"))
		qty = f"{round(flt(plan.get('stock_quantity')), 3):g}"
		uom = plan.get("stock_uom") or plan.get("uom") or ""
		if plan.get("stock_entry"):
			label = _("Material Issue {0}").format(escape_html(plan["stock_entry"]))
		else:
			se_list = ", ".join(plan.get("stock_entries") or [])
			label = (
				_("Stock Entry transfer ({0})").format(escape_html(se_list))
				if se_list
				else _("Stock Entry transfer")
			)
		lines.append(
			_("{0}: {1} {2} {3} (₹{4})").format(
				label,
				escape_html(plan["item_variant"]),
				qty,
				uom,
				f"{value:,.2f}",
			)
		)
	header = _(
		"Stock Entry valuation skipped on close because downstream consumption {0} is missing valuation lineage:"
	).format(escape_html(missing_sle))
	return "<br>".join([header, *lines])


def _get_arrived_transfer_stock_entries(work_order, warehouse):
	return frappe.db.sql(
		"""
		SELECT sle.*
		FROM `tabYRP Stock Ledger Entry` sle
		INNER JOIN `tabYRP Stock Entry` se ON se.name = sle.voucher_no
		LEFT JOIN `tabYRP Stock Entry` out_se ON out_se.name = se.outgoing_stock_entry
		WHERE sle.voucher_type = 'YRP Stock Entry'
		  AND sle.is_cancelled = 0
		  AND sle.qty > 0
		  AND sle.warehouse = %(warehouse)s
		  AND se.docstatus = 1
		  AND (
			(
				se.purpose = 'Send to Warehouse'
				AND se.against = 'YRP Work Order'
				AND se.against_id = %(work_order)s
			)
			OR (
				se.purpose = 'Receive at Warehouse'
				AND (
					(se.against = 'YRP Work Order' AND se.against_id = %(work_order)s)
					OR (
						out_se.docstatus = 1
						AND out_se.purpose = 'Send to Warehouse'
						AND out_se.against = 'YRP Work Order'
						AND out_se.against_id = %(work_order)s
					)
				)
			)
		  )
		ORDER BY sle.posting_datetime, sle.creation, sle.name
		""",
		{"work_order": work_order, "warehouse": warehouse},
		as_dict=True,
	)


def _group_arrived_transfers(doc, warehouse, arrived_rows, dim_fields):
	grouped = {}
	for row in arrived_rows:
		if get_job_worker_stock_variant(doc, row.item) != row.item:
			continue
		dims = {fn: row.get(fn) for fn in dim_fields}
		bucket = bucket_key(row.item, warehouse, dims)
		group = grouped.setdefault(
			bucket,
			{
				"item": row.item,
				"uom": row.uom,
				"dimensions": dims,
				"detail_no": row.voucher_detail_no or row.name,
				"arrived_qty": 0.0,
				"stock_entries": set(),
			},
		)
		group["arrived_qty"] += flt(row.qty)
		if row.get("voucher_no"):
			group["stock_entries"].add(row.voucher_no)
	return grouped


def _transfer_bucket_leftover(bucket, arrived_qty, bucket_state, grn_consumed, unreversed_close, precision):
	if bucket_state.deliverable_rows.get(bucket):
		# Deliverable rows already netted DC delivered - stock_update; subtract over-consumption
		# above DC plus any raw GRN consumption not reflected in deliverable.stock_update.
		extra_grn = max(flt(grn_consumed.get(bucket)) - flt(bucket_state.stock_update.get(bucket)), 0.0)
		consumed = flt(bucket_state.overconsumed.get(bucket)) + extra_grn
	else:
		consumed = flt(grn_consumed.get(bucket)) + flt(unreversed_close.get(bucket))
	return flt(arrived_qty - consumed, precision)


def _get_wo_grn_consumed_by_bucket(work_order, warehouse, dim_fields):
	dim_sql = "".join(f", sle.`{fieldname}`" for fieldname in dim_fields)
	rows = frappe.db.sql(
		f"""
		SELECT sle.item, sle.warehouse, ABS(sle.qty) AS qty{dim_sql}
		FROM `tabYRP Stock Ledger Entry` sle
		INNER JOIN `tabYRP Goods Received Note` g ON g.name = sle.voucher_no
		WHERE sle.voucher_type = 'YRP Goods Received Note'
		  AND sle.is_cancelled = 0
		  AND sle.qty < 0
		  AND sle.warehouse = %(warehouse)s
		  AND g.docstatus = 1
		  AND g.against = 'YRP Work Order'
		  AND g.against_id = %(work_order)s
		  AND g.is_return = 0
		  AND g.is_rework = 0
		""",
		{"work_order": work_order, "warehouse": warehouse},
		as_dict=True,
	)
	totals = {}
	for row in rows or []:
		dims = {fn: row.get(fn) for fn in dim_fields}
		key = bucket_key(row.item, warehouse, dims)
		totals[key] = totals.get(key, 0.0) + flt(row.qty)
	return totals


def _get_unreversed_close_qty_by_bucket(work_order, warehouse, dim_fields):
	from essdee_yrp.work_order_reopen import get_unreversed_close_entries

	correction_details = set()
	if frappe.db.exists("DocType", "YRP Work Order Correction"):
		correction_names = frappe.get_all(
			"YRP Work Order Correction",
			filters={"work_order": work_order, "docstatus": 1},
			pluck="name",
		)
		if correction_names:
			correction_details = set(
				frappe.get_all(
					"YRP Work Order Deliverables",
					filters={"parent": ["in", correction_names], "parenttype": "YRP Work Order Correction"},
					pluck="name",
				)
			)
	totals = {}
	for entry in get_unreversed_close_entries(work_order) or []:
		if entry.warehouse != warehouse or entry.voucher_detail_no in correction_details:
			continue
		dims = {fn: entry.get(fn) for fn in dim_fields}
		key = bucket_key(entry.item, warehouse, dims)
		totals[key] = totals.get(key, 0.0) + abs(flt(entry.qty))
	return totals


def _get_downstream_outgoings_for_receipts(receipts, val_dims, visited_outgoings):
	buckets = {}
	for row in receipts:
		key = (row.item, row.warehouse, tuple(row.get(d) for d in val_dims))
		if key not in buckets or row.posting_datetime < buckets[key]:
			buckets[key] = row.posting_datetime

	items = list(buckets.items())
	outgoings = []
	for start in range(0, len(items), LINEAGE_BUCKET_CHUNK_SIZE):
		chunk = items[start : start + LINEAGE_BUCKET_CHUNK_SIZE]
		clauses = []
		params = []
		for (item, warehouse, dim_vals), min_dt in chunk:
			parts = ["sle.item = %s", "sle.warehouse = %s", "sle.posting_datetime >= %s"]
			params.extend([item, warehouse, min_dt])
			for dim, val in zip(val_dims, dim_vals):
				if val is None:
					parts.append(f"sle.`{dim}` IS NULL")
				else:
					parts.append(f"sle.`{dim}` = %s")
					params.append(val)
			clauses.append("(" + " AND ".join(parts) + ")")

		rows = frappe.db.sql(
			f"""
			SELECT sle.name, sle.voucher_type, sle.voucher_no, sle.paired_stock_ledger_entry,
			       se.purpose AS se_purpose
			FROM `tabYRP Stock Ledger Entry` sle
			LEFT JOIN `tabYRP Stock Entry` se
			  ON sle.voucher_type = 'YRP Stock Entry' AND se.name = sle.voucher_no
			WHERE sle.is_cancelled = 0
			  AND sle.qty < 0
			  AND ({" OR ".join(clauses)})
			""",
			tuple(params),
			as_dict=True,
		)
		for row in rows:
			if row.name not in visited_outgoings:
				visited_outgoings.add(row.name)
				outgoings.append(row)
	return outgoings


def _get_active_production_links_map(outgoings):
	rows = frappe.db.sql(
		"""
		SELECT consumption_sle, output_receipt_sle, allocation_weight
		FROM `tabYRP Stock Valuation Production Link`
		WHERE consumption_sle IN %(names)s AND active = 1
		""",
		{"names": tuple(row.name for row in outgoings)},
		as_dict=True,
	)
	by_out = {}
	for row in rows:
		by_out.setdefault(row.consumption_sle, []).append(row)
	return by_out


def _get_valid_paired_receipt_set(outgoings):
	paired_ids = tuple({row.paired_stock_ledger_entry for row in outgoings if row.paired_stock_ledger_entry})
	if not paired_ids:
		return set()
	rows = frappe.db.sql(
		"""
		SELECT name
		FROM `tabYRP Stock Ledger Entry`
		WHERE name IN %(names)s AND is_cancelled = 0 AND qty > 0
		""",
		{"names": paired_ids},
		as_dict=True,
	)
	return {row.name for row in rows}


def _outgoing_requires_persisted_lineage(out):
	if out.voucher_type in {"YRP Delivery Challan", "YRP Goods Received Note"}:
		return True
	return out.voucher_type == "YRP Stock Entry" and out.se_purpose in LINEAGE_STOCK_ENTRY_PURPOSES

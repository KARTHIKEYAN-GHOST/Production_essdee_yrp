import frappe
from frappe.utils import cint, flt, today

from essdee_yrp.planning.dashboard import ladder
from essdee_yrp.planning.dashboard.lot_metrics import LotMetrics, get_sewing_processes
from essdee_yrp.planning.dashboard.production_orders import (
	DELIVERY_CHALLAN,
	GOODS_RECEIVED_NOTE,
	LOT,
	OPEN_PPO_FILTERS,
	PPO,
	enrich_lot_packing_combos,
	get_delivery_challan_details,
	get_goods_received_note_details,
	get_iso_date,
	get_item_pieces_per_box,
	get_latest_delivery_challans_by_process,
	get_latest_goods_received_notes_by_process,
	get_latest_purchase_order_grns,
	get_latest_work_order_document,
	get_linked_lots,
	get_lots,
	get_lots_by_names,
	get_lots_with_work_orders,
	get_ordered_boxes,
	get_ppo_details,
	get_ppo_quantity,
	get_ppo_time_and_action_summaries,
	get_product_categories,
	get_purchase_order_details,
	get_purchase_orders,
	get_time_and_action_summaries,
	resolve_fallback_pieces_per_box,
)
from essdee_yrp.planning.dashboard.set_quantities import get_order_set_parts_counts

ZERO_FIGURES = ("planned", "cut", "stitch", "packed", "total", "dispatch", "to_alternative")


def get_ta_status(ta_summary, delivery):
	"""On Time / Delayed comparing T&A expected delivery against PPO delivery date; T&A Not Created when none."""
	if not ta_summary:
		return "T&A Not Created"
	expected = ta_summary.get("expected_delivery") or ta_summary.get("last_rescheduled_date")
	if expected and delivery:
		return "Delayed" if expected > delivery else "On Time"
	return ta_summary.get("status") or "In Progress"


def get_ppo_ta_fields(ta_summary, delivery):
	"""T&A status, last completed action, its rescheduled/actual dates and expected delivery for a PPO-only row."""
	return {
		"ta_name": ta_summary["name"] if ta_summary else None,
		"ta_status": get_ta_status(ta_summary, delivery),
		"ta_last_action": ta_summary["last_action"] if ta_summary else None,
		"ta_last_rescheduled_date": ta_summary["last_rescheduled_date"] if ta_summary else None,
		"ta_last_actual_date": ta_summary["last_actual_date"] if ta_summary else None,
		"ta_expected_delivery": ta_summary["expected_delivery"] if ta_summary else None,
		"ta_expected_action": ta_summary.get("expected_action") if ta_summary else None,
	}


def is_ta_not_created(row, lot_tas, ppo_tas):
	"""True when an open non-dispatched lot, or a lot-less open PPO, has no non-cancelled T&A."""
	if row.get("lot"):
		return row.get("status") != "Dispatched" and row["lot"] not in lot_tas
	if row.get("status") == ladder.LOTS_CLOSED:
		return False
	return row["ppo"] not in ppo_tas


def pick_latest_stage_document(by_lot, lot, processes):
	"""Most recent submitted document for `lot` whose process_name is in `processes`; None when none match."""
	docs = by_lot.get(lot)
	if not docs or not processes:
		return None
	matches = [docs[process] for process in processes if process in docs]
	if not matches:
		return None
	return min(matches, key=lambda entry: entry[0])[1]


def get_dashboard_data():
	"""Every submitted Open PPO and its open lots with status and quantities, for the factory-wide Dashboard."""
	ppo_fields = ["name", "delivery_date", "posting_date", "production_detail"]
	if frappe.db.has_column(PPO, "location"):
		ppo_fields.append("location")
	production_orders = frappe.get_list(
		PPO,
		filters=OPEN_PPO_FILTERS,
		fields=ppo_fields,
		order_by="name asc",
		limit_page_length=0,
	)
	lots = get_lots([row["name"] for row in production_orders])
	lot_names = [row["name"] for row in lots]
	started = get_lots_with_work_orders(lot_names)
	latest_dcs = get_latest_delivery_challans_by_process(lot_names)
	latest_grns = get_latest_goods_received_notes_by_process(lot_names)
	sewing = get_sewing_processes()
	metrics = LotMetrics(lots, sewing, include_dashboard=True)
	purchase_lines = getattr(metrics, "purchase_lines", None)
	qualifying_pos_by_lot = (
		{lot_name: {line[0] for line in lines} for lot_name, lines in purchase_lines.items()}
		if isinstance(purchase_lines, dict)
		else None
	)
	latest_po_grns = get_latest_purchase_order_grns(lot_names, qualifying_pos_by_lot)
	ppos = get_ppo_details(
		production_orders, lots, {lot["name"]: metrics.get_lot_quantity(lot["name"]) for lot in lots}
	)
	ppo_only_rows = get_ppo_only_rows(production_orders, lots, ppos, sewing)
	lot_ta_summaries = get_time_and_action_summaries(LOT, lot_names)
	lot_tas = set(lot_ta_summaries)
	ppo_ta_summaries = get_ppo_time_and_action_summaries([row["ppo"] for row in ppo_only_rows])
	ppo_tas = set(ppo_ta_summaries)
	categories = get_product_categories(
		[*(lot["item"] for lot in lots), *(row["item"] for row in ppo_only_rows)]
	)
	lot_rows = []
	for lot in lots:
		lot_name = lot["name"]
		summary = metrics.get_summary(lot_name)
		status = summary["status"]
		po_grn = latest_po_grns.get(lot_name)
		if status in (ladder.MATERIAL_RECEIVED, ladder.PO_CREATED):
			last_dc = None
			last_grn = po_grn
		else:
			prod_orders = metrics.get_production_orders(lot_name)
			stage_processes = ladder.get_current_stage_processes(status, prod_orders, sewing)
			packing_collision = False
			if status == "Packing in progress" and isinstance(prod_orders, list):
				packing_wos = [o["name"] for o in prod_orders if cint(o.get("includes_packing"))]
				non_packing_procs = {
					o.get("process_name") for o in prod_orders if not cint(o.get("includes_packing"))
				}
				if stage_processes & non_packing_procs:
					packing_collision = True
					last_dc = get_latest_work_order_document(DELIVERY_CHALLAN, packing_wos)
					last_grn = get_latest_work_order_document(
						GOODS_RECEIVED_NOTE, packing_wos, non_return_only=True
					)
			if not packing_collision:
				last_dc = pick_latest_stage_document(latest_dcs, lot_name, stage_processes)
				last_grn = pick_latest_stage_document(latest_grns, lot_name, stage_processes)
		ppo_info = ppos[lot["production_order"]]
		po_last_grn = (
			po_grn
			if (status == ladder.PO_CREATED or summary.get("purchase_split") or summary.get("purchase_orders"))
			else None
		)
		lot_rows.append(
			{
				**get_lot_row(
					lot,
					ppo_info,
					metrics,
					lot_name in started,
					last_dc=last_dc,
					last_grn=last_grn,
					po_last_grn=po_last_grn,
					summary=summary,
				),
				**get_ppo_ta_fields(lot_ta_summaries.get(lot_name), ppo_info.get("delivery")),
			}
		)
	ppo_only_rows = [
		{**row, **get_ppo_ta_fields(ppo_ta_summaries.get(row["ppo"]), row.get("delivery"))}
		for row in ppo_only_rows
	]
	all_rows = [*lot_rows, *ppo_only_rows]
	po_names = [
		order["name"]
		for row in all_rows
		for order in (row.get("purchase_orders") or [])
		if order.get("name")
	]
	dc_names = [row["last_dc"]["name"] for row in lot_rows if row.get("last_dc") and row["last_dc"].get("name")]
	grn_names = [
		doc["name"]
		for row in lot_rows
		for doc in (row.get("last_grn"), row.get("po_last_grn"))
		if doc and doc.get("name")
	]
	return {
		"as_of": today(),
		"sewing_processes": sewing,
		"ppos": ppos,
		"purchase_orders": get_purchase_order_details(po_names),
		"delivery_challans": get_delivery_challan_details(dc_names),
		"goods_received_notes": get_goods_received_note_details(grn_names),
		"lots": [
			{
				**row,
				"product_category": categories.get(row["item"]),
				"location": ppos.get(row["ppo"], {}).get("location"),
				"ta_not_created": is_ta_not_created(row, lot_tas, ppo_tas),
			}
			for row in all_rows
		],
	}


def get_unlinked_ppo_pieces(unlinked_orders, ppos):
	"""{PPO: (pieces, pieces_per_box, conversion)} for truly unlinked PPOs (`Lot not linked` / `Lot not linked, PO created`).

	Precedence: SD YRP FG Item Master `pcs_per_box` -> explicit approved PPO `production_detail` -> single approved IPD `packing_combo`.
	"""
	need = [
		order
		for order in unlinked_orders
		if ppos[order["name"]].get("pieces") is None and flt(ppos[order["name"]].get("boxes")) > 0
	]
	if not need:
		return {}
	single_items = [
		ppos[order["name"]]["item"]
		for order in need
		if ppos[order["name"]].get("item") and "," not in ppos[order["name"]]["item"]
	]
	item_ppb = get_item_pieces_per_box(single_items) if single_items else {}
	set_parts = get_order_set_parts_counts(need, ppos)
	ipd_names = sorted(
		{
			order.get("production_detail")
			for order in need
			if order.get("production_detail")
			and (item_ppb.get(ppos[order["name"]].get("item")) or (None, None))[1]
			not in ("fg item master", "item master")
		}
	)
	ipd_combos = {}
	if ipd_names:
		has_approval = frappe.db.has_column("YRP Item Production Detail", "approval_status")
		ipd_filters = {"name": ["in", ipd_names], "packing_combo": [">", 0]}
		if has_approval:
			ipd_filters["approval_status"] = "Approved"
		ipd_fields = ["name", "packing_combo", "approval_status"] if has_approval else ["name", "packing_combo"]
		for row in frappe.get_all(
			"YRP Item Production Detail",
			filters=ipd_filters,
			fields=ipd_fields,
			limit_page_length=0,
		):
			if has_approval and row.get("approval_status") != "Approved":
				continue
			combo = flt(row.get("packing_combo"))
			if combo > 0:
				ipd_combos[row["name"]] = combo
	result = {}
	for order in need:
		name = order["name"]
		boxes = flt(ppos[name].get("boxes"))
		parts_count = set_parts.get(name, 1)
		entry = item_ppb.get(ppos[name].get("item"))
		if entry and entry[1] in ("fg item master", "item master"):
			ppb, conv = entry
		else:
			direct_combo = flt(ipd_combos.get(order.get("production_detail")))
			if direct_combo > 0:
				ppb, conv = direct_combo, "packing combo"
			elif entry:
				ppb, conv = entry
			else:
				continue
		effective_ppb = flt(ppb * parts_count, 3)
		result[name] = (flt(boxes * effective_ppb, 3), effective_ppb, conv)
	return result


def get_ppo_only_rows(production_orders, lots, ppos, sewing=None):
	"""Rows for Open PPOs with no open lot row: Lot not linked (PO created when a Purchase Order is against it) with no lot at all, Lots closed when every lot is closed."""
	with_lot_rows = {lot["production_order"] for lot in lots}
	orders = [row for row in production_orders if row["name"] not in with_lot_rows]
	linked = get_linked_lots([row["name"] for row in orders])
	unlinked_orders = [order for order in orders if order["name"] not in linked]
	purchase_orders = get_purchase_orders([order["name"] for order in unlinked_orders])
	unlinked_pieces = get_unlinked_ppo_pieces(unlinked_orders, ppos)
	closed_orders = [
		order for order in orders if order["name"] in linked and "Open" not in linked[order["name"]].values()
	]
	closed_quantities = get_closed_ppo_quantities(closed_orders, linked, ppos, sewing)
	rows = []
	for order in orders:
		name = order["name"]
		if name not in linked:
			ppo_info = ppos[name]
			if name in unlinked_pieces:
				pieces, ppb, conv = unlinked_pieces[name]
				ppo_info = {**ppo_info, "pieces": pieces, "pieces_per_box": ppb, "conversion": conv}
				ppos[name] = ppo_info
			status = ladder.LOT_NOT_LINKED_PO_CREATED if purchase_orders.get(name) else ladder.LOT_NOT_LINKED
			rows.append(
				get_ppo_only_row(order, ppo_info, status, purchase_orders=purchase_orders.get(name))
			)
		elif "Open" not in linked[name].values():
			closed = ", ".join(f"{lot} ({status})" for lot, status in sorted(linked[name].items()))
			rows.append(
				{
					**get_ppo_only_row(order, ppos[name], ladder.LOTS_CLOSED, closed),
					**closed_quantities.get(name, {}),
				}
			)
	return rows


def get_closed_ppo_quantities(orders, linked, ppos, sewing=None):
	"""Summed lot quantities (qty, cut, stitch, packed, dispatch, balance, ppo_qty) from the closed lots of each `Lots closed, PPO open` PPO."""
	if not orders:
		return {}
	lot_names = sorted({lot for order in orders for lot in linked.get(order["name"], ())})
	closed_lots = get_lots_by_names(lot_names)
	if not closed_lots:
		return {}
	by_name = {lot["name"]: lot for lot in closed_lots}
	enriched_by_name = {lot["name"]: lot for lot in enrich_lot_packing_combos(closed_lots)}
	started = get_lots_with_work_orders(list(by_name))
	metrics = LotMetrics(closed_lots, sewing)
	lot_quantities = {lot["name"]: metrics.get_lot_quantity(lot["name"]) for lot in closed_lots}
	ordered_boxes = get_ordered_boxes([order["name"] for order in orders])
	initial = {}
	needs_fallback = []
	for order in orders:
		name = order["name"]
		ppo_lots = [enriched_by_name[lot] for lot in sorted(linked.get(name, ())) if lot in enriched_by_name]
		if not ppo_lots:
			continue
		totals = dict.fromkeys(ZERO_FIGURES, 0.0)
		qty = 0.0
		is_set = False
		for lot in ppo_lots:
			summary = metrics.get_summary(lot["name"])
			qty += flt(summary["qty"])
			is_set = is_set or bool(summary["is_set"])
			if lot["name"] in started:
				for field in ZERO_FIGURES:
					totals[field] += flt(summary[field])
		closed_qty_info = get_ppo_quantity(
			ppos[name]["boxes"], ppo_lots, lot_quantities, ordered_boxes.get(name, {})
		)
		initial[name] = (order, ppo_lots, qty, is_set, totals, closed_qty_info)
		if closed_qty_info["pieces"] is None and flt(ppos[name].get("boxes")) > 0:
			needs_fallback.append(order)
	fallbacks = resolve_fallback_pieces_per_box(needs_fallback, ppos) if needs_fallback else {}
	result = {}
	for name, (order, ppo_lots, qty, is_set, totals, closed_qty_info) in initial.items():
		if closed_qty_info["pieces"] is None and name in fallbacks:
			closed_qty_info = get_ppo_quantity(
				ppos[name]["boxes"],
				ppo_lots,
				lot_quantities,
				ordered_boxes.get(name, {}),
				fallback_ppb=fallbacks[name],
			)
		closed_ppo_qty = closed_qty_info["pieces"]
		ppo_qty = closed_ppo_qty if closed_ppo_qty is not None else ppos[name]["pieces"]
		if closed_ppo_qty is not None and ppos[name].get("pieces") is None:
			ppos[name] = {
				**ppos[name],
				"pieces": closed_ppo_qty,
				"pieces_per_box": closed_qty_info["pieces_per_box"],
				"conversion": closed_qty_info["conversion"],
			}
		result[name] = {
			"qty": flt(qty, 3),
			"is_set": is_set,
			"ppo_qty": flt(ppo_qty, 3) if ppo_qty is not None else None,
			**{field: flt(totals[field], 3) for field in ZERO_FIGURES},
			"balance": ladder.get_balance(ppo_qty, totals["dispatch"]) if ppo_qty is not None else None,
		}
	return result


def get_ppo_only_row(order, ppo, status, closed_lots=None, purchase_orders=None):
	"""An Open PPO row without a lot: PPO item, quantity and Purchase Orders only, lot figures left empty."""
	return {
		"lot": None,
		"closed_lots": closed_lots,
		"purchase_orders": purchase_orders or [],
		"ppo": order["name"],
		"posting_date": get_iso_date(order.get("posting_date")),
		"item": ppo["item"],
		"delivery": ppo["delivery"],
		"ppo_qty": ppo["pieces"],
		"has_work_order": False,
		"status": status,
		"status_rank": ladder.get_status_rank(status, 0),
		"cutting_start_date": None,
		"cutting_end_date": None,
	}


def get_lot_row(
	lot, ppo, metrics, has_work_order, last_dc=None, last_grn=None, po_last_grn=None, summary=None
):
	"""One Dashboard lot: pieces (sets for set items) with its share of the PPO and Balance = that share − dispatched."""
	if summary is None:
		summary = (
			metrics.get_summary(lot["name"], include_dashboard=True)
			if isinstance(metrics, LotMetrics)
			else metrics.get_summary(lot["name"])
		)
	figures = (
		{key: summary[key] for key in ZERO_FIGURES} if has_work_order else dict.fromkeys(ZERO_FIGURES, 0.0)
	)
	share = ppo["lot_shares"].get(lot["name"])
	ppo_quantity = flt(share, 3) if share is not None else None
	return {
		"lot": lot["name"],
		"ppo": lot["production_order"],
		"item": lot["item"],
		"production_detail": lot.get("production_detail") or None,
		"season": lot.get("season") or None,
		"boxes": flt(lot.get("total_quantity"), 3) if lot.get("total_quantity") else None,
		"delivery": ppo["delivery"],
		"qty": summary["qty"],
		"is_set": summary["is_set"],
		"ppo_qty": ppo_quantity,
		"has_work_order": has_work_order,
		"status": summary["status"],
		"status_rank": summary["status_rank"],
		"previous_stage": summary.get("previous_stage"),
		"process_delivered": flt(summary.get("process_delivered"), 3),
		"process_received": flt(summary.get("process_received"), 3),
		"process_delivered_uom": summary.get("process_delivered_uom"),
		"process_received_uom": summary.get("process_received_uom"),
		"purchase_split": summary["purchase_split"],
		"purchase_orders": summary.get("purchase_orders") or [],
		"last_dc": last_dc,
		"last_grn": last_grn,
		"po_last_grn": po_last_grn,
		"cutting_start_date": summary.get("cutting_start_date"),
		"cutting_end_date": summary.get("cutting_end_date"),
		**figures,
		"balance": ladder.get_balance(ppo_quantity, figures["dispatch"]) if ppo_quantity is not None else None,
	}

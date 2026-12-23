import frappe
from frappe.utils import flt, today

from essdee_yrp.planning.dashboard import ladder
from essdee_yrp.planning.dashboard.lot_metrics import LotMetrics, get_sewing_processes
from essdee_yrp.planning.dashboard.production_orders import (
	LOT,
	OPEN_PPO_FILTERS,
	PPO,
	get_delivery_challan_details,
	get_goods_received_note_details,
	get_iso_date,
	get_latest_delivery_challans_by_process,
	get_latest_goods_received_notes_by_process,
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
)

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
	production_orders = frappe.get_list(
		PPO,
		filters=OPEN_PPO_FILTERS,
		fields=["name", "delivery_date", "posting_date"],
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
		if status == ladder.MATERIAL_RECEIVED:
			dc_processes, grn_processes = set(), {""}
		else:
			stage_processes = ladder.get_current_stage_processes(
				status, metrics.get_production_orders(lot_name), sewing
			)
			dc_processes, grn_processes = stage_processes, stage_processes
		ppo_info = ppos[lot["production_order"]]
		lot_rows.append(
			{
				**get_lot_row(
					lot,
					ppo_info,
					metrics,
					lot_name in started,
					last_dc=pick_latest_stage_document(latest_dcs, lot_name, dc_processes),
					last_grn=pick_latest_stage_document(latest_grns, lot_name, grn_processes),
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
		row["last_grn"]["name"] for row in lot_rows if row.get("last_grn") and row["last_grn"].get("name")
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
				"ta_not_created": is_ta_not_created(row, lot_tas, ppo_tas),
			}
			for row in all_rows
		],
	}


def get_ppo_only_rows(production_orders, lots, ppos, sewing=None):
	"""Rows for Open PPOs with no open lot row: Lot not linked (PO created when a Purchase Order is against it) with no lot at all, Lots closed when every lot is closed."""
	with_lot_rows = {lot["production_order"] for lot in lots}
	orders = [row for row in production_orders if row["name"] not in with_lot_rows]
	linked = get_linked_lots([row["name"] for row in orders])
	purchase_orders = get_purchase_orders([row["name"] for row in orders if row["name"] not in linked])
	closed_orders = [
		order for order in orders if order["name"] in linked and "Open" not in linked[order["name"]].values()
	]
	closed_quantities = get_closed_ppo_quantities(closed_orders, linked, ppos, sewing)
	rows = []
	for order in orders:
		name = order["name"]
		if name not in linked:
			status = ladder.LOT_NOT_LINKED_PO_CREATED if purchase_orders.get(name) else ladder.LOT_NOT_LINKED
			rows.append(
				get_ppo_only_row(order, ppos[name], status, purchase_orders=purchase_orders.get(name))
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
	started = get_lots_with_work_orders(list(by_name))
	metrics = LotMetrics(closed_lots, sewing)
	lot_quantities = {lot["name"]: metrics.get_lot_quantity(lot["name"]) for lot in closed_lots}
	ordered_boxes = get_ordered_boxes([order["name"] for order in orders])
	result = {}
	for order in orders:
		name = order["name"]
		ppo_lots = [by_name[lot] for lot in sorted(linked.get(name, ())) if lot in by_name]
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
		ppo_qty = ppos[name]["pieces"]
		if ppo_qty is None:
			ppo_qty = get_ppo_quantity(
				ppos[name]["boxes"], ppo_lots, lot_quantities, ordered_boxes.get(name, {})
			)["pieces"]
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
	}


def get_lot_row(lot, ppo, metrics, has_work_order, last_dc=None, last_grn=None, summary=None):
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
	ppo_quantity = flt(ppo["lot_shares"].get(lot["name"]), 3)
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
		**figures,
		"balance": ladder.get_balance(ppo_quantity, figures["dispatch"]),
	}

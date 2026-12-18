"""All 10 Sewing Industrial Engineering (IE) & Production Cadre reports."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

from essdee_yrp.ie.api import has_ie_report_permission
from essdee_yrp.ie.cadre_engine import build_cadre_dataset


def _parse_filters(filters) -> dict[str, Any]:
	if isinstance(filters, str):
		if not filters:
			return {}
		try:
			return json.loads(filters)
		except json.JSONDecodeError:
			frappe.throw("Invalid report filters JSON.", exc=frappe.ValidationError)
	return dict(filters or {})


def _default_dates(f: dict[str, Any]) -> tuple[str, str]:
	to_date = str(getdate(f.get("to_date") or nowdate()))
	from_date = str(getdate(f.get("from_date") or add_days(to_date, -30)))
	return from_date, to_date


@frappe.whitelist()
def run_ie_report(report_key: str, filters=None) -> dict[str, Any]:
	if not has_ie_report_permission(report_key):
		frappe.throw("Not permitted to run this IE report.", frappe.PermissionError)
	f = _parse_filters(filters)
	from_date, to_date = _default_dates(f)
	supplier = (f.get("supplier") or "").strip() or None
	work_station = (f.get("work_station") or "").strip() or None
	lot = (f.get("lot") or "").strip() or None
	item = (f.get("item") or "").strip() or None
	employee = (f.get("employee") or "").strip() or None
	operation = (f.get("operation") or "").strip() or None
	source = (f.get("source") or "auto").strip().lower()

	handlers = {
		"daily_cadre": _report_daily_cadre,
		"weekly_dashboard": _report_weekly_dashboard,
		"wo_target_vs_actual": _report_wo_target_vs_actual,
		"monthly_summary": _report_monthly_summary,
		"article_cost_analysis": _report_article_cost_analysis,
		"npt_analytics": _report_npt_analytics,
		"hourly_production": _report_hourly_production,
		"operator_performance": _report_operator_performance,
		"checker_performance": _report_checker_performance,
		"workstation_unit_audit": _report_workstation_unit_audit,
	}
	fn = handlers.get(report_key)
	if not fn:
		frappe.throw(f"Unknown IE report key: {report_key}")

	return fn(
		from_date=from_date,
		to_date=to_date,
		supplier=supplier,
		work_station=work_station,
		lot=lot,
		item=item,
		employee=employee,
		operation=operation,
		source=source,
	)


# ---------------------------------------------------------------------------
# 1. Daily Sewing Cadre
# ---------------------------------------------------------------------------


def _summarize_cadre_rows(
	rows: list[dict[str, Any]],
	base_summary: dict[str, Any] | None = None,
	zero_rate_count: int | None = None,
	absent_count: int | None = None,
	unallocated_count: int | None = None,
) -> dict[str, Any]:
	tot_out = sum(flt(r["output"]) for r in rows)
	tot_chk = sum(flt(r["checking_output"]) for r in rows)
	tot_md = sum(flt(r["total_mandays"]) for r in rows)
	rated_md = sum(flt(r["rated_mandays"]) for r in rows)
	zero_md = sum(flt(r["zero_rate_mandays"]) for r in rows)
	tot_avail = sum(flt(r["avail_mins"]) for r in rows)
	tot_npt = sum(flt(r["npt_mins"]) for r in rows)
	tot_earned = sum(flt(r["earned_mins"]) for r in rows)
	tot_wages = sum(flt(r["wages"]) for r in rows)
	tot_oh = sum(flt(r["overhead"]) for r in rows)
	tot_cost = tot_wages + tot_oh
	tot_budget = sum(flt(r["budget_value"]) for r in rows)
	net_avail = max(tot_avail - tot_npt, 0.0)
	base = base_summary or {}
	return {
		"total_output": round(tot_out, 0),
		"total_checking_output": round(tot_chk, 0),
		"total_mandays": round(tot_md, 2),
		"rated_mandays": round(rated_md, 2),
		"zero_rate_mandays": round(zero_md, 2),
		"pcs_per_head": round(tot_out / tot_md, 1) if tot_md > 0 else 0.0,
		"total_avail_mins": round(tot_avail, 1),
		"total_npt_mins": round(tot_npt, 1),
		"npt_percent": round((tot_npt / tot_avail) * 100.0, 2) if tot_avail > 0 else 0.0,
		"total_earned_mins": round(tot_earned, 1),
		"gross_eff_percent": round((tot_earned / tot_avail) * 100.0, 1) if tot_avail > 0 else 0.0,
		"net_eff_percent": round((tot_earned / net_avail) * 100.0, 1) if net_avail > 0 else 0.0,
		"total_wages": round(tot_wages, 2),
		"total_overhead": round(tot_oh, 2),
		"total_cost": round(tot_cost, 2),
		"cost_per_pc_wo_oh": round(tot_wages / tot_out, 2) if tot_out > 0 else 0.0,
		"cost_per_pc_with_oh": round(tot_cost / tot_out, 2) if tot_out > 0 else 0.0,
		"avg_budget_per_pc": round(tot_budget / tot_out, 2) if tot_out > 0 else 0.0,
		"total_budget_value": round(tot_budget, 2),
		"total_pnl": round(tot_budget - tot_cost, 2),
		"zero_rate_count": zero_rate_count if zero_rate_count is not None else base.get("zero_rate_count", 0),
		"absent_count": absent_count if absent_count is not None else base.get("absent_count", 0),
		"unallocated_count": (
			unallocated_count if unallocated_count is not None else base.get("unallocated_count", 0)
		),
		"hr_error": base.get("hr_error"),
	}


def _report_daily_cadre(from_date, to_date, supplier, work_station, lot, item, source, **_):
	ds = build_cadre_dataset(
		from_date=from_date,
		to_date=to_date,
		supplier=supplier,
		work_station=work_station,
		source=source,
	)
	rows = ds["rows"]
	zero_exc = ds["zero_rate_exceptions"]
	absent_exc = ds["absent_exceptions"]
	unalloc_exc = ds["unallocated_exceptions"]
	if lot or item:
		if lot:
			rows = [r for r in rows if r.get("lot") == lot]
		if item:
			rows = [r for r in rows if r.get("item") == item]
		matched_keys = {(r["date"], r["work_station"]) for r in rows}
		matched_dates = {r["date"] for r in rows}
		zero_exc = [
			e
			for e in zero_exc
			if any((e["date"], ws.strip()) in matched_keys for ws in (e.get("work_stations") or "").split(","))
		]
		absent_exc = [
			e
			for e in absent_exc
			if any((e["date"], ws.strip()) in matched_keys for ws in (e.get("work_stations") or "").split(","))
		]
		unalloc_exc = [e for e in unalloc_exc if e["date"] in matched_dates]
	rows = sorted(rows, key=lambda r: (r["date"], r["work_station"]), reverse=True)
	summary = (
		_summarize_cadre_rows(
			rows,
			base_summary=ds["summary"],
			zero_rate_count=len(zero_exc),
			absent_count=len(absent_exc),
			unallocated_count=len(unalloc_exc),
		)
		if (lot or item)
		else ds["summary"]
	)
	return {
		"report_key": "daily_cadre",
		"title": "Daily Sewing Production Cadre",
		"summary": summary,
		"cost_settings": ds["cost_settings"],
		"rows": rows,
		"zero_rate_exceptions": zero_exc,
		"absent_exceptions": absent_exc,
		"unallocated_exceptions": unalloc_exc,
	}


# ---------------------------------------------------------------------------
# 2. Sewing Weekly Dashboard (WoW Pre-Week vs Current-Week)
# ---------------------------------------------------------------------------


def _agg_cadre_group(rows: list[dict[str, Any]]) -> dict[str, float]:
	out = sum(flt(r["output"]) for r in rows)
	md = sum(flt(r["total_mandays"]) for r in rows)
	avail = sum(flt(r["avail_mins"]) for r in rows)
	npt = sum(flt(r["npt_mins"]) for r in rows)
	earned = sum(flt(r["earned_mins"]) for r in rows)
	wages = sum(flt(r["wages"]) for r in rows)
	oh = sum(flt(r["overhead"]) for r in rows)
	cost = wages + oh
	bval = sum(flt(r["budget_value"]) for r in rows)
	return {
		"output": round(out, 0),
		"mandays": round(md, 2),
		"gross_eff": round((earned / avail) * 100.0, 1) if avail > 0 else 0.0,
		"net_eff": round((earned / max(avail - npt, 0.0)) * 100.0, 1) if (avail - npt) > 0 else 0.0,
		"npt_pct": round((npt / avail) * 100.0, 2) if avail > 0 else 0.0,
		"cost_per_pc": round(cost / out, 2) if out > 0 else 0.0,
		"budget_per_pc": round(bval / out, 2) if out > 0 else 0.0,
		"pnl": round(bval - cost, 2),
	}


def _report_weekly_dashboard(from_date, to_date, supplier, work_station, lot, item, source, **_):
	end_d = getdate(to_date)
	curr_start = add_days(end_d, -6)
	prev_end = add_days(curr_start, -1)
	prev_start = add_days(prev_end, -6)

	ds = build_cadre_dataset(
		from_date=str(prev_start),
		to_date=str(end_d),
		supplier=supplier,
		work_station=work_station,
		source=source,
	)
	rows = ds["rows"]
	if lot:
		rows = [r for r in rows if r.get("lot") == lot]
	if item:
		rows = [r for r in rows if r.get("item") == item]

	prev_rows = [r for r in rows if getdate(r["date"]) <= prev_end]
	curr_rows = [r for r in rows if getdate(r["date"]) >= curr_start]

	def compare_by(key_field: str) -> list[dict[str, Any]]:
		keys = sorted({r.get(key_field) or "Unassigned" for r in rows})
		result = []
		for k in keys:
			pr = _agg_cadre_group([r for r in prev_rows if (r.get(key_field) or "Unassigned") == k])
			cr = _agg_cadre_group([r for r in curr_rows if (r.get(key_field) or "Unassigned") == k])
			result.append(
				{
					"label": k,
					"prev_output": pr["output"],
					"curr_output": cr["output"],
					"output_delta": round(cr["output"] - pr["output"], 0),
					"prev_eff": pr["gross_eff"],
					"curr_eff": cr["gross_eff"],
					"eff_delta": round(cr["gross_eff"] - pr["gross_eff"], 1),
					"prev_cost_pc": pr["cost_per_pc"],
					"curr_cost_pc": cr["cost_per_pc"],
					"curr_budget_pc": cr["budget_per_pc"],
					"prev_pnl": pr["pnl"],
					"curr_pnl": cr["pnl"],
					"pnl_delta": round(cr["pnl"] - pr["pnl"], 2),
				}
			)
		return result

	return {
		"report_key": "weekly_dashboard",
		"title": "Sewing Weekly Dashboard (WoW)",
		"periods": {
			"prev_week": f"{prev_start} to {prev_end}",
			"curr_week": f"{curr_start} to {end_d}",
		},
		"prev_summary": _agg_cadre_group(prev_rows),
		"curr_summary": _agg_cadre_group(curr_rows),
		"by_line": compare_by("work_station"),
		"by_style": compare_by("item"),
	}


# ---------------------------------------------------------------------------
# 3. Stitching WO Target vs Actual
# ---------------------------------------------------------------------------


def _report_wo_target_vs_actual(from_date, to_date, supplier, work_station, lot, item, source, **_):
	ds = build_cadre_dataset(
		from_date=from_date,
		to_date=to_date,
		supplier=supplier,
		work_station=work_station,
		source=source,
	)
	wo_filters: dict[str, Any] = {"process_name": "Stitching", "docstatus": 1}
	if supplier:
		wo_filters["supplier"] = supplier
	if lot:
		wo_filters["lot"] = lot
	if item:
		wo_filters["item"] = item
	wos = frappe.get_all(
		"YRP Work Order",
		filters=wo_filters,
		fields=[
			"name",
			"supplier",
			"lot",
			"item",
			"planned_quantity",
			"total_no_of_pieces_delivered",
			"total_no_of_pieces_received",
			"open_status",
		],
		order_by="modified desc",
		limit_page_length=0,
	)

	# Preserve newest WO first (wos is sorted modified desc)
	wo_by_lot_supplier: dict[tuple[str, str], str] = {}
	wo_by_lot: dict[str, str] = {}
	for w in wos:
		if w.get("lot"):
			wo_by_lot_supplier.setdefault((w["lot"], w.get("supplier") or ""), w["name"])
			wo_by_lot.setdefault(w["lot"], w["name"])
	by_wo: dict[str, list[dict[str, Any]]] = defaultdict(list)
	for r in ds["rows"]:
		if lot and r.get("lot") != lot:
			continue
		if item and r.get("item") != item:
			continue
		wo_key = r.get("work_order")
		if not wo_key and r.get("lot"):
			wo_key = wo_by_lot_supplier.get((r["lot"], r.get("supplier") or "")) or wo_by_lot.get(r["lot"])
		if wo_key:
			by_wo[wo_key].append(r)

	# Cumulative IE output per WO (across all dates up to to_date) so pending_qty isn't overstated on short windows
	wo_names = [w["name"] for w in wos]
	cum_ie_by_wo: dict[str, float] = {}
	if wo_names:
		for row in frappe.db.sql(
			"""
			SELECT work_order, SUM(total_line_output) AS cum_out
			FROM `tabSD YRP Hourly Operator Entry`
			WHERE work_order IN %(wos)s AND entry_date <= %(to_date)s
			GROUP BY work_order
			""",
			{"wos": tuple(wo_names), "to_date": to_date},
			as_dict=True,
		):
			cum_ie_by_wo[row["work_order"]] = flt(row["cum_out"])

	result = []
	for w in wos:
		wrows = by_wo.get(w["name"], [])
		if work_station and not wrows:
			continue
		if not wrows and flt(w.get("planned_quantity")) <= 0:
			continue
		agg = _agg_cadre_group(wrows)
		planned = flt(w.get("planned_quantity"))
		actual = agg["output"]
		cum_actual = max(actual, cum_ie_by_wo.get(w["name"], 0.0), flt(w.get("total_no_of_pieces_received")))
		pending = max(planned - cum_actual, 0.0)
		comp_pct = round((cum_actual / planned) * 100.0, 1) if planned > 0 else 0.0
		lines = sorted({r["work_station"] for r in wrows if r.get("work_station")})
		sam = round(sum(flt(r["sam"]) for r in wrows) / len(wrows), 3) if wrows else 0.0
		result.append(
			{
				"work_order": w["name"],
				"supplier": w["supplier"],
				"lot": w["lot"],
				"item": w["item"],
				"lines": ", ".join(lines) or "-",
				"planned_qty": round(planned, 0),
				"actual_output": actual,
				"pending_qty": round(pending, 0),
				"completion_pct": comp_pct,
				"mandays": agg["mandays"],
				"pcs_per_head": round(actual / agg["mandays"], 1) if agg["mandays"] > 0 else 0.0,
				"sam": sam,
				"gross_eff": agg["gross_eff"],
				"net_eff": agg["net_eff"],
				"cost_per_pc": agg["cost_per_pc"],
				"budget_per_pc": agg["budget_per_pc"],
				"pnl": agg["pnl"],
				"status": w.get("open_status") or "Open",
			}
		)

	# Sort active WOs with output first
	result.sort(key=lambda x: (-x["actual_output"], x["work_order"]))
	return {
		"report_key": "wo_target_vs_actual",
		"title": "Stitching WO Target vs Actual",
		"rows": result,
		"summary": {
			"total_wos": len(result),
			"total_planned": round(sum(r["planned_qty"] for r in result), 0),
			"total_actual": round(sum(r["actual_output"] for r in result), 0),
			"total_pending": round(sum(r["pending_qty"] for r in result), 0),
			"total_pnl": round(sum(r["pnl"] for r in result), 2),
		},
	}


# ---------------------------------------------------------------------------
# 4. Monthly Sewing Summary
# ---------------------------------------------------------------------------


def _report_monthly_summary(from_date, to_date, supplier, work_station, lot, item, source, **_):
	ds = build_cadre_dataset(
		from_date=from_date,
		to_date=to_date,
		supplier=supplier,
		work_station=work_station,
		source=source,
	)
	rows = [
		r
		for r in ds["rows"]
		if (not item or r.get("item") == item) and (not lot or r.get("lot") == lot)
	]

	def group_rows(key_fn):
		buckets: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
		for r in rows:
			buckets[key_fn(r)].append(r)
		out = []
		for k, items in sorted(buckets.items()):
			agg = _agg_cadre_group(items)
			entry = {"group_keys": k, **agg}
			entry["wages"] = round(sum(flt(x["wages"]) for x in items), 2)
			entry["overhead"] = round(sum(flt(x["overhead"]) for x in items), 2)
			entry["total_cost"] = round(entry["wages"] + entry["overhead"], 2)
			entry["budget_value"] = round(sum(flt(x["budget_value"]) for x in items), 2)
			entry["days"] = len({x["date"] for x in items})
			out.append(entry)
		return out

	overall = [
		{"month": r["group_keys"][0], **{k: v for k, v in r.items() if k != "group_keys"}}
		for r in group_rows(lambda x: (str(x["date"])[:7],))
	]
	by_line = [
		{
			"month": r["group_keys"][0],
			"work_station": r["group_keys"][1],
			"supplier": r["group_keys"][2],
			**{k: v for k, v in r.items() if k != "group_keys"},
		}
		for r in group_rows(lambda x: (str(x["date"])[:7], x["work_station"], x.get("supplier") or ""))
	]
	by_style = [
		{
			"month": r["group_keys"][0],
			"item": r["group_keys"][1],
			**{k: v for k, v in r.items() if k != "group_keys"},
		}
		for r in group_rows(lambda x: (str(x["date"])[:7], x.get("item") or ""))
	]
	summary = _summarize_cadre_rows(rows, base_summary=ds["summary"]) if (lot or item) else ds["summary"]
	return {
		"report_key": "monthly_summary",
		"title": "Monthly Sewing Summary",
		"summary": summary,
		"overall": overall,
		"by_line": by_line,
		"by_style": by_style,
	}


# ---------------------------------------------------------------------------
# 5. Article & Month Cost Analysis
# ---------------------------------------------------------------------------


def _report_article_cost_analysis(from_date, to_date, supplier, work_station, lot, item, source, **_):
	ds = build_cadre_dataset(
		from_date=from_date,
		to_date=to_date,
		supplier=supplier,
		work_station=work_station,
		source=source,
	)
	rows = [
		r
		for r in ds["rows"]
		if (not item or r.get("item") == item)
		and (not lot or r.get("lot") == lot)
		and r.get("item") != "(No Output Logged)"
	]
	buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
	for r in rows:
		buckets[(r.get("item") or "Unknown", str(r["date"])[:7])].append(r)

	result = []
	for (art, month), items in sorted(buckets.items()):
		out = sum(flt(x["output"]) for x in items)
		md = sum(flt(x["total_mandays"]) for x in items)
		wages = sum(flt(x["wages"]) for x in items)
		oh = sum(flt(x["overhead"]) for x in items)
		tot_cost = wages + oh
		bval = sum(flt(x["budget_value"]) for x in items)
		earned = sum(flt(x["earned_mins"]) for x in items)
		avail = sum(flt(x["avail_mins"]) for x in items)
		cost_wo = round(wages / out, 2) if out > 0 else 0.0
		cost_w = round(tot_cost / out, 2) if out > 0 else 0.0
		bud_pc = round(bval / out, 2) if out > 0 else 0.0
		result.append(
			{
				"item": art,
				"month": month,
				"output": round(out, 0),
				"mandays": round(md, 2),
				"gross_eff": round((earned / avail) * 100.0, 1) if avail > 0 else 0.0,
				"wages": round(wages, 2),
				"overhead": round(oh, 2),
				"total_cost": round(tot_cost, 2),
				"cost_per_pc_wo_oh": cost_wo,
				"cost_per_pc_with_oh": cost_w,
				"budget_per_pc": bud_pc,
				"variance_per_pc": round(bud_pc - cost_w, 2),
				"budget_value": round(bval, 2),
				"pnl": round(bval - tot_cost, 2),
			}
		)

	summary = _summarize_cadre_rows(rows, base_summary=ds["summary"])
	return {
		"report_key": "article_cost_analysis",
		"title": "Article & Month Cost Analysis",
		"summary": summary,
		"rows": result,
	}


# ---------------------------------------------------------------------------
# 6. NPT & Root-Cause Analytics
# ---------------------------------------------------------------------------


def _report_npt_analytics(from_date, to_date, supplier, work_station, lot, item, source="auto", **_):
	filters: dict[str, Any] = {"npt_date": ["between", [from_date, to_date]]}
	if supplier:
		filters["supplier"] = supplier
	if work_station:
		filters["work_station"] = work_station
	if lot:
		filters["lot"] = lot
	if item:
		filters["item"] = item

	logs = frappe.get_all(
		"SD YRP Sewing NPT Log",
		filters=filters,
		fields=[
			"name",
			"npt_date",
			"supplier",
			"work_station",
			"item",
			"issue",
			"responsible_department",
			"machine_no",
			"machine_type",
			"operation_name",
			"operators_affected",
			"duration_minutes",
			"lost_minutes",
			"response_minutes",
			"repair_minutes",
			"lost_pieces",
			"lost_value",
		],
		order_by="npt_date desc",
	)
	ds = build_cadre_dataset(
		from_date=from_date,
		to_date=to_date,
		supplier=supplier,
		work_station=work_station,
		source=source,
	)
	scoped_rows = [
		r
		for r in ds["rows"]
		if (not lot or r.get("lot") == lot) and (not item or r.get("item") == item)
	]
	total_avail = sum(flt(r["avail_mins"]) for r in scoped_rows)
	target_npt_pct = flt(ds["cost_settings"].get("target_npt_percent")) or 1.0

	total_lost_mins = sum(flt(l["lost_minutes"]) for l in logs)
	total_lost_pcs = sum(flt(l["lost_pieces"]) for l in logs)
	total_lost_val = sum(flt(l["lost_value"]) for l in logs)
	npt_pct = round((total_lost_mins / total_avail) * 100.0, 2) if total_avail > 0 else 0.0

	def aggregate(key_field: str) -> list[dict[str, Any]]:
		buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
		for l in logs:
			k = str(l.get(key_field) or "Unspecified").strip()
			buckets[k].append(l)
		res = []
		for k, arr in buckets.items():
			lm = sum(flt(x["lost_minutes"]) for x in arr)
			lp = sum(flt(x["lost_pieces"]) for x in arr)
			lv = sum(flt(x["lost_value"]) for x in arr)
			resp = [flt(x["response_minutes"]) for x in arr if flt(x["response_minutes"]) > 0]
			rep = [flt(x["repair_minutes"]) for x in arr if flt(x["repair_minutes"]) > 0]
			res.append(
				{
					"label": k,
					"incidents": len(arr),
					"lost_minutes": round(lm, 1),
					"share_pct": round((lm / total_lost_mins) * 100.0, 1) if total_lost_mins > 0 else 0.0,
					"lost_pieces": round(lp, 1),
					"lost_value": round(lv, 2),
					"avg_response_mins": round(sum(resp) / len(resp), 1) if resp else 0.0,
					"avg_repair_mins": round(sum(rep) / len(rep), 1) if rep else 0.0,
				}
			)
		res.sort(key=lambda x: -x["lost_minutes"])
		return res

	# Repeat-failing machines
	machine_logs = [l for l in logs if (l.get("machine_no") or "").strip()]
	m_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
	for l in machine_logs:
		m_buckets[l["machine_no"].strip()].append(l)
	repeat_machines = []
	for mno, arr in m_buckets.items():
		lm = sum(flt(x["lost_minutes"]) for x in arr)
		resp = [flt(x["response_minutes"]) for x in arr if flt(x["response_minutes"]) > 0]
		rep = [flt(x["repair_minutes"]) for x in arr if flt(x["repair_minutes"]) > 0]
		repeat_machines.append(
			{
				"machine_no": mno,
				"machine_type": arr[0].get("machine_type") or "",
				"work_station": ", ".join(sorted({x["work_station"] for x in arr if x.get("work_station")})),
				"breakdowns": len(arr),
				"lost_minutes": round(lm, 1),
				"avg_response_mins": round(sum(resp) / len(resp), 1) if resp else 0.0,
				"avg_repair_mins": round(sum(rep) / len(rep), 1) if rep else 0.0,
				"lost_value": round(sum(flt(x["lost_value"]) for x in arr), 2),
			}
		)
	repeat_machines.sort(key=lambda x: (-x["breakdowns"], -x["lost_minutes"]))

	# Day-wise trend
	by_day = aggregate("npt_date")
	by_day.sort(key=lambda x: x["label"])

	# Mechanic SLA summary
	mech_logs = [l for l in logs if (l.get("responsible_department") or "").upper() == "MECHANIC"]
	mech_resp = [flt(l["response_minutes"]) for l in mech_logs if flt(l["response_minutes"]) > 0]
	mech_rep = [flt(l["repair_minutes"]) for l in mech_logs if flt(l["repair_minutes"]) > 0]

	return {
		"report_key": "npt_analytics",
		"title": "NPT & Root-Cause Analytics",
		"summary": {
			"total_incidents": len(logs),
			"total_lost_minutes": round(total_lost_mins, 1),
			"total_lost_pieces": round(total_lost_pcs, 1),
			"total_lost_value": round(total_lost_val, 2),
			"npt_percent": npt_pct,
			"target_npt_percent": target_npt_pct,
			"within_target": npt_pct <= target_npt_pct,
			"mechanic_avg_response": round(sum(mech_resp) / len(mech_resp), 1) if mech_resp else 0.0,
			"mechanic_avg_repair": round(sum(mech_rep) / len(mech_rep), 1) if mech_rep else 0.0,
		},
		"by_issue": aggregate("issue"),
		"by_department": aggregate("responsible_department"),
		"by_line": aggregate("work_station"),
		"by_day": by_day,
		"repeat_machines": repeat_machines,
	}


# ---------------------------------------------------------------------------
# 7. Sewing Hourly Production Report
# ---------------------------------------------------------------------------


def _report_hourly_production(from_date, to_date, supplier, work_station, lot, item, **_):
	filters: dict[str, Any] = {"entry_date": ["between", [from_date, to_date]]}
	if supplier:
		filters["supplier"] = supplier
	if work_station:
		filters["work_station"] = work_station
	if lot:
		filters["lot"] = lot
	if item:
		filters["item"] = item

	docs = frappe.get_all(
		"SD YRP Hourly Operator Entry",
		filters=filters,
		fields=[
			"name",
			"entry_date",
			"supplier",
			"work_station",
			"work_order",
			"lot",
			"item",
			"supervisor",
			"max_hours",
			"total_line_output",
			"total_earned_minutes",
			"total_available_minutes",
			"line_efficiency_percent",
		],
		order_by="entry_date desc, work_station asc",
	)
	max_h = 8
	rows = []
	if docs:
		names = [d["name"] for d in docs]
		last_op_rows = frappe.get_all(
			"SD YRP Hourly Operator Entry Item",
			filters={"parent": ["in", names], "is_last_operation": 1},
			fields=["parent", "hourly_json"],
		)
		hourly_by_parent: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
		for lr in last_op_rows:
			try:
				hmap = json.loads(lr.get("hourly_json") or "{}")
			except ValueError:
				hmap = {}
			for k, v in hmap.items():
				slot = str(k).replace("H", "").replace("h", "")
				try:
					slot_i = int(slot)
					if slot_i > max_h:
						max_h = slot_i
					hourly_by_parent[lr["parent"]][str(slot_i)] += flt(v)
				except ValueError:
					pass

		# Checking output allocated once across matching hourly entries (never double-counted)
		chk_parent_filters: dict[str, Any] = {"entry_date": ["between", [from_date, to_date]]}
		if supplier:
			chk_parent_filters["supplier"] = supplier
		chk_docs = frappe.get_all(
			"SD YRP Checker Performance Entry",
			filters=chk_parent_filters,
			fields=["name", "entry_date", "supplier", "work_station"],
		)
		chk_items_by_date_ws: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
		if chk_docs:
			cp = {c["name"]: c for c in chk_docs}
			for ci in frappe.get_all(
				"SD YRP Checker Performance Item",
				filters={"parent": ["in", list(cp.keys())]},
				fields=["parent", "work_station", "lot", "item", "total_checked_qty"],
			):
				if lot and ci.get("lot") != lot:
					continue
				if item and ci.get("item") != item:
					continue
				p = cp[ci["parent"]]
				ws = ci.get("work_station") or p.get("work_station") or ""
				if work_station and ws != work_station:
					continue
				chk_items_by_date_ws[(str(p["entry_date"]), ws)].append(ci)

		for d in docs:
			d_max = int(d.get("max_hours") or 8)
			if d_max > max_h:
				max_h = d_max
			h_slots = dict(hourly_by_parent.get(d["name"], {}))
			rows.append(
				{
					"name": d["name"],
					"date": str(d["entry_date"]),
					"supplier": d["supplier"],
					"work_station": d["work_station"],
					"supervisor": d.get("supervisor") or "",
					"lot": d.get("lot") or "",
					"item": d.get("item") or "",
					"hourly": h_slots,
					"line_output": round(flt(d["total_line_output"]), 0),
					"checking_output": 0.0,
					"avail_mins": round(flt(d["total_available_minutes"]), 1),
					"earned_mins": round(flt(d["total_earned_minutes"]), 1),
					"eff_percent": round(flt(d["line_efficiency_percent"]), 1),
				}
			)

		rows_by_date_ws: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
		for r in rows:
			rows_by_date_ws[(r["date"], r["work_station"])].append(r)

		for key, grp in rows_by_date_ws.items():
			for ci in chk_items_by_date_ws.get(key, []):
				qty = flt(ci.get("total_checked_qty"))
				if qty <= 0:
					continue
				c_lot = (ci.get("lot") or "").strip()
				c_item = (ci.get("item") or "").strip()
				targets = [r for r in grp if c_lot and r["lot"] == c_lot]
				if not targets and c_item:
					targets = [r for r in grp if r["item"] == c_item]
				if not targets:
					targets = grp
				tot_out = sum(max(flt(r["line_output"]), 0.0) for r in targets)
				for r in targets:
					share = (max(flt(r["line_output"]), 0.0) / tot_out) if tot_out > 0 else (1.0 / len(targets))
					r["checking_output"] += qty * share

		for r in rows:
			r["checking_output"] = round(flt(r["checking_output"]))

	return {
		"report_key": "hourly_production",
		"title": "Sewing Hourly Production Report",
		"max_hours": max_h,
		"rows": rows,
		"summary": {
			"total_line_output": round(sum(r["line_output"] for r in rows), 0),
			"total_checking_output": sum(r["checking_output"] for r in rows),
			"total_avail_mins": round(sum(r["avail_mins"] for r in rows), 1),
			"total_earned_mins": round(sum(r["earned_mins"] for r in rows), 1),
			"avg_eff_percent": round(
				(sum(r["earned_mins"] for r in rows) / sum(r["avail_mins"] for r in rows)) * 100.0, 1
			)
			if sum(r["avail_mins"] for r in rows) > 0
			else 0.0,
		},
	}


# ---------------------------------------------------------------------------
# 8. Operator & Operation Performance (Employee-wise + Operation-wise)
# ---------------------------------------------------------------------------


def _report_operator_performance(from_date, to_date, supplier, work_station, lot, item, employee, operation, **_):
	filters: dict[str, Any] = {"entry_date": ["between", [from_date, to_date]]}
	if supplier:
		filters["supplier"] = supplier
	if work_station:
		filters["work_station"] = work_station
	if lot:
		filters["lot"] = lot
	if item:
		filters["item"] = item

	parents = frappe.get_all(
		"SD YRP Hourly Operator Entry",
		filters=filters,
		fields=["name", "entry_date", "supplier", "work_station", "item", "lot"],
	)
	if not parents:
		return {
			"report_key": "operator_performance",
			"title": "Operator & Operation Performance",
			"by_employee": [],
			"by_operation": [],
			"detail_rows": [],
			"summary": {"operators": 0, "operations": 0, "avg_eff": 0.0, "total_pcs": 0},
		}

	pmap = {p["name"]: p for p in parents}
	raw_items = frappe.get_all(
		"SD YRP Hourly Operator Entry Item",
		filters={"parent": ["in", list(pmap.keys())]},
		fields=[
			"parent",
			"employee",
			"employee_name",
			"manpower_agent",
			"operation_name",
			"machine_type",
			"sam",
			"hourly_target",
			"operator_capacity",
			"hours_worked",
			"total_pcs",
			"target_diff",
			"available_minutes",
			"earned_minutes",
			"efficiency_percent",
			"capacity_efficiency_percent",
		],
	)

	detail_rows = []
	emp_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
	op_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)

	for r in raw_items:
		p = pmap[r["parent"]]
		if employee and employee.lower() not in f"{r['employee']} {r.get('employee_name', '')}".lower():
			continue
		if operation and operation.lower() not in (r.get("operation_name") or "").lower():
			continue
		enriched = {
			"date": str(p["entry_date"]),
			"supplier": p["supplier"],
			"work_station": p["work_station"],
			"item": p.get("item") or "",
			"lot": p.get("lot") or "",
			**r,
		}
		detail_rows.append(enriched)
		emp_buckets[r["employee"]].append(enriched)
		op_buckets[r["operation_name"]].append(enriched)

	by_employee = []
	for emp_id, arr in emp_buckets.items():
		hrs = sum(flt(x["hours_worked"]) for x in arr)
		pcs = sum(flt(x["total_pcs"]) for x in arr)
		avail = sum(flt(x["available_minutes"]) for x in arr)
		earned = sum(flt(x["earned_minutes"]) for x in arr)
		cap_target = sum(flt(x["operator_capacity"]) * flt(x["hours_worked"]) for x in arr)
		by_employee.append(
			{
				"employee": emp_id,
				"employee_name": arr[0].get("employee_name") or emp_id,
				"manpower_agent": arr[0].get("manpower_agent") or "Direct",
				"lines": ", ".join(sorted({x["work_station"] for x in arr})),
				"operations": ", ".join(sorted({x["operation_name"] for x in arr})),
				"days": len({x["date"] for x in arr}),
				"hours_worked": round(hrs, 1),
				"total_pcs": round(pcs, 0),
				"avail_mins": round(avail, 1),
				"earned_mins": round(earned, 1),
				"efficiency_percent": round((earned / avail) * 100.0, 1) if avail > 0 else 0.0,
				"capacity_eff_percent": round((pcs / cap_target) * 100.0, 1) if cap_target > 0 else 0.0,
			}
		)
	by_employee.sort(key=lambda x: -x["efficiency_percent"])

	by_operation = []
	for op_name, arr in op_buckets.items():
		hrs = sum(flt(x["hours_worked"]) for x in arr)
		pcs = sum(flt(x["total_pcs"]) for x in arr)
		avail = sum(flt(x["available_minutes"]) for x in arr)
		earned = sum(flt(x["earned_minutes"]) for x in arr)
		avg_sam = round(sum(flt(x["sam"]) for x in arr) / len(arr), 4)
		by_operation.append(
			{
				"operation_name": op_name,
				"machine_type": arr[0].get("machine_type") or "",
				"sam": avg_sam,
				"operators_count": len({x["employee"] for x in arr}),
				"hours_worked": round(hrs, 1),
				"total_pcs": round(pcs, 0),
				"pcs_per_hour": round(pcs / hrs, 1) if hrs > 0 else 0.0,
				"efficiency_percent": round((earned / avail) * 100.0, 1) if avail > 0 else 0.0,
			}
		)
	# Sort lowest efficiency first to spotlight bottlenecks!
	by_operation.sort(key=lambda x: x["efficiency_percent"])

	tot_avail = sum(flt(x["available_minutes"]) for x in detail_rows)
	tot_earned = sum(flt(x["earned_minutes"]) for x in detail_rows)

	return {
		"report_key": "operator_performance",
		"title": "Operator & Operation Performance",
		"summary": {
			"operators": len(by_employee),
			"operations": len(by_operation),
			"total_hours": round(sum(x["hours_worked"] for x in by_employee), 1),
			"total_pcs": round(sum(x["total_pcs"] for x in by_employee), 0),
			"avg_eff": round((tot_earned / tot_avail) * 100.0, 1) if tot_avail > 0 else 0.0,
		},
		"by_employee": by_employee,
		"by_operation": by_operation,
		"detail_rows": detail_rows[:300],
	}


# ---------------------------------------------------------------------------
# 9. Checker Performance & AQL Audit Report
# ---------------------------------------------------------------------------


def _report_checker_performance(from_date, to_date, supplier, work_station, lot, item, employee, **_):
	filters: dict[str, Any] = {"entry_date": ["between", [from_date, to_date]]}
	if supplier:
		filters["supplier"] = supplier
	parents = frappe.get_all(
		"SD YRP Checker Performance Entry",
		filters=filters,
		fields=["name", "entry_date", "supplier", "work_station"],
	)
	if not parents:
		return {
			"report_key": "checker_performance",
			"title": "Checker Performance & AQL Audit",
			"by_checker": [],
			"detail_rows": [],
			"summary": {"checkers": 0, "total_checked": 0, "avg_eff": 0.0, "avg_aql_quality": 0.0},
		}

	pmap = {p["name"]: p for p in parents}
	items = frappe.get_all(
		"SD YRP Checker Performance Item",
		filters={"parent": ["in", list(pmap.keys())]},
		fields=[
			"parent",
			"checker",
			"checker_name",
			"manpower_agent",
			"work_station",
			"item",
			"lot",
			"style_type",
			"working_hours",
			"target_per_hour",
			"pass_qty",
			"rework_qty",
			"recheck_qty",
			"total_checked_qty",
			"ot_pass_qty",
			"ot_rework_qty",
			"aql_total_qty",
			"aql_pass_qty",
			"aql_fail_qty",
			"efficiency_percent",
			"quality_performance_percent",
		],
	)

	detail_rows = []
	buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
	for r in items:
		p = pmap[r["parent"]]
		ws = r.get("work_station") or p.get("work_station") or ""
		if work_station and ws != work_station:
			continue
		if lot and r.get("lot") != lot:
			continue
		if item and r.get("item") != item:
			continue
		if employee and employee.lower() not in f"{r['checker']} {r.get('checker_name', '')}".lower():
			continue
		row = {"date": str(p["entry_date"]), "supplier": p["supplier"], **r, "work_station": ws}
		detail_rows.append(row)
		buckets[r["checker"]].append(row)

	by_checker = []
	for cid, arr in buckets.items():
		hrs = sum(flt(x["working_hours"]) for x in arr)
		target = sum(flt(x["working_hours"]) * flt(x["target_per_hour"] or 100.0) for x in arr)
		pass_q = sum(int(x["pass_qty"] or 0) for x in arr)
		rew_q = sum(int(x["rework_qty"] or 0) for x in arr)
		rech_q = sum(int(x["recheck_qty"] or 0) for x in arr)
		tot_chk = sum(int(x["total_checked_qty"] or 0) for x in arr)
		aql_tot = sum(int(x["aql_total_qty"] or 0) for x in arr)
		aql_pass = sum(int(x["aql_pass_qty"] or 0) for x in arr)
		aql_fail = sum(int(x["aql_fail_qty"] or 0) for x in arr)
		by_checker.append(
			{
				"checker": cid,
				"checker_name": arr[0].get("checker_name") or cid,
				"manpower_agent": arr[0].get("manpower_agent") or "Direct",
				"lines": ", ".join(sorted({x["work_station"] for x in arr if x.get("work_station")})),
				"days": len({x["date"] for x in arr}),
				"working_hours": round(hrs, 1),
				"pass_qty": pass_q,
				"rework_qty": rew_q,
				"recheck_qty": rech_q,
				"total_checked_qty": tot_chk,
				"aql_total_qty": aql_tot,
				"aql_pass_qty": aql_pass,
				"aql_fail_qty": aql_fail,
				"efficiency_percent": round((tot_chk / target) * 100.0, 1) if target > 0 else 0.0,
				"quality_performance_percent": round((aql_pass / aql_tot) * 100.0, 1) if aql_tot > 0 else 0.0,
			}
		)
	by_checker.sort(key=lambda x: -x["quality_performance_percent"])

	tot_chk_all = sum(x["total_checked_qty"] for x in by_checker)
	tot_target_all = sum(flt(x["working_hours"]) * flt(x["target_per_hour"] or 100.0) for x in detail_rows)
	tot_aql_all = sum(x["aql_total_qty"] for x in by_checker)
	tot_aql_pass = sum(x["aql_pass_qty"] for x in by_checker)

	return {
		"report_key": "checker_performance",
		"title": "Checker Performance & AQL Audit",
		"summary": {
			"checkers": len(by_checker),
			"total_checked": tot_chk_all,
			"total_rework": sum(x["rework_qty"] for x in by_checker),
			"avg_eff": round((tot_chk_all / tot_target_all) * 100.0, 1) if tot_target_all > 0 else 0.0,
			"avg_aql_quality": round((tot_aql_pass / tot_aql_all) * 100.0, 1) if tot_aql_all > 0 else 0.0,
		},
		"by_checker": by_checker,
		"detail_rows": detail_rows[:300],
	}


# ---------------------------------------------------------------------------
# 10. Workstation / Unit Summary & HR-vs-IE Hidden Idle-Time Audit
# ---------------------------------------------------------------------------


def _report_workstation_unit_audit(from_date, to_date, supplier, work_station, lot, item, source, **_):
	ds = build_cadre_dataset(
		from_date=from_date,
		to_date=to_date,
		supplier=supplier,
		work_station=work_station,
		source=source,
	)
	rows = [
		r
		for r in ds["rows"]
		if (not item or r.get("item") == item) and (not lot or r.get("lot") == lot)
	]

	def rollup(field: str):
		buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
		for r in rows:
			buckets[r.get(field) or "Unspecified"].append(r)
		res = []
		for k, arr in sorted(buckets.items()):
			agg = _agg_cadre_group(arr)
			res.append(
				{
					"label": k,
					"supplier": arr[0].get("supplier") or "",
					"supervisor": arr[0].get("supervisor") or "",
					"days": len({x["date"] for x in arr}),
					**agg,
					"wages": round(sum(flt(x["wages"]) for x in arr), 2),
					"overhead": round(sum(flt(x["overhead"]) for x in arr), 2),
					"total_cost": round(sum(flt(x["total_cost"]) for x in arr), 2),
					"npt_mins": round(sum(flt(x["npt_mins"]) for x in arr), 1),
				}
			)
		return res

	# HR-vs-IE Hidden Idle-Time Audit per Employee across the date range
	# Reuses HR data already fetched by build_cadre_dataset (zero duplicate HR HTTP calls!)
	idle_audit = []
	try:
		hr_emps = {e["name"]: e for e in (ds.get("_hr_employees") or [])}
		hr_att = ds.get("_hr_attendance") or []
		ws_map = ds.get("_ws_map") or {}

		# 1. Identify which employees belong to the filtered scope
		scoped_filters: dict[str, Any] = {"entry_date": ["between", [from_date, to_date]]}
		if supplier:
			scoped_filters["supplier"] = supplier
		if work_station:
			scoped_filters["work_station"] = work_station
		if lot:
			scoped_filters["lot"] = lot
		if item:
			scoped_filters["item"] = item
		scoped_ie_docs = frappe.get_all(
			"SD YRP Hourly Operator Entry",
			filters=scoped_filters,
			fields=["name", "entry_date", "work_station"],
		)
		scoped_emps: set[str] = set()
		if scoped_ie_docs:
			snames = [d["name"] for d in scoped_ie_docs]
			for r in frappe.get_all(
				"SD YRP Hourly Operator Entry Item",
				filters={"parent": ["in", snames]},
				pluck="employee",
			):
				if r:
					scoped_emps.add(r)
			for h in frappe.get_all(
				"SD YRP Hourly Helper Item",
				filters={"parent": ["in", snames]},
				pluck="employee",
			):
				if h:
					scoped_emps.add(h)

		# 2. Sum full-day IE tracked minutes across ALL lines/lots for scoped employees so
		# filtering to one line/lot does not manufacture false idle-time gaps!
		all_ie_docs = (
			frappe.get_all(
				"SD YRP Hourly Operator Entry",
				filters={"entry_date": ["between", [from_date, to_date]]},
				fields=["name", "entry_date", "work_station"],
			)
			if scoped_emps
			else []
		)
		ie_doc_meta = {d["name"]: d for d in all_ie_docs}
		ie_tracked_mins: dict[str, float] = defaultdict(float)
		ie_earned_mins: dict[str, float] = defaultdict(float)
		emp_ie_date_ws: dict[tuple[str, str], str] = {}
		emp_names: dict[str, str] = {}
		if all_ie_docs:
			doc_names = list(ie_doc_meta.keys())
			for r in frappe.get_all(
				"SD YRP Hourly Operator Entry Item",
				filters={"parent": ["in", doc_names], "employee": ["in", list(scoped_emps)]},
				fields=["parent", "employee", "employee_name", "available_minutes", "earned_minutes"],
			):
				dm = ie_doc_meta[r["parent"]]
				ie_tracked_mins[r["employee"]] += flt(r["available_minutes"])
				ie_earned_mins[r["employee"]] += flt(r["earned_minutes"])
				emp_ie_date_ws[(r["employee"], str(dm["entry_date"]))] = dm.get("work_station") or ""
				emp_names[r["employee"]] = r.get("employee_name") or r["employee"]
			for h in frappe.get_all(
				"SD YRP Hourly Helper Item",
				filters={"parent": ["in", doc_names], "employee": ["in", list(scoped_emps)]},
				fields=["parent", "employee", "employee_name", "hours_worked"],
			):
				dm = ie_doc_meta[h["parent"]]
				ie_tracked_mins[h["employee"]] += flt(h["hours_worked"]) * 60.0
				emp_ie_date_ws[(h["employee"], str(dm["entry_date"]))] = dm.get("work_station") or ""
				emp_names[h["employee"]] = h.get("employee_name") or h["employee"]

		# Compare HR Paid Mins strictly on overlapping IE-tracked dates using each workstation's shift hours
		hr_paid_mins: dict[str, float] = defaultdict(float)
		for a in hr_att:
			emp_id = a["employee"]
			d_str = str(a.get("attendance_date"))
			if (emp_id, d_str) in emp_ie_date_ws:
				if (a.get("status") or "") in ("Present", "Half Day"):
					ws_name = emp_ie_date_ws[(emp_id, d_str)]
					std_hrs = flt((ws_map.get(ws_name) or {}).get("standard_shift_hours")) or 8.0
					hr_paid_mins[emp_id] += flt(a.get("sd_no_of_shifts")) * (std_hrs * 60.0)

		for emp_id, tracked in sorted(ie_tracked_mins.items()):
			paid = hr_paid_mins.get(emp_id, 0.0)
			if paid <= 0 and tracked <= 0:
				continue
			gap = paid - tracked
			em = hr_emps.get(emp_id, {})
			idle_audit.append(
				{
					"employee": emp_id,
					"employee_name": emp_names.get(emp_id) or em.get("employee_name") or emp_id,
					"designation": em.get("designation") or "OPERATOR",
					"hr_paid_mins": round(paid, 1),
					"ie_tracked_mins": round(tracked, 1),
					"untracked_gap_mins": round(gap, 1),
					"ie_earned_mins": round(ie_earned_mins.get(emp_id, 0.0), 1),
					"ie_eff_pct": round((ie_earned_mins.get(emp_id, 0.0) / tracked) * 100.0, 1) if tracked > 0 else 0.0,
					"hr_eff_pct": round((ie_earned_mins.get(emp_id, 0.0) / paid) * 100.0, 1) if paid > 0 else 0.0,
				}
			)
		idle_audit.sort(key=lambda x: -x["untracked_gap_mins"])
	except Exception:
		frappe.log_error(
			title="IE Workstation Audit Idle Calculation Failed",
			message=frappe.get_traceback(),
		)

	summary = _summarize_cadre_rows(rows, base_summary=ds["summary"]) if (lot or item) else ds["summary"]
	return {
		"report_key": "workstation_unit_audit",
		"title": "Workstation / Unit Summary & HR-vs-IE Audit",
		"summary": summary,
		"by_unit": rollup("supplier"),
		"by_workstation": rollup("work_station"),
		"idle_audit": idle_audit,
	}

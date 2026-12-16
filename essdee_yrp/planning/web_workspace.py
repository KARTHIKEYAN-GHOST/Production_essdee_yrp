import frappe
from frappe import _

from essdee_yrp.cutting import reports as cutting_reports
from essdee_yrp.cutting import web_capabilities as cutting_capabilities
from essdee_yrp.fabric_store import web_workspace as fabric_store_workspace
from essdee_yrp.finishing import web_workspace as finishing_workspace
from essdee_yrp.merch.ipd.fields import DOCTYPE as IPD_DOCTYPE
from essdee_yrp.planning.dashboard_workspace import has_dashboard_access
from essdee_yrp.planning.reports import (
	colour_wise_diff,
	inhouse_quantity,
	inward_quantity,
	month_wise_detail,
	process_pending,
	size_wise_stock,
	supplier_pending,
	work_in_progress,
)
from essdee_yrp.planning.reports.desk_adapters import can_run_desk_report
from essdee_yrp.sales import web_workspace as sales_workspace
from essdee_yrp.sewing import web_workspace as sewing_workspace
from essdee_yrp.web_common import permission_flags, report_access_scope


def _with_label(label, flags):
	return {"label": _(label), **(flags or {})}


def _reports_section(sewing_sections, finishing_sections):
	production = {
		key: {"label": _(label), "can_read": True}
		for key, label, report in (
			("work_order", "Work Order", "SD YRP Work Order Report"),
			("dispatch_percentage", "Dispatch Percentage", "SD YRP Dispatch Percentage Report"),
			("work_order_pending", "Work Order Pending", "SD YRP Work Order Pending Report"),
		)
		if can_run_desk_report(report)
	}
	if finishing_sections.get("reports", {}).get("reports", {}).get("finishing_plan_report", {}).get("can_read"):
		production["finishing_plan"] = {"label": _("Finishing Plan Report"), "can_read": True}
	for key, label, report in (
		("inward_quantity", "Inward Quantity", inward_quantity),
		("inhouse_quantity", "In-house Quantity", inhouse_quantity),
		("month_wise_detail", "Month-wise Detail", month_wise_detail),
		("process_pending", "Process Pending", process_pending),
		("size_wise_stock", "Size-wise Stock", size_wise_stock),
		("colour_wise_diff", "Colour-wise Diff", colour_wise_diff),
		("work_in_progress", "Work In Progress", work_in_progress),
		("supplier_pending", "Supplier Pending Report", supplier_pending),
	):
		if report.can_view():
			production[key] = {"label": _(label), "can_read": True}
	if cutting_reports.get_report_permissions()["multi-ccr"]:
		production["multi_ccr"] = {"label": _("Multi CCR"), "can_read": True}
	if frappe.has_permission("YRP Production Order", "report"):
		production["ppo_report"] = {"label": _("PPO Report"), "can_read": True, "can_export": True}
	groups = {
		"cutting": any(
			value for key, value in cutting_reports.get_report_permissions().items()
			if key != "cutting-plans"
		),
		"sewing": bool(sewing_sections.get("reports")),
		"finishing": bool(finishing_sections.get("reports")),
		"production": bool(production),
	}
	return {"label": _("Reports"), "can_read": any(groups.values()), "groups": groups, "production": production}


def _bulk_close_section():
	return {
		"label": _("Bulk Close"),
		"can_read": bool(frappe.has_permission("YRP Work Order", "read")),
		"can_write": bool(frappe.has_permission("YRP Work Order", "write")),
	}


@frappe.whitelist()
@report_access_scope()
def get_capabilities() -> dict:
	sewing_sections = sewing_workspace.get_capabilities()["sections"]
	finishing_sections = finishing_workspace.get_capabilities()["sections"]
	sales_sections = sales_workspace.get_capabilities()["sections"]
	fabric_store_sections = fabric_store_workspace.get_capabilities()["sections"]
	sections = {
		"dashboard": {"label": _("Dashboard"), "can_read": has_dashboard_access()},
		"cutting_plans": _with_label(
			"Cutting Plan", cutting_capabilities.get_capabilities().get("cutting-plans")
		),
		"sewing_plans": _with_label("Sewing Plan", sewing_sections.get("plans")),
		"finishing_plans": _with_label("Finishing Plan", finishing_sections.get("plans")),
		"lots": _with_label("Lot", permission_flags("SD YRP Lot", ("read", "write"))),
		"time_and_action_update": _with_label(
			"Time and Action Update",
			permission_flags("SD YRP Time and Action", ("read", "write", "create")),
		),
		"time_and_action_sheet": _with_label(
			"Time and Action", permission_flags("SD YRP Time and Action", ("read",))
		),
		"action_masters": _with_label(
			"Action Master",
			permission_flags("SD YRP Action Master", ("read", "write", "create", "submit", "cancel", "amend")),
		),
		"action_master_templates": _with_label(
			"Action Master Template",
			permission_flags("SD YRP Action Master Template", ("read", "write", "create")),
		),
		"item_production_details": _with_label(
			"Item Production Detail", permission_flags(IPD_DOCTYPE, ("read", "create"))
		),
		"process_costs": _with_label("Process Cost", permission_flags("YRP Process Cost", ("read", "create"))),
		"production_orders": sales_sections.get("production_orders") or {},
		"work_orders": fabric_store_sections.get("work_orders") or {},
		"delivery_challans": fabric_store_sections.get("delivery_challans") or {},
		"goods_received_notes": fabric_store_sections.get("goods_received_notes") or {},
		"dispatches": finishing_sections.get("dispatches") or {},
		"rework_details": finishing_sections.get("rework_details") or {},
		"purchase_orders": fabric_store_sections.get("purchase_orders") or {},
		"stock_transfers": {"can_read": True, **fabric_store_sections["stock_transfers"]}
		if "stock_transfers" in fabric_store_sections else {},
		"box_stickers": _with_label(
			"Box Sticker Print",
			permission_flags("SD YRP Box Sticker Print", ("read", "create", "write", "submit")),
		),
		"product_seasons": _with_label(
			"Product Season",
			permission_flags("SD YRP Product Season", ("read", "write", "create", "delete")),
		),
		"bulk_close": _bulk_close_section(),
		"reports": _reports_section(sewing_sections, finishing_sections),
	}
	return {"sections": {key: flags for key, flags in sections.items() if flags.get("can_read")}}

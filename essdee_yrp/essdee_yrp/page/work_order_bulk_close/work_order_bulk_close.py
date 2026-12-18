import hashlib
import json

import frappe
from frappe import _
from frappe.utils import cstr, escape_html, flt, getdate, strip_html_tags
from yrp.yrp.doctype.yrp_work_order.yrp_work_order import _get_wo_close_approver_role, _is_wo_close_manager

from essdee_yrp.api.work_order import fetch_summary_details
from essdee_yrp.secondary_uom.editor import group_items_for_ui
from essdee_yrp.work_order_close import _validate_close_reason, close_work_order

BULK_CLOSE_QUEUE = "long"
BULK_CLOSE_TIMEOUT = 4 * 60 * 60
BULK_CLOSE_DONE_EVENT = "work_order_bulk_close_done"


def _as_list(value):
	if not value:
		return []
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except TypeError, ValueError:
			value = [value]
	if not isinstance(value, (list, tuple, set)):
		value = [value]
	return list(dict.fromkeys(cstr(entry).strip() for entry in value if cstr(entry).strip()))


@frappe.whitelist()
def get_open_work_orders(
	supplier,
	lot=None,
	item=None,
	wo_from_date=None,
	wo_to_date=None,
):
	frappe.has_permission("YRP Work Order", "read", throw=True)
	supplier = cstr(supplier).strip()
	if not supplier:
		frappe.throw(_("Supplier is required."))
	if not frappe.db.exists("Supplier", supplier):
		frappe.throw(_("Supplier {0} does not exist.").format(frappe.bold(supplier)))

	filters = {"supplier": supplier, "docstatus": 1, "open_status": "Open"}
	if lots := _as_list(lot):
		filters["lot"] = ["in", lots]
	if items := _as_list(item):
		filters["item"] = ["in", items]

	from_date = getdate(wo_from_date) if wo_from_date else None
	to_date = getdate(wo_to_date) if wo_to_date else None
	if from_date and to_date and from_date > to_date:
		frappe.throw(_("WO From Date cannot be after WO To Date."))
	if from_date and to_date:
		filters["wo_date"] = ["between", [from_date, to_date]]
	elif from_date:
		filters["wo_date"] = [">=", from_date]
	elif to_date:
		filters["wo_date"] = ["<=", to_date]

	rows = frappe.get_list(
		"YRP Work Order",
		filters=filters,
		fields=[
			"name",
			"wo_date",
			"item",
			"lot",
			"process_name",
			"production_detail",
			"total_no_of_pieces_delivered as total_delivered",
			"total_no_of_pieces_received as total_received",
		],
		order_by="modified desc, name desc",
		limit_page_length=0,
	)
	for row in rows:
		row.total_delivered = flt(row.total_delivered)
		row.total_received = flt(row.total_received)
		row.difference = flt(row.total_delivered - row.total_received)
	return rows


def _bulk_close_job_id(action, user, names, *extra):
	payload = json.dumps(
		[action, cstr(user), sorted(names), [cstr(value) for value in extra]],
		separators=(",", ":"),
	)
	digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
	return f"wo_bulk_{action}:{digest}"


def _queued_message(action, count, already_queued=False):
	if action == "approve":
		if already_queued:
			return (
				_("Already approving close for 1 Work Order in the background.")
				if count == 1
				else _("Already approving close for {0} Work Orders in the background.").format(count)
			)
		return (
			_("Approving close for 1 Work Order in the background.")
			if count == 1
			else _("Approving close for {0} Work Orders in the background.").format(count)
		)
	if already_queued:
		return (
			_("Already closing 1 Work Order in the background.")
			if count == 1
			else _("Already closing {0} Work Orders in the background.").format(count)
		)
	return (
		_("Closing 1 Work Order in the background.")
		if count == 1
		else _("Closing {0} Work Orders in the background.").format(count)
	)


def _enqueue_bulk_close(target, action, names, *, user, extra_key=(), **job_kwargs):
	recipient = user or frappe.session.user
	job_id = _bulk_close_job_id(action, recipient, names, *extra_key)
	job = frappe.enqueue(
		target,
		queue=BULK_CLOSE_QUEUE,
		timeout=BULK_CLOSE_TIMEOUT,
		job_id=job_id,
		deduplicate=True,
		work_orders=names,
		user=recipient,
		bulk_job_id=job_id,
		**job_kwargs,
	)
	already_queued = job is None
	return {
		"queued": True,
		"already_queued": already_queued,
		"count": len(names),
		"job_id": job_id,
		"message": _queued_message(action, len(names), already_queued=already_queued),
	}


@frappe.whitelist()
def close_work_orders(
	work_orders,
	close_reason=None,
	close_other_reason=None,
	close_remarks=None,
):
	"""Enqueue a background job to close each selected Work Order directly; needs Work Order write permission."""
	names = _as_list(work_orders)
	if not names:
		frappe.throw(_("Select at least one Work Order to close."))
	frappe.has_permission("YRP Work Order", "write", throw=True)
	selected_reason, other_reason = _validate_close_reason(close_reason, close_other_reason)
	return _enqueue_bulk_close(
		run_bulk_close_work_orders,
		"close",
		names,
		user=frappe.session.user,
		extra_key=(selected_reason, other_reason, cstr(close_remarks)),
		close_reason=selected_reason,
		close_other_reason=other_reason,
		close_remarks=close_remarks,
	)


def run_bulk_close_work_orders(
	work_orders,
	close_reason=None,
	close_other_reason=None,
	close_remarks=None,
	*,
	user=None,
	notify=True,
	enqueue=False,
	commit_each=None,
	bulk_job_id=None,
):
	"""Plain helper (worker target & bench console entry point) to bulk close Work Orders independently.

	Closes each Work Order in its own savepoint (and commits per order outside tests) so one failure
	never rolls back the rest, then notifies `user` with the summary and skipped reasons.
	Set `enqueue=True` from bench console to dispatch onto the `long` background queue instead.
	"""
	names = _as_list(work_orders)
	if not names:
		frappe.throw(_("Select at least one Work Order to close."))
	selected_reason, other_reason = _validate_close_reason(close_reason, close_other_reason)
	recipient = user or frappe.session.user
	if enqueue:
		return _enqueue_bulk_close(
			run_bulk_close_work_orders,
			"close",
			names,
			user=recipient,
			extra_key=(selected_reason, other_reason, cstr(close_remarks)),
			close_reason=selected_reason,
			close_other_reason=other_reason,
			close_remarks=close_remarks,
		)

	should_commit = (not frappe.flags.in_test) if commit_each is None else bool(commit_each)
	previous_flags = (
		frappe.flags.get("work_order_bulk_close"),
		frappe.flags.get("suppress_work_order_close_alert"),
	)
	frappe.flags.work_order_bulk_close = frappe.flags.suppress_work_order_close_alert = True
	try:
		closed, failed = _for_each_work_order(
			names,
			"work_order_bulk_close",
			lambda name: _close_one(name, selected_reason, other_reason, close_remarks),
			commit_each=should_commit,
		)
	finally:
		frappe.flags.work_order_bulk_close, frappe.flags.suppress_work_order_close_alert = previous_flags

	results = [{"work_order": name, "open_status": status} for name, status in closed]
	summary = _("Closed {0} of {1}; {2} skipped.").format(len(closed), len(names), len(failed))
	if notify:
		_notify_bulk_close_result(
			action="close",
			recipient=recipient,
			total=len(names),
			closed_names=[name for name, _status in closed],
			failed=failed,
			summary=summary,
			bulk_job_id=bulk_job_id,
			commit=should_commit,
		)
	return {
		"results": results,
		"failed": failed,
		"total": len(names),
		"closed": len(closed),
		"skipped": len(failed),
		"summary": summary,
	}


def _close_one(name, close_reason, close_other_reason, close_remarks):
	doc = frappe.get_doc("YRP Work Order", name, for_update=True)
	doc.check_permission("write")
	if doc.docstatus != 1 or doc.open_status != "Open":
		frappe.throw(_("Work Order {0} is no longer open.").format(frappe.bold(name)))
	result = close_work_order(
		name,
		sd_close_reason=close_reason,
		close_other_reason=close_other_reason,
		close_remarks=close_remarks,
	)
	return result.get("status")


@frappe.whitelist()
def approve_close_requests(work_orders):
	"""Enqueue a background job to approve each selected Work Order's pending Close Request."""
	names = _as_list(work_orders)
	if not names:
		frappe.throw(_("Select at least one Work Order to approve."))
	if not _is_wo_close_manager(throw_if_missing=True):
		frappe.throw(
			_("Only users with role {0} can approve Work Order close requests.").format(
				frappe.bold(_get_wo_close_approver_role())
			),
			frappe.PermissionError,
		)
	return _enqueue_bulk_close(
		run_approve_close_requests,
		"approve",
		names,
		user=frappe.session.user,
	)


def run_approve_close_requests(
	work_orders,
	*,
	user=None,
	notify=True,
	enqueue=False,
	commit_each=None,
	bulk_job_id=None,
):
	"""Plain helper (worker target & bench console entry point) to approve pending Close Requests."""
	names = _as_list(work_orders)
	if not names:
		frappe.throw(_("Select at least one Work Order to approve."))
	recipient = user or frappe.session.user
	if enqueue:
		return _enqueue_bulk_close(
			run_approve_close_requests,
			"approve",
			names,
			user=recipient,
		)

	should_commit = (not frappe.flags.in_test) if commit_each is None else bool(commit_each)
	approved, failed = _for_each_work_order(
		names,
		"work_order_approve_close",
		_approve_one,
		commit_each=should_commit,
	)
	approved_names = [name for name, _status in approved]
	summary = _("Closed {0} of {1}; {2} skipped.").format(len(approved_names), len(names), len(failed))
	if notify:
		_notify_bulk_close_result(
			action="approve",
			recipient=recipient,
			total=len(names),
			closed_names=approved_names,
			failed=failed,
			summary=summary,
			bulk_job_id=bulk_job_id,
			commit=should_commit,
		)
	return {
		"approved": approved_names,
		"failed": failed,
		"total": len(names),
		"closed": len(approved_names),
		"skipped": len(failed),
		"summary": summary,
	}


def _approve_one(name):
	doc = frappe.get_doc("YRP Work Order", name, for_update=True)
	doc.check_permission("write")
	if doc.docstatus != 1 or doc.open_status != "Close Request":
		frappe.throw(_("Work Order {0} does not have a pending Close Request.").format(frappe.bold(name)))
	result = close_work_order(
		name,
		sd_close_reason=doc.get("sd_close_reason"),
		close_reason=doc.get("close_reason"),
		close_other_reason=doc.get("close_other_reason"),
		close_remarks=doc.get("close_remarks"),
	)
	return result.get("status")


def _for_each_work_order(names, savepoint_prefix, action, *, commit_each=False):
	"""Run `action` per Work Order in its own savepoint (and optional commit); a failure rolls back only that order."""
	done, failed = [], []
	for index, name in enumerate(names, start=1):
		savepoint = f"{savepoint_prefix}_{index}"
		frappe.db.savepoint(savepoint)
		try:
			status = action(name)
			if commit_each:
				frappe.db.commit()
		except Exception as error:
			try:
				frappe.db.rollback(save_point=savepoint)
			except Exception:
				if commit_each:
					frappe.db.rollback()
				else:
					raise
			frappe.clear_messages()
			message = strip_html_tags(cstr(error)).strip() or _("The Work Order could not be processed.")
			failed.append({"work_order": name, "error": message})
		else:
			done.append((name, status))
	return done, failed


def _format_bulk_close_message(summary, failed):
	parts = [f"<p>{escape_html(summary)}</p>"]
	if failed:
		items = "".join(
			f"<li><strong>{escape_html(row['work_order'])}</strong> — {escape_html(row['error'])}</li>"
			for row in failed
		)
		parts.append(f"<p><strong>{escape_html(_('Skipped Work Orders:'))}</strong></p><ul>{items}</ul>")
	return "".join(parts)


def _notify_bulk_close_result(
	*,
	action,
	recipient,
	total,
	closed_names,
	failed,
	summary,
	bulk_job_id=None,
	commit=False,
):
	if not recipient or recipient == "Guest":
		return
	title = _("Work Order Bulk Close") if action == "close" else _("Work Order Approve Close")
	indicator = "green" if not failed else ("orange" if closed_names else "red")
	message_html = _format_bulk_close_message(summary, failed)
	subject = f"{title}: {summary}"
	link = "/app/work-order-bulk-close" if action == "close" else "/app/yrp-work-order"

	if frappe.db.exists("User", recipient):
		try:
			notification = frappe.new_doc("Notification Log")
			notification.for_user = recipient
			notification.from_user = recipient
			notification.type = "Alert"
			notification.subject = subject
			notification.title = subject
			notification.email_content = message_html
			notification.description = message_html
			notification.link = link
			notification.insert(ignore_permissions=True)
			if commit:
				frappe.db.commit()
		except Exception:
			frappe.log_error(title=f"{title} Notification Error")

	frappe.publish_realtime(
		"msgprint",
		{
			"title": title,
			"message": message_html,
			"indicator": indicator,
			"wide": bool(failed),
		},
		user=recipient,
	)
	frappe.publish_realtime(
		BULK_CLOSE_DONE_EVENT,
		{
			"action": action,
			"job_id": bulk_job_id,
			"total": total,
			"closed": closed_names,
			"failed": failed,
			"summary": summary,
			"indicator": indicator,
		},
		user=recipient,
	)


@frappe.whitelist()
def get_work_order_close_details(work_order):
	doc = frappe.get_doc("YRP Work Order", work_order)
	doc.check_permission("read")
	if doc.docstatus != 1 or doc.open_status != "Open":
		frappe.throw(_("Work Order {0} is no longer open.").format(frappe.bold(work_order)))

	summary = (
		fetch_summary_details(doc.name, doc.production_detail)
		if doc.work_order_calculated_items
		else {
			"item_detail": [],
			"deliverables": [],
			"work_order_docstatus": doc.docstatus,
		}
	)
	recut_details = []
	for recut_name in frappe.get_all(
		"SD YRP WO Recut",
		filters={"work_order": doc.name, "docstatus": ["<", 2]},
		pluck="name",
		order_by="creation asc",
	):
		recut = frappe.get_doc("SD YRP WO Recut", recut_name)
		recut_details.append(
			{
				"name": recut.name,
				"items": group_items_for_ui(
					recut.get("wo_recut_details") or [], "YRP Work Order Deliverables"
				),
			}
		)

	debits = []
	if frappe.has_permission("YRP Debit", "read"):
		debits = frappe.get_list(
			"YRP Debit",
			filters={"work_order": doc.name, "docstatus": 1},
			fields=[
				"name",
				"debit_type",
				"debit_no",
				"debit_value",
				"inspection",
				"status",
				"on_close",
			],
			order_by="creation asc",
			limit_page_length=0,
		)
	return {"summary": summary, "recut_details": recut_details, "debits": debits}

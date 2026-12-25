from collections import defaultdict

import frappe
from frappe.model.db_query import DatabaseQuery
from frappe.utils import cint, flt

from essdee_yrp.planning.dashboard import ladder
from essdee_yrp.planning.dashboard.set_quantities import get_order_set_parts_counts, get_set_ipd_info
from essdee_yrp.planning.reports.production_quantities import child_rows

PPO = "YRP Production Order"
LOT = "SD YRP Lot"
TIME_AND_ACTION = "SD YRP Time and Action"
DELIVERY_CHALLAN = "YRP Delivery Challan"
GOODS_RECEIVED_NOTE = "YRP Goods Received Note"
OPEN_PPO_FILTERS = {"docstatus": 1, "status": "Open"}
LOT_FIELDS = [
	"name",
	"item",
	"production_order",
	"packing_combo",
	"total_order_quantity",
	"total_quantity",
	"production_detail",
	"season",
]


def get_iso_date(value):
	return str(value) if value else None


def get_iso_time(value):
	if value is None or value == "":
		return None
	text = str(value)
	return f"0{text}" if len(text) >= 7 and text[1] == ":" else text


def get_lots(production_orders):
	"""Open SD YRP Lot rows of these PPOs, readable by the user."""
	if not production_orders:
		return []
	return frappe.get_list(
		"SD YRP Lot",
		filters={"production_order": ["in", list(production_orders)], "status": "Open"},
		fields=LOT_FIELDS,
		order_by="production_order asc, name asc",
		limit_page_length=0,
	)


def get_lots_by_names(lot_names):
	"""SD YRP Lot rows of `lot_names` (any status), readable by the user."""
	names = list(dict.fromkeys(name for name in lot_names if name))
	if not names:
		return []
	name_set = set(names)
	rows = frappe.get_list(
		"SD YRP Lot",
		filters={"name": ["in", names]},
		fields=LOT_FIELDS,
		order_by="name asc",
		limit_page_length=0,
	)
	return [row for row in rows if row.get("name") in name_set]


def get_linked_lots(production_orders):
	"""{PPO: {lot: status}} of every SD YRP Lot linked by Lot.production_order or an ordered-detail lot row."""
	if not production_orders:
		return {}
	names = list(production_orders)
	lots = frappe.get_all(
		"SD YRP Lot",
		filters={"production_order": ["in", names]},
		fields=["name", "status", "production_order"],
		limit_page_length=0,
	)
	details = frappe.get_all(
		"YRP Production Ordered Detail",
		filters={"parenttype": PPO, "parent": ["in", names], "lot": ["is", "set"]},
		fields=["parent", "lot"],
		distinct=True,
		limit_page_length=0,
	)
	statuses = {lot["name"]: lot["status"] for lot in lots}
	missing = {row["lot"] for row in details} - set(statuses)
	if missing:
		extra = frappe.get_all(
			"SD YRP Lot",
			filters={"name": ["in", list(missing)]},
			fields=["name", "status", "production_order"],
			limit_page_length=0,
		)
		statuses.update({lot["name"]: lot["status"] for lot in extra})
	linked = defaultdict(dict)
	for lot in lots:
		linked[lot["production_order"]][lot["name"]] = lot["status"]
	for row in details:
		linked[row["parent"]][row["lot"]] = statuses.get(row["lot"])
	return dict(linked)


def get_purchase_orders(production_orders):
	"""{PPO: [{name, status}]} of readable, non-cancelled Purchase Orders raised against these PPOs."""
	if not production_orders:
		return {}
	rows = frappe.get_all(
		"SD YRP Purchase Order Production Order",
		filters={
			"parenttype": "Purchase Order",
			"parentfield": "production_orders",
			"production_order": ["in", list(production_orders)],
		},
		fields=["parent", "production_order"],
		order_by="parent asc",
		limit_page_length=0,
	)
	if not rows:
		return {}
	readable = {
		order["name"]: order["status"]
		for order in frappe.get_list(
			"Purchase Order",
			filters={"name": ["in", list({row["parent"] for row in rows})], "docstatus": ["!=", 2]},
			fields=["name", "status", "docstatus"],
			limit_page_length=0,
		)
	}
	result = defaultdict(list)
	for row in rows:
		if row["parent"] in readable:
			result[row["production_order"]].append({"name": row["parent"], "status": readable[row["parent"]]})
	return dict(result)


def get_purchase_order_details(po_names):
	"""{PO: {name, status, supplier, transaction_date, delivery_date, items}} for readable non-cancelled POs."""
	names = list(dict.fromkeys(name for name in po_names if name))
	if not names or not frappe.has_permission("Purchase Order", "read"):
		return {}
	headers = frappe.get_list(
		"Purchase Order",
		filters={"name": ["in", names], "docstatus": ["!=", 2]},
		fields=["name", "status", "supplier", "supplier_name", "transaction_date", "schedule_date"],
		limit_page_length=0,
	)
	name_set = set(names)
	headers = [row for row in headers if row.get("name") in name_set]
	if not headers:
		return {}
	readable_names = [row["name"] for row in headers]
	items_by_po = defaultdict(list)
	for item in frappe.get_all(
		"Purchase Order Item",
		filters={"parenttype": "Purchase Order", "parent": ["in", readable_names]},
		fields=[
			"parent",
			"item_code",
			"item_name",
			"qty",
			"received_qty",
			"cancelled_quantity",
			"uom",
			"schedule_date",
		],
		order_by="parent asc, idx asc",
		limit_page_length=0,
	):
		ordered = flt(item.get("qty")) - flt(item.get("cancelled_quantity"))
		items_by_po[item["parent"]].append(
			{
				"item_code": item.get("item_code") or "",
				"item_name": item.get("item_name") or item.get("item_code") or "",
				"qty": flt(ordered, 3),
				"received_qty": flt(item.get("received_qty"), 3),
				"uom": item.get("uom") or "",
				"delivery_date": get_iso_date(item.get("schedule_date")),
			}
		)
	result = {}
	for row in headers:
		po_items = items_by_po.get(row["name"], [])
		item_dates = [it["delivery_date"] for it in po_items if it.get("delivery_date")]
		delivery_date = get_iso_date(row.get("schedule_date")) or (min(item_dates) if item_dates else None)
		result[row["name"]] = {
			"name": row["name"],
			"status": row.get("status") or "",
			"supplier": (row.get("supplier_name") or row.get("supplier") or "").strip(),
			"transaction_date": get_iso_date(row.get("transaction_date")),
			"delivery_date": delivery_date,
			"items": po_items,
		}
	return result


def get_lots_with_work_orders(lot_names):
	if not lot_names:
		return set()
	return set(
		frappe.get_list(
			"YRP Work Order",
			filters={"lot": ["in", list(lot_names)], "docstatus": 1},
			pluck="lot",
			distinct=True,
			limit_page_length=0,
		)
	)


def _latest_lot_documents_by_process(doctype, lot_names, *, non_return_only=False):
	"""{lot: {process_name: (recency_rank, {name, posting_date, posting_time, process_name})}} for submitted non-rework readable docs.

	Picks the single most recent document per `(lot, process_name)` inside SQL using a window function so
	the Dashboard does not transfer every historical DC and GRN of all open lots into Python.
	"""
	names = list(dict.fromkeys(name for name in lot_names if name))
	if not names or not frappe.has_permission(doctype, "read"):
		return {}
	conditions = ["lot in %(names)s", "docstatus = 1"]
	if non_return_only:
		conditions.append("ifnull(is_return, 0) = 0")
	if frappe.db.has_column(doctype, "is_rework"):
		conditions.append("ifnull(is_rework, 0) = 0")
	match_conditions = DatabaseQuery(doctype).build_match_conditions(as_condition=True)
	if match_conditions:
		conditions.append(f"({match_conditions})")
	where_sql = " and ".join(conditions)
	rows = frappe.db.sql(
		f"""select name, lot, posting_date, posting_time, process_name
		from (
			select name, lot, posting_date, posting_time, creation, process_name,
				row_number() over (
					partition by lot, ifnull(process_name, '')
					order by posting_date desc, posting_time desc, creation desc, name desc
				) as rn
			from `tab{doctype}`
			where {where_sql}
		) ranked
		where rn = 1
		order by posting_date desc, posting_time desc, creation desc, name desc""",
		{"names": tuple(names)},
		as_dict=True,
	)
	by_lot = defaultdict(dict)
	for rank, row in enumerate(rows):
		lot = row.get("lot")
		if not lot:
			continue
		process = row.get("process_name") or ""
		by_lot[lot][process] = (
			rank,
			{
				"name": row["name"],
				"posting_date": get_iso_date(row.get("posting_date")),
				"posting_time": get_iso_time(row.get("posting_time")),
				"process_name": process or None,
			},
		)
	return dict(by_lot)


def get_latest_delivery_challans_by_process(lot_names):
	"""{lot: {process_name: (rank, doc)}} of the latest submitted non-rework Delivery Challan per lot & process."""
	return _latest_lot_documents_by_process(DELIVERY_CHALLAN, lot_names)


def get_latest_goods_received_notes_by_process(lot_names):
	"""{lot: {process_name: (rank, doc)}} of the latest submitted non-return, non-rework GRN per lot & process."""
	return _latest_lot_documents_by_process(GOODS_RECEIVED_NOTE, lot_names, non_return_only=True)


def get_latest_purchase_order_grns(lot_names, qualifying_pos_by_lot=None):
	"""{lot: {name, posting_date, posting_time, process_name}} of the latest submitted non-return PO GRN per lot.

	Matches both single-lot GRNs (header `lot`) and multi-lot GRNs (child `YRP Goods Received Note Item.lot` when
	header `lot` is NULL). When `qualifying_pos_by_lot` is provided, restricts to each lot's qualifying yarn/fabric POs.
	"""
	names = list(dict.fromkeys(name for name in lot_names if name))
	if not names or not frappe.has_permission(GOODS_RECEIVED_NOTE, "read"):
		return {}
	lot_set = set(names)
	conditions = [
		"`tabYRP Goods Received Note`.docstatus = 1",
		"ifnull(`tabYRP Goods Received Note`.is_return, 0) = 0",
		"`tabYRP Goods Received Note`.against = 'Purchase Order'",
	]
	if frappe.db.has_column(GOODS_RECEIVED_NOTE, "is_rework"):
		conditions.append("ifnull(`tabYRP Goods Received Note`.is_rework, 0) = 0")
	match_conditions = DatabaseQuery(GOODS_RECEIVED_NOTE).build_match_conditions(as_condition=True)
	if match_conditions:
		conditions.append(f"({match_conditions})")
	has_item_lot = frappe.db.has_column("YRP Goods Received Note Item", "lot")
	if has_item_lot:
		conditions.append(
			"(`tabYRP Goods Received Note`.lot in %(names)s or `tabYRP Goods Received Note Item`.lot in %(names)s)"
		)
		join_sql = (
			"left join `tabYRP Goods Received Note Item` "
			"on `tabYRP Goods Received Note Item`.parent = `tabYRP Goods Received Note`.name "
			"and `tabYRP Goods Received Note Item`.parenttype = 'YRP Goods Received Note'"
		)
		lot_select = (
			"coalesce(nullif(`tabYRP Goods Received Note Item`.lot, ''), `tabYRP Goods Received Note`.lot) as resolved_lot"
		)
	else:
		conditions.append("`tabYRP Goods Received Note`.lot in %(names)s")
		join_sql = ""
		lot_select = "`tabYRP Goods Received Note`.lot as resolved_lot"
	where_sql = " and ".join(conditions)
	rows = frappe.db.sql(
		f"""select distinct
			`tabYRP Goods Received Note`.name,
			`tabYRP Goods Received Note`.against_id,
			`tabYRP Goods Received Note`.posting_date,
			`tabYRP Goods Received Note`.posting_time,
			`tabYRP Goods Received Note`.creation,
			{lot_select}
		from `tabYRP Goods Received Note`
		{join_sql}
		where {where_sql}
		order by `tabYRP Goods Received Note`.posting_date desc,
			`tabYRP Goods Received Note`.posting_time desc,
			`tabYRP Goods Received Note`.creation desc,
			`tabYRP Goods Received Note`.name desc""",
		{"names": tuple(names)},
		as_dict=True,
	)
	result = {}
	for row in rows:
		lot = row.get("resolved_lot")
		if not lot or lot not in lot_set or lot in result:
			continue
		if qualifying_pos_by_lot is not None:
			allowed = qualifying_pos_by_lot.get(lot) or set()
			if row.get("against_id") not in allowed:
				continue
		result[lot] = {
			"name": row["name"],
			"posting_date": get_iso_date(row.get("posting_date")),
			"posting_time": get_iso_time(row.get("posting_time")),
			"process_name": None,
		}
	return result


def get_latest_work_order_document(doctype, work_orders, *, non_return_only=False):
	"""Most recent submitted non-rework DC or GRN linked directly to `work_orders`."""
	names = list(dict.fromkeys(name for name in work_orders if name))
	if not names or not frappe.has_permission(doctype, "read"):
		return None
	conditions = ["docstatus = 1"]
	if doctype == DELIVERY_CHALLAN:
		conditions.append("work_order in %(names)s")
	else:
		conditions.append("against = 'YRP Work Order'")
		conditions.append("against_id in %(names)s")
	if non_return_only:
		conditions.append("ifnull(is_return, 0) = 0")
	if frappe.db.has_column(doctype, "is_rework"):
		conditions.append("ifnull(is_rework, 0) = 0")
	match_conditions = DatabaseQuery(doctype).build_match_conditions(as_condition=True)
	if match_conditions:
		conditions.append(f"({match_conditions})")
	where_sql = " and ".join(conditions)
	rows = frappe.db.sql(
		f"""select name, posting_date, posting_time, process_name
		from `tab{doctype}`
		where {where_sql}
		order by posting_date desc, posting_time desc, creation desc, name desc
		limit 1""",
		{"names": tuple(names)},
		as_dict=True,
	)
	if not rows:
		return None
	row = rows[0]
	return {
		"name": row["name"],
		"posting_date": get_iso_date(row.get("posting_date")),
		"posting_time": get_iso_time(row.get("posting_time")),
		"process_name": row.get("process_name") or None,
	}


def get_delivery_challan_details(dc_names):
	"""{DC: {name, posting_date, process_name, work_order, supplier, from_location, total_qty, vehicle_no, items}}."""
	names = list(dict.fromkeys(name for name in dc_names if name))
	if not names or not frappe.has_permission(DELIVERY_CHALLAN, "read"):
		return {}
	headers = frappe.get_list(
		DELIVERY_CHALLAN,
		filters={"name": ["in", names], "docstatus": 1},
		fields=[
			"name",
			"posting_date",
			"process_name",
			"work_order",
			"supplier",
			"supplier_name",
			"from_location",
			"from_location_name",
			"total_delivered_qty",
			"vehicle_no",
		],
		limit_page_length=0,
	)
	name_set = set(names)
	headers = [row for row in headers if row.get("name") in name_set]
	if not headers:
		return {}
	readable_names = [row["name"] for row in headers]
	items_by_dc = defaultdict(list)
	for item in frappe.get_all(
		"YRP Delivery Challan Item",
		filters={"parenttype": DELIVERY_CHALLAN, "parent": ["in", readable_names]},
		fields=["parent", "item_variant", "delivered_quantity", "qty", "uom"],
		order_by="parent asc, idx asc",
		limit_page_length=0,
	):
		qty = flt(item.get("delivered_quantity") or item.get("qty"), 3)
		if qty <= 0:
			continue
		items_by_dc[item["parent"]].append(
			{
				"item": item.get("item_variant") or "",
				"qty": qty,
				"uom": item.get("uom") or "",
			}
		)
	result = {}
	for row in headers:
		dc_items = items_by_dc.get(row["name"], [])
		total_qty = flt(row.get("total_delivered_qty"), 3) or flt(sum(it["qty"] for it in dc_items), 3)
		result[row["name"]] = {
			"name": row["name"],
			"posting_date": get_iso_date(row.get("posting_date")),
			"process_name": row.get("process_name") or None,
			"work_order": row.get("work_order") or None,
			"supplier": (row.get("supplier_name") or row.get("supplier") or "").strip(),
			"from_location": (row.get("from_location_name") or row.get("from_location") or "").strip(),
			"total_qty": total_qty,
			"vehicle_no": (row.get("vehicle_no") or "").strip() or None,
			"items": dc_items,
		}
	return result


def get_goods_received_note_details(grn_names):
	"""{GRN: {name, posting_date, process_name, against, against_id, supplier, supplier_document_no, delivery_date, total_qty, vehicle_no, items}}."""
	names = list(dict.fromkeys(name for name in grn_names if name))
	if not names or not frappe.has_permission(GOODS_RECEIVED_NOTE, "read"):
		return {}
	headers = frappe.get_list(
		GOODS_RECEIVED_NOTE,
		filters={"name": ["in", names], "docstatus": 1, "is_return": 0},
		fields=[
			"name",
			"posting_date",
			"process_name",
			"against",
			"against_id",
			"supplier",
			"supplier_name",
			"supplier_document_no",
			"delivery_date",
			"total_received_quantity",
			"vehicle_no",
		],
		limit_page_length=0,
	)
	name_set = set(names)
	headers = [row for row in headers if row.get("name") in name_set]
	if not headers:
		return {}
	readable_names = [row["name"] for row in headers]
	items_by_grn = defaultdict(list)
	for item in frappe.get_all(
		"YRP Goods Received Note Item",
		filters={"parenttype": GOODS_RECEIVED_NOTE, "parent": ["in", readable_names]},
		fields=["parent", "item_variant", "quantity", "uom"],
		order_by="parent asc, idx asc",
		limit_page_length=0,
	):
		qty = flt(item.get("quantity"), 3)
		if qty <= 0:
			continue
		items_by_grn[item["parent"]].append(
			{
				"item": item.get("item_variant") or "",
				"qty": qty,
				"uom": item.get("uom") or "",
			}
		)
	result = {}
	for row in headers:
		grn_items = items_by_grn.get(row["name"], [])
		total_qty = flt(row.get("total_received_quantity"), 3) or flt(sum(it["qty"] for it in grn_items), 3)
		result[row["name"]] = {
			"name": row["name"],
			"posting_date": get_iso_date(row.get("posting_date")),
			"process_name": row.get("process_name") or None,
			"against": row.get("against") or None,
			"against_id": row.get("against_id") or None,
			"supplier": (row.get("supplier_name") or row.get("supplier") or "").strip(),
			"supplier_document_no": (row.get("supplier_document_no") or "").strip() or None,
			"delivery_date": get_iso_date(row.get("delivery_date")),
			"total_qty": total_qty,
			"vehicle_no": (row.get("vehicle_no") or "").strip() or None,
			"items": grn_items,
		}
	return result


def get_time_and_action_summaries(against, against_ids):
	"""{against_id: {name, status, expected_delivery, last_action, last_rescheduled_date, last_actual_date}} for non-cancelled T&As.

	Prefers an In Progress T&A over Completed/Frozen, then the newest creation. `last_action` is the last detail row (by idx)
	with an `actual_date`, along with its `rescheduled_date` and `actual_date`.
	"""
	names = list(dict.fromkeys(name for name in against_ids if name))
	if not names:
		return {}
	tas = frappe.db.sql(
		"""select name, against_id, status, end_date
		from (
			select name, against_id, status, end_date,
				row_number() over (
					partition by against_id
					order by case status when 'In Progress' then 0 when 'Completed' then 1 else 2 end,
						creation desc, name desc
				) as rn
			from `tabSD YRP Time and Action`
			where against=%(against)s and against_id in %(names)s and docstatus<>2
		) ranked
		where rn = 1""",
		{"against": against, "names": tuple(names)},
		as_dict=True,
	)
	if not tas:
		return {}
	chosen = {ta["against_id"]: ta for ta in tas}
	details = frappe.db.sql(
		"""select parent, action, rescheduled_date, actual_date, last_completed_rn, last_row_rn
		from (
			select parent, action, rescheduled_date, actual_date,
				case when actual_date is not null then
					row_number() over (
						partition by parent, case when actual_date is not null then 1 else 0 end
						order by idx desc
					)
				end as last_completed_rn,
				row_number() over (partition by parent order by idx desc) as last_row_rn
			from `tabSD YRP Time and Action Detail`
			where parenttype=%(parenttype)s and parentfield='details' and parent in %(parents)s
		) ranked
		where last_completed_rn = 1 or last_row_rn = 1""",
		{"parenttype": TIME_AND_ACTION, "parents": tuple(ta["name"] for ta in chosen.values())},
		as_dict=True,
	)
	last_completed_by_parent = {}
	last_row_by_parent = {}
	for detail in details:
		if detail.get("last_completed_rn") == 1:
			last_completed_by_parent[detail["parent"]] = detail
		if detail.get("last_row_rn") == 1:
			last_row_by_parent[detail["parent"]] = detail
	result = {}
	for target_id, ta in chosen.items():
		last_completed = last_completed_by_parent.get(ta["name"])
		last_row = last_row_by_parent.get(ta["name"])
		expected_delivery = ta.get("end_date") or (
			(last_row.get("actual_date") or last_row.get("rescheduled_date")) if last_row else None
		)
		result[target_id] = {
			"name": ta["name"],
			"status": ta.get("status"),
			"expected_delivery": get_iso_date(expected_delivery),
			"expected_action": last_row["action"] if last_row else None,
			"last_action": last_completed["action"] if last_completed else None,
			"last_rescheduled_date": get_iso_date(last_completed.get("rescheduled_date"))
			if last_completed
			else None,
			"last_actual_date": get_iso_date(last_completed.get("actual_date")) if last_completed else None,
		}
	return result


def get_ppo_time_and_action_summaries(production_orders):
	"""{PPO: summary} for non-cancelled PPO T&As."""
	return get_time_and_action_summaries(PPO, production_orders)


def get_item_names(items):
	if not items:
		return {}
	return dict(
		frappe.get_all(
			"Item",
			filters={"name": ["in", list(items)]},
			fields=["name", "item_name"],
			as_list=True,
			limit_page_length=0,
		)
	)


def get_product_categories(items):
	"""{item: Product Category}; a variant without one takes its template's; items with none are left out."""
	items = list({item for item in items if item})
	if not items:
		return {}
	rows = frappe.db.sql(
		"""select item.name, coalesce(nullif(item.product_category, ''), template.product_category)
		from `tabItem` item left join `tabItem` template on template.name=item.variant_of
		where item.name in %(items)s""",
		{"items": tuple(items)},
	)
	return {name: category for name, category in rows if category}


def get_ppo_items(production_orders):
	"""{PPO: {boxes, item, item_name}} from YRP Production Order Detail; item codes are sorted."""
	boxes, items = defaultdict(float), defaultdict(set)
	for row in child_rows("YRP Production Order Detail", production_orders, ["item", "quantity"], PPO):
		boxes[row["parent"]] += flt(row["quantity"])
		items[row["parent"]].add(row["item"])
	names = get_item_names({item for values in items.values() for item in values})
	result = {}
	for name in production_orders:
		codes = sorted(items[name])
		result[name] = {
			"boxes": flt(boxes[name], 3),
			"item": ", ".join(codes),
			"item_name": ", ".join(names.get(code) or code for code in codes),
		}
	return result


def get_item_pieces_per_box(item_codes):
	"""{item: (pieces_per_box, conversion)} from FG Item Master, Item custom_pieces_per_box, single approved IPD packing_combo, else Item Box UOM."""
	codes = sorted({code for code in item_codes if code})
	if not codes:
		return {}
	result = {}
	if frappe.db.exists("DocType", "SD YRP FG Item Master"):
		has_item_col = frappe.db.has_column("SD YRP FG Item Master", "item")
		has_name1_col = frappe.db.has_column("SD YRP FG Item Master", "name1")
		fields = ["name", "pcs_per_box"]
		if has_item_col:
			fields.append("item")
		if has_name1_col:
			fields.append("name1")
		fg_rows = frappe.get_all(
			"SD YRP FG Item Master",
			filters={"name": ["in", codes], "pcs_per_box": [">", 0]},
			fields=fields,
			limit_page_length=0,
		)
		if has_item_col:
			fg_rows.extend(
				frappe.get_all(
					"SD YRP FG Item Master",
					filters={"item": ["in", codes], "pcs_per_box": [">", 0]},
					fields=fields,
					limit_page_length=0,
				)
			)
		if has_name1_col:
			fg_rows.extend(
				frappe.get_all(
					"SD YRP FG Item Master",
					filters={"name1": ["in", codes], "pcs_per_box": [">", 0]},
					fields=fields,
					limit_page_length=0,
				)
			)
		for row in fg_rows:
			ppb = flt(row.get("pcs_per_box"))
			if ppb <= 0:
				continue
			for key in (row.get("name"), row.get("item"), row.get("name1")):
				if key in codes and key not in result:
					result[key] = (ppb, "fg item master")

	remaining = [code for code in codes if code not in result]
	if remaining and frappe.db.has_column("Item", "custom_pieces_per_box"):
		for row in frappe.get_all(
			"Item",
			filters={"name": ["in", remaining], "custom_pieces_per_box": [">", 0]},
			fields=["name", "custom_pieces_per_box"],
			limit_page_length=0,
		):
			ppb = flt(row.get("custom_pieces_per_box"))
			if ppb > 0 and row.get("name") in remaining and row["name"] not in result:
				result[row["name"]] = (ppb, "item master")

	remaining = [code for code in codes if code not in result]
	if not remaining:
		return result
	has_approval = frappe.db.has_column("YRP Item Production Detail", "approval_status")
	ipd_filters = {"item": ["in", remaining], "packing_combo": [">", 0]}
	if has_approval:
		ipd_filters["approval_status"] = "Approved"
	ipd_fields = ["item", "packing_combo", "approval_status"] if has_approval else ["item", "packing_combo"]
	ipd_rows = frappe.get_all(
		"YRP Item Production Detail",
		filters=ipd_filters,
		fields=ipd_fields,
		limit_page_length=0,
	)
	combos_by_item = defaultdict(set)
	for row in ipd_rows:
		if has_approval and row.get("approval_status") != "Approved":
			continue
		combo = flt(row.get("packing_combo"))
		if combo > 0:
			combos_by_item[row.get("item")].add(combo)
	for item in remaining:
		combos = combos_by_item.get(item)
		if combos and len(combos) == 1:
			result[item] = (next(iter(combos)), "packing combo")

	remaining = [code for code in codes if code not in result]
	if remaining:
		for row in frappe.get_all(
			"UOM Conversion Detail",
			filters={
				"parenttype": "Item",
				"parent": ["in", remaining],
				"uom": "Box",
				"conversion_factor": [">", 0],
			},
			fields=["parent", "conversion_factor"],
			limit_page_length=0,
		):
			ppb = flt(row.get("conversion_factor"))
			if ppb > 0 and row.get("parent") in remaining and row["parent"] not in result:
				result[row["parent"]] = (ppb, "box uom")
	return result


def get_ordered_boxes(production_orders):
	"""{PPO: {lot: boxes}} from YRP Production Ordered Detail, the PPO quantity each lot took.

	Prefers variant-level rows (`item_variant` populated) over legacy summary rows (`item_variant` blank)
	so a lot with both is never double-counted.
	"""
	if not production_orders:
		return defaultdict(dict)
	rows = frappe.db.sql(
		"""select parent, ifnull(nullif(lot, ''), reference_name),
			case when ifnull(item_variant, '')<>'' then 1 else 0 end as has_variant,
			sum(quantity)
		from `tabYRP Production Ordered Detail`
		where parenttype=%(doctype)s and parent in %(names)s
		group by 1, 2, 3""",
		{"doctype": PPO, "names": tuple(production_orders)},
	)
	by_key = defaultdict(dict)
	for ppo, lot, has_variant, boxes in rows:
		by_key[(ppo, lot)][int(has_variant)] = flt(boxes)
	result = defaultdict(dict)
	for (ppo, lot), counts in by_key.items():
		result[ppo][lot] = counts[1] if 1 in counts else counts.get(0, 0.0)
	return result


def get_conversion(unit, pieces_per_box, combos):
	"""How PPO pieces were found: the Packing Combo, the lots' own pieces per box, or the quantity already in pieces."""
	if unit == "pieces":
		return "stored in pieces"
	if not pieces_per_box:
		return ""
	return "packing combo" if combos == {pieces_per_box} else "lots' pieces per box"


def get_ppo_quantity(boxes, lots, lot_quantities, ordered, fallback_ppb=None, parts_count=None):
	"""{pieces_per_box, pieces, conversion, lot_shares} of one PPO over its open `lots`; pieces None when it cannot be converted."""
	lot_pieces = sum(lot_quantities[lot["name"]] for lot in lots)
	combos = {flt(lot.get("packing_combo")) for lot in lots if flt(lot.get("packing_combo"))}
	pieces_per_box = ladder.get_pieces_per_box(
		lot_pieces, sum(flt(lot.get("total_quantity")) for lot in lots), combos
	)
	fallback_conversion = None
	if not pieces_per_box and fallback_ppb and flt(fallback_ppb[0]) > 0:
		pieces_per_box, fallback_conversion = flt(fallback_ppb[0]), fallback_ppb[1]
	if parts_count is None:
		set_counts = {cint(lot.get("_set_parts_count")) for lot in lots if cint(lot.get("_set_parts_count")) > 1}
		parts_count = next(iter(set_counts)) if len(set_counts) == 1 else 1
	pieces, unit = ladder.get_ppo_pieces(boxes, pieces_per_box, lot_pieces, parts_count=parts_count)
	weights = {lot["name"]: ordered.get(lot["name"], 0.0) for lot in lots}
	if not any(weights.values()):
		weights = {lot["name"]: lot_quantities[lot["name"]] for lot in lots}
	conversion = (
		fallback_conversion
		if fallback_conversion and unit != "pieces"
		else get_conversion(unit, pieces_per_box, combos)
	)
	lot_shares = (
		ladder.split_quantity(pieces, weights)
		if pieces is not None
		else dict.fromkeys(weights, None)
	)
	return {
		"pieces_per_box": flt(pieces_per_box, 3) if pieces_per_box else None,
		"pieces": flt(pieces, 3) if pieces is not None else None,
		"conversion": conversion,
		"lot_shares": lot_shares,
	}


def get_approved_ipd_combos(ipd_names):
	"""{ipd_name: packing_combo} for approved YRP Item Production Details with packing_combo > 0."""
	names = sorted({name for name in ipd_names if name})
	if not names:
		return {}
	has_approval = frappe.db.has_column("YRP Item Production Detail", "approval_status")
	ipd_filters = {"name": ["in", names], "packing_combo": [">", 0]}
	if has_approval:
		ipd_filters["approval_status"] = "Approved"
	ipd_fields = ["name", "packing_combo", "approval_status"] if has_approval else ["name", "packing_combo"]
	combos = {}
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
			combos[row["name"]] = combo
	return combos


def resolve_fallback_pieces_per_box(orders, items_by_ppo):
	"""{PPO: (pieces_per_box, conversion)} using FG Item Master -> Item master -> PPO approved IPD -> single approved IPD -> Box UOM.

	For set items, multiplies the box pack count (sets per box) by the set item's part count to convert to component pieces per box.
	"""
	single_items = [
		items_by_ppo[order["name"]]["item"]
		for order in orders
		if items_by_ppo[order["name"]].get("item") and "," not in items_by_ppo[order["name"]]["item"]
	]
	item_ppb = get_item_pieces_per_box(single_items) if single_items else {}
	direct_ipd_names = [
		order.get("production_detail")
		for order in orders
		if order.get("production_detail")
		and (item_ppb.get(items_by_ppo[order["name"]].get("item")) or (None, None))[1]
		not in ("fg item master", "item master")
	]
	ipd_combos = get_approved_ipd_combos(direct_ipd_names)
	set_parts = get_order_set_parts_counts(orders, items_by_ppo)
	result = {}
	for order in orders:
		name = order["name"]
		parts_count = set_parts.get(name, 1)
		entry = item_ppb.get(items_by_ppo[name].get("item"))
		if entry and entry[1] in ("fg item master", "item master"):
			result[name] = (flt(entry[0]) * parts_count, entry[1])
			continue
		direct_combo = flt(ipd_combos.get(order.get("production_detail")))
		if direct_combo > 0:
			result[name] = (direct_combo * parts_count, "packing combo")
		elif entry:
			result[name] = (flt(entry[0]) * parts_count, entry[1])
	return result


def enrich_lot_packing_combos(lots):
	"""Return lot dicts with missing packing_combo filled from IPD and set-item combos scaled by their part count."""
	if not lots:
		return []
	missing_combo_ipds = sorted(
		{
			lot.get("production_detail")
			for lot in lots
			if not flt(lot.get("packing_combo")) and lot.get("production_detail")
		}
	)
	lot_ipd_combos = (
		dict(
			frappe.get_all(
				"YRP Item Production Detail",
				filters={"name": ["in", missing_combo_ipds], "packing_combo": [">", 0]},
				fields=["name", "packing_combo"],
				as_list=True,
				limit_page_length=0,
			)
		)
		if missing_combo_ipds
		else {}
	)
	set_ipd_info = get_set_ipd_info(lot.get("production_detail") for lot in lots)
	enriched_lots = []
	for lot in lots:
		ipd = lot.get("production_detail")
		combo = flt(lot.get("packing_combo"))
		if not combo and ipd in lot_ipd_combos:
			combo = flt(lot_ipd_combos[ipd])
		parts_count = (set_ipd_info.get(ipd) or {}).get("parts_count") or 1
		if combo and parts_count > 1:
			combo = flt(combo * parts_count, 3)
		updates = {}
		if combo != flt(lot.get("packing_combo")):
			updates["packing_combo"] = combo
		if parts_count > 1:
			updates["_set_parts_count"] = parts_count
		enriched_lots.append({**lot, **updates} if updates else lot)
	return enriched_lots


def get_ppo_details(production_orders, lots, lot_quantities):
	"""{PPO: {delivery, item, item_name, boxes, pieces_per_box, pieces, conversion, lot_shares}}; `production_orders` are PPO rows.

	`lot_quantities` holds each lot's component pieces; every PPO's pieces are split over its open lots.
	"""
	names = [row["name"] for row in production_orders]
	items = get_ppo_items(names)
	ordered_boxes = get_ordered_boxes(names)
	by_ppo = defaultdict(list)
	for lot in enrich_lot_packing_combos(lots):
		by_ppo[lot["production_order"]].append(lot)
	result = {}
	needs_fallback = []
	for row in production_orders:
		name = row["name"]
		qty_info = get_ppo_quantity(items[name]["boxes"], by_ppo[name], lot_quantities, ordered_boxes[name])
		result[name] = {
			"delivery": get_iso_date(row.get("delivery_date")),
			"location": row.get("location") or None,
			**items[name],
			**qty_info,
		}
		if by_ppo[name] and qty_info["pieces"] is None and flt(items[name].get("boxes")) > 0:
			needs_fallback.append(row)
	if needs_fallback:
		fallbacks = resolve_fallback_pieces_per_box(needs_fallback, items)
		for row in needs_fallback:
			name = row["name"]
			fallback = fallbacks.get(name)
			if not fallback:
				continue
			qty_info = get_ppo_quantity(
				items[name]["boxes"],
				by_ppo[name],
				lot_quantities,
				ordered_boxes[name],
				fallback_ppb=fallback,
			)
			result[name] = {
				"delivery": get_iso_date(row.get("delivery_date")),
				"location": row.get("location") or None,
				**items[name],
				**qty_info,
			}
	return result

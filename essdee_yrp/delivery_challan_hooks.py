"""Essdee-specific Delivery Challan defaults from the selected Work Order."""

import frappe
from frappe import _
from frappe.utils import cint, flt

from essdee_yrp.cloth_execution import (
	get_row_execution_parameters,
	get_supported_execution_route,
	qualifies_cloth_transaction,
)
from essdee_yrp.secondary_uom.returns import (
	add_return_secondary_rules,
	get_return_secondary_quantities,
	set_return_secondary_quantities,
)


@frappe.whitelist()
def get_return_delivery_items(doc_name):
	"""The base returnable rows, with each row's secondary rule and returnable Secondary Qty."""
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import (
		get_return_delivery_items as get_base_return_delivery_items,
	)

	return add_return_secondary_rules(get_base_return_delivery_items(doc_name), doc_name)


@frappe.whitelist()
def create_return_grn(doc_name, items, received_type=None, cut_panel_movement=None):
	"""Create the base-authorized return draft and optionally bind whole bundles."""
	from yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan import (
		create_return_grn as create_base_return_grn,
	)

	items = frappe.parse_json(items) if isinstance(items, str) else items
	secondary_quantities = get_return_secondary_quantities(doc_name, items)
	name = create_base_return_grn(doc_name, items, received_type)
	if cut_panel_movement or secondary_quantities:
		grn = frappe.get_doc("YRP Goods Received Note", name)
		if cut_panel_movement:
			grn.cut_panel_movement = cut_panel_movement
		set_return_secondary_quantities(grn, secondary_quantities)
		grn.save()
	return name


def onload(doc, method=None):
	"""Default Desk's print letter head like F15, and render a cutting DC as one panel/colour row with Size columns."""
	del method
	from essdee_yrp.print_helpers import get_dc_grn_letter_head

	doc.letter_head = get_dc_grn_letter_head(doc)
	if not doc.get("cut_panel_movement"):
		return

	from essdee_yrp.cutting.movement import (
		mark_cpm_locked_cells,
		with_missing_work_order_deliverables,
	)
	from essdee_yrp.item_matrix import normalize_item_matrix_row_indexes
	from essdee_yrp.secondary_uom.editor import group_items_for_ui

	rows = with_missing_work_order_deliverables(doc)
	item_details = group_items_for_ui(
		normalize_item_matrix_row_indexes(rows),
		"YRP Delivery Challan",
	)
	doc.set_onload(
		"item_details",
		mark_cpm_locked_cells(item_details, doc.get("cut_panel_movement")),
	)


WORK_ORDER_FETCH_FIELDS = (
	"is_rework",
	"lot",
	"includes_packing",
)


def before_validate(doc, method=None):
	"""Keep Essdee's read-only Work Order context authoritative on the DC."""
	from essdee_yrp.cutting.movement import validate_transaction_link

	validate_transaction_link(doc)
	if not doc.work_order:
		return

	work_order_meta = frappe.get_meta("YRP Work Order")
	fieldnames = [
		fieldname
		for fieldname in WORK_ORDER_FETCH_FIELDS
		if work_order_meta.get_field(fieldname) and doc.meta.get_field(fieldname)
	]
	if not fieldnames:
		return

	values = frappe.db.get_value("YRP Work Order", doc.work_order, fieldnames, as_dict=True)
	if not values:
		return

	for fieldname in fieldnames:
		doc.set(fieldname, values.get(fieldname))
	# ``is_internal_unit`` deliberately is not copied from Work Order.  The WO
	# flag says only that its supplier is a company location, while a DC must
	# compare both endpoints (including the same-location no-transit case).  Base
	# Delivery Challan computes that transaction-specific value authoritatively.
	sync_exact_source_contract(doc)


def sync_exact_source_contract(doc):
	"""Restore server-owned execution metadata after the Desk matrix pivot."""
	if not doc.get("work_order"):
		return
	rows = [
		row
		for row in doc.get("items") or []
		if row.get("ref_doctype") == "YRP Work Order Deliverables"
		and row.get("ref_docname")
	]
	if not rows:
		return
	has_fabric_type = frappe.db.has_column("YRP Work Order Deliverables", "fabric_type")
	ft_select = ", IFNULL(fabric_type, '') AS fabric_type" if has_fabric_type else ", '' AS fabric_type"
	targets = {
		row.name: row
		for row in frappe.db.sql(
			f"""
			SELECT name, additional_parameters{ft_select}
			FROM `tabYRP Work Order Deliverables`
			WHERE parent = %(work_order)s
				AND name IN %(names)s
			ORDER BY name
			""",
			{
				"work_order": doc.work_order,
				"names": tuple(sorted({row.ref_docname for row in rows})),
			},
			as_dict=True,
		)
	}
	for row in rows:
		target = targets.get(row.ref_docname)
		if target:
			row.additional_parameters = target.get("additional_parameters")
			if target.get("fabric_type") and hasattr(row, "set"):
				row.set("fabric_type", target.get("fabric_type"))
			elif target.get("fabric_type"):
				row["fabric_type"] = target.get("fabric_type")


def requires_exact_source_lifecycle(doc):
	"""Return whether this DC belongs to the isolated version-1 cloth route."""
	if not doc or not doc.get("work_order"):
		return False
	if qualifies_cloth_transaction(doc):
		return True
	work_order = frappe.db.get_value(
		"YRP Work Order",
		doc.work_order,
		[
			"cloth_execution_version",
			"production_detail",
			"process_name",
		],
		as_dict=True,
	)
	if not work_order or cint(work_order.cloth_execution_version) != 1:
		return False
	if not work_order.production_detail or not work_order.process_name:
		return False
	ipd = frappe.get_cached_doc("YRP Item Production Detail", work_order.production_detail)
	route = get_supported_execution_route(ipd)
	return bool(
		route
		and work_order.process_name
		in {step["process_name"] for step in route.values()}
	)


def lock_transaction_lots(doc):
	"""Enter the shared Lot-first lock order before the DC lifecycle."""
	lot = (
		frappe.db.get_value("YRP Work Order", doc.work_order, "lot")
		if doc.get("work_order")
		else None
	)
	if not lot:
		frappe.throw(_("A versioned cloth Delivery Challan requires a Lot lock."))
	doc.lot = lot
	frappe.db.sql(
		"SELECT name FROM `tabSD YRP Lot` WHERE name = %s FOR UPDATE",
		(lot,),
	)
	return lot


def validate_exact_source_limits(doc, method=None):
	"""Validate a DC against current exact predecessor-GRN availability."""
	del method
	if cint(doc.get("docstatus")) == 2 or not requires_exact_source_lifecycle(doc):
		return
	pool = _prepare_dispatch_source_pool(doc)
	if pool is None:
		# Default Knitting has no predecessor GRN bucket. Its yarn dispatch keeps
		# the existing base-YRP authority while still using the Lot lifecycle lock.
		return

	quantities = {}
	rows_by_reference = {}
	for row in doc.get("items") or []:
		quantity = flt(row.get("delivered_quantity") or row.get("qty"), 6)
		if quantity <= 0:
			continue
		if (
			row.get("ref_doctype") != "YRP Work Order Deliverables"
			or not row.get("ref_docname")
		):
			frappe.throw(_("A versioned cloth dispatch row lost its Work Order reference."))
		quantities[row.ref_docname] = flt(
			quantities.get(row.ref_docname, 0) + quantity, 6
		)
		rows_by_reference.setdefault(row.ref_docname, []).append(row)
	if not quantities:
		return

	targets = _load_dispatch_targets(
		doc,
		tuple(sorted(quantities)),
		for_update=_has_lot_lock(doc),
	)
	aggregated = {}
	for name in sorted(quantities):
		target = targets.get(name)
		if not target:
			frappe.throw(
				_("Exact-source Work Order deliverable {0} is unavailable.").format(name)
			)
		parameters = get_row_execution_parameters(target)
		bucket_key = parameters.get("source_bucket_key")
		if not target.get("source_grn_item") or not bucket_key:
			if _item_belongs_to_template(target.get("item_variant"), pool.get("cloth_item")):
				frappe.throw(
					_("Exact-source Work Order deliverable {0} lost its GRN lineage.").format(name)
				)
			# Dyes, chemicals and other non-cloth deliverables retain base-YRP
			# dispatch and stock validation. They never consume a fabric bucket.
			continue
		for row in rows_by_reference[name]:
			_validate_dispatch_row(row, target, pool.get("dimension_fields") or [])
		stock_qty = flt(quantities[name], 6) * _conversion_factor(
			target.item_variant, target.uom
		)
		entry = aggregated.setdefault(
			bucket_key,
			frappe._dict(target, stock_qty=0),
		)
		entry.stock_qty = flt(entry.stock_qty + stock_qty, 6)
		entry.dispatch_warehouse = doc.get("from_warehouse")

	for bucket_key in sorted(aggregated):
		_consume_dispatch_source(pool, aggregated[bucket_key])


def _prepare_dispatch_source_pool(doc):
	work_order = frappe.db.get_value(
		"YRP Work Order",
		doc.work_order,
		[
			"lot",
			"production_detail",
			"process_name",
			"item",
			"fabric_source_process",
			"fabric_source_process_step",
		],
		as_dict=True,
	)
	if not work_order or not work_order.fabric_source_process:
		return None
	if not work_order.fabric_source_process_step:
		frappe.throw(_("The exact fabric source-process step changed. Reopen Calculate."))

	from essdee_yrp.fabric_source import prepare_source_pool

	pool = prepare_source_pool(
		work_order.lot,
		work_order.production_detail,
		work_order.fabric_source_process,
		for_update=_has_lot_lock(doc),
	)
	pool["cloth_item"] = work_order.item
	return pool


def _load_dispatch_targets(doc, names, *, for_update):
	from yrp.stock.dimensions import assert_safe_fieldname, get_dimension_fieldnames

	dimension_fields = get_dimension_fieldnames()
	for fieldname in dimension_fields:
		assert_safe_fieldname(fieldname)
	dimension_sql = "".join(f", `{fieldname}`" for fieldname in dimension_fields)
	locking = "FOR UPDATE" if for_update else ""
	rows = frappe.db.sql(
		f"""
		SELECT name, parent, item_variant, qty, pending_quantity, uom,
			set_combination, source_grn, source_grn_item, additional_parameters
			{dimension_sql}
		FROM `tabYRP Work Order Deliverables`
		WHERE parent = %(work_order)s
			AND name IN %(names)s
		ORDER BY name
		{locking}
		""",
		{"work_order": doc.work_order, "names": names},
		as_dict=True,
	)
	return {row.name: row for row in rows}


def _validate_dispatch_row(row, target, dimension_fields):
	if row.get("item_variant") != target.get("item_variant") or row.get("uom") != target.get(
		"uom"
	):
		frappe.throw(
			_("Exact-source deliverable {0} item or UOM changed.").format(target.name)
		)
	if _normalise_json(row.get("set_combination")) != _normalise_json(
		target.get("set_combination")
	):
		frappe.throw(
			_("Exact-source deliverable {0} set combination changed.").format(target.name)
		)
	if get_row_execution_parameters(row) != get_row_execution_parameters(target):
		frappe.throw(
			_("Exact-source deliverable {0} execution identity changed.").format(target.name)
		)
	for fieldname in dimension_fields:
		if (row.get(fieldname) or None) != (target.get(fieldname) or None):
			frappe.throw(
				_("Exact-source deliverable {0} stock dimension {1} changed.").format(
					target.name, fieldname
				)
			)


def _consume_dispatch_source(pool, row):
	from essdee_yrp.fabric_source import (
		_validate_source_bucket_identity,
		consume_source_bucket,
	)

	bucket_key = get_row_execution_parameters(row).get("source_bucket_key")
	bucket = (pool.get("buckets") or {}).get(bucket_key)
	if not bucket:
		frappe.throw(_("The selected source GRN row is no longer available. Reopen Calculate."))
	if row.get("dispatch_warehouse") and row.get("dispatch_warehouse") != bucket.get(
		"source_warehouse"
	):
		frappe.throw(_("The exact source warehouse changed. Reopen Calculate."))
	_validate_source_bucket_identity(
		row,
		bucket,
		pool.get("dimension_fields") or [],
	)
	consume_source_bucket(pool, bucket_key, flt(row.get("stock_qty"), 6))


def _conversion_factor(item_variant, uom):
	from yrp.stock.utils import get_conversion_factor

	return flt(
		(get_conversion_factor(item_variant, uom) or {}).get("conversion_factor")
	) or 1


def _item_belongs_to_template(item_code, template):
	if not item_code or not template:
		return False
	if item_code == template:
		return True
	return frappe.get_cached_value("Item", item_code, "variant_of") == template


def _normalise_json(value):
	if isinstance(value, dict):
		return value
	try:
		return frappe.parse_json(value or "{}") or {}
	except (TypeError, ValueError):
		return {}


def _has_lot_lock(doc):
	flags = getattr(doc, "flags", None) or {}
	return bool(flags.get("cloth_execution_lot_locked"))


def sync_cutting_plan_received_cloth(doc, method=None):
	"""Reflect a submitted/cancelled DC in every linked Cutting Plan."""
	del method
	if not doc.get("work_order"):
		return
	from essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan import (
		rebuild_received_cloth,
	)

	for name in frappe.get_all(
		"SD YRP Cutting Plan",
		filters={"work_order": doc.work_order, "docstatus": 1},
		pluck="name",
	):
		rebuild_received_cloth(frappe.get_doc("SD YRP Cutting Plan", name))


def _get_other_lot_transfer_rows(doc):
	"""Return DC item & correction rows with positive delivery quantity."""
	rows = []
	for row in (doc.get("items") or []) + (doc.get("correction_items") or []):
		qty = flt(row.get("delivered_quantity") or row.get("qty"))
		if qty > 0 and row.get("item_variant"):
			rows.append((row, qty))
	return rows


def _has_submitted_other_lot_transfer(doc):
	transfer_name = doc.get("other_lot_transfer")
	if not transfer_name:
		return False
	return cint(frappe.db.get_value("SD YRP Lot Transfer", transfer_name, "docstatus")) == 1


def clear_stale_other_lot_transfer(doc):
	"""Clear a copied/cancelled Lot Transfer link on a draft or amended DC before link validation."""
	if doc.get("other_lot_transfer") and not _has_submitted_other_lot_transfer(doc):
		doc.other_lot_transfer = None


def validate_other_lot_fetch(doc, method=None):
	"""Validate Fetch from other Lot inputs on draft save and submit."""
	del method
	if cint(doc.get("docstatus")) not in (0, 1):
		return
	if not doc.meta.get_field("fetch_from_other_lot"):
		return
	if _has_submitted_other_lot_transfer(doc):
		if doc.name and frappe.db.exists("YRP Delivery Challan", doc.name):
			saved = frappe.db.get_value(
				"YRP Delivery Challan",
				doc.name,
				["fetch_from_other_lot", "source_lot", "other_lot_transfer"],
				as_dict=True,
			)
			if saved:
				doc.fetch_from_other_lot = saved.fetch_from_other_lot
				doc.source_lot = saved.source_lot
				doc.other_lot_transfer = saved.other_lot_transfer
		return
	clear_stale_other_lot_transfer(doc)
	if not cint(doc.get("fetch_from_other_lot")):
		doc.source_lot = None
		return

	source_lot = (doc.get("source_lot") or "").strip()
	target_lot = (doc.get("lot") or "").strip()
	if not source_lot:
		frappe.throw(_("Select a Source Lot to fetch from."))
	if not frappe.db.exists("SD YRP Lot", source_lot):
		frappe.throw(_("Source Lot {0} does not exist.").format(source_lot))
	if not target_lot:
		frappe.throw(_("Work Order Lot is required before fetching from another Lot."))
	if source_lot == target_lot:
		frappe.throw(
			_("Source Lot must be different from the Work Order Lot ({0}).").format(target_lot)
		)
	if not doc.get("from_warehouse"):
		frappe.throw(_("Select From Warehouse before fetching from another Lot."))
	if not _get_other_lot_transfer_rows(doc):
		frappe.throw(
			_("Enter at least one item quantity greater than zero before transferring from Lot {0}.").format(
				source_lot
			)
		)
	frappe.has_permission("SD YRP Lot Transfer", ptype="create", throw=True)
	frappe.has_permission("SD YRP Lot Transfer", ptype="submit", throw=True)


def execute_other_lot_transfer(doc, method=None):
	"""Create and submit an SD YRP Lot Transfer from source_lot to doc.lot on DC submit."""
	del method
	if cint(doc.get("docstatus")) != 1:
		return
	if not doc.meta.get_field("fetch_from_other_lot") or not cint(doc.get("fetch_from_other_lot")):
		return
	source_lot = (doc.get("source_lot") or "").strip()
	target_lot = (doc.get("lot") or "").strip()
	if not source_lot or not target_lot or _has_submitted_other_lot_transfer(doc):
		return

	transfer_rows = _get_other_lot_transfer_rows(doc)
	if not transfer_rows:
		return

	from yrp.stock.dimensions import get_dimension_fieldnames

	extra_dimensions = [
		fieldname
		for fieldname in get_dimension_fieldnames()
		if fieldname not in ("lot", "received_type")
	]
	transfer = frappe.new_doc("SD YRP Lot Transfer")
	transfer.edit_posting_date_and_time = 1
	transfer.posting_date = doc.posting_date
	transfer.posting_time = doc.posting_time
	transfer.comments = _("Created from Delivery Challan {0} ({1} -> {2})").format(
		doc.name, source_lot, target_lot
	)
	for row, qty in transfer_rows:
		item_payload = {
			"item": row.item_variant,
			"from_lot": source_lot,
			"to_lot": target_lot,
			"warehouse": doc.from_warehouse,
			"received_type": row.get("received_type") or "Accepted",
			"qty": qty,
			"uom": row.uom,
			"set_combination": row.get("set_combination"),
			"secondary_qty": flt(row.get("secondary_qty")),
			"secondary_uom": row.get("secondary_uom"),
			"secondary_quantities": row.get("secondary_quantities"),
		}
		for fieldname in extra_dimensions:
			if row.get(fieldname) not in (None, ""):
				item_payload[fieldname] = row.get(fieldname)
		transfer.append("items", item_payload)

	transfer.insert()
	transfer.submit()
	doc.db_set("other_lot_transfer", transfer.name, update_modified=False)
	doc.other_lot_transfer = transfer.name


def validate_other_lot_transfer_cancel(doc, method=None):
	"""Ensure the user can cancel the linked SD YRP Lot Transfer when cancelling the DC."""
	del method
	if _has_submitted_other_lot_transfer(doc):
		frappe.has_permission("SD YRP Lot Transfer", ptype="cancel", throw=True)


def cancel_other_lot_transfer(doc, method=None):
	"""Cancel the auto-created SD YRP Lot Transfer after its Delivery Challan is cancelled."""
	del method
	transfer_name = doc.get("other_lot_transfer")
	if not transfer_name or not frappe.db.exists("SD YRP Lot Transfer", transfer_name):
		return
	transfer = frappe.get_doc("SD YRP Lot Transfer", transfer_name)
	if cint(transfer.docstatus) != 1:
		return
	transfer.cancel()

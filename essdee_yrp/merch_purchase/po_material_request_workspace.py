import frappe
from frappe import _
from frappe.utils import cint, nowdate

from essdee_yrp.web_common import assert_expected_modified, parse_mapping, permission_flags

DOCTYPE = "SD YRP PO Material Request"
PERMISSIONS = ("read", "write", "create", "submit", "cancel", "amend", "delete")


def _request_values(values):
	values = parse_mapping(values, _("PO Material Request values"))
	return {
		"naming_series": frappe.get_meta(DOCTYPE).get_field("naming_series").default,
		"posting_date": values.get("posting_date") or nowdate(),
		"supplier": values.get("supplier") or None,
		"lots": [{"lot": row.get("lot")} for row in values.get("lots") or [] if row.get("lot")],
		"cloth_programs": [
			{
				"selected": cint(row.get("selected", 1)),
				"lot": row.get("lot"),
				"cloth_item": row.get("cloth_item"),
				"fabric_type": row.get("fabric_type"),
				"colour": row.get("colour") or "",
				"additional_weight": row.get("additional_weight") or 0,
			}
			for row in values.get("cloth_programs") or []
		],
	}


def _load_locked(name, permission, expected_modified):
	doc = frappe.get_doc(DOCTYPE, name)
	doc.check_permission(permission)
	assert_expected_modified(doc, expected_modified)
	return doc


def _program(doc):
	"""Lots with Item, cloth rows, yarns and each Lot's cloth program matrix."""
	return {
		"lots": [
			{"lot": row.lot, "item": row.item or frappe.db.get_value("SD YRP Lot", row.lot, "item")}
			for row in doc.lots
		],
		"cloth_programs": [row.as_dict() for row in doc.cloth_programs],
		"yarns": [row.as_dict() for row in doc.yarns],
		"previews": {lot: doc.get_lot_program(lot, doc.get_lot_additions(lot))[2] for lot in doc.lot_names},
	}


def _purchase_orders_by_request(names):
	names = [name for name in dict.fromkeys(names or []) if name]
	grouped = {name: [] for name in names}
	if not names:
		return grouped
	rows = frappe.get_all(
		"Purchase Order",
		filters={"po_material_request": ["in", names]},
		fields=["name", "po_material_request", "docstatus", "status", "transaction_date"],
		order_by="creation desc, name desc",
	)
	for row in rows:
		grouped[row.po_material_request].append(
			{
				"name": row.name,
				"docstatus": cint(row.docstatus),
				"status": row.status,
				"transaction_date": row.transaction_date,
			}
		)
	return grouped


def _workspace(doc):
	return {
		"record": {
			key: doc.get(key)
			for key in ("name", "posting_date", "supplier", "docstatus", "modified", "owner", "amended_from")
		},
		**_program(doc),
		"purchase_orders": _purchase_orders_by_request([doc.name]).get(doc.name, []) if doc.name else [],
		"permissions": permission_flags(DOCTYPE, PERMISSIONS, doc),
	}


def _check_preview_permission():
	if not (frappe.has_permission(DOCTYPE, ptype="read") or frappe.has_permission(DOCTYPE, ptype="create")):
		frappe.throw(_("You do not have permission to preview PO Material Requests."), frappe.PermissionError)


@frappe.whitelist()
def get_po_material_request_list_capabilities():
	return permission_flags(DOCTYPE, ("read", "create"))


@frappe.whitelist()
def get_po_material_request_purchase_orders(names):
	frappe.has_permission(DOCTYPE, ptype="read", throw=True)
	if isinstance(names, str):
		names = frappe.parse_json(names)
	if not isinstance(names, (list, tuple)):
		frappe.throw(_("PO Material Request names must be a list."))
	return _purchase_orders_by_request([str(name) for name in names if name])


@frappe.whitelist()
def get_po_material_request_workspace(name):
	doc = frappe.get_doc(DOCTYPE, name)
	doc.check_permission("read")
	return _workspace(doc)


@frappe.whitelist()
def get_po_material_request_defaults():
	frappe.has_permission(DOCTYPE, ptype="create", throw=True)
	return {"posting_date": nowdate(), "permissions": permission_flags(DOCTYPE, PERMISSIONS)}


@frappe.whitelist()
def preview_po_material_request(values):
	"""Program and yarn for unsaved values; runs the controller's validate in memory, writes nothing."""
	_check_preview_permission()
	doc = frappe.get_doc({"doctype": DOCTYPE, **_request_values(values)})
	doc.validate()
	return _program(doc)


@frappe.whitelist()
def fetch_po_material_request_yarns(values):
	"""Every Lot's program reset to the Lot's saved Add Weight; writes nothing."""
	_check_preview_permission()
	doc = frappe.get_doc({"doctype": DOCTYPE, **_request_values(values)})
	doc.fetch_yarns()
	return _program(doc)


@frappe.whitelist(methods=["POST"])
def save_po_material_request(values, name=None, expected_modified=None):
	values = _request_values(values)
	if name:
		doc = _load_locked(name, "write", expected_modified)
		if doc.docstatus != 0:
			frappe.throw(_("Only Draft PO Material Requests can be edited."), frappe.PermissionError)
		doc.posting_date = values["posting_date"]
		doc.supplier = values["supplier"]
		doc.set("lots", values["lots"])
		doc.set("cloth_programs", values["cloth_programs"])
		doc.save()
	else:
		frappe.has_permission(DOCTYPE, ptype="create", throw=True)
		doc = frappe.get_doc({"doctype": DOCTYPE, **values})
		doc.insert()
	return _workspace(doc)


@frappe.whitelist(methods=["POST"])
def submit_po_material_request(name, expected_modified):
	doc = _load_locked(name, "submit", expected_modified)
	if doc.docstatus != 0:
		frappe.throw(_("Only Draft PO Material Requests can be submitted."), frappe.PermissionError)
	doc.submit()
	return _workspace(doc)


@frappe.whitelist(methods=["POST"])
def cancel_po_material_request(name, expected_modified):
	doc = _load_locked(name, "cancel", expected_modified)
	if doc.docstatus != 1:
		frappe.throw(_("Only Submitted PO Material Requests can be cancelled."), frappe.PermissionError)
	doc.cancel()
	return _workspace(doc)


@frappe.whitelist(methods=["POST"])
def amend_po_material_request(name, expected_modified):
	doc = _load_locked(name, "amend", expected_modified)
	if doc.docstatus != 2:
		frappe.throw(_("Only Cancelled PO Material Requests can be amended."), frappe.PermissionError)
	amended = frappe.copy_doc(doc)
	amended.docstatus = 0
	amended.amended_from = doc.name
	amended.insert()
	return _workspace(amended)


@frappe.whitelist(methods=["POST"])
def delete_po_material_request(name, expected_modified):
	doc = _load_locked(name, "delete", expected_modified)
	if doc.docstatus != 0:
		frappe.throw(_("Only Draft PO Material Requests can be deleted."), frappe.PermissionError)
	frappe.delete_doc(DOCTYPE, name)
	return {"deleted": True, "name": name}

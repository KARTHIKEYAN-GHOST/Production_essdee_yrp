"""Consumer-site setup tasks for essdee_yrp.

The app supports both lightweight Frappe + YRP consumer sites and the combined
ERPNext + YRP + SD YRP deployment. Records that may be absent on lightweight
sites are created idempotently, while optional integrations such as Spine are
configured only when installed.

Wired from hooks.py as `after_install` and `after_migrate` — both idempotent.
"""

import frappe
from frappe.contacts.doctype.address_template.address_template import (
	get_default_address_template,
)
from frappe.permissions import add_permission
from yrp.attribute_links import value as _attribute_value

from essdee_yrp.mrp_role_permissions import ensure_mrp_role_permissions
from essdee_yrp.patches.restore_web_read_indexes import execute as ensure_web_read_indexes
from essdee_yrp.report_permissions import ensure_report_permissions
from essdee_yrp.secondary_uom.dimensions import create_secondary_dimension_fields
from essdee_yrp.web_build import build_web_spa

# Roles referenced by the migrated MRP DocType permissions or MRP role grants but
# not provided by base YRP. after_install runs before fixtures sync, so a granted
# role shipped only as a Role fixture would not exist yet on a fresh install.
MRP_SCHEMA_ROLES = (
	"Brand QA Manager",
	"Brand QA User",
	"CAD User",
	"Cutting User",
	"Fabric User",
	"Factory Manager",
	"Finishing User",
	"Folding Lot Manager",
	"HR Manager",
	"HR User",
	"IE Manager",
	"IE User",
	"Merch Manager",
	"Store Manager",
	"T & A Admin",
	"T & A Manager",
	"T & A User",
	"T & A Viewer",
)

MRP_SYSTEM_MANAGER_CANCEL_PERMISSIONS = {
	"SD YRP Cut Panel Movement": {"submit": 0},
	"SD YRP Cutting Marker": {"submit": 1},
}

DOCPERM_FIELDS = (
	"select",
	"read",
	"write",
	"create",
	"delete",
	"submit",
	"cancel",
	"amend",
	"mask",
	"report",
	"export",
	"import",
	"share",
	"print",
	"email",
)

PRODUCTION_PLANNER_ROLE = "Production Planner"
PRODUCTION_PLANNER_READ_DOCTYPES = ("Item",)

ESSDEE_REQUIRED_STOCK_DIMENSIONS = (
	{
		"dimension_doctype": "SD YRP Lot",
		"fieldname": "lot",
		"label": "Lot",
		"mandatory": 1,
		"in_valuation": 1,
		"is_production_group": 1,
	},
	{
		"dimension_doctype": "YRP Received Type",
		"fieldname": "received_type",
		"label": "Received Type",
		"mandatory": 1,
		"in_valuation": 1,
		"is_production_group": 0,
	},
)


VARIANT_FLAG_FIELDS = ("disabled", "custom_deprecated")

DEFAULT_WORK_ENTRY_OPERATIONS = (
	{"operation_name": "Cutting", "entry_mode": "Cutting", "default_uom": "Pcs"},
	{"operation_name": "Sewing", "entry_mode": "Manual", "default_uom": "Pcs"},
	{"operation_name": "Packing", "entry_mode": "Manual", "default_uom": "Pcs"},
	{"operation_name": "Box Folding", "entry_mode": "Manual", "default_uom": "Pcs"},
	{"operation_name": "Ironing", "entry_mode": "Manual", "default_uom": "Pcs"},
)


def after_install():
	ensure_process_billing_items()
	ensure_yrp_valuation_contract()
	ensure_required_stock_dimensions()
	ensure_essdee_stock_dimensions()
	create_secondary_dimension_fields()
	ensure_stock_transaction_indexes()
	ensure_finishing_plan_dispatch_naming_series()
	ensure_default_address_template()
	ensure_variant_flag_fields()
	ensure_mrp_schema_roles()
	ensure_mrp_cancel_permissions()
	ensure_production_planner_read_permissions()
	ensure_report_permissions()
	ensure_mrp_role_permissions()
	ensure_yrp_production_order_settings()
	ensure_work_entry_operations()
	from essdee_yrp.patches import (
		grant_accounts_user_report_access,
		seed_default_dia_attribute,
		seed_role_settings,
	)

	# Patches are marked done on install without running, so seed here too.
	seed_role_settings.execute()
	seed_default_dia_attribute.execute()
	grant_accounts_user_report_access.execute(allow_missing_report=True)
	from essdee_yrp.purchase_order_approval import ensure_purchase_order_approval_route

	ensure_purchase_order_approval_route()
	from essdee_yrp.ie.npt_seed import ensure_default_npt_issues

	ensure_default_npt_issues()
	# Schema synchronization above can remove non-metadata single-column indexes.
	ensure_web_read_indexes()


def after_migrate():
	from essdee_yrp.patches.setup_process_conversion_attributes import sync_existing_process_configuration

	sync_existing_process_configuration()
	ensure_historical_quantity_storage()
	validate_purchase_invoice_commercial_fields()
	ensure_process_billing_items()
	ensure_yrp_valuation_contract()
	ensure_required_stock_dimensions()
	ensure_essdee_stock_dimensions()
	create_secondary_dimension_fields()
	ensure_stock_transaction_indexes()
	ensure_finishing_plan_dispatch_naming_series()
	ensure_default_address_template()
	ensure_variant_flag_fields()
	ensure_mrp_schema_roles()
	ensure_mrp_cancel_permissions()
	ensure_production_planner_read_permissions()
	ensure_report_permissions()
	ensure_mrp_role_permissions()
	ensure_sd_yrp_consumer_config()
	ensure_yrp_production_order_settings()
	ensure_lot_packing_boundary()
	from essdee_yrp.ie.npt_seed import ensure_default_npt_issues

	ensure_default_npt_issues()
	ensure_work_entry_operations()
	from essdee_yrp.purchase_invoice import (
		backfill_legacy_commercial_items,
		backfill_unprojected_work_order_drafts,
	)

	backfill_legacy_commercial_items()
	backfill_unprojected_work_order_drafts()
	from essdee_yrp.purchase_order_approval import ensure_purchase_order_approval_route

	ensure_purchase_order_approval_route()
	from essdee_yrp.ie.npt_seed import ensure_default_npt_issues

	ensure_default_npt_issues()
	# Schema synchronization above can remove non-metadata single-column indexes.
	ensure_web_read_indexes()
	build_web_spa()


def ensure_historical_quantity_storage():
	"""Apply fixture precision to SQL after Frappe imports Property Setters.

	Frappe 16 uses DocField precision for physical DECIMAL scale. Fixtures load
	after model sync, so metadata alone does not widen an existing SQL column.
	Only resync the reviewed application tables whose quantities need nine
	decimal places to preserve historical Production API values.
	"""
	fields = {
		"YRP Delivery Challan": ("ste_transferred", "total_delivered_qty"),
		"YRP Delivery Challan Item": ("delivered_quantity", "pending_quantity", "ste_delivered_quantity"),
		"YRP Goods Received Note Item": ("quantity", "stock_qty"),
		"SD YRP Lot BOM": ("required_qty",),
	}
	for doctype, fieldnames in fields.items():
		if not frappe.db.exists("DocType", doctype):
			continue
		meta = frappe.get_meta(doctype)
		if any(
			not meta.get_field(name) or str(meta.get_field(name).precision or "") != "9"
			for name in fieldnames
		):
			frappe.throw(f"Historical quantity precision fixtures are not installed for {doctype}")
		columns = dict(
			frappe.db.sql(
				"SELECT column_name,numeric_scale FROM information_schema.columns "
				"WHERE table_schema=DATABASE() AND table_name=%s",
				("tab" + doctype,),
			)
		)
		if any(int(columns.get(name) or 0) < 9 for name in fieldnames):
			frappe.db.updatedb(doctype)


def validate_purchase_invoice_commercial_fields():
	"""Fail closed if the packaged PI Custom Field fixture was not imported."""
	for doctype, fieldnames in {
		"YRP Purchase Invoice": ("essdee_items", "essdee_rate_table_source"),
		"YRP Purchase Invoice Item": ("essdee_group_key", "essdee_rate_weight"),
		"YRP PI Work Order Billed Detail": ("essdee_group_key",),
	}.items():
		for fieldname in fieldnames:
			field = frappe.get_meta(doctype).get_field(fieldname)
			if not field or not frappe.db.exists("Custom Field", f"{doctype}-{fieldname}"):
				frappe.throw(f"Essdee YRP Custom Field fixture is missing {doctype}.{fieldname}")


def ensure_process_billing_items():
	"""Complete the migrated production_api billing-item contract for Cutting."""
	if (
		not frappe.get_meta("YRP Process").get_field("item")
		or not frappe.db.exists("YRP Process", "Cutting")
		or not frappe.db.exists("Item", "Cutting Charges")
	):
		return
	if not frappe.db.get_value("YRP Process", "Cutting", "item"):
		frappe.db.set_value("YRP Process", "Cutting", "item", "Cutting Charges", update_modified=False)


def ensure_stock_transaction_indexes():
	"""Index the stock lookup paths used on every submit/cancel.

	The migrated Essdee ledger is large enough that filtering SLEs by voucher
	without this composite index scans the whole ledger. Base YRP's repost,
	cancel, and ownership guards all use the same three columns.

	Every effective SLE also recomputes the active reserved quantity for its
	item/warehouse/dimension bucket. The migrated reservation table is large,
	so leaving that lookup unindexed multiplies a full-table scan by every stock
	row in a DC, GRN, Stock Entry, or Stock Reconciliation. production_api uses
	the same item/warehouse/status optimization; Essdee additionally includes
	the complete stock-dimension bucket used by base YRP's authoritative query.
	DC submit/cancel also resolves the Work Order reservation once per child row;
	the voucher-detail index keeps that ownership lookup out of the same scan.
	"""
	frappe.db.add_index(
		"YRP Stock Ledger Entry",
		["voucher_type", "voucher_no", "is_cancelled"],
		index_name="idx_sle_voucher_active",
	)
	frappe.db.add_index(
		"YRP Stock Reservation Entry",
		[
			"item_code",
			"warehouse",
			"lot",
			"received_type",
			"docstatus",
			"status",
		],
		index_name="idx_sre_active_stock_bucket",
	)
	frappe.db.add_index(
		"YRP Stock Reservation Entry",
		[
			"voucher_type",
			"voucher_no",
			"voucher_detail_no",
			"docstatus",
		],
		index_name="idx_sre_voucher_detail_active",
	)


def ensure_required_stock_dimensions():
	"""Install Essdee's required stock-dimension columns before indexing them.

	Base YRP intentionally leaves stock dimensions configurable. Essdee's stock
	contract requires Lot and Received Type, so a fresh customization-app install
	must seed those rows before ``ensure_stock_transaction_indexes`` refers to the
	dynamic columns. Existing dimension rows and any additional user-configured
	dimensions are preserved.
	"""
	missing_doctypes = [
		dimension["dimension_doctype"]
		for dimension in ESSDEE_REQUIRED_STOCK_DIMENSIONS
		if not frappe.db.exists("DocType", dimension["dimension_doctype"])
	]
	if missing_doctypes:
		frappe.throw(
			"Essdee stock dimensions cannot be configured because these DocTypes "
			f"are missing: {', '.join(missing_doctypes)}"
		)

	settings = frappe.get_single("YRP Stock Settings")
	rows_by_fieldname = {row.fieldname: row for row in (settings.stock_dimensions or [])}
	changed = False
	for dimension in ESSDEE_REQUIRED_STOCK_DIMENSIONS:
		if dimension["fieldname"] in rows_by_fieldname:
			continue
		settings.append("stock_dimensions", dimension)
		changed = True

	if changed:
		# YRP Stock Settings.on_update clears the dimension cache and creates the
		# corresponding Custom Fields/columns on every stock-bearing DocType.
		settings.save(ignore_permissions=True)
		return

	# Repair an already-configured site whose dynamic fields were not materialized
	# (for example, an interrupted earlier installation).
	from yrp.stock.dimensions import clear_dimension_cache, create_dimension_fields

	clear_dimension_cache()
	create_dimension_fields()


def ensure_yrp_valuation_contract():
	"""Fail deployment before Essdee can activate a partial stock contract."""
	required_fields = {
		"YRP Stock Ledger Entry": (
			"paired_stock_ledger_entry",
			"valuation_adjustment_value",
		),
		"SD YRP GRN Deliverable": (
			"goods_received_note_item",
			"received_item_variant",
			"material_value",
			"consumption_sle",
			"output_receipt_sle",
			"stock_dimensions",
		),
		"YRP Work Order Excess Usage Item": (
			"actual_value",
			"source_sle",
			"stock_dimensions",
		),
	}
	missing = []
	for doctype, fieldnames in required_fields.items():
		if not frappe.db.exists("DocType", doctype):
			missing.append(doctype)
			continue
		meta = frappe.get_meta(doctype)
		missing.extend(f"{doctype}.{fieldname}" for fieldname in fieldnames if not meta.get_field(fieldname))
	for doctype in (
		"YRP Stock Valuation Adjustment",
		"YRP Stock Valuation Production Link",
	):
		if not frappe.db.exists("DocType", doctype):
			missing.append(doctype)
	if missing:
		frappe.throw(
			"YRP valuation contract is incomplete. Deploy and migrate the matching "
			f"yrp develop revision together with essdee_yrp. Missing: {', '.join(missing)}"
		)


def ensure_finishing_plan_dispatch_naming_series():
	"""Remove the migrated hard-coded FY option; the controller derives it."""
	frappe.db.delete(
		"Property Setter",
		{"name": "Finishing Plan Dispatch-naming_series-options"},
	)
	frappe.clear_cache(doctype="SD YRP Finishing Plan Dispatch")


def ensure_mrp_schema_roles():
	"""Create only the missing application roles referenced by MRP schemas."""
	for role_name in MRP_SCHEMA_ROLES:
		if frappe.db.exists("Role", role_name):
			continue
		frappe.get_doc(
			{
				"doctype": "Role",
				"role_name": role_name,
				"desk_access": 1,
			}
		).insert(ignore_permissions=True)


def ensure_mrp_cancel_permissions():
	"""Restore F15 cancel authority without hiding the floor-role permissions.

	Frappe switches a DocType entirely to ``Custom DocPerm`` as soon as the first
	custom row exists. Creating only the System Manager override therefore makes
	the standard Store User/Store Manager rows disappear from authorization.
	Mirror every standard row first, then apply the one intended override.
	"""
	for doctype, overrides in MRP_SYSTEM_MANAGER_CANCEL_PERMISSIONS.items():
		standard_rows = frappe.get_all(
			"DocPerm",
			filters={"parent": doctype},
			fields=["role", "permlevel", "if_owner", *DOCPERM_FIELDS],
			order_by="idx asc",
		)
		for standard in standard_rows:
			filters = {
				"parent": doctype,
				"role": standard.role,
				"permlevel": standard.permlevel,
				"if_owner": standard.if_owner,
			}
			values = {fieldname: standard.get(fieldname) for fieldname in DOCPERM_FIELDS}
			if standard.role == "System Manager" and standard.permlevel == 0 and not standard.if_owner:
				values.update({"submit": overrides["submit"], "cancel": 1})
			name = frappe.db.get_value("Custom DocPerm", filters, "name")
			if name:
				doc = frappe.get_doc("Custom DocPerm", name)
				doc.update(values)
				doc.save(ignore_permissions=True)
			else:
				frappe.get_doc(
					{
						"doctype": "Custom DocPerm",
						**filters,
						**values,
					}
				).insert(ignore_permissions=True)
		frappe.clear_cache(doctype=doctype)


def ensure_production_planner_read_permissions():
	"""Grant planners read on doctypes their /web pages load; create and write stay with the owning roles."""
	for doctype in PRODUCTION_PLANNER_READ_DOCTYPES:
		filters = {"parent": doctype, "role": PRODUCTION_PLANNER_ROLE, "permlevel": 0, "if_owner": 0}
		name = frappe.db.get_value("Custom DocPerm", filters, "name")
		if name:
			frappe.db.set_value("Custom DocPerm", name, "read", 1)
		else:
			add_permission(doctype, PRODUCTION_PLANNER_ROLE)
		frappe.clear_cache(doctype=doctype)


def ensure_lot_packing_boundary():
	"""Keep Essdee-owned fields reliable on fresh installs and upgrades."""
	from essdee_yrp.lot_packing_setup import ensure_boundary

	ensure_boundary()


def ensure_essdee_stock_dimensions():
	"""Extend the configured YRP dimension contract to Essdee stock rows."""
	from essdee_yrp.stock_dimensions import ensure_essdee_stock_dimension_fields

	ensure_essdee_stock_dimension_fields()


def ensure_sd_yrp_consumer_config():
	"""Keep the Spine consumer handler mappings in step with SYNC_DOCTYPES.

	Spine treats an unmapped doctype as success — the message is marked
	Processed and silently discarded — so a SYNC_DOCTYPES addition without its
	mapping row drops data with no error. Running the (idempotent)
	ensure_consumer_config on every migrate closes that class permanently.
	"""
	from essdee_yrp.sd_yrp_sync import ensure_consumer_config

	ensure_consumer_config()


def ensure_variant_flag_fields():
	"""Templates copy their disabled and deprecated flags to variants."""
	settings = frappe.get_single("Item Variant Settings")
	existing = {row.field_name for row in settings.fields}
	missing = [field for field in VARIANT_FLAG_FIELDS if field not in existing]
	if not missing:
		return
	for field in missing:
		settings.append("fields", {"field_name": field})
	settings.save(ignore_permissions=True)


def ensure_default_address_template():
	"""Create a default Address Template if none is marked default.

	Without a default, opening any Address (e.g. a synced Supplier's) throws
	"No default Address Template found" from
	frappe.contacts.doctype.address.address.get_address_templates.

	Idempotent: no-op when a default already exists.
	"""
	if frappe.db.get_value("Address Template", {"is_default": 1}, "name"):
		return

	doc = frappe.new_doc("Address Template")
	doc.country = "India"
	doc.is_default = 1
	doc.template = get_default_address_template()
	doc.insert(ignore_permissions=True)


def ensure_yrp_production_order_settings():
	"""Install the Production Order mapping required by the SD YRP consumer.

	The base YRP app intentionally leaves these customer-specific choices blank.
	Essdee's F15 Production Orders are size-grid documents whose generated
	variants use Stage=Pack. A missing mapping prevents the Production Order from
	syncing and every linked Lot then fails with a misleading missing-dependency
	error.

	Only unset values are seeded; an existing configuration is never overwritten.
	On a brand-new site it waits until the synced Size/Stage/Pack masters exist;
	the first Production Order message calls it again before validation.
	"""
	from yrp.yrp.doctype.yrp_item.yrp_item import has_attribute_value

	from essdee_yrp.sd_yrp_sync import (
		PRODUCTION_ORDER_DEPENDENT_ATTRIBUTE,
		PRODUCTION_ORDER_DEPENDENT_ATTRIBUTE_VALUE,
		PRODUCTION_ORDER_GRID_ATTRIBUTE,
	)

	if (
		not frappe.db.exists("Item Attribute", PRODUCTION_ORDER_GRID_ATTRIBUTE)
		or not frappe.db.exists("Item Attribute", PRODUCTION_ORDER_DEPENDENT_ATTRIBUTE)
		or not has_attribute_value(
			PRODUCTION_ORDER_DEPENDENT_ATTRIBUTE,
			PRODUCTION_ORDER_DEPENDENT_ATTRIBUTE_VALUE,
		)
	):
		return False

	settings = frappe.get_doc("YRP Settings")
	changed = False
	attributes = settings.production_order_attributes or []
	if not any(row.is_grid_attribute for row in attributes):
		grid_rows = [row for row in attributes if row.attribute == PRODUCTION_ORDER_GRID_ATTRIBUTE]
		if grid_rows:
			grid_rows[0].is_grid_attribute = 1
		else:
			settings.append(
				"production_order_attributes",
				{"attribute": PRODUCTION_ORDER_GRID_ATTRIBUTE, "is_grid_attribute": 1},
			)
		changed = True

	if not settings.po_dependent_attribute:
		settings.po_dependent_attribute = PRODUCTION_ORDER_DEPENDENT_ATTRIBUTE
		settings.po_dependent_attribute_value = PRODUCTION_ORDER_DEPENDENT_ATTRIBUTE_VALUE
		changed = True

	if changed:
		settings.save(ignore_permissions=True)
	return changed


def ensure_work_entry_operations():
	"""Seed the default Work Entry Operations idempotently."""
	if not frappe.db.exists("DocType", "SD YRP Work Entry Operation"):
		return
	for operation in DEFAULT_WORK_ENTRY_OPERATIONS:
		if frappe.db.exists("SD YRP Work Entry Operation", operation["operation_name"]):
			continue
		frappe.get_doc(
			{
				"doctype": "SD YRP Work Entry Operation",
				**operation,
			}
		).insert(ignore_permissions=True)

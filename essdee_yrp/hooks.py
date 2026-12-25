app_name = "essdee_yrp"
app_title = "Essdee YRP"
app_publisher = "anas@essdee.fit"
app_description = "Essdee customization layer on the yrp app"
app_email = "anas@essdee.fit"
app_license = "mit"
required_apps = ["erpnext", "yrp"]

yrp_web_reports = ["essdee_yrp.web_reports.get_reports", "essdee_yrp.desk_web_reports.get_reports"]
yrp_purchase_order_lot_options = ["essdee_yrp.purchase_order_lots.purchase_order_lot_options"]

# Sidebar conditions run before the asynchronous toolbar defaults request.
boot_session = "essdee_yrp.boot.boot_session"
update_website_context = ["essdee_yrp.print_view.set_print_view_title"]

# Code-owned downstream extensions for the base /web registry. Layout JSON may
# reference these safe keys but cannot supply executable methods itself.
yrp_ui_metrics = ["essdee_yrp.ui_registry.get_metrics"]
yrp_ui_calculations = ["essdee_yrp.ui_registry.get_calculations"]
# Base YRP validates only inert action identifiers. The Essdee /web host owns
# their visual implementation and therefore contributes its complete safe
# vocabulary here instead of hardcoding business actions in the base app.
yrp_ui_actions = [
	"create_grn",
	"create_dc",
	"complete_transfer",
	"build_cloth_programs",
	"more_menu",
	"ewaybill_menu",
	"send_sms",
	"send_whatsapp",
	"cancel_doc",
]
yrp_stock_item_entry_fields = ["essdee_yrp.stock_item_extensions.get_entry_fields"]
yrp_rework_received_type = ["essdee_yrp.rework_work_order.is_rework_received_type"]
yrp_job_worker_stock_variant = ["essdee_yrp.finishing.loose_piece.get_loose_piece_stock_variant"]
valuation_cancel_adjustments = [
	"essdee_yrp.work_order_close_stock_entries.handle_work_order_close_cancel",
]
# Documents whose fields scope attribute Links on rows that reference them.
yrp_attribute_link_context = {"lot": "SD YRP Lot", "cutting_plan": "SD YRP Cutting Plan"}

fixtures = [
	# Production MRP roles that no installed app's DocType permissions create.
	{
		"dt": "Role",
		"prefix": "00",
		"filters": [
			[
				"name",
				"in",
				[
					"Blogger",
					"Custom User Dashboard Manager",
					"DocType Reader",
					"FG Item Manager",
					"Fabric User",
					"Factory Manager",
					"Finishing User",
					"Folding Lot Manager",
					"IE Manager",
					"IE User",
					"Lot Planner",
					"Scanner User",
					"Senior Merch",
					"Spine User",
				],
			]
		],
	},
	# Export only fields explicitly owned by this customization app. A patch
	# stamps the historical fields before this strict filter is used.
	{
		"dt": "Custom Field",
		"filters": [["module", "=", "Essdee YRP"]],
	},
	# Field-order override: keeps `ipd_processes` on the Item Details tab
	# (production_api parity) — the custom garment tabs would otherwise pull
	# it into the hidden-for-cloth Advance Settings tab.
	{
		"dt": "Property Setter",
		"filters": [
			[
				"name",
				"in",
				[
					"YRP Item Production Detail-main-field_order",
					"YRP Bill Tracking-form_status-options",
					"YRP Work Order-naming_series-options",
					"YRP Work Order-naming_series-default",
					"YRP Delivery Challan-from_location-fetch_from",
					"YRP Delivery Challan-from_location-reqd",
					"YRP Delivery Challan-is_rework-fetch_from",
					"YRP Delivery Challan-is_rework-fetch_if_empty",
					"YRP Delivery Challan-ste_transferred-depends_on",
					"YRP Delivery Challan-ste_transferred-precision",
					"YRP Delivery Challan-transfer_complete-depends_on",
					"YRP Delivery Challan-transfer_complete-in_standard_filter",
					"YRP Delivery Challan-posting_date-in_standard_filter",
					"YRP Delivery Challan-vehicle_no-allow_on_submit",
					"YRP Delivery Challan-main-default_print_format",
					"YRP Delivery Challan-total_delivered_qty-precision",
					"YRP Delivery Challan Item-secondary_qty-precision",
					"YRP Delivery Challan Item-delivered_quantity-precision",
					"YRP Delivery Challan Item-pending_quantity-precision",
					"YRP Delivery Challan Item-ste_delivered_quantity-precision",
					"YRP Goods Received Note-naming_series-options",
					"YRP Goods Received Note-naming_series-default",
					"YRP Goods Received Note-main-default_print_format",
					"YRP Production Order-main-default_print_format",
					"Purchase Order-main-default_print_format",
					"YRP Goods Received Note-lot-in_standard_filter",
					"YRP Goods Received Note-transfer_complete-in_standard_filter",
					"YRP Goods Received Note-posting_date-in_standard_filter",
					"YRP Goods Received Note Item-quantity-precision",
					"YRP Goods Received Note Item-stock_qty-precision",
					"YRP Stock Entry-naming_series-options",
					"YRP Stock Entry-naming_series-default",
					"YRP Stock Entry-additional_amount-read_only_depends_on",
					"YRP Stock Entry-purpose-options",
					"YRP Stock Entry-posting_date-in_standard_filter",
					"YRP Process Cost-naming_series-options",
					"YRP Process Cost-naming_series-default",
					"YRP Process Cost-approved_by-read_only",
					"YRP Process Cost-attribute-mandatory_depends_on",
					"YRP Process Cost-depends_on_attribute-read_only",
					"YRP Process Cost-depends_on_attribute-default",
					"YRP Process Cost-is_expired-read_only",
					"YRP Process Cost-item-fetch_from",
					"YRP Process Cost-item-fetch_if_empty",
					"YRP Process Cost-lot-in_standard_filter",
					"YRP Process Cost-lot-reqd",
					"Purchase Order-naming_series-options",
					"Purchase Order-naming_series-default",
					"Purchase Order-status-options",
					"YRP Purchase Invoice-naming_series-options",
					"YRP Purchase Invoice-naming_series-default",
					"YRP Purchase Invoice Item-item_group-reqd",
					"YRP Production Ordered Detail-quantity-fieldtype",
					"YRP Stock Reconciliation-naming_series-options",
					"YRP Stock Reconciliation-naming_series-default",
					"YRP Stock Update-naming_series-options",
					"YRP Stock Update-naming_series-default",
					"YRP Item Price-main-autoname",
					"YRP Stock Ledger Entry-main-autoname",
					"YRP Stock Reservation Entry-main-autoname",
					"YRP Stock Reservation Entry-voucher_type-options",
					"YRP Delivery Challan Item-ref_doctype-print_hide",
					"YRP Delivery Challan Item-ref_docname-print_hide",
					"YRP Delivery Challan Item-table_index-print_hide",
					"YRP Delivery Challan Item-row_index-print_hide",
					"YRP Delivery Challan Item-set_combination-print_hide",
					"YRP Delivery Challan Item-secondary_qty-print_hide",
					"YRP Delivery Challan Item-secondary_qty-label",
					"YRP Delivery Challan Item-secondary_uom-print_hide",
					"YRP Goods Received Note Item-ref_doctype-print_hide",
					"YRP Goods Received Note Item-ref_docname-print_hide",
					"YRP Goods Received Note Item-table_index-print_hide",
					"YRP Goods Received Note Item-row_index-print_hide",
					"YRP Goods Received Note Item-set_combination-print_hide",
					"YRP Goods Received Note Item-secondary_qty-print_hide",
					"YRP Goods Received Note Item-secondary_qty-label",
					"YRP Goods Received Note Item-secondary_uom-print_hide",
					"YRP Stock Entry Detail-table_index-print_hide",
					"YRP Stock Entry Detail-row_index-print_hide",
					"YRP Stock Entry Detail-secondary_qty-print_hide",
					"YRP Stock Entry Detail-secondary_qty-label",
					"YRP Stock Entry Detail-secondary_uom-print_hide",
					"YRP Stock Reconciliation Item-table_index-print_hide",
					"YRP Stock Reconciliation Item-row_index-print_hide",
					"YRP Stock Reconciliation Item-secondary_qty-print_hide",
					"YRP Stock Reconciliation Item-secondary_qty-label",
					"YRP Stock Reconciliation Item-secondary_uom-print_hide",
					"YRP Stock Reservation Entry-secondary_qty-label",
					"YRP Stock Update Detail-table_index-print_hide",
					"YRP Stock Update Detail-row_index-print_hide",
					"YRP Stock Update Detail-secondary_qty-print_hide",
					"YRP Stock Update Detail-secondary_qty-label",
					"YRP Stock Update Detail-secondary_uom-print_hide",
					"YRP Item Master Template-secondary_unit_of_measure-hidden",
					"Item-secondary_unit_of_measure-hidden",
					"Item Group-secondary_unit_of_measure-hidden",
				],
			],
		],
	},
	# App-owned grants: keep the /web floor DocTypes usable and give System
	# Manager the native Purchase Order submit permission required by approval.
	# These are Custom DocPerm rows so base ERPNext and yrp stay untouched.
	{
		"dt": "Custom DocPerm",
		"filters": [
			[
				"parent",
				"in",
				[
					"Purchase Order",
					"YRP Item Production Detail",
					"YRP Terms and Condition",
					"SD YRP Sewing Plan Entry Detail",
					"Department",
				],
			]
		],
	},
]

# Apps
# ------------------

# Each item in the list will be shown as an app in the apps page
add_to_apps_screen = [
	{
		"name": "essdee_yrp",
		"logo": "/assets/essdee_yrp/frontend/favicon.png",
		"title": "Essdee YRP",
		"route": "/web",
		"has_permission": "essdee_yrp.navigation_access.has_web_access",
	}
]

# /web SPA catch-all: deep links under /web (the Vue router runs in history mode
# with base "/web") all resolve to the web.html template, which boots the SPA.
website_route_rules = [
	{"from_route": "/web/<path:app_path>", "to_route": "web"},
]

# /web DocType catalog for base yrp's UI-config validation (USE_CASE §4 item
# 17): ui_config.validate_config reads this hook to warn at save/lint time on
# nav / quickCreate / newCta / listViews doctypes the SPA cannot route.
# CHECKLIST RULE: keep this list in the same order as www/web.py WEB_DOCTYPES.
yrp_web_doctype_catalog = [
	"SD YRP Cutting Plan",
	"SD YRP Sewing Plan",
	"SD YRP Sewing Plan Entry Detail",
	"SD YRP Finishing Plan",
	"SD YRP Finishing Plan Dispatch",
	"SD YRP Lot",
	"YRP Work Order",
	"YRP Work Order Correction",
	"YRP Debit",
	"YRP Delivery Challan",
	"YRP Goods Received Note",
	"YRP Process Cost",
	"SD YRP Lot Transfer",
	"YRP Stock Entry",
	"Item",
	"YRP Item Price",
	"YRP Item Production Detail",
	"YRP Production Order",
	"YRP Terms and Condition",
	"SD YRP Product",
	"SD YRP Product Release",
	"SD YRP Lotwise Item Profit",
	"YRP Purchase Invoice",
	"YRP Bill Tracking",
	"Purchase Order",
	"SD YRP Cut Panel Movement",
	"SD YRP Cut Bundle Edit",
	"SD YRP Box Sticker Print",
	"YRP Excel Sticker Print",
	"SD YRP Cutting Order",
	"SD YRP Cutting Bulk Lay Sheets",
	"SD YRP Cutting Laysheet Planner",
	"SD YRP Essdee Quality Inspection",
	"SD YRP Operation Bulletin",
	"SD YRP Sewing Operation",
	"SD YRP Sewing Machine Type",
	"SD YRP Sewing Machine",
	"SD YRP Daily Sewing Allocation",
	"SD YRP NPT Issue",
	"SD YRP Sewing NPT Log",
	"SD YRP Hourly Operator Entry",
	"SD YRP Checker Performance Entry",
	"SD YRP Work Entry",
	"SD YRP Work Entry Item Rate",
	"SD YRP Work Entry Operation",
]

# /web department workspaces a YRP UI Layout may select (Registered Experience).
# Keys match frontend departments/registry.js; `workspaces` lists launcher card keys.
yrp_registered_experiences = {
	"cutting": ["workspaces"],
	"fabric-store": ["workspaces"],
	"cut-panel-store": ["workspaces"],
	"accessory-store": ["workspaces"],
	"sewing": ["workspaces"],
	"ie": ["workspaces"],
	"finishing": ["workspaces"],
	"purchase": ["workspaces"],
	"sales": ["workspaces"],
	"planning": ["workspaces"],
	"pd": ["workspaces"],
	"accounts": ["workspaces"],
	"hr": ["workspaces"],
	"merch": ["workspaces"],
	"merch-purchase": ["workspaces"],
	"merch-pd": ["workspaces"],
	"quality": ["workspaces"],
	# Layout Builder (web_workspace_layout.py): title + sections of catalogue card ids.
	"workspace": ["workspace"],
}

# Desk and /web page loads follow the role lists in SD YRP MRP Settings.
before_request = [
	"essdee_yrp.secondary_uom.yrp_patches.apply",
	"essdee_yrp.navigation_access.gate_navigation",
]
before_job = ["essdee_yrp.secondary_uom.yrp_patches.apply"]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/essdee_yrp/css/essdee_yrp.css"
app_include_js = [
	"essdee_yrp.bundle.js",
	"/assets/essdee_yrp/js/address_creation.js",
	"assets/essdee_yrp/node_modules/frappe-gantt/dist/frappe-gantt.min.js",
]
app_include_css = ["assets/essdee_yrp/node_modules/frappe-gantt/dist/frappe-gantt.min.css"]

# include js, css files in header of web template
# web_include_css = "/assets/essdee_yrp/css/essdee_yrp.css"
# web_include_js = "/assets/essdee_yrp/js/essdee_yrp.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "essdee_yrp/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
doctype_js = {
	"Item": "public/js/item.js",
	"YRP Item Production Detail": ["public/js/item_production_detail.js", "public/js/ipd_approve_dialog.js"],
	"YRP Production Order": [
		"public/js/production_order.js",
		"public/js/production_order_workflow.js",
	],
	"YRP Work Order": [
		"public/js/work_order.js",
		"public/js/work_order_recalculate.js",
		"public/js/work_order_duplicates.js",
		"public/js/work_order_material_receipt.js",
	],
	"Purchase Order": [
		"public/js/purchase_order.js",
		"public/js/purchase_order_attribute_values.js",
	],
	"Purchase Invoice": "public/js/erp_purchase_invoice.js",
	"Supplier": "public/js/supplier.js",
	"YRP Delivery Challan": "public/js/delivery_challan.js",
	"YRP Goods Received Note": "public/js/goods_received_note.js",
	"YRP Purchase Invoice": "public/js/purchase_invoice.js",
	"YRP Bill Tracking": "public/js/bill_tracking.js",
	"YRP Item BOM Attribute Mapping": [
		"public/js/item_bom_attribute_mapping.js",
		"public/js/ipd_mapping_lock.js",
	],
	"YRP Item Item Attribute Mapping": "public/js/ipd_mapping_lock.js",
	"YRP Item Dependent Attribute Mapping": "public/js/ipd_mapping_lock.js",
	"YRP Process Cost": "public/js/process_cost.js",
	"YRP Work Station": "public/js/yrp_work_station_hr_picker.js",
	"SD YRP Finishing Plan": "public/js/finishing_plan.js",
	# List form: both scripts load for Stock Entry. The guard hides the desk Cancel
	# action on transfer SEs (source_grn set); see the JS file for the mechanism.
	"YRP Stock Entry": [
		"public/js/stock_entry.js",
		"public/js/stock_entry_transfer_cancel_guard.js",
	],
	"YRP Stock Reconciliation": "public/js/secondary_uom/stock_reconciliation.js",
}
doctype_list_js = {
	"SD YRP Cutting Plan": "public/js/cutting_plan_list.js",
	"YRP Bill Tracking": "public/js/bill_tracking_list.js",
	"YRP Item Production Detail": "public/js/item_production_detail_list.js",
	"YRP Production Order": "public/js/production_order_list.js",
	"YRP Work Order": "public/js/work_order_list.js",
}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "essdee_yrp/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
jinja = {
	"methods": [
		"essdee_yrp.print_helpers.get_value_with_pad",
		"essdee_yrp.print_helpers.get_item_size",
		"essdee_yrp.print_helpers.get_created_date",
		"essdee_yrp.print_helpers.get_current_user_time",
		"essdee_yrp.print_helpers.get_user_signature",
		"essdee_yrp.print_helpers.get_ipd_pf_details",
		"essdee_yrp.print_helpers.fetch_stock_entry_items",
		"essdee_yrp.print_helpers.fetch_grn_purchase_item_details",
		"essdee_yrp.print_helpers.get_dc_structure",
		"essdee_yrp.print_helpers.get_work_order_challan_items",
		"essdee_yrp.work_order_cloth_print.is_cloth_work_order",
		"essdee_yrp.work_order_cloth_print.get_work_order_cloth_program",
		"essdee_yrp.bulk_work_order.prints.get_bulk_challan_print",
		"essdee_yrp.print_helpers.get_grn_structure",
		"essdee_yrp.print_helpers.get_secondary_total_text",
		"essdee_yrp.print_helpers.get_document_secondary_text",
		"essdee_yrp.print_helpers.fetch_order_item_details",
		"essdee_yrp.print_helpers.fetch_item_details",
		"essdee_yrp.print_helpers.check_key_value_in_dict_or_list_of_dict",
		"essdee_yrp.print_helpers.parse_json",
		"essdee_yrp.print_helpers.get_item_from_variant",
		"essdee_yrp.print_helpers.get_cloth_program_print_data",
		"essdee_yrp.print_helpers.get_supplier_address_display",
		"essdee_yrp.print_helpers.get_warehouse_name",
		"essdee_yrp.print_helpers.get_warehouse_address_display",
		"essdee_yrp.ipd_ui.fetch_combination_items",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_lot.sd_yrp_lot.get_dict_object",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_lot.sd_yrp_lot.get_mapping_details",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_lot.sd_yrp_lot.get_ipd_print_accessory_combination",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_lot.sd_yrp_lot.get_consumption_sheet_data",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_lot.sd_yrp_lot.get_ironing_mistake_pf_items",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_shortened_link.sd_yrp_shortened_link.get_short_link",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_product.sd_yrp_product.get_latest_product_images",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_product.sd_yrp_product.get_product_colour_codes",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet.sd_yrp_cutting_laysheet.get_panels",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet.sd_yrp_cutting_laysheet.get_bundle_items",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_laysheet.sd_yrp_cutting_laysheet.get_colours",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.get_cutting_plan_laysheets_report",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.get_cutting_plan_size_reports",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.get_ccr",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.remove_empty_rows",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_order.sd_yrp_cutting_order.get_cutting_order_laysheets_report",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_order.sd_yrp_cutting_order.get_cutting_order_size_reports",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_order.sd_yrp_cutting_order.get_cutting_order_ccr",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_marker.sd_yrp_cutting_marker.get_panels_and_size",
		"essdee_yrp.production_order_workflow.get_production_order_details",
		"essdee_yrp.finishing.inward.get_finishing_plan_inward_details",
		"essdee_yrp.finishing.ocr.get_fp_ocr_details",
		"essdee_yrp.finishing.ocr.get_ocr_percentage",
		"essdee_yrp.finishing.ocr.get_ocr_style",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_finishing_plan_dispatch.sd_yrp_finishing_plan_dispatch.get_fpd_print_data",
		"essdee_yrp.sewing.read_models.get_sewing_consumption_print_data",
		"essdee_yrp.sewing.read_models.get_monthly_summary_print_data",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_grn_rework_item.sd_yrp_grn_rework_item.get_rework_items",
		"essdee_yrp.essdee_yrp.doctype.sd_yrp_grn_rework_item.sd_yrp_grn_rework_item.get_rework_print_series",
	],
}

# Installation
# ------------

# before_install = "essdee_yrp.install.before_install"
after_install = "essdee_yrp.setup.after_install"
# Precision Property Setters are imported after after_install on fresh sites.
after_sync = "essdee_yrp.setup.ensure_historical_quantity_storage"

# Consumer-site setup (recreate records ERPNext's setup wizard would install).
after_migrate = "essdee_yrp.setup.after_migrate"

# Uninstallation
# ------------

# before_uninstall = "essdee_yrp.uninstall.before_uninstall"
# after_uninstall = "essdee_yrp.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "essdee_yrp.utils.before_app_install"
# after_app_install = "essdee_yrp.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "essdee_yrp.utils.before_app_uninstall"
# after_app_uninstall = "essdee_yrp.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# Rebuild the /web Vite SPA whenever `bench build` runs. `after_migrate` is the
# guaranteed deploy trigger (see setup.after_migrate); this covers `bench build`
# too. Both call the same source-hash-gated, never-raises helper.
after_build = "essdee_yrp.web_build.build_web_spa"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "essdee_yrp.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

has_permission = {"SD YRP Fabric Bill": "essdee_yrp.fabric_bill.permissions.has_permission"}

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"*": {
		"on_update": "essdee_yrp.telegram_approval.service.handle_document_event",
		"on_update_after_submit": "essdee_yrp.telegram_approval.service.handle_document_event",
	},
	"SD YRP FG Item Size Range": {"on_update": "essdee_yrp.product_sales.refresh_range_templates"},
	"YRP Process Cost": {"before_validate": "essdee_yrp.process_cost.before_validate"},
	"YRP Process": {"validate": "essdee_yrp.process_validations.validate"},
	"Scanned Document": {"on_update": "essdee_yrp.supplier_bill.scans.on_scanned_document_update"},
	"YRP Production Order": {
		"onload": "essdee_yrp.production_order_workflow.onload",
		"before_validate": "essdee_yrp.production_order_workflow.before_validate",
		"validate": "essdee_yrp.production_order_workflow.validate",
		"before_update_after_submit": "essdee_yrp.production_order_workflow.before_update_after_submit",
		"before_submit": "essdee_yrp.production_order_workflow.before_submit",
		"on_submit": "essdee_yrp.production_order_workflow.on_submit",
		"before_cancel": "essdee_yrp.production_order_workflow.before_cancel",
		"on_update": "essdee_yrp.time_and_action.sync.sync_time_and_actions",
		"on_update_after_submit": "essdee_yrp.time_and_action.sync.sync_time_and_actions",
	},
	"SD YRP Time and Action": {
		"after_insert": "essdee_yrp.finishing_allocation.auto.allocate_time_and_action",
		"on_update": "essdee_yrp.finishing_allocation.time_and_action_dates.refresh_allocation_dates",
	},
	"SD YRP Lot": {
		"on_update": [
			"essdee_yrp.planning.ta_conversion.convert_ppo_ta_on_lot_update",
			"essdee_yrp.time_and_action.sync.sync_time_and_actions",
		],
		"on_update_after_submit": [
			"essdee_yrp.planning.ta_conversion.convert_ppo_ta_on_lot_update",
			"essdee_yrp.time_and_action.sync.sync_time_and_actions",
		],
	},
	"YRP Work Station": {
		"before_validate": "essdee_yrp.time_and_action.work_station.validate_default_action_work_station",
	},
	"SD YRP Cutting Plan": {
		"on_update_after_submit": "essdee_yrp.time_and_action.cutting_dates.on_update_after_submit",
		"on_cancel": "essdee_yrp.time_and_action.cutting_dates.on_cancel",
	},
	"Purchase Order": {
		"onload": [
			"essdee_yrp.secondary_uom.editor.set_onload_secondary_quantities",
			"essdee_yrp.purchase_order_against.set_production_order_onload",
		],
		"before_insert": "essdee_yrp.purchase_order_against.validate_new_purchase_order_against",
		"before_validate": "essdee_yrp.purchase_order_lots.sync_linked_lots",
		"validate": [
			"essdee_yrp.purchase_order_against.append_item_production_orders",
			"essdee_yrp.purchase_order_against.validate_purchase_order_against_unchanged",
		],
		"before_save": [
			"essdee_yrp.purchase_order_approval.apply_draft_approval_status",
			"essdee_yrp.essdee_yrp.report.sd_yrp_purchase_order_itemwise.mrp_uom_provenance.retire_changed_uom",
		],
		"before_submit": [
			"essdee_yrp.purchase_order_approval.validate_approval_submit",
			"essdee_yrp.essdee_yrp.report.sd_yrp_purchase_order_itemwise.mrp_uom_provenance.retire_changed_uom",
		],
		"before_update_after_submit": [
			"essdee_yrp.purchase_order_against.validate_purchase_order_against_unchanged",
			"essdee_yrp.essdee_yrp.report.sd_yrp_purchase_order_itemwise.mrp_uom_provenance.retire_changed_uom",
		],
		"before_cancel": "essdee_yrp.essdee_yrp.report.sd_yrp_purchase_order_itemwise.mrp_uom_provenance.retire_changed_uom",
		"on_submit": "essdee_yrp.purchase_order_approval.finalize_purchase_order_submission",
	},
	"Item": {
		"before_insert": "essdee_yrp.secondary_uom.item.copy_template_secondary_uoms",
		"before_validate": "essdee_yrp.product_sales.validate_sales_template",
		"validate": "essdee_yrp.item_validations.validate",
		"on_update": "essdee_yrp.product_sales.ensure_size_variants",
	},
	"Item Group": {"validate": "essdee_yrp.secondary_uom.rule.validate_item_group"},
	"YRP Stock Settings": {"on_update": "essdee_yrp.secondary_uom.dimensions.create_secondary_dimension_fields"},
	"YRP Work Order Correction": {"onload": "essdee_yrp.secondary_uom.editor.set_onload_secondary_quantities"},
	"YRP Stock Reservation Entry": {"validate": "essdee_yrp.secondary_uom.editor.apply_reservation_secondary_quantities"},
	"YRP Item Master Template": {"validate": "essdee_yrp.secondary_uom.item.validate_item_master_template"},
	"Supplier": {"after_insert": "essdee_yrp.api.supplier_warehouse.create_supplier_warehouse"},
	"Warehouse": {"autoname": "essdee_yrp.overrides.warehouse.autoname"},
	"YRP Item Item Attribute Mapping": {
		"onload": "essdee_yrp.merch.ipd.mapping_lock.onload",
		"validate": "essdee_yrp.merch.ipd.mapping_lock.validate",
	},
	"YRP Item Dependent Attribute Mapping": {
		"onload": "essdee_yrp.merch.ipd.mapping_lock.onload",
		"validate": "essdee_yrp.merch.ipd.mapping_lock.validate",
	},
	"YRP Item BOM Attribute Mapping": {
		"onload": "essdee_yrp.merch.ipd.mapping_lock.onload",
		"validate": "essdee_yrp.merch.ipd.mapping_lock.validate",
	},
	"YRP Item Production Detail": {
		"onload": "essdee_yrp.ipd_ui.onload",
		"before_validate": [
			"essdee_yrp.ipd_validations.before_validate",
			"essdee_yrp.fabric_ipd.ensure_cloth_item_attributes",
		],
		"validate": "essdee_yrp.ipd_validations.validate",
		"on_update": [
			"essdee_yrp.ipd_validations.on_update",
			"essdee_yrp.garment_bom_matrix.clear_generated_matrices",
			"essdee_yrp.garment_work_order.regenerate_approved_ipd_matrices_on_update",
			"essdee_yrp.fabric_ipd.sync_fabric_process_matrices",
			# order matters: the plan solver reads the matrices rebuilt above
			"essdee_yrp.fabric_plan.on_ipd_update",
			"essdee_yrp.merch.ipd.change_log.on_update",
			"essdee_yrp.time_and_action.sync.sync_ipd_sizes",
		],
		"on_trash": "essdee_yrp.ipd_validations.on_trash",
	},
	"YRP Work Order": {
		"before_print": "essdee_yrp.print_helpers.prepare_print_document",
		"onload": [
			"essdee_yrp.secondary_uom.editor.set_onload_secondary_quantities",
			"essdee_yrp.work_order_hooks.onload",
		],
		"before_save": "essdee_yrp.ie.work_order_sam.sync_work_order_sewing_sam",
		"validate": "essdee_yrp.work_order_hooks.validate",
		"before_update_after_submit": "essdee_yrp.work_order_hooks.before_update_after_submit",
		"before_cancel": "essdee_yrp.sewing.plan.before_work_order_cancel",
		"on_submit": [
			"essdee_yrp.finishing.work_order.on_submit",
			"essdee_yrp.sewing.plan.on_work_order_submit",
			"essdee_yrp.finishing.rebuild.on_work_order_lifecycle_change",
			"essdee_yrp.fabric_bill.closing.close_bills",
			"essdee_yrp.wo_assignment.work_orders.on_work_order_submit",
		],
		"on_cancel": [
			"essdee_yrp.finishing.work_order.on_cancel",
			"essdee_yrp.sewing.plan.on_work_order_cancel",
			"essdee_yrp.finishing.rebuild.on_work_order_lifecycle_change",
			"essdee_yrp.fabric_bill.closing.reopen_bills",
			"essdee_yrp.wo_assignment.work_orders.on_work_order_cancel",
		],
		"on_trash": "essdee_yrp.wo_assignment.work_orders.on_work_order_trash",
	},
	"YRP Delivery Challan": {
		"before_print": "essdee_yrp.print_helpers.prepare_print_document",
		"after_insert": "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_bulk_lay_sheets.sd_yrp_cutting_bulk_lay_sheets.record_delivery_challan",
		"onload": [
			"essdee_yrp.secondary_uom.editor.set_onload_secondary_quantities",
			"essdee_yrp.delivery_challan_hooks.onload",
		],
		"before_validate": [
			"essdee_yrp.delivery_challan_hooks.before_validate",
			"essdee_yrp.fabric_store.documents.delivery_challan.validate_location_addresses",
		],
		"validate": [
			"essdee_yrp.cutting.movement.validate_movement_required",
			"essdee_yrp.cutting.movement.validate_cpm_delivery_challan_items",
		],
		"before_cancel": [
			"essdee_yrp.cutting.movement.before_cancel",
			"essdee_yrp.cutting.web_workspace.add_cutting_plan_link_exemption",
		],
		"on_trash": "essdee_yrp.cutting.web_workspace.remove_cutting_plan_link",
		"on_submit": [
			"essdee_yrp.secondary_uom.ledger.post_on_submit",
			"essdee_yrp.cutting.movement.on_submit",
			"essdee_yrp.work_order_piece_tracking.on_delivery_challan_submit",
			"essdee_yrp.finishing.delivery_challan.on_submit",
			"essdee_yrp.delivery_challan_hooks.sync_cutting_plan_received_cloth",
		],
		"on_cancel": [
			"essdee_yrp.secondary_uom.ledger.cancel_on_cancel",
			"essdee_yrp.cutting.movement.on_cancel",
			"essdee_yrp.work_order_piece_tracking.on_delivery_challan_cancel",
			"essdee_yrp.finishing.delivery_challan.on_cancel",
			"essdee_yrp.delivery_challan_hooks.sync_cutting_plan_received_cloth",
			"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_bulk_lay_sheets.sd_yrp_cutting_bulk_lay_sheets.refresh_linked_bulk_status",
		],
	},
	"Purchase Invoice": {
		"before_submit": "essdee_yrp.erp_purchase_invoice.hold_bill_tracking_for_local_update",
		"on_submit": "essdee_yrp.erp_purchase_invoice.close_bill_tracking_on_erp_submit",
		"before_cancel": "essdee_yrp.erp_purchase_invoice.hold_bill_tracking_for_local_update",
		"on_cancel": "essdee_yrp.erp_purchase_invoice.reopen_bill_tracking_on_erp_cancel",
	},
	"YRP Goods Received Note": {
		"onload": "essdee_yrp.secondary_uom.editor.set_onload_secondary_quantities",
		"before_print": "essdee_yrp.print_helpers.prepare_print_document",
		"before_validate": [
			"essdee_yrp.packing_hooks.set_grn_includes_packing",
			# Calculated-input availability is intentionally not a Draft Save
			# validation. EssdeeGoodsReceivedNote.before_submit locks the Work
			# Order and rebuilds the cutting/packing/stitching/identity/fabric
			# plan before any stock or valuation side effect.
			"essdee_yrp.purchase_order_lots.validate_grn_lots",
			"essdee_yrp.cutting.movement.validate_transaction_link",
		],
		"validate": "essdee_yrp.cutting.movement.validate_return_movement",
		"before_submit": "essdee_yrp.cutting.movement.validate_movement_required",
		"before_cancel": [
			"essdee_yrp.cutting.movement.before_cancel",
			"essdee_yrp.essdee_yrp.doctype.sd_yrp_grn_rework_item.sd_yrp_grn_rework_item.before_grn_cancel",
			"essdee_yrp.cutting.web_workspace.add_cutting_plan_link_exemption",
		],
		"on_trash": "essdee_yrp.cutting.web_workspace.remove_cutting_plan_link",
		"on_submit": [
			"essdee_yrp.secondary_uom.ledger.post_on_submit",
			"essdee_yrp.fabric_grn.on_submit",
			"essdee_yrp.fabric_tracking.on_grn_submit",
			"essdee_yrp.finishing.grn.on_submit",
			"essdee_yrp.cutting.movement.on_submit",
			"essdee_yrp.work_order_piece_tracking.on_goods_received_note_submit",
			"essdee_yrp.time_and_action.work_order_dates.on_goods_received_note_submit",
			"essdee_yrp.essdee_yrp.doctype.sd_yrp_grn_rework_item.sd_yrp_grn_rework_item.sync_grn_rework",
		],
		"on_cancel": [
			"essdee_yrp.secondary_uom.ledger.cancel_on_cancel",
			"essdee_yrp.fabric_grn.on_cancel",
			"essdee_yrp.fabric_tracking.on_grn_cancel",
			"essdee_yrp.finishing.grn.on_cancel",
			"essdee_yrp.cutting.movement.on_cancel",
			"essdee_yrp.work_order_piece_tracking.on_goods_received_note_cancel",
			"essdee_yrp.time_and_action.work_order_dates.on_goods_received_note_cancel",
			"essdee_yrp.essdee_yrp.doctype.sd_yrp_grn_rework_item.sd_yrp_grn_rework_item.on_grn_cancel",
		],
	},
	# A Stock Entry created by the cross-bench GRN transfer (source_grn set) may be
	# cancelled ONLY by the mrp GRN-cancel flow (cancel_grn_transfer sets
	# doc.flags.from_grn_transfer). Blocks every other cancel path server-side so the
	# UI hide (public/js/stock_entry_transfer_cancel_guard.js) cannot be bypassed.
	"YRP Stock Entry": {
		"before_insert": "essdee_yrp.secondary_uom.ledger.set_linked_secondary_quantities",
		"before_print": "essdee_yrp.print_helpers.prepare_print_document",
		"onload": "essdee_yrp.stock_entry_hooks.onload",
		"before_validate": [
			"essdee_yrp.packing_hooks.set_stock_entry_includes_packing",
			"essdee_yrp.stock_entry_hooks.before_validate",
		],
		"validate": "essdee_yrp.stock_entry_hooks.validate",
		"before_submit": "essdee_yrp.stock_entry_hooks.before_submit",
		"on_submit": [
			"essdee_yrp.secondary_uom.ledger.post_on_submit",
			"essdee_yrp.stock_entry_hooks.on_submit",
		],
		"before_cancel": [
			"essdee_yrp.api.stock_transfer.guard_transfer_se_cancel",
			"essdee_yrp.cutting.movement.before_cancel",
			"essdee_yrp.cutting.web_workspace.add_cutting_plan_link_exemption",
		],
		"on_trash": "essdee_yrp.cutting.web_workspace.remove_cutting_plan_link",
		"on_cancel": [
			"essdee_yrp.secondary_uom.ledger.cancel_on_cancel",
			"essdee_yrp.stock_entry_hooks.on_cancel",
		],
	},
	"YRP Stock Reconciliation": {
		"onload": "essdee_yrp.stock_reconciliation_hooks.onload",
		"before_cancel": "essdee_yrp.cutting.web_workspace.add_cutting_plan_link_exemption",
		"on_trash": "essdee_yrp.cutting.web_workspace.remove_cutting_plan_link",
		"on_submit": "essdee_yrp.secondary_uom.ledger.post_on_submit",
		"on_cancel": "essdee_yrp.secondary_uom.ledger.cancel_on_cancel",
	},
	"YRP Stock Update": {
		"onload": "essdee_yrp.secondary_uom.editor.set_onload_secondary_quantities",
		"before_cancel": "essdee_yrp.cutting.web_workspace.add_cutting_plan_link_exemption",
		"on_trash": "essdee_yrp.cutting.web_workspace.remove_cutting_plan_link",
		"on_submit": "essdee_yrp.secondary_uom.ledger.post_on_submit",
		"on_cancel": "essdee_yrp.secondary_uom.ledger.cancel_on_cancel",
	},
	"SD YRP Lot Transfer": {
		"before_cancel": "essdee_yrp.cutting.web_workspace.add_cutting_plan_link_exemption",
		"on_trash": "essdee_yrp.cutting.web_workspace.remove_cutting_plan_link",
		"on_submit": [
			"essdee_yrp.finishing.old_lot.on_lot_transfer_submit",
			"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_bulk_lay_sheets.sd_yrp_cutting_bulk_lay_sheets.refresh_linked_bulk_status",
		],
		"on_cancel": [
			"essdee_yrp.finishing.old_lot.on_lot_transfer_cancel",
			"essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_bulk_lay_sheets.sd_yrp_cutting_bulk_lay_sheets.refresh_linked_bulk_status",
		],
	},
}

# JSON fields that store stock-dimension values by name (see yrp.stock.dimension_rename).
stock_dimension_json_fields = {
	"SD YRP GRN Deliverable": ["stock_dimensions"],
	"SD YRP Lot Transfer Item": ["stock_dimensions"],
	"SD YRP Finishing Plan Dispatch": ["finishing_items", "dispatch_colour_details"],
	"YRP Goods Received Note": ["items_json"],
}

stock_dimension_keyed_json_fields = {
	"received_type": {
		"SD YRP Finishing Plan Detail": ["received_type_json"],
		"YRP Goods Received Note": ["items_json"],
	},
}

# Scheduled Tasks
# ---------------

scheduler_events = {
	"cron": {
		"0 0 * * *": [
			"essdee_yrp.finishing.closure.auto_close_audited_finishing_plans_after_30_days"
		],
	},
	# 	"all": [
	# 		"essdee_yrp.tasks.all"
	# 	],
	# 	"daily": [
	# 		"essdee_yrp.tasks.daily"
	# 	],
	# 	"hourly": [
	# 		"essdee_yrp.tasks.hourly"
	# 	],
	# 	"weekly": [
	# 		"essdee_yrp.tasks.weekly"
	# 	],
	# 	"monthly": [
	# 		"essdee_yrp.tasks.monthly"
	# 	],
}

# Testing
# -------

# before_tests = "essdee_yrp.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
extend_doctype_class = {
	"Item": [
		"essdee_yrp.overrides.item.EssdeeItemMixin",
		"essdee_yrp.secondary_uom.item.SecondaryUOMItemMixin",
	],
	"YRP Item Master Template": "essdee_yrp.secondary_uom.item.SecondaryUOMItemMasterTemplateMixin",
	"YRP Stock Entry": "essdee_yrp.secondary_uom.editor.SecondaryQuantitiesEditorMixin",
	"YRP Stock Update": "essdee_yrp.secondary_uom.editor.SecondaryQuantitiesEditorMixin",
	"YRP Stock Reconciliation": "essdee_yrp.secondary_uom.editor.SecondaryQuantitiesEditorMixin",
	"Purchase Order": "essdee_yrp.secondary_uom.editor.SecondaryQuantitiesEditorMixin",
	"YRP Work Order": "essdee_yrp.secondary_uom.editor.SecondaryQuantitiesEditorMixin",
	"YRP Work Order Correction": "essdee_yrp.secondary_uom.editor.SecondaryQuantitiesEditorMixin",
	"YRP Delivery Challan": "essdee_yrp.secondary_uom.editor.SecondaryQuantitiesEditorMixin",
	"YRP Goods Received Note": "essdee_yrp.secondary_uom.editor.SecondaryQuantitiesEditorMixin",
	"YRP Delivery Challan Item": "essdee_yrp.secondary_uom.rule.SecondaryQuantitiesRow",
	"YRP Goods Received Note Item": "essdee_yrp.secondary_uom.rule.SecondaryQuantitiesRow",
	"YRP Stock Entry Detail": "essdee_yrp.secondary_uom.rule.SecondaryQuantitiesRow",
	"YRP Stock Reconciliation Item": "essdee_yrp.secondary_uom.rule.SecondaryQuantitiesRow",
	"YRP Stock Update Detail": "essdee_yrp.secondary_uom.rule.SecondaryQuantitiesRow",
}

# Base YRP owns ordinary GRNs. This subclass activates only the Essdee
# Finishing return transaction (is_return), including its two-warehouse stock
# movement and Work Order Deliverable reversal.
override_doctype_class = {
	"YRP Bill Tracking": "essdee_yrp.overrides.bill_tracking.EssdeeYRPBillTracking",
	"YRP Delivery Challan": "essdee_yrp.overrides.delivery_challan.EssdeeDeliveryChallan",
	"YRP Goods Received Note": "essdee_yrp.overrides.goods_received_note.EssdeeGoodsReceivedNote",
	"YRP Item Production Detail": "essdee_yrp.overrides.item_production_detail.EssdeeItemProductionDetail",
	"YRP Process Cost": "essdee_yrp.overrides.process_cost.EssdeeProcessCost",
	"YRP Purchase Invoice": "essdee_yrp.overrides.purchase_invoice.EssdeePurchaseInvoice",
	"YRP Work Order": "essdee_yrp.overrides.work_order.EssdeeWorkOrder",
	"YRP Work Station": "essdee_yrp.overrides.work_station.EssdeeWorkStation",
}

# Overriding Methods
# ------------------------------
#
override_whitelisted_methods = {
	"yrp.yrp.doctype.yrp_bill_tracking.yrp_bill_tracking.cancel_vendor_bill": "essdee_yrp.overrides.bill_tracking.cancel_vendor_bill",
	# ERP's existing PI hooks call the production_api-era Bill Tracking routes.
	# Keep those stable while adapting their ERP PI name to F16's local PI Link.
	"production_api.production_api.doctype.vendor_bill_tracking.vendor_bill_tracking.close_vendor_bill": "essdee_yrp.erp_purchase_invoice.close_bill_tracking_from_erp",
	"production_api.production_api.doctype.vendor_bill_tracking.vendor_bill_tracking.revert_purchase_invoice_link": "essdee_yrp.erp_purchase_invoice.revert_bill_tracking_from_erp",
	# Work Order bills are edited as finished-piece process rows while their
	# hidden base rows preserve the exact physical GRN valuation lineage.
	"yrp.yrp.doctype.yrp_purchase_invoice.yrp_purchase_invoice.fetch_grn_details": "essdee_yrp.purchase_invoice.fetch_grn_details",
	# Base intentionally offers zero-pending Work Order rows for excess DCs, but
	# its grouped editor also uses pending as the input maximum. The Essdee
	# adapter removes only that zero maximum while retaining server authority.
	"yrp.yrp.doctype.yrp_delivery_challan.yrp_delivery_challan.get_work_order_defaults": "essdee_yrp.work_order_actions.get_delivery_challan_defaults",
	# Base YRP's Desk button calls this path. Route it through the
	# Essdee-owned close implementation so Desk and /web use one stock contract.
	"yrp.yrp.doctype.yrp_work_order.yrp_work_order.update_stock": "essdee_yrp.work_order_close.close_work_order",
	# Internal-unit GRNs live in Transit Warehouse until Complete Transfer;
	# inspection must classify the bin that actually holds the stock.
	"yrp.yrp.doctype.yrp_inspection_entry.yrp_inspection_entry.get_initial_payload": "essdee_yrp.overrides.inspection_entry.get_initial_payload",
	# Reclassifying exact cloth receipts must update their Lot projections under
	# the same Lot -> source GRN -> Inspection lock order as normal execution.
	"yrp.yrp.doctype.yrp_inspection_entry.yrp_inspection_entry.convert_stock": "essdee_yrp.overrides.inspection_entry.convert_stock",
	# Migrated garment receivables may have one saved row_index per size.
	# Normalize copied GRN defaults so the editable matrix renders one logical
	# SKU row with all sizes, without rewriting the Work Order source rows.
	"yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note.get_work_order_defaults": "essdee_yrp.overrides.goods_received_note.get_work_order_defaults",
	# Base's generic attribute callback runs alongside the Essdee Desk handler.
	# Route it here so an item-only response cannot race the Lot/IPD response.
	"yrp.yrp.doctype.yrp_process_cost.yrp_process_cost.get_pc_attribute_values": "essdee_yrp.process_cost.get_pc_attribute_values",
	# The generic popup already subtracts inspection and prior Work Order
	# consumption. Also subtract Essdee's direct Rework Details conversions.
	"yrp.yrp.doctype.yrp_work_order.yrp_work_order.get_rework_source_rows": "essdee_yrp.rework_work_order.get_rework_source_rows",
	"yrp.yrp.doctype.yrp_purchase_invoice.yrp_purchase_invoice.approve_invoice": "essdee_yrp.overrides.purchase_invoice_api.approve_invoice",
	"yrp.yrp.doctype.yrp_purchase_invoice.yrp_purchase_invoice.check_all_wo_closed": "essdee_yrp.overrides.purchase_invoice_api.check_all_wo_closed",
	"yrp.yrp.doctype.yrp_bill_tracking.yrp_bill_tracking.assign_vendor_bill": "essdee_yrp.overrides.bill_tracking.assign_vendor_bill",
	"yrp.yrp.doctype.yrp_bill_tracking.yrp_bill_tracking.bulk_assign_bills": "essdee_yrp.overrides.bill_tracking.bulk_assign_bills",
	"yrp.yrp.doctype.yrp_bill_tracking.yrp_bill_tracking.make_bill_received_acknowledgement": "essdee_yrp.overrides.bill_tracking.make_bill_received_acknowledgement",
	"yrp.yrp.doctype.yrp_purchase_invoice.yrp_purchase_invoice.get_eligible_grns": "essdee_yrp.purchase_invoice.get_eligible_grns",
	"yrp.yrp.doctype.yrp_item.yrp_item.get_attribute_details": "essdee_yrp.secondary_uom.item.get_attribute_details",
	"yrp.yrp_stock.doctype.yrp_stock_entry.yrp_stock_entry.make_stock_in_entry": "essdee_yrp.secondary_uom.editor.make_stock_in_entry",
	"yrp.yrp.doctype.yrp_goods_received_note.yrp_goods_received_note.get_purchase_order_defaults": "essdee_yrp.secondary_uom.editor.get_purchase_order_defaults",
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "essdee_yrp.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# Vouchers mark their own secondary ledger entries cancelled; those entries never block a cancel.
ignore_links_on_delete = ["YRP Secondary Stock Ledger Entry"]

# Request Events
# ----------------
# before_request = ["essdee_yrp.utils.before_request"]
# after_request = ["essdee_yrp.utils.after_request"]

# Job Events
# ----------
# before_job = ["essdee_yrp.utils.before_job"]
# after_job = ["essdee_yrp.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"essdee_yrp.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

# Scoped attribute-value Link normalization for internal document writes.
extend_doctype_class = globals().get("extend_doctype_class", {})
for _attribute_link_doctype in [
	"SD YRP Box Sticker Print",
	"SD YRP Box Sticker Print Detail",
	"SD YRP Cut Bundle Movement Ledger",
	"SD YRP Cut Panel Item",
	"SD YRP Cutting LaySheet",
	"SD YRP Cutting LaySheet Accessory Detail",
	"SD YRP Cutting LaySheet Bundle",
	"SD YRP Cutting LaySheet Detail",
	"SD YRP Cutting Marker",
	"SD YRP Cutting Marker Part",
	"SD YRP Cutting Marker Ratio",
	"SD YRP Cutting Order Cloth Detail",
	"SD YRP Cutting Order Colour Value",
	"SD YRP Cutting Order Detail",
	"SD YRP Cutting Order Panel Detail",
	"SD YRP Cutting Plan",
	"SD YRP Cutting Plan Cloth Detail",
	"SD YRP FG Item Master",
	"SD YRP FG Item Size",
	"SD YRP FG Item Size Range",
	"SD YRP FG Item Size Type",
	"SD YRP FG Item Size Type Detail",
	"SD YRP IPD Colour Yarn Ratio",
	"SD YRP IPD Compacting",
	"SD YRP IPD Compacting Details",
	"SD YRP IPD Compacting Dia Detail",
	"SD YRP IPD Compacting Reference",
	"SD YRP IPD Dyeing Colour Detail",
	"SD YRP IPD Fabric Route",
	"SD YRP IPD Knitting Dia Detail",
	"SD YRP IPD Settings",
	"SD YRP Item Production Detail Packing Attribute Detail",
	"SD YRP Item Production Detail Packing Size Detail",
	"SD YRP Item Production Detail Set Item Combination",
	"SD YRP Lot",
	"SD YRP Lot Fabric Colour Program",
	"SD YRP Lot Fabric Program",
	"SD YRP Lot Fabric Requirement",
	"SD YRP Lot Fabric Step Ledger",
	"SD YRP Lot Planned Qty",
	"SD YRP Lot Template",
	"SD YRP PPO Lot Price Detail",
	"SD YRP Product",
	"SD YRP Product Release",
	"SD YRP Stiching Item Detail",
]:
	_existing_mixins = extend_doctype_class.get(_attribute_link_doctype, [])
	if isinstance(_existing_mixins, str):
		_existing_mixins = [_existing_mixins]
	extend_doctype_class[_attribute_link_doctype] = [
		*_existing_mixins,
		"yrp.attribute_links.AttributeLinkStorageMixin",
	]

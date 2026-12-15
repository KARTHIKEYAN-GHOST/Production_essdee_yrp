import frappe


def execute():
	"""Drop the close's entered Secondary Qty; a close now takes the Work Order's own leftover."""
	frappe.db.delete("Custom Field", {"name": "YRP Work Order-sd_close_secondary_quantities"})
	frappe.clear_cache(doctype="YRP Work Order")

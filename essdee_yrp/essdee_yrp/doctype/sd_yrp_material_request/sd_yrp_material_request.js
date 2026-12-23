// Copyright (c) 2026, Essdee and contributors
// For license information, please see license.txt

frappe.ui.form.on("SD YRP Material Request", {
	refresh(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.against === "YRP Work Order" && frm.doc.against_id) {
			frm.add_custom_button(__("Create Delivery Challan"), () => {
				frappe.new_doc("YRP Delivery Challan", {
					work_order: frm.doc.against_id,
					material_request: frm.doc.name,
				});
			});
		}
	},
	against(frm) {
		if (frm.doc.docstatus !== 0) return;
		frm.set_value("against_id", "");
	},
	against_id(frm) {
		if (frm.doc.docstatus !== 0 || frm.doc.against !== "YRP Work Order" || !frm.doc.against_id) return;
		frappe.call({
			method: "essdee_yrp.fabric_store.documents.material_request.get_material_request_defaults",
			args: { against: frm.doc.against, against_id: frm.doc.against_id },
			callback(r) {
				const data = r.message || {};
				frm.clear_table("items");
				for (const item of data.items || []) {
					if ((item.requested_qty || 0) > 0) {
						frm.add_child("items", {
							item_variant: item.item_variant,
							lot: item.lot,
							uom: item.uom,
							pending_qty: item.pending_qty,
							requested_qty: item.requested_qty,
							ref_docname: item.ref_docname,
							set_combination: item.set_combination,
						});
					}
				}
				frm.refresh_field("items");
			},
		});
	},
});

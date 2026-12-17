frappe.ui.form.on("YRP Stock Reconciliation", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1) return;
		frm.add_custom_button(__("View Secondary Ledger"), () => {
			frappe.set_route("List", "YRP Secondary Stock Ledger Entry", {
				voucher_type: frm.doctype,
				voucher_no: frm.doc.name,
			});
		});
	},
});

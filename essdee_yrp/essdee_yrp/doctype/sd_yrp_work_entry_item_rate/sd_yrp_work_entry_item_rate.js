// Copyright (c) 2026, anas@essdee.fit and contributors
// For license information, please see license.txt

frappe.ui.form.on("SD YRP Work Entry Item Rate", {
	refresh(frm) {
		if (frm.is_new()) return;

		const isLocked = frm.doc.status === "Approved" || frm.doc.status === "Expired";
		if (isLocked) {
			frm.set_read_only();
			frm.disable_save();

			frm.add_custom_button(__("Duplicate"), () => {
				frappe.new_doc("SD YRP Work Entry Item Rate", {
					item: frm.doc.item,
					operation: frm.doc.operation,
					uom: frm.doc.uom || "Pcs",
					rate: frm.doc.rate,
					note: frm.doc.note || "",
					status: "Pending",
				});
			});
		}

		const canManage = frappe.user.has_role(["System Manager", "HR Manager", "Factory Manager"]);
		if (frm.doc.status === "Approved" && canManage) {
			frm.add_custom_button(__("Expire"), () => {
				frappe.call({
					method: "essdee_yrp.hr.work_entry.expire_rate",
					args: { name: frm.doc.name },
					freeze: true,
					callback: (r) => {
						if (!r.exc) frm.reload_doc();
					},
				});
			});
		}
	},
});

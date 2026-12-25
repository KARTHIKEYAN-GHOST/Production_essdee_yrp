// Copyright (c) 2026, Essdee and contributors
// For license information, please see license.txt

function set_employee_query(frm) {
	frm.set_query("employee", () => ({
		filters: { status: "Active" },
	}));
}

frappe.ui.form.on("SD YRP Cutter", {
	setup(frm) {
		set_employee_query(frm);
	},

	refresh(frm) {
		set_employee_query(frm);
	},

	employee(frm) {
		if (!frm.doc.employee) {
			frm.set_value("employee_name", "");
			return;
		}
		const selected_employee = frm.doc.employee;
		frappe.db.get_value("Employee", selected_employee, "employee_name").then((res) => {
			if (frm.doc.employee !== selected_employee) {
				return;
			}
			const data = (res && res.message) || {};
			frm.set_value("employee_name", data.employee_name || "");
		});
	},
});

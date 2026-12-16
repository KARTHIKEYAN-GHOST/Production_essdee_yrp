const CANCEL_PENDING_STATUS = "Pending Approval";
const CANCEL_APPROVED_STATUS = "Cancel Request Approved";
const CANCEL_REQUESTABLE_STATUSES = ["Open", "Assigned", "Reopen", "Amended"];
const ASSIGNABLE_DEPARTMENTS_QUERY = "essdee_yrp.overrides.bill_tracking.get_assignable_departments";

frappe.ui.form.on("YRP Bill Tracking", {
	async refresh(frm) {
		if (frm.is_new() || frm.doc.docstatus !== 1) return;

		frm.remove_custom_button(__("Cancel"));
		configure_assign_action(frm);
		const permissions = await frappe.xcall(
			"yrp.yrp.doctype.yrp_bill_tracking.yrp_bill_tracking.get_role_permissions"
		);
		if (is_cancellation_status(frm.doc.form_status)) {
			remove_conflicting_actions(frm);
		} else {
			configure_purchase_invoice_actions(frm, permissions);
		}
		configure_cancellation_action(frm, permissions);
	},
	async supplier(frm) {
		// The base form re-triggers supplier on refresh; only fill after a user change.
		if (frm.doc.docstatus !== 0 || !frm.doc.supplier || !frm.is_dirty()) return;
		const supplier = frm.doc.supplier;
		const department = await frappe.xcall(
			"essdee_yrp.overrides.bill_tracking.get_previous_bill_department",
			{ supplier, exclude_name: frm.is_new() ? null : frm.doc.name }
		);
		if (department && frm.doc.supplier === supplier) frm.set_value("department", department);
	},
});

function is_cancellation_status(status) {
	return [CANCEL_PENDING_STATUS, CANCEL_APPROVED_STATUS].includes(status);
}

function configure_assign_action(frm) {
	frm.remove_custom_button(__("Assign"));
	if (["Closed", "Cancelled"].includes(frm.doc.form_status) || is_cancellation_status(frm.doc.form_status)) {
		return;
	}
	frm.add_custom_button(__("Assign"), () => show_assign_dialog(frm));
}

function show_assign_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Assign Bill"),
		fields: [
			{
				label: "Assigned To",
				fieldname: "assigned_to",
				fieldtype: "Link",
				options: "Department",
				reqd: 1,
				get_query: () => ({
					query: ASSIGNABLE_DEPARTMENTS_QUERY,
				}),
			},
			{ label: "Remarks", fieldname: "remarks", fieldtype: "Small Text" },
		],
		primary_action_label: __("Submit"),
		primary_action: (values) => {
			frappe.call({
				method: "yrp.yrp.doctype.yrp_bill_tracking.yrp_bill_tracking.assign_vendor_bill",
				args: { name: frm.doc.name, assigned_to: values.assigned_to, remarks: values.remarks },
				freeze: true,
				freeze_msg: __("Assigning Document"),
				callback: () => {
					dialog.hide();
					frm.reload_doc();
				},
			});
		},
	});
	dialog.show();
}

function remove_conflicting_actions(frm) {
	for (const label of [
		"Assign",
		"Create ERP Purchase Invoice",
		"Create YRP Purchase Invoice",
		"Bill Received",
	]) {
		frm.remove_custom_button(__(label));
	}
}

function configure_purchase_invoice_actions(frm, permissions) {
	const has_yrp_invoice = Boolean(frm.doc.purchase_invoice);
	const has_erp_invoice = Boolean(frm.doc.erp_purchase_invoice);
	frm.remove_custom_button(__("Create ERP Purchase Invoice"));

	if (!has_yrp_invoice && !has_erp_invoice && permissions.can_create_invoice) {
		if (frappe.model.can_create("Purchase Invoice")) {
			frm.add_custom_button(__("Create ERP Purchase Invoice"), async () => {
				const defaults = await frappe.xcall(
					"essdee_yrp.erp_purchase_invoice.get_bill_tracking_invoice_defaults",
					{ name: frm.doc.name }
				);
				return frappe.new_doc("Purchase Invoice", {}, (invoice) => Object.assign(invoice, defaults));
			});
		}
		frm.add_custom_button(__("Create YRP Purchase Invoice"), () => {
			const invoice = frappe.model.get_new_doc("YRP Purchase Invoice");
			invoice.supplier = frm.doc.supplier;
			invoice.billing_supplier = frm.doc.supplier;
			invoice.bill_date = frm.doc.bill_date;
			invoice.bill_no = frm.doc.bill_no;
			invoice.bill_tracking = frm.doc.name;
			frappe.set_route("Form", invoice.doctype, invoice.name);
		});
	}

	if (has_yrp_invoice) {
		frm.add_custom_button(__("Show YRP Purchase Invoice"), () => {
			frappe.set_route("Form", "YRP Purchase Invoice", frm.doc.purchase_invoice);
		});
	}
}

function configure_cancellation_action(frm, permissions) {
	if (frm.doc.purchase_invoice || frm.doc.erp_purchase_invoice) return;

	if (CANCEL_REQUESTABLE_STATUSES.includes(frm.doc.form_status) && permissions.can_request_cancel) {
		frm.add_custom_button(__("Request for Cancel"), () => {
			call_cancel_transition(
				frm,
				"request_bill_cancellation",
				__("Request cancellation approval for this YRP Bill Tracking?")
			);
		});
		return;
	}

	if (frm.doc.form_status === CANCEL_PENDING_STATUS && permissions.can_approve_cancel) {
		frm.add_custom_button(__("Approve Cancel Request"), () => {
			call_cancel_transition(
				frm,
				"approve_bill_cancellation",
				__("Approve the cancellation request for this YRP Bill Tracking?")
			);
		});
		return;
	}

	if (frm.doc.form_status === CANCEL_APPROVED_STATUS && permissions.can_request_cancel) {
		frm.add_custom_button(__("Cancel"), () => show_cancel_dialog(frm));
	}
}

function call_cancel_transition(frm, method, confirmation) {
	frappe.confirm(confirmation, () => {
		frappe.call({
			method: `essdee_yrp.overrides.bill_tracking.${method}`,
			args: { name: frm.doc.name },
			freeze: true,
			callback: () => frm.reload_doc(),
		});
	});
}

function show_cancel_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Cancel Bill"),
		fields: [
			{ label: "Cancel Reason", fieldname: "cancel_reason", fieldtype: "Small Text", reqd: 1 },
		],
		primary_action_label: __("Confirm"),
		primary_action: (values) => {
			frappe.call({
				method: "essdee_yrp.overrides.bill_tracking.cancel_vendor_bill",
				args: { name: frm.doc.name, cancel_reason: values.cancel_reason },
				freeze: true,
				freeze_msg: __("Cancelling Document"),
				callback: () => {
					dialog.hide();
					frm.reload_doc();
				},
			});
		},
	});
	dialog.show();
}

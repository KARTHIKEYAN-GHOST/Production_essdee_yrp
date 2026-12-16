frappe.listview_settings["YRP Bill Tracking"] = frappe.listview_settings["YRP Bill Tracking"] || {};

(() => {
	const ASSIGNABLE_DEPARTMENTS_QUERY = "essdee_yrp.overrides.bill_tracking.get_assignable_departments";
	const settings = frappe.listview_settings["YRP Bill Tracking"];
	const base_onload = settings.onload;

	function show_bulk_assign_dialog(listview) {
		const dialog = new frappe.ui.Dialog({
			title: __("Bulk Assignment"),
			fields: [
				{
					label: "Assign To",
					fieldname: "assign_to",
					fieldtype: "Link",
					options: "Department",
					reqd: 1,
					get_query: () => ({
						query: ASSIGNABLE_DEPARTMENTS_QUERY,
					}),
				},
				{
					label: "Remarks",
					fieldname: "remarks",
					fieldtype: "Small Text",
				},
			],
			primary_action_label: __("Assign All"),
			primary_action: (values) => {
				dialog.hide();
				frappe.call({
					method: "yrp.yrp.doctype.yrp_bill_tracking.yrp_bill_tracking.bulk_assign_bills",
					args: {
						assign_to: values.assign_to,
						selected_docs: listview.get_checked_items(),
						remarks: values.remarks,
					},
					freeze: true,
					freeze_msg: __("Bulk Assigning Bills"),
					callback: () => {
						listview.refresh();
					},
				});
			},
		});
		dialog.show();
	}

	settings.onload = function (listview) {
		listview.page.add_action_item(__("Bulk Assign"), () => show_bulk_assign_dialog(listview));
		base_onload?.call(this, listview);
	};
})();

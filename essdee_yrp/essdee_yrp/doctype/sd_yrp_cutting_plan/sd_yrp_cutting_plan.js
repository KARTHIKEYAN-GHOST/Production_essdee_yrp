// Copyright (c) 2024, Essdee and contributors
// For license information, please see license.txt

frappe.ui.form.on("SD YRP Cutting Plan", {
    setup(frm) {
        frm.set_query('work_order', (doc) => {
            return {
                filters: {
                    "lot": doc.lot,
                    "docstatus": 1,
                }
            }
        })
    },
    refresh(frm) {
        frm.cut_plan_items = new frappe.production.ui.CutPlanItems(frm.fields_dict['items_html'].wrapper)
        if (frm.is_new()) {
			// CutPlanItems has already mounted into items_html above. Clearing that
			// wrapper here detached the live Vue app, so a Work Order-created plan
			// fetched rows successfully but rendered an empty form.
            ["completed_items_html", "incompleted_items_html", "accessory_html", "cloths_html"]
                .forEach(field => $(frm.fields_dict[field].wrapper).html(""));
			if (frm.doc.lot && !frm._initial_lot_items_loaded) {
				frm._initial_lot_items_loaded = true
				setTimeout(() => frm.trigger("lot"), 0)
			}
        }
        else {
            const has_laysheets = Boolean(frm.doc.__onload && frm.doc.__onload.has_laysheets)
            frm.set_df_property("cutting_location", "read_only", has_laysheets)
            frm.set_df_property("is_manual_entry", "read_only", has_laysheets)
            if (frm.doc.__onload && frm.doc.__onload.item_details) {
                frm.cut_plan_items.load_data(frm.doc.__onload.item_details, 0)
            }
            else {
                frm.cut_plan_items.load_data([], 0)
            }
            frm.completed_items = new frappe.production.ui.CuttingCompletionDetail(frm.fields_dict['completed_items_html'].wrapper)
            frm.completed_items.load_data(frm.doc.completed_items_json, 1)

            frm.incompleted_items = new frappe.production.ui.CuttingIncompletionDetail(frm.fields_dict['incompleted_items_html'].wrapper)
            frm.incompleted_items.load_data(frm.doc.incomplete_items_json)

            frm.cut_plan_cloth_items = new frappe.production.ui.CutPlanClothItems(frm.fields_dict['cloths_html'].wrapper)

            if (frm.doc.__onload && frm.doc.__onload.item_cloth_details) {
                frm.cut_plan_cloth_items.load_data(frm.doc.__onload.item_cloth_details, "cloth")
            }
            else {
                frm.cut_plan_cloth_items.load_data([], "cloth")
            }

            frm.cut_plan_accessory_items = new frappe.production.ui.CutPlanClothItems(frm.fields_dict['accessory_html'].wrapper)
            if (frm.doc.__onload && frm.doc.__onload.item_accessory_details) {
                frm.cut_plan_accessory_items.load_data(frm.doc.__onload.item_accessory_details, "accessory")
            }
            else {
                frm.cut_plan_accessory_items.load_data([], "accessory")
            }
            frm.add_custom_button("Generate", function () {
                if (frm.is_dirty()) {
                    return;
                }
                frappe.call({
                    method: "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.get_cloth1",
                    args: {
                        cutting_plan: frm.doc.name,
                    },
                    freeze: true,
                    freeze_message: "Generating Cloths",
                    callback: function () {
                        frm.reload_doc()
                    }
                })
            })
            frm.add_custom_button("Fetch Received Cloth", () => {
                frappe.call({
                    method: "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.fetch_received_cloth",
                    args: {
                        docname: frm.doc.name,
                    },
                    freeze: true,
                    freeze_message: "Fetching Cloth",
                    callback: function () {
                        frm.reload_doc()
                    }
                })
            }, "Fetch and Calculate")
            frm.add_custom_button("Calculate LaySheets", function () {
                if (frm.is_dirty()) {
                    return;
                }
                frappe.call({
                    method: "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.calculate_laysheets",
                    args: {
                        cutting_plan: frm.doc.name,
                    },
                })
            }, "Fetch and Calculate")

            frm.add_custom_button("Get Completed", () => {
                let d = new frappe.ui.Dialog({
                    size: "large",
                    fields: [
                        { fieldname: "pop_up_html", fieldtype: "HTML" },
                        { fieldname: "output_html", fieldtype: "HTML" },
                    ],
                    primary_action_label: "Copy",
                    async primary_action() {
                        try {
                            await frappe.production.utils.copyElementAsImage(d.fields_dict.pop_up_html.wrapper);
                            frappe.show_alert({ message: "Copied to clipboard", indicator: "green" });
                        } catch (error) {
                            frappe.show_alert({ message: "Copy failed", indicator: "red" });
                        }
                    },
                });
                frm.completed_popup = new frappe.production.ui.CuttingCompletionDetail(d.fields_dict.pop_up_html.wrapper);
                frm.completed_popup.load_data(frm.doc.completed_items_json, 3);
                d.show();
            }, "Get or Update Completed");

            frm.add_custom_button("Update Completed", () => {
                let d = new frappe.ui.Dialog({
                    size: "extra-large",
                    fields: [
                        {
                            "fieldname": "update_pop_up_html",
                            "fieldtype": "HTML",
                        }
                    ],
                    primary_action_label: "Submit",
                    primary_action() {
                        frm.dirty()
                        let items = frm.update_completed.get_items()
                        frm.set_value("completed_items_json", JSON.parse(JSON.stringify(items.json_data[0])))
                        d.hide()
                    }
                })
                frm.update_completed = new frappe.production.ui.CuttingCompletionDetail(d.fields_dict.update_pop_up_html.wrapper)
                frm.update_completed.load_data(frm.doc.completed_items_json, 2)
                d.show()
            }, "Get or Update Completed")

            frm.add_custom_button("Update Recut", () => {
                let d = new frappe.ui.Dialog({
                    title: "Add Recut Fabric Details",
                    size: "extra-large",
                    fields: [
                        {
                            "fieldname": "recut_pop_up_html",
                            "fieldtype": "HTML",
                        }
                    ],
                    primary_action_label: "Create Recut",
                    primary_action() {
                        let items = frm.recut_details.get_items()
                        frappe.call({
                            method: "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.create_recut_print_panel",
                            args: {
                                cutting_plan: frm.doc.name,
                                type: "Recut",
                                item_details: items
                            },
                            freeze: true,
                            freeze_message: "Creating Recut",
                        })
                        d.hide()
                    }
                })
                frm.recut_details = new frappe.production.ui.RecutPrintPanelDetail(d.fields_dict.recut_pop_up_html.wrapper)
                d.show()
            }, "SD YRP Recut and Print Panel")
            frm.add_custom_button("Update Print Panel", () => {
                let d = new frappe.ui.Dialog({
                    title: "Add Print Panel Details",
                    size: "extra-large",
                    fields: [
                        {
                            "fieldname": "print_panel_pop_up_html",
                            "fieldtype": "HTML",
                        }
                    ],
                    primary_action_label: "Create Print Panel",
                    primary_action() {
                        let items = frm.print_details.get_items()
                        frappe.call({
                            method: "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.create_recut_print_panel",
                            args: {
                                cutting_plan: frm.doc.name,
                                type: "Print Panel",
                                item_details: items
                            },
                            freeze: true,
                            freeze_message: "Creating Print Panel",
                        })
                        d.hide()
                    }
                })
                frm.print_details = new frappe.production.ui.RecutPrintPanelDetail(d.fields_dict.print_panel_pop_up_html.wrapper)
                frm.print_details.load_data()
                d.show()
            }, "SD YRP Recut and Print Panel")
            if (frm.doc.work_order) {
                frappe.call({
                    method: "essdee_yrp.api.work_order.fetch_summary_details",
                    args: {
                        doc_name: frm.doc.work_order,
                        production_detail: frm.doc.production_detail,
                    },
                    callback: function (r) {
                        $(frm.fields_dict['planned_details_html'].wrapper).html("")
                        if (r.message.work_order_docstatus == 2) {
                            $(frm.fields_dict['planned_details_html'].wrapper).html(
                                `<div class="alert alert-danger" role="alert">
                                    ${__("Work Order {0} is cancelled — planned quantities are not applicable", [frm.doc.work_order])}
                                </div>`
                            )
                            return
                        }
                        frm.summary = new frappe.production.ui.WOSummary(frm.fields_dict["planned_details_html"].wrapper);
                        frm.summary.load_data(r.message.item_detail, r.message.deliverables)
                    }
                })
            }
        }
        add_change_approval_grammage_button(frm)
		add_lot_transfer_button(frm)
		add_verify_button(frm)
		if (!frm.is_new()) {
			frm.print_panel_summary = new frappe.production.ui.RecutPrintPanelView(frm.fields_dict['print_panel_html'].wrapper)
			frm.print_panel_summary.load_data('Print Panel')
			frm.recut_summary = new frappe.production.ui.RecutPrintPanelView(frm.fields_dict['recut_fabric_html'].wrapper)
			frm.recut_summary.load_data('Recut')
		} else {
			$(frm.fields_dict['print_panel_html'].wrapper).empty()
			$(frm.fields_dict['recut_fabric_html'].wrapper).empty()
		}
		remove_cancelled_cutting_plan_actions(frm)
    },
    validate(frm) {
        let items = frm.cut_plan_items.get_items()
        frm.doc['item_details'] = JSON.stringify(items)

        if (frm.cut_plan_cloth_items) {
            let cloth_items = frm.cut_plan_cloth_items.get_items()
            frm.doc['item_cloth_details'] = JSON.stringify(cloth_items)
        }
        if (frm.cut_plan_accessory_items) {
            let accessory_items = frm.cut_plan_accessory_items.get_items()
            frm.doc['item_accessory_details'] = JSON.stringify(accessory_items)
        }
    },
    lot(frm) {
        if (frm.doc.lot) {
            frappe.call({
                method: "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.get_items",
                args: {
                    lot: frm.doc.lot,
                },
                callback: function (r) {
                    frm.cut_plan_items.load_data(r.message)
                }
            })
        }
    },
    generate_report(frm) {
        frappe.call({
            method: "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.get_cutting_plan_laysheets_report",
            args: {
                cutting_plan: frm.doc.name,
                production_detail: frm.doc.production_detail,
            }
        })
    }
});

function add_lot_transfer_button(frm) {
	if (frm.is_new() || frm.doc.docstatus !== 1 || !frappe.model.can_create("SD YRP Lot Transfer")) {
		return;
	}

	frm.add_custom_button(__("Lot Transfer"), () => {
		const dialog = new frappe.ui.Dialog({
			title: __("Select Target Lot"),
			fields: [
				{
					fieldname: "to_lot",
					fieldtype: "Link",
					options: "SD YRP Lot",
					label: __("Target Lot"),
					reqd: 1,
					get_query: () => ({
						filters: { name: ["!=", frm.doc.lot] },
					}),
				},
			],
			primary_action_label: __("Create Lot Transfer"),
			primary_action(values) {
				frappe.call({
					method: "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.create_balance_lot_transfer",
					args: {
						cutting_plan: frm.doc.name,
						to_lot: values.to_lot,
					},
					freeze: true,
					freeze_message: __("Creating Lot Transfer..."),
					callback(r) {
						if (!r.message) return;
						dialog.hide();
						frappe.set_route("Form", "SD YRP Lot Transfer", r.message);
					},
				});
			},
		});
		dialog.show();
	});
}

function remove_cancelled_cutting_plan_actions(frm) {
	if (frm.doc.docstatus !== 2) return;
	frm.remove_custom_button("Generate")
	frm.remove_custom_button("Fetch Received Cloth", "Fetch and Calculate")
	frm.remove_custom_button("Calculate LaySheets", "Fetch and Calculate")
	frm.remove_custom_button("Update Completed", "Get or Update Completed")
	frm.remove_custom_button("Get Completed", "Get or Update Completed")
	frm.remove_custom_button("Update Recut", "SD YRP Recut and Print Panel")
	frm.remove_custom_button("Update Print Panel", "SD YRP Recut and Print Panel")
	frm.remove_custom_button("Fetch and Calculate")
	frm.remove_custom_button("Get or Update Completed")
	frm.remove_custom_button("SD YRP Recut and Print Panel")
}

function add_verify_button(frm) {
	if (frm.is_new() || !frm.doc.__onload?.can_verify) {
		return;
	}
	frm.add_custom_button(__("Verify"), () => {
		const dialog = new frappe.ui.Dialog({
			title: __("Verify Cutting Plan {0}?", [frm.doc.name]),
			fields: [{ fieldname: "comments", fieldtype: "Small Text", label: __("Comments") }],
			primary_action_label: __("Verify"),
			secondary_action_label: __("Cancel"),
			secondary_action: () => dialog.hide(),
			primary_action(values) {
				frappe.call({
					method: "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.verify_cutting_plan",
					args: { cutting_plan: frm.doc.name, comments: values.comments || "" },
					freeze: true,
					callback() {
						dialog.hide();
						frm.reload_doc();
					},
				});
			},
		});
		dialog.show();
	});
}

function add_change_approval_grammage_button(frm) {
    if (frm.is_new() || frm.doc.docstatus !== 1) {
        return;
    }

    frappe.call({
        method: "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.can_change_approval_grammage",
        callback: function(r) {
            if (!r.message) {
                return;
            }

            frm.add_custom_button(__("Change Approval Grammage"), () => {
                let d = new frappe.ui.Dialog({
                    title: __("Change Approval Grammage"),
                    fields: [
                        {
                            fieldname: "piece_weight_tolerance",
                            fieldtype: "Float",
                            label: __("Grammage Allowance (kg)"),
                            precision: "4",
                            reqd: 1,
                            default: frm.doc.piece_weight_tolerance,
                        },
                    ],
                    primary_action_label: __("Update"),
                    primary_action(values) {
                        frappe.call({
                            method: "essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.change_approval_grammage",
                            args: {
                                doc_name: frm.doc.name,
                                piece_weight_tolerance: values.piece_weight_tolerance,
                            },
                            freeze: true,
                            freeze_message: __("Updating..."),
                            callback() {
                                d.hide();
                                frm.reload_doc();
                            },
                        });
                    },
                });
                d.show();
            }, __("Approval"));
        },
    });
}

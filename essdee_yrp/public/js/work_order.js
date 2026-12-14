frappe.ui.form.on("YRP Work Order", {
	setup(frm) {
		frm.set_df_property("production_detail", "read_only", 1);
		frm.set_query("item", () => {
			const items = frm._work_order_item_options || [];
			return {
				filters: {
					name: ["in", items.length ? items : ["__no_work_order_item__"]],
				},
			};
		});
	},
	refresh(frm) {
		frm._previous_planned_end_date = frm.doc.planned_end_date || "";
		frm._work_order_process_is_cloth = null;
		update_calculate_button(frm);
		frm.set_df_property("supplier", "label", __("Supplier"));
		frm.set_df_property("supplier_address", "label", __("Supplier Address"));
		frm.set_df_property("process_name", "label", __("Process"));
		frm.set_df_property("production_detail", "label", __("Item Production Detail"));
		frm.set_df_property("production_detail", "read_only", 1);
		frm.trigger("apply_lot_process_selection");
		// Base YRP also mounts these editors in its refresh handler. Defer one
		// tick so the Essdee calculated-only editor is deterministically last,
		// regardless of hook registration order.
		setTimeout(() => {
			arrange_work_order_header_fields(frm);
			mount_calculated_work_order_editors(frm);
			mount_work_order_summary(frm);
			setup_essdee_work_order_actions(frm);
		}, 0);
	},
	lot(frm) {
		if (frm.doc.docstatus === 0) {
			frm.set_value("item", "");
			frm.set_value("production_detail", "");
		}
		frm.trigger("apply_lot_process_selection");
	},
	process_name(frm) {
		if (frm.doc.docstatus === 0) {
			frm.set_value("item", "");
			frm.set_value("production_detail", "");
			if (!frm.doc.process_name) frm.set_value("lot", "");
		}
		frm.trigger("apply_lot_process_selection");
		apply_process_delivery_location(frm);
	},
	item(frm) {
		apply_selected_work_order_item(frm);
	},
	planned_end_date(frm) {
		sync_expected_delivery_date(frm);
	},
	async apply_lot_process_selection(frm) {
		const request_id = (frm._work_order_selection_request || 0) + 1;
		frm._work_order_selection_request = request_id;
		frm._work_order_selection_options = [];
		frm._work_order_item_options = [];
		frm._work_order_process_is_cloth = null;
		update_work_order_header_controls(frm);
		update_calculate_button(frm);
		if (!frm.doc.lot || !frm.doc.process_name) return;

		const r = await frappe.call({
			method: "essdee_yrp.api.work_order.get_work_order_selection_context",
			args: { lot: frm.doc.lot, process_name: frm.doc.process_name },
		});
		if (request_id !== frm._work_order_selection_request) return;

		const context = r.message || {};
		frm._work_order_selection_options = context.options || [];
		frm._work_order_item_options = context.item_options || [];
		frm._work_order_process_is_cloth = Boolean(context.process_is_cloth_process);

		if (frm.doc.docstatus === 0) {
			if (
				frm.doc.item
				&& !frm._work_order_item_options.includes(frm.doc.item)
			) {
				await set_if_changed(frm, "item", "");
				await set_if_changed(frm, "production_detail", "");
			} else {
				await apply_selected_work_order_item(frm);
			}
			if (!frm._work_order_item_options.length) {
				frappe.show_alert({
					message: context.is_cloth_process
						? __("No Lot cloth IPD contains process {0}.", [frm.doc.process_name])
						: __("The Lot has no garment Item Production Detail."),
					indicator: "orange",
				});
			}
		}
		update_work_order_header_controls(frm);
		update_calculate_button(frm);
	},
});

function update_calculate_button(frm) {
	const fabric_label = __("Calculate Fabric Deliverables");
	const garment_label = __("Calculate Items");
	frm.remove_custom_button(fabric_label);
	frm.remove_custom_button(garment_label);
	if (
		frm.is_new()
		|| frm.doc.docstatus !== 0
		|| frm.doc.is_rework
		|| !frm.doc.lot
		|| !frm.doc.process_name
		|| frm._work_order_process_is_cloth === null
	) {
		return;
	}
	if (frm._work_order_process_is_cloth) {
		frm.add_custom_button(fabric_label, () => (
			essdee_yrp.work_order_calculate.open_fabric_calculate(work_order_fabric_adapter(frm))
		));
	} else {
		frm.add_custom_button(garment_label, () => (
			essdee_yrp.work_order_calculate.open_garment_calculate(work_order_garment_adapter(frm))
		));
	}
}

const ESSDEE_WORK_ORDER_ACTIONS = [
	"Material Issue",
	"Make Cutting Plan",
	"Make DC",
	"Make GRN",
	"Create Recut",
	"Change Delivery Date",
	"Change Item",
	"Recalculate Deliverables",
	"Create Sewing Plan",
	"Open Sewing Plan",
	"Calculate Pieces",
	"Reopen",
	"Create Work Order Correction",
	"Create Material Receipt",
];

function clear_essdee_work_order_actions(frm) {
	for (const label of ESSDEE_WORK_ORDER_ACTIONS) {
		frm.remove_custom_button(__(label));
		frm.remove_custom_button(__(label), __("Create"));
	}
}

function setup_essdee_work_order_actions(frm) {
	hide_unavailable_rework_action(frm);
	clear_essdee_work_order_actions(frm);
	const request = (frm._essdee_action_request || 0) + 1;
	frm._essdee_action_request = request;
	if (frm.is_new() || frm.doc.docstatus !== 1) {
		return;
	}
	if (frm.doc.open_status === "Close" && frappe.user.has_role("System Manager")) {
		frm.add_custom_button(__("Reopen"), () => reopen_work_order(frm));
	}
	frappe.call({
		method: "essdee_yrp.work_order_actions.get_work_order_action_context",
		args: { work_order: frm.doc.name },
		callback(r) {
			if (request !== frm._essdee_action_request) return;
			const context = r.message || {};
			if (context.can_calculate_pieces) {
				frm.add_custom_button(__("Calculate Pieces"), () => {
					rebuild_work_order_pieces(frm);
				});
			}
			if (!context.is_open) return;
			add_essdee_create_actions(frm, context);
			if (context.can_create_work_order_correction) {
				frm.add_custom_button(__("Create Work Order Correction"), () => {
					open_work_order_correction_dialog(frm);
				});
			}
			if (context.can_create_material_receipt) {
				frm.add_custom_button(__("Create Material Receipt"), () => {
					essdee_yrp.work_order.open_material_receipt_dialog(frm);
				});
			}
			if (context.can_change_delivery_date) {
				frm.add_custom_button(__("Change Delivery Date"), () => {
					open_change_delivery_date_dialog(frm);
				});
			}
			if (context.can_change_item) {
				frm.add_custom_button(__("Change Item"), () => {
					open_change_item_dialog(frm);
				});
			}
			if (context.can_recalculate_deliverables) {
				frm.add_custom_button(__("Recalculate Deliverables"), () => {
					essdee_yrp.work_order.open_recalculate_deliverables_dialog(frm);
				});
			}
			if (context.can_create_sewing_plan) {
				const label = context.sewing_plan
					? __("Open Sewing Plan")
					: __("Create Sewing Plan");
				frm.add_custom_button(label, () => {
					if (context.sewing_plan) {
						frappe.set_route("Form", "SD YRP Sewing Plan", context.sewing_plan);
						return;
					}
					create_sewing_plan(frm);
				});
			}
		},
	});
}

function open_work_order_correction_dialog(frm) {
	frappe.call({
		method: "essdee_yrp.work_order_correction.get_work_order_correction_context",
		args: { work_order: frm.doc.name },
		callback(r) {
			const context = r.message || {};
			if (!context.can_create) {
				frappe.msgprint(__("You cannot create a correction for this Work Order."));
				return;
			}
			show_work_order_correction_dialog(frm, context);
		},
	});
}

function show_work_order_correction_dialog(frm, context) {
	const editors = {};
	const dialog = new frappe.ui.Dialog({
		title: __("Create Work Order Correction"),
		size: "extra-large",
		fields: [
			{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason") },
			{ fieldname: "deliverables_html", fieldtype: "HTML" },
			{ fieldname: "receivables_html", fieldtype: "HTML" },
		],
		primary_action_label: __("Submit Correction"),
		primary_action(values) {
			frappe.call({
				method: "essdee_yrp.work_order_correction.create_work_order_correction",
				args: {
					work_order: frm.doc.name,
					deliverable_details: JSON.stringify(editors.deliverables.get_items()),
					receivable_details: JSON.stringify(editors.receivables.get_items()),
					reason: values.reason || "",
				},
				freeze: true,
				freeze_message: __("Submitting Work Order Correction..."),
				callback(r) {
					dialog.hide();
					frappe.show_alert({
						message: __("Work Order Correction {0} submitted.", [r.message]),
						indicator: "green",
					});
					frm.reload_doc();
				},
			});
		},
	});
	const mount_editor = (fieldname, title, editorType, extra = {}) => {
		const editor = new frappe.yrp.work_order.ItemEditor(dialog.fields_dict[fieldname].wrapper, {
			title,
			editorType,
			docstatus: 0,
			showSecondary: true,
			showDimensions: false,
			allowCreate: true,
			allowEdit: true,
			allowRemove: true,
			...extra,
		});
		editor.load_data([]);
		return editor;
	};
	// The item pickers bind Frappe controls only once their root is in the visible modal.
	dialog.$wrapper.one("shown.bs.modal", () => {
		editors.deliverables = mount_editor("deliverables_html", __("Deliverables"), "work_order_deliverables");
		editors.receivables = mount_editor("receivables_html", __("Receivables"), "work_order_receivables");
	});
	dialog.onhide = () => {
		for (const editor of Object.values(editors)) editor.app.unmount();
	};
	dialog.show();
}

function reopen_work_order(frm) {
	frappe.confirm(__("Are you sure you want to reopen this Work Order?"), () => {
		frappe.call({
			method: "essdee_yrp.work_order_reopen.reopen_work_order",
			args: { work_order: frm.doc.name },
			freeze: true,
			freeze_message: __("Reopening Work Order..."),
			callback(r) {
				const result = r.message || {};
				frappe.show_alert({
					message: result.stock_entry
						? __("Work Order reopened. Stock restored via {0}.", [result.stock_entry])
						: __("Work Order reopened."),
					indicator: "green",
				});
				frm.reload_doc();
			},
		});
	});
}

function hide_unavailable_rework_action(frm) {
	if (frappe.model.can_create("YRP Work Order")) return;
	frm.remove_custom_button(__("Create Rework"));
	frm.remove_custom_button(__("Create Rework"), __("Create"));
}

function rebuild_work_order_pieces(frm) {
	frappe.call({
		method: "essdee_yrp.work_order_piece_tracking.calculate_completed_pieces",
		args: { work_order: frm.doc.name },
		freeze: true,
		freeze_message: __("Rebuilding Work Order piece quantities..."),
		callback(r) {
			const result = r.message || {};
			frappe.show_alert({
				message: __("Pieces rebuilt: {0} delivered, {1} received.", [
					flt(result.total_delivered, 3),
					flt(result.total_received, 3),
				]),
				indicator: "green",
			});
			frm.reload_doc();
		},
	});
}

function add_essdee_create_actions(frm, context) {
	if (context.can_make_material_issue) {
		frm.add_custom_button(__("Material Issue"), () => {
			frappe.new_doc("YRP Stock Entry", {
				purpose: "Material Issue",
				against: "YRP Work Order",
				against_id: frm.doc.name,
				from_warehouse: context.material_issue_warehouse || "",
				from_supplier: frm.doc.supplier || "",
				transfer_supplier: frm.doc.supplier || "",
			});
		}, __("Create"));
	}
	if (context.can_make_cutting_plan) {
		frm.add_custom_button(__("Make Cutting Plan"), () => {
			open_local_work_order_doc("SD YRP Cutting Plan", {
				work_order: frm.doc.name,
				lot: frm.doc.lot,
				item: frm.doc.item,
				maximum_no_of_plys: 100,
			});
		}, __("Create"));
	}
	if (context.can_make_delivery_challan) {
		frm.add_custom_button(__("Make DC"), () => {
			prepare_work_order_transaction(frm, "YRP Delivery Challan");
		}, __("Create"));
	}
	if (context.can_make_goods_received_note) {
		frm.add_custom_button(__("Make GRN"), () => {
			select_grn_delivery_challan(frm);
		}, __("Create"));
	}
	if (context.can_make_recut) {
		frm.add_custom_button(__("Create Recut"), () => {
			open_local_work_order_doc("SD YRP WO Recut", {
				work_order: frm.doc.name,
				lot: frm.doc.lot,
			});
		}, __("Create"));
	}
}

function open_local_work_order_doc(doctype, values) {
	frappe.model.with_doctype(doctype, () => {
		const doc = frappe.model.get_new_doc(doctype);
		for (const [fieldname, value] of Object.entries(values || {})) {
			if (frappe.meta.has_field(doctype, fieldname)) doc[fieldname] = value;
		}
		frappe.set_route("Form", doctype, doc.name);
	});
}

function select_grn_delivery_challan(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Select Delivery Challan"),
		fields: [
			{
				fieldname: "delivery_challan",
				fieldtype: "Link",
				options: "YRP Delivery Challan",
				label: __("Delivery Challan"),
				get_query: () => ({
					filters: { work_order: frm.doc.name, docstatus: 1 },
				}),
			},
		],
		primary_action(values) {
			dialog.hide();
			prepare_work_order_transaction(frm, "YRP Goods Received Note", {
				delivery_challan: values.delivery_challan || "",
			});
		},
	});
	dialog.show();
}

function prepare_work_order_transaction(frm, doctype, extra_args = {}) {
	const method = doctype === "YRP Delivery Challan"
		? "essdee_yrp.work_order_actions.get_delivery_challan_defaults"
		: "essdee_yrp.work_order_actions.get_goods_received_note_defaults";
	frappe.call({
		method,
		args: { work_order: frm.doc.name, ...extra_args },
		freeze: true,
		freeze_message: __(`Preparing ${doctype}...`),
		callback(r) {
			if (r.message) open_prepared_work_order_transaction(doctype, r.message);
		},
	});
}

function open_prepared_work_order_transaction(doctype, values) {
	frappe.model.with_doctype(doctype, () => {
		const doc = frappe.model.get_new_doc(doctype);
		const prepared_item_details = values?.item_details || [];
		const ignored = new Set(["items", "correction_items", "correction_item_details"]);
		for (const [fieldname, value] of Object.entries(values || {})) {
			if (ignored.has(fieldname)) continue;
			if (fieldname === "item_details") {
				doc.item_details = JSON.stringify(value || []);
				continue;
			}
			if (frappe.meta.has_field(doctype, fieldname)) doc[fieldname] = value;
		}
		if (!doc.posting_date) doc.posting_date = frappe.datetime.nowdate();
		if (!doc.posting_time) doc.posting_time = frappe.datetime.now_datetime().split(" ")[1];
		frappe.set_route("Form", doctype, doc.name).then(() => {
			if (doctype !== "YRP Goods Received Note") return;
			frappe.after_ajax(() => {
				if (cur_frm?.doctype !== doctype || cur_frm.doc.name !== doc.name) return;
				cur_frm.clear_table("items");
				cur_frm.refresh_field("items");
				cur_frm.doc.item_details = JSON.stringify(prepared_item_details);
				if (cur_frm.itemEditor) {
					cur_frm.itemEditor.load_data(prepared_item_details);
				}
				cur_frm.dirty();
			});
		});
	});
}

function open_change_delivery_date_dialog(frm) {
	const d = new frappe.ui.Dialog({
		title: __("Change Delivery Date"),
		fields: [
			{
				fieldname: "expected_date",
				fieldtype: "Date",
				label: __("Delivery Date"),
				default: frm.doc.expected_delivery_date,
				reqd: 1,
			},
			{
				fieldname: "reason",
				fieldtype: "Small Text",
				label: __("Reason"),
				reqd: 1,
			},
		],
		primary_action_label: __("Submit"),
		primary_action(values) {
			frappe.call({
				method: "essdee_yrp.time_and_action.tracking.update_expected_date",
				args: {
					work_order: frm.doc.name,
					expected_date: values.expected_date,
					reason: values.reason,
					_return: 0,
				},
				freeze: true,
				freeze_message: __("Updating delivery date..."),
				callback() {
					d.hide();
					frm.reload_doc();
				},
			});
		},
	});
	d.show();
}

function create_sewing_plan(frm) {
	frappe.call({
		method: "essdee_yrp.sewing.plan.create_sewing_plan",
		args: { work_order: frm.doc.name },
		freeze: true,
		freeze_message: __("Creating Sewing Plan..."),
		callback(r) {
			if (r.message) frappe.set_route("Form", "SD YRP Sewing Plan", r.message);
		},
	});
}

function open_change_item_dialog(frm) {
	frappe.call({
		method: "essdee_yrp.work_order_change_item.get_wo_bom_accessory_items",
		args: { work_order: frm.doc.name },
		freeze: true,
		freeze_message: __("Loading Item BOM rows..."),
		callback(r) {
			const result = r.message || {};
			if (!result.supported || !(result.items || []).length) {
				frappe.msgprint({
					title: __("Change Item"),
					message: result.message || __("No Item BOM rows are available."),
					indicator: "blue",
				});
				return;
			}
			const d = new frappe.ui.Dialog({
				title: __("Change Item"),
				size: "large",
				fields: [{ fieldname: "items_html", fieldtype: "HTML" }],
				primary_action_label: __("Recalculate"),
				primary_action() {
					const selected = d.$wrapper
						.find(".essdee-change-item-row:checked")
						.map((_, element) => $(element).data("name"))
						.get();
					if (!selected.length) {
						frappe.msgprint(__("Select at least one Item BOM row to recalculate."));
						return;
					}
					d.hide();
					open_change_item_preview(frm, selected);
				},
			});
			d.fields_dict.items_html.$wrapper.html(render_change_item_rows(result.items));
			d.show();
		},
	});
}

function open_change_item_preview(frm, selected) {
	frappe.call({
		method: "essdee_yrp.work_order_change_item.get_wo_bom_accessory_change_preview",
		args: { work_order: frm.doc.name, selected },
		freeze: true,
		freeze_message: __("Recalculating selected Item BOM rows..."),
		callback(r) {
			const changes = (r.message || {}).changes || [];
			const approvable = changes.filter(
				(change) => change.action === "replace" && change.eligible,
			);
			const d = new frappe.ui.Dialog({
				title: __("Approve Item BOM Change"),
				size: "large",
				fields: [{ fieldname: "preview_html", fieldtype: "HTML" }],
				primary_action_label: __("Approve"),
				primary_action() {
					if (!approvable.length) return;
					frappe.call({
						method: "essdee_yrp.work_order_change_item.apply_bom_accessory_changes",
						args: { work_order: frm.doc.name, selected },
						freeze: true,
						freeze_message: __("Updating selected Item BOM rows..."),
						callback(res) {
							const output = res.message || {};
							frappe.msgprint({
								title: __("Change Item"),
								message: [__("Updated {0} Item BOM row(s).", [(output.applied || []).length])]
									.concat((output.skipped || []).map((row) => `&bull; ${frappe.utils.escape_html(`${row.old_variant || row.row_name || ""}: ${row.reason || ""}`)}`))
									.join("<br>"),
								indicator: (output.applied || []).length ? "green" : "orange",
							});
							d.hide();
							frm.reload_doc();
						},
					});
				},
			});
			d.fields_dict.preview_html.$wrapper.html(render_change_item_preview(changes));
			d.show();
			d.get_primary_btn().toggle(approvable.length > 0);
		},
	});
}

function render_change_item_rows(items) {
	const escape = frappe.utils.escape_html;
	const rows = items.map((item) => `<tr>
		<td class="text-center"><input type="checkbox" class="essdee-change-item-row" data-name="${escape(item.row_name)}"></td>
		<td>${escape(item.branch || "")}</td>
		<td>${escape(item.item || "")}</td>
		<td>${escape(item.attributes || "")}</td>
		<td class="text-right">${flt(item.qty, 3)} ${escape(item.uom || "")}</td>
	</tr>`).join("");
	return `<div class="table-responsive"><table class="table table-bordered">
		<thead><tr><th></th><th>${__("Process")}</th><th>${__("Item BOM")}</th><th>${__("Mapping")}</th><th>${__("Qty")}</th></tr></thead>
		<tbody>${rows}</tbody>
	</table></div>`;
}

function render_change_item_preview(changes) {
	const escape = frappe.utils.escape_html;
	if (!changes.length) return `<p class="text-muted">${__("No recalculated changes were found.")}</p>`;
	const rows = changes.map((change) => {
		let status = change.eligible
			? `<span class="text-success">${change.note ? `${__("Ready")} — ${escape(change.note)}` : __("Ready")}</span>`
			: `<span class="text-danger">${escape(change.reason || __("Not eligible"))}</span>`;
		if (change.action === "unchanged") status = `<span class="text-muted">${__("No change")}</span>`;
		return `<tr class="${change.eligible ? "" : "text-muted"}">
			<td>${escape(change.item || "")}</td>
			<td>${escape(change.old_variant || "")}<br><span class="text-muted">${__("Qty")}: ${flt(change.old_qty, 3)} ${escape(change.old_uom || "")}</span></td>
			<td class="text-center">&rarr;</td>
			<td>${escape(change.new_variant || "")}<br><span class="text-muted">${__("Qty")}: ${flt(change.new_qty, 3)} ${escape(change.new_uom || "")} · ${__("Calculated")}: ${flt(change.calculated_qty, 3)} ${escape(change.calculated_uom || "")}</span></td>
			<td>${status}</td>
		</tr>`;
	}).join("");
	return `<div class="table-responsive"><table class="table table-bordered">
		<thead><tr><th>${__("Item BOM")}</th><th>${__("Current")}</th><th></th><th>${__("Recalculated")}</th><th>${__("Status")}</th></tr></thead>
		<tbody>${rows}</tbody>
	</table></div>`;
}

function update_work_order_header_controls(frm) {
	const draft = frm.doc.docstatus === 0;
	const has_process = Boolean(frm.doc.process_name);
	const has_context = has_process && Boolean(frm.doc.lot);
	const items = frm._work_order_item_options || [];
	frm.toggle_enable("lot", draft && has_process);
	frm.toggle_enable("item", draft && has_context && items.length > 0);
	frm.toggle_enable("production_detail", false);
}

function arrange_work_order_header_fields(frm) {
	const process = frm.fields_dict.process_name?.$wrapper;
	const lot = frm.fields_dict.lot?.$wrapper;
	const item = frm.fields_dict.item?.$wrapper;
	const production_detail = frm.fields_dict.production_detail?.$wrapper;
	if (!process?.length || !lot?.length || !item?.length || !production_detail?.length) return;
	lot.insertAfter(process);
	item.insertAfter(lot);
	production_detail.insertAfter(item);
}

async function set_if_changed(frm, fieldname, value) {
	if ((frm.doc[fieldname] || "") === (value || "")) return;
	await frm.set_value(fieldname, value || "");
}

async function apply_selected_work_order_item(frm) {
	if (frm.doc.docstatus !== 0) return;
	const matches = (frm._work_order_selection_options || []).filter(
		(option) => option.item === frm.doc.item
	);
	await set_if_changed(
		frm,
		"production_detail",
		matches.length === 1 ? matches[0].production_detail : ""
	);
}

function mount_calculated_work_order_editors(frm) {
	if (!frappe.yrp?.work_order?.ItemEditor) return;
	[
		{
			fieldname: "deliverable_items",
			editor_key: "deliverableEditor",
			payload_field: "deliverable_details",
			source_table: "deliverables",
			editor_type: "work_order_deliverables",
			title: __("Deliverables"),
		},
		{
			fieldname: "receivable_items",
			editor_key: "receivableEditor",
			payload_field: "receivable_details",
			source_table: "receivables",
			editor_type: "work_order_receivables",
			title: __("Receivables"),
		},
	].forEach((config) => {
		if (!frm.fields_dict[config.fieldname]) return;
		if (frm[config.editor_key]) frm[config.editor_key].app.unmount();
		frm.set_df_property(config.fieldname, "hidden", 0);
		frm.set_df_property(config.source_table, "hidden", 1);
		$(frm.fields_dict[config.fieldname].wrapper).empty();
		frm[config.editor_key] = new frappe.yrp.work_order.ItemEditor(
			frm.fields_dict[config.fieldname].wrapper,
			{
				title: config.title,
				editorType: config.editor_type,
				showDimensions: false,
				allowCreate: false,
				allowEdit: false,
				allowRemove: false,
				aggregateDisplay: true,
				aggregateRouteFields: [
					"fabric_reference_variant",
					"fabric_reference_allocations",
					"additional_parameters",
					"source_grn",
					"source_grn_item",
				],
			},
		);
		let data = frm.doc.__onload?.[config.payload_field] || frm.doc[config.payload_field] || [];
		if (typeof data === "string") {
			try {
				data = JSON.parse(data);
			} catch (_) {
				data = [];
			}
		}
		frm[config.editor_key].load_data(data);
		frm[config.editor_key].update_status();
	});
}

function mount_work_order_summary(frm) {
	const field = frm.fields_dict.wo_summary_html;
	if (!field) return;

	const $wrapper = $(field.wrapper);
	if (frm._essdee_work_order_summary?.app) {
		frm._essdee_work_order_summary.app.unmount();
	}
	frm._essdee_work_order_summary = null;
	$wrapper.empty();

	const request = (frm._essdee_summary_request || 0) + 1;
	frm._essdee_summary_request = request;
	if (frm.is_new()) return;

	$wrapper.html(`<p class="text-muted" style="padding:12px 0;">${__("Loading Work Order summary...")}</p>`);
	const work_order = frm.doc.name;
	frappe.call({
		method: "essdee_yrp.api.work_order.get_work_order_summary",
		args: { work_order },
		callback(r) {
			if (request !== frm._essdee_summary_request || frm.doc.name !== work_order) return;
			const result = r.message || {};
			$wrapper.empty();
			if (!frappe.production?.ui?.EssdeeWorkOrderSummary) {
				$wrapper.html(
					`<div class="alert alert-danger">${__("Work Order summary component is unavailable. Refresh after rebuilding Essdee assets.")}</div>`,
				);
				return;
			}
			frm._essdee_work_order_summary = new frappe.production.ui.EssdeeWorkOrderSummary(
				$wrapper,
			);
			frm._essdee_work_order_summary.load_data(result);
			$wrapper.css("overflow-x", "auto");
		},
		error() {
			if (request !== frm._essdee_summary_request) return;
			$wrapper.html(
				`<div class="alert alert-danger">${__("Could not load the Work Order summary.")}</div>`,
			);
		},
	});
}

function work_order_fabric_adapter(frm) {
	const { call_message } = essdee_yrp.work_order_calculate;
	return {
		title: frm.doc.process_name,
		load_context(source_process = null) {
			const request = (frm._fabric_context_request || 0) + 1;
			frm._fabric_context_request = request;
			const work_order = frm.doc.name;
			return call_message({
				method: "essdee_yrp.api.work_order.get_fabric_deliverable_context",
				args: { work_order, source_process },
			}).then((ctx) => (
				frm._fabric_context_request === request && frm.doc.name === work_order ? ctx || {} : null
			));
		},
		submit({ rows, source_process }) {
			return call_message({
				method: "essdee_yrp.api.work_order.calculate_fabric_deliverables",
				args: { work_order: frm.doc.name, rows, source_process },
				freeze: true,
			}).then((result) => show_calculated(frm, result));
		},
	};
}

function work_order_garment_adapter(frm) {
	const { call_message } = essdee_yrp.work_order_calculate;
	return {
		title: frm.doc.process_name,
		load_context() {
			if (frm.is_dirty()) {
				frappe.msgprint(__("Save the Work Order before calculating items."));
				return Promise.resolve(null);
			}
			return call_message({
				method: "essdee_yrp.garment_work_order.get_garment_work_order_context",
				args: { work_order: frm.doc.name },
				freeze: true,
				freeze_message: __("Loading Lot items..."),
			}).then((context) => context || {});
		},
		submit({ rows }) {
			return call_message({
				method: "essdee_yrp.garment_work_order.calculate_garment_work_order",
				args: { work_order: frm.doc.name, rows, modified: frm.doc.modified },
				freeze: true,
				freeze_message: __("Calculating Deliverables and Receivables..."),
			}).then((result) => show_calculated(frm, result));
		},
	};
}

function show_calculated(frm, result) {
	const { deliverables = 0, receivables = 0 } = result || {};
	frappe.show_alert({
		message: __("Calculated {0} deliverable(s) and {1} receivable(s).", [deliverables, receivables]),
		indicator: "green",
	});
	frm.reload_doc();
}

async function apply_process_delivery_location(frm) {
	const process_name = frm.doc.process_name;
	if (frm.doc.docstatus !== 0 || !process_name || frm.doc.delivery_location) return;
	const location = await frappe.xcall(
		"essdee_yrp.work_order_delivery_location.get_process_delivery_location",
		{ process_name },
	);
	if (location && frm.doc.process_name === process_name && !frm.doc.delivery_location) {
		await frm.set_value("delivery_location", location.delivery_location);
	}
}

function sync_expected_delivery_date(frm) {
	const previous = frm._previous_planned_end_date || "";
	const expected = frm.doc.expected_delivery_date || "";
	frm._previous_planned_end_date = frm.doc.planned_end_date || "";
	if (!expected || expected === previous) {
		frm.set_value("expected_delivery_date", frm.doc.planned_end_date || "");
	}
}

frappe.provide("frappe.yrp.work_order");

// Essdee garment workflow vocabulary. Base YRP deliberately leaves this
// unset, which makes Close Reason a free-text Data field.
frappe.yrp.work_order.close_dialog_options = {
	reason_options: "\nCutting Shortage\nPrinting Shortage\nSewing Shortage\nSewing Missing\nOthers",
	other_reason_value: "Others",
};

// Before yrp's close dialog, ask the Secondary Qty (Roll, Bag) left at the supplier, pre-filled with the estimate.
const CLOSE_SECONDARY_METHOD = "essdee_yrp.secondary_uom.close";
const open_base_close_dialog = frappe.yrp.work_order.open_close_dialog;

if (open_base_close_dialog) {
	frappe.yrp.work_order.open_close_dialog = function (frm, work_order) {
		const name = work_order || frm.doc.name;
		frappe
			.xcall(`${CLOSE_SECONDARY_METHOD}.get_close_secondary_rows`, { work_order: name })
			.then((rows) => {
				if (!rows?.length) return open_base_close_dialog(frm, name);
				ask_secondary_left(name, rows, () => open_base_close_dialog(frm, name));
			});
	};
}

function ask_secondary_left(work_order, rows, next) {
	const data = rows.flatMap((row) =>
		row.quantities.map((quantity) => ({
			deliverable: row.deliverable,
			item_variant: row.item_variant,
			written_off: `${format_number(row.qty, null, 3)} ${row.uom}`,
			secondary_uom: quantity.uom,
			work_order_qty: quantity.work_order_qty,
			qty: quantity.qty,
		}))
	);
	const dialog = new frappe.ui.Dialog({
		title: __("Secondary Qty Left at Supplier"),
		size: "large",
		fields: [
			{
				fieldtype: "HTML",
				options: `<p class="text-muted">${__(
					"Closing writes off the leftover stock at the supplier. Check how many of each are left; the box shows the estimate."
				)}</p>`,
			},
			{
				fieldname: "rows",
				fieldtype: "Table",
				cannot_add_rows: true,
				cannot_delete_rows: true,
				in_place_edit: true,
				data,
				fields: [
					{ fieldname: "item_variant", fieldtype: "Data", label: __("Item"), in_list_view: 1, read_only: 1, columns: 3 },
					{ fieldname: "written_off", fieldtype: "Data", label: __("Written Off"), in_list_view: 1, read_only: 1, columns: 2 },
					{ fieldname: "secondary_uom", fieldtype: "Data", label: __("UOM"), in_list_view: 1, read_only: 1, columns: 1 },
					{ fieldname: "work_order_qty", fieldtype: "Float", label: __("This WO's Qty"), in_list_view: 1, read_only: 1, columns: 2 },
					{ fieldname: "qty", fieldtype: "Float", label: __("Left at Supplier"), in_list_view: 1, columns: 2 },
				],
			},
		],
		primary_action_label: __("Continue"),
		primary_action(values) {
			const quantities = {};
			for (const row of values.rows || []) {
				const qty = Number(row.qty) || 0;
				if (qty < 0 || qty > Number(row.work_order_qty) + 0.001) {
					frappe.throw(__("{0}: enter 0 to {1} {2}.", [row.item_variant, row.work_order_qty, row.secondary_uom]));
				}
				(quantities[row.deliverable] ||= []).push({ uom: row.secondary_uom, qty });
			}
			frappe
				.xcall(`${CLOSE_SECONDARY_METHOD}.save_close_secondary_quantities`, { work_order, quantities })
				.then(() => {
					dialog.hide();
					next();
				});
		},
	});
	dialog.show();
}

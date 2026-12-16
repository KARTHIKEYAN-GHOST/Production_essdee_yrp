frappe.provide("essdee_yrp.work_order");

(() => {
	const METHOD = "essdee_yrp.work_order_material_receipt";
	const escape = (value) => frappe.utils.escape_html(value == null ? "" : String(value));

	function render_rows(rows) {
		if (!rows.length) {
			return `<p class="text-muted">${__("No rows left. Close and open the dialog again to start over.")}</p>`;
		}
		const body = rows.map((row, index) => `<tr data-index="${index}">
			<td><strong>${escape(row.item_variant)}</strong>
				<div class="text-muted small">${[row.lot, row.received_type].filter(Boolean).map(escape).join(" · ")}</div></td>
			<td class="text-right text-muted">${format_number(row.pending_quantity, null, 3)} ${escape(row.uom)}</td>
			<td style="width: 140px;"><input type="number" class="form-control input-xs text-right" data-field="qty" min="0" step="any" value="${row.qty}" aria-label="${__("Quantity")}"></td>
			<td style="width: 140px;"><input type="number" class="form-control input-xs text-right" data-field="rate" min="0" step="any" value="${row.rate}" aria-label="${__("Rate")}"></td>
			<td class="text-center" style="width: 48px;"><button type="button" class="btn btn-xs btn-default" data-action="delete" title="${__("Delete row")}" aria-label="${__("Delete row")}">${frappe.utils.icon("delete", "xs")}</button></td>
		</tr>`);
		return `<div style="max-height: 55vh; overflow: auto;">
			<table class="table table-bordered table-condensed">
				<thead><tr>
					<th>${__("Item")}</th>
					<th class="text-right">${__("Pending")}</th>
					<th class="text-right">${__("Quantity")}</th>
					<th class="text-right">${__("Rate")}</th>
					<th></th>
				</tr></thead>
				<tbody>${body.join("")}</tbody>
			</table>
		</div>`;
	}

	function bind_rows(dialog, rows) {
		const wrapper = dialog.fields_dict.rows_html.$wrapper;
		wrapper.html(render_rows(rows));
		wrapper.find("input[data-field]").on("change input", (event) => {
			const input = $(event.currentTarget);
			rows[input.closest("tr").data("index")][input.data("field")] = input.val();
		});
		wrapper.find("[data-action=delete]").on("click", (event) => {
			rows.splice($(event.currentTarget).closest("tr").data("index"), 1);
			bind_rows(dialog, rows);
		});
	}

	function validate(rows) {
		if (!rows.length) return __("Keep at least one row to receive.");
		for (const [index, row] of rows.entries()) {
			if (!(flt(row.qty) > 0)) return __("Row {0}: Quantity must be greater than zero.", [index + 1]);
			if (row.rate === "" || flt(row.rate) < 0) return __("Row {0}: Rate cannot be negative.", [index + 1]);
		}
		return "";
	}

	function show_result(frm, result) {
		const link = (doctype, name) => frappe.utils.get_form_link(doctype, name, true);
		frappe.msgprint({
			title: __("Material Receipt created"),
			indicator: "green",
			message: __("Material Receipt {0} and Delivery Challan {1} are submitted.", [
				link("YRP Stock Entry", result.stock_entry),
				link("YRP Delivery Challan", result.delivery_challan),
			]),
		});
		frm.reload_doc();
	}

	function open_dialog(frm, context) {
		const rows = context.rows.map((row) => ({ ...row }));
		const dialog = new frappe.ui.Dialog({
			title: __("Create Material Receipt"),
			size: "large",
			fields: [
				{
					fieldtype: "HTML",
					fieldname: "intro",
					options: `<p class="text-muted">${__(
						"Receives these rows at {0} ({1}), then submits a Delivery Challan for them from and to {0}. Delete rows you are not receiving; only Quantity and Rate can be changed.",
						[escape(context.supplier), escape(context.warehouse)]
					)}</p>`,
				},
				{ fieldtype: "HTML", fieldname: "rows_html" },
			],
			primary_action_label: __("Submit"),
			primary_action() {
				const error = validate(rows);
				if (error) {
					frappe.msgprint({ title: __("Check the rows"), message: error, indicator: "red" });
					return;
				}
				frappe.call({
					method: `${METHOD}.create_material_receipt`,
					args: {
						work_order: frm.doc.name,
						rows: rows.map((row) => ({ deliverable: row.deliverable, qty: flt(row.qty), rate: flt(row.rate) })),
					},
					freeze: true,
					freeze_message: __("Creating Material Receipt and Delivery Challan..."),
					callback(r) {
						dialog.hide();
						show_result(frm, r.message || {});
					},
				});
			},
		});
		bind_rows(dialog, rows);
		dialog.show();
	}

	essdee_yrp.work_order.open_material_receipt_dialog = (frm) => {
		frappe.call({
			method: `${METHOD}.get_material_receipt_rows`,
			args: { work_order: frm.doc.name },
			freeze: true,
			callback(r) {
				if (r.message) open_dialog(frm, r.message);
			},
		});
	};
})();

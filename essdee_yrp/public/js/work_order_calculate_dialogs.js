const FABRIC_COLOUR_CARDS_PER_ROW = 3;

// Every dialog takes an adapter: { title, load_context(source_process), submit(payload) }.
// load_context resolves to the server context, or null to stop; submit resolves after the
// Calculate input is applied, and the dialog then closes.
function call_message(options) {
	return new Promise((resolve) => {
		frappe.call({ ...options, callback: (r) => resolve(r.message) });
	});
}

function open_fabric_calculate(adapter, source_process = null, previous_dialog = null) {
	adapter.load_context(source_process).then((ctx) => {
		if (ctx) show_fabric_calculate(adapter, ctx, previous_dialog);
	});
}

function show_fabric_calculate(adapter, ctx, previous_dialog = null) {
	(ctx.warnings || []).forEach((w) => frappe.msgprint({ message: w, indicator: "orange" }));
	if (!(ctx.rows || []).length) {
		if (!ctx.is_fabric_process) {
			frappe.msgprint(__("{0} is not a fabric process for this Lot's fabrics.", [adapter.title || ""]));
		}
		return;
	}
	previous_dialog?.hide();
	if (essdee_yrp.is_knitting_contract(ctx)) {
		essdee_yrp.render_knitting_contract_dialog(adapter, ctx);
		return;
	}
	render_fabric_dialog(adapter, ctx, previous_dialog);
}

function open_garment_calculate(adapter) {
	adapter.load_context().then((context) => {
		if (context) show_garment_calculate(adapter, context);
	});
}

function show_garment_calculate(adapter, context) {
	if (!(context.rows || []).length) {
		frappe.msgprint(__("The Lot has no items available for this process."));
		return;
	}
	render_garment_calculate_dialog(adapter, context);
}

function render_garment_calculate_dialog(adapter, context) {
	const rows = context.rows || [];
	const matrixRows = context.matrix_rows || [];
	const attributes = context.display_attributes || [];
	const primaryValues = context.primary_values || [];

	const escape = (value) => frappe.utils.escape_html(String(value ?? ""));
	const missing_matrices = context.missing_matrix_variants || [];
	const missing_preview = missing_matrices.slice(0, 5).map(escape).join(", ");
	const missing_suffix = missing_matrices.length > 5
		? __(", and {0} more", [missing_matrices.length - 5])
		: "";
	const matrix_warning = context.matrix_ready
		? ""
		: `<div class="alert alert-warning" style="margin-bottom:12px;">
			${__("Cutting matrices are missing for {0} selected variant(s): {1}{2}. Open {3} and use Generate / Regenerate IPD Process Matrix. If regeneration skips them, complete those variants' Cutting mappings in the IPD.", [
				missing_matrices.length,
				missing_preview,
				missing_suffix,
				`<a href="/app/yrp-item-production-detail/${encodeURIComponent(context.ipd)}"><b>${escape(context.ipd)}</b></a>`,
			])}
		</div>`;
	const attributeHeader = attributes
		.map((attribute) => `<th>${escape(__(attribute))}</th>`)
		.join("");
	const primaryHeader = primaryValues
		.map((value) => `<th style="min-width:92px;">${escape(value)}</th>`)
		.join("");
	const body = matrixRows.map((row, index) => {
		const attributeCells = attributes.map(
			(attribute) => `<td>${escape((row.attributes || {})[attribute] || "")}</td>`,
		).join("");
		const qtyCells = primaryValues.map((value) => {
			const cell = (row.values || {})[value];
			if (!cell) return '<td class="text-muted text-center">—</td>';
			return `<td style="min-width:92px;">
				<input class="form-control input-sm essdee-wo-calc-qty"
					type="number" min="0" step="any"
					value="${escape(flt(cell.qty))}"
					data-lot-qty="${escape(flt(cell.qty))}"
					data-source-row="${escape(cell.source_row)}"
					data-primary-value="${escape(value)}"
					title="${escape(cell.item_variant)}">
			</td>`;
		}).join("");
		return `<tr data-matrix-row="${index}">
			<td><input type="checkbox" class="essdee-wo-row-toggle" checked> ${index + 1}</td>
			${attributeCells}
			${qtyCells}
			<td class="text-right"><strong class="essdee-wo-row-total">0</strong></td>
		</tr>`;
	}).join("");
	const totals = primaryValues
		.map((value) => `<th class="text-right essdee-wo-column-total" data-primary-value="${escape(value)}">0</th>`)
		.join("");
	const html = `${matrix_warning}
		<h4 style="margin:0 0 10px;">${__("Order Items")}</h4>
		<div class="mb-2">
			<button class="btn btn-xs btn-default essdee-wo-select-all">${__("Select All")}</button>
			<button class="btn btn-xs btn-default essdee-wo-unselect-all" style="margin-left:5px;">${__("Unselect All")}</button>
		</div>
		<div style="max-height:55vh;overflow:auto;">
			<table class="table table-bordered table-sm">
				<thead><tr><th>${__("S.No.")}</th>${attributeHeader}${primaryHeader}<th class="text-right">${__("Total Qty")}</th></tr></thead>
				<tbody>${body}</tbody>
				<tfoot><tr><th>${__("Total")}</th>${attributes.map(() => "<th></th>").join("")}${totals}<th class="text-right essdee-wo-grand-total">0</th></tr></tfoot>
			</table>
		</div>`;

	const dialog = new frappe.ui.Dialog({
		title: __("Lot Items"),
		size: "extra-large",
		fields: [{ fieldtype: "HTML", fieldname: "items_html", options: html }],
		primary_action_label: __("Submit"),
		primary_action() {
			const selected = [];
			dialog.get_field("items_html").$wrapper.find(".essdee-wo-calc-qty").each(function () {
				const qty = flt($(this).val());
				if (qty > 0) selected.push({ source_row: $(this).data("source-row"), qty });
			});
			if (!selected.length) {
				frappe.msgprint(__("Enter a quantity greater than zero for at least one row."));
				return;
			}
			adapter.submit({ rows: selected }).then(() => dialog.hide());
		},
	});
	dialog.show();
	const wrapper = dialog.get_field("items_html").$wrapper;
	const updateTotals = () => {
		const columnTotals = {};
		let grandTotal = 0;
		wrapper.find("tr[data-matrix-row]").each(function () {
			let rowTotal = 0;
			$(this).find(".essdee-wo-calc-qty").each(function () {
				const qty = flt($(this).val());
				const primaryValue = String($(this).data("primary-value"));
				rowTotal += qty;
				columnTotals[primaryValue] = (columnTotals[primaryValue] || 0) + qty;
			});
			$(this).find(".essdee-wo-row-total").text(rowTotal);
			grandTotal += rowTotal;
		});
		wrapper.find(".essdee-wo-column-total").each(function () {
			$(this).text(columnTotals[String($(this).data("primary-value"))] || 0);
		});
		wrapper.find(".essdee-wo-grand-total").text(grandTotal);
	};
	const setRowSelected = (row, selected) => {
		row.find(".essdee-wo-row-toggle").prop("checked", selected);
		row.find(".essdee-wo-calc-qty").each(function () {
			$(this).val(selected ? $(this).data("lot-qty") : 0);
		});
	};
	wrapper.on("input", ".essdee-wo-calc-qty", updateTotals);
	wrapper.on("change", ".essdee-wo-row-toggle", function () {
		setRowSelected($(this).closest("tr"), $(this).prop("checked"));
		updateTotals();
	});
	wrapper.on("click", ".essdee-wo-select-all", () => {
		wrapper.find("tr[data-matrix-row]").each(function () {
			setRowSelected($(this), true);
		});
		updateTotals();
	});
	wrapper.on("click", ".essdee-wo-unselect-all", () => {
		wrapper.find("tr[data-matrix-row]").each(function () {
			setRowSelected($(this), false);
		});
		updateTotals();
	});
	updateTotals();
}

// The IPD derives every attribute; the user only enters quantities. Every
// input posts its matrix-group key so the server never resolves groups by
// attrs. Legacy knitting renders one column per physical output colour
// WO, 2026-07-04) — each (dia × colour) input becomes its own entry line.
const MAX_COLOUR_COLUMNS = 6;

// Dialog defaults also fire onchange; only a changed cloth qty resets its yarn inputs.
function knitting_input_updates(entry, qty) {
	if (!entry || flt(qty) === flt(entry.cloth_qty)) return [];
	entry.cloth_qty = flt(qty);
	return (entry.manual_inputs || []).map((input) => [
		input.fieldname,
		Math.round(flt(qty) * flt(input.qty_per_output) * 1000) / 1000,
	]);
}

function build_colour_dia_sections(qty_rows) {
	const sections = [];
	const by_section = {};
	(qty_rows || []).forEach((qr, j) => {
		const section_key = qr.section == null ? "null" : String(qr.section);
		if (!by_section[section_key]) {
			by_section[section_key] = { name: qr.section, items: [], dia_groups: [], by_dia: {} };
			sections.push(by_section[section_key]);
		}
		const section = by_section[section_key];
		const item = [qr, j];
		section.items.push(item);
		const dia_name = qr.row_label || qr.label || "—";
		if (!section.by_dia[dia_name]) {
			section.by_dia[dia_name] = { name: dia_name, items: [] };
			section.dia_groups.push(section.by_dia[dia_name]);
		}
		section.by_dia[dia_name].items.push(item);
	});
	sections.forEach((section) => delete section.by_dia);
	return sections;
}

function fabric_available_output(qty_row) {
	const qty = qty_row.source_available
		?? qty_row.available
		?? qty_row.balance
		?? qty_row.prefill;
	return qty == null ? "—" : `${flt(qty, 3)} ${__("Kg")}`;
}

function apply_fabric_dialog_hierarchy(dialog, quantity_fields) {
	dialog.$wrapper.addClass("yrp-fabric-calc-dialog");
	dialog.$wrapper.append(`
		<style data-yrp-fabric-dialog-style>
			.yrp-fabric-calc-dialog .form-column:has(.yrp-fabric-colour-head) {
				border: 1px solid var(--border-color); border-radius: 9px; overflow: hidden;
				padding-left: 0; padding-right: 0; margin-bottom: 12px;
			}
			.yrp-fabric-colour-head, .yrp-fabric-dia-head {
				display: flex; align-items: center; justify-content: space-between; gap: 10px;
			}
			.yrp-fabric-colour-head {
				padding: 11px 12px; border-bottom: 1px solid var(--border-color);
				background: var(--subtle-accent, var(--control-bg));
			}
			.yrp-fabric-colour-kicker, .yrp-fabric-dia-kicker {
				display: block; color: var(--text-muted); font-size: 9px; font-weight: 700;
				letter-spacing: .12em; line-height: 1.1; text-transform: uppercase;
			}
			.yrp-fabric-colour-name {
				display: block; margin-top: 2px; color: var(--text-color); font-size: 22px;
				font-weight: 700; letter-spacing: -.02em; line-height: 1.1;
			}
			.yrp-fabric-entry-count, .yrp-fabric-dia-count {
				padding: 3px 7px; border: 1px solid var(--border-color); border-radius: 999px;
				color: var(--text-muted); background: var(--card-bg); font-size: 9.5px; font-weight: 600;
			}
			.yrp-fabric-dia-head {
				padding: 9px 12px; border-top: 3px solid var(--subtle-accent, var(--control-bg));
				border-bottom: 1px solid var(--border-color); background: var(--bg-light-gray);
			}
			.yrp-fabric-dia-identity { display: flex; align-items: baseline; gap: 7px; }
			.yrp-fabric-dia-kicker { color: var(--primary); }
			.yrp-fabric-dia-name { color: var(--primary); font-size: 17px; font-weight: 700; }
			.yrp-fabric-allocation-head, .yrp-fabric-allocation-row {
				display: grid !important; grid-template-columns: minmax(90px,.9fr) minmax(120px,1.1fr);
				align-items: center; gap: 12px;
			}
			.yrp-fabric-allocation-head {
				padding: 7px 12px; border-bottom: 1px solid var(--border-color); color: var(--text-muted);
				font-size: 9px; font-weight: 700; letter-spacing: .07em; text-transform: uppercase;
			}
			.yrp-fabric-allocation-row {
				min-height: 54px; padding: 8px 12px; margin: 0; border-bottom: 1px solid var(--border-color);
			}
			.yrp-fabric-allocation-row .form-group { margin-bottom: 0; }
			.yrp-fabric-allocation-row .control-label { display: none; }
			.yrp-fabric-available strong { display: block; color: var(--text-color); font-size: 12.5px; font-weight: 500; }
			.yrp-fabric-available small { display: block; margin-top: 2px; color: var(--text-muted); font-size: 10px; }
			@media (max-width: 767px) {
				.yrp-fabric-allocation-head, .yrp-fabric-allocation-row { grid-template-columns: 1fr; }
			}
		</style>
	`);
	(quantity_fields || []).forEach((meta) => {
		const field = dialog.fields_dict[meta.fieldname];
		if (!field?.$wrapper) return;
		const stock_label = meta.stock_count > 1
			? `<small title="${frappe.utils.escape_html(meta.source_detail || "")}">${__("Stock")} ${meta.stock_index + 1}</small>`
			: "";
		field.$wrapper
			.addClass("yrp-fabric-allocation-row")
			.prepend(`<span class="yrp-fabric-available"><strong>${frappe.utils.escape_html(meta.available)}</strong>${stock_label}</span>`);
		field.$wrapper.find(".control-label").text(__("Quantity to receive"));
	});
}

function render_fabric_dialog(adapter, ctx, previous_dialog = null) {
	const fields = [];
	const matrix_states = [];
	// one record per qty input: drives collection, yarn total, overshoot check
	const manifest = [];
	const styled_quantity_fields = [];
	let d = null;

	const recompute_yarn = (i) => {
		const row = ctx.rows[i];
		if (row.manual_io) return;
		let total = 0;
		manifest.forEach((m) => {
			if (m.row === i) total += flt(d.get_value(m.fieldname)) || 0;
		});
		const total_yarn = row.ratio ? total / row.ratio : total;
		const yarns = row.yarns || [];
		if (yarns.length > 1) {
			yarns.forEach((yarn, yi) => {
				const qty = total_yarn * flt(yarn.ratio) / 100;
				d.set_value(`yarn_qty_${i}_${yi}`, Math.round(qty * 1000) / 1000);
			});
			return;
		}
		d.set_value(`yarn_qty_${i}`, Math.round(total_yarn * 1000) / 1000);
	};
	const recompute_knitting = (i, fieldname) => {
		recompute_yarn(i);
		const entry = manifest.find((m) => m.fieldname === fieldname);
		knitting_input_updates(entry, d.get_value(fieldname)).forEach(([input, qty]) => {
			d.set_value(input, qty);
		});
	};
	const push_manual_inputs = (row, i, qr, j, colour, output_default) => {
		if (!row.manual_io) return [];
		fields.push({
			fieldtype: "HTML",
			options: `<div class="text-muted small" style="margin:4px 0 2px;font-weight:600;">${__("Yarn deliverables")}</div>`,
		});
		return (qr.knitting_inputs || []).map((input, k) => {
			const colour_index = colour
				? (row.colour_options || []).indexOf(colour)
				: null;
			const suffix = colour_index == null ? "" : `_c${colour_index}`;
			const fieldname = `input_qty_${i}_${j}_${k}${suffix}`;
			const attrs = Object.values(input.attrs || {}).filter(Boolean);
			const label = [input.item, ...attrs].join(" · ");
			const suggested = colour
				? flt(output_default) * flt(input.qty_per_output)
				: (input.prefill ?? (flt(output_default) * flt(input.qty_per_output)));
			fields.push({
				fieldtype: "Float",
				label: `${label} (${input.uom || __("Qty")})`,
				fieldname,
				default: suggested || undefined,
			});
			return { key: input.key, fieldname, label, qty_per_output: input.qty_per_output };
		});
	};

	ctx.rows.forEach((row, i) => {
		fields.push({ fieldtype: "Section Break", label: `${row.cloth_item} (${row.production_detail})` });
		if (row.manual_io) {
			fields.push({
				fieldtype: "HTML",
				options: `<div class="alert alert-info small" style="margin-bottom:8px;">`
					+ `<b>${__("Knitting execution contract")}</b><br>`
					+ `${__("Enter the yarn you will deliver and the cloth quantity you expect back for every route. Items are restricted by the IPD matrix; quantities are editable.")}`
					+ `</div>`,
			});
		}
		if (row.kind === "identity" && row.treated_item && row.treated_item !== row.cloth_item) {
			fields.push({
				fieldtype: "HTML",
				options: `<div class="text-muted small">${__("Item")}: <b>${frappe.utils.escape_html(row.treated_item)}</b></div>`,
			});
		}
		if (row.kind === "conversion" && row.input_item) {
			// Rule-based conversion (Consume/Introduce): say what gets consumed —
			// each qty row below is one "consumed combo → produced combo" rule.
			fields.push({
				fieldtype: "HTML",
				options: `<div class="text-muted small">${__("Consumes")}: <b>${frappe.utils.escape_html(row.input_item)}</b> &rarr; ${__("produces")} <b>${frappe.utils.escape_html(row.cloth_item)}</b></div>`,
			});
		}

		const colour_options = row.colour_options || [];
		const reference_routed = Boolean(row.reference_routed);
		const multi_colour = row.kind === "knitting" && !reference_routed && row.has_colour
			&& colour_options.length > 0 && colour_options.length <= MAX_COLOUR_COLUMNS;
		const needs_colour_picker = row.kind === "knitting" && row.has_colour
			&& !multi_colour
			&& (!reference_routed || (row.qty_rows || []).some((qr) => !qr.knit_colour));

		if (row.kind === "knitting") {
			if (needs_colour_picker) {
				// too many colour choices for columns — single-colour fallback
				fields.push({
					fieldtype: "Autocomplete", label: __("Cloth Colour"), fieldname: `colour_${i}`,
					options: colour_options,
					default: row.greige_colour || undefined,
					get_query: () => {
						if (colour_options.length) {
							return {};
						}
						return row.colour_mapping
							? {
								query: "essdee_yrp.ipd_ui.search_attribute_detail_values",
								params: { mapping: row.colour_mapping },
							}
							: {
								query: "yrp.yrp.doctype.yrp_item.yrp_item.search_item_attribute_values",
								params: { attribute: essdee_yrp.get_colour_attribute() },
							};
					},
				});
			}
		}

		if (multi_colour) {
			// Legacy route: one column per physical knitting-output colour.
			fields.push({ fieldtype: "Section Break" });
			colour_options.forEach((colour, ci) => {
				if (ci > 0) fields.push({ fieldtype: "Column Break" });
				fields.push({
					fieldtype: "HTML",
					options: `<div style="font-weight:600;margin-bottom:4px;">${frappe.utils.escape_html(colour)}</div>`,
				});
				(row.qty_rows || []).forEach((qr, j) => {
					const fieldname = `qty_${i}_${j}_c${ci}`;
					const secondary_fieldname = `sec_qty_${i}_${j}_c${ci}`;
					const is_default_output = colour === row.greige_colour;
					const output_default = is_default_output && qr.prefill ? qr.prefill : 0;
					const row_label = qr.fabric_type ? `${qr.fabric_type} · ${qr.label}` : qr.label;
					fields.push({
						fieldtype: "Float", label: row_label, fieldname,
						default: is_default_output && qr.prefill ? qr.prefill : undefined,
						description: planning_description(row, qr),
						onchange: () => recompute_knitting(i, fieldname),
					});
					const sec_uom = qr.output_secondary_uom || row.secondary_uom || "";
					if (sec_uom) {
						fields.push({
							fieldtype: "Float", label: `${row_label} (${sec_uom})`, fieldname: secondary_fieldname,
							default: is_default_output && qr.secondary_prefill ? qr.secondary_prefill : undefined,
						});
					}
					const manualInputs = push_manual_inputs(row, i, qr, j, colour, output_default);
					manifest.push({
						fieldname,
						secondary_fieldname: sec_uom ? secondary_fieldname : null,
						row: i, key: qr.key,
						matrix_key: qr.matrix_key || qr.key,
						fabric_type: qr.fabric_type || "",
						out_attrs: qr.out_attrs,
						colour, label: row_label, balance: qr.balance, available: qr.available,
						cloth_qty: is_default_output ? flt(qr.prefill) : 0,
						manual_inputs: manualInputs,
					});
				});
			});
			fields.push({ fieldtype: "Section Break" });
		} else {
			const qty_rows = row.qty_rows || [];
			// The manifest entry is IDENTICAL in both layouts (fieldname keeps the
			// original qty_rows index j) — only the visual arrangement differs, so
			// the primary_action payload is unchanged.
			const push_qty_field = (qr, j, label, visual = null) => {
				const fieldname = `qty_${i}_${j}`;
				const secondary_fieldname = `sec_qty_${i}_${j}`;
				const display_label = qr.fabric_type && !String(label || "").includes(qr.fabric_type)
					? `${qr.fabric_type} · ${label}`
					: label;
				fields.push({
					fieldtype: "Float", label: visual ? __("Quantity to receive") : display_label, fieldname,
					default: qr.prefill || undefined,
					description: visual ? undefined : planning_description(row, qr),
					onchange: row.kind === "knitting" ? () => recompute_knitting(i, fieldname) : undefined,
				});
				const sec_uom = qr.output_secondary_uom || row.secondary_uom || "";
				if (sec_uom) {
					fields.push({
						fieldtype: "Float",
						label: `${display_label} (${sec_uom})`,
						fieldname: secondary_fieldname,
						default: qr.secondary_prefill || undefined,
					});
				}
				if (visual) {
					styled_quantity_fields.push({
						fieldname,
						available: fabric_available_output(qr),
						stock_index: visual.stock_index,
						stock_count: visual.stock_count,
						source_detail: planning_description(row, qr),
					});
				}
				push_manifest_entry(qr, j, push_manual_inputs(row, i, qr, j, null, qr.prefill || 0), sec_uom ? secondary_fieldname : null);
			};
			const push_manifest_entry = (qr, j, manualInputs, secondaryFieldname = null) => {
				manifest.push({
					fieldname: `qty_${i}_${j}`,
					secondary_fieldname: secondaryFieldname || `sec_qty_${i}_${j}`,
					row: i, key: qr.key,
					matrix_key: qr.matrix_key || qr.key,
					fabric_type: qr.fabric_type || "",
					out_attrs: qr.out_attrs,
					colour: qr.knit_colour || null,
					label: qr.fabric_type ? `${qr.fabric_type} · ${qr.label}` : qr.label,
					balance: qr.balance,
					available: qr.source_available ?? qr.available,
					source_available: qr.source_available,
					source_pool_key: qr.source_pool_key,
					reference_item_variant: qr.reference_item_variant || null,
					source_item_variant: qr.source_item_variant || null,
					cloth_qty: flt(qr.prefill),
					manual_inputs: manualInputs,
				});
			};

			// Colour-section layout (2026-07-08): big multi-row popups group by the
			// server's `section` (the Colour part of each rule) with the short
			// `row_label` (the Dia part) on each input. Never for the knitting
			// branch above, never for small/flat lists.
			const sections = build_colour_dia_sections(qty_rows);
			const sectionable = (
				["conversion", "dyeing", "compacting", "identity"].includes(row.kind)
				|| reference_routed
			)
				&& (reference_routed || qty_rows.length > 6)
				&& sections.length > 1
				&& qty_rows.every((qr) => qr.section != null);

			const previous_state = (previous_dialog?._fabric_matrix_states || [])
				.find((state) => state.fabric_row === row.fabric_row);
			const matrix_state = essdee_yrp.create_fabric_matrix_state(row, ctx.attributes, previous_state);
			if (matrix_state) {
				const fieldname = `fabric_matrix_${i}`;
				fields.push({ fieldtype: "HTML", fieldname });
				qty_rows.forEach((qr, j) => push_manifest_entry(qr, j, []));
				matrix_states.push(Object.assign(matrix_state, { row: i, fieldname }));
			} else if (sectionable) {
				sections.forEach((sec, si) => {
					if (si % FABRIC_COLOUR_CARDS_PER_ROW === 0) {
						fields.push({ fieldtype: "Section Break" });
					} else {
						fields.push({ fieldtype: "Column Break" });
					}
					fields.push({
						fieldtype: "HTML",
						options: `<div class="yrp-fabric-colour-head">`
							+ `<span><small class="yrp-fabric-colour-kicker">${__("Colour")}</small>`
							+ `<strong class="yrp-fabric-colour-name">${frappe.utils.escape_html(sec.name)}</strong></span>`
							+ `<small class="yrp-fabric-entry-count">${sec.items.length} ${__("entries")}</small>`
							+ `</div>`,
					});
					sec.dia_groups.forEach((dia) => {
						fields.push({
							fieldtype: "HTML",
							options: `<div class="yrp-fabric-dia-head">`
								+ `<span class="yrp-fabric-dia-identity"><small class="yrp-fabric-dia-kicker">${__("Dia")}</small>`
								+ `<strong class="yrp-fabric-dia-name">${frappe.utils.escape_html(dia.name)}</strong></span>`
								+ `<small class="yrp-fabric-dia-count">${dia.items.length} ${dia.items.length === 1 ? __("entry") : __("entries")}</small>`
								+ `</div>`
								+ `<div class="yrp-fabric-allocation-head"><span>${__("Available output")}</span><span>${__("Quantity to receive")}</span></div>`,
						});
						dia.items.forEach(([qr, j], stock_index) => push_qty_field(
							qr,
							j,
							qr.row_label || qr.label,
							{ stock_index, stock_count: dia.items.length },
						));
					});
				});
				fields.push({ fieldtype: "Section Break" });
			} else {
				qty_rows.forEach((qr, j) => push_qty_field(qr, j, qr.label));
			}
		}

		if (row.kind === "knitting" && !row.manual_io && !reference_routed && (row.yarns || []).length <= 1) {
			fields.push({
				fieldtype: "Float", label: __("Yarn (deliverable) Kg"), fieldname: `yarn_qty_${i}`,
			});
		} else if (row.kind === "knitting" && !row.manual_io && !reference_routed) {
			fields.push({
				fieldtype: "Section Break",
				label: __("Calculated Yarn Deliverables"),
			});
			(row.yarns || []).forEach((yarn, yi) => {
				fields.push({
					fieldtype: "Float",
					label: `${yarn.yarn_item} (${flt(yarn.ratio, 3)}%)`,
					fieldname: `yarn_qty_${i}_${yi}`,
					read_only: 1,
				});
			});
		}
	});

	const dialog_options = {
		title: __("Calculate Fabric Deliverables — {0}", [adapter.title]),
		size: matrix_states.some((state) => state.matrices.some((matrix) => matrix.columns.length > 4))
			? "extra-large"
			: "large",
		fields,
		primary_action_label: __("Calculate"),
		primary_action(values) {
			matrix_states.forEach((state) => {
				state.values.forEach((qty, j) => {
					values[`qty_${state.row}_${j}`] = qty;
				});
				(state.secondaryValues || []).forEach((secQty, j) => {
					values[`sec_qty_${state.row}_${j}`] = secQty;
				});
			});
			const rows = [];
			let missing_colour = null;
			let missing_output = null;
			let missing_input = null;
			ctx.rows.forEach((row, i) => {
				const entries = [];
				manifest.forEach((m) => {
					if (m.row !== i) return;
					const qty = flt(values[m.fieldname]);
					const secondary_qty = m.secondary_fieldname ? flt(values[m.secondary_fieldname]) : 0;
					const inputs = (m.manual_inputs || []).map((input) => ({
						key: input.key,
						qty: flt(values[input.fieldname]),
					}));
					if ((!qty || qty <= 0) && inputs.some((input) => input.qty > 0)) {
						missing_output = m.label;
						return;
					}
					if (!qty || qty <= 0) return;
					const line = {
						key: m.key,
						matrix_key: m.matrix_key || m.key,
						out_attrs: m.out_attrs,
						qty,
					};
					if (m.fabric_type) line.fabric_type = m.fabric_type;
					if (secondary_qty > 0) line.secondary_qty = secondary_qty;
					if (m.source_item_variant) line.source_item_variant = m.source_item_variant;
					if (frappe.yrp.attribute_value(m.colour)) line.colour = frappe.yrp.attribute_value(m.colour);
					if (row.manual_io) {
						if (!inputs.some((input) => input.qty > 0)) {
							missing_input = m.label;
							return;
						}
						line.inputs = inputs;
					}
					entries.push(line);
				});
				if (!entries.length) return;
				const fallback_colour = values[`colour_${i}`] || null;
				if (row.kind === "knitting" && row.has_colour) {
					if (entries.some((line) => !frappe.yrp.attribute_value(line.colour)) && !fallback_colour) {
						missing_colour = row.cloth_item;
						return;
					}
				}
				rows.push({
					fabric_row: row.fabric_row,
					colour: fallback_colour,
					yarn_qty: !row.manual_io && !row.reference_routed && (row.yarns || []).length <= 1
						? values[`yarn_qty_${i}`] || null
						: null,
					entries,
				});
			});
			if (missing_output) {
				frappe.msgprint(__("Enter the expected cloth quantity for {0}.", [missing_output]));
				return;
			}
			if (missing_input) {
				frappe.msgprint(__("Enter at least one yarn deliverable quantity for {0}.", [missing_input]));
				return;
			}
			if (missing_colour) {
				frappe.msgprint(__("Select the cloth Colour for {0}.", [missing_colour]));
				return;
			}
			if (!rows.length) {
				frappe.msgprint(__("Enter a quantity for at least one row."));
				return;
			}
			adapter.submit({ rows, source_process: ctx.source_process?.value || null }).then(() => d.hide());
		},
	};
	if ((ctx.source_process_options || []).length) {
		dialog_options.secondary_action_label = __("Fill Quantity");
		dialog_options.secondary_action = () => {
			const picker = new frappe.ui.Dialog({
				title: __("Fill Quantity from Process GRNs"),
				fields: [{
					fieldtype: "Select",
					fieldname: "source_process",
					label: __("Source Process"),
					options: ctx.source_process_options,
					default: ctx.source_process?.value
						|| ctx.source_process_options[0]?.value,
					reqd: 1,
				}],
				primary_action_label: __("Fill"),
				primary_action(values) {
					picker.hide();
					open_fabric_calculate(adapter, values.source_process, d);
				},
			});
			picker.show();
		};
	}
	d = new frappe.ui.Dialog(dialog_options);
	d.show();
	d._fabric_matrix_states = matrix_states;
	matrix_states.forEach((state) => {
		essdee_yrp.mount_fabric_matrices(d.fields_dict[state.fieldname].$wrapper[0], state);
	});
	apply_fabric_dialog_hierarchy(d, styled_quantity_fields);
	// Pre-filled balances must reflect in the auto yarn figure immediately,
	// not only after the first manual edit.
	ctx.rows.forEach((row, i) => {
		if (row.kind === "knitting") recompute_yarn(i);
	});
}

function planning_description(row, qty_row) {
	if (qty_row.source_process) {
		const message = `${__("Available from {0} GRNs", [qty_row.source_process])}: `
			+ `${flt(qty_row.source_available || 0, 3)} ${__("Kg")}`;
		return qty_row.source_shared
			? `${message} · ${__("Shared input — allocate it across these rows")}`
			: message;
	}
	if (row.kind !== "knitting" || qty_row.program == null) return undefined;
	const kg = (value) => `${flt(value || 0, 3)} ${__("Kg")}`;
	return [
		`${__("Lot program")}: ${kg(qty_row.program)}`,
		`${__("Already ordered")}: ${kg(qty_row.ordered)}`,
		`${__("Balance")}: ${kg(qty_row.balance)}`,
	].join(" · ");
}

frappe.provide("essdee_yrp.work_order_calculate");
Object.assign(essdee_yrp.work_order_calculate, {
	call_message,
	open_fabric_calculate,
	show_fabric_calculate,
	open_garment_calculate,
	show_garment_calculate,
});

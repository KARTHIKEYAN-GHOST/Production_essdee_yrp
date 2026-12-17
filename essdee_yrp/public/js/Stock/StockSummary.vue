<template>
	<div ref="root" class="stock-summary">
		<div class="row align-items-end mb-3">
			<div class="lot-control col-md-2"></div>
			<div class="item-control col-md-2"></div>
			<div class="variant-control col-md-2"></div>
			<div class="warehouse-control col-md-2"></div>
			<div class="received-type-control col-md-2"></div>
			<div class="col-md-2 d-flex gap-2 pb-2">
				<button class="btn btn-primary btn-sm" @click="generate">Generate</button>
				<button class="btn btn-default btn-sm" @click="paste_lots">Paste Lots</button>
				<button class="btn btn-default btn-sm" @click="toggle_all">
					{{ all_selected ? "Clear" : "Select All" }}
				</button>
			</div>
		</div>

		<div v-if="loading" class="text-muted py-4">{{ __("Loading stock…") }}</div>
		<div v-else-if="rows.length" class="table-responsive">
			<div class="mb-3 d-flex flex-wrap gap-2">
				<button class="btn btn-primary btn-sm" @click="bulk_entry">Create Stock Entry</button>
				<button class="btn btn-default btn-sm" @click="reconcile">Reconcile to Zero</button>
				<button class="btn btn-default btn-sm" @click="transfer_lot">Transfer Lot</button>
				<button class="btn btn-default btn-sm" @click="reduce">Create Stock Reduction</button>
				<button class="btn btn-default btn-sm" @click="reconcile_secondary">Reconcile Secondary to Zero</button>
				<button class="btn btn-default btn-sm" @click="reduce_secondary">Reduce Secondary Stock</button>
			</div>
			<table class="table table-sm table-bordered">
				<thead>
					<tr>
						<th></th><th>#</th><th>Lot</th><th>Item</th><th>Variant</th>
						<th>Warehouse</th><th>Received Type</th><th class="text-right">Balance</th>
						<th class="text-right">Secondary Qty</th><th class="text-right">Rate</th><th></th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="(row, index) in display_rows" :key="row.key">
						<td><input type="checkbox" :checked="selected_indexes.has(index)" @change="toggle_row(index)" /></td>
						<td>{{ index + 1 }}</td>
						<td>{{ row.lot }}</td><td>{{ row.item_name }}</td><td>{{ row.item }}</td>
						<td>{{ row.warehouse }}</td><td>{{ row.received_type }}</td>
						<td class="text-right">{{ row.balance }}</td>
						<td class="text-right">{{ row.secondary_qty || "-" }}</td>
						<td class="text-right">{{ row.rate }}</td>
						<td><button class="btn btn-default btn-xs" @click="single_entry(rows[index])">Create</button></td>
					</tr>
				</tbody>
			</table>
		</div>
		<div v-else-if="generated" class="text-muted py-4">{{ __("No matching stock balance.") }}</div>
	</div>
</template>

<script setup>
import { computed, onMounted, ref, shallowRef } from "vue";

const METHOD = "essdee_yrp.essdee_yrp.doctype.sd_yrp_stock_summary.sd_yrp_stock_summary.";
const root = ref(null);
const rows = shallowRef([]);
const selected_indexes = ref(new Set());
const selected = computed(() => rows.value.filter((_, index) => selected_indexes.value.has(index)));
const loading = ref(false);
const generated = ref(false);
const controls = {};
const control_doc = {};

const display_rows = computed(() => rows.value.map((row, index) => ({
	...row,
	key: row_key(row, index),
	balance: `${format_number(row.bal_qty)} ${row.stock_uom || ""}`,
	rate: format_currency(row.val_rate),
})));
const all_selected = computed(() => rows.value.length && selected_indexes.value.size === rows.value.length);

onMounted(async () => {
	await frappe.model.with_doctype("SD YRP Lot MultiSelect");
	make_control("lot", ".lot-control", {
		fieldtype: "Table MultiSelect", label: "Lot", options: "SD YRP Lot MultiSelect",
	});
	make_control("item", ".item-control", { fieldtype: "Link", label: "Item", options: "Item" });
	make_control("item_variant", ".variant-control", {
		fieldtype: "Link", label: "Item Variant", options: "Item",
	});
	make_control("warehouse", ".warehouse-control", {
		fieldtype: "Link", label: "Warehouse", options: "Warehouse",
	});
	make_control("received_type", ".received-type-control", {
		fieldtype: "Link", label: "Received Type", options: "YRP Received Type",
	});
});

function make_control(name, selector, df) {
	const parent = $(root.value).find(selector).empty();
	controls[name] = frappe.ui.form.make_control({
		parent,
		df: { fieldname: name, ...df },
		doc: control_doc,
		render_input: true,
	});
}

function call(method, args) {
	return new Promise((resolve, reject) => {
		frappe.call({
			method: METHOD + method,
			args,
			callback: (response) => resolve(response.message),
			error: reject,
		});
	});
}

async function generate() {
	loading.value = true;
	selected_indexes.value = new Set();
	try {
		rows.value = (await call("get_stock_summary", {
			lot: controls.lot.get_value(),
			item: controls.item.get_value(),
			item_variant: controls.item_variant.get_value(),
			warehouse: controls.warehouse.get_value(),
			received_type: controls.received_type.get_value(),
		})) || [];
		generated.value = true;
	} finally {
		loading.value = false;
	}
}

function toggle_all() {
	selected_indexes.value = all_selected.value ? new Set() : new Set(rows.value.keys());
}

function toggle_row(index) {
	if (!selected_indexes.value.delete(index)) selected_indexes.value.add(index);
}

function require_selection() {
	if (!selected.value.length) frappe.throw(__("Select at least one stock row."));
	const warehouses = [...new Set(selected.value.map((row) => row.warehouse))];
	if (warehouses.length !== 1) frappe.throw(__("Select stock from one Warehouse at a time."));
	return warehouses[0];
}

function purpose_dialog(action) {
	const dialog = new frappe.ui.Dialog({
		title: __("Select Purpose"),
		fields: [{
			fieldname: "purpose", fieldtype: "Select", label: "Purpose", reqd: 1,
			options: ["Send to Warehouse", "Material Receipt", "Material Issue", "Material Consumed"],
		}],
		primary_action_label: __("Continue"),
		primary_action(values) { dialog.hide(); action(values.purpose); },
	});
	dialog.show();
}

function location_dialog(purpose, warehouse, action) {
	const fields = [];
	if (purpose !== "Material Receipt") {
		fields.push({ fieldname: "from_warehouse", fieldtype: "Link", options: "Warehouse", label: "From Warehouse", reqd: 1, default: warehouse });
	}
	if (["Material Receipt", "Send to Warehouse"].includes(purpose)) {
		fields.push({ fieldname: "to_warehouse", fieldtype: "Link", options: "Warehouse", label: "To Warehouse", reqd: 1, default: purpose === "Material Receipt" ? warehouse : null });
	}
	const dialog = new frappe.ui.Dialog({
		title: __("Stock Entry Locations"), fields,
		primary_action_label: __("Create Draft"),
		primary_action(values) { dialog.hide(); action(values); },
	});
	dialog.show();
}

function open_doc(doctype, name) {
	if (name) frappe.set_route("Form", doctype, name);
}

function open_doc_in_new_tab(doctype, name) {
	if (name) window.open(frappe.utils.get_form_link(doctype, name), "_blank");
}

function parse_lot_names(text, format) {
	const separator = format === "Comma separated" ? /,/ : /[\t\r\n]+/;
	return [...new Set(String(text || "").split(separator).map((name) => name.trim()).filter(Boolean))];
}

function paste_lots() {
	const dialog = new frappe.ui.Dialog({
		title: __("Paste Lots"),
		fields: [
			{ fieldname: "format", fieldtype: "Select", label: "Format", options: ["One per line", "Comma separated"], default: "One per line" },
			{ fieldname: "lots", fieldtype: "Small Text", label: "Lots", reqd: 1 },
		],
		primary_action_label: __("Add Lots"),
		async primary_action(values) {
			const names = parse_lot_names(values.lots, values.format);
			const { message } = await frappe.call({
				method: "frappe.client.get_list",
				args: { doctype: "SD YRP Lot", filters: { name: ["in", names] }, fields: ["name"], limit_page_length: 0 },
			});
			const found = (message || []).map((row) => row.name);
			const missing = names.filter((name) => !found.includes(name));
			const current = (controls.lot.get_value() || []).map((row) => row.lot);
			const lots = [...new Set([...current, ...names.filter((name) => found.includes(name))])];
			await controls.lot.set_value(lots.map((lot) => ({ lot })));
			dialog.hide();
			if (missing.length) {
				frappe.msgprint({ title: __("Lots not found"), indicator: "orange", message: missing.join(", ") });
			}
		},
	});
	dialog.show();
}

function bulk_entry() {
	const warehouse = require_selection();
	purpose_dialog((purpose) => location_dialog(purpose, warehouse, async (locations) => {
		open_doc("YRP Stock Entry", await call("create_bulk_stock_entry", {
			locations, selected_items: selected.value, purpose,
		}));
	}));
}

function single_entry(row) {
	purpose_dialog((purpose) => location_dialog(purpose, row.warehouse, async (locations) => {
		const values = {
			...row, ...locations, purpose,
			item_variant: row.item,
			qty: row.bal_qty,
			uom: row.stock_uom,
			posting_date: frappe.datetime.get_today(),
			posting_time: frappe.datetime.now_time(),
		};
		open_doc("YRP Stock Entry", await call("create_stock_entry", { stock_values: values }));
	}));
}

function reconcile() {
	const warehouse = require_selection();
	frappe.confirm(__("Create a Stock Reconciliation that sets the selected balances to zero?"), async () => {
		open_doc("YRP Stock Reconciliation", await call("stock_reconcile", { selected_items: selected.value, warehouse }));
	});
}

function reduce() {
	const warehouse = require_selection();
	frappe.confirm(__("Create a Stock Update draft for the selected balances?"), async () => {
		open_doc_in_new_tab("YRP Stock Update", await call("reduce_stock", { selected_items: selected.value, warehouse }));
	});
}

const SECONDARY_RECONCILIATION = "YRP Secondary Stock Reconciliation";

async function secondary_stock_rows() {
	const warehouse = require_selection();
	return { warehouse, entries: await call("get_secondary_stock_rows", { selected_items: selected.value, warehouse }) };
}

async function reconcile_secondary() {
	const { warehouse, entries } = await secondary_stock_rows();
	frappe.confirm(__("Create a Secondary Stock Reconciliation that sets the selected secondary balances to zero?"), async () => {
		open_doc(SECONDARY_RECONCILIATION, await call("reconcile_secondary_stock", { warehouse, entries }));
	});
}

async function reduce_secondary() {
	const { warehouse, entries } = await secondary_stock_rows();
	const dialog = new frappe.ui.Dialog({
		title: __("Reduce Secondary Stock"),
		size: "large",
		fields: [{
			fieldname: "entries", fieldtype: "Table", label: "Secondary Stock", cannot_add_rows: true, cannot_delete_rows: true, in_place_edit: true,
			data: entries.map((entry) => ({ ...entry, reduce_qty: 0 })),
			fields: [
				{ fieldname: "item", fieldtype: "Data", label: "Item", in_list_view: 1, read_only: 1, columns: 4 },
				{ fieldname: "secondary_uom", fieldtype: "Data", label: "Secondary UOM", in_list_view: 1, read_only: 1, columns: 2 },
				{ fieldname: "current_qty", fieldtype: "Float", label: "In Stock", in_list_view: 1, read_only: 1, columns: 2 },
				{ fieldname: "reduce_qty", fieldtype: "Float", label: "Reduce By", in_list_view: 1, columns: 2 },
			],
		}],
		primary_action_label: __("Create Draft"),
		async primary_action(values) {
			const reductions = (values.entries || []).filter((entry) => Number(entry.reduce_qty) > 0);
			if (!reductions.length) frappe.throw(__("Enter a Secondary Qty to reduce."));
			dialog.hide();
			open_doc(SECONDARY_RECONCILIATION, await call("reconcile_secondary_stock", { warehouse, entries: reductions }));
		},
	});
	dialog.show();
}

function transfer_lot() {
	require_selection();
	const dialog = new frappe.ui.Dialog({
		title: __("Transfer to Lot"),
		fields: [{ fieldname: "lot", fieldtype: "Link", options: "SD YRP Lot", label: "Target Lot", reqd: 1 }],
		primary_action_label: __("Create Draft"),
		async primary_action(values) {
			dialog.hide();
			open_doc("SD YRP Lot Transfer", await call("lot_transfer_items", {
				selected_items: selected.value, transfer_lot: values.lot,
			}));
		},
	});
	dialog.show();
}

function row_key(row, index) {
	return [row.item, row.warehouse, row.lot, row.received_type, index].join("::");
}
// Plain text: frappe.format returns HTML, which the table would print as tags.
function format_number(value) { return window.format_number(value || 0, null, 3); }
function format_currency(value) { return window.format_currency(value || 0); }
</script>

<style scoped>
.stock-summary .gap-2 { gap: 0.5rem; }
.stock-summary th { white-space: nowrap; }
</style>

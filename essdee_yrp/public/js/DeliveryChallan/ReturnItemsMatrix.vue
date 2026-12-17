<template>
	<div ref="root" class="essdee-dc-return">
		<div v-if="hasReceivedType" class="received-type-control mb-3"></div>
		<div class="table-responsive">
			<table class="table table-sm table-bordered">
				<thead>
					<tr>
						<th>
							<input type="checkbox" @change="selectAll($event.target.checked)" />
						</th>
						<th>{{ __("Item Variant") }}</th>
						<th>{{ __("DC Qty") }}</th>
						<th>{{ __("Consumed") }}</th>
						<th>{{ __("Returned") }}</th>
						<th>{{ __("Returnable") }}</th>
						<th v-if="showsSecondary">{{ __("Returnable Secondary") }}</th>
						<th style="min-width: 130px">{{ __("Return Qty") }}</th>
						<th v-if="showsSecondary" style="min-width: 150px">{{ __("Secondary Qty") }}</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="(row, index) in items" :key="row.delivery_challan_item">
						<td>
							<input
								type="checkbox"
								:checked="Number(row.return_quantity) > 0"
								@change="selectRow(row, $event.target.checked)"
							/>
						</td>
						<td>
							<strong>{{ row.item_variant }}</strong>
							<div class="text-muted small">{{ row.uom || "" }}</div>
						</td>
						<td>{{ format(row.delivered_quantity) }}</td>
						<td>{{ format(row.consumed_quantity) }}</td>
						<td>{{ format(row.already_returned) }}</td>
						<td>{{ format(row.returnable_quantity) }}</td>
						<td v-if="showsSecondary">{{ returnableSecondaryText(row.returnable_secondary) || "-" }}</td>
						<td>
							<input
								v-model.number="row.return_quantity"
								class="form-control input-sm"
								type="number"
								min="0"
								:max="row.returnable_quantity"
								step="0.001"
							/>
						</td>
						<td v-if="showsSecondary">
							<div v-for="entry in rowSecondary(row)" :key="entry.uom" class="d-flex align-items-center mb-1" style="gap: 6px">
								<input
									class="form-control input-sm"
									type="number"
									min="0"
									step="1"
									:value="entry.qty || ''"
									@input="setSecondary(row, entry.uom, $event.target.value)"
								/>
								<span class="text-muted small">{{ entry.uom }}</span>
							</div>
						</td>
					</tr>
				</tbody>
			</table>
		</div>
	</div>
</template>

<script setup>
import { computed, nextTick, ref } from "vue";

import {
	exceedsReturnableSecondary,
	hasRequiredSecondaryQuantity,
	returnableSecondaryText,
	secondaryEntries,
	secondaryRule,
	setSecondaryEntries,
} from "../secondary_uom/Stock/secondaryQuantities.mjs";

const root = ref(null);
const items = ref([]);
const hasReceivedType = ref(false);
const defaultReceivedType = ref("");
let receivedTypeControl = null;
const showsSecondary = computed(() => items.value.some((row) => row.secondary_uoms?.uoms?.length));

function rowSecondary(row) {
	return secondaryEntries(row, secondaryRule(row.secondary_uoms));
}

function setSecondary(row, uom, value) {
	setSecondaryEntries(row, rowSecondary(row).map((entry) => (entry.uom === uom ? { uom, qty: Number(value) || 0 } : entry)));
}

function __(message, replace) {
	return frappe._ ? frappe._(message, replace) : message;
}

async function load_data(data) {
	items.value = JSON.parse(JSON.stringify(data?.items || []));
	hasReceivedType.value = Boolean(data?.has_received_type);
	defaultReceivedType.value = data?.default_received_type || "";
	await nextTick();
	if (!hasReceivedType.value || !root.value) return;
	const parent = $(root.value).find(".received-type-control");
	parent.empty();
	receivedTypeControl = frappe.ui.form.make_control({
		parent,
		df: {
			fieldname: "received_type",
			fieldtype: "Link",
			options: "YRP Received Type",
			label: __("Return Received Type"),
			reqd: 1,
		},
		render_input: true,
	});
	await receivedTypeControl.set_value(defaultReceivedType.value);
}

function selectRow(row, checked) {
	row.return_quantity = checked ? Number(row.returnable_quantity || 0) : 0;
}

function selectAll(checked) {
	for (const row of items.value) selectRow(row, checked);
}

function format(value) {
	return Number(value || 0).toLocaleString(undefined, {maximumFractionDigits: 3});
}

function get_data() {
	const selected = items.value.filter((row) => Number(row.return_quantity || 0) > 0);
	if (!selected.length) frappe.throw(__("Enter at least one Return Qty."));
	for (const row of selected) {
		if (Number(row.return_quantity) > Number(row.returnable_quantity) + 0.0001) {
			frappe.throw(__("Return Qty for {0} exceeds the returnable quantity.", [row.item_variant]));
		}
		const rule = secondaryRule(row.secondary_uoms);
		if (!hasRequiredSecondaryQuantity(row, rule)) {
			frappe.throw(__("Enter the Secondary Qty for {0} in {1}.", [row.item_variant, rule.mandatory.join(__(" or "))]));
		}
		if (exceedsReturnableSecondary(row, row.returnable_secondary)) {
			frappe.throw(__("Secondary Qty for {0} exceeds the returnable {1}.", [row.item_variant, returnableSecondaryText(row.returnable_secondary)]));
		}
	}
	const receivedType = receivedTypeControl?.get_value() || defaultReceivedType.value;
	if (hasReceivedType.value && !receivedType) {
		frappe.throw(__("Select Return Received Type."));
	}
	return {items: selected, received_type: receivedType};
}

defineExpose({ load_data, get_data });
</script>

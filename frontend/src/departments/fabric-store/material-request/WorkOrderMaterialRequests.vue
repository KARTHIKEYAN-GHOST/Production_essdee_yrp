<template>
	<div class="mr-tab">
		<header class="mr-tab__head">
			<div>
				<h3>Material Requests ({{ rows.length }})</h3>
				<p>Create one or more Material Requests for this Work Order, then create Delivery Challans or Stock Entries while submitted.</p>
			</div>
			<Button v-if="canCreate" label="Create Material Request" icon="pi pi-plus" size="small" @click="emit('create')" />
		</header>

		<div v-if="!rows.length" class="mr-tab__empty">No Material Requests created for this Work Order yet.</div>
		<div v-else class="mr-tab__table-wrap">
			<table class="mr-tab__table">
				<thead>
					<tr>
						<th>Material Request</th>
						<th>Date</th>
						<th>Status</th>
						<th class="mr-num">Items</th>
						<th class="mr-num">Requested</th>
						<th class="mr-num">Delivered</th>
						<th>DC / Stock Entries</th>
						<th class="mr-actions-col">Action</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="row in rows" :key="row.name" class="mr-tab__row" @click="emit('open', row)">
						<td>
							<strong class="mr-link">{{ row.name }}</strong>
							<small v-if="row.comments" class="mr-note">{{ row.comments }}</small>
						</td>
						<td>{{ formatDisplayDate(row.posting_date) }}</td>
						<td><DocumentStatusBadge :docstatus="row.docstatus" /></td>
						<td class="mr-num">{{ row.item_count }}</td>
						<td class="mr-num"><strong>{{ formatQty(row.total_requested_qty) }}</strong> <small v-if="row.uom">{{ row.uom }}</small></td>
						<td class="mr-num">{{ formatQty(row.total_delivered_qty) }}</td>
						<td>
							<span v-if="!row.delivery_challans?.length && !row.stock_entries?.length" class="mr-muted">—</span>
							<div v-else class="mr-dc-list">
								<button
									v-for="dc in row.delivery_challans || []"
									:key="dc.name"
									type="button"
									class="mr-dc-pill"
									:class="{ 'mr-dc-pill--cancelled': Number(dc.docstatus) === 2 }"
									@click.stop="emit('open-dc', dc.name)"
								>
									{{ dc.name }}
								</button>
								<button
									v-for="se in row.stock_entries || []"
									:key="se.name"
									type="button"
									class="mr-dc-pill mr-se-pill"
									:class="{ 'mr-dc-pill--cancelled': Number(se.docstatus) === 2 }"
									@click.stop="emit('open-stock-entry', se)"
								>
									{{ se.name }}
								</button>
							</div>
						</td>
						<td class="mr-actions-col" @click.stop>
							<div v-if="Number(row.docstatus) === 1 && (canCreateDc || canCreateStockEntry)" class="mr-row-actions">
								<Button
									v-if="canCreateDc"
									label="Create DC"
									icon="pi pi-truck"
									size="small"
									severity="secondary"
									outlined
									@click="emit('create-dc', row)"
								/>
								<Button
									v-if="canCreateStockEntry"
									label="Stock Entry"
									icon="pi pi-box"
									size="small"
									severity="secondary"
									outlined
									@click="emit('create-stock-entry', row)"
								/>
							</div>
							<span v-else class="mr-muted">{{ Number(row.docstatus) === 0 ? "Submit first" : "—" }}</span>
						</td>
					</tr>
				</tbody>
			</table>
		</div>
	</div>
</template>

<script setup>
import Button from "primevue/button"

import DocumentStatusBadge from "../../../components/documents/DocumentStatusBadge.vue"
import { formatDisplayDate } from "../../../utils/dateFormat.js"
import { formatQty } from "./materialRequestViews.js"

defineProps({
	rows: { type: Array, default: () => [] },
	canCreate: { type: Boolean, default: false },
	canCreateDc: { type: Boolean, default: false },
	canCreateStockEntry: { type: Boolean, default: false },
})
const emit = defineEmits(["create", "open", "create-dc", "open-dc", "create-stock-entry", "open-stock-entry"])
</script>

<style scoped>
.mr-tab { display: grid; gap: 12px; }
.mr-tab__head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.mr-tab__head h3 { margin: 0; font-size: 14.5px; }
.mr-tab__head p { margin: 2px 0 0; color: var(--erp-text-muted); font-size: 12.5px; }
.mr-tab__empty { padding: 24px; border: 1px dashed var(--erp-border); border-radius: var(--erp-control-radius); color: var(--erp-text-muted); text-align: center; }
.mr-tab__table-wrap { width: 100%; overflow-x: auto; border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); background: var(--erp-surface); }
.mr-tab__table { width: 100%; border-collapse: collapse; font-size: 13px; }
.mr-tab__table th, .mr-tab__table td { padding: 9px 10px; border-bottom: 1px solid var(--erp-border); text-align: left; vertical-align: middle; }
.mr-tab__table th { background: var(--erp-surface-soft); color: var(--erp-text-muted); font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; }
.mr-tab__row { cursor: pointer; }
.mr-tab__row:hover td { background: var(--erp-surface-soft); }
.mr-link { color: var(--erp-accent-hover); }
.mr-note { display: block; color: var(--erp-text-muted); font-size: 11.5px; }
.mr-num { text-align: right !important; font-variant-numeric: tabular-nums; white-space: nowrap; }
.mr-actions-col { width: 225px; text-align: right !important; white-space: nowrap; }
.mr-row-actions { display: inline-flex; align-items: center; justify-content: flex-end; gap: 6px; }
.mr-muted { color: var(--erp-text-muted); font-size: 12px; }
.mr-fulfilled { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: var(--erp-pill-radius); background: var(--erp-success-soft, #e7f6ec); color: var(--erp-success, #166534); font-size: 11.5px; font-weight: 650; }
.mr-dc-list { display: flex; flex-wrap: wrap; gap: 4px; }
.mr-dc-pill { padding: 2px 7px; border: 1px solid var(--erp-border-strong); border-radius: var(--erp-pill-radius); background: var(--erp-surface-soft); color: var(--erp-accent-hover); font-size: 11.5px; font-weight: 600; cursor: pointer; }
.mr-dc-pill:hover { border-color: var(--erp-accent); }
.mr-dc-pill--cancelled { text-decoration: line-through; opacity: 0.6; }
</style>

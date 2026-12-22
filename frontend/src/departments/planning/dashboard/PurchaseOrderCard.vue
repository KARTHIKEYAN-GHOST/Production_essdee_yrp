<template>
	<Popover ref="popover" class="pd-po-popover" :dismissable="false">
		<div v-if="order" class="pd-po-card" role="dialog" :aria-label="`${order.name} details`" @mouseenter="cancelHide" @mouseleave="scheduleHide">
			<header class="pd-po-card__head">
				<strong>{{ order.name }}</strong>
				<span v-if="order.status" class="pd-status" :class="`pd-status--${statusTone(order.status)}`">{{ order.status }}</span>
			</header>
			<dl class="pd-po-card__meta">
				<div>
					<dt>Supplier</dt>
					<dd>{{ order.supplier || "—" }}</dd>
				</div>
				<div>
					<dt>Delivery Date</dt>
					<dd>{{ order.delivery_date ? formatDisplayDate(order.delivery_date) : "—" }}</dd>
				</div>
				<div v-if="order.transaction_date">
					<dt>PO Date</dt>
					<dd>{{ formatDisplayDate(order.transaction_date) }}</dd>
				</div>
			</dl>
			<table v-if="order.items?.length" class="pd-po-card__items">
				<thead>
					<tr>
						<th>Item</th>
						<th class="pd-number">Ordered</th>
						<th class="pd-number">Received</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="(item, idx) in order.items" :key="`${item.item_code}-${idx}`">
						<td>
							<span class="pd-po-card__item-name">{{ item.item_name || item.item_code }}</span>
							<small v-if="item.item_name && item.item_code && item.item_name !== item.item_code" class="pd-sub">{{ item.item_code }}</small>
						</td>
						<td class="pd-number">{{ formatQuantity(item.qty, item.uom === "Kg") }}<span v-if="item.uom" class="pd-unit">{{ item.uom }}</span></td>
						<td class="pd-number">{{ formatQuantity(item.received_qty, item.uom === "Kg") }}<span v-if="item.uom" class="pd-unit">{{ item.uom }}</span></td>
					</tr>
				</tbody>
			</table>
			<p v-else class="pd-po-card__empty">No items listed on this Purchase Order.</p>
			<footer class="pd-po-card__foot">Click PO to open</footer>
		</div>
	</Popover>
</template>

<script setup>
import Popover from "primevue/popover"
import { nextTick, onBeforeUnmount, ref } from "vue"

import { formatDisplayDate } from "../../../utils/dateFormat.js"
import { formatQuantity } from "./dashboardFormat.js"

/** Shared hover popover showing Purchase Order supplier, delivery date, PO date, and item lines. */
const popover = ref(null)
const order = ref(null)
let showTimer = null
let hideTimer = null

function statusTone(status) {
	if (status === "Completed" || status === "Closed") return "green"
	if (status === "Draft" || status === "To Receive" || status === "To Receive and Bill") return "amber"
	if (status === "Cancelled") return "red"
	return "blue"
}

function cancelHide() {
	clearTimeout(hideTimer)
}

function scheduleHide() {
	clearTimeout(showTimer)
	cancelHide()
	hideTimer = setTimeout(() => popover.value?.hide(), 140)
}

function hide() {
	clearTimeout(showTimer)
	cancelHide()
	popover.value?.hide()
}

function show(target, po) {
	if (!po) return
	cancelHide()
	clearTimeout(showTimer)
	showTimer = setTimeout(async () => {
		const isMoving = order.value && order.value.name !== po.name
		order.value = po
		if (isMoving) {
			popover.value?.hide()
			await nextTick()
		}
		popover.value?.show({ currentTarget: target }, target)
	}, 140)
}

onBeforeUnmount(() => {
	clearTimeout(showTimer)
	cancelHide()
})

defineExpose({ show, scheduleHide, hide })
</script>

<style>
.pd-po-popover { max-width: min(92vw, 440px); }
.pd-po-card { display: grid; gap: 10px; min-width: 280px; max-height: 60vh; overflow: auto; color: var(--erp-text); }
.pd-po-card__head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.pd-po-card__head strong { font-size: 13px; font-weight: 700; }
.pd-po-card__meta { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 8px 12px; margin: 0; padding: 8px 10px; background: var(--erp-surface-soft); border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); }
.pd-po-card__meta dt { color: var(--erp-text-muted); font-size: 10.5px; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; }
.pd-po-card__meta dd { margin: 2px 0 0; color: var(--erp-text); font-size: 12.5px; font-weight: 600; font-variant-numeric: tabular-nums; }
.pd-po-card__items { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 12px; font-variant-numeric: tabular-nums; border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); overflow: hidden; }
.pd-po-card__items th { padding: 6px 8px; color: var(--erp-text-secondary); font-size: 10.5px; font-weight: 700; letter-spacing: .03em; text-align: left; text-transform: uppercase; background: var(--erp-surface-muted); border-bottom: 1px solid var(--erp-border); }
.pd-po-card__items td { padding: 6px 8px; text-align: left; vertical-align: top; border-bottom: 1px solid var(--erp-border-subtle); }
.pd-po-card__items tbody tr:last-child td { border-bottom: 0; }
.pd-po-card__items .pd-number { text-align: right; white-space: nowrap; }
.pd-po-card__item-name { display: block; font-weight: 600; line-height: 1.3; }
.pd-po-card__empty { margin: 0; color: var(--erp-text-muted); font-size: 12px; }
.pd-po-card__foot { color: var(--erp-text-muted); font-size: 11px; }
</style>

<template>
	<Popover ref="popover" class="pd-po-popover" :dismissable="false">
		<div v-if="doc" class="pd-po-card" role="dialog" :aria-label="`${doc.name} details`" @mouseenter="cancelHide" @mouseleave="scheduleHide">
			<header class="pd-po-card__head">
				<strong>{{ doc.name }}</strong>
				<span v-if="badgeLabel" class="pd-status pd-status--process">{{ badgeLabel }}</span>
			</header>
			<dl class="pd-po-card__meta">
				<div>
					<dt>Supplier</dt>
					<dd>{{ doc.supplier || "—" }}</dd>
				</div>
				<div>
					<dt>{{ kind === "dc" ? "DC Date" : "GRN Date" }}</dt>
					<dd>{{ doc.posting_date ? formatDisplayDate(doc.posting_date) : "—" }}</dd>
				</div>
				<div v-if="referenceValue">
					<dt>{{ referenceLabel }}</dt>
					<dd>{{ referenceValue }}</dd>
				</div>
				<div v-if="kind === 'grn' && doc.supplier_document_no">
					<dt>Supplier Doc No</dt>
					<dd>{{ doc.supplier_document_no }}</dd>
				</div>
				<div v-if="kind === 'dc' && doc.from_location && doc.from_location !== doc.supplier">
					<dt>From</dt>
					<dd>{{ doc.from_location }}</dd>
				</div>
				<div v-if="doc.total_qty != null">
					<dt>{{ kind === "dc" ? "Total Delivered" : "Total Received" }}</dt>
					<dd>{{ formatQuantity(doc.total_qty, sharedUom === "Kg") }}<span v-if="sharedUom" class="pd-unit">{{ sharedUom }}</span></dd>
				</div>
			</dl>
			<table v-if="shownItems.length" class="pd-po-card__items">
				<thead>
					<tr>
						<th>Item</th>
						<th class="pd-number">{{ kind === "dc" ? "Delivered" : "Received" }}</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="(item, idx) in shownItems" :key="`${item.item}-${idx}`">
						<td><span class="pd-po-card__item-name">{{ item.item }}</span></td>
						<td class="pd-number">{{ formatQuantity(item.qty, item.uom === "Kg") }}<span v-if="item.uom" class="pd-unit">{{ item.uom }}</span></td>
					</tr>
				</tbody>
			</table>
			<p v-if="remainingItems > 0" class="pd-po-card__empty">+{{ remainingItems }} more item{{ remainingItems === 1 ? "" : "s" }}</p>
			<footer class="pd-po-card__foot">Click {{ kind === "dc" ? "DC" : "GRN" }} to open</footer>
		</div>
	</Popover>
</template>

<script setup>
import Popover from "primevue/popover"
import { computed, nextTick, onBeforeUnmount, ref } from "vue"

import { formatDisplayDate } from "../../../utils/dateFormat.js"
import { formatQuantity } from "./dashboardFormat.js"

/** Shared hover popover showing Delivery Challan or Goods Received Note details and item lines. */
const MAX_ITEMS = 8
const popover = ref(null)
const kind = ref("dc")
const doc = ref(null)
let showTimer = null
let hideTimer = null

const badgeLabel = computed(() => {
	if (!doc.value) return ""
	if (doc.value.process_name) return doc.value.process_name
	if (kind.value === "grn" && doc.value.against === "Purchase Order") return "Purchase Order"
	return ""
})

const referenceLabel = computed(() => {
	if (kind.value === "dc") return "Work Order"
	return doc.value?.against === "Purchase Order" ? "Purchase Order" : "Work Order"
})

const referenceValue = computed(() => (kind.value === "dc" ? doc.value?.work_order : doc.value?.against_id) || null)

const shownItems = computed(() => (doc.value?.items || []).slice(0, MAX_ITEMS))
const remainingItems = computed(() => Math.max((doc.value?.items?.length || 0) - MAX_ITEMS, 0))
const sharedUom = computed(() => {
	const uoms = [...new Set((doc.value?.items || []).map((item) => item.uom).filter(Boolean))]
	return uoms.length === 1 ? uoms[0] : ""
})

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

function show(target, docKind, entry) {
	if (!entry) return
	cancelHide()
	clearTimeout(showTimer)
	showTimer = setTimeout(async () => {
		const isMoving = doc.value && (doc.value.name !== entry.name || kind.value !== docKind)
		kind.value = docKind
		doc.value = entry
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

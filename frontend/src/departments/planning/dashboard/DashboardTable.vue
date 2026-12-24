<template>
	<section class="pd-panel pd-section" aria-label="Lot-wise table">
		<header class="pd-toolbar">
			<div>
				<h2>{{ isGrouped || isPpoOnlyView ? "PPOs" : "Lots" }}</h2>
				<p :data-count="sorted.length">{{ rangeText }} · sorted by {{ sortLabel }}<template v-if="isGrouped"> · {{ plural(rows.length, isPpoOnlyView ? "PPO" : "lot") }} grouped</template></p>
			</div>
			<div class="pd-toolbar__end">
				<label class="pd-check"><Checkbox v-model="isGrouped" binary input-id="pd-group-by-ppo" /><span>Group by PPO</span></label>
				<Button icon="pi pi-print" label="Print" size="small" severity="secondary" outlined :disabled="!sorted.length" data-dashboard-print-button @click="printDialogVisible = true" />
				<Button label="Copy CSV" size="small" severity="secondary" outlined @click="copy" />
			</div>
		</header>
		<div class="pd-table-wrap pd-table-wrap--scroll">
			<table class="pd-table pd-dash-table" :class="{ 'is-grouped': isGrouped, [`is-${tableMode}`]: tableMode !== 'default' }">
				<thead>
					<tr>
						<th class="pd-number">#</th>
						<th v-for="column in columns" :key="column.key" :class="{ 'pd-number': column.isNumber, 'pd-date': column.isDate }" :title="columnTitle(column)" :aria-sort="ariaSort(column.key)">
							<button type="button" class="pd-sort" :data-sort="column.key" @click="sortBy(column.key)">{{ columnLabel(column) }}<i>{{ sortMark(column.key) }}</i></button>
						</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="(row, index) in shown.rows" :key="rowKey(row)" :class="{ 'is-dispatched': row.status === 'Dispatched', 'is-unlinked': isUnlinked(row) }" :data-row="rowKey(row)">
						<td class="pd-number pd-muted">{{ index + 1 }}</td>
						<td>
							<RouterLink v-if="hasPurchaseOrders(row)" class="pd-link" :to="ppoRoute(row)" data-ppo-link>{{ row.ppo }}</RouterLink>
							<RouterLink v-else custom v-slot="{ href }" :to="ppoRoute(row)">
								<a :href="href" class="pd-link" data-ppo-link @click="onPpoClick($event, row)">{{ row.ppo }}</a>
							</RouterLink>
							<small v-if="hasPurchaseOrders(row) && ppoOnly(row).posting_date" class="pd-sub" data-posting-date>Posting Date {{ formatDisplayDate(ppoOnly(row).posting_date) }}</small>
						</td>
						<td v-if="!hideLotColumn" :class="isGrouped || hasPurchaseOrders(row) ? 'pd-lots-cell' : 'pd-lot-cell'">
							<template v-if="isGrouped">
								<template v-for="(lot, lotIndex) in linkedLots(row)" :key="lot.lot"><span v-if="lotIndex" class="pd-muted">, </span><RouterLink custom v-slot="{ href }" :to="lotRoute(lot.lot)"><a :href="href" class="pd-link" data-lot-link @click="onLotClick($event, lot)">{{ lot.lot }}</a></RouterLink></template>
							</template>
							<template v-if="isGrouped ? !row.lotCount : !row.lot">
								<span v-if="hasPurchaseOrders(row)" class="pd-purchase-orders" data-purchase-orders><RouterLink v-for="order in row.purchase_orders" :key="order.name" class="pd-link" :to="{ name: PLANNING_ROUTES.purchaseOrder, params: { purchaseOrderId: order.name } }" @mouseenter="poCard?.show($event.currentTarget, poDetail(order))" @mouseleave="poCard?.scheduleHide()" @focus="poCard?.show($event.currentTarget, poDetail(order))" @blur="poCard?.scheduleHide()" @click="poCard?.hide()">{{ order.name }}</RouterLink></span>
								<span v-else class="pd-muted pd-ellipsis" :data-closed-lots="row.closed_lots || undefined">{{ row.closed_lots || "—" }}</span>
							</template>
							<RouterLink v-else-if="!isGrouped" custom v-slot="{ href }" :to="lotRoute(row.lot)">
								<a :href="href" class="pd-link pd-ellipsis" data-lot-link @click="onLotClick($event, row)">{{ row.lot }}</a>
							</RouterLink>
						</td>
						<td class="pd-item-cell" :title="row.isGroup && row.items.length > 1 ? row.items.join(', ') : row.item">{{ row.item }}<small v-if="isUnlinked(row) && itemName(row) && itemName(row) !== row.item" class="pd-sub">{{ itemName(row) }}</small></td>
						<td class="pd-ellipsis-cell" :title="row.product_category || ''">{{ row.product_category || "" }}</td>
						<td>
							<span class="pd-status-mix" :title="row.isGroup ? row.breakdown : undefined">
								<template v-if="row.isGroup && row.statuses?.length">
									<LotStatusPill v-for="status in row.statuses" :key="status" :status="status" />
								</template>
								<template v-else>
									<LotStatusPill :status="row.status" />
									<LotStatusPill v-if="row.purchase_split" :status="row.purchase_split.status" :title="`${formatQuantity(row.purchase_split.pieces)} pcs still on PO`" />
								</template>
							</span>
						</td>
						<td v-if="showPreviousStage" data-col="previous_stage">
							<span v-if="previousStages(row).length" class="pd-status-mix">
								<LotStatusPill v-for="stage in previousStages(row)" :key="stage" :status="stage" />
							</span>
							<span v-else class="pd-muted">—</span>
						</td>
						<td v-if="isPpoOnlyView" class="pd-number" data-col="ppo_qty">
							<template v-if="ppoPieces(row) != null">{{ formatQuantity(ppoPieces(row)) }}<small class="pd-sub">pcs</small></template>
							<template v-else-if="boxes(row)">{{ formatQuantity(boxes(row)) }}<small class="pd-sub">boxes</small></template>
							<span v-else class="pd-muted">—</span>
						</td>
						<td v-else-if="isUnlinkedNoQty(row)" class="pd-number" data-col="ppo_qty">
							<template v-if="ppoPieces(row) != null">{{ formatQuantity(ppoPieces(row)) }} / —<small class="pd-sub">pcs</small></template>
							<template v-else-if="boxes(row)">{{ formatQuantity(boxes(row)) }} / —<small class="pd-sub">boxes</small></template>
							<span v-else class="pd-muted">—</span>
						</td>
						<td v-else class="pd-number" data-col="ppo_qty">
							<template v-if="row.ppo_qty != null">{{ formatQuantity(row.ppo_qty) }}</template>
							<template v-else-if="boxes(row)">{{ formatQuantity(boxes(row)) }} boxes</template>
							<span v-else class="pd-muted">—</span>
							/ {{ formatQuantity(row.qty) }}<small v-if="row.is_set" class="pd-sub" data-set>sets</small>
						</td>
						<td class="pd-date" data-col="delivery">
							<template v-if="row.delivery">{{ formatDisplayDate(row.delivery) }}</template>
							<span v-else class="pd-muted">—</span>
						</td>
						<td class="pd-date" data-col="ta_expected_delivery">
							<template v-if="row.ta_expected_delivery">
								{{ formatDisplayDate(row.ta_expected_delivery) }}
								<small v-if="row.ta_expected_action" class="pd-sub" data-ta-expected-action>{{ row.ta_expected_action }}</small>
							</template>
							<span v-else class="pd-muted">—</span>
						</td>
						<template v-if="isPpoOnlyView" />
						<template v-else-if="isPoCreatedView">
							<td class="pd-lots-cell" data-col="purchase_orders">
								<span v-if="row.purchase_orders?.length" class="pd-purchase-orders" data-purchase-orders>
									<RouterLink v-for="order in row.purchase_orders" :key="order.name" class="pd-link" :to="{ name: PLANNING_ROUTES.purchaseOrder, params: { purchaseOrderId: order.name } }" @mouseenter="poCard?.show($event.currentTarget, poDetail(order))" @mouseleave="poCard?.scheduleHide()" @focus="poCard?.show($event.currentTarget, poDetail(order))" @blur="poCard?.scheduleHide()" @click="poCard?.hide()">{{ order.name }}</RouterLink>
								</span>
								<span v-else class="pd-muted">—</span>
							</td>
							<td class="pd-date" data-col="po_last_grn">
								<template v-if="row.po_last_grn">
									<RouterLink class="pd-link" :to="{ name: PLANNING_ROUTES.goodsReceivedNote, params: { goodsReceivedNoteId: row.po_last_grn.name } }" data-po-last-grn @mouseenter="docCard?.show($event.currentTarget, 'grn', grnDetail(row.po_last_grn))" @mouseleave="docCard?.scheduleHide()" @focus="docCard?.show($event.currentTarget, 'grn', grnDetail(row.po_last_grn))" @blur="docCard?.scheduleHide()" @click="docCard?.hide()">{{ row.po_last_grn.posting_date ? formatDisplayDate(row.po_last_grn.posting_date) : row.po_last_grn.name }}</RouterLink>
								</template>
								<span v-else class="pd-muted">—</span>
							</td>
						</template>
						<template v-else-if="isStageView">
							<td v-if="showProcessTotals" class="pd-number" data-col="process_delivered">{{ formatQuantity(row.process_delivered, row.process_delivered_uom === "Kg") }}<small v-if="row.process_delivered && row.process_delivered_uom" class="pd-sub">{{ row.process_delivered_uom }}</small></td>
							<td v-if="showProcessTotals" class="pd-number" data-col="process_received">{{ formatQuantity(row.process_received, row.process_received_uom === "Kg") }}<small v-if="row.process_received && row.process_received_uom" class="pd-sub">{{ row.process_received_uom }}</small></td>
							<td v-if="showCut" class="pd-number" data-col="cut">{{ formatQuantity(row.cut) }}</td>
							<td v-if="showStitch" class="pd-number" data-col="stitch">{{ formatQuantity(row.stitch) }}</td>
							<td v-if="showPacked" class="pd-number" data-col="dispatch">{{ formatQuantity(row.packed) }} / {{ formatQuantity(row.dispatch) }}<small v-if="row.to_alternative" class="pd-sub" data-to-alternative>+{{ formatQuantity(row.to_alternative) }} to alternative</small></td>
							<td v-if="showBalance" class="pd-number" :class="{ 'is-negative': row.balance < 0 }" data-col="balance">{{ row.balance == null ? "—" : formatQuantity(row.balance) }}</td>
							<td v-if="showCuttingDates" class="pd-date" data-col="cutting_start_date">
								<template v-if="row.cutting_start_date">{{ formatDisplayDate(row.cutting_start_date) }}</template>
								<span v-else class="pd-muted">—</span>
							</td>
							<td v-if="showCuttingDates" class="pd-date" data-col="cutting_end_date">
								<template v-if="row.cutting_end_date">{{ formatDisplayDate(row.cutting_end_date) }}</template>
								<span v-else class="pd-muted">—</span>
							</td>
							<td v-if="!hideDcColumn" class="pd-date" data-col="last_dc">
								<template v-if="row.last_dc">
									<RouterLink class="pd-link" :to="{ name: PLANNING_ROUTES.deliveryChallan, params: { deliveryChallanId: row.last_dc.name } }" data-last-dc @mouseenter="docCard?.show($event.currentTarget, 'dc', dcDetail(row.last_dc))" @mouseleave="docCard?.scheduleHide()" @focus="docCard?.show($event.currentTarget, 'dc', dcDetail(row.last_dc))" @blur="docCard?.scheduleHide()" @click="docCard?.hide()">{{ row.last_dc.posting_date ? formatDisplayDate(row.last_dc.posting_date) : row.last_dc.name }}</RouterLink>
								</template>
								<span v-else class="pd-muted">—</span>
							</td>
							<td v-if="!hideGrnColumn" class="pd-date" data-col="last_grn">
								<template v-if="row.last_grn">
									<RouterLink class="pd-link" :to="{ name: PLANNING_ROUTES.goodsReceivedNote, params: { goodsReceivedNoteId: row.last_grn.name } }" data-last-grn @mouseenter="docCard?.show($event.currentTarget, 'grn', grnDetail(row.last_grn))" @mouseleave="docCard?.scheduleHide()" @focus="docCard?.show($event.currentTarget, 'grn', grnDetail(row.last_grn))" @blur="docCard?.scheduleHide()" @click="docCard?.hide()">{{ row.last_grn.posting_date ? formatDisplayDate(row.last_grn.posting_date) : row.last_grn.name }}</RouterLink>
								</template>
								<span v-else class="pd-muted">—</span>
							</td>
						</template>
						<template v-else-if="isUnlinkedNoQty(row)">
							<td v-for="field in DEFAULT_PROGRESS_FIELDS" :key="field" class="pd-number" :data-col="field"><span class="pd-muted">—</span></td>
							<td v-if="showBalance" class="pd-number" data-col="balance"><span class="pd-muted">—</span></td>
						</template>
						<template v-else>
							<td v-if="showProcessTotals" class="pd-number" data-col="process_delivered">{{ formatQuantity(row.process_delivered, row.process_delivered_uom === "Kg") }}<small v-if="row.process_delivered && row.process_delivered_uom" class="pd-sub">{{ row.process_delivered_uom }}</small></td>
							<td v-if="showProcessTotals" class="pd-number" data-col="process_received">{{ formatQuantity(row.process_received, row.process_received_uom === "Kg") }}<small v-if="row.process_received && row.process_received_uom" class="pd-sub">{{ row.process_received_uom }}</small></td>
							<td class="pd-number" data-col="cut">{{ formatQuantity(row.cut) }}</td>
							<td class="pd-number" data-col="stitch">{{ formatQuantity(row.stitch) }}</td>
							<td class="pd-number" data-col="dispatch">{{ formatQuantity(row.packed) }} / {{ formatQuantity(row.dispatch) }}<small v-if="row.to_alternative" class="pd-sub" data-to-alternative>+{{ formatQuantity(row.to_alternative) }} to alternative</small></td>
							<td v-if="showBalance" class="pd-number" :class="{ 'is-negative': row.balance < 0 }" data-col="balance">{{ row.balance == null ? "—" : formatQuantity(row.balance) }}</td>
						</template>
						<td data-col="ta_status" :title="taTitle(row)">
							<span v-if="taStatus(row)" class="pd-status" :class="`pd-status--${taStatusTone(taStatus(row))}`" :data-ta-status="taStatus(row)">{{ taStatus(row) }}</span>
							<span v-else class="pd-muted">—</span>
						</td>
					</tr>
					<tr v-if="shown.hasMore" ref="sentinel" class="pd-more-row"><td :colspan="columns.length + 1">Loading more {{ unit }}s…</td></tr>
					<tr v-if="!shown.rows.length"><td :colspan="columns.length + 1" class="pd-empty">No {{ unit }}s match these filters.</td></tr>
				</tbody>
			</table>
		</div>
		<PurchaseOrderCard ref="poCard" />
		<DocumentPreviewCard ref="docCard" />
		<DashboardPrintDialog
			v-model:visible="printDialogVisible"
			:columns="printableColumns"
			:row-count="sorted.length"
			:unit="unit"
			:user-id="userId"
			@print="printSelected"
		/>
	</section>
</template>

<script setup>
import Button from "primevue/button"
import Checkbox from "primevue/checkbox"
import { useToast } from "primevue/usetoast"
import { computed, ref, watch } from "vue"
import { RouterLink } from "vue-router"

import { getSessionUser } from "../../../components/navigation/sessionUser.js"
import { PLANNING_ROUTES } from "../planningRoutes.js"
import DashboardPrintDialog from "./DashboardPrintDialog.vue"
import DocumentPreviewCard from "./DocumentPreviewCard.vue"
import LotStatusPill from "./LotStatusPill.vue"
import PurchaseOrderCard from "./PurchaseOrderCard.vue"
import { copyCsv } from "./copyCsv.js"
import { formatDisplayDate } from "../../../utils/dateFormat.js"
import { formatQuantity, plural } from "./dashboardFormat.js"
import { printDashboardTable } from "./dashboardPrint.js"
import { LOTS_CLOSED, LOT_NOT_LINKED, LOT_NOT_LINKED_PO_CREATED, MATERIAL_RECEIVED, NO_DC_GRN_STATUSES, PO_CREATED, SUMMED_FIELDS, dashboardCsv, dashboardTableMode, groupDashboardRows, isPpoOnlyRow, isProcessTotalsFilter, rowDrill, shouldDrillPpoClick, showBalanceColumn, showCuttingDatesColumn, showPreviousStageColumn, sortDashboardRows, taStatusTone } from "./dashboardRows.js"
import { useRowWindow } from "./rowWindow.js"

/** Flat lot table (or one row per PPO) with sorting, rows loading as it scrolls, and Copy CSV. */
const props = defineProps({
	rows: { type: Array, required: true },
	ppos: { type: Object, required: true },
	purchaseOrders: { type: Object, default: () => ({}) },
	deliveryChallans: { type: Object, default: () => ({}) },
	goodsReceivedNotes: { type: Object, default: () => ({}) },
	sewingProcesses: { type: Array, default: () => [] },
	activeStatuses: { type: Array, default: () => [] },
	activeFilters: { type: Object, default: () => ({}) },
	asOf: { type: String, default: "" },
})
const emit = defineEmits(["drill"])
const toast = useToast()
const poCard = ref(null)
const docCard = ref(null)
const printDialogVisible = ref(false)
const userId = getSessionUser().id
const BASE_COLUMNS = [
	{ key: "ppo", label: "PPO" },
	{ key: "lot", label: "Lot" },
	{ key: "item", label: "Item" },
	{ key: "product_category", label: "Category", title: "Product Category of the lot's item (or its template)" },
	{ key: "status", label: "Status" },
]
const PREVIOUS_STAGE_COLUMN = {
	key: "previous_stage",
	label: "Previous Stage",
	title: "Stage immediately before the lot's current process",
}
const PPO_QTY_COLUMN = { key: "ppo_qty", label: "PPO Qty", isNumber: true, title: "PPO ordered quantity in pieces" }
const PPO_LOT_QTY_COLUMN = {
	key: "ppo_qty",
	label: "PPO/Lot Qty",
	isNumber: true,
	title: "PPO Qty (lot's share of its PPO's pieces) / Lot Qty (lot order pieces); set items count sets",
}
const DEFAULT_PROGRESS_FIELDS = ["cut", "stitch", "dispatch"]
const CUT_COLUMN = { key: "cut", label: "Cut", isNumber: true, title: "Pieces received from Cutting Work Orders; a set item counts complete sets (the fewest of its parts per colour and size)" }
const STITCH_COLUMN = { key: "stitch", label: "Stitch", isNumber: true, title: "" }
const BALANCE_COLUMN = { key: "balance", label: "Balance", isNumber: true, title: "PPO Qty − Dispatched; PPO Qty already excludes pieces moved to an alternative lot" }
const CUTTING_DATE_COLUMNS = [
	{ key: "cutting_start_date", label: "Cutting Start Date", isDate: true, title: "Earliest Cutting Start Date across the lot's submitted Cutting Plans" },
	{ key: "cutting_end_date", label: "Cutting End Date", isDate: true, title: "Latest Cutting End Date across the lot's submitted Cutting Plans" },
]
const DC_GRN_COLUMNS = [
	{ key: "last_dc", label: "Last DC Date", isDate: true, title: "Posting date of the latest submitted Delivery Challan for the current stage; hover for details or click to open" },
	{ key: "last_grn", label: "Last GRN Date", isDate: true, title: "Posting date of the latest submitted Goods Received Note for the current stage; hover for details or click to open" },
]
const PO_LAST_GRN_COLUMN = {
	key: "po_last_grn",
	label: "Last GRN Date",
	isDate: true,
	title: "Posting date of the latest submitted Purchase Order GRN; hover for details or click to open",
}
const PROCESS_TOTAL_COLUMNS = [
	{ key: "process_delivered", label: "Total Delivered", isNumber: true, title: "Total quantity delivered to the lot's current process Work Orders" },
	{ key: "process_received", label: "Total Received", isNumber: true, title: "Total quantity received from the lot's current process Work Orders" },
]
const TA_STATUS_COLUMN = { key: "ta_status", label: "T&A Status", title: "Time and Action status: compares T&A expected delivery against the PPO Delivery Date" }
const TA_EXPECTED_COLUMN = { key: "ta_expected_delivery", label: "T&A Resc Date", isDate: true, title: "Expected delivery (last action rescheduled date) on the Time and Action" }
const DELIVERY_COLUMN = { key: "delivery", label: "PPO Delivery Date", isDate: true, title: "Delivery Date on the PPO" }
const PACKED_DISPATCHED_COLUMN = {
	key: "dispatch",
	label: "Pack/Dispatch",
	isNumber: true,
	title: "Packed pcs (from packing Work Orders) / Dispatched pcs (as in PPO Tracking); pieces moved to an alternative lot show below",
}
const LOT_QUANTITY_COLUMNS = [
	CUT_COLUMN,
	STITCH_COLUMN,
	PACKED_DISPATCHED_COLUMN,
	BALANCE_COLUMN,
]
const PO_CREATED_COLUMNS = [
	{ key: "purchase_orders", label: "Purchase Order", title: "Submitted yarn / fabric Purchase Orders against the lot; click to open" },
	PO_LAST_GRN_COLUMN,
]
const MODE_COLUMNS = {
	"ppo-only": [],
	"po-created": PO_CREATED_COLUMNS,
	"pre-cutting": [...DC_GRN_COLUMNS],
	cutting: [CUT_COLUMN, ...CUTTING_DATE_COLUMNS, ...DC_GRN_COLUMNS],
	sewing: [CUT_COLUMN, STITCH_COLUMN, ...DC_GRN_COLUMNS],
	packing: [CUT_COLUMN, STITCH_COLUMN, PACKED_DISPATCHED_COLUMN, BALANCE_COLUMN, ...DC_GRN_COLUMNS],
	default: LOT_QUANTITY_COLUMNS,
}
const sort = ref({ key: "ppo", direction: 1 })
const isGrouped = ref(false)
const tableMode = computed(() => dashboardTableMode(props.activeStatuses))
const isPpoOnlyView = computed(() => tableMode.value === "ppo-only")
const isPoCreatedView = computed(() => tableMode.value === "po-created")
const isStageView = computed(() => tableMode.value === "pre-cutting" || tableMode.value === "cutting" || tableMode.value === "sewing" || tableMode.value === "packing")
const showCut = computed(() => tableMode.value === "cutting" || tableMode.value === "sewing" || tableMode.value === "packing")
const showStitch = computed(() => tableMode.value === "sewing" || tableMode.value === "packing")
const showPacked = computed(() => tableMode.value === "packing")
const hideLotColumn = computed(() => props.activeStatuses.length === 1 && props.activeStatuses[0] === LOT_NOT_LINKED)
const isLotNotLinkedPo = computed(() => props.activeStatuses.length === 1 && props.activeStatuses[0] === LOT_NOT_LINKED_PO_CREATED)
const hideDcColumn = computed(() => props.activeStatuses.length > 0 && props.activeStatuses.every((status) => status === MATERIAL_RECEIVED || status === PO_CREATED || NO_DC_GRN_STATUSES.has(status)))
const hideGrnColumn = computed(() => props.activeStatuses.length > 0 && props.activeStatuses.every((status) => NO_DC_GRN_STATUSES.has(status)))
const showCuttingDates = computed(() => tableMode.value === "cutting" && showCuttingDatesColumn(props.activeStatuses))
const showBalance = computed(() => showBalanceColumn(props.activeStatuses))
const showPreviousStage = computed(() => showPreviousStageColumn(props.activeStatuses, props.rows))
const showProcessTotals = computed(() => isProcessTotalsFilter(props.activeStatuses))
const columns = computed(() => {
	const qtyColumn = isPpoOnlyView.value ? PPO_QTY_COLUMN : PPO_LOT_QTY_COLUMN
	const modeColumns = (MODE_COLUMNS[tableMode.value] || LOT_QUANTITY_COLUMNS).filter(
		(column) => !(!showCuttingDates.value && (column.key === "cutting_start_date" || column.key === "cutting_end_date"))
			&& !(hideDcColumn.value && column.key === "last_dc")
			&& !(hideGrnColumn.value && column.key === "last_grn")
			&& !(!showBalance.value && column.key === "balance"),
	)
	const middleColumns = showProcessTotals.value ? [...PROCESS_TOTAL_COLUMNS, ...modeColumns] : modeColumns
	return [
		...BASE_COLUMNS.filter((column) => !(hideLotColumn.value && column.key === "lot")),
		...(showPreviousStage.value ? [PREVIOUS_STAGE_COLUMN] : []),
		qtyColumn,
		DELIVERY_COLUMN,
		TA_EXPECTED_COLUMN,
		...middleColumns,
		TA_STATUS_COLUMN,
	]
})

watch(columns, (list) => {
	if (!list.some((column) => column.key === sort.value.key)) sort.value = { key: "ppo", direction: 1 }
})

const tableRows = computed(() => (isGrouped.value ? groupDashboardRows(props.rows) : props.rows))
const sorted = computed(() => sortDashboardRows(tableRows.value, sort.value, props.ppos))
const { shown, sentinel } = useRowWindow(sorted)
const unit = computed(() => (isGrouped.value || isPpoOnlyView.value ? "PPO" : "lot"))
const sortLabel = computed(() => {
	const column = columns.value.find((entry) => entry.key === sort.value.key)
	return column ? columnLabel(column) : ""
})
const rangeText = computed(() => (sorted.value.length ? plural(sorted.value.length, unit.value) : `No ${unit.value}s`))

const isUnlinked = isPpoOnlyRow
const isUnlinkedNoQty = (row) => isUnlinked(row) && row.status !== LOTS_CLOSED
const rowKey = (row) => (isGrouped.value || !row.lot ? row.ppo : row.lot)
const linkedLots = (row) => row.lots.filter((lot) => lot.lot)
const ppoOnly = (row) => (row.isGroup ? row.lots[0] : row)
const hasPurchaseOrders = (row) => isUnlinked(row) && Boolean(row.purchase_orders?.length)
const ppoRoute = (row) => ({ name: PLANNING_ROUTES.productionOrder, params: { productionOrderId: row.ppo } })
const lotRoute = (lotName) => ({ name: PLANNING_ROUTES.lot, params: { lotId: lotName } })

function onPpoClick(event, row) {
	if (!shouldDrillPpoClick(event)) return
	event.preventDefault()
	emit("drill", rowDrill(row, false))
}

function onLotClick(event, row) {
	if (!shouldDrillPpoClick(event)) return
	event.preventDefault()
	emit("drill", rowDrill(row, true))
}
const poDetail = (order) => ({ ...order, ...(props.purchaseOrders[order.name] || {}) })
const dcDetail = (doc) => ({ ...doc, ...(props.deliveryChallans[doc.name] || {}) })
const grnDetail = (doc) => ({ ...doc, ...(props.goodsReceivedNotes[doc.name] || {}) })
const itemName = (row) => props.ppos[row.ppo]?.item_name
const boxes = (row) => props.ppos[row.ppo]?.boxes
const ppoPieces = (row) => (row.ppo_qty != null ? row.ppo_qty : props.ppos[row.ppo]?.pieces ?? null)
const taStatus = (row) => row.ta_status || null

function taTitle(row) {
	if (!row.ta_name) return undefined
	const parts = [row.ta_name]
	if (row.ta_expected_delivery) parts.push(`Expected delivery ${formatDisplayDate(row.ta_expected_delivery)}`)
	return parts.join(" · ")
}

function previousStages(row) {
	if (!row?.previous_stage) return []
	return String(row.previous_stage).split(/\s*,\s*/).filter(Boolean)
}

function columnLabel(column) {
	if (column.key === "lot") {
		if (isLotNotLinkedPo.value) return "PO"
		return isGrouped.value ? "Lots" : "Lot"
	}
	return column.label
}

function columnTitle(column) {
	if (isPpoOnlyView.value && column.key === "ppo_qty") return "PPO ordered quantity in pieces"
	const title = column.key === "stitch"
		? `Pcs received from sewing Work Orders (${props.sewingProcesses.join(", ")}); each WO counted once`
		: column.title
	if (!title) return undefined
	return isGrouped.value && SUMMED_FIELDS.includes(column.key) ? `${title} · summed over the PPO's filtered lots` : title
}

function sortBy(key) {
	sort.value = { key, direction: sort.value.key === key ? -sort.value.direction : 1 }
}

const sortMark = (key) => (sort.value.key === key ? (sort.value.direction > 0 ? "▲" : "▼") : "↕")
const ariaSort = (key) => (sort.value.key === key ? (sort.value.direction > 0 ? "ascending" : "descending") : "none")

const printableColumns = computed(() => columns.value.map((column) => ({
	key: column.key,
	label: columnLabel(column),
})))

function printSelected(selectedKeys) {
	try {
		printDashboardTable({
			rows: sorted.value,
			columns: printableColumns.value,
			selectedKeys,
			ppos: props.ppos,
			tableMode: tableMode.value,
			isGrouped: isGrouped.value,
			unit: unit.value,
			sortLabel: sortLabel.value,
			asOf: props.asOf,
			filters: props.activeFilters,
		})
	} catch (reason) {
		toast.add({
			severity: "error",
			summary: "Unable to print Dashboard",
			detail: reason?.message || "Please try again.",
			life: 3200,
		})
	}
}

function copy() {
	copyCsv(
		toast,
		dashboardCsv(sorted.value, isGrouped.value, props.ppos, tableMode.value, {
			hideLot: hideLotColumn.value,
			lotLabel: isLotNotLinkedPo.value ? "PO" : null,
			hideDc: hideDcColumn.value,
			hideGrn: hideGrnColumn.value,
			showCuttingDates: showCuttingDates.value,
			showBalance: showBalance.value,
			splitTaExpected: true,
			showPreviousStage: showPreviousStage.value,
			showProcessTotals: showProcessTotals.value,
		}),
		sorted.value.length,
		unit.value,
	)
}
</script>

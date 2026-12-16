<template>
	<section class="fa-unit" :class="{ 'is-drop-unit': isDropUnit }" :aria-label="`Finishing Allocation of ${unit.allocation.unit_name || unit.allocation.unit}`" @dragover.prevent="dropOnUnit" @drop.prevent="drop(null)">
		<header class="fa-unit__head">
			<button type="button" class="fa-unit__toggle" :aria-expanded="!collapsed" @click="collapsed = !collapsed">
				<i class="pi" :class="collapsed ? 'pi-chevron-right' : 'pi-chevron-down'" aria-hidden="true" />
				<span class="fa-unit__name">{{ unit.allocation.unit_name || unit.allocation.unit }}</span>
				<span class="fa-unit__code">{{ unit.allocation.unit }}</span>
			</button>
			<div class="fa-unit__facts">
				<span><strong>{{ totals.open }}</strong> open</span>
				<span><strong>{{ formatQty(totals.pieces) }}</strong> pcs</span>
				<span v-if="totals.lastEnd">ends <strong>{{ totals.lastEnd }}</strong></span>
				<span v-if="isViewActive" class="fa-unit__count">{{ shownRows.length }} of {{ baseRows.length }} rows</span>
				<span v-if="reorderBlocked" class="fa-unit__blocked" role="note"><i class="pi pi-lock" aria-hidden="true" />{{ reorderBlocked }}</span>
				<span v-if="unit.saving" class="fa-unit__saving"><i class="pi pi-spin pi-spinner" aria-hidden="true" />Saving…</span>
			</div>
			<div class="fa-unit__controls">
				<Button v-if="canWrite" label="Freeze dispatch dates" icon="pi pi-lock" size="small" severity="secondary" outlined @click="emit('freeze')" />
			</div>
		</header>
		<p v-if="unit.error" class="fa-unit__error" role="alert"><i class="pi pi-exclamation-triangle" aria-hidden="true" />{{ unit.error }}<Button label="Reload" size="small" text @click="emit('reload')" /></p>
		<div v-if="!collapsed" class="fa-unit__scroll" role="region" tabindex="0" :aria-label="`Rows of ${unit.allocation.unit_name}`">
			<table class="fa-table" :style="{ width: `${tableWidth}px` }">
				<colgroup><col v-for="column in sizedColumns" :key="column.key" :style="{ width: `${column.width}px` }" /></colgroup>
				<thead>
					<tr>
						<th v-for="column in sizedColumns" :key="column.key" scope="col" :class="frozenClass(column, { 'is-number': column.numeric })" :style="stickyStyle(column)">
							<span class="fa-head"><span><i v-if="column.frozen && column.label" class="pi pi-lock" aria-label="Frozen" />{{ column.label }}</span><ColumnMenuButton v-if="column.label && column.key !== 'idx'" :column-key="column.key" :label="column.label" :filters="layout.filters" :sorts="layout.sorts" @open="columnMenu.open($event, column)" /></span>
							<span v-if="column.label" class="ta-sheet-resize" role="separator" aria-orientation="vertical" :aria-label="`Resize ${column.label}`" @pointerdown.stop.prevent="startResize($event, column)" />
						</th>
					</tr>
				</thead>
				<tbody ref="body" @focusout="refreshWhenIdle">
					<tr
						v-for="row in shownRows"
						:key="row.name"
						:class="{ 'is-done': row.is_done, 'is-drop-target': dropRow === row.name, 'is-dragging': drag.row === row.name }"
						:data-row="row.name"
						@dragover.prevent.stop="dropOver(row)"
						@drop.prevent.stop="drop(row.name)"
					>
						<td
							v-for="column in sizedColumns"
							:key="column.key"
							:class="frozenClass(column, CELL_CLASSES[column.key] || { 'is-number': column.numeric })"
							:style="stickyStyle(column)"
							@mouseenter="column.key === 'lot' && card?.show($event.currentTarget, rowCard(row))"
							@mouseleave="column.key === 'lot' && card?.scheduleHide()"
						>
							<span v-if="column.key === 'handle' && canWrite && canEditAllocation && !reorderBlocked" class="fa-handle__grip" draggable="true" role="button" tabindex="0" :aria-label="`Drag ${rowName(row)} to reorder`" @dragstart="startDrag($event, row)" @dragend="endDrag"><i class="pi pi-bars" aria-hidden="true" /></span>
							<span v-else-if="column.key === 'handle' && reorderBlocked" class="fa-handle__grip is-off" :aria-label="reorderBlocked"><i class="pi pi-bars" aria-hidden="true" /></span>
							<AllocationCell v-else-if="column.key !== 'handle'" :column="column" :row="row" :position="unit.rows.indexOf(row) + 1" :warning="warning(row)" :can-write="canWrite" :can-edit-allocation="canEditAllocation" :is-start-row="row === startRow" @edited="emit('edited')" @start-date="emit('start-date', $event)" @merge="emit('merge', row)" @merge-hover="card?.show($event, mergeBackCard(row))" @merge-leave="card?.scheduleHide()" @delete="emit('delete', row)" />
						</td>
					</tr>
					<tr v-if="!shownRows.length"><td :colspan="columns.length" class="fa-empty">{{ emptyText }}</td></tr>
				</tbody>
			</table>
		</div>
		<AllocationHoverCard ref="card" />
		<ColumnMenu ref="columnMenu" :columns="ALLOCATION_COLUMNS" :rows="baseRows" :filters="layout.filters" :sorts="layout.sorts" :accessor="finishingAccessor" @filters="emit('filters', $event)" @sorts="emit('sorts', $event)" />
	</section>
</template>

<script setup>
import Button from "primevue/button"
import { computed, ref } from "vue"

import ColumnMenu from "../sheet/ColumnMenu.vue"
import ColumnMenuButton from "../sheet/ColumnMenuButton.vue"
import { filterCount, hideCompleted } from "../sheet/sheetFilters.js"
import { frozenOffsets } from "../sheet/sheetLayout.js"
import { useColumnResize } from "../sheet/useColumnResize.js"
import { useColumnView } from "../sheet/useColumnView.js"
import AllocationCell from "./AllocationCell.vue"
import AllocationHoverCard from "./AllocationHoverCard.vue"
import {
	ALLOCATION_COLUMNS, arrangedAllocationColumns, finishingAccessor, formatQty, isEditingInput, isFinishingCompleted, mergeBackCard, reorderBlockedText, rowCard, rowName, startDateRow, unitTotals, workOrderUnitWarning,
} from "./finishingAllocation.js"

/** One unit's card: header with its actions (the first open row's Start is the unit's first start date), rows dragged by their handle to reorder (off while sorted, said in the header) or onto another unit, by the Allocation Edit User alone (`canEditAllocation`, also the Start inputs); header menus sort and filter the rows. */
const props = defineProps({
	unit: { type: Object, required: true },
	canWrite: { type: Boolean, default: false },
	canEditAllocation: { type: Boolean, default: false },
	drag: { type: Object, required: true },
	layout: { type: Object, required: true },
})
const emit = defineEmits(["edited", "merge", "delete", "reorder", "move", "start-date", "freeze", "reload", "filters", "sorts", "resize"])
const CELL_CLASSES = {
	idx: "is-number", style: "fa-ellipsis", work_order: "fa-ellipsis", planned_qty: "is-number", duration: "is-number", handle: "fa-handle",
	start_date: "fa-date", end_date: "fa-date", revised_dispatch_date: "fa-date fa-date--strong", frozen_dispatch_date: "fa-date",
}
const card = ref(null)
const collapsed = ref(false)
const dropRow = ref("")
const totals = computed(() => unitTotals(props.unit.rows))
const baseRows = computed(() => hideCompleted(props.unit.rows, props.layout.showCompleted, isFinishingCompleted))
const startRow = computed(() => startDateRow(props.unit.rows))
const columnMenu = ref(null)
const body = ref(null)
const isEditing = () => isEditingInput(body.value, document.activeElement)
const reorderBlocked = computed(() => reorderBlockedText({ canWrite: props.canWrite && props.canEditAllocation, sorts: props.layout.sorts }))
const { displayed: shownRows, refresh } = useColumnView({
	columns: ALLOCATION_COLUMNS,
	rows: () => baseRows.value,
	filters: () => props.layout.filters,
	sorts: () => props.layout.sorts,
	accessor: finishingAccessor,
	hold: isEditing,
})
const refreshWhenIdle = () => setTimeout(() => { if (!isEditing()) refresh() })
const isViewActive = computed(() => Boolean(filterCount(props.layout.filters) || props.layout.sorts.length))
const columns = computed(() => arrangedAllocationColumns(props.layout))
const { sizedColumns, startResize } = useColumnResize(columns, (key, width) => emit("resize", key, width))
const offsets = computed(() => frozenOffsets(sizedColumns.value))
const tableWidth = computed(() => sizedColumns.value.reduce((total, column) => total + column.width, 0))
const stickyStyle = (column) => (column.frozen ? { left: `${offsets.value[column.key]}px` } : undefined)
const frozenClass = (column, extra) => [extra, { "is-frozen": column.frozen, "is-last-frozen": column.lastFrozen }]
const emptyText = computed(() => {
	if (isViewActive.value && baseRows.value.length) return "No row matches the column filters."
	return props.unit.rows.length ? "Every row is completed. Tick Show completed to see them." : "No lots yet."
})
const isDropUnit = computed(() => props.drag.row && props.drag.from !== props.unit.allocation.name && props.drag.over === props.unit.allocation.name)
const warning = (row) => workOrderUnitWarning(row, props.unit.allocation.unit)

function startDrag(event, row) {
	Object.assign(props.drag, { row: row.name, from: props.unit.allocation.name, over: "" })
	event.dataTransfer.effectAllowed = "move"
	event.dataTransfer.setData("text/plain", row.name)
}

function dropOnUnit() {
	if (props.drag.row) props.drag.over = props.unit.allocation.name
}

function dropOver(row) {
	if (!props.drag.row) return
	props.drag.over = props.unit.allocation.name
	dropRow.value = row.name
}

function drop(beforeRow) {
	const { row, from } = props.drag
	if (row && from === props.unit.allocation.name) emit("reorder", row, beforeRow)
	else if (row) emit("move", { row, from, beforeRow })
	endDrag()
}

function endDrag() {
	Object.assign(props.drag, { row: "", from: "", over: "" })
	dropRow.value = ""
}
</script>

<style scoped>
.fa-unit { display: grid; gap: var(--erp-space-2); padding: var(--erp-space-3); border: 1px solid var(--erp-border); border-radius: var(--erp-radius-md); background: var(--erp-surface); transition: border-color 120ms, box-shadow 120ms; }
.fa-unit.is-drop-unit { border-color: var(--erp-accent); box-shadow: var(--erp-focus-ring); }
.fa-unit__head { display: flex; flex-wrap: wrap; align-items: flex-end; gap: var(--erp-space-3) var(--erp-space-4); }
.fa-unit__toggle { display: flex; align-items: baseline; gap: var(--erp-space-2); padding: 0; border: 0; background: none; color: var(--erp-text); cursor: pointer; font: inherit; }
.fa-unit__name { font-size: var(--erp-font-size-body); font-weight: 600; }
.fa-unit__code { color: var(--erp-text-muted); font-size: var(--erp-font-size-table); }
.fa-unit__facts { display: flex; flex-wrap: wrap; gap: var(--erp-space-3); color: var(--erp-text-muted); font-size: calc(var(--erp-font-size-table) * 1.1); font-variant-numeric: tabular-nums; margin-right: auto; }
.fa-unit__facts strong { color: var(--erp-text); }
.fa-head { display: flex; align-items: center; gap: 4px; }
.fa-head > span:first-child { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
th.is-number .fa-head { justify-content: flex-end; }
.fa-unit__saving { display: inline-flex; align-items: center; gap: 4px; color: var(--erp-accent-ink); }
.fa-unit__controls { display: flex; flex-wrap: wrap; align-items: flex-end; gap: var(--erp-space-2); }
.fa-unit__error { display: flex; align-items: center; gap: var(--erp-space-2); margin: 0; padding: 6px 10px; border-radius: var(--erp-radius-sm); background: var(--erp-danger-soft); color: var(--erp-danger); font-size: var(--erp-font-size-table); }
.fa-unit__scroll { max-height: 70vh; overflow: auto; border: 1px solid var(--erp-border-subtle); border-radius: var(--erp-radius-sm); }
.fa-table { border-collapse: separate; border-spacing: 0; table-layout: fixed; font-size: var(--erp-font-size-table); color: var(--erp-text); }
th, td { padding: 5px 8px; border-bottom: 1px solid var(--erp-border-subtle); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-align: left; background: var(--erp-surface); }
thead th { position: sticky; top: 0; z-index: 1; background: var(--erp-surface-muted); color: var(--erp-text-secondary); font-weight: 600; }
.is-number { text-align: right; font-variant-numeric: tabular-nums; }
.fa-date { font-variant-numeric: tabular-nums; }
.fa-date--strong { font-weight: 600; }
.fa-handle { padding: 0; text-align: center; }
.fa-handle__grip { display: inline-flex; padding: 6px; border-radius: var(--erp-radius-sm); color: var(--erp-text-secondary); cursor: grab; }
.fa-handle__grip:hover, .fa-handle__grip:focus-visible { background: var(--erp-accent-soft); color: var(--erp-accent-ink); outline: none; }
.fa-handle__grip:active { cursor: grabbing; }
.fa-handle__grip.is-off { color: var(--erp-border-strong); cursor: not-allowed; }
.fa-handle__grip.is-off:hover { background: none; color: var(--erp-border-strong); }
.fa-unit__blocked { display: inline-flex; align-items: center; gap: 4px; color: var(--erp-attention-text); font-weight: 600; }
.fa-unit__blocked .pi { font-size: 11px; }
tr.is-done td { background: var(--erp-surface-muted); color: var(--erp-text-muted); }
tr.is-dragging td { opacity: 0.45; }
tr.is-drop-target td { box-shadow: inset 0 2px 0 var(--erp-accent); }
th.is-frozen, td.is-frozen { position: sticky; z-index: 1; }
thead th.is-frozen { z-index: 3; }
.is-last-frozen { box-shadow: 2px 0 0 var(--erp-border-strong); }
.ta-sheet-resize { position: absolute; top: 0; right: 0; bottom: 0; z-index: 1; width: 7px; cursor: col-resize; touch-action: none; }
.ta-sheet-resize:hover, .ta-sheet-resize:active { background: linear-gradient(to right, transparent 4px, var(--erp-accent) 4px); }
.fa-head .pi-lock { margin-right: 4px; font-size: 11px; color: var(--erp-accent); }
.fa-unit__count { color: var(--erp-accent-ink); font-weight: 600; }
.fa-empty { padding: var(--erp-space-5); text-align: center; color: var(--erp-text-muted); }
</style>

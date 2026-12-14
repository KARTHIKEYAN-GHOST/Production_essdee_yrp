<template>
	<div class="ta-sheet-scroll" role="region" tabindex="0" aria-label="Time and Action sheet">
		<table class="ta-sheet-table" :style="{ width: `${tableWidth}px` }">
			<colgroup><col v-for="column in sizedColumns" :key="column.key" :style="{ width: `${column.width}px` }" /></colgroup>
			<thead>
				<tr>
					<th
						v-for="column in sizedColumns"
						:key="column.key"
						scope="col"
						:draggable="!column.locked"
						:data-column="column.key"
						:class="headerClass(column)"
						:style="stickyStyle(column)"
						@dragstart="startDrag($event, column.key)"
						@dragover.prevent="dropTarget = column.key"
						@dragleave="dropTarget === column.key && (dropTarget = '')"
						@drop.prevent="drop(column.key)"
						@dragend="endDrag"
					>
						<span v-if="column.group" class="ta-sheet-head__group">{{ column.group }}</span>
						<span class="ta-sheet-head__label">
							<span><i v-if="column.frozen" class="pi pi-lock" aria-label="Frozen" />{{ column.label }}</span>
							<ColumnMenuButton :column-key="column.key" :label="column.group ? `${column.group} ${column.label}` : column.label" :filters="filters" :sorts="sorts" @open="emit('column-menu', $event, column)" />
						</span>
						<span class="ta-sheet-resize" role="separator" aria-orientation="vertical" :aria-label="`Resize ${column.group ? `${column.group} ${column.label}` : column.label}`" @pointerdown.stop.prevent="startResize($event, column)" />
					</th>
				</tr>
			</thead>
			<tbody @focusout="emit('settle')">
				<tr v-for="row in renderedRows" :key="row.name">
					<td
						v-for="column in sizedColumns"
						:key="column.key"
						:class="cellClass(column, row)"
						:style="stickyStyle(column)"
						@mouseenter="column.group && card?.show($event.currentTarget, row, column.group)"
						@mouseleave="column.group && card?.scheduleHide()"
					>
						<CuttingCell v-if="isInput(column, row)" :column="column" :value="row[column.key]" :label="row.lot || row.ppo || row.name" @edit="emit('edit', row, column, $event)" />
						<button v-else-if="isUpdateLink(column) && cellText(column, row)" type="button" class="ta-sheet-link" :aria-label="`Update dates of ${row.name}`" @click="emit('open', updateTarget(row))">{{ cellText(column, row) }}</button>
						<template v-else>{{ cellText(column, row) }}</template>
					</td>
				</tr>
				<tr v-if="!rows.length" class="ta-sheet-more"><td :colspan="columns.length"><span>No row matches the column filters.</span></td></tr>
				<tr v-if="unrenderedCount" ref="moreRowsSentinel" class="ta-sheet-more">
					<td :colspan="columns.length"><span>Showing {{ renderedRows.length }} of {{ rows.length }} rows</span><Button label="Show more rows" size="small" severity="secondary" text @click="renderMoreRows" /></td>
				</tr>
			</tbody>
		</table>
		<SheetStepCard ref="card" />
	</div>
</template>

<script setup>
import Button from "primevue/button"
import { computed, ref } from "vue"

import { useIncrementalRows } from "../../../../composables/useIncrementalRows.js"
import { isCuttingInput } from "../cutting-allocation/cuttingAllocation.js"
import CuttingCell from "../cutting-allocation/CuttingCell.vue"
import ColumnMenuButton from "./ColumnMenuButton.vue"
import { cellText, cellTone, updateTarget } from "./sheetColumns.js"
import { frozenOffsets } from "./sheetLayout.js"
import SheetStepCard from "./SheetStepCard.vue"
import { useColumnResize } from "./useColumnResize.js"

/** T&A sheet: header menus sort and filter (owned by the page), cutting allocation inputs are edited in place (autosaved by the page), sticky wrapping header, sticky frozen columns on the left, headers dragged to reorder and resized by their right edge; Lot and T&A cells open the update pop-up. */
const props = defineProps({
	columns: { type: Array, required: true },
	rows: { type: Array, required: true },
	today: { type: String, required: true },
	canEdit: Boolean,
	canEditSerialNo: Boolean,
	saveState: { type: Object, default: () => ({}) },
	filters: { type: Object, default: () => ({}) },
	sorts: { type: Array, default: () => [] },
})
const emit = defineEmits(["move", "open", "resize", "edit", "column-menu", "settle"])
const card = ref(null)
const dragKey = ref("")
const dropTarget = ref("")
const { sizedColumns, resizing, startResize } = useColumnResize(() => props.columns, (key, width) => emit("resize", key, width))
const offsets = computed(() => frozenOffsets(sizedColumns.value))
const tableWidth = computed(() => sizedColumns.value.reduce((total, column) => total + column.width, 0))
const { renderedRows, unrenderedCount, sentinel: moreRowsSentinel, renderMoreRows } = useIncrementalRows(() => props.rows, { resetOn: () => props.rows })

const isUpdateLink = (column) => column.kind === "lot" || column.kind === "time-and-action"
const isNumeric = (column) => ["number", "duration", "step-diff"].includes(column.kind)
const stickyStyle = (column) => (column.frozen ? { left: `${offsets.value[column.key]}px` } : undefined)

function headerClass(column) {
	return {
		"is-frozen": column.frozen,
		"is-last-frozen": column.lastFrozen,
		"is-step": Boolean(column.group),
		[`is-band-${column.band}`]: Boolean(column.group),
		"is-number": isNumeric(column),
		"is-drop-target": dropTarget.value === column.key && dragKey.value !== column.key,
		"is-dragging": dragKey.value === column.key,
	}
}

/** An editable cutting cell; the Serial No only for the Allocation Edit User. */
function isInput(column, row) {
	return props.canEdit && isCuttingInput(column, row) && (column.key !== "cutting_priority" || props.canEditSerialNo)
}

function cellClass(column, row) {
	const tone = cellTone(column, row, props.today)
	return {
		"is-frozen": column.frozen,
		"is-last-frozen": column.lastFrozen,
		[`is-band-${column.band}`]: Boolean(column.group),
		"is-number": isNumeric(column),
		"is-input": isInput(column, row),
		"is-save-error": isCuttingInput(column, row) && props.saveState[row.name] === "error",
		[`ta-tone--${tone}`]: Boolean(tone),
	}
}

function startDrag(event, key) {
	if (resizing.value) {
		event.preventDefault()
		return
	}
	dragKey.value = key
	event.dataTransfer.effectAllowed = "move"
	event.dataTransfer.setData("text/plain", key)
}

function drop(targetKey) {
	if (dragKey.value && dragKey.value !== targetKey) emit("move", dragKey.value, targetKey)
	endDrag()
}

function endDrag() {
	dragKey.value = ""
	dropTarget.value = ""
}
</script>

<style scoped>
.ta-sheet-scroll { max-height: calc(100vh - 230px); min-height: 320px; overflow: auto; border: 1px solid var(--erp-border); border-radius: var(--erp-radius-md); background: var(--erp-surface); }
.ta-sheet-table { border-collapse: separate; border-spacing: 0; table-layout: fixed; font-size: var(--erp-font-size-table); color: var(--erp-text); }
th, td { padding: 7px 9px; border-right: 1px solid var(--erp-border-subtle); border-bottom: 1px solid var(--erp-border-subtle); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; background: var(--erp-surface); text-align: left; }
thead th { position: sticky; top: 0; z-index: 2; background: var(--erp-surface-muted); color: var(--erp-text-secondary); font-weight: 600; cursor: grab; vertical-align: bottom; user-select: none; white-space: normal; overflow: visible; word-break: normal; overflow-wrap: normal; hyphens: none; line-height: 1.25; }
thead th.is-frozen { z-index: 4; }
td.is-frozen { position: sticky; z-index: 1; }
th.is-frozen { position: sticky; }
.is-last-frozen { box-shadow: 2px 0 0 var(--erp-border-strong); }
td.is-band-1 { background: var(--erp-surface-soft); }
th.is-band-1 { background: var(--erp-surface-hover); }
.is-number { text-align: right; font-variant-numeric: tabular-nums; }
.ta-sheet-head__group { display: block; font-size: var(--erp-font-size-caption); color: var(--erp-text-muted); text-transform: uppercase; letter-spacing: 0.02em; }
.ta-sheet-head__label { display: flex; align-items: flex-end; gap: 4px; }
.ta-sheet-head__label > span:first-child { min-width: 0; }
.ta-sheet-resize { position: absolute; top: 0; right: 0; bottom: 0; z-index: 1; width: 7px; cursor: col-resize; touch-action: none; }
.ta-sheet-resize:hover, .ta-sheet-resize:active { background: linear-gradient(to right, transparent 4px, var(--erp-accent) 4px); }
.ta-sheet-head__label > span:first-child .pi { margin-right: 4px; font-size: 11px; color: var(--erp-accent); }
th.is-drop-target { box-shadow: inset 3px 0 0 var(--erp-accent); }
th.is-dragging { opacity: 0.5; }
tbody tr:hover td { background: var(--erp-surface-hover); }
td.is-input { padding: 3px 5px; }
td.is-save-error { box-shadow: inset 0 0 0 2px var(--erp-danger); }
td.ta-tone--late { background: var(--erp-danger-soft); color: var(--erp-danger); font-weight: 600; }
td.ta-tone--overdue { background: var(--erp-attention-soft); color: var(--erp-attention-text); font-weight: 600; }
td.ta-tone--done, td.ta-tone--early { color: var(--erp-success-text); }
.ta-sheet-link { max-width: 100%; padding: 0; border: 0; background: none; color: var(--erp-accent); font: inherit; font-weight: 600; text-align: left; overflow: hidden; text-overflow: ellipsis; cursor: pointer; }
.ta-sheet-link:hover { text-decoration: underline; }
.ta-sheet-link:focus-visible { outline: 2px solid var(--erp-accent); outline-offset: 2px; border-radius: 2px; }
.ta-sheet-more td { position: sticky; left: 0; color: var(--erp-text-muted); }
</style>

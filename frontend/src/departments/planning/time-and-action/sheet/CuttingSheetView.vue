<template>
	<section class="ta-sheet erp-workspace" :aria-label="`${tab.label} cutting sheet`">
		<div class="ta-sheet__toolbar">
			<div class="ta-sheet__filters">
				<MultiSelectField v-model="stages" :options="stageOptions" option-label="label" option-value="value" label="Status" placeholder="All statuses" display="comma" :max-selected-labels="1" selected-items-label="{0} statuses" />
			</div>
			<div class="ta-sheet__actions">
				<label class="ta-sheet__toggle"><Checkbox :model-value="layout.showCompleted" binary :input-id="`ta-show-completed-${tab.value}`" @update:model-value="updateLayout({ ...layout, showCompleted: $event })" /><span>Show completed ({{ completedTotal }})</span></label>
				<span v-if="viewLabel" class="ta-sheet__view-chip"><i class="pi pi-filter-fill" aria-hidden="true" />{{ viewLabel }}<button type="button" class="ta-sheet__clear-view" @click="clearView">Clear all</button></span>
				<span class="ta-sheet__count" aria-live="polite">{{ countLabel }}</span>
				<SheetColumnsPanel :columns="columns" :layout="layout" @visible="setColumnVisible" @frozen="setColumnFrozen" @move="move" />
				<Button label="Reset layout" icon="pi pi-refresh" size="small" severity="secondary" text :disabled="!isCustomized" @click="reset" />
			</div>
		</div>
		<div v-if="loading && !rows.length" class="ta-sheet__empty"><i class="pi pi-spin pi-spinner" aria-hidden="true" />Loading Time and Actions…</div>
		<div v-else-if="!rows.length" class="ta-sheet__empty"><i class="pi pi-calendar-clock" aria-hidden="true" />{{ emptyText }}</div>
		<SheetGrid
			v-else
			:columns="arranged"
			:rows="displayed"
			:today="today"
			:can-edit="canEdit"
			:can-edit-serial-no="canEditSerialNo"
			:save-state="saveState"
			:filters="layout.filters"
			:sorts="layout.sorts"
			@move="move"
			@resize="resizeColumn"
			@open="emit('open', $event)"
			@edit="edit"
			@column-menu="(target, column) => columnMenu.open(target, column)"
			@settle="refreshWhenIdle"
		/>
		<ColumnMenu ref="columnMenu" :columns="columns" :rows="baseRows" :filters="layout.filters" :sorts="layout.sorts" :accessor="sheetAccessor" @filters="setFilters" @sorts="setSorts" />
	</section>
</template>

<script setup>
import Button from "primevue/button"
import Checkbox from "primevue/checkbox"
import { computed, ref } from "vue"

import MultiSelectField from "../../../../components/common/MultiSelectField.vue"
import ColumnMenu from "./ColumnMenu.vue"
import { getSheetColumns, sheetAccessor } from "./sheetColumns.js"
import { columnValues, completedCount, filterCount, hideCompleted } from "./sheetFilters.js"
import { arrangeColumns, moveColumn, setFrozen, setVisible, setWidth } from "./sheetLayout.js"
import SheetColumnsPanel from "./SheetColumnsPanel.vue"
import SheetGrid from "./SheetGrid.vue"
import { isCuttingRowCompleted, layoutFromLegacy, sheetLayoutKey } from "./sheetTabs.js"
import { useColumnView } from "./useColumnView.js"
import { useSheetLayout } from "./useSheetLayout.js"

/** One cutting sheet (Machine or Manual) with its own saved layout, column filters, sorts, Status filter and Show completed; edits go to the page's autosave. */
const props = defineProps({
	tab: { type: Object, required: true },
	rows: { type: Array, required: true },
	steps: { type: Array, required: true },
	today: { type: String, required: true },
	canEdit: Boolean,
	canEditSerialNo: Boolean,
	loading: Boolean,
	saveState: { type: Object, default: () => ({}) },
})
const emit = defineEmits(["open", "edit"])
const DEFAULT_SORTS = [{ key: "cutting_priority", direction: "asc" }]
const { layout, isCustomized, update: updateLayout, reset } = useSheetLayout(sheetLayoutKey(props.tab), { fallback: layoutFromLegacy })
const columns = computed(() => getSheetColumns(props.steps, props.tab))
const arranged = computed(() => arrangeColumns(columns.value, layout.value))
const stages = ref([])
const liveRows = computed(() => hideCompleted(props.rows, layout.value.showCompleted, isCuttingRowCompleted))
const stageOptions = computed(() => columnValues({ key: "stage" }, liveRows.value).filter(Boolean).map((stage) => ({ label: stage, value: stage })))
const baseRows = computed(() => (stages.value.length ? liveRows.value.filter((row) => stages.value.includes(row.stage)) : liveRows.value))
const completedTotal = computed(() => completedCount(props.rows, isCuttingRowCompleted))
const { displayed, refresh: refreshView } = useColumnView({
	columns, rows: baseRows, filters: () => layout.value.filters, sorts: () => (layout.value.sorts.length ? layout.value.sorts : DEFAULT_SORTS), accessor: sheetAccessor,
})
const columnMenu = ref(null)
const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`
const countLabel = computed(() => {
	if (props.loading) return "Loading…"
	const total = plural(props.rows.length, "T&A")
	return displayed.value.length === props.rows.length ? total : `${displayed.value.length} of ${total}`
})
const viewLabel = computed(() => {
	const filters = filterCount(layout.value.filters)
	const sorts = layout.value.sorts.length
	return [filters && plural(filters, "filter"), sorts && plural(sorts, "sort level")].filter(Boolean).join(" · ")
})
const emptyText = computed(() => `No ${props.tab.label} T&A matches these filters.`)
let editedSinceRefresh = false

const move = (key, targetKey) => updateLayout(moveColumn(columns.value, layout.value, key, targetKey))
const setColumnVisible = (key, visible) => updateLayout(setVisible(layout.value, key, visible))
const setColumnFrozen = (key, frozen) => updateLayout(setFrozen(layout.value, key, frozen))
const resizeColumn = (key, width) => updateLayout(setWidth(layout.value, key, width))
const setFilters = (next) => updateLayout({ ...layout.value, filters: next })
const setSorts = (next) => updateLayout({ ...layout.value, sorts: next })
const clearView = () => updateLayout({ ...layout.value, filters: {}, sorts: [] })

function edit(row, column, value) {
	editedSinceRefresh = true
	emit("edit", row, column, value)
}

/** Re-apply the filters and sorts after an edit, once no grid input has focus, so rows never move mid-typing; `saved` marks a save reply (renumbered Serial Nos) as an edit. */
function refreshWhenIdle(saved = false) {
	if (saved) editedSinceRefresh = true
	setTimeout(() => {
		if (!editedSinceRefresh || document.activeElement?.closest?.(".ta-sheet-table tbody")) return
		editedSinceRefresh = false
		refreshView()
	})
}

defineExpose({ refreshWhenIdle })
</script>

<style scoped>
.ta-sheet { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--erp-space-3); min-width: 0; }
.ta-sheet__toolbar { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: var(--erp-space-3); min-width: 0; }
.ta-sheet__filters { display: grid; grid-template-columns: minmax(160px, 220px); align-items: end; min-width: 0; }
.ta-sheet__filters :deep(.p-multiselect) { width: 100%; min-width: 0; }
.ta-sheet__actions { display: flex; flex: 1 1 auto; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: var(--erp-space-2); min-width: 0; max-width: 100%; }
.ta-sheet__toggle { display: inline-flex; align-items: center; gap: 6px; font-size: calc(var(--erp-font-size-table) * 1.1); color: var(--erp-text-secondary); cursor: pointer; }
.ta-sheet__view-chip { display: inline-flex; align-items: center; gap: 6px; padding: 2px 4px 2px 10px; border: 1px solid var(--erp-accent); border-radius: var(--erp-pill-radius); background: var(--erp-accent-soft); color: var(--erp-accent-ink); font-size: calc(var(--erp-font-size-table) * 1.1); font-weight: 600; white-space: nowrap; max-width: 100%; min-width: 0; }
.ta-sheet__view-chip .pi { flex: none; font-size: 10px; }
.ta-sheet__clear-view { flex: none; padding: 1px 8px; border: 0; border-radius: var(--erp-pill-radius); background: none; color: inherit; font: inherit; text-decoration: underline; cursor: pointer; }
.ta-sheet__clear-view:hover { background: var(--erp-surface); }
.ta-sheet__count { white-space: nowrap; color: var(--erp-text-muted); font-size: calc(var(--erp-font-size-table) * 1.1); font-variant-numeric: tabular-nums; }
.ta-sheet__empty { display: flex; align-items: center; justify-content: center; gap: var(--erp-space-2); min-height: 240px; border: 1px dashed var(--erp-border); border-radius: var(--erp-radius-md); color: var(--erp-text-muted); }
@media (max-width: 560px) {
	.ta-sheet__filters { grid-template-columns: 1fr; width: 100%; }
}
</style>

<template>
	<section class="fa-tab" aria-label="Finishing Allocation">
		<div class="fa-tab__bar">
			<div v-if="canCreate" class="fa-tab__new">
				<LinkField v-model="newUnit.unit" doctype="Supplier" label="Unit" :filters="{ is_company_location: 1 }" placeholder="Add a unit" class="fa-tab__unit-field" />
				<Button label="Add unit" icon="pi pi-plus" size="small" severity="secondary" :disabled="!newUnit.unit" :loading="newUnit.busy" @click="addUnit" />
			</div>
			<div class="fa-tab__actions">
				<label class="fa-tab__toggle"><Checkbox :model-value="layout.showCompleted" binary input-id="fa-show-completed" @update:model-value="updateLayout({ ...layout, showCompleted: $event })" /><span>Show completed ({{ completedTotal }})</span></label>
				<span v-if="countsLabel" class="fa-tab__count" aria-live="polite">{{ countsLabel }}</span>
				<span v-if="viewLabel" class="fa-tab__view-chip"><i class="pi pi-filter-fill" aria-hidden="true" />{{ viewLabel }}<button type="button" @click="updateLayout({ ...layout, filters: {}, sorts: [] })">Clear all</button></span>
				<SheetColumnsPanel :columns="CHOOSABLE_COLUMNS" :layout="layout" @visible="(key, visible) => updateLayout(setVisible(layout, key, visible))" @frozen="(key, frozen) => updateLayout(setFrozen(layout, key, frozen))" @move="(key, target) => updateLayout(moveColumn(CHOOSABLE_COLUMNS, layout, key, target))" />
				<Button label="Reset layout" icon="pi pi-refresh" size="small" severity="secondary" text :disabled="!isCustomized" @click="reset" />
			</div>
		</div>
		<WorkspaceLoadError v-if="loadError" :message="loadError" :loading="loading" @retry="load" />
		<div v-else-if="loading && !units.length" class="fa-tab__empty"><i class="pi pi-spin pi-spinner" aria-hidden="true" />Loading Finishing Allocation…</div>
		<div v-else-if="!units.length" class="fa-tab__empty"><i class="pi pi-sitemap" aria-hidden="true" />No unit has a Finishing Allocation yet.</div>
		<UnassignedLotsTable v-if="shownUnassigned.length" :lots="shownUnassigned" :units="unitOptions" :can-write="canWrite" :busy="unassigned.busy" :error="unassigned.error" @assign="assign" @delete="deleteUnassignedRow" />
		<UnitAllocationTable
			v-for="unit in units"
			:key="unit.allocation.name"
			:unit="unit"
			:can-write="canWrite"
			:can-edit-allocation="canEditAllocation"
			:drag="drag"
			:layout="layout"
			@filters="updateLayout({ ...layout, filters: $event })"
			@sorts="updateLayout({ ...layout, sorts: $event })"
			@resize="(key, width) => updateLayout(setWidth(layout, key, width))"
			@edited="queueSave(unit)"
			@merge="(row) => mergeBack(unit, row.name)"
			@delete="(row) => deleteRow(unit, row)"
			@reorder="(row, beforeRow) => reorder(unit, row, beforeRow)"
			@move="(target) => move(unit, target)"
			@start-date="(value) => setStartDate(unit, value)"
			@freeze="freeze(unit)"
			@reload="load"
		/>
	</section>
</template>

<script setup>
import Button from "primevue/button"
import Checkbox from "primevue/checkbox"
import { useConfirm } from "primevue/useconfirm"
import { computed, onActivated, reactive, ref } from "vue"

import {
	addAllocationLots, createAllocation, deleteAllocationRow, deleteUnassigned, freezeDispatchDates, getAllocations, getPendingTabCounts, getUnassignedLots, mergeBackAllocationRow, moveAllocationRow, saveAllocation,
} from "../../../../api/finishingAllocation.js"
import LinkField from "../../../../components/common/LinkField.vue"
import WorkspaceLoadError from "../../../../components/common/WorkspaceLoadError.vue"
import SheetColumnsPanel from "../sheet/SheetColumnsPanel.vue"
import { completedCount, filterCount, hideCompleted } from "../sheet/sheetFilters.js"
import { moveColumn, setFrozen, setVisible, setWidth } from "../sheet/sheetLayout.js"
import { useSheetLayout } from "../sheet/useSheetLayout.js"
import { createAllocationSaves } from "./allocationSaves.js"
import { CHOOSABLE_COLUMNS, FINISHING_LAYOUT_KEY, isFinishingCompleted, moveRow, pendingCountsText, rowName } from "./finishingAllocation.js"
import UnassignedLotsTable from "./UnassignedLotsTable.vue"
import UnitAllocationTable from "./UnitAllocationTable.vue"

/** Finishing Allocation tab: one card per unit, showing the Lots pending on the T&A Machine and Manual tabs (the rest behind Show completed) with those tab counts; edits save after a short pause and the server returns recomputed dates. Column layout, filters, sorts and Show completed are saved per user. */
const SAVE_DELAY_MS = 600
const confirm = useConfirm()
const units = ref([])
const canWrite = ref(false)
const canEditAllocation = ref(false)
const canCreate = ref(false)
const loading = ref(false)
const loadError = ref("")
const drag = reactive({ row: "", from: "", over: "" })
const newUnit = reactive({ unit: "", busy: false })
const { layout, isCustomized, update: updateLayout, reset } = useSheetLayout(FINISHING_LAYOUT_KEY)
const completedTotal = computed(() => units.value.reduce((total, unit) => total + completedCount(unit.rows, isFinishingCompleted), completedCount(unassigned.lots, isFinishingCompleted)))
const viewLabel = computed(() => {
	const count = filterCount(layout.value.filters)
	const sorts = layout.value.sorts.length
	return [count && `${count} filter${count === 1 ? "" : "s"}`, sorts && `${sorts} sort level${sorts === 1 ? "" : "s"}`].filter(Boolean).join(" · ")
})
const unassigned = reactive({ lots: [], busy: "", error: "" })
const shownUnassigned = computed(() => hideCompleted(unassigned.lots, layout.value.showCompleted, isFinishingCompleted))
const emit = defineEmits(["counts"])
const pendingCounts = ref(null)
const countsLabel = computed(() => pendingCountsText(pendingCounts.value))
const unitOptions = computed(() => units.value.map((unit) => ({ label: unit.allocation.unit_name || unit.allocation.unit, value: unit.allocation.name })))

const toUnit = (allocation) => reactive({ allocation, rows: allocation.rows.map((row) => ({ ...row })), saving: false, merging: false, version: 0, extra: {}, timer: null, inflight: null, error: "" })

async function load() {
	loading.value = true
	loadError.value = ""
	try {
		const payload = await getAllocations()
		canWrite.value = Boolean(payload?.can_write)
		canEditAllocation.value = Boolean(payload?.can_edit_allocation)
		canCreate.value = Boolean(payload?.can_create)
		units.value = (payload?.allocations || []).map(toUnit)
		unassigned.lots = payload?.unassigned || []
		setCounts(payload?.pending_counts || null)
	} catch (reason) {
		loadError.value = reason?.message || "Unable to load Finishing Allocation."
	} finally {
		loading.value = false
	}
}

/** The page's pending counts, also sent up for the tab badge. */
function setCounts(counts) {
	pendingCounts.value = counts
	emit("counts", counts)
}

const { applyResult, queueSave, settle, mergeBack } = createAllocationSaves({
	units: () => units.value,
	save: saveAllocation,
	merge: mergeBackAllocationRow,
	delay: SAVE_DELAY_MS,
})

function reorder(unit, row, beforeRow) {
	unit.rows = moveRow(unit.rows, row, beforeRow)
	queueSave(unit)
}

/** The first open row's typed Start is the unit's first start date; cleared, or unchanged, it only saves the row as auto. */
function setStartDate(unit, value) {
	if (!value || value === unit.allocation.start_date) return queueSave(unit)
	unit.allocation.start_date = value
	queueSave(unit, { startDate: value })
}

async function move(target, { row, from, beforeRow }) {
	const source = units.value.find((unit) => unit.allocation.name === from)
	if (!source) return
	await Promise.all([settle(source), settle(target)])
	const index = beforeRow ? target.rows.findIndex((item) => item.name === beforeRow) : target.rows.length
	target.saving = source.saving = true
	try {
		const result = await moveAllocationRow(source.allocation, row, target.allocation, Math.max(index, 0))
		applyResult(source, result.source, source.version)
		applyResult(target, result.target, target.version)
	} catch (reason) {
		target.error = reason?.message || "Could not move the row."
	} finally {
		target.saving = source.saving = false
	}
}

const lastTarget = (unit) => Number([...unit.rows].reverse().find((row) => Number(row.target) > 0)?.target) || 12000

async function assign(lot, name) {
	const unit = units.value.find((item) => item.allocation.name === name)
	if (!unit) return
	unassigned.busy = lot.time_and_action
	unassigned.error = ""
	try {
		await settle(unit)
		const row = { lot: lot.lot, production_order: lot.production_order, target: lastTarget(unit) }
		applyResult(unit, await addAllocationLots(unit.allocation, [row]), unit.version)
		unassigned.lots = unassigned.lots.filter((item) => item !== lot)
	} catch (reason) {
		unassigned.error = reason?.message || `Could not add ${rowName(lot)}.`
	} finally {
		unassigned.busy = ""
	}
}

function deleteRow(unit, row) {
	confirm.require({
		header: "Delete row",
		message: `Delete ${rowName(row)} from ${unit.allocation.unit_name}?`,
		acceptLabel: "Delete",
		rejectLabel: "Cancel",
		accept: async () => {
			await settle(unit)
			unit.saving = true
			try {
				applyResult(unit, await deleteAllocationRow(unit.allocation, row.name), unit.version)
				const listed = await getUnassignedLots()
				unassigned.lots = listed?.unassigned || []
				setCounts(listed?.pending_counts || null)
			} catch (reason) {
				unit.error = reason?.message || `Could not delete ${rowName(row)}.`
			} finally {
				unit.saving = false
			}
		},
	})
}

function deleteUnassignedRow(lot) {
	confirm.require({
		header: "Delete row",
		message: `Delete ${rowName(lot)} from Unassigned?`,
		acceptLabel: "Delete",
		rejectLabel: "Cancel",
		accept: async () => {
			unassigned.busy = lot.time_and_action
			unassigned.error = ""
			try {
				await deleteUnassigned(lot.time_and_action)
				setCounts(await getPendingTabCounts())
				unassigned.lots = unassigned.lots.filter((item) => item !== lot)
			} catch (reason) {
				unassigned.error = reason?.message || `Could not delete ${rowName(lot)}.`
			} finally {
				unassigned.busy = ""
			}
		},
	})
}

function freeze(unit) {
	confirm.require({
		header: "Freeze dispatch dates",
		message: `Copy every Rev Dispatch date of ${unit.allocation.unit_name} into Frozen Dispatch? The slip is measured from this baseline.`,
		acceptLabel: "Freeze",
		rejectLabel: "Cancel",
		accept: async () => {
			await settle(unit)
			unit.saving = true
			try {
				applyResult(unit, await freezeDispatchDates(unit.allocation), unit.version)
			} catch (reason) {
				unit.error = reason?.message || "Could not freeze the dispatch dates."
			} finally {
				unit.saving = false
			}
		},
	})
}

async function addUnit() {
	newUnit.busy = true
	try {
		units.value.push(toUnit(await createAllocation(newUnit.unit)))
		newUnit.unit = ""
	} catch (reason) {
		loadError.value = reason?.message || "Could not add the unit."
	} finally {
		newUnit.busy = false
	}
}

onActivated(load)
defineExpose({ settle: () => Promise.all(units.value.map(settle)) })
</script>

<style scoped>
.fa-tab { display: grid; gap: var(--erp-space-4); }
.fa-tab__bar { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: var(--erp-space-3); }
.fa-tab__new { display: flex; flex-wrap: wrap; align-items: flex-end; gap: var(--erp-space-2); }
.fa-tab__unit-field { width: 240px; }
.fa-tab__actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--erp-space-2); margin-left: auto; }
.fa-tab__toggle { display: inline-flex; align-items: center; gap: 6px; font-size: calc(var(--erp-font-size-table) * 1.1); color: var(--erp-text-secondary); cursor: pointer; }
.fa-tab__count { white-space: nowrap; color: var(--erp-text-muted); font-size: calc(var(--erp-font-size-table) * 1.1); font-variant-numeric: tabular-nums; }
.fa-tab__view-chip { display: inline-flex; align-items: center; gap: 6px; padding: 2px 4px 2px 10px; border: 1px solid var(--erp-accent); border-radius: var(--erp-pill-radius); background: var(--erp-accent-soft); color: var(--erp-accent-ink); font-size: calc(var(--erp-font-size-table) * 1.1); font-weight: 600; }
.fa-tab__view-chip .pi { font-size: 10px; }
.fa-tab__view-chip button { padding: 1px 8px; border: 0; background: none; color: inherit; font: inherit; text-decoration: underline; cursor: pointer; }
.fa-tab__empty { display: flex; align-items: center; justify-content: center; gap: var(--erp-space-2); min-height: 200px; border: 1px dashed var(--erp-border); border-radius: var(--erp-radius-md); color: var(--erp-text-muted); }
</style>

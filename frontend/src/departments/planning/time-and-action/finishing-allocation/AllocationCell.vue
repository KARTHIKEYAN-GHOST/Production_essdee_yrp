<template>
	<template v-if="column.key === 'idx'">{{ position }}</template>
	<template v-else-if="column.key === 'style'">{{ row.style || "—" }}</template>
	<span v-else-if="column.key === 'lot'" class="fa-lot">
		<DocumentLink v-if="row.lot" doctype="SD YRP Lot" :name="row.lot" /><DocumentLink v-else doctype="YRP Production Order" :name="row.production_order" />
		<span v-if="row.quantity" class="fa-tag">split</span>
		<span v-else-if="row.is_balance" class="fa-tag">balance</span>
		<button v-if="canWrite && isSplitRow(row)" type="button" class="fa-merge" :aria-label="`Merge back ${rowName(row)}`" @click="emit('merge')" @mouseenter.stop="emit('merge-hover', $event.currentTarget)" @mouseleave.stop="emit('merge-leave')"><i class="pi pi-arrow-down-left-and-arrow-up-right-to-center" aria-hidden="true" />Merge</button>
		<span v-if="row.split_excess" class="fa-tag fa-tag--danger">over plan</span>
		<span v-if="warning" class="fa-tag fa-tag--warning">{{ warning }}</span>
		<button v-if="canWrite" type="button" class="fa-delete" :aria-label="`Delete ${rowName(row)}`" @click="emit('delete')"><i class="pi pi-trash" aria-hidden="true" /></button>
	</span>
	<span v-else-if="column.key === 'mrp_status'" class="fa-chip" :class="`fa-chip--${mrpTone(row.mrp_status)}`">{{ row.mrp_status }}</span>
	<template v-else-if="column.key === 'work_order'"><DocumentLink v-if="row.work_order" doctype="YRP Work Order" :name="row.work_order" /><span v-else class="fa-muted">Not raised</span></template>
	<span v-else-if="column.key === 'planned_qty'" :class="{ 'is-excess': row.split_excess }">{{ formatQty(row.planned_qty) }}</span>
	<span v-else-if="column.key === 'start_date'" class="fa-start-cell">
		<DateField v-if="canWrite && canEditAllocation" class="fa-start" :model-value="row.start_date || ''" :aria-label="`Start of ${rowName(row)}`" :show-button-bar="false" @update:model-value="typedStart" />
		<template v-else>{{ formatDisplayDate(row.start_date) }}</template>
		<span v-if="row.is_start_auto === false" class="fa-typed-dot" aria-hidden="true" />
	</span>
	<input
		v-else-if="column.editable"
		:value="row[column.key]"
		:type="column.type"
		:min="column.key === 'target' ? 1 : column.type === 'number' ? 0 : undefined"
		class="fa-input"
		:class="{ 'is-number': column.type === 'number' }"
		:disabled="!canWrite"
		:placeholder="column.key === 'quantity' ? '—' : undefined"
		:aria-label="`${column.label} of ${rowName(row)}`"
		@input="edited($event.target.value)"
	/>
	<template v-else-if="column.key === 'duration'">{{ formatDuration(row.duration) }}</template>
	<template v-else-if="column.key === 'frozen_dispatch_date'">
		{{ formatDisplayDate(row.frozen_dispatch_date) }}
		<span v-if="slipText(row.slip)" class="fa-slip" :class="`fa-slip--${slipTone(row.slip) || 'zero'}`">{{ slipText(row.slip) }}</span>
	</template>
	<template v-else-if="column.date">{{ formatDisplayDate(row[column.key]) }}</template>
	<span v-else-if="column.key === 'status'" class="fa-chip" :class="`fa-chip--${statusTone(row)}`">{{ row.status }}</span>
	<template v-else>{{ row[column.key] }}</template>
</template>

<script setup>
import DateField from "../../../../components/common/DateField.vue"
import DocumentLink from "../../../../components/common/DocumentLink.vue"
import { formatDisplayDate } from "../../../../utils/dateFormat.js"
import { formatDuration, formatQty, isSplitRow, mrpTone, rowName, slipText, slipTone, statusTone } from "./finishingAllocation.js"

/** Content of one Finishing Allocation cell; editable inputs write the row in place and emit `edited` (a target only when above zero); every row's typed Start, Dispatched rows included, stays on the row (the Allocation Edit User's alone, `canEditAllocation`) and shows a blue dot (`edited`; cleared goes back to auto), except the first open row's, which is the unit's first start date (`start-date`); a split Lot's row offers Merge back (`merge`); every row offers Delete (`delete`). */
const props = defineProps({
	column: { type: Object, required: true },
	row: { type: Object, required: true },
	position: { type: Number, default: 0 },
	warning: { type: String, default: "" },
	canWrite: { type: Boolean, default: false },
	canEditAllocation: { type: Boolean, default: false },
	isStartRow: { type: Boolean, default: false },
})
const emit = defineEmits(["edited", "start-date", "merge", "merge-hover", "merge-leave", "delete"])

function typedStart(value) {
	props.row.start_date = value
	props.row.is_start_auto = props.isStartRow || !value
	if (props.isStartRow) emit("start-date", value)
	else emit("edited")
}

function edited(raw) {
	props.row[props.column.key] = props.column.type === "number" && raw !== "" ? Number(raw) : raw
	if (props.column.key !== "target" || Number(props.row.target) > 0) emit("edited")
}
</script>

<style scoped>
.is-excess { color: var(--erp-danger); font-weight: 600; }
.fa-start :deep(.p-datepicker-input) { height: 26px; padding: 2px 6px; font: inherit; }
.fa-start-cell { display: flex; align-items: center; gap: 4px; }
.fa-typed-dot { flex: none; width: 7px; height: 7px; border-radius: 50%; background: var(--erp-info); }
.fa-muted { color: var(--erp-text-muted); }
.fa-lot { display: flex; min-width: 0; overflow: hidden; align-items: center; gap: 4px; }
.fa-tag { padding: 0 6px; border-radius: var(--erp-pill-radius); background: var(--erp-surface-muted); color: var(--erp-text-secondary); font-size: 11px; line-height: 17px; }
.fa-merge { display: inline-flex; flex: none; align-items: center; gap: 3px; padding: 0 6px; border: 1px solid var(--erp-border); border-radius: var(--erp-pill-radius); background: var(--erp-surface); color: var(--erp-accent-ink); font: inherit; font-size: 11px; line-height: 15px; cursor: pointer; }
.fa-merge .pi { font-size: 9px; }
.fa-merge:hover, .fa-merge:focus-visible { border-color: var(--erp-accent); background: var(--erp-accent-soft); outline: none; }
.fa-delete { display: inline-flex; flex: none; align-items: center; margin-left: auto; padding: 2px 5px; border: 1px solid transparent; border-radius: var(--erp-pill-radius); background: none; color: var(--erp-danger); font: inherit; font-size: 11px; line-height: 15px; cursor: pointer; }
.fa-delete .pi { font-size: 10px; }
.fa-delete:hover, .fa-delete:focus-visible { border-color: var(--erp-danger); background: var(--erp-danger-soft); outline: none; }
.fa-tag--danger { background: var(--erp-danger-soft); color: var(--erp-danger); }
.fa-tag--warning { background: var(--erp-warning-soft); color: var(--erp-attention-text); }
.fa-chip { display: inline-block; max-width: 100%; overflow: hidden; padding: 1px 8px; border-radius: var(--erp-pill-radius); font-size: 12px; line-height: 18px; text-overflow: ellipsis; vertical-align: middle; }
.fa-chip--success { background: var(--erp-success-soft); color: var(--erp-success-text); }
.fa-chip--danger { background: var(--erp-danger-soft); color: var(--erp-danger); }
.fa-chip--warning { background: var(--erp-warning-soft); color: var(--erp-attention-text); }
.fa-chip--info { background: var(--erp-info-soft); color: var(--erp-info); }
.fa-chip--muted { background: var(--erp-surface-muted); color: var(--erp-text-muted); }
.fa-input { width: 100%; min-width: 0; padding: 3px 6px; border: 1px solid transparent; border-bottom-color: var(--erp-border-subtle); border-radius: 5px; background: transparent; color: inherit; font: inherit; }
.fa-input.is-number { text-align: right; font-variant-numeric: tabular-nums; }
.fa-input:hover:not(:disabled) { border-color: var(--erp-border); }
.fa-input:focus { border-color: var(--erp-accent); outline: none; background: var(--erp-surface); box-shadow: var(--erp-focus-ring); }
.fa-slip { margin-left: 4px; padding: 0 5px; border-radius: var(--erp-pill-radius); font-size: 11px; font-weight: 600; }
.fa-slip--danger { background: var(--erp-danger-soft); color: var(--erp-danger); }
.fa-slip--success { background: var(--erp-success-soft); color: var(--erp-success-text); }
.fa-slip--zero { background: var(--erp-surface-muted); color: var(--erp-text-muted); }
</style>

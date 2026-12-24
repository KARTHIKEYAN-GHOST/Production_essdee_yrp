<template>
	<Dialog
		:visible="visible"
		modal
		dismissable-mask
		:draggable="false"
		header="Print Dashboard"
		class="pd-print-dialog"
		@update:visible="emit('update:visible', $event)"
	>
		<div class="pd-print-dialog__body">
			<div class="pd-print-dialog__bar">
				<p class="pd-print-dialog__summary">
					Select the columns to print for <b>{{ plural(rowCount, unit) }}</b>.
					<span>{{ selectedCount }} of {{ columns.length }} columns selected · {{ mandatoryLabels }} always included.</span>
				</p>
				<div class="pd-print-dialog__quick">
					<button
						type="button"
						class="pd-filter__action"
						:disabled="allSelected"
						data-print-select-all
						@click="selectAll"
					>
						Select all
					</button>
					<button
						type="button"
						class="pd-filter__action pd-filter__action--danger"
						:disabled="onlyMandatorySelected"
						data-print-mandatory-only
						@click="selectMandatoryOnly"
					>
						Mandatory only
					</button>
				</div>
			</div>

			<div class="pd-print-cols" role="group" aria-label="Columns to print">
				<label
					v-for="column in columns"
					:key="column.key"
					class="pd-print-col"
					:class="{
						'is-mandatory': isMandatory(column.key),
						'is-selected': isSelected(column.key),
					}"
					:data-print-option="column.key"
				>
					<Checkbox
						:model-value="isSelected(column.key)"
						binary
						:disabled="isMandatory(column.key)"
						:input-id="`pd-print-col-${column.key}`"
						@update:model-value="toggleColumn(column.key, $event)"
					/>
					<span class="pd-print-col__label">{{ column.label }}</span>
					<span v-if="isMandatory(column.key)" class="pd-print-col__badge">Required</span>
				</label>
			</div>
		</div>

		<template #footer>
			<div class="pd-print-dialog__footer">
				<Button label="Cancel" severity="secondary" text @click="emit('update:visible', false)" />
				<Button icon="pi pi-print" label="Print" :disabled="!rowCount" data-print-confirm @click="confirmPrint" />
			</div>
		</template>
	</Dialog>
</template>

<script setup>
import Button from "primevue/button"
import Checkbox from "primevue/checkbox"
import Dialog from "primevue/dialog"
import { computed, ref, watch } from "vue"

import { plural } from "./dashboardFormat.js"
import {
	isMandatoryPrintColumn,
	loadPrintColumnPreferences,
	normalizeSelectedPrintColumns,
	resolveSelectedPrintColumns,
	savePrintColumnPreferences,
} from "./dashboardPrint.js"

/** Column picker dialog for printing Dashboard rows; remembers the user's last printed selection. */
const props = defineProps({
	visible: Boolean,
	columns: { type: Array, default: () => [] },
	rowCount: { type: Number, default: 0 },
	unit: { type: String, default: "lot" },
	userId: { type: String, default: "" },
})
const emit = defineEmits(["update:visible", "print"])

const selectedKeys = ref([])

function syncSelectionFromPreferences() {
	const prefs = loadPrintColumnPreferences(props.userId)
	selectedKeys.value = resolveSelectedPrintColumns(props.columns, prefs)
}

watch(
	() => props.visible,
	(isOpen) => {
		if (isOpen) syncSelectionFromPreferences()
	},
	{ immediate: true },
)

const selectedSet = computed(() => new Set(selectedKeys.value))
const selectedCount = computed(() => props.columns.filter((column) => selectedSet.value.has(column.key)).length)
const optionalColumns = computed(() => props.columns.filter((column) => !isMandatoryPrintColumn(column.key)))
const mandatoryLabels = computed(() => props.columns.filter((column) => isMandatoryPrintColumn(column.key)).map((column) => column.label).join(", "))
const allSelected = computed(() => optionalColumns.value.every((column) => selectedSet.value.has(column.key)))
const onlyMandatorySelected = computed(() => optionalColumns.value.every((column) => !selectedSet.value.has(column.key)))

function isMandatory(key) {
	return isMandatoryPrintColumn(key)
}

function isSelected(key) {
	return isMandatoryPrintColumn(key) || selectedSet.value.has(key)
}

function toggleColumn(key, checked) {
	if (isMandatoryPrintColumn(key)) return
	const next = new Set(selectedKeys.value)
	if (checked) next.add(key)
	else next.delete(key)
	selectedKeys.value = normalizeSelectedPrintColumns(props.columns, [...next])
}

function selectAll() {
	selectedKeys.value = props.columns.map((column) => column.key)
}

function selectMandatoryOnly() {
	selectedKeys.value = normalizeSelectedPrintColumns(props.columns, [])
}

function confirmPrint() {
	const normalized = normalizeSelectedPrintColumns(props.columns, selectedKeys.value)
	savePrintColumnPreferences(props.userId, props.columns, normalized)
	emit("update:visible", false)
	emit("print", normalized)
}
</script>

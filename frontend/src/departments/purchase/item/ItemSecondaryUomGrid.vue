<template>
	<div class="erp-table-wrap">
		<table v-entry-table class="erp-data-table secondary-uom-grid">
			<thead>
				<tr>
					<th scope="col"></th>
					<th :colspan="stages.length" scope="colgroup" class="secondary-uom-grid__check">Manage Stock</th>
					<th v-if="editable" scope="col"></th>
				</tr>
				<tr>
					<th scope="col">UOM</th>
					<th v-for="stage in stages" :key="stage" scope="col" class="secondary-uom-grid__check">{{ stage }}</th>
					<th v-if="editable" scope="col"><span class="sr-only">Remove</span></th>
				</tr>
			</thead>
			<tbody>
				<tr v-for="(uom, index) in uoms" :key="index">
					<th scope="row">
						<LinkField v-if="editable" :model-value="uom" doctype="UOM" aria-label="Secondary UOM" :show-open-button="false" :disabled="disabled" :invalid="!uom || uoms.indexOf(uom) !== index" @update:model-value="renameUom(index, $event)" />
						<span v-else>{{ uom }}</span>
					</th>
					<td v-for="stage in stages" :key="stage" class="secondary-uom-grid__check">
						<Checkbox v-if="editable" :model-value="grid.mandatory[stage].includes(uom)" binary :disabled="disabled || !uom" :aria-label="`${uom} Manage Stock for ${stage}`" @update:model-value="setMandatory(uom, stage, $event)" />
						<i v-else-if="grid.mandatory[stage].includes(uom)" class="pi pi-check" :aria-label="`${uom} Manage Stock for ${stage}`" />
					</td>
					<td v-if="editable"><Button icon="pi pi-trash" text severity="secondary" size="small" :aria-label="`Remove ${uom || 'UOM'}`" :disabled="disabled" @click="removeUom(index)" /></td>
				</tr>
				<tr class="secondary-uom-grid__default">
					<th scope="row">Default<span v-if="editable" class="erp-required-mark" aria-hidden="true">*</span></th>
					<td v-for="stage in stages" :key="stage">
						<span v-if="grid.mandatory[stage].length" class="secondary-uom-grid__muted" title="A stage with a Manage Stock UOM has no Default">—</span>
						<Select v-else-if="editable" :model-value="grid.defaults[stage] || null" :options="uoms.filter(Boolean)" show-clear placeholder="Select Default" fluid :disabled="disabled" :invalid="needsDefault(stage)" :aria-label="`Default Secondary UOM for ${stage}`" @update:model-value="setDefault(stage, $event)" />
						<span v-else>{{ grid.defaults[stage] || "—" }}</span>
					</td>
					<td v-if="editable"></td>
				</tr>
			</tbody>
		</table>
	</div>
</template>

<script setup>
import Button from "primevue/button"
import Checkbox from "primevue/checkbox"
import Select from "primevue/select"
import { computed, ref, watch } from "vue"
import LinkField from "../../../components/common/LinkField.vue"
import { vEntryTable } from "../../../components/common/childGrid/entryTable.js"
import { secondaryUomGrid, secondaryUomGridRows } from "./itemTables.js"

const props = defineProps({ values: { type: Object, required: true }, stages: { type: Array, required: true }, editable: Boolean, disabled: Boolean })
const rows = computed(() => props.values.secondary_uoms || [])
const uoms = ref([])
// UOMs with no tick yet have no rows, so the grid keeps its own UOM list.
watch(rows, (current) => {
	const missing = current.map((row) => row.uom).filter((uom) => uom && !uoms.value.includes(uom))
	if (missing.length) uoms.value = [...uoms.value, ...new Set(missing)]
}, { immediate: true })
const grid = computed(() => secondaryUomGrid(rows.value, props.stages, uoms.value))

function write(next) {
	props.values.secondary_uoms = secondaryUomGridRows(next, props.stages, rows.value)
}
function needsDefault(stage) {
	return uoms.value.some(Boolean) && !grid.value.mandatory[stage].length && !grid.value.defaults[stage]
}
function setMandatory(uom, stage, checked) {
	const next = grid.value
	next.mandatory[stage] = checked ? [...next.mandatory[stage], uom] : next.mandatory[stage].filter((other) => other !== uom)
	write(next)
}
function setDefault(stage, uom) {
	const next = grid.value
	next.defaults[stage] = uom || ""
	write(next)
}
function renameUom(index, uom) {
	const next = grid.value
	const old = uoms.value[index]
	uoms.value[index] = uom || ""
	next.uoms = [...uoms.value]
	for (const stage of props.stages) {
		next.mandatory[stage] = next.mandatory[stage].map((other) => (other === old ? uom : other))
		if (next.defaults[stage] === old) next.defaults[stage] = uom || ""
	}
	write(next)
}
function removeUom(index) {
	uoms.value.splice(index, 1)
	write(secondaryUomGrid(rows.value, props.stages, uoms.value))
}
function addUom() {
	uoms.value.push("")
}
defineExpose({ addUom })
</script>

<style scoped>
.secondary-uom-grid tbody th { position: static; min-width: 180px; padding: var(--erp-table-cell-pad-y) var(--erp-table-cell-pad-x); color: var(--erp-text); font-size: var(--erp-font-size-table); font-weight: var(--erp-font-weight-semibold); text-align: left; text-transform: none; background: transparent; border-bottom: 1px solid var(--erp-border-subtle); }
.secondary-uom-grid .secondary-uom-grid__check { text-align: center; }
.secondary-uom-grid td.secondary-uom-grid__check i { color: var(--erp-success-text); font-weight: 700; }
.secondary-uom-grid__default td { min-width: 130px; }
.secondary-uom-grid__muted { color: var(--erp-text-muted); }
</style>

<template>
	<div class="pmr-lot-program">
		<div class="pmr-fabrics" role="listbox" :aria-label="`Fabrics of ${lot.lot}`">
			<div
				v-for="table in tables"
				:key="table.cloth_item"
				role="option"
				tabindex="0"
				class="pmr-fabric"
				:class="{ 'pmr-fabric--active': table.cloth_item === selected?.cloth_item }"
				:aria-selected="table.cloth_item === selected?.cloth_item"
				@click="emit('select', table.cloth_item)"
				@keydown.enter.self.prevent="emit('select', table.cloth_item)"
				@keydown.space.self.prevent="emit('select', table.cloth_item)"
			>
				<strong>{{ table.cloth_item }}</strong>
				<span class="pmr-fabric__meta">{{ fabricMeta(table) }}</span>
				<span class="pmr-fabric__figures">
					<label class="pmr-fabric__pick" @click.stop>
						<Checkbox
							:model-value="clothSelection(clothPrograms, lot.lot, table.cloth_item) === 'all'"
							:indeterminate="clothSelection(clothPrograms, lot.lot, table.cloth_item) === 'some'"
							binary
							:disabled="!editable"
							:aria-label="`Select all ${table.cloth_item}`"
							@update:model-value="emit('cloth-selection', table.cloth_item, $event)"
						/>{{ formatKg(table.total) }} Kg
					</label>
					<span :class="clothAddition(table) ? 'pmr-fabric__add' : 'pmr-fabric__meta'">Add {{ formatSignedKg(clothAddition(table)) }}</span>
				</span>
			</div>
		</div>
		<PoMaterialRequestMatrix v-if="selected" :table="selected" :lot="lot.lot" :cloth-programs="clothPrograms" :editable="editable" @addition="(...args) => emit('addition', ...args)" @selection="(...args) => emit('selection', ...args)" />
		<p v-else class="pmr-lot-program__empty">No cloth program.</p>
		<div class="pmr-lot-program__totals">
			<span>Extra: <strong>{{ preview?.extra_percentage || 0 }}%</strong></span>
			<span>Added Kg: <strong>{{ formatSignedKg(lotAddition) }}</strong></span>
			<span>Lot Knitting Program Kg: <strong>{{ formatKg(programKg) }}</strong></span>
		</div>
		<h3 class="pmr-lot-program__yarn-head">Total Yarn for {{ lot.lot }} <span>all fabrics</span><span v-if="dirty" class="pmr-lot-program__note">stored on Save</span></h3>
		<PoMaterialRequestYarnTable :rows="yarns" :label="`Total Yarn for ${lot.lot}`" />
	</div>
</template>

<script setup>
import Checkbox from "primevue/checkbox"
import { computed } from "vue"
import PoMaterialRequestMatrix from "./PoMaterialRequestMatrix.vue"
import PoMaterialRequestYarnTable from "./PoMaterialRequestYarnTable.vue"
import { clothSelection, formatKg, formatSignedKg } from "./poMaterialRequestViews.js"

const props = defineProps({
	lot: { type: Object, required: true },
	preview: { type: Object, default: null },
	clothPrograms: { type: Array, default: () => [] },
	yarns: { type: Array, default: () => [] },
	selectedCloth: { type: String, default: "" },
	editable: Boolean,
	dirty: Boolean,
})
const emit = defineEmits(["select", "addition", "selection", "cloth-selection"])
const tables = computed(() => props.preview?.tables || [])
const selected = computed(() => tables.value.find((table) => table.cloth_item === props.selectedCloth) || tables.value[0])
const lotRows = computed(() => props.clothPrograms.filter((row) => row.lot === props.lot.lot))
const lotAddition = computed(() => lotRows.value.reduce((sum, row) => sum + (Number(row.additional_weight) || 0), 0))
const programKg = computed(() => tables.value.reduce((sum, table) => sum + (Number(table.total) || 0), 0))

const clothAddition = (table) => lotRows.value.filter((row) => row.cloth_item === table.cloth_item).reduce((sum, row) => sum + (Number(row.additional_weight) || 0), 0)
function fabricMeta(table) {
	const colours = table.colours?.length || 0
	return `${colours} colour${colours === 1 ? "" : "s"} · ${(table.fabric_groups || []).map((group) => group.fabric_type).join(", ")}`
}
</script>

<style scoped>
.pmr-fabrics { display: flex; flex-wrap: wrap; gap: 10px; margin: var(--erp-space-1) 0 6px; }
.pmr-fabric { display: grid; flex: 0 1 240px; min-width: 200px; gap: var(--erp-space-1); padding: 10px 14px; border: 1px solid var(--erp-border-strong); border-radius: var(--erp-panel-radius); background: var(--erp-surface); color: var(--erp-text); font: inherit; text-align: left; cursor: pointer; }
.pmr-fabric:hover { background: var(--erp-surface-soft); }
.pmr-fabric:focus-visible { outline: none; box-shadow: var(--erp-focus-ring); }
.pmr-fabric--active, .pmr-fabric--active:hover { border-color: var(--erp-accent); background: var(--erp-accent-soft); box-shadow: inset 0 0 0 1px var(--erp-accent); }
.pmr-fabric--active strong { color: var(--erp-accent-ink); }
.pmr-fabric__meta { color: var(--erp-text-muted); font-size: var(--erp-font-size-caption); }
.pmr-fabric__figures { display: flex; justify-content: space-between; gap: var(--erp-space-2); font-size: var(--erp-font-size-table); font-weight: 600; font-variant-numeric: tabular-nums; }
.pmr-fabric__add { color: var(--erp-accent-ink); }
.pmr-fabric__pick { display: inline-flex; align-items: center; gap: var(--erp-space-2); cursor: pointer; }
.pmr-lot-program__empty { color: var(--erp-text-muted); text-align: center; padding: var(--erp-space-6); }
.pmr-lot-program__totals { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 18px; margin: 10px 0 var(--erp-space-1); font-size: var(--erp-font-size-table); }
.pmr-lot-program__yarn-head { display: flex; flex-wrap: wrap; align-items: center; gap: var(--erp-space-2); margin: var(--erp-space-5) 0 var(--erp-space-2); font-size: var(--erp-font-size-body); }
.pmr-lot-program__yarn-head span { color: var(--erp-text-muted); font-size: var(--erp-font-size-caption); font-weight: 400; }
.pmr-lot-program__yarn-head .pmr-lot-program__note { padding: 2px var(--erp-space-2); border-radius: var(--erp-control-radius); background: var(--erp-attention-soft); color: var(--erp-attention); }
@media (max-width: 640px) { .pmr-fabric { flex: 1 1 100%; min-width: 0; } .pmr-lot-program__totals { justify-content: flex-start; } }
</style>

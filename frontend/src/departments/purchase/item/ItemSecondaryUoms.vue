<template>
	<ItemTableCard :label="field.label || 'Secondary Units of Measure'" :editable="editable">
		<template #actions><Button v-if="editable" label="Add Secondary UOM" icon="pi pi-plus" size="small" severity="secondary" outlined :disabled="disabled" @click="isStaged ? stageGrid.addUom() : addRow()" /></template>
		<Message v-for="message in uniqueProblemMessages(problems)" :key="message" severity="error" :closable="false">{{ message }}</Message>
		<ItemSecondaryUomGrid v-if="isStaged" ref="stageGrid" :values="values" :stages="stages" :editable="editable" :disabled="disabled" />
		<ChildGridTable v-else-if="rows.length || editable" :rows="rows" :columns="columns" :title="field.label || 'Secondary Units of Measure'" parent-doctype="Item" child-doctype="YRP Item Secondary UOM" :can-add="editable && !disabled" :add="addRow" :remove-row="editable && !disabled ? (index) => values.secondary_uoms.splice(index, 1) : null">
			<template #cell-uom="{ data }">
				<LinkField v-if="editable" v-model="data.uom" doctype="UOM" :aria-label="columnLabel('uom', 'UOM')" :show-open-button="false" :disabled="disabled" :invalid="!data.uom" />
				<span v-else>{{ data.uom }}</span>
			</template>
			<template #cell-is_default="{ data }">
				<Checkbox v-if="editable" :model-value="Boolean(Number(data.is_default))" binary :disabled="disabled || hasMandatory()" :aria-label="`${data.uom || 'UOM'} ${columnLabel('is_default', 'Default')}`" @update:model-value="setDefault(data, $event)" />
				<span v-else>{{ Number(data.is_default) ? "Yes" : "—" }}</span>
			</template>
			<template #cell-is_mandatory="{ data }">
				<Checkbox v-if="editable" :model-value="Boolean(Number(data.is_mandatory))" binary :disabled="disabled" :aria-label="`${data.uom || 'UOM'} ${columnLabel('is_mandatory', 'Manage Stock')}`" @update:model-value="setMandatory(data, $event)" />
				<span v-else>{{ Number(data.is_mandatory) ? "Yes" : "—" }}</span>
			</template>
		</ChildGridTable>
		<p v-else class="item-table-hint">No secondary units of measure.</p>
		<p v-if="editable" class="item-table-hint">{{ isStaged ? `Tick the UOMs each ${stageLabel} manages stock in; a row picks one of them. A ${stageLabel} with none ticked uses its Default.` : "Tick Manage Stock UOMs; each transaction row picks one of them and needs a Secondary Qty. Without any, mark one Default." }}</p>
	</ItemTableCard>
</template>

<script setup>
import Button from "primevue/button"
import Checkbox from "primevue/checkbox"
import Message from "primevue/message"
import { computed, ref } from "vue"
import LinkField from "../../../components/common/LinkField.vue"
import ChildGridTable from "../../../components/common/childGrid/ChildGridTable.vue"
import ItemSecondaryUomGrid from "./ItemSecondaryUomGrid.vue"
import ItemTableCard from "./ItemTableCard.vue"
import { uniqueProblemMessages } from "./itemTables.js"

const props = defineProps({ values: { type: Object, required: true }, stages: { type: Array, default: () => [] }, field: { type: Object, default: () => ({}) }, editable: Boolean, disabled: Boolean, problems: { type: Array, default: () => [] } })
const rows = computed(() => props.values.secondary_uoms || [])
const columnLabel = (name, fallback) => props.field.columns?.[name]?.label || fallback
const isStaged = computed(() => Boolean(props.values.dependent_attribute) && props.stages.length > 0)
const stageLabel = computed(() => props.values.dependent_attribute || "Stage")
const stageGrid = ref(null)
const columns = computed(() => [
	{ key: "uom", label: columnLabel("uom", "UOM"), fieldtype: "Link", reqd: 1 },
	{ key: "is_default", label: columnLabel("is_default", "Default"), fieldtype: "Check", width: 110 },
	{ key: "is_mandatory", label: columnLabel("is_mandatory", "Manage Stock"), fieldtype: "Check", width: 120 },
])
const hasMandatory = () => rows.value.some((other) => Number(other.is_mandatory))
const addRow = () => {
	if (!props.values.secondary_uoms) props.values.secondary_uoms = []
	props.values.secondary_uoms.push({ uom: "", is_default: rows.value.length || hasMandatory() ? 0 : 1, is_mandatory: 0 })
}
const setDefault = (row, checked) => {
	for (const other of rows.value) other.is_default = 0
	row.is_default = checked ? 1 : 0
	if (checked) row.is_mandatory = 0
}
const setMandatory = (row, checked) => {
	row.is_mandatory = checked ? 1 : 0
	if (checked) for (const other of rows.value) other.is_default = 0
	else if (!hasMandatory() && !rows.value.some((other) => Number(other.is_default))) row.is_default = 1
}
</script>

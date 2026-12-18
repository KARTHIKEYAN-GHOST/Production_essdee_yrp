<template>
	<div class="ie-search-select" :class="{ 'ie-search-select--compact': compact }">
		<label v-if="label" :for="selectId" class="common-field__label erp-field-label">{{ label }}</label>
		<Select
			:input-id="selectId"
			:model-value="modelValue"
			:options="normalizedOptions"
			option-label="label"
			option-value="value"
			:placeholder="placeholder"
			:filter="filter"
			:filter-placeholder="filterPlaceholder"
			:editable="editable"
			:show-clear="showClear"
			:disabled="disabled"
			fluid
			size="small"
			@update:model-value="onUpdate"
		/>
	</div>
</template>

<script setup>
import Select from "primevue/select"
import { computed, useId } from "vue"

const selectId = useId()

const props = defineProps({
	modelValue: { type: [String, Number], default: "" },
	options: { type: Array, default: () => [] },
	label: { type: String, default: "" },
	placeholder: { type: String, default: "Select..." },
	filterPlaceholder: { type: String, default: "Search..." },
	filter: { type: Boolean, default: true },
	editable: { type: Boolean, default: false },
	showClear: { type: Boolean, default: false },
	disabled: { type: Boolean, default: false },
	compact: { type: Boolean, default: false },
})

const emit = defineEmits(["update:modelValue", "change"])

const normalizedOptions = computed(() =>
	(props.options || []).map((opt) => {
		if (opt && typeof opt === "object") {
			return {
				label: String(opt.label ?? opt.value ?? ""),
				value: opt.value ?? "",
			}
		}
		return { label: String(opt), value: opt }
	})
)

function onUpdate(val) {
	const next = val === null || val === undefined ? "" : val
	emit("update:modelValue", next)
	emit("change", next)
}
</script>

<style scoped>
.ie-search-select {
	display: flex;
	flex-direction: column;
	gap: 4px;
	min-width: 0;
	width: 100%;
}

.ie-search-select--compact :deep(.p-select) {
	min-height: 31px;
	font-size: 12.5px;
}

.ie-search-select--compact :deep(.p-select-label) {
	padding: 4px 8px;
}
</style>

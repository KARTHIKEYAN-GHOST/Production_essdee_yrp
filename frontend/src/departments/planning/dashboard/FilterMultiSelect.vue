<template>
	<div class="common-field pd-filter">
		<span :id="labelId" class="erp-field-label">{{ label }}</span>
		<MultiSelect
			:model-value="modelValue"
			:options="shownOptions"
			option-label="value"
			option-value="value"
			:placeholder="placeholder"
			:filter="false"
			:show-toggle-all="false"
			:virtual-scroller-options="shownOptions.length > 80 ? { itemSize: 40 } : undefined"
			:aria-labelledby="labelId"
			scroll-height="320px"
			fluid
			@update:model-value="emit('update:modelValue', $event)"
			@hide="search = ''"
		>
			<template #value>
				<span v-if="!modelValue.length" class="pd-filter__placeholder">{{ placeholder }}</span>
				<span v-else class="pd-filter__chips">
					<span v-for="value in modelValue.slice(0, MAX_CHIPS)" :key="value" class="pd-filter__chip">
						{{ value }}<button type="button" :aria-label="`Remove ${value}`" @mousedown.stop.prevent @click.stop.prevent="remove(value)">×</button>
					</span>
					<span v-if="modelValue.length > MAX_CHIPS" class="pd-filter__chip pd-filter__chip--more">+{{ modelValue.length - MAX_CHIPS }} more</span>
				</span>
			</template>
			<template #header>
				<div class="pd-filter__header">
					<div class="pd-filter__search">
						<InputText v-model="search" size="small" :placeholder="searchPlaceholder" :aria-label="`Search ${label}`" fluid @keydown.enter.prevent="selectPasted" @keydown.space.stop />
					</div>
					<div v-if="shownOptions.length || modelValue.length" class="pd-filter__actions">
						<button
							type="button"
							class="pd-filter__action"
							data-select-all
							:disabled="!canSelectAll"
							@mousedown.stop.prevent
							@click.stop.prevent="selectAll"
						>{{ search.trim() ? `Select all (${shownOptions.length})` : "Select all" }}</button>
						<button
							type="button"
							class="pd-filter__action pd-filter__action--danger"
							data-remove-all
							:disabled="!modelValue.length"
							@mousedown.stop.prevent
							@click.stop.prevent="removeAll"
						>Remove all</button>
					</div>
				</div>
			</template>
			<template #option="{ option, index }">
				<span class="pd-filter__option" :class="{ 'is-first': index === 0 && search.trim() }"><strong>{{ option.value }}</strong><small v-if="option.hint">{{ option.hint }}</small></span>
			</template>
			<template #emptymessage>No matches</template>
		</MultiSelect>
		<small v-if="help" class="common-field__help">{{ help }}</small>
	</div>
</template>

<script setup>
import InputText from "primevue/inputtext"
import MultiSelect from "primevue/multiselect"
import { computed, ref, useId } from "vue"

import { enterValues, hasUnselectedOptions, searchOptions, selectAllValues } from "./filterSearch.js"

/** Searchable multi-select; Enter selects the highlighted first suggestion, or every match of a pasted list (comma, semicolon or new line). */
const props = defineProps({
	label: { type: String, required: true },
	modelValue: { type: Array, default: () => [] },
	options: { type: Array, default: () => [] },
	placeholder: { type: String, default: "" },
	help: { type: String, default: "" },
	searchPlaceholder: { type: String, default: "Search, or paste values separated by , or ; then Enter" },
})
const emit = defineEmits(["update:modelValue"])
const MAX_CHIPS = 8
const labelId = `pd-filter-${useId()}`
const search = ref("")

const shownOptions = computed(() => searchOptions(props.options, search.value, props.modelValue))
const canSelectAll = computed(() => hasUnselectedOptions(shownOptions.value, props.modelValue))

function remove(value) {
	emit("update:modelValue", props.modelValue.filter((item) => item !== value))
}

function selectAll() {
	if (!canSelectAll.value) return
	emit("update:modelValue", selectAllValues(shownOptions.value, props.modelValue))
}

function removeAll() {
	if (!props.modelValue.length) return
	emit("update:modelValue", [])
}

function selectPasted() {
	const values = enterValues(props.options, search.value, props.modelValue)
	if (!values) return
	emit("update:modelValue", values)
	search.value = ""
}
</script>

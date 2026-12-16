<template>
	<div class="date-time-range-filter" role="group" :aria-label="`${label} range`">
		<DateTimeField
			:model-value="from"
			label="From"
			:aria-label="`${label} from`"
			value-type="date"
			default-time="00:00"
			:show-seconds="false"
			typed-time
			show-clear
			@update:model-value="update(0, $event)"
		/>
		<DateTimeField
			:model-value="to"
			label="To"
			:aria-label="`${label} to`"
			value-type="date"
			default-time="23:59"
			:show-seconds="false"
			typed-time
			show-clear
			:invalid="reversed"
			:error="reversed ? 'To is earlier than From.' : ''"
			@update:model-value="update(1, $event)"
		/>
	</div>
</template>

<script setup>
import { computed } from "vue"

import DateTimeField from "./DateTimeField.vue"
import { isReversedRange } from "./listDateRangeFilters.js"

const props = defineProps({
	modelValue: { type: [Array, String], default: () => [] },
	label: { type: String, default: "Date" },
})
const emit = defineEmits(["update:modelValue"])

const from = computed(() => (Array.isArray(props.modelValue) && props.modelValue[0]) || null)
const to = computed(() => (Array.isArray(props.modelValue) && props.modelValue[1]) || null)
const reversed = computed(() => isReversedRange(from.value, to.value))

function update(index, value) {
	const range = [from.value, to.value]
	range[index] = value || null
	emit("update:modelValue", range)
}
</script>

<style scoped>
.date-time-range-filter {
	display: grid;
	gap: 8px;
	min-width: 0;
}
</style>

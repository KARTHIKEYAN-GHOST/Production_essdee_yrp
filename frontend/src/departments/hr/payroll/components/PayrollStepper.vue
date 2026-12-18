<template>
	<nav class="payroll-stepper" aria-label="Payroll steps">
		<button
			v-for="(step, index) in STEPS"
			:key="step.key"
			type="button"
			class="payroll-step"
			:class="{
				'payroll-step--active': step.key === activeStep,
				'payroll-step--done': isDone(index),
				'payroll-step--reachable': reachable.includes(step.key) && step.key !== activeStep,
			}"
			:disabled="!reachable.includes(step.key)"
			:aria-current="step.key === activeStep ? 'step' : undefined"
			@click="emit('go', step.key)"
		>
			<span class="payroll-step__dot">{{ isDone(index) ? "✓" : index + 1 }}</span>
			<span class="payroll-step__label">{{ step.label }}</span>
			<span v-if="index < STEPS.length - 1" class="payroll-step__bar" />
		</button>
		<button v-if="isSubmitted" type="button" class="payroll-step payroll-step--done payroll-step--reachable" :class="{ 'payroll-step--active': activeStep === 'done' }" @click="emit('go', 'done')">
			<span class="payroll-step__dot">✓</span><span class="payroll-step__label">{{ status }}</span>
		</button>
	</nav>
</template>

<script setup>
import { computed } from "vue"

import { STEPS, stepForStatus } from "../payrollRules.js"

const props = defineProps({
	activeStep: { type: String, required: true },
	status: { type: String, default: "" },
	reachable: { type: Array, default: () => [] },
})
const emit = defineEmits(["go"])
const statusIndex = computed(() => {
	const step = stepForStatus(props.status)
	return step === "done" ? STEPS.length : STEPS.findIndex((item) => item.key === step)
})
const isSubmitted = computed(() => stepForStatus(props.status) === "done")

function isDone(index) {
	return index < statusIndex.value
}
</script>

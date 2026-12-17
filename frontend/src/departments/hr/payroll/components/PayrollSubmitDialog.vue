<template>
	<Dialog class="erp-dialog--sm" :visible="visible" modal header="Submit payroll" :closable="!busy" :dismissable-mask="false" @update:visible="setVisible">
		<div v-if="issueCount" class="payroll-alert payroll-alert--warn" role="alert">
			<span><b>{{ issueCount }} employee(s) have issues.</b> Skip them and create salary slips for the other {{ employees }}, or cancel and fix them first. Skipped employees stay in this payroll without a slip.</span>
		</div>
		<p class="payroll-hint">{{ employees }} salary slips · net {{ formatMoney(net) }}</p>
		<label class="payroll-check-row">
			<Checkbox v-model="slipsAsDraft" binary input-id="payroll-slips-as-draft" :disabled="busy" />
			<span>Create salary slips as Draft</span>
		</label>
		<template #footer>
			<Button label="Cancel" severity="secondary" text :disabled="busy" @click="setVisible(false)" />
			<Button :label="busy ? 'Submitting…' : submitLabel" :loading="busy" @click="emit('confirm', { slipsAsDraft, skipIssues: issueCount > 0 })" />
		</template>
	</Dialog>
</template>

<script setup>
import Button from "primevue/button"
import Checkbox from "primevue/checkbox"
import Dialog from "primevue/dialog"
import { computed, ref, watch } from "vue"

import { formatMoney } from "../payrollRules.js"

const props = defineProps({
	visible: { type: Boolean, default: false },
	busy: { type: Boolean, default: false },
	/** Employees that get a salary slip. */
	employees: { type: Number, default: 0 },
	/** Employees with issues; they are skipped when this is above 0. */
	issueCount: { type: Number, default: 0 },
	net: { type: Number, default: 0 },
	initialDraft: { type: Boolean, default: false },
})
const emit = defineEmits(["update:visible", "confirm"])
const slipsAsDraft = ref(props.initialDraft)
const submitLabel = computed(() => (props.issueCount ? `Skip ${props.issueCount} and submit` : "Submit"))

watch(() => props.visible, (visible) => { if (visible) slipsAsDraft.value = props.initialDraft })

function setVisible(visible) {
	if (!props.busy) emit("update:visible", visible)
}
</script>

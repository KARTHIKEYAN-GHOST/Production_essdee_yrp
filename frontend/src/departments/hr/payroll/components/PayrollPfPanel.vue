<template>
	<section class="payroll-card payroll-pf-state" aria-live="polite">
		<div class="payroll-pf-state__copy">
			<strong>{{ state.title }}</strong>
			<span>{{ state.text }}</span>
		</div>
		<div class="payroll-pf-state__actions">
			<Button v-if="status === 'Draft'" label="Request PF approval" :loading="acting === 'request_pf_approval'" :disabled="Boolean(acting)" @click="emit('request')" />
			<template v-if="status === 'PF Pending' && isApprover">
				<Button label="Reject" severity="danger" outlined :disabled="Boolean(acting)" @click="emit('reject')" />
				<Button label="Approve PF" severity="success" :loading="acting === 'approve_pf'" :disabled="Boolean(acting)" @click="emit('approve')" />
			</template>
		</div>
	</section>
</template>

<script setup>
import Button from "primevue/button"
import { computed } from "vue"

import { formatDisplayDatetime } from "../../../../utils/dateFormat.js"

const props = defineProps({
	status: { type: String, default: "" },
	isApprover: { type: Boolean, default: false },
	approvedBy: { type: String, default: "" },
	approvedOn: { type: String, default: "" },
	acting: { type: String, default: "" },
})
const emit = defineEmits(["request", "approve", "reject"])

const state = computed(() => {
	if (props.status === "Draft") return { tone: "accent", title: "Ready for PF approval", text: "Send PF and ESI to the HR Manager. Wages are locked after this." }
	if (props.status === "PF Pending") {
		return props.isApprover
			? { tone: "warn", title: "Waiting for your approval", text: "Correct PF / ESI below if needed, then approve or reject." }
			: { tone: "warn", title: "Waiting for HR Manager", text: "An HR Manager can correct PF / ESI, then approve or reject." }
	}
	const by = props.approvedBy ? ` by ${props.approvedBy}` : ""
	const on = props.approvedOn ? ` on ${formatDisplayDatetime(props.approvedOn)}` : ""
	return { tone: "ok", title: "PF approved", text: `PF approved${by}${on}. PF and ESI are final.` }
})
</script>

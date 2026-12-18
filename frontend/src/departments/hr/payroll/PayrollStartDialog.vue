<template>
	<Dialog
		class="payroll-start-dialog erp-dialog--sm"
		:visible="visible"
		modal
		header="Start Payroll Process"
		:closable="!busy"
		:dismissable-mask="false"
		@update:visible="setVisible"
	>
		<form id="payroll-start-form" class="payroll-start-dialog__form" @submit.prevent="start">
			<p class="payroll-start-dialog__hint">The process starts from the report you generated. To change these, change the report filters and generate again.</p>
			<dl class="payroll-start-dialog__summary">
				<dt>Period</dt><dd>{{ formatDate(form.fromDate) }} → {{ formatDate(form.toDate) }}</dd>
				<dt>Company</dt><dd>{{ form.company || "—" }}</dd>
				<dt>Branch (Unit)</dt><dd>{{ form.branch || "All units" }}</dd>
				<dt>Employment Type</dt><dd>{{ form.employmentType || "All" }}</dd>
				<dt>Employment Status</dt><dd>{{ STATUS_LABELS[form.employeeStatus] || "All employees" }}</dd>
				<dt>Employees in report</dt><dd>{{ employeeCount }}</dd>
			</dl>
			<small v-if="form.employmentType" class="payroll-start-dialog__note">A Payroll Process covers every employment type of the unit (same as Desk). It uses company, branch, employment status and dates.</small>
			<Message v-if="validationError" severity="error" :closable="false">{{ validationError }}</Message>
			<Message v-if="existing" severity="warn" :closable="false">
				<span>Payroll Process {{ existing.name }} ({{ existing.branch || "all units" }}, {{ formatDate(existing.from_date) }} → {{ formatDate(existing.to_date) }}, {{ existing.status }}) already covers these dates.</span>
				<Button label="Open" icon="pi pi-external-link" size="small" text @click="openProcess(existing.name)" />
			</Message>
			<Message v-if="serverError" severity="error" :closable="false">
				<template v-for="(segment, index) in messageSegments(serverError)" :key="index"><a v-if="segment.href" :href="segment.href" target="_blank" rel="noopener">{{ segment.text }}</a><template v-else>{{ segment.text }}</template></template>
			</Message>
		</form>
		<template #footer>
			<Button label="Cancel" severity="secondary" text :disabled="busy" @click="setVisible(false)" />
			<Button type="submit" form="payroll-start-form" :label="busy ? busyLabel : 'Start'" icon="pi pi-play" :loading="busy" />
		</template>
	</Dialog>
</template>

<script setup>
import Button from "primevue/button"
import Dialog from "primevue/dialog"
import Message from "primevue/message"
import { useToast } from "primevue/usetoast"
import { reactive, ref, watch } from "vue"
import { useRouter } from "vue-router"

import { messageSegments } from "../../../api/messageLinks.js"
import { formatDate } from "../../../components/reports/reportUtils.js"
import { createPayrollProcess, findExistingProcess } from "./payrollApi.js"
import { validatePeriod } from "./weeklyReport.js"

const props = defineProps({
	visible: { type: Boolean, default: false },
	/** `{ fromDate, toDate, company, branch, employmentType, employeeStatus }` from the report filters. */
	initial: { type: Object, default: () => ({}) },
	employeeCount: { type: Number, default: 0 },
})
const emit = defineEmits(["update:visible"])
const router = useRouter()
const toast = useToast()
const STATUS_LABELS = { Active: "Active only", Inactive: "Inactive / Left only" }
const form = reactive({ fromDate: "", toDate: "", company: "", branch: "", employmentType: "", employeeStatus: "" })
const busy = ref(false)
const busyLabel = ref("")
const validationError = ref("")
const existing = ref(null)
const serverError = ref("")

function clearMessages() {
	validationError.value = ""
	existing.value = null
	serverError.value = ""
}

watch(() => props.visible, (visible) => {
	if (!visible) return
	Object.assign(form, { fromDate: "", toDate: "", company: "", branch: "", employmentType: "", employeeStatus: "" }, props.initial)
	clearMessages()
})

function setVisible(visible) {
	if (!busy.value) emit("update:visible", visible)
}

function openProcess(name) {
	emit("update:visible", false)
	router.push({ name: "hr-payroll-process-doc", params: { processId: name } })
}

async function hasBlockingProcess(period) {
	busyLabel.value = "Checking…"
	existing.value = await findExistingProcess(period)
	return Boolean(existing.value)
}

async function start() {
	clearMessages()
	const period = { company: form.company, branch: form.branch, fromDate: form.fromDate, toDate: form.toDate }
	validationError.value = validatePeriod(period)
	if (validationError.value || busy.value) return
	busy.value = true
	try {
		if (await hasBlockingProcess(period)) return
		busyLabel.value = "Fetching wages…"
		const name = await createPayrollProcess({ ...period, employeeStatus: form.employeeStatus })
		toast.add({ severity: "success", summary: `Created ${name}`, life: 4000 })
		busy.value = false
		openProcess(name)
	} catch (reason) {
		serverError.value = reason?.message || "Unable to start the Payroll Process."
	} finally {
		busy.value = false
	}
}
</script>

<style scoped>
.payroll-start-dialog__form { display: grid; gap: 12px; padding-block: 4px; }
.payroll-start-dialog__dates { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.payroll-start-dialog__hint { margin: 0; color: var(--erp-text-muted); font-size: var(--erp-font-size-caption); }
.payroll-start-dialog__summary { display: grid; grid-template-columns: max-content 1fr; gap: 8px 16px; margin: 0; padding: 12px; border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); background: var(--erp-surface-soft); }
.payroll-start-dialog__summary dt { color: var(--erp-text-secondary); font-size: var(--erp-font-size-caption); font-weight: 680; }
.payroll-start-dialog__summary dd { margin: 0; font-weight: 600; }
.payroll-start-dialog__note { color: var(--erp-text-muted); }
.payroll-start-dialog :deep(.p-message-text) { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; white-space: pre-line; }
</style>

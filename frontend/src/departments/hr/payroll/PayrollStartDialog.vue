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
				<template v-if="form.department"><dt>Department</dt><dd>{{ form.department }}</dd></template>
				<template v-if="form.shift"><dt>Shift</dt><dd>{{ form.shift }}</dd></template>
				<template v-if="form.employee"><dt>Employee</dt><dd>{{ form.employee }}</dd></template>
				<dt>Employment Status</dt><dd>{{ STATUS_LABELS[form.employeeStatus] || "All employees" }}</dd>
				<dt>Employees in report</dt><dd>{{ employeeCount }}</dd>
			</dl>
			<Message v-if="validationError" severity="error" :closable="false">{{ validationError }}</Message>
			<Message v-if="existing && existing.all_covered !== false" severity="warn" :closable="false">
				<span v-if="existing.covered_count">
					{{ existing.covered_count === 1 ? "1 employee is" : `All ${existing.covered_count} employees are` }} already in Payroll Process {{ processNames }} ({{ existingScope }}, {{ formatDate(existing.from_date) }} → {{ formatDate(existing.to_date) }}, {{ existing.status }}).
				</span>
				<span v-else>
					Payroll Process {{ existing.name }} ({{ existingScope }}, {{ formatDate(existing.from_date) }} → {{ formatDate(existing.to_date) }}, {{ existing.status }}) already covers these dates.
				</span>
				<Button label="Open" icon="pi pi-external-link" size="small" text @click="openProcess(existing.name)" />
			</Message>
			<Message v-else-if="existing" severity="info" :closable="false">
				<span>
					{{ existing.covered_count }} {{ existing.covered_count === 1 ? "employee is" : "employees are" }} already in {{ processNames }} (will be skipped).
					{{ existing.remaining_count }} remaining {{ existing.remaining_count === 1 ? "employee" : "employees" }} will be added.
				</span>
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
import { computed, reactive, ref, watch } from "vue"
import { useRouter } from "vue-router"

import { messageSegments } from "../../../api/messageLinks.js"
import { formatDate } from "../../../components/reports/reportUtils.js"
import { createPayrollProcess, findExistingProcess } from "./payrollApi.js"
import { validatePeriod } from "./weeklyReport.js"

const props = defineProps({
	visible: { type: Boolean, default: false },
	/** `{ fromDate, toDate, company, branch, employmentType, department, shift, employee, employeeStatus }` from the report filters. */
	initial: { type: Object, default: () => ({}) },
	employeeCount: { type: Number, default: 0 },
	employees: { type: Array, default: () => [] },
})
const emit = defineEmits(["update:visible"])
const router = useRouter()
const toast = useToast()
const STATUS_LABELS = { Active: "Active only", Inactive: "Inactive / Left only" }
const form = reactive({
	fromDate: "", toDate: "", company: "", branch: "", employmentType: "",
	department: "", shift: "", employee: "", employeeStatus: "",
})
const busy = ref(false)
const busyLabel = ref("")
const validationError = ref("")
const existing = ref(null)
const serverError = ref("")
let coverageCheckId = 0
let coverageDone = false
let coveragePromise = null

const processNames = computed(() => {
	if (!existing.value) return ""
	const processes = existing.value.processes
	if (Array.isArray(processes) && processes.length) return processes.map((process) => process.name).join(", ")
	return existing.value.name || ""
})

const existingScope = computed(() => {
	if (!existing.value) return ""
	return [existing.value.branch || "all units", existing.value.employment_type].filter(Boolean).join(", ")
})

function currentPeriod() {
	return { company: form.company, branch: form.branch, employmentType: form.employmentType, fromDate: form.fromDate, toDate: form.toDate }
}

function clearMessages() {
	coverageCheckId += 1
	coverageDone = false
	coveragePromise = null
	validationError.value = ""
	existing.value = null
	serverError.value = ""
}

async function checkCoverage() {
	const period = currentPeriod()
	if (!props.employees.length || validatePeriod(period)) return
	const checkId = ++coverageCheckId
	const request = findExistingProcess({ ...period, employees: props.employees })
	coveragePromise = request
	try {
		const result = await request
		if (checkId === coverageCheckId && props.visible) {
			existing.value = result
			coverageDone = true
		}
	} catch {
		// Non-blocking pre-check; Start will run the authoritative check.
	} finally {
		if (coveragePromise === request) coveragePromise = null
	}
}

watch(() => props.visible, (visible) => {
	coverageCheckId += 1
	if (!visible) return
	Object.assign(form, {
		fromDate: "", toDate: "", company: "", branch: "", employmentType: "",
		department: "", shift: "", employee: "", employeeStatus: "",
	}, props.initial)
	clearMessages()
	checkCoverage()
})

function setVisible(visible) {
	if (!busy.value) emit("update:visible", visible)
}

function openProcess(name) {
	emit("update:visible", false)
	router.push({ name: "hr-payroll-process-doc", params: { processId: name } })
}

async function hasBlockingProcess(period) {
	if (coveragePromise) {
		busyLabel.value = "Checking…"
		await coveragePromise
	}
	if (!coverageDone) {
		busyLabel.value = "Checking…"
		existing.value = await findExistingProcess({ ...period, employees: props.employees })
		coverageDone = true
	}
	return Boolean(existing.value && existing.value.all_covered !== false)
}

async function start() {
	validationError.value = ""
	serverError.value = ""
	const period = currentPeriod()
	validationError.value = validatePeriod(period)
	if (validationError.value || busy.value) return
	busy.value = true
	try {
		if (await hasBlockingProcess(period)) return
		busyLabel.value = "Fetching wages…"
		const name = await createPayrollProcess({
			...period,
			department: form.department,
			shift: form.shift,
			employee: form.employee,
			employeeStatus: form.employeeStatus,
		})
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

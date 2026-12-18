<template>
	<section class="payroll-done">
		<div class="payroll-done__icon"><i :class="cancelled ? 'pi pi-ban' : 'pi pi-check'" aria-hidden="true" /></div>
		<h2>{{ cancelled ? "Payroll cancelled" : "Payroll submitted" }}</h2>
		<p>{{ intro }}</p>
		<div v-if="!cancelled" class="payroll-done__progress" aria-live="polite">
			<span>{{ settled ? "Salary slips" : "Creating salary slips…" }} {{ withSlip }} / {{ total }}<template v-if="slipCount !== null"> · {{ slipCount }} in the Salary Slip list</template><template v-if="leftInDraft"> · {{ leftInDraft }} left in Draft</template><template v-if="failed"> · {{ failed }} not created</template><template v-if="skipped"> · {{ skipped }} skipped (issues)</template></span>
			<ProgressBar class="payroll-done__bar" :value="percent" :show-value="false" />
			<span v-if="timedOut" class="payroll-muted">Still running in the background. Reload later to see the rest.</span>
		</div>
		<div class="payroll-card payroll-panel">
			<dl>
				<dt>Net pay</dt><dd>{{ formatMoney(current.total_net) }}</dd>
				<dt>Bank</dt><dd>{{ formatMoney(current.bank_amount) }}</dd>
				<dt>Cash</dt><dd>{{ formatMoney(current.cash_amount) }}</dd>
				<dt>Pay later</dt><dd>{{ formatMoney(current.pay_later_amount) }}</dd>
			</dl>
		</div>
		<div class="payroll-done__actions">
			<Button as="a" :href="salarySlipsDeskUrl(current.name, deskUrl)" target="_blank" rel="noopener" label="View salary slips" icon="pi pi-external-link" severity="secondary" outlined />
			<Button label="Start another unit" icon="pi pi-play" @click="emit('start-another')" />
		</div>
	</section>
</template>

<script setup>
import Button from "primevue/button"
import ProgressBar from "primevue/progressbar"
import { computed, onBeforeUnmount, ref, shallowRef, watch } from "vue"

import { getPayrollProcess, getSalarySlipCount, salarySlipsDeskUrl } from "../payrollApi.js"
import { formatMoney, isSkippedAtSubmit, isSlipCreationSettled, isSlipFailed, isSlipLeftInDraft } from "../payrollRules.js"

const POLL_MS = 3000
const POLL_LIMIT_MS = 180_000

const props = defineProps({ doc: { type: Object, required: true }, deskUrl: { type: String, default: "" } })
const emit = defineEmits(["start-another"])
const current = shallowRef(props.doc)
const slipCount = ref(null)
const timedOut = ref(false)
let timer = null
let startedAt = 0
let alive = true

const cancelled = computed(() => current.value.status === "Cancelled" || current.value.docstatus === 2)
const rows = computed(() => current.value.employees || [])
const skipped = computed(() => rows.value.filter((row) => isSkippedAtSubmit(current.value, row)).length)
const total = computed(() => rows.value.length - skipped.value)
const leftInDraft = computed(() => rows.value.filter(isSlipLeftInDraft).length)
const withSlip = computed(() => rows.value.filter((row) => row.salary_slip).length - leftInDraft.value)
const failed = computed(() => rows.value.filter(isSlipFailed).length)
const settled = computed(() => isSlipCreationSettled(current.value))
const percent = computed(() => (total.value ? Math.round((withSlip.value + leftInDraft.value + failed.value) / total.value * 100) : 100))
const intro = computed(() => {
	if (cancelled.value) return "This payroll process is cancelled. Its salary slips were cancelled or deleted."
	const done = settled.value ? "created" : "being created"
	if (current.value.slips_as_draft) return `${total.value} salary slips ${done} as Draft. Submit them from the Salary Slip list.`
	if (!settled.value) return `${total.value} salary slips being created and submitted.`
	const draft = leftInDraft.value ? ` ${leftInDraft.value} could not be submitted and are left in Draft; open them to see why.` : ""
	return `${withSlip.value} salary slips created and submitted.${draft}`
})

async function poll() {
	try {
		const [next, count] = await Promise.all([getPayrollProcess(current.value.name), getSalarySlipCount(current.value.name)])
		if (!alive) return
		current.value = next || current.value
		slipCount.value = count
	} catch {
		// A failed poll waits for the next tick.
	}
	schedule()
}

function schedule() {
	clearTimeout(timer)
	if (!alive || cancelled.value || settled.value) return
	if (Date.now() - startedAt > POLL_LIMIT_MS) {
		timedOut.value = true
		return
	}
	timer = setTimeout(poll, POLL_MS)
}

watch(() => props.doc, (doc) => {
	current.value = doc
	startedAt = Date.now()
	timedOut.value = false
	if (cancelled.value) return
	getSalarySlipCount(doc.name).then((count) => { if (alive) slipCount.value = count }).catch(() => {})
	schedule()
}, { immediate: true })

onBeforeUnmount(() => {
	alive = false
	clearTimeout(timer)
})
</script>

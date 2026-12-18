<template>
	<div class="payroll-page__review">
		<div v-if="issueRows.length" class="payroll-alert payroll-alert--danger" role="alert">
			<i class="pi pi-exclamation-circle" aria-hidden="true" />
			<span><b>{{ issueRows.length }} employee(s) need attention.</b> Fix them, or skip them when you submit: they get no salary slip.</span>
		</div>
		<div v-else class="payroll-alert payroll-alert--ok">
			<i class="pi pi-check-circle" aria-hidden="true" />
			<span><b>All clear.</b> No problems found in {{ rows.length }} employees.</span>
		</div>
		<div class="payroll-review-split">
			<section class="payroll-card payroll-panel">
				<h3>Deductions</h3>
				<div class="payroll-deduction-grid">
					<div v-for="stat in stats" :key="stat.label" class="payroll-card payroll-stat" :class="stat.tone ? `payroll-stat--${stat.tone}` : ''">
						<span>{{ stat.label }}</span>
						<strong>{{ stat.value }}</strong>
					</div>
				</div>
			</section>
			<section class="payroll-card payroll-panel payroll-summary-card">
				<h3 class="payroll-summary-card__head">Summary<span class="payroll-employee-count" title="Employees"><i class="pi pi-users" aria-hidden="true" /><b class="payroll-num">{{ totals.employees }}</b></span></h3>
				<div v-if="totals.skipped" class="payroll-hint">{{ totals.skipped }} employee(s) with issues are skipped and not counted here.</div>
				<div class="payroll-summary-line"><span>Total salary</span><b class="payroll-num">{{ formatMoney(totals.salary) }}</b></div>
				<div class="payroll-summary-line payroll-summary-line--minus"><span>Total deductions</span><b class="payroll-num">{{ formatDeduction(totals.deductions) }}</b></div>
				<div v-if="toNumber(totals.additions)" class="payroll-summary-line"><span>Additions</span><b class="payroll-num">+ {{ formatMoney(totals.additions) }}</b></div>
				<div class="payroll-summary-line payroll-summary-line--net"><span>Net pay</span><b class="payroll-num">{{ formatMoney(totals.net) }}</b></div>
			</section>
		</div>
		<div class="payroll-review-grid">
			<section class="payroll-card payroll-panel">
				<div class="payroll-hint">Net pay to employees</div>
				<div class="payroll-big-net">{{ formatMoney(totals.net) }}</div>
				<div class="payroll-split" aria-hidden="true">
					<div v-for="mode in modes" :key="mode.label" :style="{ width: `${mode.percent}%`, background: mode.color }" />
				</div>
				<div class="payroll-mode-grid">
					<div v-for="mode in modes" :key="mode.label" class="payroll-card payroll-stat">
						<span><i :style="{ background: mode.color }" />{{ mode.label }}</span>
						<strong>{{ formatMoney(mode.value) }}</strong>
						<small>{{ mode.percent }}% of net</small>
					</div>
				</div>
			</section>
			<section class="payroll-card payroll-panel">
				<h3>{{ issueRows.length ? `Issues (${issueRows.length})` : "Checks" }}</h3>
				<ul class="payroll-issue-list">
					<template v-if="issueRows.length">
						<li v-for="row in issueRows" :key="row.name">
							<span><b>{{ row.employee_name || row.employee }}</b> <span class="payroll-muted">{{ row.employee }}</span>
								<span class="payroll-issue-pills"><button v-for="issue in row.issueList" :key="issue" type="button" class="payroll-issue-pill payroll-issue-pill--sm" :disabled="!canFix" :title="issueInfo(issue).why" @click="emit('fix', row.name, issue)"><i class="pi pi-exclamation-circle" aria-hidden="true" />{{ issue }}</button></span>
							</span>
							<Button v-if="canFix" :label="issueFields(row.issueList[0]).length ? 'Fix' : 'View'" size="small" severity="secondary" outlined @click="emit('fix', row.name, row.issueList[0])" />
						</li>
					</template>
					<template v-else>
						<li v-for="check in CHECKS" :key="check"><span>{{ check }}</span><span class="payroll-tag payroll-tag--ok">✓</span></li>
					</template>
				</ul>
				<template v-if="editedCount">
					<h3 class="payroll-review__changed">What changed</h3>
					<div class="payroll-hint">{{ editedCount }} employee(s) edited in this session. The full history is in the Desk version log.</div>
				</template>
			</section>
		</div>
	</div>
</template>

<script setup>
import Button from "primevue/button"
import { computed } from "vue"

import { formatDeduction, formatMoney, issueFields, issueInfo, reviewTotals, toNumber } from "../payrollRules.js"

const props = defineProps({
	doc: { type: Object, required: true },
	rows: { type: Array, required: true },
	canFix: { type: Boolean, default: false },
	editedCount: { type: Number, default: 0 },
})
const emit = defineEmits(["fix"])
const CHECKS = [
	"Bank accounts approved", "Bank details complete", "Advance within balance", "Pay later within balance",
	"Every net pay above ₹0", "Salary slip method set", "Staff salary set", "No existing salary slip in the period",
]

const issueRows = computed(() => props.rows.filter((row) => row.issueList.length))
const totals = computed(() => reviewTotals(props.rows))
const stats = computed(() => {
	const t = totals.value
	const deduction = (label, value) => ({ label, value: formatDeduction(value), tone: "deduction", amount: value })
	const optional = [
		deduction("Welfare fund", t.welfare), deduction("Leave", t.leave), deduction("Add to pay later", t.payLaterAdd),
	].filter((stat) => toNumber(stat.amount) !== 0)
	return [
		deduction("PF", t.pf), deduction("ESI", t.esi), deduction("Canteen", t.canteen), deduction("Hostel", t.hostel),
		deduction("Advance", t.advance), deduction("Via cash", t.viaCash), deduction("Other", t.other),
		...optional,
	]
})
const modes = computed(() => {
	const net = toNumber(totals.value.net)
	const percent = (value) => (net > 0 ? Number((toNumber(value) / net * 100).toFixed(1)) : 0)
	return [
		{ label: "Bank", value: totals.value.bank, color: "var(--erp-info)" },
		{ label: "Cash", value: totals.value.cash, color: "var(--erp-success)" },
		{ label: "Pay later", value: totals.value.payLater, color: "var(--erp-warning)" },
	].map((mode) => ({ ...mode, percent: percent(mode.value) }))
})
</script>

<style scoped>
.payroll-page__review { display: grid; gap: var(--erp-space-3); }
.payroll-review-split { display: grid; grid-template-columns: 7fr 3fr; gap: var(--erp-space-3); align-items: stretch; }
.payroll-review-split h3 { margin: 0 0 12px; font-size: 14px; }
.payroll-deduction-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
.payroll-deduction-grid .payroll-stat { box-shadow: none; }
.payroll-summary-card { display: flex; flex-direction: column; }
.payroll-summary-card__head { display: flex; justify-content: space-between; align-items: center; }
.payroll-employee-count { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; background: var(--erp-surface-muted, #f3f4f6); color: var(--erp-text-muted); font-size: 13px; font-weight: 500; }
.payroll-employee-count b { color: var(--erp-text); font-size: 14px; }
.payroll-summary-line { display: flex; justify-content: space-between; align-items: baseline; padding: 10px 0; border-bottom: 1px solid var(--erp-border-subtle); font-size: 14px; color: var(--erp-text-muted); }
.payroll-summary-line b { font-size: 17px; color: var(--erp-text); }
.payroll-summary-line--minus b { color: var(--erp-danger); }
.payroll-summary-line--net { border-bottom: 0; margin-top: auto; padding-top: 14px; border-top: 2px solid var(--erp-text); font-weight: 600; color: var(--erp-text); }
.payroll-summary-line--net b { font-size: 24px; }
@media (max-width: 900px) {
	.payroll-review-split { grid-template-columns: 1fr; }
	.payroll-summary-card { order: -1; }
	.payroll-deduction-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
.payroll-review__changed { margin-top: 16px !important; padding-top: 14px; border-top: 1px solid var(--erp-border-subtle); }
</style>

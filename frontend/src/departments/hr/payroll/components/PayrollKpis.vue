<template>
	<div class="payroll-kpis">
		<component
			:is="item.view ? 'button' : 'div'"
			v-for="item in items"
			:key="item.label"
			:type="item.view ? 'button' : undefined"
			class="payroll-card payroll-kpi"
			:class="item.tone ? `payroll-kpi--${item.tone}` : ''"
			:title="item.view ? `Show ${item.label.toLowerCase()}` : undefined"
			@click="item.view && emit('select', item.view)"
		>
			<span>{{ item.label }}</span>
			<strong>{{ item.value }}</strong>
		</component>
	</div>
</template>

<script setup>
import { computed } from "vue"

import { formatMoney as money } from "../payrollRules.js"

const props = defineProps({
	step: { type: String, required: true },
	totals: { type: Object, required: true },
})
const emit = defineEmits(["select"])

const items = computed(() => {
	const totals = props.totals
	const attention = { label: "Need attention", value: totals.issues, tone: totals.issues ? "bad" : "good", view: "issues" }
	const byStep = {
		wages: [
			{ label: "Employees", value: totals.employees },
			{ label: "Total salary", value: money(totals.salary), tone: "highlight" },
			{ label: "Canteen", value: money(totals.canteen), view: "canteen" },
			{ label: "Hostel", value: money(totals.hostel), view: "hostel" },
			{ label: "Net pay", value: money(totals.net) },
		],
		pf: [
			{ label: "Employees", value: totals.employees },
			{ label: "With PF", value: totals.withPf, view: "pf" },
			{ label: "Total PF", value: money(totals.pf), tone: "highlight" },
			{ label: "Total ESI", value: money(totals.esi), tone: "highlight" },
			{ label: "Salary", value: money(totals.salary) },
		],
		deductions: [
			{ label: "Advance", value: money(totals.advance), tone: "highlight", view: "advanceBalance" },
			{ label: "Via cash", value: money(totals.viaCash), view: "viaCash" },
			{ label: "Canteen + hostel", value: money(totals.canteen + totals.hostel) },
			{ label: "Total deductions", value: money(totals.deductions) },
			{ label: "Net pay", value: money(totals.net), tone: "highlight" },
		],
	}
	return [...(byStep[props.step] || []), attention]
})
</script>

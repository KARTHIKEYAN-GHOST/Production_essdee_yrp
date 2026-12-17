<template>
	<div v-if="count && (actions.length || hint)" class="payroll-bulk" role="toolbar" aria-label="Bulk actions">
		<span class="payroll-bulk__count">{{ count }} selected</span>
		<span class="payroll-bulk__separator" />
		<span v-if="hint" class="payroll-bulk__hint">{{ hint }}</span>
		<template v-for="action in actions" :key="action">
			<button v-if="!AMOUNT_ACTIONS.has(action)" type="button" class="payroll-bulk__ghost" :disabled="busy" :title="TITLES[action]" @click="emit('apply', action, 0)">{{ BUTTON_LABELS[action] }}</button>
			<div v-else class="payroll-bulk__action">
				<label :for="`payroll-bulk-${action}`"><span>{{ BUTTON_LABELS[action] }} ₹</span></label>
				<input :id="`payroll-bulk-${action}`" v-model="amounts[action]" type="number" min="0" step="any" inputmode="decimal" placeholder="amount" :disabled="busy" @keydown.enter.prevent="apply(action)">
				<Button label="Set" size="small" :disabled="busy" @click="apply(action)" />
			</div>
		</template>
		<span class="payroll-bulk__separator" />
		<button type="button" class="payroll-bulk__ghost" @click="emit('clear')">Clear <kbd>Esc</kbd></button>
	</div>
</template>

<script setup>
import Button from "primevue/button"
import { reactive } from "vue"
import { toPaise } from "../payrollRules.js"

defineProps({
	count: { type: Number, default: 0 },
	actions: { type: Array, default: () => [] },
	hint: { type: String, default: "" },
	busy: { type: Boolean, default: false },
})
const emit = defineEmits(["apply", "clear", "missing-amount"])
const AMOUNT_ACTIONS = new Set(["canteen", "hostel", "advance", "viaCash", "other"])
const BUTTON_LABELS = { canteen: "Canteen", hostel: "Hostel", advance: "Advance", viaCash: "Via cash", other: "Other", advanceFull: "Full balance", pfZero: "Set PF & ESI to 0", approveBank: "Approve bank accounts", advanceToBalance: "Set advance to balance" }
const TITLES = {
	advanceFull: "Deduct the full advance balance, capped at salary", pfZero: "Set PF and ESI to 0 for the selected rows",
	approveBank: "Mark the bank account Approved on each selected Employee", advanceToBalance: "Lower each selected advance to the advance balance",
}
const amounts = reactive({})

function apply(action) {
	const value = amounts[action]
	if (value === "" || value === undefined || value === null) {
		emit("missing-amount")
		return
	}
	emit("apply", action, Math.max(toPaise(value), 0))
}
</script>

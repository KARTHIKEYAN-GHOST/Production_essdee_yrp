<template>
	<Dialog class="erp-dialog--sm" :visible="visible" modal header="Reject PF" :closable="!busy" :dismissable-mask="false" @update:visible="setVisible">
		<div class="payroll-reject">
			<p class="payroll-hint">The reason goes back to the person who prepared the wages.</p>
			<label for="payroll-reject-reason">
				<span>Reason <b aria-hidden="true">*</b></span>
				<Textarea id="payroll-reject-reason" ref="reasonField" v-model="reason" rows="4" auto-resize fluid required :invalid="attempted && !reason.trim()" :disabled="busy" />
			</label>
			<small v-if="attempted && !reason.trim()" class="payroll-reject__error" role="alert">Enter a reason for rejecting.</small>
		</div>
		<template #footer>
			<Button label="Cancel" severity="secondary" text :disabled="busy" @click="setVisible(false)" />
			<Button label="Reject" icon="pi pi-times" severity="danger" :loading="busy" @click="submit" />
		</template>
	</Dialog>
</template>

<script setup>
import Button from "primevue/button"
import Dialog from "primevue/dialog"
import Textarea from "primevue/textarea"
import { nextTick, ref, watch } from "vue"

const props = defineProps({
	visible: { type: Boolean, default: false },
	busy: { type: Boolean, default: false },
})
const emit = defineEmits(["update:visible", "confirm"])
const reasonField = ref(null)
const reason = ref("")
const attempted = ref(false)

watch(() => props.visible, (visible) => {
	if (!visible) return
	reason.value = ""
	attempted.value = false
	nextTick(() => reasonField.value?.$el?.focus?.())
})

function setVisible(visible) {
	if (!props.busy) emit("update:visible", visible)
}

function submit() {
	attempted.value = true
	if (reason.value.trim()) emit("confirm", reason.value.trim())
	else reasonField.value?.$el?.focus?.()
}
</script>

<style scoped>
.payroll-reject { display: grid; gap: 7px; padding-block: 4px; }
.payroll-reject p { margin: 0 0 4px; }
.payroll-reject label { display: grid; gap: 6px; color: var(--erp-text); font-size: var(--erp-font-size-caption); font-weight: 680; }
.payroll-reject b, .payroll-reject__error { color: var(--erp-danger); }
.payroll-reject__error { font-size: var(--erp-font-size-min); }
</style>

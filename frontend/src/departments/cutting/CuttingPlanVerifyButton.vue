<template>
	<Button v-if="canVerify" label="Verify" icon="pi pi-verified" :disabled="disabled || busy" :loading="busy" @click="openConfirm" />
	<DocumentConfirmationDialog
		v-model:visible="confirmVisible"
		title="Verify Cutting Plan?"
		:message="`Mark ${name} as Verified?`"
		confirm-label="Verify"
		confirm-icon="pi pi-verified"
		cancel-label="Cancel"
		icon="pi pi-question-circle"
		severity="primary"
		:busy="busy"
		@confirm="verify"
	>
		<label class="verify-comments"><span class="erp-field-label">Comments</span><Textarea v-model="comments" rows="3" auto-resize fluid :disabled="busy" /></label>
	</DocumentConfirmationDialog>
	<DocumentErrorDialog :message="error" title="Cutting Plan verification failed" @dismiss="error = ''" />
</template>

<script setup>
import Button from "primevue/button"
import Textarea from "primevue/textarea"
import { ref } from "vue"

import { callMethod } from "../../api/frappe.js"
import DocumentConfirmationDialog from "../../components/documents/DocumentConfirmationDialog.vue"
import DocumentErrorDialog from "../../components/documents/DocumentErrorDialog.vue"

/** Verify action; the server decides `canVerify` and re-checks role, permission and status on confirm. */
const props = defineProps({
	name: { type: String, required: true },
	canVerify: { type: Boolean, default: false },
	disabled: { type: Boolean, default: false },
})
const emit = defineEmits(["verified"])
const confirmVisible = ref(false)
const busy = ref(false)
const error = ref("")
const comments = ref("")

function openConfirm() {
	comments.value = ""
	confirmVisible.value = true
}

async function verify() {
	busy.value = true
	try {
		await callMethod("essdee_yrp.essdee_yrp.doctype.sd_yrp_cutting_plan.sd_yrp_cutting_plan.verify_cutting_plan", { cutting_plan: props.name, comments: comments.value })
		confirmVisible.value = false
		emit("verified")
	} catch (reason) {
		confirmVisible.value = false
		error.value = reason?.message || "Unable to verify the Cutting Plan."
	} finally {
		busy.value = false
	}
}
</script>

<style scoped>
.verify-comments { display: flex; flex-direction: column; gap: 0.375rem; margin-top: 0.75rem; }
</style>

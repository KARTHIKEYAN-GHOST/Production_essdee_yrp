<template>
	<DocumentConfirmationDialog
		:visible="visible"
		:title="title"
		:message="message"
		:confirm-label="confirmLabel"
		:cancel-label="cancelLabel"
		:severity="resolvedSeverity"
		:icon="resolvedIcon"
		:confirm-icon="resolvedConfirmIcon"
		:busy="busy"
		@update:visible="onUpdateVisible"
		@confirm="emit('confirm')"
	/>
</template>

<script setup>
import { computed } from "vue"

import DocumentConfirmationDialog from "../../components/documents/DocumentConfirmationDialog.vue"

const props = defineProps({
	visible: { type: Boolean, default: false },
	title: { type: String, default: "Confirm" },
	message: { type: String, default: "" },
	confirmLabel: { type: String, default: "Confirm" },
	cancelLabel: { type: String, default: "Cancel" },
	severity: { type: String, default: "" },
	tone: { type: String, default: "" },
	busy: { type: Boolean, default: false },
})

const emit = defineEmits(["update:visible", "confirm", "cancel"])

const normalizedTone = computed(() => String(props.severity || props.tone || "primary").toLowerCase())

const resolvedSeverity = computed(() => {
	if (normalizedTone.value === "danger") return "danger"
	if (normalizedTone.value === "warn" || normalizedTone.value === "warning") return "warn"
	if (normalizedTone.value === "success") return "success"
	if (normalizedTone.value === "secondary") return "secondary"
	return "primary"
})

const resolvedIcon = computed(() => {
	if (normalizedTone.value === "danger" || normalizedTone.value === "warn" || normalizedTone.value === "warning") {
		return "pi pi-exclamation-triangle"
	}
	return "pi pi-question-circle"
})

const resolvedConfirmIcon = computed(() => (normalizedTone.value === "danger" ? "pi pi-exclamation-triangle" : "pi pi-check"))

function onUpdateVisible(next) {
	if (props.busy && !next) return
	emit("update:visible", next)
	if (!next) emit("cancel")
}
</script>

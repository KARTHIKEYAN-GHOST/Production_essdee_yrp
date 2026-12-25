<template>
	<Dialog
		:visible="visible"
		modal
		header="New Work Entry"
		class="erp-dialog--sm we-choice-dialog"
		@update:visible="onClose"
	>
		<div class="we-choice-list">
			<button
				v-if="hasManual"
				type="button"
				class="we-choice-card"
				@click="pick('Manual')"
			>
				<span class="we-choice-card__icon" aria-hidden="true">
					<i class="pi pi-list" />
				</span>
				<span class="we-choice-card__copy">
					<strong>Ironing / Packing / Box Folding</strong>
					<span>Manual row entry by lot and item</span>
				</span>
				<i class="pi pi-chevron-right we-choice-card__arrow" aria-hidden="true" />
			</button>

			<button
				v-if="hasCutting"
				type="button"
				class="we-choice-card"
				@click="pick('Cutting')"
			>
				<span class="we-choice-card__icon" aria-hidden="true">
					<i class="pi pi-bolt" />
				</span>
				<span class="we-choice-card__copy">
					<strong>Cutting · fetch from YRP</strong>
					<span>Daily manual cutting lay sheets</span>
				</span>
				<i class="pi pi-chevron-right we-choice-card__arrow" aria-hidden="true" />
			</button>
		</div>

		<template #footer>
			<div class="we-dialog-footer">
				<Button label="Cancel" severity="secondary" text @click="onClose" />
			</div>
		</template>
	</Dialog>
</template>

<script setup>
import Button from "primevue/button"
import Dialog from "primevue/dialog"
import { computed } from "vue"

const props = defineProps({
	visible: { type: Boolean, default: false },
	entryTypes: { type: Array, default: () => ["Manual", "Cutting"] },
})

const emit = defineEmits(["update:visible", "select"])

const hasManual = computed(() => !props.entryTypes?.length || props.entryTypes.includes("Manual"))
const hasCutting = computed(() => !props.entryTypes?.length || props.entryTypes.includes("Cutting"))

function onClose(next = false) {
	if (next === true) return
	emit("update:visible", false)
}

function pick(type) {
	emit("update:visible", false)
	emit("select", type)
}
</script>

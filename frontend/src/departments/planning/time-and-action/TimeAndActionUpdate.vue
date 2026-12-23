<template>
	<DepartmentPage title="Time and Action Update" :back-to="documentBack || backTo" :back-label="documentBack ? documentLabel : backLabel" :inline-navigation="!documentBack" flat full-width>
		<TimeAndActionUpdatePanel :lot="route.query.lot || ''" :item="route.query.item || ''" :action="route.query.action || ''" :ta="route.query.ta || ''" @navigate="router.replace({ query: { ...$event, back: documentBack || undefined } })" />
	</DepartmentPage>
</template>

<script setup>
import { computed } from "vue"
import { useRoute, useRouter } from "vue-router"

import DepartmentPage from "../../../components/DepartmentPage.vue"
import { getDocumentBack } from "./timeAndAction.js"
import TimeAndActionUpdatePanel from "./TimeAndActionUpdatePanel.vue"

/** Update page: the T&A update panel with its Lot, Item and selected T&A (`?ta=`) kept in the URL; Back only when opened from a document (`?back=`). */
defineProps({
	backTo: { type: String, default: "/planning" },
	backLabel: { type: String, default: "Planning" },
})
const route = useRoute()
const router = useRouter()
const documentBack = computed(() => getDocumentBack(route.query.back))
const documentLabel = computed(() => (documentBack.value.includes("/production-orders/") ? "Production Order" : "Lot"))
</script>

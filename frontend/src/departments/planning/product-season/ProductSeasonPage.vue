<template>
	<DepartmentPage title="Product Season" :back-to="PRODUCT_SEASONS_PATH" back-label="Product Seasons" :show-title="false" flat full-width inline-navigation
		:activity-doctype="seasonId ? PRODUCT_SEASON_DOCTYPE : ''" :activity-name="seasonId" :activity-record="record">
		<FormView :doctype="PRODUCT_SEASON_DOCTYPE" :name="seasonId" title="Product Season" :readonly="readonly" uniform-grid show-cancel
			@loaded="record = $event.doc" @saved="saved" @cancel="router.push(PRODUCT_SEASONS_PATH)">
			<template #header-actions>
				<Button v-if="renameAction" label="Rename" icon="pi pi-pencil" severity="secondary" outlined @click="renameVisible = true" />
				<DocumentDeleteButton v-if="seasonId" :doctype="PRODUCT_SEASON_DOCTYPE" :name="seasonId" :redirect-to="PRODUCT_SEASONS_PATH" />
				<DocumentActionStrip :doctype="PRODUCT_SEASON_DOCTYPE" :docname="seasonId" />
			</template>
		</FormView>
		<DocumentRenameDialog v-if="renameAction" v-model:visible="renameVisible" :doctype="PRODUCT_SEASON_DOCTYPE" :docname="seasonId" />
	</DepartmentPage>
</template>

<script setup>
import Button from "primevue/button"
import { computed, ref } from "vue"
import { useRouter } from "vue-router"

import DepartmentPage from "../../../components/DepartmentPage.vue"
import FormView from "../../../components/common/FormView.vue"
import DocumentActionStrip from "../../../components/documents/DocumentActionStrip.vue"
import DocumentDeleteButton from "../../../components/documents/DocumentDeleteButton.vue"
import DocumentRenameDialog from "../../../components/documents/DocumentRenameDialog.vue"
import { useRenameAction } from "../../../composables/useRenameAction.js"
import { canCreateDoctype } from "../../../utils/linkTarget.js"
import { PLANNING_ROUTES } from "../planningRoutes.js"
import { PRODUCT_SEASON_DOCTYPE, PRODUCT_SEASONS_PATH } from "./productSeasonViews.js"

/** New or existing Product Season; saved seasons are renamed via Frappe rename_doc so linked Lots and Products stay in sync. */
const props = defineProps({ seasonId: { type: String, default: "" } })
const router = useRouter()
const record = ref({})
const readonly = computed(() => Boolean(props.seasonId) || !canCreateDoctype(PRODUCT_SEASON_DOCTYPE))
const { action: renameAction, visible: renameVisible } = useRenameAction(() => [PRODUCT_SEASON_DOCTYPE, props.seasonId])

function saved(doc) {
	record.value = doc || {}
	if (doc?.name && doc.name !== props.seasonId) router.replace({ name: PLANNING_ROUTES.productSeason, params: { seasonId: doc.name } })
}
</script>

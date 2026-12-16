<template>
	<DepartmentPage title="Product Seasons" back-to="/planning" back-label="Planning" :show-title="false" flat full-width inline-navigation>
		<ListView :doctype="PRODUCT_SEASON_DOCTYPE" title="Product Seasons" eyebrow="Planning" name-column-label="Product Season" search-placeholder="Search Product Seasons…"
			:default-columns="PRODUCT_SEASON_LIST_COLUMNS" :allow-bulk-actions="false" full-width viewport-bounded clickable @row-click="openRecord">
			<template #toolbar-actions>
				<Button v-if="canCreateDoctype(PRODUCT_SEASON_DOCTYPE)" label="New" icon="pi pi-plus" @click="router.push({ name: PLANNING_ROUTES.productSeasonNew })" />
			</template>
		</ListView>
	</DepartmentPage>
</template>

<script setup>
import Button from "primevue/button"
import { useRouter } from "vue-router"

import DepartmentPage from "../../../components/DepartmentPage.vue"
import ListView from "../../../components/common/ListView.vue"
import { openListDocument } from "../../../router/listDocumentNavigation.js"
import { canCreateDoctype } from "../../../utils/linkTarget.js"
import { PLANNING_ROUTES } from "../planningRoutes.js"
import { PRODUCT_SEASON_DOCTYPE, PRODUCT_SEASON_LIST_COLUMNS } from "./productSeasonViews.js"

/** Product Seasons master list for Planning; SD YRP Product Season read permission gates access. */
const router = useRouter()

function openRecord(row, snapshot) {
	return openListDocument(router, row, snapshot, { routeName: PLANNING_ROUTES.productSeason, paramName: "seasonId" })
}
</script>

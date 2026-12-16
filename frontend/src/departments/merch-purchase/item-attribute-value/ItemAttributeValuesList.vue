<template>
	<DepartmentPage title="Item Attribute Values" back-to="/merch-purchase" back-label="Merch & Purchase" :show-title="false" flat full-width inline-navigation>
		<ListView :doctype="ITEM_ATTRIBUTE_VALUE_DOCTYPE" title="Item Attribute Values" eyebrow="Merch & Purchase" name-column-label="Item Attribute Value" search-placeholder="Search Attribute Values…"
			:default-columns="ITEM_ATTRIBUTE_VALUE_LIST_COLUMNS" :quick-filter-fields="ITEM_ATTRIBUTE_VALUE_FILTER_FIELDS" :allow-bulk-actions="false" full-width viewport-bounded clickable @row-click="openRecord">
			<template #toolbar-actions>
				<Button v-if="canCreateDoctype(ITEM_ATTRIBUTE_VALUE_DOCTYPE)" label="New" icon="pi pi-plus" @click="router.push({ name: MERCH_PURCHASE_ROUTES.itemAttributeValueNew })" />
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
import { MERCH_PURCHASE_ROUTES } from "../merchPurchaseRoutes.js"
import { ITEM_ATTRIBUTE_VALUE_DOCTYPE, ITEM_ATTRIBUTE_VALUE_FILTER_FIELDS, ITEM_ATTRIBUTE_VALUE_LIST_COLUMNS } from "./itemAttributeValueViews.js"

/** Item Attribute Values with an Attribute filter; New takes the filtered Attribute. */
const router = useRouter()

function openRecord(row, snapshot) {
	return openListDocument(router, row, snapshot, { routeName: MERCH_PURCHASE_ROUTES.itemAttributeValue, paramName: "valueId" })
}
</script>

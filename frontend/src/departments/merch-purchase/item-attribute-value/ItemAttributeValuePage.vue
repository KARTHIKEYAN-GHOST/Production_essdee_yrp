<template>
	<DepartmentPage title="Item Attribute Value" :back-to="ITEM_ATTRIBUTE_VALUES_PATH" back-label="Item Attribute Values" :show-title="false" flat full-width inline-navigation
		:activity-doctype="valueId ? ITEM_ATTRIBUTE_VALUE_DOCTYPE : ''" :activity-name="valueId" :activity-record="record">
		<FormView :doctype="ITEM_ATTRIBUTE_VALUE_DOCTYPE" :name="valueId" title="Item Attribute Value" :initial-values="initialValues" :readonly="readonly" uniform-grid show-cancel
			@loaded="record = $event.doc" @saved="saved" @cancel="router.push(ITEM_ATTRIBUTE_VALUES_PATH)">
			<template #header-actions>
				<DocumentDeleteButton v-if="valueId" :doctype="ITEM_ATTRIBUTE_VALUE_DOCTYPE" :name="valueId" :redirect-to="ITEM_ATTRIBUTE_VALUES_PATH" />
				<DocumentActionStrip :doctype="ITEM_ATTRIBUTE_VALUE_DOCTYPE" :docname="valueId" />
			</template>
		</FormView>
	</DepartmentPage>
</template>

<script setup>
import { computed, ref } from "vue"
import { useRouter } from "vue-router"

import DepartmentPage from "../../../components/DepartmentPage.vue"
import FormView from "../../../components/common/FormView.vue"
import DocumentDeleteButton from "../../../components/documents/DocumentDeleteButton.vue"
import DocumentActionStrip from "../../../components/documents/DocumentActionStrip.vue"
import { useDocumentPermissions } from "../../../composables/useDocumentPermissions.js"
import { canCreateDoctype } from "../../../utils/linkTarget.js"
import { takeNewDocumentDefaults } from "../../../utils/newDocumentDefaults.js"
import { MERCH_PURCHASE_ROUTES } from "../merchPurchaseRoutes.js"
import { ITEM_ATTRIBUTE_VALUE_DOCTYPE, ITEM_ATTRIBUTE_VALUES_PATH } from "./itemAttributeValueViews.js"

/** New or existing Item Attribute Value as the Desk form; a new one takes the list's Attribute filter. */
const props = defineProps({ valueId: { type: String, default: "" } })
const router = useRouter()
const record = ref({})
const initialValues = props.valueId ? {} : takeNewDocumentDefaults(ITEM_ATTRIBUTE_VALUE_DOCTYPE)
const permissions = useDocumentPermissions(() => [ITEM_ATTRIBUTE_VALUE_DOCTYPE, props.valueId, 0])
const readonly = computed(() => props.valueId ? !permissions.value?.write : !canCreateDoctype(ITEM_ATTRIBUTE_VALUE_DOCTYPE))

function saved(doc) {
	record.value = doc || {}
	if (doc?.name && doc.name !== props.valueId) router.replace({ name: MERCH_PURCHASE_ROUTES.itemAttributeValue, params: { valueId: doc.name } })
}
</script>

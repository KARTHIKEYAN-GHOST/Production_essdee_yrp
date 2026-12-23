<template>
	<DepartmentPage title="Material Requests" :back-to="materialRequestRoutes.departmentPath" :back-label="materialRequestRoutes.department" :show-title="false" flat full-width inline-navigation>
		<WorkspaceLoadError v-if="error" :message="error" :loading="loading" @retry="load" />
		<Message v-else-if="!loading && !capabilities.can_read" severity="warn" :closable="false">You do not have permission to view Material Requests.</Message>
		<ListView
			v-else
			:doctype="MATERIAL_REQUEST_DOCTYPE"
			title="Material Requests"
			:eyebrow="materialRequestRoutes.department"
			name-column-label="Material Request"
			search-placeholder="Search Material Requests…"
			:default-columns="MATERIAL_REQUEST_COLUMNS"
			:allow-bulk-actions="false"
			clickable
			viewport-bounded
			@row-click="openRecord"
		>
			<template #toolbar-actions>
				<Button v-if="capabilities.can_create" label="New" icon="pi pi-plus" @click="router.push({ name: materialRequestRoutes.new })" />
			</template>
		</ListView>
	</DepartmentPage>
</template>

<script setup>
import Button from "primevue/button"
import Message from "primevue/message"
import { onMounted, ref } from "vue"
import { useRouter } from "vue-router"

import { getMaterialRequestListCapabilities } from "../../../api/materialRequest.js"
import DepartmentPage from "../../../components/DepartmentPage.vue"
import ListView from "../../../components/common/ListView.vue"
import WorkspaceLoadError from "../../../components/common/WorkspaceLoadError.vue"
import { openListDocument } from "../../../router/listDocumentNavigation.js"
import {
	FABRIC_STORE_MATERIAL_REQUEST_ROUTES,
	MATERIAL_REQUEST_COLUMNS,
	MATERIAL_REQUEST_DOCTYPE,
} from "./materialRequestViews.js"

const props = defineProps({
	materialRequestRoutes: {
		type: Object,
		default: () => FABRIC_STORE_MATERIAL_REQUEST_ROUTES,
	},
})
const materialRequestRoutes = props.materialRequestRoutes
const router = useRouter()
const capabilities = ref({})
const error = ref("")
const loading = ref(true)

async function load() {
	loading.value = true
	error.value = ""
	try {
		capabilities.value = await getMaterialRequestListCapabilities()
	} catch (reason) {
		error.value = reason?.message || "Unable to load Material Requests."
	} finally {
		loading.value = false
	}
}

function openRecord(row, snapshot) {
	return openListDocument(router, row, snapshot, {
		routeName: materialRequestRoutes.view,
		paramName: "requestId",
	})
}

onMounted(load)
</script>

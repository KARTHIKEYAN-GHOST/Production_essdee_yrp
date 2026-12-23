<template>
	<DepartmentPage title="PO Material Requests" :back-to="poMaterialRequestRoutes.departmentPath" :back-label="poMaterialRequestRoutes.department" :show-title="false" flat full-width inline-navigation>
		<WorkspaceLoadError v-if="error" :message="error" :loading="loading" @retry="load" />
		<Message v-else-if="!loading && !capabilities.can_read" severity="warn" :closable="false">You do not have permission to view PO Material Requests.</Message>
		<ListView v-else doctype="SD YRP PO Material Request" title="PO Material Requests" :eyebrow="poMaterialRequestRoutes.department" name-column-label="PO Material Request" search-placeholder="Search PO Material Requests…" :default-columns="PO_MATERIAL_REQUEST_COLUMNS" :extra-columns="PURCHASE_ORDER_COLUMNS" :allow-bulk-actions="false" clickable viewport-bounded @row-click="openRecord" @loaded="loadPurchaseOrders">
			<template #toolbar-actions><Button v-if="capabilities.can_create" label="New" icon="pi pi-plus" @click="router.push({ name: poMaterialRequestRoutes.new })" /></template>
			<template #cell-purchase_orders="{ row }">
				<span v-if="!hasPurchaseOrders(row.name)" class="pmr-list-po-empty">—</span>
				<span v-else class="pmr-list-po-cell">
					<span v-if="!rowPoDisplay(row.name).created" class="pmr-list-po-empty">Not created</span>
					<span v-for="po in rowPoDisplay(row.name).items" :key="po.name" class="pmr-list-po-item">
						<RouterLink v-if="poLink(po.name)" class="pmr-list-po-link" :to="poLink(po.name)" @click.stop>{{ po.name }}</RouterLink>
						<span v-else>{{ po.name }}</span>
						<DocumentStatusBadge :docstatus="po.docstatus" :label="po.status" />
					</span>
				</span>
			</template>
		</ListView>
	</DepartmentPage>
</template>

<script setup>
import Button from "primevue/button"
import Message from "primevue/message"
import { onMounted, ref } from "vue"
import { RouterLink, useRouter } from "vue-router"
import { getPoMaterialRequestListCapabilities, getPoMaterialRequestPurchaseOrders } from "../../../api/poMaterialRequest.js"
import DepartmentPage from "../../../components/DepartmentPage.vue"
import ListView from "../../../components/common/ListView.vue"
import DocumentStatusBadge from "../../../components/documents/DocumentStatusBadge.vue"
import WorkspaceLoadError from "../../../components/common/WorkspaceLoadError.vue"
import { openListDocument } from "../../../router/listDocumentNavigation.js"
import { MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES, PO_MATERIAL_REQUEST_COLUMNS, purchaseOrderDisplay, purchaseOrderLink } from "./poMaterialRequestViews.js"

const PURCHASE_ORDER_COLUMNS = [{ fieldname: "purchase_orders", label: "Purchase Order" }]
const props = defineProps({ poMaterialRequestRoutes: { type: Object, default: () => MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES } })
const poMaterialRequestRoutes = props.poMaterialRequestRoutes
const router = useRouter()
const capabilities = ref({})
const purchaseOrdersByRequest = ref({})
const error = ref("")
const loading = ref(true)
let poLoadSequence = 0

async function load() {
	loading.value = true
	error.value = ""
	try { capabilities.value = await getPoMaterialRequestListCapabilities() }
	catch (reason) { error.value = reason.message }
	finally { loading.value = false }
}
async function loadPurchaseOrders({ rows = [] } = {}) {
	const sequence = ++poLoadSequence
	const names = rows.map((row) => row.name).filter(Boolean)
	if (!names.length) { purchaseOrdersByRequest.value = {}; return }
	try {
		const loaded = await getPoMaterialRequestPurchaseOrders(names)
		if (sequence === poLoadSequence) purchaseOrdersByRequest.value = loaded || {}
	} catch {
		if (sequence === poLoadSequence) purchaseOrdersByRequest.value = {}
	}
}
const hasPurchaseOrders = (name) => Object.hasOwn(purchaseOrdersByRequest.value, name)
const rowPoDisplay = (name) => purchaseOrderDisplay(purchaseOrdersByRequest.value[name] || [])
const poLink = (name) => purchaseOrderLink(name, poMaterialRequestRoutes)
function openRecord(row, snapshot) {
	return openListDocument(router, row, snapshot, { routeName: poMaterialRequestRoutes.view, paramName: "requestId" })
}
onMounted(load)
</script>

<style scoped>
.pmr-list-po-cell { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.pmr-list-po-item { display: inline-flex; align-items: center; gap: 5px; }
.pmr-list-po-link { color: var(--erp-accent-ink); font-weight: 600; text-decoration: none; }
.pmr-list-po-link:hover { text-decoration: underline; }
.pmr-list-po-empty { color: var(--erp-text-muted); }
</style>

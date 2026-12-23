<template>
	<DepartmentPage title="PO Material Request" :back-to="poMaterialRequestRoutes.listPath" :back-label="poMaterialRequestRoutes.department" :show-title="false" flat full-width inline-navigation>
		<WorkspaceLoadError v-if="loadError" :message="loadError" :loading="loading" @retry="load" />
		<div v-else-if="loading" class="pmr-loading erp-empty-state">Loading PO Material Request…</div>
		<div v-else class="pmr-page">
			<header class="pmr-header">
				<div class="pmr-identity"><InlinePageNavigation title-target="pmr-title" /><h1 id="pmr-title" class="erp-doc-title">{{ title }}</h1><DocumentNameCopy v-if="record.name" class="erp-doc-id" :name="record.name" /><DocumentStatusBadge v-if="record.name" :docstatus="record.docstatus" /><span v-if="dirty" class="pmr-unsaved">Not Saved</span></div>
				<div class="pmr-header-actions"><Button v-if="editable" label="Fetch Yarns" icon="pi pi-refresh" severity="secondary" outlined :disabled="busy || !values.lots.length" @click="fetch" /><DocumentActionStrip :actions="actions" :doctype="DOCTYPE" :docname="record.name || ''" /></div>
			</header>
			<Message v-if="pageError" severity="error" :closable="false">{{ pageError }}</Message>
			<section class="pmr-card">
				<div class="pmr-fields">
					<DateField v-model="values.posting_date" label="Date *" :disabled="!editable || busy" />
					<LinkField v-model="values.supplier" doctype="Supplier" label="Supplier" placeholder="Search Supplier…" :allow-create="false" :disabled="!editable || busy" />
					<div class="pmr-lot-picker"><span class="erp-field-label">Lots<span v-if="editable" class="erp-required-mark">*</span></span><div class="pmr-chips"><span v-for="row in lots" :key="row.lot" class="pmr-chip"><strong>{{ row.lot }}</strong><small>{{ row.item }}</small><Button v-if="editable" text rounded severity="secondary" icon="pi pi-times" :disabled="busy" :aria-label="`Remove ${row.lot}`" @click="removeLot(row.lot)" /></span><LinkField v-if="editable" ref="lotPicker" model-value="" :reset-version="lotPickerVersion" doctype="SD YRP Lot" label="" placeholder="Search Lot…" :allow-create="false" :disabled="busy" @select="pickLot" /></div></div>
					<div v-if="record.name" class="pmr-purchase-orders">
						<span class="erp-field-label">Purchase Order</span>
						<div class="pmr-po-list">
							<span v-if="!poDisplay.created" class="pmr-po-empty">Not created</span>
							<span v-for="po in poDisplay.items" :key="po.name" class="pmr-po-item">
								<RouterLink v-if="poLink(po.name)" class="pmr-po-link" :to="poLink(po.name)">{{ po.name }}</RouterLink>
								<strong v-else>{{ po.name }}</strong>
								<DocumentStatusBadge :docstatus="po.docstatus" :label="po.status" />
							</span>
						</div>
					</div>
				</div>
			</section>
			<PoMaterialRequestProgram :lots="lots" :previews="previews" :cloth-programs="values.cloth_programs" :yarns="yarns" :editable="editable && !busy" :dirty="dirty" :fetched="fetched" :updating="previewing" :preview-error="previewError" @addition="changeAddition" @selection="changeSelection" @cloth-selection="changeClothSelection" />
		</div>
		<PoMaterialRequestSubmitDialog v-model:visible="submitVisible" :busy="busy" :lots="lots" :index="submitIndex" :values="values" :yarns="yarns" @confirm="confirmSubmitStep" />
		<PoMaterialRequestPurchaseOrderDialog v-model:visible="poVisible" :busy="busy" :yarns="yarns" @create="createPurchaseOrder" />
		<DocumentConfirmationDialog :visible="Boolean(confirmation)" :title="confirmation?.title || 'Confirm action'" :message="confirmation?.message || ''" :confirm-label="confirmation?.label || 'Continue'" :busy="busy" :severity="confirmation?.severity || 'danger'" @update:visible="!$event && (confirmation = null)" @confirm="confirmAction" />
		<DocumentErrorDialog :message="operationError" :retry-label="isStale ? 'Reload' : ''" @dismiss="operationError = ''" @retry="reload" />
		<DocumentConfirmationDialog :visible="leaveVisible" title="Discard unsaved changes?" message="Your unsaved changes will be lost." confirm-label="Discard Changes" cancel-label="Keep Editing" severity="danger" @update:visible="leaveVisibility" @confirm="discardAndLeave" />
	</DepartmentPage>
</template>

<script setup>
import Button from "primevue/button"
import Message from "primevue/message"
import { useToast } from "primevue/usetoast"
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue"
import { onBeforeRouteLeave, RouterLink, useRoute, useRouter } from "vue-router"
import { amendPoMaterialRequest, cancelPoMaterialRequest, deletePoMaterialRequest, fetchPoMaterialRequestYarns, getPoMaterialRequestDefaults, getPoMaterialRequestWorkspace, previewPoMaterialRequest, savePoMaterialRequest, submitPoMaterialRequest } from "../../../api/poMaterialRequest.js"
import DateField from "../../../components/common/DateField.vue"
import InlinePageNavigation from "../../../components/navigation/InlinePageNavigation.vue"
import LinkField from "../../../components/common/LinkField.vue"
import DepartmentPage from "../../../components/DepartmentPage.vue"
import DocumentActionStrip from "../../../components/documents/DocumentActionStrip.vue"
import DocumentConfirmationDialog from "../../../components/documents/DocumentConfirmationDialog.vue"
import DocumentErrorDialog from "../../../components/documents/DocumentErrorDialog.vue"
import DocumentNameCopy from "../../../components/common/DocumentNameCopy.vue"
import DocumentStatusBadge from "../../../components/documents/DocumentStatusBadge.vue"
import WorkspaceLoadError from "../../../components/common/WorkspaceLoadError.vue"
import PoMaterialRequestProgram from "./PoMaterialRequestProgram.vue"
import PoMaterialRequestPurchaseOrderDialog from "./PoMaterialRequestPurchaseOrderDialog.vue"
import PoMaterialRequestSubmitDialog from "./PoMaterialRequestSubmitDialog.vue"
import { applyAddition, draftValues, purchaseOrderDisplay, purchaseOrderLink, setClothSelected, setColourSelected, valuesSignature, MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES, PO_MATERIAL_REQUEST_DOCTYPE, requestActions } from "./poMaterialRequestViews.js"

const props = defineProps({ requestId: { type: String, default: "" }, poMaterialRequestRoutes: { type: Object, default: () => MERCH_PURCHASE_PO_MATERIAL_REQUEST_ROUTES } })
const poMaterialRequestRoutes = props.poMaterialRequestRoutes
const DOCTYPE = PO_MATERIAL_REQUEST_DOCTYPE
const route = useRoute()
const router = useRouter()
const toast = useToast()
const lotPicker = ref(null)
const loading = ref(true)
const busy = ref(false)
const loadError = ref("")
const operationError = ref("")
const isStale = ref(false)
const pageError = ref("")
const previewError = ref("")
const previewing = ref(false)
const record = reactive({})
const permissions = ref({})
const lots = ref([])
const values = reactive({ posting_date: "", supplier: "", lots: [], cloth_programs: [] })
const previews = ref({})
const yarns = ref([])
const purchaseOrders = ref([])
const lotPickerVersion = ref(0)
const fetched = ref(false)
const baseline = ref("")
const submitVisible = ref(false)
const submitIndex = ref(0)
const poVisible = ref(false)
const confirmation = ref(null)
const leaveVisible = ref(false)
let pendingRoute = null
let isLeaveAllowed = false
let previewTimer = null
let previewSequence = 0
let loadSequence = 0
const name = computed(() => props.requestId || String(route.params.requestId || ""))
const title = computed(() => record.name || "New PO Material Request")
const editable = computed(() => !record.name || Number(record.docstatus) === 0 && Boolean(permissions.value.can_write))
const dirty = computed(() => valuesSignature(values) !== baseline.value)
const poDisplay = computed(() => purchaseOrderDisplay(purchaseOrders.value))
const poLink = (poName) => purchaseOrderLink(poName, poMaterialRequestRoutes)
const actions = computed(() => requestActions({ record, permissions: permissions.value }, {
	dirty: dirty.value, busy: busy.value, purchaseOrderPath: poMaterialRequestRoutes.purchaseOrderPath, save, submit: () => { submitIndex.value = 0; submitVisible.value = true },
	remove: () => { confirmation.value = { action: "delete", title: "Delete PO Material Request", message: `Delete draft ${record.name}? This cannot be undone.`, label: "Delete", severity: "danger" } },
	cancel: () => { confirmation.value = { action: "cancel", title: "Cancel PO Material Request", message: `Cancel ${record.name}?`, label: "Cancel Request", severity: "danger" } },
	amend: () => { confirmation.value = { action: "amend", title: "Amend PO Material Request?", message: `Create a new draft from ${record.name}?`, label: "Amend", severity: "primary" } },
	purchaseOrder: () => { poVisible.value = true },
}))

watch(name, (current) => { if (!current || current !== record.name) load() }, { immediate: true })
onMounted(() => window.addEventListener("beforeunload", beforeUnload))
onBeforeUnmount(() => { window.removeEventListener("beforeunload", beforeUnload); clearTimeout(previewTimer); previewSequence += 1 })
onBeforeRouteLeave((to) => {
	if (isLeaveAllowed || !dirty.value || !editable.value) return true
	pendingRoute = to
	leaveVisible.value = true
	return false
})

async function load() {
	const sequence = ++loadSequence
	cancelPreview()
	loading.value = true; loadError.value = ""; pageError.value = ""
	try {
		if (name.value) {
			const workspace = await getPoMaterialRequestWorkspace(name.value)
			if (sequence === loadSequence) applyWorkspace(workspace)
		} else {
			const defaults = await getPoMaterialRequestDefaults()
			if (sequence !== loadSequence) return
			record.name = ""; record.docstatus = 0; record.modified = ""
			permissions.value = defaults.permissions
			values.posting_date = defaults.posting_date || ""; values.supplier = ""; values.lots = []; values.cloth_programs = []
			lots.value = []; previews.value = {}; yarns.value = []; purchaseOrders.value = []; fetched.value = false; baseline.value = valuesSignature(values)
		}
	} catch (reason) { if (sequence === loadSequence) loadError.value = reason.message }
	finally { if (sequence === loadSequence) loading.value = false }
}
function applyWorkspace(workspace) {
	Object.assign(record, workspace.record)
	permissions.value = workspace.permissions || {}
	lots.value = workspace.lots || []
	Object.assign(values, draftValues(workspace.record, workspace.lots, workspace.cloth_programs))
	previews.value = workspace.previews || {}; yarns.value = workspace.yarns || []; purchaseOrders.value = workspace.purchase_orders || []; fetched.value = true
	baseline.value = valuesSignature(values)
}
function reload() { operationError.value = ""; isStale.value = false; load() }
function showError(reason) {
	isStale.value = reason.exc_type === "TimestampMismatchError" || /changed after you opened|Reload the record/.test(reason.message || "")
	operationError.value = reason.message
}
async function pickLot(selection) {
	const lot = selection.name
	if (!values.lots.some((row) => row.lot === lot)) {
		values.lots.push({ lot })
		lots.value.push({ lot, item: selection.row?.description || "" })
		if (fetched.value) schedulePreview()
	}
	lotPickerVersion.value += 1
	await nextTick()
	lotPicker.value?.$el?.querySelector("input")?.focus()
}
function removeLot(lot) {
	values.lots = values.lots.filter((row) => row.lot !== lot)
	lots.value = lots.value.filter((row) => row.lot !== lot)
	values.cloth_programs = values.cloth_programs.filter((row) => row.lot !== lot)
	const next = { ...previews.value }; delete next[lot]; previews.value = next
	yarns.value = yarns.value.filter((row) => row.lot !== lot)
	if (!lots.value.length) { fetched.value = false; previews.value = {}; yarns.value = []; values.cloth_programs = [] }
	if (fetched.value) schedulePreview()
}
async function fetch() {
	if (!values.lots.length || busy.value) return
	busy.value = true; pageError.value = ""
	const sequence = cancelPreview()
	try {
		const result = await fetchPoMaterialRequestYarns(JSON.parse(JSON.stringify(values)))
		if (sequence === previewSequence) { applyPreview(result); fetched.value = true }
	} catch (reason) { pageError.value = reason.message }
	finally { busy.value = false }
}
function changeAddition(lot, clothItem, fabricType, colour, weight) {
	applyAddition(values, lot, clothItem, fabricType, colour, weight)
	if (fetched.value) schedulePreview()
}
function changeSelection(lot, clothItem, colour, checked) {
	setColourSelected(values, lot, clothItem, colour, checked)
	cancelPreview()
	refreshPreview()
}
function changeClothSelection(lot, clothItem, checked) {
	setClothSelected(values, lot, clothItem, checked)
	cancelPreview()
	refreshPreview()
}
function cancelPreview() {
	clearTimeout(previewTimer)
	previewing.value = false
	return ++previewSequence
}
function schedulePreview() {
	previewSequence += 1
	clearTimeout(previewTimer)
	previewTimer = setTimeout(refreshPreview, 350)
}
async function refreshPreview() {
	const sequence = ++previewSequence
	previewing.value = true; previewError.value = ""
	try { const result = await previewPoMaterialRequest(JSON.parse(JSON.stringify(values))); if (sequence === previewSequence) applyPreview(result) }
	catch (reason) { if (sequence === previewSequence) previewError.value = reason.message }
	finally { if (sequence === previewSequence) previewing.value = false }
}
function applyPreview(result) {
	const items = Object.fromEntries([...lots.value, ...(result.lots || [])].map((row) => [row.lot, row.item]))
	lots.value = values.lots.map((row) => ({ lot: row.lot, item: items[row.lot] || "" }))
	values.cloth_programs = draftValues({}, [], result.cloth_programs || []).cloth_programs
	yarns.value = result.yarns || []
	previews.value = result.previews || {}
}
async function save() {
	if (!values.lots.length) { pageError.value = "Select at least one Lot."; return }
	busy.value = true; pageError.value = ""
	cancelPreview()
	try {
		const saved = await savePoMaterialRequest(JSON.parse(JSON.stringify(values)), record.name || null, record.modified || null)
		applyWorkspace(saved)
		if (route.name === poMaterialRequestRoutes.new) await router.replace({ name: poMaterialRequestRoutes.view, params: { requestId: saved.record.name } })
		toast.add({ severity: "success", summary: "Saved", life: 2500 })
	} catch (reason) { showError(reason) }
	finally { busy.value = false }
}
async function confirmSubmitStep() {
	if (submitIndex.value + 1 < lots.value.length) { submitIndex.value += 1; return }
	busy.value = true
	try { applyWorkspace(await submitPoMaterialRequest(record.name, record.modified)); submitVisible.value = false; toast.add({ severity: "success", summary: `Submitted · Add Weight saved to ${lots.value.length} ${lots.value.length === 1 ? "Lot’s Cloth Program" : "Lots’ Cloth Programs"}`, life: 3500 }) }
	catch (reason) { submitVisible.value = false; showError(reason) }
	finally { busy.value = false }
}
async function confirmAction() {
	if (!confirmation.value || busy.value) return
	const action = confirmation.value.action; busy.value = true
	try {
		if (action === "delete") { await deletePoMaterialRequest(record.name, record.modified); confirmation.value = null; isLeaveAllowed = true; await router.push(poMaterialRequestRoutes.listPath); return }
		if (action === "amend") {
			const amended = await amendPoMaterialRequest(record.name, record.modified)
			pageError.value = ""; previewError.value = ""
			applyWorkspace(amended)
			confirmation.value = null
			await router.push({ name: poMaterialRequestRoutes.view, params: { requestId: amended.record.name } })
			toast.add({ severity: "success", summary: "Amended", life: 2500 })
			return
		}
		applyWorkspace(await cancelPoMaterialRequest(record.name, record.modified)); toast.add({ severity: "success", summary: "Cancelled", life: 2500 })
		confirmation.value = null
	} catch (reason) { confirmation.value = null; showError(reason) }
	finally { busy.value = false }
}
async function createPurchaseOrder(details) {
	if (busy.value) return
	busy.value = true
	try { await router.push({ path: poMaterialRequestRoutes.purchaseOrderPath, query: { po_material_request: record.name, ...details } }); poVisible.value = false }
	finally { busy.value = false }
}
function beforeUnload(event) { if (!dirty.value || !editable.value) return; event.preventDefault(); event.returnValue = "" }
function leaveVisibility(visible) { if (!visible) { leaveVisible.value = false; pendingRoute = null } }
async function discardAndLeave() { const to = pendingRoute; leaveVisible.value = false; pendingRoute = null; baseline.value = valuesSignature(values); if (to) await router.push(to) }
</script>

<style scoped>
.pmr-page { width: 100%; min-width: 0; padding-bottom: var(--erp-space-3); }
.pmr-header { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; margin-bottom: var(--erp-space-3); }
.pmr-identity,.pmr-header-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; }
.pmr-identity h1 { margin: 0; }
.pmr-unsaved { padding: 2px var(--erp-space-2); border-radius: var(--erp-control-radius); background: var(--erp-attention-soft); color: var(--erp-attention); font-size: var(--erp-font-size-caption); font-weight: 600; }
.pmr-card { border: 1px solid var(--erp-border); border-radius: var(--erp-panel-radius); background: var(--erp-surface); padding: 18px; margin-bottom: var(--erp-space-3); }
.pmr-fields { display: grid; grid-template-columns: minmax(180px, .45fr) minmax(220px, .8fr) minmax(0, 1.5fr); gap: 16px; align-items: start; }
.pmr-lot-picker { display: grid; gap: 6px; min-width: 0; }
.pmr-chips { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 5px 6px; border: 1px solid var(--erp-border-strong); border-radius: var(--erp-control-radius); background: var(--erp-surface); }
.pmr-chip { display: inline-flex; align-items: center; gap: 5px; padding: 2px 4px 2px 10px; border: 1px solid var(--erp-border); border-radius: var(--erp-pill-radius); background: var(--erp-surface-muted); }
.pmr-chip small { color: var(--erp-text-muted); }
.pmr-chip :deep(.p-button) { width: var(--erp-control-height-compact); height: var(--erp-control-height-compact); }
.pmr-chips :deep(.common-field) { flex: 1 1 190px; min-width: 170px; }
.pmr-chips :deep(.common-field__label) { display: none; }
.pmr-purchase-orders { display: grid; gap: 6px; min-width: 0; grid-column: 1 / -1; }
.pmr-po-list { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; min-height: var(--erp-control-height); }
.pmr-po-item { display: inline-flex; align-items: center; gap: 6px; padding: 3px 8px; border: 1px solid var(--erp-border); border-radius: var(--erp-pill-radius); background: var(--erp-surface-muted); font-size: var(--erp-font-size-table); }
.pmr-po-link { color: var(--erp-accent-ink); font-weight: 600; text-decoration: none; }
.pmr-po-link:hover { text-decoration: underline; }
.pmr-po-empty { color: var(--erp-text-muted); font-size: var(--erp-font-size-table); }
.pmr-loading { padding: 28px; text-align: center; }
@media(max-width:760px) { .pmr-fields { grid-template-columns: minmax(0,1fr); } }
@media(max-width:640px) { .pmr-card { padding: 12px; } .pmr-header { align-items: flex-start; } .pmr-header-actions { width: 100%; justify-content: flex-start; } }
</style>

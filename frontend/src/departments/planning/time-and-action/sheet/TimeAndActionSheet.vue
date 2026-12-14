<template>
	<DepartmentPage title="Time and Action" back-to="/planning" back-label="Planning" flat full-width inline-navigation>
		<Tabs :value="tab" class="ta-page-tabs erp-tabs" @update:value="setTab">
			<TabList><Tab v-for="item in CUTTING_SHEET_TABS" :key="item.value" :value="item.value">{{ item.label }} <span class="ta-page-tabs__count">{{ counts[item.value] }}</span></Tab><Tab value="finishing-allocation">Finishing Allocation <span v-if="finishingPending !== null" class="ta-page-tabs__count">{{ finishingPending }}</span></Tab><Tab value="leave-allocation">Leave Allocation</Tab></TabList>
		</Tabs>
		<KeepAlive>
			<FinishingAllocationTab v-if="tab === 'finishing-allocation'" ref="activeTab" @counts="finishingPending = pendingTotal($event)" />
			<LeaveAllocationTab v-else-if="tab === 'leave-allocation'" ref="activeTab" />
		</KeepAlive>
		<div v-if="sheetTab" class="ta-sheet-page">
			<div class="ta-sheet-page__toolbar">
				<div class="ta-sheet-page__filters">
					<LinkMultiSelectField v-model="filters.masters" doctype="SD YRP Action Master" label="Action Master" placeholder="All Action Masters" />
					<LinkField v-model="filters.season" doctype="SD YRP Product Season" label="Season" placeholder="All seasons" :show-open-button="false" show-clear />
					<label class="common-field">
						<span class="common-field__label erp-field-label">Lot, Style or T&A</span>
						<InputText v-model="search" placeholder="Search" />
					</label>
					<label class="common-field">
						<span class="common-field__label erp-field-label">T&A State</span>
						<Select v-model="filters.status" :options="STATE_OPTIONS" option-label="label" option-value="value" />
					</label>
				</div>
				<span v-if="autosaveLabel" class="ta-autosave" :class="`ta-autosave--${autosaveTone}`" role="status" aria-live="polite"><i :class="autosaveIcon" aria-hidden="true" />{{ autosaveLabel }}</span>
			</div>
			<Message v-if="autosaveError" severity="error" :closable="false" role="alert">{{ autosaveError }}</Message>
			<WorkspaceLoadError v-if="loadError" :message="loadError" :loading="loading" @retry="load" />
			<KeepAlive v-else>
				<CuttingSheetView v-if="sheetTab" :key="tab" ref="activeView" :tab="sheetTab" :rows="tabRows" :steps="steps" :today="today" :can-edit="canEditCutting" :can-edit-serial-no="canEditSerialNo" :loading="loading" :save-state="saveState" @open="openUpdate" @edit="editCutting" />
			</KeepAlive>
		</div>
		<TimeAndActionUpdateDialog v-model:visible="update.visible" :lot="update.lot" :ta="update.ta" @changed="load" />
	</DepartmentPage>
</template>

<script setup>
import InputText from "primevue/inputtext"
import Message from "primevue/message"
import Select from "primevue/select"
import Tab from "primevue/tab"
import TabList from "primevue/tablist"
import Tabs from "primevue/tabs"
import { computed, reactive, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"

import FinishingAllocationTab from "../finishing-allocation/FinishingAllocationTab.vue"
import { pendingTotal } from "../finishing-allocation/finishingAllocation.js"
import LeaveAllocationTab from "../leave-allocation/LeaveAllocationTab.vue"

import { saveCuttingAllocation } from "../../../../api/cuttingAllocation.js"
import { getPendingTabCounts } from "../../../../api/finishingAllocation.js"
import { getTimeAndActionSheet } from "../../../../api/timeAndAction.js"
import DepartmentPage from "../../../../components/DepartmentPage.vue"
import LinkField from "../../../../components/common/LinkField.vue"
import LinkMultiSelectField from "../../../../components/common/LinkMultiSelectField.vue"
import WorkspaceLoadError from "../../../../components/common/WorkspaceLoadError.vue"
import { createAutosave, cuttingSaveField, mergeCuttingRows, savingLabel } from "../cutting-allocation/cuttingAllocation.js"
import CuttingSheetView from "./CuttingSheetView.vue"
import { CUTTING_SHEET_TABS, cuttingTabCounts, findSheetTab, rowsOfTab, tabFromQuery } from "./sheetTabs.js"
import TimeAndActionUpdateDialog from "./TimeAndActionUpdateDialog.vue"

/** T&A page like the delivery plan Excel: Machine and Manual cutting sheets (one row per T&A, planned and actual dates per action, cutting allocation autosaved in place), then Finishing and Leave Allocation. */
const STATE_OPTIONS = [
	{ label: "In Progress", value: "In Progress" },
	{ label: "Completed", value: "Completed" },
	{ label: "Frozen", value: "Frozen" },
	{ label: "All", value: "" },
]
const filters = reactive({ masters: [], season: "", search: "", status: "In Progress" })
const search = ref("")
const steps = ref([])
const rows = ref([])
const canEditCutting = ref(false)
const canEditSerialNo = ref(false)
const saveState = reactive({})
const autosaveError = ref("")
const activeView = ref(null)
const autosave = createAutosave({
	save: saveCuttingAllocation,
	state: saveState,
	onSaved: (payload, name) => {
		mergeCuttingRows(rows.value, payload?.rows)
		activeView.value?.refreshWhenIdle(true)
		if (autosaveError.value.startsWith(`${name}:`)) autosaveError.value = ""
	},
	onError: (name, reason) => { autosaveError.value = `${name}: ${reason?.message || "Could not save the cutting allocation."}` },
})
const autosaveLabel = computed(() => savingLabel(saveState))
const autosaveTone = computed(() => ({ "Not saved": "error", "Saving…": "saving" })[autosaveLabel.value] || "saved")
const autosaveIcon = computed(() => ({ error: "pi pi-exclamation-circle", saving: "pi pi-spin pi-spinner" })[autosaveTone.value] || "pi pi-check")
const loading = ref(false)
const loadError = ref("")
const today = new Date().toLocaleDateString("en-CA")
const update = reactive({ visible: false, lot: "", ta: "" })
const route = useRoute()
const router = useRouter()
const tab = computed(() => tabFromQuery(route.query.tab))
const sheetTab = computed(() => findSheetTab(tab.value))
const tabRows = computed(() => (sheetTab.value ? rowsOfTab(rows.value, sheetTab.value) : []))
const counts = computed(() => cuttingTabCounts(rows.value))
const activeTab = ref(null)
const finishingPending = ref(null)

/** Saves the open tab's pending edits first, so the next tab reloads with them (leave days move the cutting and Finishing dates). */
async function setTab(value) {
	await (sheetTab.value ? autosave.settle() : activeTab.value?.settle())
	router.replace({ query: { ...route.query, tab: value === CUTTING_SHEET_TABS[0].value ? undefined : value } })
}
let sequence = 0
let searchTimer = null

/** The Finishing Allocation page's Total (pending and not deleted), shown on its tab without opening it. */
async function loadFinishingPending() {
	finishingPending.value = pendingTotal(await getPendingTabCounts())
}

async function load() {
	loadFinishingPending()
	const current = ++sequence
	loading.value = true
	loadError.value = ""
	try {
		const payload = await getTimeAndActionSheet(filters)
		if (current !== sequence) return
		steps.value = payload?.steps || []
		rows.value = payload?.rows || []
		canEditCutting.value = Boolean(payload?.can_edit_cutting)
		canEditSerialNo.value = Boolean(payload?.can_edit_allocation)
	} catch (reason) {
		if (current === sequence) loadError.value = reason?.message || "Unable to load Time and Actions."
	} finally {
		if (current === sequence) loading.value = false
	}
}

function editCutting(row, column, value) {
	row[column.key] = value
	autosave.queue(row.name, cuttingSaveField(column), value)
}
const openUpdate = (target) => Object.assign(update, target, { visible: true })

watch(search, (value) => {
	clearTimeout(searchTimer)
	searchTimer = setTimeout(() => { filters.search = value.trim() }, 300)
})
watch(() => [filters.masters, filters.season, filters.search, filters.status], load, { deep: true, immediate: true })
watch(sheetTab, (next, previous) => { if (next && !previous) load() })
</script>

<style scoped>
.ta-page-tabs { margin-bottom: var(--erp-space-4); }
.ta-page-tabs__count { margin-left: 4px; padding: 0 7px; border-radius: var(--erp-pill-radius); background: var(--erp-surface-muted); color: var(--erp-text-muted); font-size: calc(var(--erp-font-size-table) * 1.1); font-variant-numeric: tabular-nums; }
.ta-sheet-page { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--erp-space-3); min-width: 0; }
.ta-sheet-page__toolbar { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: var(--erp-space-3); min-width: 0; }
.ta-sheet-page__filters { display: grid; grid-template-columns: minmax(220px, 320px) repeat(2, minmax(160px, 200px)) minmax(130px, 150px); align-items: end; gap: var(--erp-space-3); max-width: 100%; min-width: 0; }
.ta-sheet-page__filters > * { min-width: 0; }
.ta-sheet-page__filters > .common-field { display: grid; gap: 6px; }
.ta-sheet-page__filters :deep(:is(.p-inputtext, .p-select, .p-multiselect)) { width: 100%; min-width: 0; }
.ta-autosave { display: inline-flex; align-items: center; gap: 6px; font-size: calc(var(--erp-font-size-table) * 1.1); color: var(--erp-text-muted); }
.ta-autosave--saved { color: var(--erp-success-text); }
.ta-autosave--error { color: var(--erp-danger); font-weight: 600; }
@media (max-width: 1000px) {
	.ta-sheet-page__filters { grid-template-columns: repeat(2, minmax(0, 1fr)); width: 100%; }
}
@media (max-width: 560px) {
	.ta-sheet-page__filters { grid-template-columns: 1fr; }
}
</style>

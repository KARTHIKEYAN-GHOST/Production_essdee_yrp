<template>
	<DepartmentPage title="Rate List" :back-to="backTo" :back-label="backLabel" :show-title="false" flat full-width inline-navigation>
		<ListPageSkeleton v-if="initialLoading" />
		<WorkspaceLoadError
			v-else-if="loadError && !rows.length && !initialized"
			:message="loadError"
			:loading="initialLoading"
			@retry="init"
		/>

		<section v-else class="common-list-view work-entry-rate-list-view">
			<header class="list-page-head erp-page-header">
				<div class="list-title-block">
					<div class="list-title-line">
						<InlinePageNavigation />
						<div class="we-title-with-role">
							<h1>Rate List</h1>
							<span v-if="context.role_label" class="we-role-pill">{{ context.role_label }}</span>
						</div>
					</div>
				</div>
				<div class="list-toolbar__actions erp-page-header__actions">
					<span class="list-search">
						<i class="pi pi-search" aria-hidden="true" />
						<InputText
							v-model="search"
							placeholder="Search item, operation, requester…"
							aria-label="Search item rates"
							@keyup.enter="applySearchNow"
						/>
					</span>
					<div class="list-toolbar__secondary">
						<Button
							v-if="hasActiveFilters"
							class="list-clear-filter-action"
							icon="pi pi-times"
							severity="secondary"
							text
							title="Clear Filters"
							aria-label="Clear Filters"
							@click="clearFilters"
						/>
						<Button
							icon="pi pi-refresh"
							severity="secondary"
							outlined
							title="Refresh"
							aria-label="Refresh"
							:loading="loading"
							@click="loadRates({ silent: rows.length > 0 })"
						/>
					</div>
					<div class="list-toolbar__primary">
						<Button
							:label="isManager ? 'New Item Rate' : 'Request Rate'"
							icon="pi pi-plus"
							class="list-primary-action"
							@click="openNewRateDialog"
						/>
					</div>
				</div>
			</header>

			<div class="we-kpis" aria-label="Rate list summary">
				<div class="we-kpi" :class="{ 'we-kpi--warn': statusCountFor('Pending') > 0 }">
					<span class="we-kpi__label">Pending Approval</span>
					<strong class="we-kpi__value">{{ statusCountFor('Pending') }}</strong>
				</div>
				<div class="we-kpi we-kpi--hl we-kpi--ok">
					<span class="we-kpi__label">Approved</span>
					<strong class="we-kpi__value">{{ statusCountFor('Approved') }}</strong>
				</div>
				<div class="we-kpi">
					<span class="we-kpi__label">Rejected / Expired</span>
					<strong class="we-kpi__value">{{ statusCountFor('Rejected') + statusCountFor('Expired') }}</strong>
				</div>
			</div>

			<template v-if="!isCuttingScope">
				<button
					type="button"
					class="mobile-quick-filter-toggle"
					:class="{ 'mobile-quick-filter-toggle--active': activeQuickFilterCount }"
					:aria-label="activeQuickFilterCount ? `Quick filters, ${activeQuickFilterCount} active` : 'Quick filters'"
					:aria-expanded="mobileQuickFiltersOpen"
					@click="mobileQuickFiltersOpen = !mobileQuickFiltersOpen"
				>
					<span><i class="pi pi-sliders-h" aria-hidden="true" /> Quick filters</span>
					<span v-if="activeQuickFilterCount" class="mobile-quick-filter-toggle__count">{{ activeQuickFilterCount }}</span>
					<i class="pi" :class="mobileQuickFiltersOpen ? 'pi-chevron-up' : 'pi-chevron-down'" aria-hidden="true" />
				</button>

				<section class="quick-filters list-quick-filters" :class="{ 'list-quick-filters--open': mobileQuickFiltersOpen }">
					<div class="quick-filters__grid">
						<div class="quick-filter-field">
							<label for="we-rate-filter-op">Operation</label>
							<Select
								input-id="we-rate-filter-op"
								v-model="operationFilter"
								:options="operationOptions"
								option-label="label"
								option-value="value"
								placeholder="All operations"
								aria-label="Operation"
								fluid
								@change="loadRates()"
							/>
						</div>
						<div v-if="hasActiveFilters" class="quick-filter-field quick-filter-field--clear">
							<Button
								label="Clear"
								icon="pi pi-times"
								severity="secondary"
								text
								size="small"
								@click="clearFilters"
							/>
						</div>
					</div>
				</section>
			</template>

			<nav class="list-status-tabs" aria-label="Status filters">
				<button
					v-for="tab in statusTabItems"
					:key="tab.value || '__all__'"
					type="button"
					class="list-status-tab"
					:class="{ 'list-status-tab--active': statusFilter === tab.value }"
					:aria-pressed="statusFilter === tab.value"
					@click="selectStatus(tab.value)"
				>
					<span v-if="tab.value" class="list-status-tab__dot" :class="tab.tone" />
					{{ tab.label }}
					<span class="list-status-tab__count">{{ tab.count }}</span>
				</button>
			</nav>
			<label class="list-status-select">
				<span>Status</span>
				<Select
					:model-value="statusFilter"
					:options="statusSelectOptions"
					option-label="label"
					option-value="value"
					placeholder="All statuses"
					aria-label="Status filter"
					fluid
					@update:model-value="selectStatus"
				/>
			</label>

			<div v-if="isManager && selectedCount > 0" class="list-selection-bar" role="region" aria-label="Selected item rates">
				<span class="list-selection-bar__count">
					<strong>{{ selectedCount }}</strong> selected
				</span>
				<div class="list-selection-bar__actions">
					<Button
						type="button"
						label="Actions"
						icon="pi pi-chevron-down"
						icon-pos="right"
						size="small"
						class="list-selection-bar__menu-btn"
						aria-haspopup="true"
						aria-controls="we-rate-bulk-actions-menu"
						:loading="bulkBusy"
						:disabled="bulkBusy"
						@click="toggleActionsMenu"
					/>
					<Menu id="we-rate-bulk-actions-menu" ref="actionsMenu" :model="bulkActionMenuItems" popup />
					<Button
						type="button"
						label="Clear"
						severity="secondary"
						text
						size="small"
						:disabled="bulkBusy"
						@click="clearSelection"
					/>
				</div>
			</div>

			<div v-if="loadError" class="list-load-error" role="alert">
				<span class="list-load-error__icon" aria-hidden="true"><i class="pi pi-exclamation-circle" /></span>
				<div>
					<strong>Unable to load Rate List</strong>
					<span>{{ loadError }}</span>
				</div>
				<Button label="Retry" icon="pi pi-refresh" severity="danger" outlined :loading="loading" @click="loadRates()" />
			</div>

			<div v-else class="list-table-frame">
				<div v-if="loading && !rows.length" class="list-loading erp-skeleton-table erp-skeleton-table--responsive" aria-label="Loading item rates">
					<div class="erp-skeleton-table__header">
						<span v-for="column in 5" :key="column" class="erp-skeleton erp-skeleton--line" />
					</div>
					<div v-for="index in 8" :key="index" class="erp-skeleton-table__row">
						<span v-for="column in 5" :key="column" class="erp-skeleton erp-skeleton--line" />
					</div>
				</div>

				<DataTable
					v-else
					:value="rows"
					:loading="loading"
					data-key="name"
					class="premium-list-table"
					row-hover
					scrollable
					:pt="{ tableContainer: { tabindex: 0, role: 'region', 'aria-label': 'Item Rate records' } }"
					:table-style="{ minWidth: '820px' }"
					:row-class="rowClass"
					@row-click="onRowClick"
				>
					<Column v-if="isManager" header-class="list-select-column" body-class="list-select-column">
						<template #header>
							<label class="list-select-hit" @click.stop>
								<input
									type="checkbox"
									class="list-select-checkbox"
									:checked="allSelected"
									:indeterminate.prop="someSelected"
									:disabled="!rows.length || bulkBusy"
									aria-label="Select all loaded rates"
									@change="toggleSelectAll($event.target.checked)"
								/>
							</label>
						</template>
						<template #body="{ data }">
							<label class="list-select-hit" @click.stop>
								<input
									type="checkbox"
									class="list-select-checkbox"
									:checked="selectedNames.has(data.name)"
									:disabled="bulkBusy"
									:aria-label="`Select ${data.item} ${data.operation}`"
									@change="toggleRowSelection(data.name, $event.target.checked)"
								/>
							</label>
						</template>
					</Column>

					<Column field="item" header="Item">
						<template #body="{ data }">
							<span
								class="we-item-title"
								:title="[data.item_name || data.item, data.item_name && data.item_name !== data.item ? data.item : '', data.note || ''].filter(Boolean).join(' · ')"
							>
								{{ data.item_name || data.item }}
							</span>
						</template>
					</Column>

					<Column field="operation" header="Operation">
						<template #body="{ data }">
							<span class="list-plain-value">{{ data.operation || "—" }}</span>
						</template>
					</Column>

					<Column field="uom" header="UOM">
						<template #body="{ data }">
							<span>{{ data.uom || "Pcs" }}</span>
						</template>
					</Column>

					<Column field="rate" header="Rate (₹)" header-class="list-number-column" body-class="list-number-column">
						<template #body="{ data }">
							<strong v-if="data.rate != null && Number(data.rate) > 0" class="we-amount-value">
								{{ Number(data.rate).toFixed(2) }}
							</strong>
							<span v-else class="we-dash">—</span>
						</template>
					</Column>

					<Column field="requested_by" header="Requested By">
						<template #body="{ data }">
							<span class="list-plain-value" :title="data.requested_by || data.owner || ''">
								{{ data.requested_by || data.owner || "—" }}
							</span>
						</template>
					</Column>

					<Column field="requested_on" header="Updated">
						<template #body="{ data }">
							<span class="we-cell-sub">{{ formatTimestamp(data.requested_on || data.creation) }}</span>
						</template>
					</Column>

					<Column field="status" header="Status">
						<template #body="{ data }">
							<span class="list-status-value" :title="data.rejection_reason || ''">
								<DocumentStatusBadge :label="data.status || 'Pending'" :tone="rateStatusTone(data.status)" />
							</span>
						</template>
					</Column>

					<Column header="" class="list-chevron-column">
						<template #body="{ data }">
							<button
								type="button"
								class="list-row-open"
								:aria-label="`${isManager && data.status !== 'Approved' && data.status !== 'Expired' ? 'Edit' : 'View'} ${data.item} ${data.operation}`"
								:title="isManager && data.status !== 'Approved' && data.status !== 'Expired' ? 'Review / Edit rate' : 'View rate'"
								@click.stop="openDetailDialog(data)"
							>
								<i
									class="pi list-row-chevron"
									:class="isManager && data.status !== 'Approved' && data.status !== 'Expired' ? 'pi-pencil' : 'pi-chevron-right'"
									aria-hidden="true"
								/>
							</button>
						</template>
					</Column>

					<template #empty>
						<div class="list-empty erp-empty-state">
							<span class="list-empty__icon erp-empty-state__icon"><i class="pi pi-inbox" aria-hidden="true" /></span>
							<strong>No item rates found</strong>
							<span>{{ hasActiveFilters ? "Try changing the search or filters." : "No item rates have been requested or added yet." }}</span>
						</div>
					</template>
				</DataTable>

				<!-- Mobile Cards (<= 640px) -->
				<div v-if="rows.length" class="we-mobile-cards" role="list" aria-label="Item Rate records">
					<article
						v-for="row in rows"
						:key="row.name"
						class="we-mobile-card"
						:class="{
							'we-mobile-card--mine': isWaitingOnMe(row),
							'we-mobile-card--selected': selectedNames.has(row.name),
						}"
						role="listitem"
						@click="openDetailDialog(row)"
					>
						<header class="we-mobile-card__top">
							<label v-if="isManager" class="we-mobile-card__select" @click.stop>
								<input
									type="checkbox"
									class="list-select-checkbox"
									:checked="selectedNames.has(row.name)"
									:disabled="bulkBusy"
									:aria-label="`Select ${row.item} ${row.operation}`"
									@change="toggleRowSelection(row.name, $event.target.checked)"
								/>
							</label>
							<div class="we-mobile-card__id">
								<strong>{{ row.item_name || row.item }}</strong>
								<span class="we-op-chip">{{ row.operation }}</span>
							</div>
							<DocumentStatusBadge :label="row.status || 'Pending'" :tone="rateStatusTone(row.status)" />
						</header>

						<div class="we-mobile-card__meta">
							{{ row.requested_by || row.owner || "—" }} · {{ row.uom || "Pcs" }}
						</div>

						<div class="we-mobile-card__nums">
							<span>{{ formatTimestamp(row.requested_on || row.creation) }}</span>
							<strong>{{ row.rate != null && Number(row.rate) > 0 ? formatCurrency(row.rate) : "—" }}</strong>
						</div>
					</article>
				</div>
				<div v-else-if="!loading" class="we-mobile-empty erp-empty-state">
					<span class="list-empty__icon erp-empty-state__icon"><i class="pi pi-inbox" aria-hidden="true" /></span>
					<strong>No item rates found</strong>
					<span>{{ hasActiveFilters ? "Try changing the search or filters." : "No item rates have been requested or added yet." }}</span>
				</div>
			</div>

			<div v-if="!loadError && rows.length && (hasMore || total > rows.length)" class="list-load-status" role="status" aria-live="polite">
				<span>Showing {{ rows.length }} of {{ Math.max(total, rows.length) }}</span>
				<Button
					v-if="hasMore"
					class="list-load-more"
					:label="loadingMore ? 'Loading…' : 'Load more'"
					size="small"
					text
					:disabled="loadingMore"
					@click="loadMore"
				/>
			</div>
		</section>

		<WorkEntryRateDialog
			v-model:visible="dialogVisible"
			:mode="dialogMode"
			:record="dialogRecord"
			:locked="false"
			:context="context"
			:department-scope="props.departmentScope"
			@saved="onRateSaved"
		/>

		<WorkEntryConfirmDialog
			v-model:visible="confirmVisible"
			:title="confirmState.title"
			:message="confirmState.message"
			:confirm-label="confirmState.confirmLabel"
			:severity="confirmState.severity"
			:busy="bulkBusy"
			@confirm="executeBulkConfirm"
		/>
	</DepartmentPage>
</template>

<script setup>
import "./workEntry.css"

import Button from "primevue/button"
import Column from "primevue/column"
import DataTable from "primevue/datatable"
import InputText from "primevue/inputtext"
import Menu from "primevue/menu"
import Select from "primevue/select"
import { useToast } from "primevue/usetoast"
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue"

import DepartmentPage from "../../components/DepartmentPage.vue"
import ListPageSkeleton from "../../components/common/ListPageSkeleton.vue"
import WorkspaceLoadError from "../../components/common/WorkspaceLoadError.vue"
import DocumentStatusBadge from "../../components/documents/DocumentStatusBadge.vue"
import InlinePageNavigation from "../../components/navigation/InlinePageNavigation.vue"
import WorkEntryConfirmDialog from "./WorkEntryConfirmDialog.vue"
import WorkEntryRateDialog from "./WorkEntryRateDialog.vue"
import {
	bulkCancelRates,
	bulkDeleteRates,
	getWorkEntryContext,
	listRates,
} from "./workEntryApi.js"
import {
	MANUAL_OPERATIONS,
	PAGE_SIZE,
	RATE_STATUS_TABS,
	classifyRateBulkSelection,
	formatCurrency,
	formatTimestamp,
	mergeUniqueRows,
	rateStatusTone,
} from "./workEntryUtils.js"

const props = defineProps({
	departmentScope: { type: String, default: "finishing" },
})

const toast = useToast()

const initialLoading = ref(true)
const initialized = ref(false)
const context = ref({})

const rows = ref([])
const total = ref(0)
const statusCounts = ref({})
const hasMore = ref(false)
const loading = ref(false)
const loadingMore = ref(false)
const loadError = ref("")

const search = ref("")
const appliedSearch = ref("")
const operationFilter = ref("")
const statusFilter = ref("")
const mobileQuickFiltersOpen = ref(false)

const selectedNames = ref(new Set())
const actionsMenu = ref(null)
const bulkBusy = ref(false)

const dialogVisible = ref(false)
const dialogMode = ref("add")
const dialogRecord = ref(null)

const confirmVisible = ref(false)
const confirmState = ref({
	action: "",
	ids: [],
	title: "",
	message: "",
	confirmLabel: "Confirm",
	severity: "danger",
})

let loadSeq = 0
let searchTimer = null

const isCuttingScope = computed(() => props.departmentScope === "cutting")
const backTo = computed(() => (isCuttingScope.value ? "/cutting" : "/finishing"))
const backLabel = computed(() => (isCuttingScope.value ? "Cutting" : "Finishing"))

const isManager = computed(() => Boolean(context.value?.is_manager || context.value?.can_approve_rates))
const allowedOperations = computed(() => {
	if (context.value?.allowed_operations?.length) return context.value.allowed_operations
	return isCuttingScope.value ? ["Cutting"] : MANUAL_OPERATIONS
})
const operationOptions = computed(() => [
	{ label: "All operations", value: "" },
	...allowedOperations.value.map((op) => ({ label: op, value: op })),
])

const activeQuickFilterCount = computed(() => Number(!isCuttingScope.value && Boolean(operationFilter.value)))
const hasActiveFilters = computed(() =>
	Boolean(appliedSearch.value || statusFilter.value || activeQuickFilterCount.value),
)

const statusTabItems = computed(() =>
	RATE_STATUS_TABS.map((tab) => {
		const isAll = tab === "All"
		const value = isAll ? "" : tab
		return {
			label: tab,
			value,
			count: statusCountFor(tab),
			tone: isAll ? "" : rateStatusTone(tab),
		}
	}),
)

const statusSelectOptions = computed(() =>
	statusTabItems.value.map((tab) => ({
		label: `${tab.label} (${tab.count})`,
		value: tab.value,
	})),
)

const bulkSelection = computed(() =>
	classifyRateBulkSelection(rows.value, selectedNames.value, { canManage: isManager.value }),
)
const selectedCount = computed(() => bulkSelection.value.selectedRows.length)
const allSelected = computed(() => rows.value.length > 0 && selectedCount.value === rows.value.length)
const someSelected = computed(() => selectedCount.value > 0 && selectedCount.value < rows.value.length)

const bulkActionMenuItems = computed(() => {
	const cancelCount = bulkSelection.value.cancellableIds.length
	const deleteCount = bulkSelection.value.deletableIds.length
	return [
		{
			label: `Cancel${countTag(cancelCount)}`,
			icon: "pi pi-times",
			class: "we-bulk-menu-danger",
			disabled: !cancelCount || bulkBusy.value,
			command: () => openBulkConfirm("cancel"),
		},
		{
			label: `Delete${countTag(deleteCount)}`,
			icon: "pi pi-trash",
			class: "we-bulk-menu-danger",
			disabled: !deleteCount || bulkBusy.value,
			command: () => openBulkConfirm("delete"),
		},
	]
})

function statusCountFor(label) {
	if (label === "All") {
		return statusCounts.value.__all__ ?? statusCounts.value.All ?? total.value ?? rows.value.length
	}
	return statusCounts.value[label] ?? 0
}

function isWaitingOnMe(row) {
	return isManager.value && row?.status === "Pending"
}

function countTag(n) {
	return n > 0 && n < selectedCount.value ? ` (${n})` : ""
}

function rowClass(data) {
	const classes = ["premium-list-row", "premium-list-row--clickable"]
	if (selectedNames.value.has(data.name)) classes.push("premium-list-row--selected")
	else if (isWaitingOnMe(data)) classes.push("we-row--mine")
	return classes.join(" ")
}

function buildParams({ start = 0, pageLength = PAGE_SIZE } = {}) {
	const params = {
		start,
		page_length: pageLength,
		department_scope: props.departmentScope,
	}
	if (appliedSearch.value) params.search = appliedSearch.value
	if (!isCuttingScope.value && operationFilter.value) params.operation = operationFilter.value
	if (statusFilter.value) params.status = statusFilter.value
	return params
}

async function loadRates({ silent = false } = {}) {
	const seq = ++loadSeq
	if (!silent) loading.value = true
	loadError.value = ""
	try {
		const res = await listRates(buildParams({ start: 0, pageLength: PAGE_SIZE }))
		if (seq !== loadSeq) return
		const list = Array.isArray(res) ? res : Array.isArray(res?.rows) ? res.rows : []
		rows.value = list
		total.value = typeof res?.total === "number" ? res.total : list.length
		statusCounts.value = res?.status_counts && typeof res.status_counts === "object" ? res.status_counts : {}
		hasMore.value = Boolean(res?.has_more)
	} catch (err) {
		if (seq !== loadSeq) return
		loadError.value = err?.message || "Unable to load rates."
	} finally {
		if (seq === loadSeq) loading.value = false
	}
}

async function loadMore() {
	if (loading.value || loadingMore.value || !hasMore.value) return
	const seq = loadSeq
	loadingMore.value = true
	try {
		const res = await listRates(buildParams({ start: rows.value.length, pageLength: PAGE_SIZE }))
		if (seq !== loadSeq) return
		const incoming = Array.isArray(res) ? res : Array.isArray(res?.rows) ? res.rows : []
		rows.value = mergeUniqueRows(rows.value, incoming)
		hasMore.value = Boolean(res?.has_more) && incoming.length > 0
	} finally {
		if (seq === loadSeq) loadingMore.value = false
	}
}

function applySearchNow() {
	if (searchTimer) {
		clearTimeout(searchTimer)
		searchTimer = null
	}
	appliedSearch.value = search.value.trim()
	loadRates()
}

function selectStatus(value) {
	const next = value || ""
	if (statusFilter.value === next) return
	statusFilter.value = next
	loadRates()
}

function clearFilters() {
	if (searchTimer) {
		clearTimeout(searchTimer)
		searchTimer = null
	}
	search.value = ""
	appliedSearch.value = ""
	operationFilter.value = ""
	statusFilter.value = ""
	loadRates()
}

function openNewRateDialog() {
	dialogMode.value = isManager.value ? "add" : "request"
	dialogRecord.value = null
	dialogVisible.value = true
}

function openDetailDialog(row) {
	dialogMode.value = "detail"
	dialogRecord.value = row
	dialogVisible.value = true
}

function onRowClick(event) {
	const target = event?.originalEvent?.target
	if (target?.closest?.("button, a, input, textarea, select, label, .list-select-hit")) return
	openDetailDialog(event.data)
}

async function onRateSaved({ message }) {
	toast.add({
		severity: "success",
		summary: message || "Rate saved",
		life: 4000,
	})
	await loadRates({ silent: true })
}

function toggleRowSelection(name, checked) {
	const next = new Set(selectedNames.value)
	if (checked) next.add(name)
	else next.delete(name)
	selectedNames.value = next
}

function toggleSelectAll(checked) {
	selectedNames.value = checked ? new Set(rows.value.map((r) => r.name)) : new Set()
}

function clearSelection() {
	selectedNames.value = new Set()
}

function toggleActionsMenu(event) {
	actionsMenu.value?.toggle(event)
}

function openBulkConfirm(action) {
	const ids = action === "cancel"
		? [...bulkSelection.value.cancellableIds]
		: [...bulkSelection.value.deletableIds]
	if (!ids.length) return
	const n = ids.length
	const skipped = selectedCount.value - n
	const skipNote = skipped > 0 ? ` (${skipped} skipped)` : ""
	const noun = n === 1 ? "rate" : "rates"
	if (action === "cancel") {
		confirmState.value = {
			action: "cancel",
			ids,
			title: `Cancel ${n} ${noun}?`,
			message: `Are you sure you want to cancel ${n} approved ${noun}?${skipNote}`,
			confirmLabel: "Cancel",
			severity: "danger",
		}
	} else {
		confirmState.value = {
			action: "delete",
			ids,
			title: `Delete ${n} ${noun}?`,
			message: `Are you sure you want to delete ${n} ${noun}?${skipNote}`,
			confirmLabel: "Delete",
			severity: "danger",
		}
	}
	confirmVisible.value = true
}

async function executeBulkConfirm() {
	const { action, ids } = confirmState.value
	if (!ids.length || bulkBusy.value) return
	bulkBusy.value = true
	try {
		if (action === "cancel") {
			const res = await bulkCancelRates(ids)
			const expiredList = Array.isArray(res?.expired) ? res.expired : (Array.isArray(res?.cancelled) ? res.cancelled : [])
			const skippedList = Array.isArray(res?.skipped) ? res.skipped : []
			const doneCount = expiredList.length
			if (doneCount > 0 && !skippedList.length) {
				toast.add({
					severity: "success",
					summary: `Expired ${doneCount} ${doneCount === 1 ? "rate" : "rates"}`,
					life: 4000,
				})
			} else if (doneCount > 0) {
				toast.add({
					severity: "warn",
					summary: `Expired ${doneCount}, skipped ${skippedList.length}`,
					detail: skippedList[0]?.reason || "",
					life: 5000,
				})
			} else {
				toast.add({
					severity: "warn",
					summary: "No rates were expired",
					detail: skippedList[0]?.reason || "",
					life: 5000,
				})
			}
		} else {
			const res = await bulkDeleteRates(ids)
			const deletedList = Array.isArray(res?.deleted) ? res.deleted : []
			const skippedList = Array.isArray(res?.skipped) ? res.skipped : []
			const doneCount = deletedList.length
			if (doneCount > 0 && !skippedList.length) {
				toast.add({
					severity: "success",
					summary: `Deleted ${doneCount} ${doneCount === 1 ? "rate" : "rates"}`,
					life: 4000,
				})
			} else if (doneCount > 0) {
				toast.add({
					severity: "warn",
					summary: `Deleted ${doneCount}, skipped ${skippedList.length}`,
					detail: skippedList[0]?.reason || "",
					life: 5000,
				})
			} else {
				toast.add({
					severity: "error",
					summary: "Rate could not be deleted",
					detail: skippedList[0]?.reason || "",
					life: 6000,
				})
			}
		}
		confirmVisible.value = false
		clearSelection()
		await loadRates({ silent: true })
	} catch (err) {
		toast.add({
			severity: "error",
			summary: `Unable to ${action} selected rates`,
			detail: err?.message || "",
			life: 6000,
		})
		confirmVisible.value = false
	} finally {
		bulkBusy.value = false
	}
}

async function init() {
	initialLoading.value = true
	initialized.value = false
	loadError.value = ""
	rows.value = []
	try {
		const ctx = await getWorkEntryContext(props.departmentScope)
		context.value = ctx || {}
		initialized.value = true
		await loadRates()
	} catch (err) {
		initialized.value = false
		loadError.value = err?.message || "Unable to load Rate List."
	} finally {
		initialLoading.value = false
	}
}

watch(search, (val) => {
	if (searchTimer) clearTimeout(searchTimer)
	searchTimer = setTimeout(() => {
		const trimmed = val.trim()
		if (trimmed !== appliedSearch.value) {
			appliedSearch.value = trimmed
			loadRates()
		}
	}, 240)
})

watch(rows, (currentRows) => {
	if (!selectedNames.value.size) return
	const visible = new Set(currentRows.map((r) => r.name))
	const next = new Set()
	let changed = false
	for (const name of selectedNames.value) {
		if (visible.has(name)) next.add(name)
		else changed = true
	}
	if (changed) selectedNames.value = next
})

watch(
	() => props.departmentScope,
	(next, prev) => {
		if (prev && next !== prev) {
			operationFilter.value = ""
			clearSelection()
			init()
		}
	},
)

onMounted(() => {
	init()
})

onBeforeUnmount(() => {
	if (searchTimer) clearTimeout(searchTimer)
})
</script>

<style scoped>
.common-list-view {
	--list-accent: var(--erp-accent);
	--list-accent-dark: var(--erp-accent-hover);
	--list-accent-soft: var(--erp-accent-soft);
	--list-ink: var(--erp-text);
	--list-muted: var(--erp-text-muted);
	--list-line: var(--erp-border);
	--list-surface: var(--erp-surface);
	--erp-table-row-height: 32px;
	--erp-table-cell-pad-y: 5px;

	display: grid;
	gap: 8px;
	width: 100%;
	background: transparent;
}

.list-page-head {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 12px;
	margin-bottom: 0;
	padding: 0;
}

.list-title-block {
	display: grid;
	gap: 2px;
	min-width: 160px;
}

.list-title-line {
	display: flex;
	min-width: 0;
	align-items: center;
	gap: 10px;
}

.list-title-line > div { min-width: 0; }

.list-title-block h1 {
	margin: 0;
	line-height: var(--erp-line-height-tight);
}

.list-toolbar__actions {
	display: flex;
	min-width: 0;
	align-items: center;
	gap: 8px;
	flex-wrap: nowrap;
	justify-content: flex-end;
	padding: 0;
}

.list-toolbar__primary,
.list-toolbar__secondary {
	display: contents;
}

.mobile-quick-filter-toggle {
	display: none;
}

.list-search {
	position: relative;
	display: flex;
	align-items: center;
	min-width: 0;
}

.list-search > i {
	position: absolute;
	left: 11px;
	z-index: 1;
	color: var(--erp-text-muted);
	transition: color var(--erp-transition-fast);
}

.list-search :deep(input) {
	width: min(260px, 24vw);
	min-width: 0;
	height: var(--erp-control-height);
	padding-left: 34px;
	background: var(--list-surface);
	border-color: var(--list-line);
	border-radius: var(--erp-control-radius);
	box-shadow: none;
}

.list-search:focus-within > i {
	color: var(--list-accent-dark);
}

.list-search :deep(input:focus) {
	border-color: var(--erp-accent);
	box-shadow: var(--erp-focus-ring);
}

.list-toolbar__actions :deep(.p-button) {
	height: var(--erp-control-height);
	min-height: var(--erp-control-height);
	color: var(--erp-text-secondary);
	background: var(--erp-surface);
	border: 1px solid var(--erp-border);
	border-radius: var(--erp-control-radius);
	font-size: var(--erp-font-size-table);
	font-weight: 600;
	white-space: nowrap;
	box-shadow: none;
}

.list-toolbar__actions :deep(.p-button:not(:disabled):hover) {
	background: var(--erp-surface-hover);
	border-color: var(--erp-accent-border);
}

.list-toolbar__secondary :deep(.p-button[aria-label="Refresh"]) {
	width: var(--erp-control-height);
	padding: 0;
	flex: 0 0 auto;
}

.list-toolbar__actions :deep(.p-button.list-clear-filter-action) {
	width: var(--erp-control-height);
	padding: 0;
	flex: 0 0 auto;
	color: var(--erp-accent-ink);
	background: transparent;
	border-color: transparent;
}

.list-toolbar__actions :deep(.p-button.list-clear-filter-action:not(:disabled):hover) {
	background: var(--erp-accent-soft);
	border-color: transparent;
}

.list-toolbar__actions :deep(.p-button.list-primary-action),
.list-toolbar__primary :deep(.p-button) {
	color: var(--erp-on-accent);
	background: var(--erp-accent);
	border-color: var(--erp-accent);
	box-shadow: var(--erp-shadow-button);
}

.list-toolbar__actions :deep(.p-button.list-primary-action:not(:disabled):hover),
.list-toolbar__primary :deep(.p-button:not(:disabled):hover) {
	color: var(--erp-on-accent);
	background: var(--erp-accent-hover);
	border-color: var(--erp-accent-hover);
}

/* Sub-nav tabs */
.we-tabs {
	display: flex;
	align-items: center;
	gap: 4px;
	border-bottom: 1px solid var(--erp-border);
	overflow-x: auto;
	scrollbar-width: none;
}

.we-tabs::-webkit-scrollbar { display: none; }

.we-tab {
	display: inline-flex;
	align-items: center;
	gap: 7px;
	min-height: 38px;
	padding: 8px 12px;
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-table);
	font-weight: 600;
	text-decoration: none;
	white-space: nowrap;
	border-radius: var(--erp-control-radius) var(--erp-control-radius) 0 0;
	transition: color var(--erp-transition-fast), background var(--erp-transition-fast);
}

.we-tab:hover {
	color: var(--erp-text);
	background: var(--erp-surface-hover);
}

.we-tab--active {
	color: var(--erp-accent-ink);
	box-shadow: inset 0 -2px 0 var(--erp-accent);
}

.we-badge {
	display: inline-grid;
	place-items: center;
	min-width: 19px;
	height: 19px;
	padding: 0 6px;
	border-radius: var(--erp-pill-radius);
	background: var(--erp-accent);
	color: var(--erp-on-accent);
	font-size: var(--erp-font-size-min);
	font-weight: 600;
	font-variant-numeric: tabular-nums;
}

.we-role-pill {
	margin-left: auto;
	display: inline-flex;
	align-items: center;
	padding: 3px 10px;
	border-radius: var(--erp-pill-radius);
	background: var(--erp-surface-muted);
	color: var(--erp-text-secondary);
	font-size: var(--erp-font-size-caption);
	font-weight: 600;
	white-space: nowrap;
}

/* KPI strip */
.we-kpis {
	display: grid;
	grid-template-columns: repeat(3, minmax(0, 1fr));
	gap: 10px;
}

.we-kpi {
	display: flex;
	flex-direction: column;
	justify-content: space-between;
	gap: 2px;
	padding: 9px 12px;
	background: var(--erp-surface);
	border: 1px solid var(--erp-border);
	border-radius: var(--erp-panel-radius);
	box-shadow: var(--erp-shadow-xs);
}

.we-kpi__label {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
	font-weight: 500;
}

.we-kpi__value {
	color: var(--erp-text);
	font-size: 1.1875rem;
	font-weight: 700;
	font-variant-numeric: tabular-nums;
	line-height: 1.25;
}

.we-kpi--hl {
	border-color: var(--erp-accent-border);
	background: linear-gradient(180deg, var(--erp-surface), var(--erp-accent-soft));
}

.we-kpi--ok .we-kpi__value {
	color: var(--erp-success-text);
}

.we-kpi--warn .we-kpi__value {
	color: var(--erp-attention-text);
}

/* Quick filters */
.quick-filters {
	display: grid;
	gap: 8px;
	padding: 10px 12px 12px;
	background: var(--erp-surface);
	border: 1px solid var(--erp-border);
	border-radius: var(--erp-control-radius);
	box-shadow: var(--erp-shadow-xs);
}

.quick-filters__grid {
	display: grid;
	grid-template-columns: repeat(auto-fill, minmax(180px, 220px));
	gap: 10px;
	align-items: end;
}

.quick-filter-field {
	display: grid;
	gap: 6px;
	min-width: 0;
}

.quick-filter-field > label {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-min);
	font-weight: 600;
	letter-spacing: .03em;
	text-transform: uppercase;
}

.quick-filter-field--clear {
	width: fit-content;
}

.quick-filter-field :deep(.p-select) {
	height: var(--erp-control-height);
	background: var(--erp-surface);
	border-color: var(--erp-border);
	border-radius: var(--erp-control-radius);
	box-shadow: none;
}

@media (min-width: 1025px) {
	.quick-filters {
		padding: 0;
		background: transparent;
		border: 0;
		box-shadow: none;
	}
}

/* Status tabs */
.list-status-tabs {
	display: flex;
	align-items: center;
	flex-wrap: nowrap;
	scrollbar-width: thin;
	gap: 2px;
	overflow-x: auto;
	padding: 0 2px;
	background: transparent;
	border: 0;
	border-bottom: 1px solid var(--erp-border);
	flex-shrink: 0;
}

.list-status-select {
	display: none;
	width: min(100%, 320px);
	gap: 5px;
}

.list-status-select > span {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-min);
	font-weight: 600;
	letter-spacing: .03em;
	text-transform: uppercase;
}

.list-status-tab {
	display: inline-flex;
	align-items: center;
	gap: 7px;
	min-height: 38px;
	padding: 8px 12px;
	white-space: nowrap;
	color: var(--erp-text-muted);
	font: inherit;
	font-size: var(--erp-font-size-table);
	font-weight: 500;
	background: transparent;
	border: 0;
	border-radius: var(--erp-control-radius) var(--erp-control-radius) 0 0;
	cursor: pointer;
}

.list-status-tab:hover {
	color: var(--erp-text);
	background: var(--erp-surface-hover);
}

.list-status-tab--active {
	color: var(--erp-text);
	font-weight: 600;
	box-shadow: inset 0 -2px 0 var(--erp-accent);
}

.list-status-tab__dot {
	width: 6px;
	height: 6px;
	flex: 0 0 auto;
	background: var(--erp-text-muted);
	border-radius: 50%;
}

.list-status-tab__dot.success { background: var(--erp-success); }
.list-status-tab__dot.danger { background: var(--erp-danger); }
.list-status-tab__dot.warning { background: var(--erp-attention); }
.list-status-tab__dot.neutral { background: var(--erp-text-subtle); }

.list-status-tab__count {
	min-width: 23px;
	padding: 1px 7px;
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-min);
	font-weight: 600;
	text-align: center;
	background: var(--erp-surface-muted);
	border-radius: var(--erp-pill-radius);
}

.list-status-tab--active .list-status-tab__count {
	color: var(--erp-accent-ink);
	background: var(--erp-accent-soft);
}

/* Selection bar */
.list-selection-bar {
	display: flex;
	align-items: center;
	justify-content: space-between;
	flex-wrap: wrap;
	gap: 10px;
	padding: 8px 12px;
	background: var(--erp-accent-soft);
	border: 1px solid var(--erp-accent-border);
	border-radius: var(--erp-control-radius);
}

.list-selection-bar__count {
	color: var(--erp-accent-ink);
	font-size: var(--erp-font-size-table);
	font-variant-numeric: tabular-nums;
}

.list-selection-bar__actions {
	display: inline-flex;
	align-items: center;
	gap: 6px;
}

.list-selection-bar__menu-btn {
	color: var(--erp-on-accent);
	background: var(--erp-accent);
	border-color: var(--erp-accent);
}

.list-selection-bar__menu-btn:not(:disabled):hover {
	color: var(--erp-on-accent);
	background: var(--erp-accent-hover);
	border-color: var(--erp-accent-hover);
}

:deep(.list-select-column) {
	width: 40px;
	padding-inline: 8px !important;
	text-align: center;
}

:deep(th.list-select-column .p-datatable-column-header-content) {
	justify-content: center;
}

.list-select-hit {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	width: 26px;
	height: 26px;
	cursor: pointer;
}

.list-select-checkbox {
	width: 15px;
	height: 15px;
	margin: 0;
	accent-color: var(--erp-accent);
	cursor: pointer;
}

:deep(.premium-list-table .p-datatable-tbody > tr.premium-list-row--selected > td) {
	background: color-mix(in srgb, var(--erp-accent-soft) 72%, var(--erp-surface));
}

:deep(.premium-list-table .p-datatable-tbody > tr.premium-list-row--selected > td:first-child) {
	box-shadow: inset 3px 0 0 var(--erp-accent);
}

:deep(.premium-list-table .p-datatable-tbody > tr.we-row--mine > td) {
	background: color-mix(in srgb, var(--erp-attention-soft) 42%, var(--erp-surface));
}

:deep(.premium-list-table .p-datatable-tbody > tr.we-row--mine > td:first-child) {
	box-shadow: inset 3px 0 0 var(--erp-attention);
}

:global(.we-bulk-menu-danger:not(.p-disabled) .p-menu-item-link),
:global(.we-bulk-menu-danger:not(.p-disabled) .p-menu-item-icon) {
	color: var(--erp-danger);
}

/* Load error */
.list-load-error {
	display: grid;
	grid-template-columns: auto minmax(0, 1fr) auto;
	align-items: center;
	gap: 12px;
	padding: 11px 12px;
	color: var(--erp-text-secondary);
	background: var(--erp-danger-soft);
	border: 1px solid color-mix(in srgb, var(--erp-danger) 24%, var(--erp-surface));
	border-radius: var(--erp-control-radius);
}

.list-load-error__icon {
	display: grid;
	width: 34px;
	height: 34px;
	color: var(--erp-danger);
	background: var(--erp-surface);
	border-radius: 50%;
	place-items: center;
}

.list-load-error > div { display: grid; gap: 2px; min-width: 0; }
.list-load-error strong { color: var(--erp-text); font-size: var(--erp-font-size-table); }
.list-load-error > div > span { overflow-wrap: anywhere; font-size: var(--erp-font-size-caption); }

/* DataTable frame */
.list-table-frame {
	position: relative;
	overflow: hidden;
	background: var(--list-surface);
	border: 1px solid var(--list-line);
	border-radius: var(--erp-panel-radius);
	box-shadow: inset 0 1px 0 rgb(255 255 255 / 72%);
}

.list-loading {
	display: grid;
	min-width: 0;
	background: var(--erp-surface);
}

.we-mobile-cards,
.we-mobile-empty {
	display: none;
}

:deep(.premium-list-table .p-datatable-table) {
	border-collapse: separate;
	border-spacing: 0;
}

:deep(.premium-list-table .p-datatable-thead > tr > th) {
	position: sticky;
	top: 0;
	z-index: var(--erp-layer-sticky);
	padding: 8px 12px;
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-min);
	font-weight: 600;
	letter-spacing: .06em;
	text-transform: uppercase;
	background: var(--erp-surface-muted);
	border: 0;
	border-bottom: 1px solid var(--erp-border);
}

:deep(.premium-list-table .p-datatable-column-title) {
	font-size: inherit;
	font-weight: inherit;
	letter-spacing: inherit;
	text-transform: inherit;
}

:deep(.premium-list-table .p-datatable-tbody > tr) {
	background: var(--erp-surface);
}

:deep(.premium-list-table .p-datatable-tbody > tr > td) {
	height: var(--erp-table-row-height);
	padding: var(--erp-table-cell-pad-y) 12px;
	color: var(--erp-text-secondary);
	font-size: var(--erp-font-size-table);
	font-variant-numeric: tabular-nums;
	line-height: 1.25;
	white-space: nowrap;
	border: 0;
	border-bottom: 1px solid var(--erp-border-subtle);
	transition: background var(--erp-transition-fast), box-shadow var(--erp-transition-base);
}

:deep(.premium-list-table .p-datatable-tbody > tr > td:has(.list-row-open)),
:deep(.premium-list-table .p-datatable-tbody > tr > td:has(.list-select-hit)) {
	padding-block: 2px;
}

:deep(.premium-list-table .p-datatable-tbody > tr:last-child > td) {
	border-bottom: 0;
}

:deep(.premium-list-table .p-datatable-tbody > tr:not(.p-datatable-empty-message):hover > td) {
	background: var(--erp-accent-soft);
}

:deep(.premium-list-table .p-datatable-tbody > tr:not(.p-datatable-empty-message):hover > td:first-child) {
	box-shadow: inset 3px 0 0 var(--erp-accent);
}

:deep(.premium-list-table .p-datatable-tbody > tr.p-datatable-empty-message > td) {
	padding: 0;
	background: var(--erp-surface);
	box-shadow: none;
}

:deep(.premium-list-row--clickable) {
	cursor: pointer;
}

.we-cell-stack {
	display: flex;
	flex-direction: column;
	gap: 1px;
	min-width: 0;
	line-height: 1.3;
}

.we-item-title {
	display: block;
	overflow: hidden;
	max-width: min(26vw, 280px);
	color: var(--erp-text);
	font-weight: 500;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.we-cell-main {
	overflow: hidden;
	color: var(--erp-text);
	font-weight: 600;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.we-cell-main--normal {
	font-weight: 500;
	color: var(--erp-text-secondary);
}

.we-cell-sub {
	overflow: hidden;
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
	text-overflow: ellipsis;
	white-space: nowrap;
}

.list-plain-value {
	display: block;
	overflow: hidden;
	max-width: min(22vw, 220px);
	text-overflow: ellipsis;
	white-space: nowrap;
}

.we-amount-value {
	color: var(--erp-text);
	font-weight: 600;
}

.we-dash {
	color: var(--erp-text-subtle);
}

.list-status-value {
	display: inline-flex;
	max-width: 100%;
}

:deep(.list-number-column) {
	font-variant-numeric: tabular-nums;
	text-align: right !important;
}

:deep(th.list-number-column .p-datatable-column-header-content) {
	justify-content: flex-end;
}

.list-chevron-column {
	width: 44px;
}

.list-row-open {
	display: grid;
	width: 26px;
	height: 26px;
	padding: 0;
	color: var(--erp-text-subtle);
	background: transparent;
	border: 1px solid transparent;
	border-radius: var(--erp-control-radius);
	cursor: pointer;
	place-items: center;
}

.list-row-open:hover {
	color: var(--erp-accent);
	background: var(--erp-accent-soft);
	border-color: var(--erp-accent-border);
}

.list-row-chevron {
	color: var(--erp-text-subtle);
	font-size: var(--erp-font-size-min);
}

:deep(.premium-list-row--clickable:hover) .list-row-chevron {
	color: var(--list-accent);
}

:deep(.premium-list-table .p-datatable-table-container) {
	container-type: inline-size;
}

.list-empty {
	position: sticky;
	left: 0;
	box-sizing: border-box;
	width: calc(100cqi - 24px);
	max-width: 100%;
	margin: 12px;
}

.list-table-frame:has(+ .list-load-status) {
	border-bottom: 0;
	border-bottom-left-radius: 0;
	border-bottom-right-radius: 0;
}

.list-load-status {
	display: flex;
	align-items: center;
	justify-content: flex-end;
	gap: 10px;
	min-height: 36px;
	margin-top: -12px;
	padding: 2px 10px 2px 14px;
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
	font-variant-numeric: tabular-nums;
	background: var(--erp-surface);
	border: 1px solid var(--erp-border);
	border-top-color: var(--erp-border-subtle);
	border-radius: 0 0 var(--erp-panel-radius) var(--erp-panel-radius);
}

.list-load-status :deep(.list-load-more) {
	height: 28px;
	padding-inline: 8px;
	font-size: var(--erp-font-size-caption);
}

@media (max-width: 1180px) {
	.list-page-head {
		align-items: stretch;
		flex-direction: column;
		gap: 12px;
	}

	.list-toolbar__actions {
		flex-wrap: nowrap;
		width: 100%;
	}

	.list-search {
		flex: 1;
	}

	.list-search :deep(input) {
		width: 100%;
	}
}

@media (max-width: 1024px) {
	.we-kpis {
		grid-template-columns: repeat(3, minmax(0, 1fr));
	}

	.list-status-tabs {
		display: none;
	}

	.list-status-select {
		display: grid;
		width: 100%;
	}

	.mobile-quick-filter-toggle {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
		min-height: 44px;
		padding: 0 12px;
		color: var(--list-muted);
		background: var(--erp-surface);
		border: 1px solid var(--list-line);
		border-radius: var(--erp-control-radius);
		font: inherit;
		font-size: var(--erp-font-size-caption);
		font-weight: 600;
		text-align: left;
		cursor: pointer;
	}

	.mobile-quick-filter-toggle > span:first-child {
		display: inline-flex;
		align-items: center;
		gap: 7px;
	}

	.mobile-quick-filter-toggle__count {
		min-width: 23px;
		margin-left: auto;
		padding: 1px 7px;
		color: var(--erp-accent-ink);
		font-size: var(--erp-font-size-min);
		font-weight: 600;
		text-align: center;
		background: var(--erp-accent-soft);
		border-radius: var(--erp-pill-radius);
	}

	.mobile-quick-filter-toggle--active {
		color: var(--list-accent-dark);
		background: var(--list-accent-soft);
		border-color: var(--erp-accent-border);
	}

	.list-quick-filters {
		display: none;
	}

	.list-quick-filters--open {
		display: block;
	}
}

@media (max-width: 640px) {
	.list-table-frame {
		overflow: visible;
	}

	:deep(.premium-list-table) {
		display: none;
	}

	.we-mobile-cards,
	.we-mobile-empty {
		display: grid;
	}

	.we-mobile-card {
		display: grid;
		gap: 6px;
		padding: 12px;
		background: var(--erp-surface);
		border-bottom: 1px solid var(--erp-border-subtle);
		cursor: pointer;
	}

	.we-mobile-card:last-child {
		border-bottom: 0;
	}

	.we-mobile-card--mine {
		background: color-mix(in srgb, var(--erp-attention-soft) 40%, var(--erp-surface));
		box-shadow: inset 3px 0 0 var(--erp-attention);
	}

	.we-mobile-card--selected {
		background: color-mix(in srgb, var(--erp-accent-soft) 60%, var(--erp-surface));
		box-shadow: inset 3px 0 0 var(--erp-accent);
	}

	.we-mobile-card__top {
		display: flex;
		align-items: center;
		gap: 8px;
		min-width: 0;
	}

	.we-mobile-card__select {
		display: inline-grid;
		width: 32px;
		height: 32px;
		margin-left: -6px;
		place-items: center;
		cursor: pointer;
	}

	.we-mobile-card__id {
		display: flex;
		align-items: center;
		gap: 6px;
		flex: 1;
		min-width: 0;
	}

	.we-mobile-card__id strong {
		color: var(--erp-text);
		font-size: var(--erp-font-size-table);
		font-weight: 600;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.we-op-chip {
		padding: 2px 7px;
		border-radius: var(--erp-pill-radius);
		background: var(--erp-surface-muted);
		color: var(--erp-text-secondary);
		font-size: var(--erp-font-size-min);
		font-weight: 600;
		white-space: nowrap;
	}

	.we-mobile-card__meta {
		font-size: var(--erp-font-size-caption);
		color: var(--erp-text-secondary);
	}

	.we-mobile-card__nums {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		padding-top: 4px;
		border-top: 1px dashed var(--erp-border-subtle);
		font-size: var(--erp-font-size-caption);
		font-variant-numeric: tabular-nums;
		color: var(--erp-text-muted);
	}

	.we-mobile-card__nums strong {
		color: var(--erp-text);
		font-size: var(--erp-font-size-md);
		font-weight: 700;
	}

	.we-mobile-empty {
		margin: 12px;
	}

	.list-toolbar__actions {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 8px;
		justify-content: stretch;
	}

	.list-search {
		grid-column: 1;
		width: 100%;
	}

	.list-search :deep(input) {
		width: 100%;
		min-height: 44px;
	}

	.list-toolbar__primary {
		display: flex;
		grid-column: 1 / -1;
	}

	.list-toolbar__primary :deep(.p-button) {
		justify-content: center;
		width: 100%;
		min-height: 44px;
	}

	.list-toolbar__secondary {
		display: flex;
		align-items: center;
		gap: 6px;
		width: 100%;
	}

	.list-toolbar__secondary :deep(.p-button) {
		min-height: 44px;
		width: 44px;
	}

	.quick-filters__grid {
		grid-template-columns: 1fr;
	}
}
</style>

<template>
	<DepartmentPage title="Payroll Processes" back-to="/hr/payroll-process" back-label="Payroll Process" :show-title="false" flat full-width inline-navigation>
		<ListPageSkeleton v-if="checkingCapability" />
		<WorkspaceLoadError v-else-if="capabilityError" :message="capabilityError" :loading="checkingCapability" @retry="init" />
		<WorkspaceLoadError
			v-else-if="!capability.can_read"
			title="Payroll Processes unavailable"
			message="You do not have permission to view payroll processes."
			:retryable="false"
		/>
		<section v-else class="common-list-view payroll-list-view">
			<header class="list-page-head erp-page-header">
				<div class="list-title-block">
					<div class="list-title-line">
						<InlinePageNavigation />
						<div>
							<h1>Payroll Processes</h1>
						</div>
					</div>
				</div>
				<div class="list-toolbar__actions erp-page-header__actions">
					<span class="list-search">
						<i class="pi pi-search" aria-hidden="true"></i>
						<InputText
							v-model="search"
							placeholder="Search processes…"
							aria-label="Search payroll processes"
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
						<div class="list-sort-group" role="group" aria-label="Sort">
							<Select
								class="list-sort-field"
								:model-value="sortField"
								:options="SORT_OPTIONS"
								option-label="label"
								option-value="value"
								placeholder="Sort"
								aria-label="Sort by"
								@update:model-value="changeSortField"
							/>
							<Button
								:icon="sortOrder === 1 ? 'pi pi-sort-amount-up-alt' : 'pi pi-sort-amount-down'"
								severity="secondary"
								outlined
								:title="sortOrder === 1 ? 'Ascending' : 'Descending'"
								:aria-label="sortOrder === 1 ? 'Sort ascending' : 'Sort descending'"
								@click="toggleSortOrder"
							/>
						</div>
						<Button
							icon="pi pi-refresh"
							severity="secondary"
							outlined
							title="Refresh"
							aria-label="Refresh"
							:loading="loading || refreshing"
							@click="refresh"
						/>
					</div>
					<div v-if="capability.can_create" class="list-toolbar__primary">
						<Button
							label="New Process"
							icon="pi pi-plus"
							class="list-primary-action"
							@click="router.push({ name: 'hr-payroll-process' })"
						/>
					</div>
				</div>
			</header>

			<button
				type="button"
				class="mobile-quick-filter-toggle"
				:class="{ 'mobile-quick-filter-toggle--active': activeQuickFilterCount }"
				:aria-label="activeQuickFilterCount ? `Quick filters, ${activeQuickFilterCount} active` : 'Quick filters'"
				:aria-expanded="mobileQuickFiltersOpen"
				@click="mobileQuickFiltersOpen = !mobileQuickFiltersOpen"
			>
				<span><i class="pi pi-sliders-h" aria-hidden="true"></i> Quick filters</span>
				<span v-if="activeQuickFilterCount" class="mobile-quick-filter-toggle__count">{{ activeQuickFilterCount }}</span>
				<i class="pi" :class="mobileQuickFiltersOpen ? 'pi-chevron-up' : 'pi-chevron-down'" aria-hidden="true"></i>
			</button>

			<section class="quick-filters list-quick-filters" :class="{ 'list-quick-filters--open': mobileQuickFiltersOpen }">
				<div class="quick-filters__grid">
					<div class="quick-filter-field">
						<label for="payroll-filter-branch">Branch (Unit)</label>
						<LinkField
							input-id="payroll-filter-branch"
							:model-value="branch"
							doctype="Branch"
							aria-label="Branch (Unit)"
							placeholder="All units"
							show-clear
							:show-open-button="false"
							:allow-create="false"
							:search-handler="hrSearch('Branch')"
							@update:model-value="onBranchChange"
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

			<nav class="list-status-tabs" aria-label="Status filters">
				<button
					v-for="tab in statusTabItems"
					:key="tab.value || '__all__'"
					type="button"
					class="list-status-tab"
					:class="{ 'list-status-tab--active': activeStatus === tab.value }"
					:aria-pressed="activeStatus === tab.value"
					@click="selectStatus(tab.value)"
				>
					<span v-if="tab.value" class="list-status-tab__dot" :class="tab.tone"></span>
					{{ tab.label }}
					<span class="list-status-tab__count">{{ tab.count }}</span>
				</button>
			</nav>
			<label class="list-status-select">
				<span>Status</span>
				<Select
					:model-value="activeStatus"
					:options="statusSelectOptions"
					option-label="label"
					option-value="value"
					placeholder="All statuses"
					aria-label="Status filter"
					fluid
					@update:model-value="selectStatus"
				/>
			</label>

			<div v-if="canBulkManage && selectedCount > 0" class="list-selection-bar" role="region" aria-label="Selected payroll processes">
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
						aria-controls="payroll-bulk-actions-menu"
						:loading="bulkBusy"
						:disabled="bulkBusy"
						@click="toggleActionsMenu"
					/>
					<Menu id="payroll-bulk-actions-menu" ref="actionsMenu" :model="bulkActionMenuItems" popup />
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

			<div v-if="error" class="list-load-error" role="alert">
				<span class="list-load-error__icon" aria-hidden="true"><i class="pi pi-exclamation-circle"></i></span>
				<div>
					<strong>Unable to load Payroll Processes</strong>
					<span>{{ error }}</span>
				</div>
				<Button label="Retry" icon="pi pi-refresh" severity="danger" outlined :loading="loading" @click="loadInitial" />
			</div>

			<div v-else ref="frame" class="list-table-frame">
				<div v-if="loading && !rows.length" class="list-loading erp-skeleton-table erp-skeleton-table--responsive" aria-label="Loading payroll processes">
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
					:sort-field="sortField"
					:sort-order="sortOrder"
					class="premium-list-table"
					lazy
					row-hover
					scrollable
					:pt="{ tableContainer: { tabindex: 0, role: 'region', 'aria-label': 'Payroll Processes records' } }"
					:table-style="{ minWidth: '960px' }"
					:row-class="rowClass"
					@sort="onTableSort"
					@row-click="onRowClick"
				>
					<Column v-if="canBulkManage" header-class="list-select-column" body-class="list-select-column">
						<template #header>
							<label class="list-select-hit" @click.stop>
								<input
									type="checkbox"
									class="list-select-checkbox"
									:checked="allSelected"
									:indeterminate.prop="someSelected"
									:disabled="!rows.length || bulkBusy"
									aria-label="Select all loaded payroll processes"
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
									:aria-label="`Select ${data.name}`"
									@change="toggleRowSelection(data.name, $event.target.checked)"
								/>
							</label>
						</template>
					</Column>
					<Column field="name" header="Process" sortable>
						<template #body="{ data }">
							<div class="list-document-cell">
								<strong :title="data.name">{{ data.name }}</strong>
							</div>
						</template>
					</Column>
					<Column field="status" header="Status">
						<template #body="{ data }">
							<span class="list-status-value">
								<DocumentStatusBadge :label="data.status || 'Draft'" :tone="payrollStatusTone(data.status)" />
							</span>
						</template>
					</Column>
					<Column field="from_date" header="Period" sortable>
						<template #body="{ data }">
							<span class="list-plain-value">{{ formatDate(data.from_date) }} → {{ formatDate(data.to_date) }}</span>
						</template>
					</Column>
					<Column field="branch" header="Unit">
						<template #body="{ data }">
							<span class="list-link-value" :title="data.branch || 'All units'">{{ data.branch || "All units" }}</span>
						</template>
					</Column>
					<Column field="employment_type" header="Employment Type">
						<template #body="{ data }">
							<span class="list-plain-value" :title="data.employment_type || 'All'">{{ data.employment_type || "All" }}</span>
						</template>
					</Column>
					<Column field="total_employees" header="Employees" sortable header-class="list-number-column" body-class="list-number-column">
						<template #body="{ data }">
							<span>{{ formatCount(data.total_employees) }}</span>
						</template>
					</Column>
					<Column field="issue_count" header="Issues" header-class="list-number-column" body-class="list-number-column">
						<template #body="{ data }">
							<span :class="Number(data.issue_count) > 0 ? 'payroll-list-issues--danger' : 'payroll-list-muted'">
								{{ formatCount(data.issue_count) }}
							</span>
						</template>
					</Column>
					<Column field="total_net" header="Total Net" sortable header-class="list-number-column" body-class="list-number-column">
						<template #body="{ data }">
							<strong class="payroll-list-net">{{ formatMoney(data.total_net) }}</strong>
						</template>
					</Column>
					<Column field="modified" header="Modified" sortable class="list-modified-column" header-class="list-number-column">
						<template #body="{ data }">
							<span class="list-modified-value" :title="modifiedTitle(data)">{{ modifiedLabel(data) }}</span>
						</template>
					</Column>
					<Column header="" class="list-chevron-column">
						<template #body="{ data }">
							<button
								type="button"
								class="list-row-open"
								:aria-label="`Open ${data.name}`"
								:title="`Open ${data.name}`"
								@click.stop="openProcess(data)"
							>
								<i class="pi pi-chevron-right list-row-chevron" aria-hidden="true"></i>
							</button>
						</template>
					</Column>
					<template #empty>
						<div class="list-empty erp-empty-state">
							<span class="list-empty__icon erp-empty-state__icon"><i class="pi pi-inbox" aria-hidden="true"></i></span>
							<strong>No payroll processes found</strong>
							<span>{{ hasActiveFilters ? "Try changing the search or filters." : "No payroll processes have been created yet." }}</span>
						</div>
					</template>
				</DataTable>

				<div v-if="rows.length" class="mobile-list-records" role="list" aria-label="Payroll Processes records">
					<article
						v-for="row in rows"
						:key="row.name"
						class="mobile-list-record mobile-list-record--clickable"
						:class="{ 'mobile-list-record--selected': selectedNames.has(row.name) }"
						role="listitem"
						@click="openProcess(row)"
					>
						<header class="mobile-list-record__header">
							<label v-if="canBulkManage" class="mobile-list-record__select" @click.stop>
								<input
									type="checkbox"
									class="list-select-checkbox"
									:checked="selectedNames.has(row.name)"
									:disabled="bulkBusy"
									:aria-label="`Select ${row.name}`"
									@change="toggleRowSelection(row.name, $event.target.checked)"
								/>
							</label>
							<div class="mobile-list-record__identity">
								<span class="mobile-list-record__doctype">Process</span>
								<div class="mobile-list-record__title">
									<strong>{{ row.name }}</strong>
									<DocumentStatusBadge :label="row.status || 'Draft'" :tone="payrollStatusTone(row.status)" />
								</div>
							</div>
							<span class="mobile-list-record__modified" :title="modifiedTitle(row)">{{ modifiedLabel(row) }}</span>
							<button type="button" class="mobile-list-record__open" :aria-label="`Open ${row.name}`" @click.stop="openProcess(row)">
								<i class="pi pi-chevron-right" aria-hidden="true"></i>
							</button>
						</header>
						<div class="mobile-list-record__facts">
							<div>
								<span>Period</span>
								<strong>{{ formatDate(row.from_date) }} → {{ formatDate(row.to_date) }}</strong>
							</div>
							<div>
								<span>Unit</span>
								<strong>{{ row.branch || "All units" }}<template v-if="row.employment_type"> · {{ row.employment_type }}</template></strong>
							</div>
							<div>
								<span>Employees</span>
								<strong>
									{{ formatCount(row.total_employees) }}
									<template v-if="Number(row.issue_count) > 0">
										· <span class="payroll-list-issues--danger">{{ formatCount(row.issue_count) }} {{ Number(row.issue_count) === 1 ? "issue" : "issues" }}</span>
									</template>
								</strong>
							</div>
							<div>
								<span>Total Net</span>
								<strong>{{ formatMoney(row.total_net) }}</strong>
							</div>
						</div>
					</article>
				</div>
				<div v-else-if="!loading" class="mobile-list-empty erp-empty-state">
					<span class="list-empty__icon erp-empty-state__icon"><i class="pi pi-inbox" aria-hidden="true"></i></span>
					<strong>No payroll processes found</strong>
					<span>{{ hasActiveFilters ? "Try changing the search or filters." : "No payroll processes have been created yet." }}</span>
				</div>
				<div ref="loadMoreSentinel" class="list-load-sentinel" aria-hidden="true" />
			</div>

			<div v-if="!error && rows.length" class="list-load-status" role="status" aria-live="polite">
				<span v-if="loadingMore" class="list-load-status__loading"><i class="pi pi-spin pi-spinner" aria-hidden="true"></i> Loading more…</span>
				<span v-else-if="loadMoreError" class="list-load-status__error">{{ loadMoreError }}</span>
				<span v-else-if="hasMore">Showing {{ rows.length }} of {{ totalDisplay }}</span>
				<span v-else>All {{ totalDisplay }} loaded</span>
				<Button
					v-if="hasMore && !loadingMore"
					class="list-load-more"
					:label="loadMoreError ? 'Retry' : 'Load more'"
					size="small"
					text
					@click="loadMore"
				/>
			</div>
		</section>

		<DocumentConfirmationDialog
			v-model:visible="confirmVisible"
			:title="confirmState.title"
			:message="confirmState.message"
			:confirm-label="confirmState.confirmLabel"
			cancel-label="Close"
			:confirm-icon="confirmState.confirmIcon"
			:severity="confirmState.severity"
			:busy="bulkBusy"
			@confirm="executeBulkAction"
		/>
	</DepartmentPage>
</template>

<script setup>
import Button from "primevue/button"
import Column from "primevue/column"
import DataTable from "primevue/datatable"
import InputText from "primevue/inputtext"
import Menu from "primevue/menu"
import Select from "primevue/select"
import { useToast } from "primevue/usetoast"
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"

import { getHrCapabilities } from "../../../api/hr.js"
import DepartmentPage from "../../../components/DepartmentPage.vue"
import LinkField from "../../../components/common/LinkField.vue"
import ListPageSkeleton from "../../../components/common/ListPageSkeleton.vue"
import WorkspaceLoadError from "../../../components/common/WorkspaceLoadError.vue"
import { listScrollStateKey, readListScrollState, saveListScrollState } from "../../../components/common/listScrollState.js"
import DocumentConfirmationDialog from "../../../components/documents/DocumentConfirmationDialog.vue"
import DocumentStatusBadge from "../../../components/documents/DocumentStatusBadge.vue"
import InlinePageNavigation from "../../../components/navigation/InlinePageNavigation.vue"
import { formatDate } from "../../../components/reports/reportUtils.js"
import { formatFullDateTime, prettyDate } from "../../../utils/prettyDate.js"
import {
	PAYROLL_DOCTYPE,
	cancelPayrollProcesses,
	deletePayrollProcesses,
	listPayrollProcesses,
	searchPayrollLink,
} from "./payrollApi.js"
import {
	MAX_PAGE_SIZE,
	PAGE_SIZE,
	SORT_OPTIONS,
	STATUS_TABS,
	buildListQuery,
	classifyBulkSelection,
	listFingerprint,
	mergeAppendedRows,
	payrollStatusTone,
} from "./payrollList.js"
import { formatMoney } from "./payrollRules.js"

const route = useRoute()
const router = useRouter()
const toast = useToast()

const checkingCapability = ref(true)
const capabilityError = ref("")
const capability = ref({})

const rows = ref([])
const total = ref(0)
const statusCounts = ref({})
const hasMore = ref(false)
const loading = ref(false)
const refreshing = ref(false)
const loadingMore = ref(false)
const error = ref("")
const loadMoreError = ref("")
const now = ref(new Date())

const search = ref("")
const appliedSearch = ref("")
const activeStatus = ref("")
const branch = ref("")
const sortField = ref("modified")
const sortOrder = ref(-1)
const mobileQuickFiltersOpen = ref(false)

const frame = ref(null)
const loadMoreSentinel = ref(null)
const actionsMenu = ref(null)

const selectedNames = ref(new Set())
const bulkBusy = ref(false)
const confirmVisible = ref(false)
const confirmState = ref({
	action: "",
	ids: [],
	title: "",
	message: "",
	confirmLabel: "Confirm",
	confirmIcon: "pi pi-check",
	severity: "danger",
})

let loadSequence = 0
let searchTimer = null
let loadMoreObserver = null
let targetRowLimit = PAGE_SIZE
let pendingScrollTop = null
let scrollRestored = false

const activeQuickFilterCount = computed(() => Number(Boolean(branch.value)))
const hasActiveFilters = computed(() =>
	Boolean(appliedSearch.value || activeStatus.value || activeQuickFilterCount.value),
)
const totalDisplay = computed(() => Math.max(total.value, rows.value.length))

const canBulkManage = computed(() => Boolean(capability.value.can_submit))
const bulkSelection = computed(() =>
	classifyBulkSelection(rows.value, selectedNames.value, {
		canCancel: canBulkManage.value,
		canDelete: canBulkManage.value,
	}),
)
const selectedCount = computed(() => bulkSelection.value.selectedRows.length)
const allSelected = computed(() => rows.value.length > 0 && selectedCount.value === rows.value.length)
const someSelected = computed(() => selectedCount.value > 0 && selectedCount.value < rows.value.length)

const bulkActionMenuItems = computed(() => {
	const totalSelected = selectedCount.value
	const cancelCount = bulkSelection.value.cancellableIds.length
	const deleteCount = bulkSelection.value.deletableIds.length
	return [
		{
			label: cancelCount > 0 && cancelCount < totalSelected ? `Cancel (${cancelCount})` : "Cancel",
			icon: "pi pi-times",
			disabled: cancelCount === 0 || bulkBusy.value,
			command: () => openBulkConfirm("cancel"),
		},
		{
			label: deleteCount > 0 && deleteCount < totalSelected ? `Delete (${deleteCount})` : "Delete",
			icon: "pi pi-trash",
			class: "payroll-bulk-menu-danger",
			disabled: deleteCount === 0 || bulkBusy.value,
			command: () => openBulkConfirm("delete"),
		},
	]
})

const statusTabItems = computed(() =>
	STATUS_TABS.map((tab) => {
		const isAll = tab === "All"
		const value = isAll ? "" : tab
		const count = isAll ? (statusCounts.value.__all__ ?? 0) : (statusCounts.value[tab] ?? 0)
		return { label: tab, value, count, tone: isAll ? "" : payrollStatusTone(tab) }
	}),
)

const statusSelectOptions = computed(() =>
	statusTabItems.value.map((tab) => ({ label: `${tab.label} (${tab.count})`, value: tab.value })),
)

function currentState() {
	return {
		search: appliedSearch.value,
		status: activeStatus.value,
		branch: branch.value,
		sortField: sortField.value,
		sortOrder: sortOrder.value,
	}
}

function scrollKey() {
	return listScrollStateKey(String(route.name || "hr-payroll-process-list"), PAYROLL_DOCTYPE)
}

function listScrollElement() {
	if (typeof document === "undefined") return null
	const container = frame.value?.querySelector?.(".p-datatable-table-container")
	if (container?.offsetParent && /auto|scroll/.test(window.getComputedStyle(container).overflowY) && container.scrollHeight > container.clientHeight) {
		return container
	}
	return document.scrollingElement
}

function saveScrollState() {
	if (!rows.value.length) return
	saveListScrollState(scrollKey(), {
		fingerprint: listFingerprint(currentState()),
		loadedCount: rows.value.length,
		scrollTop: listScrollElement()?.scrollTop || 0,
	})
}

function restoreScrollState() {
	if (scrollRestored) return
	scrollRestored = true
	const saved = readListScrollState(scrollKey(), listFingerprint(currentState()))
	if (!saved) return
	targetRowLimit = Math.max(PAGE_SIZE, saved.loadedCount)
	pendingScrollTop = saved.scrollTop
}

function applyPendingScroll() {
	if (pendingScrollTop === null) return
	const top = pendingScrollTop
	pendingScrollTop = null
	nextTick(() => {
		listScrollElement()?.scrollTo({ top, behavior: "instant" })
	})
}

function hrSearch(doctype) {
	return (text) => searchPayrollLink(doctype, text)
}

function formatCount(value) {
	const num = Number(value)
	return Number.isFinite(num) ? num.toLocaleString("en-IN") : "0"
}

function modifiedLabel(row) {
	return prettyDate(row?.modified, { now: now.value })
}

function modifiedTitle(row) {
	const timestamp = formatFullDateTime(row?.modified)
	return timestamp ? `Last updated ${prettyDate(row.modified, { now: now.value, mini: false })} · ${timestamp}` : ""
}

async function fetchInitialPages(sequence, desiredCount) {
	const state = currentState()
	const firstPageSize = Math.min(MAX_PAGE_SIZE, Math.max(PAGE_SIZE, desiredCount))
	const first = await listPayrollProcesses(buildListQuery(state, { start: 0, pageLength: firstPageSize, includeCounts: true }))
	if (sequence !== loadSequence) return null

	let collected = Array.isArray(first?.rows) ? first.rows : []
	let more = Boolean(first?.has_more)
	const counts = first?.status_counts && typeof first.status_counts === "object" ? first.status_counts : {}
	const totalCount = typeof first?.total === "number" ? first.total : collected.length

	while (more && collected.length < desiredCount) {
		const nextSize = Math.min(MAX_PAGE_SIZE, desiredCount - collected.length)
		const next = await listPayrollProcesses(buildListQuery(state, { start: collected.length, pageLength: nextSize, includeCounts: false }))
		if (sequence !== loadSequence) return null
		const incoming = Array.isArray(next?.rows) ? next.rows : []
		collected = mergeAppendedRows(collected, incoming)
		more = Boolean(next?.has_more) && incoming.length > 0
	}

	return { rows: collected, total: totalCount, statusCounts: counts, hasMore: more }
}

async function loadInitial({ silent = false } = {}) {
	const sequence = ++loadSequence
	if (silent) refreshing.value = true
	else loading.value = true
	error.value = ""
	loadMoreError.value = ""
	try {
		const result = await fetchInitialPages(sequence, targetRowLimit)
		if (!result || sequence !== loadSequence) return
		rows.value = result.rows
		total.value = result.total
		statusCounts.value = result.statusCounts
		hasMore.value = result.hasMore
		targetRowLimit = Math.max(PAGE_SIZE, result.rows.length)
		now.value = new Date()
	} catch (reason) {
		if (sequence !== loadSequence) return
		error.value = reason?.message || "Unable to load payroll processes."
		if (!silent) {
			rows.value = []
			total.value = 0
			hasMore.value = false
		}
	} finally {
		if (sequence === loadSequence) {
			loading.value = false
			refreshing.value = false
		}
	}
	if (sequence === loadSequence) applyPendingScroll()
}

async function loadMore() {
	if (loading.value || loadingMore.value || !hasMore.value) return
	const sequence = loadSequence
	loadingMore.value = true
	loadMoreError.value = ""
	try {
		const result = await listPayrollProcesses(
			buildListQuery(currentState(), { start: rows.value.length, pageLength: PAGE_SIZE, includeCounts: false }),
		)
		if (sequence !== loadSequence) return
		const incoming = Array.isArray(result?.rows) ? result.rows : []
		rows.value = mergeAppendedRows(rows.value, incoming)
		hasMore.value = Boolean(result?.has_more) && incoming.length > 0
		if (!hasMore.value) total.value = rows.value.length
		else total.value = Math.max(total.value, rows.value.length)
		targetRowLimit = Math.max(PAGE_SIZE, rows.value.length)
	} catch (reason) {
		if (sequence === loadSequence) loadMoreError.value = reason?.message || "Unable to load more payroll processes."
	} finally {
		if (sequence === loadSequence) loadingMore.value = false
	}
}

function resetAndReload() {
	targetRowLimit = PAGE_SIZE
	pendingScrollTop = 0
	loadInitial()
}

function applySearchNow() {
	if (searchTimer) {
		clearTimeout(searchTimer)
		searchTimer = null
	}
	const trimmed = search.value.trim()
	if (appliedSearch.value === trimmed) return
	appliedSearch.value = trimmed
	resetAndReload()
}

function selectStatus(value) {
	const next = value || ""
	if (activeStatus.value === next) return
	activeStatus.value = next
	resetAndReload()
}

function changeSortField(field) {
	sortField.value = field || "modified"
	resetAndReload()
}

function toggleSortOrder() {
	sortOrder.value = sortOrder.value === 1 ? -1 : 1
	resetAndReload()
}

function onTableSort(event) {
	sortField.value = event.sortField || "modified"
	sortOrder.value = event.sortOrder || -1
	resetAndReload()
}

function onBranchChange(value) {
	const next = value || ""
	if (branch.value === next) return
	branch.value = next
	resetAndReload()
}

function clearFilters() {
	if (searchTimer) {
		clearTimeout(searchTimer)
		searchTimer = null
	}
	search.value = ""
	appliedSearch.value = ""
	activeStatus.value = ""
	branch.value = ""
	resetAndReload()
}

function refresh() {
	loadInitial({ silent: rows.value.length > 0 })
}

function rowClass(data) {
	return selectedNames.value.has(data.name)
		? "premium-list-row premium-list-row--clickable premium-list-row--selected"
		: "premium-list-row premium-list-row--clickable"
}

function toggleRowSelection(name, checked) {
	const next = new Set(selectedNames.value)
	if (checked) next.add(name)
	else next.delete(name)
	selectedNames.value = next
}

function toggleSelectAll(checked) {
	if (!checked) {
		selectedNames.value = new Set()
		return
	}
	selectedNames.value = new Set(rows.value.map((row) => row.name))
}

function clearSelection() {
	if (selectedNames.value.size) selectedNames.value = new Set()
}

function toggleActionsMenu(event) {
	actionsMenu.value?.toggle(event)
}

function pluralProcess(count) {
	return count === 1 ? "process" : "processes"
}

function openBulkConfirm(action) {
	const isCancel = action === "cancel"
	const ids = isCancel ? [...bulkSelection.value.cancellableIds] : [...bulkSelection.value.deletableIds]
	if (!ids.length) return
	const count = ids.length
	const skipped = selectedCount.value - count
	const skipNote = skipped > 0
		? ` ${skipped} ${isCancel ? "non-submitted" : "submitted"} ${pluralProcess(skipped)} will be skipped.`
		: ""
	confirmState.value = isCancel
		? {
			action: "cancel",
			ids,
			title: `Cancel ${count} payroll ${pluralProcess(count)}?`,
			message: `Cancel ${count} selected payroll ${pluralProcess(count)}.${skipNote}`,
			confirmLabel: `Cancel ${count}`,
			confirmIcon: "pi pi-times",
			severity: "danger",
		}
		: {
			action: "delete",
			ids,
			title: `Delete ${count} payroll ${pluralProcess(count)}?`,
			message: `Delete ${count} selected payroll ${pluralProcess(count)} permanently.${skipNote}`,
			confirmLabel: `Delete ${count}`,
			confirmIcon: "pi pi-trash",
			severity: "danger",
		}
	confirmVisible.value = true
}

async function executeBulkAction() {
	const { action, ids } = confirmState.value
	if (!ids.length || bulkBusy.value) return
	const isCancel = action === "cancel"
	bulkBusy.value = true
	try {
		const result = isCancel
			? await cancelPayrollProcesses(ids)
			: await deletePayrollProcesses(ids)
		const completed = Array.isArray(isCancel ? result?.cancelled : result?.deleted)
			? (isCancel ? result.cancelled : result.deleted).length
			: 0
		const skipped = Array.isArray(result?.skipped) ? result.skipped : []
		const detail = skipped.length
			? skipped.slice(0, 3).map((item) => `${item.name}: ${item.reason}`).join(" · ")
				+ (skipped.length > 3 ? ` +${skipped.length - 3} more` : "")
			: ""
		if (completed > 0 && !skipped.length) {
			toast.add({
				severity: "success",
				summary: `${isCancel ? "Cancelled" : "Deleted"} ${completed} payroll ${pluralProcess(completed)}`,
				life: 4000,
			})
		} else if (completed > 0) {
			toast.add({
				severity: "warn",
				summary: `${isCancel ? "Cancelled" : "Deleted"} ${completed} · ${skipped.length} skipped`,
				detail,
				life: 6000,
			})
		} else {
			toast.add({
				severity: "warn",
				summary: `No payroll processes were ${isCancel ? "cancelled" : "deleted"}`,
				detail,
				life: 6000,
			})
		}
		confirmVisible.value = false
		clearSelection()
		await loadInitial({ silent: rows.value.length > 0 })
	} catch (reason) {
		toast.add({
			severity: "error",
			summary: `Unable to ${isCancel ? "cancel" : "delete"} payroll processes`,
			detail: reason?.message || "",
			life: 6000,
		})
	} finally {
		bulkBusy.value = false
	}
}

function openProcess(row) {
	if (!row?.name) return
	saveScrollState()
	router.push({ name: "hr-payroll-process-doc", params: { processId: row.name } })
}

function onRowClick(event) {
	const target = event?.originalEvent?.target
	if (target?.closest?.("button, a, input, textarea, select, label, .list-select-hit")) return
	openProcess(event.data)
}

function observeLoadMoreTriggers() {
	loadMoreObserver?.disconnect()
	if (typeof IntersectionObserver === "undefined" || !hasMore.value) return
	loadMoreObserver ??= new IntersectionObserver(
		(entries) => {
			if (entries.some((entry) => entry.isIntersecting) && !loadMoreError.value) loadMore()
		},
		{ rootMargin: "0px 0px 240px 0px" },
	)
	const tableRows = frame.value?.querySelectorAll?.(".p-datatable-tbody > tr") || []
	const cards = frame.value?.querySelectorAll?.(".mobile-list-record") || []
	const targets = [
		tableRows[Math.max(0, tableRows.length - 10)],
		cards[Math.max(0, cards.length - 3)],
		loadMoreSentinel.value,
	]
	for (const target of targets) {
		if (target) loadMoreObserver.observe(target)
	}
}

watch(search, () => {
	if (searchTimer) clearTimeout(searchTimer)
	searchTimer = setTimeout(() => {
		searchTimer = null
		applySearchNow()
	}, 300)
})

watch(rows, (currentRows) => {
	if (!selectedNames.value.size) return
	const visible = new Set(currentRows.map((row) => row.name))
	let changed = false
	const next = new Set()
	for (const name of selectedNames.value) {
		if (visible.has(name)) next.add(name)
		else changed = true
	}
	if (changed) selectedNames.value = next
})

watch(() => [rows.value.length, hasMore.value, loading.value, loadingMore.value], observeLoadMoreTriggers, { flush: "post" })

async function init() {
	checkingCapability.value = true
	capabilityError.value = ""
	try {
		capability.value = (await getHrCapabilities())?.sections?.payroll_process || {}
	} catch (reason) {
		capability.value = {}
		capabilityError.value = reason?.message || "Unable to load Payroll Processes."
	} finally {
		checkingCapability.value = false
	}
	if (capability.value.can_read) {
		restoreScrollState()
		await loadInitial()
	}
}

onMounted(init)

onBeforeUnmount(() => {
	saveScrollState()
	loadSequence += 1
	loadMoreObserver?.disconnect()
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
	--erp-table-row-height: 36px;
	--erp-table-cell-pad-y: 6px;

	display: grid;
	gap: 12px;
	width: 100%;
	background: transparent;
}

.list-page-head {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 16px;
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
	width: min(240px, 20vw);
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

.list-sort-group {
	display: inline-flex;
	flex: 0 0 auto;
	height: var(--erp-control-height);
	overflow: hidden;
	background: var(--erp-surface);
	border: 1px solid var(--erp-border);
	border-radius: var(--erp-control-radius);
}

.list-sort-group:hover,
.list-sort-group:focus-within {
	border-color: var(--erp-accent-border);
}

.list-sort-field {
	min-width: 9.5rem;
	height: 100%;
	background: transparent;
	border: 0;
	border-radius: 0;
	box-shadow: none;
}

.list-sort-field :deep(.p-select-label) {
	color: var(--erp-text-secondary);
	font-size: var(--erp-font-size-table);
	font-weight: 600;
}

.list-toolbar__secondary :deep(.p-button[aria-label^="Sort "]),
.list-toolbar__secondary :deep(.p-button[aria-label="Refresh"]) {
	width: var(--erp-control-height);
	padding: 0;
	flex: 0 0 auto;
}

.list-sort-group :deep(.p-button[aria-label^="Sort "]),
.list-sort-group :deep(.p-button[aria-label^="Sort "]:not(:disabled):hover) {
	width: calc(var(--erp-control-height) - 2px);
	height: 100%;
	min-height: 0;
	border: 0;
	border-left: 1px solid var(--erp-border);
	border-radius: 0;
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

.quick-filter-field :deep(.p-inputtext),
.quick-filter-field :deep(.p-select),
.quick-filter-field :deep(.p-autocomplete-input) {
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
.list-status-tab__dot.info { background: var(--erp-info); }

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
	width: 28px;
	height: 28px;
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

:global(.payroll-bulk-menu-danger:not(.p-disabled) .p-menu-item-link),
:global(.payroll-bulk-menu-danger:not(.p-disabled) .p-menu-item-icon) {
	color: var(--erp-danger);
}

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

.mobile-list-records,
.mobile-list-empty {
	display: none;
}

.list-load-sentinel {
	height: 1px;
}

:deep(.premium-list-table .p-datatable-table) {
	border-collapse: separate;
	border-spacing: 0;
}

:deep(.premium-list-table .p-datatable-thead > tr > th) {
	position: sticky;
	top: 0;
	z-index: var(--erp-layer-sticky);
	padding: var(--erp-table-cell-pad-y) var(--erp-table-cell-pad-x);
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
	padding: var(--erp-table-cell-pad-y) var(--erp-table-cell-pad-x);
	color: var(--erp-text-secondary);
	font-size: var(--erp-font-size-table);
	font-variant-numeric: tabular-nums;
	border: 0;
	border-bottom: 1px solid var(--erp-border-subtle);
	transition: background var(--erp-transition-fast), box-shadow var(--erp-transition-base);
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

.list-document-cell {
	display: flex;
	align-items: center;
}

.list-document-cell strong {
	display: block;
	overflow: hidden;
	max-width: min(26vw, 280px);
	color: var(--erp-accent-ink);
	font-family: var(--erp-font-family-mono);
	font-size: var(--erp-font-size-table);
	font-weight: 600;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.list-link-value,
.list-plain-value {
	display: block;
	overflow: hidden;
	max-width: min(30vw, 340px);
	text-overflow: ellipsis;
	white-space: nowrap;
}

.list-link-value {
	color: var(--erp-text-secondary);
	font-weight: 500;
}

.list-status-value {
	display: inline-flex;
	max-width: 100%;
}

.payroll-list-issues--danger {
	color: var(--erp-danger);
	font-weight: 600;
}

.payroll-list-muted {
	color: var(--erp-text-muted);
}

.payroll-list-net {
	color: var(--erp-text);
	font-weight: 600;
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

.list-modified-column {
	width: 72px;
	text-align: right;
}

.list-modified-value,
.mobile-list-record__modified {
	color: var(--erp-text-muted);
	font-size: 0.8125rem;
	font-variant-numeric: tabular-nums;
	white-space: nowrap;
}

.list-row-open {
	display: grid;
	width: 28px;
	height: 28px;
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
	min-height: 34px;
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

.list-load-status__loading {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	color: var(--erp-text-secondary);
}

.list-load-status__error {
	color: var(--erp-danger);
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
		gap: 14px;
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
	.list-table-frame {
		overflow: visible;
	}

	.list-status-tabs {
		display: none;
	}

	.list-status-select {
		display: grid;
		width: 100%;
	}

	:deep(.premium-list-table) {
		display: none;
	}

	.mobile-list-records,
	.mobile-list-empty {
		display: grid;
	}

	.mobile-list-record {
		display: grid;
		gap: 10px;
		min-width: 0;
		padding: 12px;
		background: var(--erp-surface);
		border-bottom: 1px solid var(--erp-border-subtle);
	}

	.mobile-list-record--clickable {
		cursor: pointer;
	}

	.mobile-list-record--selected {
		background: color-mix(in srgb, var(--erp-accent-soft) 60%, var(--erp-surface));
		box-shadow: inset 3px 0 0 var(--erp-accent);
	}

	.mobile-list-record:last-child {
		border-bottom: 0;
	}

	.mobile-list-record > header {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr) auto auto;
		align-items: center;
		gap: 10px;
	}

	.mobile-list-record__select {
		display: inline-grid;
		width: 36px;
		height: 36px;
		margin-left: -6px;
		place-items: center;
		cursor: pointer;
	}

	.mobile-list-record__open {
		display: inline-grid;
		width: 44px;
		height: 44px;
		padding: 0;
		border: 0;
		border-radius: var(--erp-control-radius);
		background: transparent;
		color: var(--erp-text-muted);
		cursor: pointer;
		place-items: center;
	}

	.mobile-list-record__identity,
	.mobile-list-record__facts > div {
		display: grid;
		min-width: 0;
		gap: 2px;
	}

	.mobile-list-record__identity > span:first-child,
	.mobile-list-record__facts > div > span:first-child {
		color: var(--erp-text-muted);
		font-size: var(--erp-font-size-min);
		font-weight: 600;
		letter-spacing: .03em;
		text-transform: uppercase;
	}

	.mobile-list-record__title {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		min-width: 0;
		gap: 4px 8px;
	}

	.mobile-list-record__identity strong {
		color: var(--erp-accent-ink);
		font-size: var(--erp-font-size-body);
		font-weight: 600;
	}

	.mobile-list-record__facts {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 8px;
	}

	.mobile-list-record__facts strong {
		overflow: hidden;
		color: var(--erp-text);
		font-size: var(--erp-font-size-table);
		font-weight: 600;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.mobile-list-empty {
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

	.list-sort-group {
		flex: 1;
		height: 44px;
	}

	.list-sort-field {
		flex: 1;
	}

	.list-toolbar__secondary :deep(.p-button) {
		min-height: 44px;
		width: 44px;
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

@media (max-width: 600px) {
	.quick-filters__grid {
		grid-template-columns: 1fr;
	}

	.mobile-list-record__facts {
		grid-template-columns: 1fr;
	}
}
</style>

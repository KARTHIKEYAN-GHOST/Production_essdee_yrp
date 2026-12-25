<template>
	<DepartmentPage :title="pageTitle" :back-to="backTo" :back-label="backLabel" :show-title="false" flat full-width inline-navigation>
		<ListPageSkeleton v-if="initialLoading" />
		<WorkspaceLoadError
			v-else-if="loadError && !rows.length && !initialized"
			:message="loadError"
			:loading="initialLoading"
			@retry="init"
		/>

		<section v-else class="common-list-view work-entry-list-view">
			<header class="list-page-head erp-page-header">
				<div class="list-title-block">
					<div class="list-title-line">
						<InlinePageNavigation />
						<div class="we-title-with-role">
							<h1>{{ pageTitle }}</h1>
							<span v-if="context.role_label" class="we-role-pill">{{ context.role_label }}</span>
						</div>
					</div>
				</div>
				<div class="list-toolbar__actions erp-page-header__actions">
					<span class="list-search">
						<i class="pi pi-search" aria-hidden="true" />
						<InputText
							v-model="search"
							placeholder="Search entry, employee, item, lot…"
							aria-label="Search work entries"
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
							@click="loadEntries({ silent: rows.length > 0 })"
						/>
					</div>
					<div class="list-toolbar__primary">
						<Button
							label="New Entry"
							icon="pi pi-plus"
							class="list-primary-action"
							@click="onNewEntry"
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
				<span><i class="pi pi-sliders-h" aria-hidden="true" /> Quick filters</span>
				<span v-if="activeQuickFilterCount" class="mobile-quick-filter-toggle__count">{{ activeQuickFilterCount }}</span>
				<i class="pi" :class="mobileQuickFiltersOpen ? 'pi-chevron-up' : 'pi-chevron-down'" aria-hidden="true" />
			</button>

			<section class="quick-filters list-quick-filters" :class="{ 'list-quick-filters--open': mobileQuickFiltersOpen }">
				<div class="quick-filters__grid">
					<div class="quick-filter-field">
						<label for="we-filter-from">From Date</label>
						<DateField
							input-id="we-filter-from"
							v-model="fromDate"
							aria-label="From Date"
							placeholder="DD-MM-YYYY"
							show-clear
							:invalid="invalidDateRange"
							@change="onDateRangeChange"
						/>
					</div>
					<div class="quick-filter-field">
						<label for="we-filter-to">To Date</label>
						<DateField
							input-id="we-filter-to"
							v-model="toDate"
							aria-label="To Date"
							placeholder="DD-MM-YYYY"
							show-clear
							:invalid="invalidDateRange"
							@change="onDateRangeChange"
						/>
					</div>
					<div v-if="!isCuttingScope" class="quick-filter-field">
						<label for="we-filter-op">Operation</label>
						<Select
							input-id="we-filter-op"
							v-model="operationFilter"
							:options="operationOptions"
							option-label="label"
							option-value="value"
							placeholder="All operations"
							aria-label="Operation"
							fluid
							@change="loadEntries()"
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

			<Message v-if="invalidDateRange" severity="error" :closable="false">
				From date cannot be after To date.
			</Message>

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

			<div v-if="selectedCount > 0" class="list-selection-bar" role="region" aria-label="Selected work entries">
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
						aria-controls="we-bulk-actions-menu"
						:loading="bulkBusy"
						:disabled="bulkBusy"
						@click="toggleActionsMenu"
					/>
					<Menu id="we-bulk-actions-menu" ref="actionsMenu" :model="bulkActionMenuItems" popup />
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
					<strong>Unable to load Work Entries</strong>
					<span>{{ loadError }}</span>
				</div>
				<Button label="Retry" icon="pi pi-refresh" severity="danger" outlined :loading="loading" @click="loadEntries()" />
			</div>

			<div v-else class="list-table-frame">
				<div v-if="loading && !rows.length" class="list-loading erp-skeleton-table erp-skeleton-table--responsive" aria-label="Loading work entries">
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
					:pt="{ tableContainer: { tabindex: 0, role: 'region', 'aria-label': 'Work Entry records' } }"
					:table-style="{ minWidth: '920px' }"
					:row-class="rowClass"
					@row-click="onRowClick"
				>
					<Column header-class="list-select-column" body-class="list-select-column">
						<template #header>
							<label class="list-select-hit" @click.stop>
								<input
									type="checkbox"
									class="list-select-checkbox"
									:checked="allSelected"
									:indeterminate.prop="someSelected"
									:disabled="!rows.length || bulkBusy"
									aria-label="Select all loaded work entries"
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

					<Column field="name" header="Entry">
						<template #body="{ data }">
							<div class="list-document-cell">
								<strong :title="data.name">{{ data.name }}</strong>
							</div>
						</template>
					</Column>

					<Column field="date" header="Date">
						<template #body="{ data }">
							<span class="list-plain-value">{{ formatDdmmyyyy(data.date || data.posting_date) }}</span>
						</template>
					</Column>

					<Column field="employee" header="Employee">
						<template #body="{ data }">
							<div class="we-emp-inline" :title="[entryWhoLabel(data), entryWhoSub(data)].filter(Boolean).join(' · ')">
								<span class="we-emp-name">{{ entryWhoLabel(data) }}</span>
								<span v-if="data.employee && data.employee_name" class="we-emp-id">{{ data.employee }}</span>
							</div>
						</template>
					</Column>

					<Column field="lots_summary" header="Lot">
						<template #body="{ data }">
							<span class="list-link-value list-link-value--lot" :title="data.lots_summary || ''">{{ data.lots_summary || "—" }}</span>
						</template>
					</Column>

					<Column field="items_summary" header="Item">
						<template #body="{ data }">
							<span class="list-plain-value" :title="data.items_summary || ''">{{ data.items_summary || "—" }}</span>
						</template>
					</Column>

					<Column field="operations_summary" header="Operations">
						<template #body="{ data }">
							<span class="list-plain-value" :title="entryOpsLabel(data)">{{ entryOpsLabel(data) }}</span>
						</template>
					</Column>

					<Column field="total_qty" header="Total Qty" header-class="list-number-column" body-class="list-number-column">
						<template #body="{ data }">
							<span>{{ entryQtyDisplay(data) }}</span>
						</template>
					</Column>

					<Column field="total_amount" header="Total Value" header-class="list-number-column" body-class="list-number-column">
						<template #body="{ data }">
							<strong class="we-amount-value">{{ formatCurrency(data.total_amount) }}</strong>
						</template>
					</Column>

					<Column field="status" header="Status">
						<template #body="{ data }">
							<span class="list-status-value">
								<DocumentStatusBadge
									:label="workEntryStatusLabel(data)"
									:tone="workEntryStatusTone(data.status, data.docstatus)"
								/>
							</span>
						</template>
					</Column>

					<Column header="" class="list-chevron-column">
						<template #body="{ data }">
							<button
								type="button"
								class="list-row-open"
								:aria-label="`Open ${data.name}`"
								:title="`Open ${data.name}`"
								@click.stop="openEntry(data)"
							>
								<i class="pi pi-chevron-right list-row-chevron" aria-hidden="true" />
							</button>
						</template>
					</Column>

					<template #empty>
						<div class="list-empty erp-empty-state">
							<span class="list-empty__icon erp-empty-state__icon"><i class="pi pi-inbox" aria-hidden="true" /></span>
							<strong>No work entries found</strong>
							<span>{{ hasActiveFilters ? "Try changing the search or filters." : "No work entries have been created yet." }}</span>
						</div>
					</template>
				</DataTable>

				<!-- Mobile Cards (<= 640px) -->
				<div v-if="rows.length" class="we-mobile-cards" role="list" aria-label="Work Entry records">
					<article
						v-for="row in rows"
						:key="row.name"
						class="we-mobile-card"
						:class="{ 'we-mobile-card--selected': selectedNames.has(row.name) }"
						role="listitem"
						@click="openEntry(row)"
					>
						<header class="we-mobile-card__top">
							<label class="we-mobile-card__select" @click.stop>
								<input
									type="checkbox"
									class="list-select-checkbox"
									:checked="selectedNames.has(row.name)"
									:disabled="bulkBusy"
									:aria-label="`Select ${row.name}`"
									@change="toggleRowSelection(row.name, $event.target.checked)"
								/>
							</label>
							<div class="we-mobile-card__id">
								<strong>{{ row.name }}</strong>
								<span>{{ formatDdmmyyyy(row.date || row.posting_date) }}</span>
							</div>
							<DocumentStatusBadge
								:label="workEntryStatusLabel(row)"
								:tone="workEntryStatusTone(row.status, row.docstatus)"
							/>
						</header>

						<div class="we-mobile-card__who">
							<strong class="we-emp-name">{{ entryWhoLabel(row) }}</strong>
							<span class="we-emp-id">{{ entryWhoSub(row) }}</span>
							<span class="we-mobile-card__dot">·</span>
							<span>{{ entryOpsLabel(row) }}</span>
						</div>

						<div v-if="row.items_summary || row.lots_summary" class="we-mobile-card__items">
							<div>{{ row.items_summary || "—" }}</div>
							<span v-if="row.lots_summary">{{ row.lots_summary }}</span>
						</div>

						<div class="we-mobile-card__nums">
							<span>{{ entryQtyDisplay(row) }}</span>
							<strong>{{ formatCurrency(row.total_amount) }}</strong>
						</div>
					</article>
				</div>
				<div v-else-if="!loading" class="we-mobile-empty erp-empty-state">
					<span class="list-empty__icon erp-empty-state__icon"><i class="pi pi-inbox" aria-hidden="true" /></span>
					<strong>No work entries found</strong>
					<span>{{ hasActiveFilters ? "Try changing the search or filters." : "No work entries have been created yet." }}</span>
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

		<WorkEntryPrintDialog
			v-model:visible="printVisible"
			:entries="printEntries"
			:loading="printLoading"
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
import Message from "primevue/message"
import Select from "primevue/select"
import { useToast } from "primevue/usetoast"
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"

import DepartmentPage from "../../components/DepartmentPage.vue"
import DateField from "../../components/common/DateField.vue"
import ListPageSkeleton from "../../components/common/ListPageSkeleton.vue"
import WorkspaceLoadError from "../../components/common/WorkspaceLoadError.vue"
import DocumentStatusBadge from "../../components/documents/DocumentStatusBadge.vue"
import InlinePageNavigation from "../../components/navigation/InlinePageNavigation.vue"
import WorkEntryConfirmDialog from "./WorkEntryConfirmDialog.vue"
import WorkEntryPrintDialog from "./WorkEntryPrintDialog.vue"
import {
	bulkCancelWorkEntries,
	bulkDeleteWorkEntries,
	bulkSubmitWorkEntries,
	getPrintEntries,
	getWorkEntry,
	getWorkEntryContext,
	listWorkEntries,
} from "./workEntryApi.js"
import {
	MANUAL_OPERATIONS,
	PAGE_SIZE,
	WORK_ENTRY_STATUS_TABS,
	classifyWorkEntryBulkSelection,
	formatCurrency,
	formatDdmmyyyy,
	formatQty,
	mergeUniqueRows,
	saveWorkEntryNavSequence,
	toNumber,
	workEntryStatusLabel,
	workEntryStatusTone,
} from "./workEntryUtils.js"

const props = defineProps({
	departmentScope: { type: String, default: "finishing" },
})

const router = useRouter()
const route = useRoute()
const toast = useToast()

const initialLoading = ref(true)
const initialized = ref(false)
const context = ref({})

const rows = ref([])
const total = ref(0)
const statusCounts = ref({})
const serverKpis = ref(null)
const hasMore = ref(false)
const loading = ref(false)
const loadingMore = ref(false)
const loadError = ref("")

const search = ref("")
const appliedSearch = ref("")
const fromDate = ref("")
const toDate = ref("")
const operationFilter = ref("")
const statusFilter = ref("")
const mobileQuickFiltersOpen = ref(false)

const selectedNames = ref(new Set())
const actionsMenu = ref(null)
const bulkBusy = ref(false)

const printVisible = ref(false)
const printLoading = ref(false)
const printEntries = ref([])

const confirmVisible = ref(false)
const confirmState = ref({
	action: "",
	ids: [],
	title: "",
	message: "",
	confirmLabel: "Confirm",
	severity: "primary",
})

let loadSeq = 0
let searchTimer = null

const isCuttingScope = computed(() => props.departmentScope === "cutting")
const pageTitle = computed(() => (isCuttingScope.value ? "Cutting Work Entry" : "Finishing Work Entry"))
const backTo = computed(() => (isCuttingScope.value ? "/cutting" : "/finishing"))
const backLabel = computed(() => (isCuttingScope.value ? "Cutting" : "Finishing"))
const newRouteName = computed(() => (isCuttingScope.value ? "cutting-work-entry-new" : "finishing-work-entry-new"))
const docRouteName = computed(() => (isCuttingScope.value ? "cutting-work-entry-doc" : "finishing-work-entry-doc"))
const cuttingRouteName = "cutting-work-entry-new"

const allowedOperations = computed(() => {
	if (context.value?.allowed_operations?.length) return context.value.allowed_operations
	return isCuttingScope.value ? ["Cutting"] : MANUAL_OPERATIONS
})
const operationOptions = computed(() => [
	{ label: "All operations", value: "" },
	...allowedOperations.value.map((op) => ({ label: op, value: op })),
])

const canCancelEntries = computed(() => Boolean(context.value?.can_cancel_entries ?? context.value?.is_manager))
const canDeleteEntries = computed(() => Boolean(context.value?.can_delete_entries ?? context.value?.is_manager))
const invalidDateRange = computed(() => Boolean(fromDate.value && toDate.value && fromDate.value > toDate.value))

const activeQuickFilterCount = computed(() =>
	Number(Boolean(fromDate.value))
	+ Number(Boolean(toDate.value))
	+ Number(!isCuttingScope.value && Boolean(operationFilter.value)),
)
const hasActiveFilters = computed(() =>
	Boolean(appliedSearch.value || statusFilter.value || activeQuickFilterCount.value),
)

const kpiSummary = computed(() => {
	if (serverKpis.value && typeof serverKpis.value === "object") {
		return {
			count: serverKpis.value.live_count ?? serverKpis.value.count ?? serverKpis.value.entries_in_range ?? 0,
			qtyByUom: serverKpis.value.total_qty_by_uom || serverKpis.value.qty_by_uom || (serverKpis.value.total_qty != null ? formatQty(serverKpis.value.total_qty) : "0"),
			totalAmount: toNumber(serverKpis.value.total_amount ?? serverKpis.value.total_value),
			draftCount: serverKpis.value.draft_count ?? statusCountFor("Draft"),
		}
	}
	const live = rows.value.filter((r) => workEntryStatusLabel(r) !== "Cancelled")
	const totalQty = live.reduce((s, r) => s + toNumber(r.total_qty), 0)
	const totalAmount = live.reduce((s, r) => s + toNumber(r.total_amount), 0)
	const draftCount = rows.value.filter((r) => workEntryStatusLabel(r) === "Draft").length
	return {
		count: live.length,
		qtyByUom: totalQty ? `${formatQty(totalQty)} Pcs` : "0",
		totalAmount,
		draftCount,
	}
})

const statusTabItems = computed(() =>
	WORK_ENTRY_STATUS_TABS.map((tab) => {
		const isAll = tab === "All"
		const value = isAll ? "" : tab
		return {
			label: tab,
			value,
			count: statusCountFor(tab),
			tone: isAll ? "" : workEntryStatusTone(tab),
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
	classifyWorkEntryBulkSelection(rows.value, selectedNames.value, {
		canSubmit: true,
		canCancel: canCancelEntries.value,
		canDelete: canDeleteEntries.value,
	}),
)
const selectedCount = computed(() => bulkSelection.value.selectedRows.length)
const allSelected = computed(() => rows.value.length > 0 && selectedCount.value === rows.value.length)
const someSelected = computed(() => selectedCount.value > 0 && selectedCount.value < rows.value.length)

const bulkActionMenuItems = computed(() => {
	const submitCount = bulkSelection.value.submittableIds.length
	const cancelCount = bulkSelection.value.cancellableIds.length
	const deleteCount = bulkSelection.value.deletableIds.length
	const items = [
		{
			label: `Submit${countTag(submitCount)}`,
			icon: "pi pi-check",
			disabled: !submitCount || bulkBusy.value,
			command: () => openBulkConfirm("submit"),
		},
	]
	if (canCancelEntries.value) {
		items.push({
			label: `Cancel${countTag(cancelCount)}`,
			icon: "pi pi-times",
			class: "we-bulk-menu-danger",
			disabled: !cancelCount || bulkBusy.value,
			command: () => openBulkConfirm("cancel"),
		})
	}
	if (canDeleteEntries.value) {
		items.push({
			label: `Delete${countTag(deleteCount)}`,
			icon: "pi pi-trash",
			class: "we-bulk-menu-danger",
			disabled: !deleteCount || bulkBusy.value,
			command: () => openBulkConfirm("delete"),
		})
	}
	items.push({
		label: "Print",
		icon: "pi pi-print",
		disabled: !selectedCount.value || bulkBusy.value,
		command: () => openBulkPrint(),
	})
	return items
})

function statusCountFor(label) {
	if (label === "All") {
		return statusCounts.value.__all__ ?? statusCounts.value.All ?? total.value ?? rows.value.length
	}
	return statusCounts.value[label] ?? 0
}

function countTag(n) {
	return n > 0 && n < selectedCount.value ? ` (${n})` : ""
}

function entryWhoLabel(row) {
	if (row.employee_name) return row.employee_name
	if (row.employee) return row.employee
	if (row.entry_type === "Cutting") return "Manual cutting"
	return "—"
}

function entryWhoSub(row) {
	const parts = []
	if (row.employee && row.employee_name) parts.push(row.employee)
	const desig = row.employee_designation || row.designation
	if (desig) parts.push(desig)
	if (parts.length) return parts.join(" · ")
	if (row.entry_type === "Cutting" && !row.employee) {
		return `${formatDdmmyyyy(row.date || row.posting_date)} · Cutting batch`
	}
	return row.unit || "—"
}

function entryOpsLabel(row) {
	return row.operations_summary || row.operations || (row.entry_type === "Cutting" ? "Cutting" : "—")
}

function entryQtyDisplay(row) {
	if (row.qty_by_uom) return row.qty_by_uom
	return formatQty(row.total_qty)
}

function rowClass(data) {
	return selectedNames.value.has(data.name)
		? "premium-list-row premium-list-row--clickable premium-list-row--selected"
		: "premium-list-row premium-list-row--clickable"
}

function buildParams({ start = 0, pageLength = PAGE_SIZE } = {}) {
	const params = {
		start,
		page_length: pageLength,
		department_scope: props.departmentScope,
	}
	if (appliedSearch.value) params.search = appliedSearch.value
	if (statusFilter.value) params.status = statusFilter.value
	if (!isCuttingScope.value && operationFilter.value) params.operation = operationFilter.value
	if (!invalidDateRange.value) {
		if (fromDate.value) params.from_date = fromDate.value
		if (toDate.value) params.to_date = toDate.value
	}
	return params
}

async function loadEntries({ silent = false } = {}) {
	if (invalidDateRange.value) return
	const seq = ++loadSeq
	if (!silent) loading.value = true
	loadError.value = ""
	try {
		const res = await listWorkEntries(buildParams({ start: 0, pageLength: PAGE_SIZE }))
		if (seq !== loadSeq) return
		const list = Array.isArray(res) ? res : Array.isArray(res?.rows) ? res.rows : []
		rows.value = list
		total.value = typeof res?.total === "number" ? res.total : list.length
		statusCounts.value = res?.status_counts && typeof res.status_counts === "object" ? res.status_counts : {}
		serverKpis.value = res?.kpis || null
		hasMore.value = Boolean(res?.has_more)
	} catch (err) {
		if (seq !== loadSeq) return
		loadError.value = err?.message || "Unable to load work entries."
	} finally {
		if (seq === loadSeq) loading.value = false
	}
}

async function loadMore() {
	if (loading.value || loadingMore.value || !hasMore.value) return
	const seq = loadSeq
	loadingMore.value = true
	try {
		const res = await listWorkEntries(buildParams({ start: rows.value.length, pageLength: PAGE_SIZE }))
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
	loadEntries()
}

function selectStatus(value) {
	const next = value || ""
	if (statusFilter.value === next) return
	statusFilter.value = next
	loadEntries()
}

function onDateRangeChange() {
	if (!invalidDateRange.value) loadEntries()
}

function clearFilters() {
	if (searchTimer) {
		clearTimeout(searchTimer)
		searchTimer = null
	}
	search.value = ""
	appliedSearch.value = ""
	fromDate.value = ""
	toDate.value = ""
	operationFilter.value = ""
	statusFilter.value = ""
	loadEntries()
}

function onNewEntry() {
	router.push({ name: newRouteName.value })
}

function openEntry(row) {
	if (!row?.name) return
	saveWorkEntryNavSequence(props.departmentScope, rows.value)
	if (row.entry_type === "Cutting" && workEntryStatusLabel(row) === "Draft") {
		router.push({ name: cuttingRouteName, query: { draft: row.name } })
		return
	}
	router.push({ name: docRouteName.value, params: { entryId: row.name } })
}

function onRowClick(event) {
	const target = event?.originalEvent?.target
	if (target?.closest?.("button, a, input, textarea, select, label, .list-select-hit")) return
	openEntry(event.data)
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
	const ids = action === "submit"
		? [...bulkSelection.value.submittableIds]
		: action === "cancel"
			? [...bulkSelection.value.cancellableIds]
			: [...bulkSelection.value.deletableIds]
	if (!ids.length) return
	const n = ids.length
	const skipped = selectedCount.value - n
	const skipNote = skipped > 0 ? ` (${skipped} skipped)` : ""
	const noun = n === 1 ? "entry" : "entries"
	if (action === "submit") {
		confirmState.value = {
			action: "submit",
			ids,
			title: `Submit ${n} ${noun}?`,
			message: `Are you sure you want to submit ${n} draft ${noun}?${skipNote}`,
			confirmLabel: "Submit",
			severity: "primary",
		}
	} else if (action === "cancel") {
		confirmState.value = {
			action: "cancel",
			ids,
			title: `Cancel ${n} ${noun}?`,
			message: `Are you sure you want to cancel ${n} submitted ${noun}?${skipNote}`,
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
		let res
		let doneKey = "deleted"
		let verb = "Deleted"
		if (action === "submit") {
			res = await bulkSubmitWorkEntries(ids)
			doneKey = "submitted"
			verb = "Submitted"
		} else if (action === "cancel") {
			res = await bulkCancelWorkEntries(ids)
			doneKey = "cancelled"
			verb = "Cancelled"
		} else {
			res = await bulkDeleteWorkEntries(ids)
		}
		const doneList = Array.isArray(res?.[doneKey]) ? res[doneKey] : ids
		const skipped = Array.isArray(res?.skipped) ? res.skipped : []
		const okCount = doneList.length
		const summary = okCount
			? `${verb} ${okCount} ${okCount === 1 ? "entry" : "entries"}`
			: `No entries were ${verb.toLowerCase()}`
		const detail = skipped.length
			? `Skipped ${skipped.length}: ${skipped.slice(0, 3).map((s) => `${s.name} (${s.reason})`).join("; ")}`
			: ""
		toast.add({
			severity: skipped.length ? "warn" : "success",
			summary,
			detail,
			life: skipped.length ? 6000 : 4000,
		})
		confirmVisible.value = false
		clearSelection()
		await loadEntries({ silent: true })
	} catch (err) {
		toast.add({
			severity: "error",
			summary: `Unable to ${action} selected entries`,
			detail: err?.message || "",
			life: 6000,
		})
		confirmVisible.value = false
	} finally {
		bulkBusy.value = false
	}
}

let printSeq = 0

async function openBulkPrint() {
	const ids = bulkSelection.value.selectedRows.map((r) => r.name)
	if (!ids.length) return
	const seq = ++printSeq
	printVisible.value = true
	printLoading.value = true
	printEntries.value = []
	try {
		const res = await getPrintEntries(ids, props.departmentScope)
		if (seq !== printSeq) return
		printEntries.value = Array.isArray(res) ? res : Array.isArray(res?.entries) ? res.entries : []
	} catch {
		const fetched = await Promise.all(
			ids.map(async (id) => {
				try { return await getWorkEntry(id, props.departmentScope) } catch { return rows.value.find((r) => r.name === id) }
			}),
		)
		if (seq === printSeq) printEntries.value = fetched.filter(Boolean)
	} finally {
		if (seq === printSeq) printLoading.value = false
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
		await loadEntries()
	} catch (err) {
		initialized.value = false
		loadError.value = err?.message || `Unable to load ${pageTitle.value} workspace.`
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
			loadEntries()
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
	if (route.query.flash) {
		toast.add({
			severity: "success",
			summary: String(route.query.flash),
			life: 4500,
		})
		const q = { ...route.query }
		delete q.flash
		router.replace({ query: q })
	}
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

/* Native YRP KPI strip */
.we-kpis {
	display: grid;
	grid-template-columns: repeat(4, minmax(0, 1fr));
	gap: 10px;
}

.we-kpi {
	display: flex;
	flex-direction: column;
	justify-content: space-between;
	gap: 4px;
	padding: 12px 14px;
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
	grid-template-columns: repeat(auto-fill, minmax(180px, 210px));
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

:global(.we-bulk-menu-danger:not(.p-disabled) .p-menu-item-link),
:global(.we-bulk-menu-danger:not(.p-disabled) .p-menu-item-icon) {
	color: var(--erp-danger);
}

/* Error panel */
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

.we-cell-trunc {
	max-width: min(26vw, 260px);
}

.list-document-cell strong {
	display: block;
	overflow: hidden;
	max-width: min(22vw, 220px);
	color: var(--erp-accent-ink);
	font-family: var(--erp-font-family-mono);
	font-size: var(--erp-font-size-table);
	font-weight: 600;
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

.we-emp-inline {
	display: flex;
	align-items: baseline;
	gap: 6px;
	max-width: min(24vw, 250px);
	min-width: 0;
	overflow: hidden;
	white-space: nowrap;
}

.we-emp-name {
	overflow: hidden;
	color: var(--erp-text);
	font-size: var(--erp-font-size-table);
	font-weight: 500;
	line-height: 1.25;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.we-emp-id {
	flex: 0 0 auto;
	color: var(--erp-text-muted);
	font-family: var(--erp-font-family-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
	font-size: var(--erp-font-size-caption);
	font-weight: 500;
	font-variant-numeric: tabular-nums;
	line-height: 1.25;
	white-space: nowrap;
}

.list-link-value {
	display: block;
	overflow: hidden;
	max-width: min(20vw, 200px);
	color: var(--erp-text-secondary);
	font-weight: 500;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.list-link-value--lot {
	color: var(--erp-accent-ink);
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
		grid-template-columns: repeat(2, minmax(0, 1fr));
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
		gap: 4px;
		padding: 9px 12px;
		background: var(--erp-surface);
		border-bottom: 1px solid var(--erp-border-subtle);
		cursor: pointer;
	}

	.we-mobile-card:last-child {
		border-bottom: 0;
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
		align-items: baseline;
		gap: 8px;
		flex: 1;
		min-width: 0;
	}

	.we-mobile-card__id strong {
		color: var(--erp-accent-ink);
		font-family: var(--erp-font-family-mono);
		font-size: var(--erp-font-size-table);
		font-weight: 600;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.we-mobile-card__id span {
		color: var(--erp-text-muted);
		font-size: var(--erp-font-size-caption);
		white-space: nowrap;
	}

	.we-mobile-card__who {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 5px;
		font-size: var(--erp-font-size-table);
		color: var(--erp-text-secondary);
	}

	.we-mobile-card__who strong {
		color: var(--erp-text);
		font-size: var(--erp-font-size-table);
		font-weight: 600;
	}

	.we-mobile-card__who span {
		color: var(--erp-text-muted);
		font-size: var(--erp-font-size-caption);
	}

	.we-mobile-card__who span.we-emp-id {
		color: var(--erp-text-secondary);
		font-family: var(--erp-font-family-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
		font-size: 13px;
		font-weight: 600;
		font-variant-numeric: tabular-nums;
	}

	.we-mobile-card__dot {
		opacity: .6;
	}

	.we-mobile-card__items {
		font-size: var(--erp-font-size-caption);
		color: var(--erp-text-secondary);
		line-height: 1.4;
	}

	.we-mobile-card__items span {
		color: var(--erp-text-muted);
	}

	.we-mobile-card__nums {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		padding-top: 4px;
		border-top: 1px dashed var(--erp-border-subtle);
		font-size: var(--erp-font-size-table);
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

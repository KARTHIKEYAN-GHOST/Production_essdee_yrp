<template>
	<ListPageSkeleton v-if="!canRead" />
	<section
		v-else
		class="common-list-view"
		:class="{
			'common-list-view--viewport-bounded': viewportBounded,
			'common-list-view--empty': isEmptyResult,
			'common-list-view--filters-open': mobileQuickFiltersOpen,
		}"
	>
		<header class="list-page-head erp-page-header">
			<div class="list-title-block">
				<span v-if="eyebrow" class="list-eyebrow erp-page-header__eyebrow">{{ eyebrow }}</span>
				<div class="list-title-line">
					<InlinePageNavigation v-if="navigationEnabled" :show-back="false" />
					<div>
						<h1 :id="headingId">{{ title || doctype }}</h1>
						<p v-if="subtitle" class="erp-page-header__description">{{ subtitle }}</p>
					</div>
				</div>
			</div>
			<div class="list-toolbar__actions erp-page-header__actions">
				<span class="list-search">
					<i class="pi pi-search" aria-hidden="true"></i>
					<InputText
						v-model="search"
						:placeholder="searchPlaceholder"
						:aria-label="searchPlaceholder"
						@keyup.enter="applySearch"
					/>
				</span>
				<div class="list-toolbar__secondary">
					<Button
						class="list-filter-action"
						:class="{ 'list-filter-action--active': activeFilterCount }"
						icon="pi pi-filter"
						label="Filters"
						severity="secondary"
						outlined
						:badge="activeFilterCount ? String(activeFilterCount) : undefined"
						@click="showFilters = true"
					/>
					<Button
						v-if="hasActiveQuery"
						class="list-clear-filter-action"
						icon="pi pi-times"
						severity="secondary"
						text
						title="Clear Filters"
						aria-label="Clear Filters"
						@click="clearFilters"
					/>
					<Button
						class="list-columns-action"
						icon="pi pi-sliders-h"
						label="Columns"
						severity="secondary"
						outlined
						:disabled="!allowedFieldsReady"
						@click="openColumnsDialog"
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
							@update:model-value="sortChanged({ sortField: $event, sortOrder })"
						/>
						<Button
							:icon="sortOrder === 1 ? 'pi pi-sort-amount-up-alt' : 'pi pi-sort-amount-down'"
							severity="secondary"
							outlined
							:title="sortOrder === 1 ? 'Ascending' : 'Descending'"
							:aria-label="sortOrder === 1 ? 'Sort ascending' : 'Sort descending'"
							@click="sortChanged({ sortField, sortOrder: -sortOrder })"
						/>
					</div>
					<Button
						icon="pi pi-refresh"
						severity="secondary"
						outlined
						title="Refresh"
						aria-label="Refresh"
						:loading="loading || manualRefreshing"
						@click="refresh"
					/>
				</div>
				<div class="list-toolbar__primary" @click.capture="stageFilterDefaults"><slot name="toolbar-actions"></slot></div>
			</div>
		</header>

		<button
			v-if="standardFilterFields.length"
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

		<ListviewQuickFilters
			v-if="standardFilterFields.length"
			v-model="quickFilters"
			class="list-quick-filters"
			:class="{ 'list-quick-filters--open': mobileQuickFiltersOpen }"
			:fields="standardFilterFields"
			@change="quickFiltersChanged"
		/>

		<nav
			v-if="statusTabs.length"
			class="list-status-tabs"
			aria-label="Status filters"
		>
			<button
				v-for="tab in statusTabs"
				:key="tab.value || '__all__'"
				type="button"
				class="list-status-tab"
				:class="{ 'list-status-tab--active': activeStatus === tab.value }"
				:aria-pressed="activeStatus === tab.value"
				:disabled="!metadataReady"
				@click="selectStatus(tab.value)"
			>
				<span v-if="tab.value !== ''" class="list-status-tab__dot" :class="tab.tone || statusTone(tab.label)"></span>
				{{ tab.label }}
				<span class="list-status-tab__count">{{ tab.count }}</span>
			</button>
		</nav>
		<label
			v-if="statusTabs.length"
			class="list-status-select"
		>
			<span>Status</span>
			<Select
				:model-value="activeStatus"
				:options="statusSelectOptions"
				option-label="label"
				option-value="value"
				:placeholder="statusSelectOptions[0]?.label || 'All statuses'"
				aria-label="Status filter"
				fluid
				:disabled="!metadataReady"
				@update:model-value="selectStatus"
			/>
		</label>

		<div v-if="error" class="list-load-error" role="alert">
			<span class="list-load-error__icon" aria-hidden="true"><i class="pi pi-exclamation-circle"></i></span>
			<div>
				<strong>Unable to load {{ title || doctype }}</strong>
				<span>{{ error }}</span>
			</div>
			<Button label="Retry" icon="pi pi-refresh" severity="danger" outlined :loading="loading" @click="retryLoad" />
		</div>
		<div v-if="showRefreshWaiting" class="list-live-hint" role="status">
			<i class="pi pi-clock" aria-hidden="true"></i>
			<span>Refresh will run when you clear the selection.</span>
		</div>
		<div v-if="liveRefreshError && !error" class="list-live-error" role="status">
			<i class="pi pi-exclamation-triangle" aria-hidden="true"></i>
			<span>Couldn't refresh. Showing earlier data.</span>
			<Button label="Retry" size="small" text :loading="manualRefreshing" @click="refresh" />
		</div>
		<Message v-if="bulkNotice" severity="success" closable @close="bulkNotice = ''">
			{{ bulkNotice }}
		</Message>
		<Message v-if="bulkError" severity="error" closable @close="bulkError = null">
			<div class="bulk-message">
				<strong>{{ bulkError.title }}</strong>
				<span v-for="line in bulkError.lines" :key="line">{{ line }}</span>
			</div>
		</Message>

		<div v-if="showBulkBar" class="bulk-bar">
			<div class="bulk-bar__summary">
				<strong>{{ selectedRows.length }} selected</strong>
				<span v-if="bulkProgress">{{ bulkProgress }}</span>
				<template v-else>
					<span v-if="selectedDraftRows.length">{{ selectedDraftRows.length }} draft</span>
					<span v-if="selectedSubmittedRows.length">{{ selectedSubmittedRows.length }} submitted</span>
				</template>
			</div>
			<div class="bulk-bar__actions">
				<Button
					v-if="bulkMenuItems.length"
					label="Actions"
					icon="pi pi-chevron-down"
					icon-pos="right"
					severity="secondary"
					outlined
					size="small"
					aria-haspopup="menu"
					:aria-controls="bulkMenuId"
					:loading="Boolean(bulkActing) || bulkEditLoading"
					:disabled="Boolean(bulkActing)"
					@click="bulkMenu?.toggle($event)"
				/>
				<Menu :id="bulkMenuId" ref="bulkMenu" :model="bulkMenuItems" popup :base-z-index="5000" class="list-bulk-menu" />
				<Button
					icon="pi pi-times"
					severity="secondary"
					text
					rounded
					size="small"
					aria-label="Clear selection"
					:disabled="Boolean(bulkActing)"
					@click="clearSelection"
				/>
			</div>
		</div>

		<div v-if="!error" ref="frame" class="list-table-frame">
			<div v-if="loading && !rows.length" class="list-loading" :class="['erp-skeleton-table', 'erp-skeleton-table--responsive']" aria-label="Loading records">
				<div class="erp-skeleton-table__header">
					<span v-for="column in 4" :key="column" class="erp-skeleton erp-skeleton--line" />
				</div>
				<div v-for="index in 8" :key="index" class="erp-skeleton-table__row">
					<span v-for="column in 4" :key="column" class="erp-skeleton erp-skeleton--line" />
				</div>
			</div>
			<DataTable
				v-else
				:value="rows"
				v-model:selection="selectedRows"
				:loading="loading"
				data-key="name"
				:sort-field="sortField"
				:sort-order="sortOrder"
				class="premium-list-table"
				lazy
				row-hover
				scrollable
				:pt="{ tableContainer: { tabindex: 0, role: 'region', 'aria-label': `${title || doctype} records` } }"
				:table-style="{ minWidth: minTableWidth }"
				:row-class="rowClass"
				@sort="sortChanged"
				@row-click="rowClicked"
			>
				<Column
					v-if="showBulkSelection"
					selection-mode="multiple"
					header-style="width: 44px"
					body-style="width: 44px; text-align: center"
				/>
				<Column
					v-for="column in activeColumns"
					:key="column.fieldname"
					:field="column.fieldname"
					:header="columnLabel(column)"
					:header-class="isNumericColumn(column) ? 'list-number-column' : ''"
					:body-class="isNumericColumn(column) ? 'list-number-column' : ''"
					:sortable="!column.computed && !unsortableColumns.includes(column.fieldname)"
				>
					<template #body="{ data }">
						<slot :name="`cell-${column.fieldname}`" :row="data" :value="data[column.fieldname]">
							<div v-if="column.fieldname === 'name'" class="list-document-cell">
								<strong :title="displayValue(data[column.fieldname], column, data)">{{ displayValue(data[column.fieldname], column, data) }}</strong>
							</div>
							<img
								v-else-if="isImageColumn(column) && hasFilterValue(data[column.fieldname])"
								class="list-image-value"
								:src="String(data[column.fieldname])"
								:alt="columnLabel(column)"
								loading="lazy"
							/>
							<span
								v-else-if="isStatusColumn(column) && hasFilterValue(data[column.fieldname])"
								class="list-status-value"
								:class="{ 'list-filter-value': canClickFilter(column, data) }"
								@click="cellValueClicked($event, column, data)"
							>
								<DocumentStatusBadge
									:docstatus="column.fieldname === 'docstatus' ? data[column.fieldname] : null"
									:label="column.fieldname === 'docstatus' ? '' : String(data[column.fieldname])"
								/>
							</span>
							<span
								v-else-if="column.fieldtype === 'Link'"
								class="list-link-value"
								:class="[`list-link-value--${column.fieldname}`, { 'list-filter-value': canClickFilter(column, data) }]"
								:title="displayValue(data[column.fieldname], column, data)"
								@click="cellValueClicked($event, column, data)"
							>
								{{ displayValue(data[column.fieldname], column, data) }}
							</span>
							<span
								v-else
								class="list-plain-value"
								:class="{ 'list-filter-value': canClickFilter(column, data) }"
								:title="displayValue(data[column.fieldname], column, data)"
								@click="cellValueClicked($event, column, data)"
							>
								{{ displayValue(data[column.fieldname], column, data) }}
							</span>
						</slot>
					</template>
				</Column>
				<Column header="" class="list-modified-column">
					<template #body="{ data }">
						<span class="list-modified-value" :title="modifiedTitle(data)">{{ modifiedLabel(data) }}</span>
					</template>
				</Column>
				<Column v-if="$slots.actions" header="" frozen align-frozen="right">
					<template #body="{ data }">
						<slot name="actions" :row="data"></slot>
					</template>
				</Column>
				<Column v-if="clickable" header="" class="list-chevron-column">
					<template #body="{ data }">
						<button
							type="button"
							class="list-row-open"
							:aria-label="`Open ${data.name || 'record'}`"
							:title="`Open ${data.name || 'record'}`"
							@click.stop="openRow(data)"
						>
							<i class="pi pi-chevron-right list-row-chevron" aria-hidden="true"></i>
						</button>
					</template>
				</Column>
				<template #empty>
					<div class="list-empty erp-empty-state">
						<span class="list-empty__icon erp-empty-state__icon"><i class="pi pi-inbox" aria-hidden="true"></i></span>
						<strong>No records found</strong>
						<span>{{ hasActiveQuery ? 'Try changing the search or filters.' : `No ${title || doctype} records are available yet.` }}</span>
					</div>
				</template>
			</DataTable>
			<div v-if="rows.length" class="mobile-list-records" role="list" :aria-label="`${title || doctype} records`">
				<article
					v-for="row in rows"
					:key="row.name"
					class="mobile-list-record"
					:class="{ 'mobile-list-record--clickable': clickable, 'mobile-list-record--selectable': showBulkSelection, 'list-row--live-changed': isHighlighted(row.name) }"
					role="listitem"
					@click="clickable && openRow(row)"
				>
					<header :class="{ 'mobile-list-record__header--without-selection': !showBulkSelection }">
						<label v-if="showBulkSelection" class="mobile-list-record__select" @click.stop>
							<input type="checkbox" :checked="isRowSelected(row)" :aria-label="`Select ${row.name || 'record'}`" @change="toggleMobileSelection(row, $event)" />
						</label>
						<div class="mobile-list-record__identity">
							<span class="mobile-list-record__doctype">{{ columnLabel(mobileColumns[0]) }}</span>
							<div class="mobile-list-record__title">
								<slot :name="`cell-${mobileColumns[0]?.fieldname}`" :row="row" :value="row[mobileColumns[0]?.fieldname]">
									<strong>{{ displayValue(row[mobileColumns[0]?.fieldname], mobileColumns[0], row) }}</strong>
								</slot>
								<slot v-if="mobileStatusColumn" :name="`cell-${mobileStatusColumn.fieldname}`" :row="row" :value="row[mobileStatusColumn.fieldname]">
									<DocumentStatusBadge
										v-if="hasFilterValue(row[mobileStatusColumn.fieldname])"
										:docstatus="mobileStatusColumn.fieldname === 'docstatus' ? row[mobileStatusColumn.fieldname] : null"
										:label="mobileStatusColumn.fieldname === 'docstatus' ? '' : String(row[mobileStatusColumn.fieldname])"
									/>
								</slot>
							</div>
						</div>
						<span class="mobile-list-record__modified" :title="modifiedTitle(row)">{{ modifiedLabel(row) }}</span>
						<button v-if="clickable" type="button" class="mobile-list-record__open" :aria-label="`Open ${row.name || 'record'}`" @click.stop="openRow(row)">
							<i class="pi pi-chevron-right" aria-hidden="true"></i>
						</button>
					</header>
					<div v-if="mobileFactColumns.length" class="mobile-list-record__facts">
						<div v-for="column in mobileFactColumns" :key="column.fieldname">
							<span>{{ columnLabel(column) }}</span>
							<slot :name="`cell-${column.fieldname}`" :row="row" :value="row[column.fieldname]">
								<img
									v-if="isImageColumn(column) && hasFilterValue(row[column.fieldname])"
									class="list-image-value"
									:src="String(row[column.fieldname])"
									:alt="columnLabel(column)"
									loading="lazy"
								/>
								<strong v-else>{{ displayValue(row[column.fieldname], column, row) }}</strong>
							</slot>
						</div>
					</div>
					<div v-if="$slots.actions" class="mobile-list-record__actions" @click.stop>
						<slot name="actions" :row="row"></slot>
					</div>
				</article>
			</div>
			<div v-else-if="!loading" class="mobile-list-empty erp-empty-state">
				<span class="list-empty__icon erp-empty-state__icon"><i class="pi pi-inbox" aria-hidden="true"></i></span>
				<strong>No records found</strong>
				<span>{{ hasActiveQuery ? 'Try changing the search or filters.' : `No ${title || doctype} records are available yet.` }}</span>
			</div>
		</div>

		<div v-if="!error && rows.length" class="list-load-status" role="status" aria-live="polite">
			<span v-if="loadingMore" class="list-load-status__loading"><i class="pi pi-spin pi-spinner" aria-hidden="true"></i> Loading more…</span>
			<span v-else-if="loadMoreError" class="list-load-status__error">{{ loadMoreError }}</span>
			<span v-else-if="hasMoreRows">Showing {{ rows.length }} of {{ total }}</span>
			<span v-else>All {{ total }} loaded</span>
			<Button
				v-if="hasMoreRows && !loadingMore"
				class="list-load-more"
				:label="loadMoreError ? 'Retry' : 'Load more'"
				size="small"
				text
				@click="loadMoreRows"
			/>
		</div>

		<UserListviewColumns
			v-if="columnsLoaded"
			v-model:visible="showColumns"
			:doctype="doctype"
			:columns="columnOptions"
			:settings-ready="allowedFieldsReady"
			:view-fields="viewFields"
			@saved="columnsSaved"
		/>
		<ListviewFilters
			v-if="filtersLoaded"
			v-model:visible="showFilters"
			v-model="advancedFilters"
			:doctype="doctype"
			:fields="filterFields"
			@apply="filtersApplied"
		/>

		<Dialog
			v-model:visible="showBulkEdit"
			header="Bulk Edit"
			modal
			class="erp-dialog--md"
		>
			<div class="bulk-edit-form">
				<div class="bulk-edit-selection">{{ selectedRows.length }} records selected</div>
				<label class="bulk-edit-field">
					<span>Field</span>
					<Select
						v-model="bulkEditFieldKey"
						:options="bulkEditFields"
						option-label="label"
						option-value="key"
						:loading="bulkEditLoading"
						placeholder="Select field"
						filter
						fluid
					/>
				</label>
				<FormField
					v-if="bulkEditField"
					v-model="bulkEditValue"
					:field="bulkEditField"
					:show-open-button="false"
				/>
				<small v-if="bulkEditField && isEmptyBulkValue" class="bulk-edit-help">
					Leaving the value empty clears this field where validation allows.
				</small>
			</div>
			<template #footer>
				<Button
					label="Cancel"
					severity="secondary"
					text
					:disabled="bulkEditApplying"
					@click="showBulkEdit = false"
				/>
				<Button
					:label="`Update ${selectedRows.length} record${selectedRows.length === 1 ? '' : 's'}`"
					icon="pi pi-check"
					:disabled="!bulkEditField || !bulkEditorReady || bulkEditLoading || bulkEditApplying"
					:loading="bulkEditApplying"
					@click="applyBulkEdit"
				/>
			</template>
		</Dialog>

		<DocumentConfirmationDialog
			v-model:visible="showBulkConfirm"
			:title="bulkConfirm.title"
			:message="bulkConfirm.message"
			:confirm-label="bulkConfirm.confirmLabel"
			:severity="bulkConfirm.severity"
			cancel-label="Keep"
			@confirm="confirmBulkAction"
		/>
		<ListBulkResultDialog v-model:visible="showBulkResult" :outcome="bulkResult" />
	</section>
</template>

<script setup>
import Button from "primevue/button"
import Column from "primevue/column"
import DataTable from "primevue/datatable"
import Dialog from "primevue/dialog"
import InputText from "primevue/inputtext"
import Menu from "primevue/menu"
import Message from "primevue/message"
import Select from "primevue/select"
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue"
import { useRoute } from "vue-router"

import {
	bulkUpdateField,
	cancelDoc,
	deleteDoc,
	getBulkEditFields,
	getCount,
	getCounts,
	getItemFilterValues,
	getList,
	getMeta,
	getActiveWorkflow,
	getUserListview,
	submitDoc,
} from "../../api/frappe.js"
import DocumentConfirmationDialog from "../documents/DocumentConfirmationDialog.vue"
import DocumentStatusBadge from "../documents/DocumentStatusBadge.vue"
import InlinePageNavigation from "../navigation/InlinePageNavigation.vue"
import ListPageSkeleton from "./ListPageSkeleton.vue"
import {
	activeCurrencyReferences,
	buildColumnOptions,
	createListInitialisationGuard,
	currencyReferenceField,
	frappeStandardFilterFields,
} from "./listColumns.js"
import {
	TEMPLATE_ITEM_FILTER,
	isProductItemFilterField,
	expandTemplateItemFilters,
	hasChildTableFilter,
	parentGroupBy,
	templateItemFilterItems,
	templateItemLinkFilters,
} from "./listItemFilters.js"
import { changedRowNames, keepSelection, mergeChangedRows, useListLiveRefresh, useRowHighlight } from "./listLiveRefresh.js"
import ListviewQuickFilters from "./ListviewQuickFilters.vue"
import ListBulkResultDialog from "./ListBulkResultDialog.vue"
import { availableBulkActions, bulkConfirmation, bulkOutcome, runBulkRows } from "./listBulkActions.js"
import { FormField, ListviewFilters, loadFormField, UserListviewColumns } from "./asyncListParts.js"
import {
	createListNavigationState,
	deterministicOrder,
	navigationStorageKey,
	readNavigationState,
} from "../../utils/listNavigation.js"
import { formatDisplayByFieldtype } from "../../utils/dateFormat.js"
import { formatFullDateTime, prettyDate } from "../../utils/prettyDate.js"
import { listStatusTone } from "../../utils/statusTone.js"
import { listStandardFilterFields, listStatusFilters } from "./listStatusFilters.js"
import { clickFilterValue, isClickFilterColumn, replaceEqualityFilter } from "./listClickFilters.js"
import { dateRangeFilters, dateRangeValue } from "./listDateRangeFilters.js"
import { equalityFilterDefaults, stageNewDocumentDefaults } from "../../utils/newDocumentDefaults.js"
import { listQueryFingerprint, listScrollStateKey, readListScrollState, saveListScrollState } from "./listScrollState.js"

const props = defineProps({
	doctype: { type: String, required: true },
	title: { type: String, default: "" },
	eyebrow: { type: String, default: "" },
	subtitle: { type: String, default: "" },
	searchPlaceholder: { type: String, default: "Search records…" },
	nameColumnLabel: { type: String, default: "Document" },
	columnLabels: { type: Object, default: () => ({}) },
	linkFilters: { type: Object, default: () => ({}) },
	rowMark: { type: String, default: "DOC" },
	filters: { type: [Array, Object], default: () => [] },
	initialAdvancedFilters: { type: Array, default: () => [] },
	excludedFilterFields: { type: Array, default: () => [] },
	/** Fieldnames shown as quick filters even when the DocType does not mark them In Standard Filter. */
	quickFilterFields: { type: Array, default: () => [] },
	defaultOrderBy: { type: String, default: "modified desc" },
	defaultColumns: { type: Array, default: () => [] },
	extraFields: { type: Array, default: () => [] },
	extraColumns: { type: Array, default: () => [] },
	unsortableColumns: { type: Array, default: () => [] },
	initialPageSize: { type: Number, default: 50 },
	minTableWidth: { type: String, default: "900px" },
	clickable: { type: Boolean, default: true },
	statusField: { type: String, default: "" },
	statusOptions: { type: Array, default: () => [] },
	initialStatus: { type: [String, Number], default: "" },
	viewportBounded: { type: Boolean, default: false },
	allowBulkActions: { type: Boolean, default: true },
	/** Page actions for the Actions menu: { action, label, icon, severity, done, run(rows) → { done, failed: [{ name, error }] } }. */
	customBulkActions: { type: Array, default: () => [] },
	selectable: { type: Boolean, default: false },
	navigationEnabled: { type: Boolean, default: true },
	/** False while the page's read permission is unknown: data loads, only a skeleton renders. */
	canRead: { type: Boolean, default: true },
})

const emit = defineEmits(["row-click", "loaded", "selection-change", "update:advancedFilters"])
const route = useRoute()
const headingId = computed(() => `${props.doctype.toLowerCase().replace(/[^a-z0-9]+/g, "-")}-list-title`)

const filterExcludedFieldtypes = new Set([
	"Section Break",
	"Column Break",
	"Tab Break",
	"Attachment Gallery",
	"HTML",
	"Button",
	"Heading",
	"Fold",
	"Table",
	"Table MultiSelect",
	"Image",
])

const rows = ref([])
const now = ref(new Date())
const total = ref(0)
const loading = ref(false)
const error = ref("")
const search = ref("")
const appliedSearch = ref("")
const pageSize = ref(props.initialPageSize)
const loadingMore = ref(false)
const loadMoreError = ref("")
const frame = ref(null)
const SORT_OPTIONS = [
	{ label: "Last Updated", value: "modified" },
	{ label: "Created On", value: "creation" },
	{ label: "ID", value: "name" },
]
const sortField = ref(props.defaultOrderBy.split(" ")[0] || "modified")
const sortOrder = ref(props.defaultOrderBy.toLowerCase().endsWith(" asc") ? 1 : -1)
const metaFields = ref([])
const metaDocuments = ref([])
const doctypeMeta = ref(null)
const allowedFields = ref([])
const currencyFields = ref({})
const allowedFieldsReady = ref(false)
const metadataReady = ref(false)
const userColumns = ref(null)
const advancedFilters = ref(cloneFilters(props.initialAdvancedFilters))
const quickFilters = ref({})
const appliedQuickFilters = ref({})
const mobileQuickFiltersOpen = ref(false)
const showColumns = ref(false)
const showFilters = ref(false)
const columnsLoaded = ref(false)
const filtersLoaded = ref(false)
watch(showColumns, (open) => { if (open) columnsLoaded.value = true })
watch(showFilters, (open) => { if (open) filtersLoaded.value = true })
const bulkEditorReady = ref(false)
const activeStatus = ref("")
const statusCounts = ref({})
const selectedRows = ref([])
const bulkActing = ref("")
const bulkNotice = ref("")
const bulkError = ref(null)
const showBulkEdit = ref(false)
const bulkEditLoading = ref(false)
const bulkEditApplying = ref(false)
const bulkEditFields = ref([])
const bulkEditFieldsFor = ref("")
const bulkEditFieldKey = ref("")
const bulkEditValue = ref("")
const showBulkConfirm = ref(false)
const pendingBulkAction = ref("")
const pendingBulkRows = ref([])
const bulkProgress = ref("")
const showBulkResult = ref(false)
const bulkResult = ref(null)
const bulkMenu = ref(null)
const bulkMenuId = `list-bulk-actions-${Math.random().toString(36).slice(2, 8)}`
const manualRefreshing = ref(false)
const liveRefreshError = ref("")
let loadSequence = 0
let searchTimer = null
let quickFilterTimer = null
const quickFilterDelay = 1000
let restoredNavigationKey = ""
let rowLimit = props.initialPageSize
let pendingScrollTop = null
let scrollStateRestored = false
let loadMoreObserver = null
const listRouteName = String(route.name || "")
const initialisationGuard = createListInitialisationGuard()
const variantsByItem = Object.create(null)
const pendingItemFilters = new Map()

const eligibleFields = computed(() => allowedFields.value.map((field) => ({
	fieldname: field.fieldname,
	fieldtype: field.fieldtype || "Data",
	label: field.label || field.fieldname,
	options: field.options || "",
	precision: field.precision,
	hidden: Boolean(field.hidden),
	doctype: props.doctype,
	link_filters: props.linkFilters[field.fieldname] ?? field.link_filters ?? "",
	inListView: Boolean(field.in_list_view),
	inStandardFilter: Boolean(field.in_standard_filter) || props.quickFilterFields.includes(field.fieldname),
})))

function isFilterableField(field) {
	return Boolean(
		field?.fieldname &&
		!field.is_virtual &&
		!filterExcludedFieldtypes.has(field.fieldtype),
	)
}

function filterField(field, doctype, tableLabel = "") {
	const label = field.label || field.fieldname
	return {
		fieldname: field.fieldname,
		fieldtype: field.fieldtype || "Data",
		label,
		displayLabel: tableLabel ? `${label} (${tableLabel})` : label,
		doctype,
		options: field.options || "",
		precision: field.precision,
		link_filters: tableLabel
			? field.link_filters ?? ""
			: props.linkFilters[field.fieldname] ?? field.link_filters ?? "",
	}
}

function sortFilterFields(fields) {
	return fields.sort((left, right) =>
		String(left.displayLabel || left.label).localeCompare(String(right.displayLabel || right.label)),
	)
}

function templateItemFilterField(field) {
	return field.fieldtype === "Link" && field.options === "Item"
		? { ...field, link_filters: templateItemLinkFilters(field.link_filters, { productsOnly: isProductItemFilterField(field, props.doctype) }) }
		: field
}

const standardFilterFields = computed(() => {
	const excluded = new Set(props.excludedFilterFields)
	const fields = eligibleFields.value.filter((field) => field.inStandardFilter && !field.hidden && !excluded.has(field.fieldname))
	return listStandardFilterFields(fields, {
		statusField: effectiveStatusField.value === props.statusField ? props.statusField : "",
		statusOptions: props.statusOptions,
	}).map(templateItemFilterField)
})

const hasActiveQuery = computed(
	() => Boolean(
		appliedSearch.value ||
		advancedFilters.value.length ||
		activeStatus.value ||
		Object.values(quickFilters.value).some((value) => hasFilterValue(value)),
	),
)
const activeQuickFilterCount = computed(() =>
	standardFilterFields.value.filter((field) => hasFilterValue(quickFilters.value[field.fieldname])).length,
)
const activeWorkflow = ref(null)
const workflowReady = ref(false)
const isSubmittable = computed(() => Boolean(Number(doctypeMeta.value?.is_submittable)))
const detectedStatusField = computed(() => {
	if (activeWorkflow.value?.state_field) return activeWorkflow.value.state_field
	if (props.statusField) return props.statusField
	const selectableStatus = ["status"]
		.map((fieldname) => metaFields.value.find((field) => field.fieldname === fieldname))
		.find((field) => field?.fieldtype === "Select" && selectFieldOptions(field).length)
	if (selectableStatus) return selectableStatus.fieldname
	return isSubmittable.value ? "docstatus" : ""
})
const effectiveStatusField = computed(() => {
	if (!allowedFieldsReady.value) return detectedStatusField.value
	return allowedFields.value.some((field) => field.fieldname === detectedStatusField.value)
		? detectedStatusField.value
		: ""
})
const effectiveStatusOptions = computed(() => {
	if (activeWorkflow.value) return activeWorkflow.value.states || []
	if (props.statusOptions.length) return props.statusOptions
	if (effectiveStatusField.value === "docstatus") {
		return [
			{ label: "Draft", value: "0" },
			{ label: "Submitted", value: "1" },
			{ label: "Cancelled", value: "2" },
		]
	}
	const field = metaFields.value.find((candidate) => candidate.fieldname === effectiveStatusField.value)
	return selectFieldOptions(field)
})
const viewFields = computed(() => [
	...new Set([...props.defaultColumns, ...props.extraFields, detectedStatusField.value].filter(Boolean)),
])
const activeFilterCount = computed(() => {
	const statusIsSeparate = Boolean(
		hasFilterValue(activeStatus.value) &&
		!standardFilterFields.value.some((field) => field.fieldname === effectiveStatusField.value),
	)
	return Number(Boolean(appliedSearch.value)) + advancedFilters.value.length + activeQuickFilterCount.value + Number(statusIsSeparate)
})
const hasMoreRows = computed(() => rows.value.length < total.value)
const isEmptyResult = computed(() =>
	metadataReady.value && !loading.value && !error.value && rows.value.length === 0,
)

const canBulkEdit = computed(() => hasDoctypePermission("write"))
const canBulkLifecycle = computed(() => workflowReady.value && !activeWorkflow.value
	&& isSubmittable.value && (hasDoctypePermission("submit") || hasDoctypePermission("cancel")))
const showBulkSelection = computed(
	() => props.selectable || (props.allowBulkActions
		&& (canBulkEdit.value || canBulkLifecycle.value || hasDoctypePermission("delete") || props.customBulkActions.length > 0)),
)
const bulkActions = computed(() => availableBulkActions(selectedRows.value, {
	isSubmittable: isSubmittable.value,
	hasWorkflow: !workflowReady.value || Boolean(activeWorkflow.value),
	can: hasDoctypePermission,
}))
const bulkMenuItems = computed(() => [
	...(canBulkEdit.value ? [{ label: "Edit", icon: "pi pi-pencil", command: openBulkEditDialog }] : []),
	...bulkActions.value.map(({ action, label, icon, rows: candidates }) => ({
		label: `${label} (${candidates.length})`,
		icon,
		command: () => requestBulkAction(action, candidates),
	})),
	...props.customBulkActions.map(({ action, label, icon }) => ({
		label: `${label} (${selectedRows.value.length})`,
		icon,
		command: () => requestBulkAction(action, selectedRows.value),
	})),
])
const customBulkAction = (action) => props.customBulkActions.find((definition) => definition.action === action)
const showBulkBar = computed(() => props.allowBulkActions && showBulkSelection.value && selectedRows.value.length > 0)
const selectedDraftRows = computed(() =>
	selectedRows.value.filter((row) => Number(row.docstatus) === 0),
)
const selectedSubmittedRows = computed(() =>
	selectedRows.value.filter((row) => Number(row.docstatus) === 1),
)
const bulkEditField = computed(
	() => bulkEditFields.value.find((field) => field.key === bulkEditFieldKey.value) || null,
)
const isEmptyBulkValue = computed(
	() => bulkEditValue.value === null || bulkEditValue.value === undefined || bulkEditValue.value === "",
)
const bulkConfirm = computed(() => pendingBulkAction.value
	? bulkConfirmation(pendingBulkAction.value, pendingBulkRows.value, titleForMessage(), customBulkAction(pendingBulkAction.value))
	: {})

const columnOptions = computed(() =>
	buildColumnOptions(eligibleFields.value, userColumns.value, props.defaultColumns)
		.map((column) => ({ ...column, label: columnLabel(column) })),
)

const activeColumns = computed(() => [
	{ fieldname: "name", fieldtype: "Data", label: "Name" },
	...columnOptions.value.filter((column) => column.enabled && column.fieldname !== "name"),
	...props.extraColumns.map((column) => ({ fieldtype: "Data", ...column, computed: true })),
])
const mobileColumns = computed(() => {
	const columns = activeColumns.value
	if (columns.length <= 4) return columns
	const primary = columns[0]
	const statusFields = new Set([effectiveStatusField.value, "docstatus", "status", "workflow_state"].filter(Boolean))
	const status = columns.find((column) => statusFields.has(column.fieldname))
	const facts = columns.slice(1).filter((column) => column !== status).slice(0, status ? 2 : 3)
	return [primary, ...facts, ...(status ? [status] : [])].filter(Boolean)
})
const mobileStatusColumn = computed(() => mobileColumns.value.slice(1).find(isStatusColumn))
const mobileFactColumns = computed(() => mobileColumns.value.slice(1).filter((column) => column !== mobileStatusColumn.value))

const activeCurrencyFields = computed(() =>
	activeCurrencyReferences(activeColumns.value, currencyFields.value),
)

const filterFields = computed(() => {
	const excluded = new Set(props.excludedFilterFields)
	const metaByName = new Map(metaDocuments.value.map((meta) => [meta.name, meta]))
	const parentFields = [
		...frappeStandardFilterFields
			.filter((field) => field.fieldname !== "docstatus" || isSubmittable.value)
			.map((field) => ({
				...field,
				doctype: props.doctype,
				options: field.fieldname === "name" ? props.doctype : field.options || "",
			})),
		...metaFields.value
			.filter(isFilterableField)
			.map((field) => filterField(field, props.doctype)),
	]

	const childFields = metaFields.value
		.filter((field) => ["Table", "Table MultiSelect"].includes(field.fieldtype) && field.options)
		.flatMap((tableField) => {
			const childMeta = metaByName.get(tableField.options)
			if (!childMeta) return []
			let fields = (childMeta.fields || []).filter(isFilterableField)
			if (tableField.fieldtype === "Table MultiSelect") {
				const linkField = fields.find((field) => field.fieldtype === "Link")
				fields = linkField ? [linkField] : []
			}
			return fields.map((field) => filterField(field, childMeta.name, tableField.label || childMeta.name))
		})

	const seen = new Set()
	return [...sortFilterFields(parentFields), ...sortFilterFields(childFields)].filter((field) => {
		if (field.doctype === props.doctype && excluded.has(field.fieldname)) return false
		const key = `${field.doctype}::${field.fieldname}`
		if (seen.has(key)) return false
		seen.add(key)
		return true
	}).map(templateItemFilterField)
})

const itemFilterFields = computed(() => [...filterFields.value, ...standardFilterFields.value]
	.filter(field => field.fieldtype === "Link" && field.options === "Item")
	.flatMap(field => field.doctype === props.doctype ? [field, { ...field, doctype: "" }] : [field]))

async function resolveItemFilters(filters) {
	const items = templateItemFilterItems(filters, itemFilterFields.value)
	const missing = items.filter(item => !Object.hasOwn(variantsByItem, item) && !pendingItemFilters.has(item))
	if (missing.length) {
		const request = getItemFilterValues(missing)
			.then(values => Object.assign(variantsByItem, values))
			.finally(() => missing.forEach(item => pendingItemFilters.delete(item)))
		missing.forEach(item => pendingItemFilters.set(item, request))
	}
	await Promise.all(items.map(item => pendingItemFilters.get(item)))
	return expandTemplateItemFilters(filters, itemFilterFields.value, variantsByItem)
}

const fetchFields = computed(() => {
	const allowed = new Set([
		...eligibleFields.value.map((field) => field.fieldname),
		...activeCurrencyFields.value,
	])
	return [...new Set([
		...activeColumns.value.map((column) => column.fieldname),
		...props.extraFields,
		...activeCurrencyFields.value,
		...(effectiveStatusField.value ? [effectiveStatusField.value] : []),
		"modified",
		...(isSubmittable.value ? ["docstatus"] : []),
	])].filter((fieldname) => allowed.has(fieldname))
})

const statusTabs = computed(() => {
	if (!effectiveStatusField.value || !effectiveStatusOptions.value.length) return []
	return [
		{ label: "All", value: "", count: statusCounts.value.__all__ ?? total.value },
		...effectiveStatusOptions.value.map((option) => {
			const value = typeof option === "string" ? option : option.value
			const label = typeof option === "string" ? option : option.label
			return { label, value, tone: option.tone, count: statusCounts.value[value] ?? 0 }
		}),
	]
})

const statusSelectOptions = computed(() => statusTabs.value.map((tab) => ({
	...tab,
	label: `${tab.label} (${tab.count})`,
})))

const liveRefreshHeld = computed(() => Boolean(
	loading.value || loadingMore.value || bulkActing.value || bulkEditApplying.value ||
	selectedRows.value.length || showFilters.value || showColumns.value || showBulkEdit.value || showBulkConfirm.value,
))
const refreshWaiting = ref(false)
const showRefreshWaiting = computed(() => refreshWaiting.value && selectedRows.value.length > 0)
watch(() => selectedRows.value.length, (count) => { if (!count) refreshWaiting.value = false })
const { isHighlighted, mark: highlightRows } = useRowHighlight()
const liveRefresh = useListLiveRefresh({
	doctype: () => props.doctype,
	isHeld: () => liveRefreshHeld.value,
	refetch: backgroundLoadRows,
})

watch(
	() => [props.doctype, JSON.stringify(props.filters)],
	() => initialise(),
	{ immediate: true },
)

watch(
	() => props.initialAdvancedFilters,
	(filters) => {
		const next = cloneFilters(filters)
		if (JSON.stringify(next) === JSON.stringify(advancedFilters.value)) return
		advancedFilters.value = next
		resetPaging()
		if (metadataReady.value) reload(true)
	},
	{ deep: true },
)

watch(bulkEditFieldKey, () => {
	bulkEditValue.value = defaultBulkValue(bulkEditField.value)
})

watch(selectedRows, (selection) => emit("selection-change", [...selection]))

function baseFilters() {
	const filters = Array.isArray(props.filters)
		? [...props.filters]
		: Object.entries(props.filters || {}).map(([fieldname, value]) => [fieldname, "=", value])
	return props.doctype === "Item" ? [[...TEMPLATE_ITEM_FILTER], ...filters] : filters
}

function cloneFilters(filters) {
	return Array.isArray(filters)
		? filters.filter(Array.isArray).map((filter) => [...filter])
		: []
}

function hasFilterValue(value) {
	if (Array.isArray(value)) return value.some(hasFilterValue)
	return value !== null && value !== undefined && value !== ""
}

function selectFieldOptions(field) {
	return String(field?.options || "")
		.split("\n")
		.map((option) => option.trim())
		.filter(Boolean)
}

function hasDoctypePermission(action) {
	const user = window.frappe?.boot?.user || {}
	const sessionUser = window.frappe?.session?.user || user.name || user.email
	if (sessionUser === "Administrator") return true
	const allowed = user[`can_${action}`]
	return Array.isArray(allowed) && allowed.includes(props.doctype)
}

function quickFilterTuples({ excludeStatus = false } = {}) {
	return standardFilterFields.value.flatMap((field) => {
		if (excludeStatus && field.fieldname === effectiveStatusField.value) return []
		const value = appliedQuickFilters.value[field.fieldname]
		if (field.fieldname === effectiveStatusField.value && hasFilterValue(value)) {
			return listStatusFilters(effectiveStatusField.value, effectiveStatusOptions.value, value)
		}
		if (field.fieldtype === "Date") return dateRangeFilters(field.fieldname, value)
		return hasFilterValue(value) ? [[field.fieldname, "=", value]] : []
	})
}

function initialStatusQuickFilters() {
	return props.statusField && hasFilterValue(props.initialStatus) ? { [props.statusField]: props.initialStatus } : {}
}

function allFilters({ expand = true, includeBase = true } = {}) {
	const option = effectiveStatusOptions.value.find((candidate) => String(candidate?.value) === String(activeStatus.value))
	const usesOptionFilters = Array.isArray(option?.filters)
	const filters = [...(includeBase ? baseFilters() : []), ...advancedFilters.value, ...quickFilterTuples({ excludeStatus: usesOptionFilters })]
	if (
		effectiveStatusField.value &&
		hasFilterValue(activeStatus.value) &&
		(usesOptionFilters || !standardFilterFields.value.some((field) => field.fieldname === effectiveStatusField.value))
	) {
		filters.push(...listStatusFilters(effectiveStatusField.value, effectiveStatusOptions.value, activeStatus.value))
	}
	if (appliedSearch.value.trim()) {
		filters.push(["name", "like", `%${appliedSearch.value.trim()}%`])
	}
	return expand ? expandTemplateItemFilters(filters, itemFilterFields.value, variantsByItem) : filters
}

async function initialise() {
	if (quickFilterTimer) {
		clearTimeout(quickFilterTimer)
		quickFilterTimer = null
	}
	const doctype = props.doctype
	const request = initialisationGuard.begin(doctype)
	const sequence = ++loadSequence
	loading.value = true
	error.value = ""
	metadataReady.value = false
	resetPaging()
	advancedFilters.value = cloneFilters(props.initialAdvancedFilters)
	quickFilters.value = initialStatusQuickFilters()
	appliedQuickFilters.value = initialStatusQuickFilters()
	activeStatus.value = props.initialStatus
	restoreNavigationState()
	restoreScrollState()
	clearSelection()
	bulkNotice.value = ""
	bulkError.value = null
	allowedFields.value = []
	currencyFields.value = {}
	allowedFieldsReady.value = false
	userColumns.value = null
	try {
		workflowReady.value = false
		const [metas, workflow] = await Promise.all([getMeta(doctype), getActiveWorkflow(doctype)])
		if (!initialisationGuard.isCurrent(request, props.doctype)) return
		const meta = metas.find((row) => row.name === doctype) || metas[0]
		activeWorkflow.value = workflow
		workflowReady.value = true
		doctypeMeta.value = meta || null
		metaDocuments.value = metas
		metaFields.value = meta?.fields || []
		const listview = await getUserListview(doctype, viewFields.value)
		if (!initialisationGuard.isCurrent(request, props.doctype)) return
		allowedFields.value = Array.isArray(listview?.fields) ? listview.fields : []
		currencyFields.value = listview.currency_fields || {}
		allowedFieldsReady.value = true
		userColumns.value = Array.isArray(listview?.columns) ? listview.columns : null
		metadataReady.value = true
		await Promise.all([loadRows(sequence), loadStatusCounts(sequence)])
	} catch (reason) {
		if (!initialisationGuard.isCurrent(request, props.doctype)) return
		error.value = reason.message || `Unable to load ${doctype}.`
		metaDocuments.value = []
		allowedFields.value = []
		currencyFields.value = {}
		allowedFieldsReady.value = false
		rows.value = []
		total.value = 0
	} finally {
		if (sequence === loadSequence) loading.value = false
	}
}

async function loadStatusCounts(existingSequence = loadSequence, { background = false } = {}) {
	if (!effectiveStatusField.value || !effectiveStatusOptions.value.length) {
		statusCounts.value = {}
		return
	}
	const rawFilters = [
		...baseFilters(),
		...advancedFilters.value,
		...quickFilterTuples({ excludeStatus: true }),
	]
	if (appliedSearch.value.trim()) rawFilters.push(["name", "like", `%${appliedSearch.value.trim()}%`])
	try {
		const filters = await resolveItemFilters(rawFilters)
		if (existingSequence !== loadSequence) return
		const values = effectiveStatusOptions.value.map((option) =>
			typeof option === "string" ? option : option.value,
		)
		const countOptions = { distinct: hasChildTableFilter(filters, props.doctype) }
		const counts = await getCounts(props.doctype, [
			filters,
			...values.map((value) => [...filters, ...listStatusFilters(effectiveStatusField.value, effectiveStatusOptions.value, value)]),
		], countOptions)
		if (existingSequence !== loadSequence) return
		statusCounts.value = Object.fromEntries([
			["__all__", counts[0]],
			...values.map((value, index) => [value, counts[index + 1]]),
		])
	} catch {
		if (existingSequence === loadSequence && !background) statusCounts.value = { __all__: total.value }
	}
}

function getRowPage(filters, start, pageLength) {
	return getList(props.doctype, {
		fields: fetchFields.value,
		filters,
		orderBy: deterministicOrder(sortField.value, sortOrder.value === 1 ? "asc" : "desc"),
		start,
		pageLength,
		groupBy: parentGroupBy(filters, props.doctype),
	})
}

/** Loads the first `rowLimit` rows: one page after a query change, the whole loaded range on refresh or restore. */
async function loadRows(existingSequence = null) {
	const sequence = existingSequence || ++loadSequence
	liveRefresh.discardPending()
	loading.value = true
	error.value = ""
	liveRefreshError.value = ""
	loadMoreError.value = ""
	try {
		const filters = await resolveItemFilters(allFilters({ expand: false }))
		if (sequence !== loadSequence) return
		const [data, count] = await Promise.all([
			getRowPage(filters, 0, Math.max(pageSize.value, rowLimit)),
			getCount(props.doctype, filters, { distinct: hasChildTableFilter(filters, props.doctype) }),
		])
		if (sequence !== loadSequence) return
		rows.value = data
		total.value = count
		rowLimit = Math.max(pageSize.value, data.length)
		now.value = new Date()
		clearSelection()
		emit("loaded", { rows: data, total: count })
	} catch (reason) {
		if (sequence !== loadSequence) return
		error.value = reason.message || `Unable to load ${props.doctype}.`
		rows.value = []
		total.value = 0
	} finally {
		if (sequence === loadSequence) loading.value = false
	}
	if (sequence === loadSequence) applyPendingScroll()
}

/**
 * Silent refetch for live changes: no loading state, rows stay on screen on failure, selection and the
 * loaded range are kept. Loaded `names` are refetched in place; anything else reloads the loaded range.
 * Returns false when the change must be retried later, including when a hold began mid-flight.
 */
async function backgroundLoadRows({ names = [], full = false } = {}, { canApply }) {
	if (!metadataReady.value || error.value) return true
	const sequence = loadSequence
	try {
		const filters = await resolveItemFilters(allFilters({ expand: false }))
		if (sequence !== loadSequence) return true
		if (!canApply()) return false
		const loadedNames = new Set(rows.value.map((row) => row.name))
		const inPlace = !full && names.length && names.every((name) => loadedNames.has(name))
		const [data, count] = await Promise.all([
			inPlace
				? getRowPage([...filters, ["name", "in", names]], 0, names.length)
				: getRowPage(filters, 0, Math.max(pageSize.value, rowLimit)),
			getCount(props.doctype, filters, { distinct: hasChildTableFilter(filters, props.doctype) }),
		])
		if (sequence !== loadSequence) return true
		if (!canApply()) return false
		const next = inPlace ? mergeChangedRows(rows.value, data, names) : data
		highlightRows(changedRowNames(rows.value, next))
		rows.value = next
		total.value = count
		rowLimit = Math.max(pageSize.value, next.length)
		selectedRows.value = keepSelection(selectedRows.value, next)
		now.value = new Date()
		liveRefreshError.value = ""
		emit("loaded", { rows: next, total: count })
		loadStatusCounts(sequence, { background: true })
		return true
	} catch (reason) {
		if (sequence !== loadSequence) return true
		liveRefreshError.value = reason.message || `Unable to refresh ${props.doctype}.`
		return false
	}
}

/** Appends the next page; the total from the last full load is reused and corrected when the end arrives early. */
async function loadMoreRows() {
	if (!metadataReady.value || loading.value || loadingMore.value || !hasMoreRows.value) return
	const sequence = loadSequence
	loadingMore.value = true
	loadMoreError.value = ""
	try {
		const filters = await resolveItemFilters(allFilters({ expand: false }))
		if (sequence !== loadSequence) return
		const data = await getRowPage(filters, rows.value.length, pageSize.value)
		if (sequence !== loadSequence) return
		const loadedNames = new Set(rows.value.map((row) => row.name))
		rows.value = [...rows.value, ...data.filter((row) => !loadedNames.has(row.name))]
		total.value = data.length < pageSize.value ? rows.value.length : Math.max(total.value, rows.value.length)
		rowLimit = rows.value.length
		emit("loaded", { rows: rows.value, total: total.value })
	} catch (reason) {
		if (sequence === loadSequence) loadMoreError.value = reason.message || "Unable to load more records."
	} finally {
		loadingMore.value = false
	}
}

function resetPaging() {
	rowLimit = pageSize.value
	pendingScrollTop = 0
}

/** The element that scrolls the rows: the table box when the list is viewport-bounded, otherwise the page. */
function listScrollElement() {
	if (typeof document === "undefined") return null
	const container = frame.value?.querySelector?.(".p-datatable-table-container")
	if (container?.offsetParent && /auto|scroll/.test(window.getComputedStyle(container).overflowY) && container.scrollHeight > container.clientHeight) {
		return container
	}
	return document.scrollingElement
}

function applyPendingScroll() {
	if (pendingScrollTop === null) return
	const top = pendingScrollTop
	pendingScrollTop = null
	nextTick(() => {
		const element = listScrollElement()
		element?.scrollTo({ top, behavior: "instant" })
	})
}

function queryFingerprint() {
	return listQueryFingerprint({
		doctype: props.doctype,
		baseFilters: baseFilters(),
		search: appliedSearch.value,
		advancedFilters: advancedFilters.value,
		quickFilters: appliedQuickFilters.value,
		status: activeStatus.value,
		sortField: sortField.value,
		sortOrder: sortOrder.value,
	})
}

function scrollStateKey() {
	return props.navigationEnabled ? listScrollStateKey(listRouteName, props.doctype) : ""
}

function saveScrollState() {
	if (!metadataReady.value || !rows.value.length) return
	saveListScrollState(scrollStateKey(), {
		fingerprint: queryFingerprint(),
		loadedCount: rows.value.length,
		scrollTop: listScrollElement()?.scrollTop || 0,
	})
}

function restoreScrollState() {
	if (scrollStateRestored) return
	scrollStateRestored = true
	const state = readListScrollState(scrollStateKey(), queryFingerprint())
	if (!state) return
	rowLimit = Math.max(pageSize.value, state.loadedCount)
	pendingScrollTop = state.scrollTop
}

/** Watches a row near the end of the desktop table and of the mobile cards; whichever is shown triggers the next page. */
function observeLoadMoreTriggers() {
	loadMoreObserver?.disconnect()
	if (typeof IntersectionObserver === "undefined" || !frame.value?.querySelectorAll || !hasMoreRows.value) return
	loadMoreObserver ??= new IntersectionObserver((entries) => {
		if (entries.some((entry) => entry.isIntersecting) && !loadMoreError.value) loadMoreRows()
	}, { rootMargin: "0px 0px 240px 0px" })
	const tableRows = frame.value.querySelectorAll(".p-datatable-tbody > tr")
	const cards = frame.value.querySelectorAll(".mobile-list-record")
	for (const target of [tableRows[Math.max(0, tableRows.length - 10)], cards[Math.max(0, cards.length - 3)]]) {
		if (target) loadMoreObserver.observe(target)
	}
}

watch(() => [rows.value.length, total.value, loading.value, loadingMore.value], observeLoadMoreTriggers, { flush: "post" })

function reload(includeCounts = false) {
	if (!metadataReady.value) return Promise.resolve([])
	const sequence = ++loadSequence
	for (const item of Object.keys(variantsByItem)) delete variantsByItem[item]
	const tasks = [loadRows(sequence)]
	if (includeCounts) tasks.push(loadStatusCounts(sequence))
	return Promise.all(tasks)
}

function applySearch() {
	if (searchTimer) {
		clearTimeout(searchTimer)
		searchTimer = null
	}
	if (appliedSearch.value === search.value.trim()) return
	appliedSearch.value = search.value.trim()
	resetPaging()
	reload(true)
}

function filtersApplied(filters) {
	advancedFilters.value = cloneFilters(filters)
	emit("update:advancedFilters", cloneFilters(advancedFilters.value))
	resetPaging()
	reload(true)
}

async function columnsSaved() {
	const doctype = props.doctype
	const request = initialisationGuard.snapshot(doctype)
	try {
		const listview = await getUserListview(doctype, viewFields.value)
		if (!initialisationGuard.isCurrent(request, props.doctype)) return
		allowedFields.value = listview.fields
		currencyFields.value = listview.currency_fields || {}
		allowedFieldsReady.value = true
		userColumns.value = listview.columns
		resetPaging()
		await reload()
	} catch (reason) {
		if (!initialisationGuard.isCurrent(request, props.doctype)) return
		error.value = reason.message || `Unable to load ${doctype}.`
	}
}

function sortChanged(event) {
	sortField.value = event.sortField || "modified"
	sortOrder.value = event.sortOrder || -1
	resetPaging()
	reload()
}

function selectStatus(value) {
	if (!metadataReady.value) return
	if (activeStatus.value === value) return
	activeStatus.value = value
	const values = { ...quickFilters.value }
	if (hasFilterValue(value)) values[effectiveStatusField.value] = value
	else delete values[effectiveStatusField.value]
	quickFilters.value = values
	const appliedValues = { ...appliedQuickFilters.value }
	if (hasFilterValue(value)) appliedValues[effectiveStatusField.value] = value
	else delete appliedValues[effectiveStatusField.value]
	appliedQuickFilters.value = appliedValues
	resetPaging()
	reload()
}

function openColumnsDialog() {
	if (!allowedFieldsReady.value) return
	showColumns.value = true
}

function quickFiltersChanged({ values, field }) {
	quickFilters.value = values
	if (!field || field.fieldname === effectiveStatusField.value) {
		activeStatus.value = hasFilterValue(values[effectiveStatusField.value])
			? values[effectiveStatusField.value]
			: ""
	}
	resetPaging()

	if (quickFilterTimer) clearTimeout(quickFilterTimer)
	quickFilterTimer = setTimeout(() => {
		quickFilterTimer = null
		appliedQuickFilters.value = { ...quickFilters.value }
		reload(true)
	}, quickFilterDelay)
}

/** Silent refresh of the loaded range; like live updates it waits while rows are selected or a dialog or bulk action is open. */
async function refresh() {
	refreshWaiting.value = selectedRows.value.length > 0
	manualRefreshing.value = true
	try {
		await liveRefresh.request({ full: true })
	} finally {
		manualRefreshing.value = false
	}
}

function retryLoad() {
	return metadataReady.value ? reload(true) : initialise()
}

function clearFilters() {
	if (quickFilterTimer) {
		clearTimeout(quickFilterTimer)
		quickFilterTimer = null
	}
	search.value = ""
	appliedSearch.value = ""
	advancedFilters.value = []
	emit("update:advancedFilters", [])
	quickFilters.value = {}
	appliedQuickFilters.value = {}
	activeStatus.value = ""
	resetPaging()
	reload(true)
}

function clearSelection() {
	selectedRows.value = []
}

function isRowSelected(row) {
	return selectedRows.value.some((selected) => selected.name === row.name)
}

function toggleMobileSelection(row, event) {
	if (event.target.checked) selectedRows.value = [...selectedRows.value.filter((selected) => selected.name !== row.name), row]
	else selectedRows.value = selectedRows.value.filter((selected) => selected.name !== row.name)
}

function titleForMessage() {
	return props.title || props.doctype
}

function defaultBulkValue(field) {
	if (!field) return ""
	if (field.fieldtype === "Check") return 0
	if (field.fieldtype === "Select" && /status/i.test(field.fieldname || field.label || "")) {
		return String(field.options || "")
			.split("\n")
			.map((option) => option.trim())
			.filter(Boolean)[0] || ""
	}
	return ""
}

async function loadBulkFields() {
	if (bulkEditFieldsFor.value === props.doctype && bulkEditFields.value.length) {
		return bulkEditFields.value
	}
	bulkEditLoading.value = true
	try {
		const fields = await getBulkEditFields(props.doctype)
		bulkEditFields.value = Array.isArray(fields) ? fields : []
		bulkEditFieldsFor.value = props.doctype
		const preferred = bulkEditFields.value.find((field) =>
			/status/i.test(field.fieldname || field.label || ""),
		)
		bulkEditFieldKey.value = (preferred || bulkEditFields.value[0])?.key || ""
		return bulkEditFields.value
	} catch (reason) {
		bulkError.value = {
			title: "Could not load editable fields",
			lines: [reason.message || "Failed"],
		}
		return []
	} finally {
		bulkEditLoading.value = false
	}
}

async function openBulkEditDialog() {
	if (!selectedRows.value.length) return
	bulkError.value = null
	bulkNotice.value = ""
	showBulkEdit.value = true
	// The value editor loads lazily; Update stays disabled until it can render.
	loadFormField().then(() => { bulkEditorReady.value = true }, () => {})
	const fields = await loadBulkFields()
	if (!fields.length) {
		showBulkEdit.value = false
		bulkError.value = {
			title: "No editable fields",
			lines: ["No writable fields are available for your permissions."],
		}
	}
}

async function refreshAfterBulk() {
	clearSelection()
	await refresh()
}

async function applyBulkEdit() {
	const field = bulkEditField.value
	const names = selectedRows.value.map((row) => row.name).filter(Boolean)
	if (!field || !names.length || !bulkEditorReady.value) return
	bulkActing.value = "edit"
	bulkEditApplying.value = true
	bulkError.value = null
	bulkNotice.value = ""
	try {
		const result = await bulkUpdateField(props.doctype, names, field, bulkEditValue.value)
		const updated = Array.isArray(result?.updated) ? result.updated : []
		const failures = Array.isArray(result?.failures) ? result.failures : []
		showBulkEdit.value = false
		await refreshAfterBulk()
		if (failures.length) {
			showBulkOutcome("edit", { done: updated, failed: failures.map(({ name, message }) => ({ name, error: message || "Failed" })) })
		} else {
			bulkNotice.value = `${updated.length} record${updated.length === 1 ? "" : "s"} updated.`
		}
	} catch (reason) {
		bulkError.value = { title: "Bulk edit failed", lines: [reason.message || "Failed"] }
	} finally {
		bulkActing.value = ""
		bulkEditApplying.value = false
	}
}

function requestBulkAction(action, candidates) {
	if (!candidates.length) return
	pendingBulkAction.value = action
	pendingBulkRows.value = [...candidates]
	showBulkConfirm.value = true
}

async function confirmBulkAction() {
	const action = pendingBulkAction.value
	const candidates = [...pendingBulkRows.value]
	showBulkConfirm.value = false
	await runBulkAction(action, candidates)
}

function performBulkAction(action, row) {
	if (action === "submit") return submitDoc(props.doctype, row.name, row.modified)
	if (action === "cancel") return cancelDoc(props.doctype, row.name, row.modified)
	return deleteDoc(props.doctype, row.name)
}

function showBulkOutcome(action, result) {
	if (result?.notice && !result.failed?.length) {
		bulkNotice.value = result.notice
		return
	}
	const outcome = bulkOutcome(action, result, customBulkAction(action))
	if (!result.failed.length) {
		bulkNotice.value = outcome.notice
		return
	}
	bulkResult.value = outcome
	showBulkResult.value = true
}

async function runCustomBulkAction(definition, candidates) {
	bulkProgress.value = `Processing ${candidates.length}…`
	try {
		return await definition.run(candidates)
	} catch (reason) {
		return { done: [], failed: candidates.map((row) => ({ name: row.name, error: reason?.message || "Failed" })) }
	}
}

async function runBulkAction(action, candidates) {
	if (!candidates.length) return
	bulkActing.value = action
	bulkError.value = null
	bulkNotice.value = ""
	try {
		const custom = customBulkAction(action)
		const result = custom
			? await runCustomBulkAction(custom, candidates)
			: await runBulkRows(candidates, (row) => performBulkAction(action, row), (index, count) => {
				bulkProgress.value = `Processing ${index} of ${count}…`
			})
		await refreshAfterBulk()
		showBulkOutcome(action, result)
	} finally {
		bulkActing.value = ""
		bulkProgress.value = ""
		pendingBulkAction.value = ""
		pendingBulkRows.value = []
	}
}

const clickFilterFieldnames = computed(() => new Set([
	...filterFields.value.filter((field) => field.doctype === props.doctype).map((field) => field.fieldname),
	...standardFilterFields.value.map((field) => field.fieldname),
	effectiveStatusField.value,
].filter(Boolean)))

function canClickFilter(column, row) {
	return Boolean(
		metadataReady.value &&
		hasFilterValue(row?.[column.fieldname]) &&
		clickFilterFieldnames.value.has(column.fieldname) &&
		isClickFilterColumn(column, { isStatus: isStatusColumn(column) }),
	)
}

/** Desk's click-to-filter: the clicked value becomes `field = value`, replacing that field's equality filter. */
function cellValueClicked(event, column, row) {
	if (!canClickFilter(column, row)) return
	event.stopPropagation()
	const fieldname = column.fieldname
	const value = clickFilterValue(column, row[fieldname])
	if (fieldname === effectiveStatusField.value && statusTabs.value.length) return selectStatus(String(value))
	const advanced = replaceEqualityFilter(advancedFilters.value, props.doctype, fieldname, value)
	const standardField = standardFilterFields.value.find((field) => field.fieldname === fieldname)
	if (!standardField) return filtersApplied(advanced)
	const remaining = advanced.slice(0, -1)
	if (remaining.length !== advancedFilters.value.length) {
		advancedFilters.value = remaining
		emit("update:advancedFilters", cloneFilters(remaining))
	}
	applyQuickFilter(fieldname, standardField.fieldtype === "Date" ? dateRangeValue(value) : value)
}

function applyQuickFilter(fieldname, value) {
	if (quickFilterTimer) {
		clearTimeout(quickFilterTimer)
		quickFilterTimer = null
	}
	quickFilters.value = { ...quickFilters.value, [fieldname]: value }
	appliedQuickFilters.value = { ...quickFilters.value }
	resetPaging()
	reload(true)
}

/** Stages the visible equality filters for a new document opened from the toolbar, like Desk's route_options. */
function stageFilterDefaults() {
	const excludedFieldnames = [activeWorkflow.value?.state_field].filter(Boolean)
	const filters = allFilters({ expand: false, includeBase: false })
	stageNewDocumentDefaults(props.doctype, equalityFilterDefaults(filters, props.doctype, metaFields.value, { excludedFieldnames }), route.fullPath)
}

function rowClicked(event) {
	const target = event?.originalEvent?.target
	if (target?.closest?.(".p-checkbox, .p-selection-column, button, a, input, textarea, select")) return
	if (props.clickable) emit("row-click", event.data, navigationSnapshot(event.data))
}

function openRow(row) {
	if (props.clickable) emit("row-click", row, navigationSnapshot(row))
}

function navigationSnapshot(row) {
	if (!route.name) return null
	saveScrollState()
	const rowIndex = rows.value.findIndex((candidate) => candidate === row || candidate?.name === row?.name)
	if (rowIndex < 0) return null
	const direction = sortOrder.value === 1 ? "asc" : "desc"
	return createListNavigationState({
		sourceRouteName: String(route.name),
		sourceFullPath: route.fullPath,
		doctype: props.doctype,
		filters: allFilters(),
		baseFilters: baseFilters(),
		advancedFilters: advancedFilters.value,
		quickFilters: appliedQuickFilters.value,
		status: activeStatus.value,
		search: appliedSearch.value,
		sortField: sortField.value,
		sortOrder: direction,
		orderBy: deterministicOrder(sortField.value, direction),
		pageStart: 0,
		pageSize: pageSize.value,
		globalIndex: rowIndex,
		total: total.value,
	})
}

function restoreNavigationState() {
	if (!props.navigationEnabled || !route.name || typeof window === "undefined") return
	const key = navigationStorageKey(String(route.name), props.doctype)
	if (restoredNavigationKey === key) return
	const state = readNavigationState(window.sessionStorage, key)
	if (!state || state.sourceRouteName !== String(route.name) || state.doctype !== props.doctype) return
	restoredNavigationKey = key
	search.value = state.search
	appliedSearch.value = state.search
	advancedFilters.value = state.advancedFilters
	quickFilters.value = { ...state.quickFilters }
	appliedQuickFilters.value = { ...state.quickFilters }
	activeStatus.value = state.status
	sortField.value = state.sortField
	sortOrder.value = state.sortOrder === "asc" ? 1 : -1
}

function rowClass(row) {
	const classes = ["premium-list-row"]
	if (props.clickable) classes.push("premium-list-row--clickable")
	if (isHighlighted(row?.name)) classes.push("list-row--live-changed")
	if (effectiveStatusField.value && hasFilterValue(row?.[effectiveStatusField.value])) {
		const value = row[effectiveStatusField.value]
		const option = effectiveStatusOptions.value.find((candidate) => String(typeof candidate === "string" ? candidate : candidate.value) === String(value))
		const label = typeof option === "string" ? option : option?.label
		classes.push(`premium-list-row--${option?.tone || statusTone(label || value)}`)
	}
	return classes.join(" ")
}

function isStatusColumn(column) {
	return [effectiveStatusField.value, "docstatus", "status", "workflow_state"]
		.filter(Boolean)
		.includes(column?.fieldname)
}

function isImageColumn(column) {
	return ["Attach Image", "Signature"].includes(column?.fieldtype)
}

function statusTone(status) {
	return listStatusTone(status)
}

function displayValue(value, column, row = {}) {
	if (value === null || value === undefined || value === "") return "—"
	if (column.fieldtype === "Check") return Number(value) ? "Yes" : "No"
	if (Array.isArray(value)) return value.join(", ")
	if (["Date", "Datetime"].includes(column.fieldtype)) return formatDisplayByFieldtype(value, column.fieldtype)
	if (column.fieldtype === "Currency") {
		const reference = currencyReferenceField(column, currencyFields.value)
		const currency = reference ? row?.[reference] : ""
		const amount = Number(value).toLocaleString("en-IN", { maximumFractionDigits: 2 })
		return currency ? `${currency} ${amount}` : amount
	}
	if (["Int", "Float"].includes(column.fieldtype) && Number.isFinite(Number(value))) {
		return Number(value).toLocaleString("en-IN", { maximumFractionDigits: column.fieldtype === "Int" ? 0 : 3 })
	}
	if (column.fieldtype === "Percent" && Number.isFinite(Number(value))) return `${Number(value).toLocaleString("en-IN", { maximumFractionDigits: 2 })}%`
	return value
}

function columnLabel(column) {
	if (column.fieldname === "name") return props.nameColumnLabel
	return props.columnLabels[column.fieldname] || column.label
}

function isNumericColumn(column) {
	return ["Int", "Float", "Currency", "Percent"].includes(column?.fieldtype)
}

watch(search, () => {
	if (searchTimer) clearTimeout(searchTimer)
	searchTimer = setTimeout(() => {
		searchTimer = null
		applySearch()
	}, 300)
})

function modifiedLabel(row) {
	return prettyDate(row?.modified, { now: now.value })
}

function modifiedTitle(row) {
	const timestamp = formatFullDateTime(row?.modified)
	return timestamp ? `Last updated ${prettyDate(row.modified, { now: now.value, mini: false })} · ${timestamp}` : ""
}

onBeforeUnmount(() => {
	// Invalidates every in-flight load so no response lands after unmount.
	loadSequence += 1
	loadMoreObserver?.disconnect()
	if (searchTimer) clearTimeout(searchTimer)
	if (quickFilterTimer) clearTimeout(quickFilterTimer)
})

defineExpose({ refresh, clearSelection })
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
	gap: 12px;
	width: 100%;
	background: transparent;
	border: 0;
	border-radius: 0;
	box-shadow: none;
}

.common-list-view--viewport-bounded {
	display: flex;
	height: calc(100dvh - var(--erp-shell-header-height) - 42px);
	min-height: 0;
	overflow: hidden;
	flex-direction: column;
}

.common-list-view--viewport-bounded > :not(.list-table-frame) {
	flex: 0 0 auto;
}

.common-list-view--viewport-bounded .list-table-frame {
	min-height: 0;
	flex: 1 1 auto;
}

.common-list-view--viewport-bounded :deep(.premium-list-table) {
	display: flex;
	height: 100%;
	min-height: 0;
	flex-direction: column;
}

.common-list-view--viewport-bounded :deep(.premium-list-table .p-datatable-table-container) {
	min-height: 0;
	overflow: auto;
	flex: 1 1 auto;
}

@media (min-width: 1025px) {
	.common-list-view--viewport-bounded.common-list-view--empty {
		height: auto;
		overflow: visible;
	}

	.common-list-view--viewport-bounded.common-list-view--empty .list-table-frame {
		height: 252px;
		min-height: 252px;
		flex: none;
	}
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

.list-title-block::before { content: none; }

.list-title-block h1 {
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
	transition:
		border-color var(--erp-transition-fast),
		box-shadow var(--erp-transition-base);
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
	transition:
		color var(--erp-transition-fast),
		border-color var(--erp-transition-fast),
		box-shadow var(--erp-transition-base),
		background var(--erp-transition-fast);
}

.list-toolbar__actions :deep(.p-button:not(:disabled):hover) {
	background: var(--erp-surface-hover);
	border-color: var(--erp-accent-border);
	box-shadow: none;
}

.list-toolbar__actions :deep(.p-button.list-filter-action--active),
.list-toolbar__actions :deep(.p-button.list-filter-action--active:not(:disabled):hover) {
	color: var(--erp-accent-ink);
	background: var(--erp-accent-soft);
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
	transition: border-color var(--erp-transition-fast);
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
	margin-left: -4px;
	padding: 0;
	flex: 0 0 auto;
	color: var(--erp-accent-ink);
	background: transparent;
	border-color: transparent;
}

.list-toolbar__actions :deep(.p-button.list-clear-filter-action:not(:disabled):hover) {
	color: var(--erp-accent-ink);
	background: var(--erp-accent-soft);
	border-color: transparent;
}

.list-filter-action :deep(.p-badge) {
	min-width: 23px;
	min-height: 0;
	height: auto;
	padding: 1px 7px;
	color: var(--erp-accent-ink);
	font-size: var(--erp-font-size-min);
	font-weight: 600;
	line-height: var(--erp-line-height-body);
	background: var(--erp-surface);
	border-radius: var(--erp-pill-radius);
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
	box-shadow: var(--erp-shadow-button);
}

.bulk-message {
	display: grid;
	gap: 4px;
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

.list-live-error,
.list-live-hint {
	display: flex;
	align-items: center;
	gap: 8px;
	color: var(--erp-warning);
	font-size: var(--erp-font-size-caption);
}

.list-live-hint { color: var(--erp-text-muted); }

:deep(.premium-list-table .p-datatable-tbody > tr.list-row--live-changed > td),
.mobile-list-record.list-row--live-changed {
	background-color: var(--erp-accent-soft);
}

@media (prefers-reduced-motion: no-preference) {
	:deep(.premium-list-table .p-datatable-tbody > tr.list-row--live-changed > td),
	.mobile-list-record.list-row--live-changed {
		animation: list-row-live-fade 1.6s ease-out forwards;
	}
}

@keyframes list-row-live-fade {
	from { background-color: var(--erp-accent-soft); }
	to { background-color: transparent; }
}

.bulk-message span {
	font-size: var(--erp-font-size-caption);
}

.bulk-bar {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 12px;
	padding: 11px 14px;
	background: var(--list-accent-soft);
	border: 1px solid color-mix(in srgb, var(--list-accent) 25%, var(--erp-surface));
	border-radius: var(--erp-control-radius);
}

:global(.list-bulk-menu.p-menu) { min-width: 196px; padding: 6px; font-family: var(--erp-font-family); font-size: var(--erp-font-size-caption); background: var(--erp-surface); border: 1px solid var(--erp-border-strong); border-radius: var(--erp-panel-radius); box-shadow: var(--erp-shadow-dialog); }
:global(.list-bulk-menu .p-menu-item-content) { border-radius: 7px; }
:global(.list-bulk-menu .p-menu-item-link) { gap: 9px; padding: 9px 10px; color: var(--erp-text); }
:global(.list-bulk-menu .p-menu-item-icon) { color: var(--erp-text-muted); font-size: 0.82rem; }
:global(.list-bulk-menu .p-menu-item-content:hover) { background: var(--erp-accent-soft); }

.bulk-bar__summary,
.bulk-bar__actions {
	display: flex;
	align-items: center;
	gap: 8px;
	flex-wrap: wrap;
}

.bulk-bar__summary strong {
	color: var(--list-accent-dark);
	font-size: var(--erp-font-size-caption);
}

.bulk-bar__summary span {
	padding: 3px 7px;
	color: var(--list-muted);
	font-size: var(--erp-font-size-min);
	font-weight: 700;
	background: var(--erp-surface);
	border: 1px solid var(--erp-border);
	border-radius: var(--erp-pill-radius);
}

.bulk-edit-form {
	display: grid;
	gap: 16px;
}

.bulk-edit-selection {
	width: fit-content;
	padding: 5px 9px;
	color: var(--list-accent-dark);
	font-size: var(--erp-font-size-min);
	font-weight: 700;
	background: var(--list-accent-soft);
	border-radius: 999px;
}

.bulk-edit-field {
	display: grid;
	gap: 6px;
	color: var(--erp-text-secondary);
	font-size: var(--erp-font-size-caption);
	font-weight: 600;
}

.bulk-edit-help {
	margin-top: -8px;
	color: var(--list-muted);
	font-size: var(--erp-font-size-min);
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
	border-radius: 0;
	scroll-padding-inline: 12px;
	flex-shrink: 0;
}

.list-status-tabs:focus-visible {
	outline: 2px solid var(--erp-accent);
	outline-offset: -2px;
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
	box-shadow: none;
	cursor: pointer;
	transition:
		color var(--erp-transition-fast),
		background var(--erp-transition-fast),
		box-shadow var(--erp-transition-base);
}

.list-status-tab:hover {
	color: var(--erp-text);
	background: var(--erp-surface-hover);
}

.list-status-tab:focus-visible {
	outline: 2px solid var(--erp-accent);
	outline-offset: -2px;
}

.list-status-tab--active {
	color: var(--erp-text);
	font-weight: 600;
	background: transparent;
	box-shadow: inset 0 -2px 0 var(--erp-accent);
}

.list-status-tab__dot {
	width: 6px;
	height: 6px;
	flex: 0 0 auto;
	background: var(--erp-text-muted);
	border-radius: 50%;
}

.list-status-tab__dot.success {
	background: var(--erp-success);
}

.list-status-tab__dot.danger {
	background: var(--erp-danger);
}

.list-status-tab__dot.warning {
	background: var(--erp-attention);
}

.list-status-tab__dot.info {
	background: var(--erp-info);
}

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

.list-table-frame {
	position: relative;
	overflow: hidden;
	background: var(--list-surface);
	border: 1px solid var(--list-line);
	border-radius: var(--erp-panel-radius);
	box-shadow: inset 0 1px 0 rgb(255 255 255 / 72%);
}

@media (max-width: 900px) {
	.list-table-frame::after {
		position: absolute;
		z-index: calc(var(--erp-layer-sticky) + 1);
		top: 0;
		right: 0;
		bottom: 0;
		width: 15px;
		background: linear-gradient(to right, transparent, rgb(16 24 40 / 8%));
		content: "";
		pointer-events: none;
	}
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
	font-weight: 400;
	font-variant-numeric: tabular-nums;
	border: 0;
	border-bottom: 1px solid var(--erp-border-subtle);
	transition:
		background var(--erp-transition-fast),
		box-shadow var(--erp-transition-base);
}

:deep(.premium-list-table .p-datatable-tbody > tr:last-child > td) {
	border-bottom: 0;
}

:deep(.premium-list-table .p-datatable-tbody > tr > td:has(.list-row-open)),
:deep(.premium-list-table .p-datatable-tbody > tr > td:has(.p-checkbox)) {
	padding-block: 2px;
}

:deep(.premium-list-table .p-datatable-tbody > tr:not(.p-datatable-empty-message):hover > td) {
	background: var(--erp-accent-soft);
}

:deep(.premium-list-table .p-datatable-tbody > tr:not(.p-datatable-empty-message):hover > td:first-child) {
	box-shadow: inset 3px 0 0 var(--erp-accent);
}

:deep(.premium-list-table .p-datatable-tbody > tr.p-datatable-row-selected:not(.p-datatable-empty-message) > td) {
	background: var(--erp-accent-100);
}

:deep(.premium-list-table .p-datatable-tbody > tr.p-datatable-empty-message > td) {
	padding: 0;
	background: var(--erp-surface);
	box-shadow: none;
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

.list-link-value--lot {
	color: var(--erp-accent-ink);
}

.list-plain-value {
	color: var(--erp-text-secondary);
	font-weight: 400;
}

.list-status-value {
	display: inline-flex;
	max-width: 100%;
}

.list-filter-value {
	width: fit-content;
	cursor: pointer;
	border-radius: 4px;
	text-decoration-color: transparent;
	transition: color .12s ease, text-decoration-color .12s ease;
}

.list-filter-value:hover {
	color: var(--erp-accent-ink);
	text-decoration: underline dotted;
	text-decoration-color: currentColor;
	text-underline-offset: 3px;
}

.list-status-value.list-filter-value:hover {
	opacity: .82;
}

.list-image-value {
	display: block;
	width: 48px;
	height: 36px;
	object-fit: contain;
	background: var(--erp-surface-muted);
	border: 1px solid var(--list-line);
	border-radius: 4px;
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
	width: 56px;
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
	transition:
		color var(--erp-transition-fast),
		background var(--erp-transition-fast),
		border-color var(--erp-transition-fast);
}

:deep(.premium-list-table .p-checkbox) {
	display: grid;
	width: 28px;
	height: 28px;
	place-items: center;
}

:deep(.premium-list-table .p-checkbox-box) {
	width: 18px;
	height: 18px;
}

.list-row-open:hover {
	color: var(--erp-accent);
	background: var(--erp-accent-soft);
	border-color: var(--erp-accent-border);
}

.list-row-open:focus-visible {
	color: var(--erp-accent);
	background: var(--erp-accent-soft);
	border-color: var(--erp-accent);
	outline: 2px solid var(--erp-accent);
	outline-offset: 2px;
}

.list-row-chevron {
	color: var(--erp-text-subtle);
	font-size: var(--erp-font-size-min);
	transition:
		color var(--erp-transition-fast),
		transform var(--erp-transition-transform);
}

:deep(.premium-list-row--clickable) {
	cursor: pointer;
}

:deep(.premium-list-row--clickable:hover) .list-row-chevron {
	color: var(--list-accent);
}

@media (hover: hover) and (prefers-reduced-motion: no-preference) {
	:deep(.premium-list-row--clickable:hover) .list-row-chevron {
		transform: translateX(2px);
	}
}

:deep(.premium-list-table .p-datatable-tbody > tr.premium-list-row--clickable:has(.list-row-open:focus-visible) > td) {
	background: var(--erp-accent-soft);
}

:deep(.premium-list-table .p-datatable-tbody > tr.premium-list-row--clickable:has(.list-row-open:focus-visible) > td:first-child) {
	box-shadow: inset 3px 0 0 var(--erp-accent);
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

@media (pointer: coarse) {
	.list-status-tab {
		min-height: 44px;
	}

	.list-row-open,
	:deep(.premium-list-table .p-checkbox) {
		width: 44px;
		height: 44px;
	}

	.list-load-status :deep(.list-load-more) {
		min-height: 44px;
	}
}

:deep(.premium-list-table .p-checkbox-box) {
	border-color: var(--erp-border-strong);
	border-radius: 6px;
	box-shadow: var(--erp-shadow-xs);
}

:deep(.premium-list-table .p-checkbox-checked .p-checkbox-box) {
	background: var(--list-accent);
	border-color: var(--list-accent);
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
	.common-list-view--viewport-bounded {
		height: auto;
		min-height: calc(100dvh - var(--erp-shell-header-height) - 76px);
		overflow: visible;
	}

	.common-list-view--viewport-bounded .list-table-frame,
	.common-list-view--viewport-bounded.common-list-view--filters-open .list-table-frame {
		min-height: 0;
		flex: none;
	}

	.common-list-view--viewport-bounded :deep(.premium-list-table) {
		height: auto;
	}

	.common-list-view--viewport-bounded :deep(.premium-list-table .p-datatable-table-container) {
		overflow-x: auto;
		overflow-y: visible;
	}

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

	.list-table-frame::after {
		display: none;
	}

	.common-list-view--viewport-bounded :deep(.premium-list-table),
	:global(.premium-list-table) {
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

	.list-load-error {
		grid-template-columns: auto minmax(0, 1fr);
	}

	.list-load-error :deep(.p-button) {
		grid-column: 1 / -1;
		width: 100%;
		min-height: 44px;
	}

	.mobile-list-record--clickable {
		cursor: pointer;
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

	.mobile-list-record__header--without-selection {
		grid-template-columns: minmax(0, 1fr) auto auto !important;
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
		font-size: var(--erp-font-size-caption);
		cursor: pointer;
		place-items: center;
	}

	.mobile-list-record__open:hover {
		background: var(--erp-surface-hover);
		color: var(--erp-accent-dark);
	}

	.mobile-list-record__select {
		display: grid;
		width: 44px;
		height: 44px;
		cursor: pointer;
		place-items: center;
	}

	.mobile-list-record__select input {
		width: 18px;
		height: 18px;
		accent-color: var(--erp-accent);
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

	.mobile-list-record__identity strong,
	.mobile-list-record__facts strong {
		overflow: hidden;
		color: var(--erp-text);
		font-size: var(--erp-font-size-table);
		font-weight: 600;
		text-overflow: ellipsis;
		white-space: nowrap;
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
		font-family: var(--erp-font-family);
		font-size: var(--erp-font-size-body);
	}

	.mobile-list-record__facts {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr));
		gap: 8px;
	}

	.mobile-list-record__actions {
		display: flex;
		justify-content: flex-end;
		gap: 6px;
		padding-top: 2px;
	}

	.mobile-list-record__actions :deep(.p-button) {
		min-width: 44px;
		min-height: 44px;
	}

	.mobile-list-empty {
		margin: 12px;
	}

	.list-page-head {
		align-items: stretch;
		flex-direction: column;
	}

	.list-toolbar__actions {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 8px;
		justify-content: stretch;
		padding: 0;
	}

	.list-toolbar__primary {
		display: flex;
		grid-column: 1 / -1;
		grid-row: 2;
		flex-wrap: wrap;
		gap: 8px;
	}

	.list-toolbar__primary:empty {
		display: none;
	}

	.list-toolbar__secondary {
		display: grid;
		grid-column: 1 / -1;
		grid-row: 3;
		grid-template-columns: minmax(0, 1fr) 44px minmax(0, 1fr) 44px;
		grid-auto-flow: dense;
		gap: 6px;
	}

	.list-toolbar__secondary :deep(.list-filter-action) { grid-column: 1; }
	.list-toolbar__secondary :deep(.list-clear-filter-action) { grid-column: 2; margin-left: 0; }
	.list-toolbar__secondary :deep(.list-columns-action) { grid-column: 3; }
	.list-toolbar__secondary :deep(.p-button[aria-label="Refresh"]) { grid-column: 4; }

	.list-sort-group {
		grid-column: 1 / -1;
		height: 44px;
	}

	.list-sort-field {
		flex: 1;
	}

	.list-sort-group :deep(.p-button[aria-label^="Sort "]) {
		width: 44px;
		flex: 0 0 auto;
	}

	.list-search :deep(input) {
		width: 100%;
		min-height: 44px;
	}

	.list-toolbar__secondary :deep(.p-button) {
		min-width: 0;
		padding-inline: 8px;
		gap: 5px;
	}

	.list-toolbar__secondary :deep(.p-button[aria-label="Refresh"]),
	.list-toolbar__secondary :deep(.list-clear-filter-action) {
		width: 44px;
		padding-inline: 0;
	}


	.list-search {
		grid-column: 1;
		grid-row: 1;
		width: 100%;
	}

	.list-toolbar__primary :deep(.p-button),
	.list-toolbar__secondary :deep(.p-button) {
		justify-content: center;
		width: 100%;
		min-height: 44px;
	}

	.list-toolbar__primary :deep(.p-button) {
		width: 100%;
		min-width: 0;
		flex: 1 1 auto;
		padding-inline: 14px;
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

	.bulk-bar,
	.bulk-bar__actions {
		align-items: stretch;
		flex-direction: column;
	}

	.bulk-bar__actions :deep(.p-button) {
		justify-content: center;
		width: 100%;
		min-height: 44px;
	}

	.list-status-tab {
		min-height: 44px;
	}
}

@media (max-width: 640px) {
	.mobile-list-record {
		gap: 4px;
		padding: 8px 12px;
	}

	.mobile-list-record > header {
		align-items: start;
		gap: 8px;
	}

	.mobile-list-record__select,
	.mobile-list-record__open {
		width: 36px;
		height: 40px;
		margin-block: -9px;
	}

	.mobile-list-record__select {
		margin-left: -8px;
	}

	.mobile-list-record__open {
		margin-right: -10px;
	}

	.mobile-list-record__select input {
		width: 16px;
		height: 16px;
	}

	.mobile-list-record__doctype {
		display: none;
	}

	.mobile-list-record__identity strong {
		overflow: visible;
		font-size: 0.9375rem;
		line-height: 22px;
		white-space: normal;
		overflow-wrap: anywhere;
	}

	.mobile-list-record__modified {
		line-height: 22px;
	}

	.mobile-list-record__facts {
		grid-template-columns: repeat(2, auto);
		justify-content: start;
		gap: 2px 12px;
	}

	.mobile-list-record__facts > div {
		display: flex;
		overflow: hidden;
		align-items: baseline;
		gap: 5px;
	}

	.mobile-list-record__facts > div > span:first-child {
		flex: 0 4 auto;
		overflow: hidden;
		min-width: 2ch;
		font-size: var(--erp-font-size-caption);
		font-weight: 500;
		letter-spacing: 0;
		text-overflow: ellipsis;
		text-transform: none;
		white-space: nowrap;
	}

	.mobile-list-record__facts strong {
		flex: 0 1 auto;
		min-width: 0;
		line-height: 20px;
	}
}

</style>

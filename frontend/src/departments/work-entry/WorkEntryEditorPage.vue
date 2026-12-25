<template>
	<DepartmentPage :title="pageTitle" :back-to="backTo" :back-label="backLabel" :show-title="false" flat full-width inline-navigation>
		<ListPageSkeleton v-if="initializing" />
		<WorkspaceLoadError v-else-if="initError" :message="initError" :loading="initializing" @retry="init" />

		<section v-else class="erp-card erp-editor-shell we-editor-shell" aria-label="Work Entry editor">
			<header class="erp-editor-header we-editor-header">
				<div class="we-editor-leading">
					<InlinePageNavigation />
					<DocumentStepButtons
						v-if="docName && (adjacentEntries.previous || adjacentEntries.next)"
						document-label="work entry"
						:previous-name="adjacentEntries.previous?.name || ''"
						:next-name="adjacentEntries.next?.name || ''"
						:disabled="saving || initializing"
						@previous="goToEntry(adjacentEntries.previous)"
						@next="goToEntry(adjacentEntries.next)"
					/>
					<div class="we-editor-identity">
						<span>{{ headerSubtitle }}</span>
						<h1 class="erp-doc-title">
							<DocumentNameCopy v-if="docName" :name="docName" />
							<template v-else>New Work Entry</template>
						</h1>
					</div>
					<DocumentStatusBadge :label="statusLabel" :tone="statusTone" />
					<span class="we-save-state" :class="saveStateClass">{{ saveStateText }}</span>
				</div>

				<div class="erp-editor-actions we-editor-actions">
					<template v-if="isCancelled">
						<Button
							label="Print"
							icon="pi pi-print"
							severity="secondary"
							outlined
							:disabled="saving"
							@click="openPrintDialog"
						/>
						<Button
							v-if="canDelete && docName"
							label="Delete"
							icon="pi pi-trash"
							severity="danger"
							outlined
							:disabled="saving"
							@click="openConfirm('delete')"
						/>
					</template>

					<template v-else-if="isSubmitted">
						<Button
							label="Print"
							icon="pi pi-print"
							severity="secondary"
							outlined
							:disabled="saving"
							@click="openPrintDialog"
						/>
						<Button
							v-if="canCancel"
							label="Cancel"
							icon="pi pi-times"
							severity="danger"
							outlined
							:disabled="saving"
							@click="openConfirm('cancel')"
						/>
					</template>

					<template v-else>
						<Button
							v-if="docName && canDelete"
							label="Delete"
							icon="pi pi-trash"
							severity="danger"
							text
							:disabled="saving"
							@click="openConfirm('delete')"
						/>
						<Button
							:label="docName ? 'Save' : 'Save as Draft'"
							icon="pi pi-save"
							severity="secondary"
							outlined
							:loading="saving && activeAction === 'save'"
							:disabled="saving"
							@click="saveDraft"
						/>
						<Button
							label="Submit"
							icon="pi pi-check"
							:loading="saving && activeAction === 'submit'"
							:disabled="saving"
							@click="requestSubmit"
						/>
					</template>
				</div>
			</header>

			<div class="we-editor-body">
				<Message
					v-if="undoDeletedRow"
					severity="warn"
					closable
					@close="undoDeletedRow = null"
				>
					<div class="we-undo-message">
						<span>{{ deletedRowNotice }}</span>
						<Button label="Undo" size="small" text @click="undoDeleteRow" />
					</div>
				</Message>

				<Message v-if="errorBannerItems.length" severity="error" :closable="false">
					<div class="we-error-list">
						<strong>
							Can't {{ triedAction }} — {{ errorBannerItems.length }}
							{{ errorBannerItems.length === 1 ? "problem" : "problems" }} to fix
						</strong>
						<ul>
							<li v-for="(item, idx) in errorBannerItems" :key="idx" :class="{ 'we-error-list__warn': item.warn }">
								<strong v-if="item.prefix">{{ item.prefix }}</strong> {{ item.text }}
							</li>
						</ul>
					</div>
				</Message>

				<!-- 2-Column Top Grid -->
				<div class="we-editor-grid">
					<section class="erp-card we-panel">
						<header class="erp-section-header we-panel__header">
							<h2>Entry Details</h2>
						</header>
						<div class="we-form-grid" :class="isCuttingDoc ? 'we-form-grid--3col' : 'we-form-grid--manual'">
							<div class="we-form-field">
								<label class="erp-field-label">
									Employee <span class="erp-required-mark" aria-hidden="true">*</span>
								</label>
								<div v-if="isReadOnly" class="we-ro-value we-ro-value--emp" :title="employeeHeaderLabel">
									<strong class="we-ro-emp-name">{{ (form.employee_name && form.employee_name !== form.employee) ? form.employee_name : (form.employee || "—") }}</strong>
									<span v-if="form.employee && form.employee_name && form.employee_name !== form.employee" class="we-ro-emp-id">({{ form.employee }})</span>
								</div>
								<WorkEntryEmployeeCombo
									v-else
									:model-value="form.employee"
									:employee-name="form.employee_name"
									:employee-designation="form.employee_designation"
									:local-all-active="isCuttingDoc"
									:designations="isCuttingDoc ? null : allowedDesignations"
									:bad="showErrors && !form.employee"
									placeholder="Search Employee"
									@update:model-value="onEmployeeIdUpdate"
									@select="onEmployeeSelect"
									@clear="onEmployeeClear"
								/>
							</div>

							<div class="we-form-field">
								<label class="erp-field-label" for="we-ed-date">
									Date <span class="erp-required-mark" aria-hidden="true">*</span>
								</label>
								<div v-if="isReadOnly" class="we-ro-value">{{ formatDdmmyyyy(form.date) }}</div>
								<DateField
									v-else
									input-id="we-ed-date"
									v-model="form.date"
									aria-label="Date"
									:invalid="showErrors && !form.date"
									required
									@change="markDirty"
								/>
							</div>

							<div class="we-form-field">
								<label class="erp-field-label" for="we-ed-unit">Unit</label>
								<div v-if="isReadOnly" class="we-ro-value">{{ form.unit || "—" }}</div>
								<Select
									v-else
									input-id="we-ed-unit"
									v-model="form.unit"
									:options="unitList"
									fluid
									aria-label="Unit"
									@change="markDirty"
								/>
							</div>

							<div v-if="!isCuttingDoc" class="we-form-field">
								<label class="erp-field-label" for="we-ed-advance">Advance (₹)</label>
								<div v-if="isReadOnly" class="we-ro-value we-num">{{ formatCurrency(form.advance) }}</div>
								<InputText
									v-else
									id="we-ed-advance"
									v-model="advanceDraft"
									fluid
									inputmode="decimal"
									placeholder="0.00"
									class="we-num-input"
									@blur="commitAdvance"
									@keydown.enter.prevent="onAdvanceEnter"
								/>
							</div>
						</div>
					</section>

					<section class="erp-card we-panel">
						<header class="erp-section-header we-panel__header">
							<h2>Summary</h2>
						</header>
						<div class="we-summary-grid">
							<div class="we-summary-tile">
								<span class="we-summary-tile__label">Rows</span>
								<strong class="we-summary-tile__val">{{ totals.count }}</strong>
							</div>
							<div class="we-summary-tile">
								<span class="we-summary-tile__label">Total Qty</span>
								<strong class="we-summary-tile__val">{{ totals.qtyByUom }}</strong>
							</div>
							<div class="we-summary-tile we-summary-tile--total">
								<span class="we-summary-tile__label">Total Value</span>
								<strong class="we-summary-tile__val we-summary-tile__val--big">{{ formatCurrency(totals.amount) }}</strong>
								<span v-if="!isCuttingDoc && form.advance > 0" class="we-summary-tile__sub">
									Advance {{ formatCurrency(form.advance) }}
								</span>
							</div>
							<div class="we-summary-status">
								<Tag :severity="summaryTagSeverity" :value="summaryStat.text" />
							</div>
						</div>
					</section>
				</div>

				<!-- Work Rows Card -->
				<section class="erp-card we-rows-card">
					<header class="erp-section-header we-rows-card__header">
						<div class="we-rows-card__title">
							<h2>Work Rows</h2>
							<span v-if="!isReadOnly && !form.employee" class="we-rows-card__hint">
								Select an employee first to add rows
							</span>
						</div>
						<Button
							v-if="!isReadOnly"
							label="Add Row"
							icon="pi pi-plus"
							size="small"
							:disabled="!form.employee"
							:title="form.employee ? 'Add a new work row' : 'Select an employee first'"
							@click="openAddRow"
						/>
					</header>

					<!-- Desktop Table -->
					<div class="we-desktop-only we-table-wrap">
						<table class="we-table">
							<thead>
								<tr>
									<th style="width: 40px">#</th>
									<th>Operation</th>
									<th>Lot</th>
									<th>Item</th>
									<th class="we-r">Qty</th>
									<th>UOM</th>
									<th class="we-r">Rate (₹)</th>
									<th class="we-r">Value (₹)</th>
									<th v-if="!isReadOnly" style="width: 84px" />
								</tr>
							</thead>
							<tbody>
								<tr v-if="!form.work_details.length">
									<td :colspan="isReadOnly ? 8 : 9" class="we-empty-cell">
										No rows yet.
									</td>
								</tr>
								<template v-for="(row, idx) in form.work_details" :key="row._key">
									<tr
										:class="{
											'we-row-clickable': !isReadOnly,
											'we-row-bad': rowIsBad(idx),
											'we-row-has-msg': !isReadOnly && rowMessages(idx).length > 0,
										}"
										@click="!isReadOnly && openEditRow(idx)"
									>
										<td class="we-muted-cell">{{ idx + 1 }}</td>
										<td>{{ row.operation || "—" }}</td>
										<td>
											<span class="we-lot-link" :title="rowLotIpd(row) ? `${row.lot || ''} · ${rowLotIpd(row)}` : (row.lot || '')">
												{{ row.lot || "—" }}
											</span>
										</td>
										<td>
											<span class="we-item-cell" :title="row.item || ''">{{ row.item || "—" }}</span>
										</td>
										<td class="we-r we-num">
											<strong>{{ formatQty(row.qty) }}</strong>
										</td>
										<td>{{ row.uom || "Pcs" }}</td>
										<td class="we-r we-num" @click.stop>
											<template v-if="rowApprovedRate(row) !== null">
												{{ formatCurrency(rowApprovedRate(row)) }}
											</template>
											<template v-else-if="rowRateRecord(row)?.status === 'Pending'">
												<Tag
													severity="warn"
													value="Pending approval"
													:title="`Waiting for ${rowRateRecord(row).approver || 'manager'}`"
												/>
											</template>
											<template v-else-if="rowRateRecord(row)?.status === 'Expired'">
												<span class="we-rate-inline">
													<Tag severity="secondary" value="Expired" />
													<Button
														v-if="!isReadOnly"
														label="Request rate"
														size="small"
														outlined
														@click="openRequestRateForRow(row)"
													/>
												</span>
											</template>
											<template v-else-if="rowRateRecord(row)?.status === 'Rejected'">
												<span class="we-rate-inline">
													<Tag
														severity="danger"
														value="Rejected"
														:title="rowRateRecord(row).rejection_reason || ''"
													/>
													<Button
														v-if="!isReadOnly"
														label="Request again"
														size="small"
														outlined
														@click="openRequestRateForRow(row)"
													/>
												</span>
												<div v-if="rowRateRecord(row).rejection_reason" class="we-cell-cap we-cell-cap--danger">
													{{ rowRateRecord(row).rejection_reason }}
												</div>
											</template>
											<template v-else-if="row.item && row.operation && !isReadOnly">
												<Button
													label="Request rate"
													size="small"
													outlined
													@click="openRequestRateForRow(row)"
												/>
											</template>
											<span v-else class="we-dash">—</span>
										</td>
										<td class="we-r we-num">
											<strong v-if="rowApprovedRate(row) !== null">{{ formatCurrency(rowDisplayValue(row)) }}</strong>
											<span v-else class="we-dash">—</span>
										</td>
										<td v-if="!isReadOnly" @click.stop>
											<div class="we-row-actions">
												<Button
													icon="pi pi-pencil"
													severity="secondary"
													text
													rounded
													size="small"
													:aria-label="`Edit row ${idx + 1}`"
													title="Edit row"
													@click="openEditRow(idx)"
												/>
												<Button
													icon="pi pi-trash"
													severity="danger"
													text
													rounded
													size="small"
													:aria-label="`Delete row ${idx + 1}`"
													title="Delete row"
													@click="deleteRow(idx)"
												/>
											</div>
										</td>
									</tr>
									<tr v-if="!isReadOnly && rowMessages(idx).length" class="we-row-msg" :class="{ 'we-row-bad': rowIsBad(idx) }">
										<td />
										<td :colspan="isReadOnly ? 7 : 8" class="we-row-msg__list">
											<span v-for="(m, mi) in rowMessages(idx)" :key="mi" :class="m.cls">{{ m.text }}</span>
										</td>
									</tr>
								</template>
							</tbody>
							<tfoot>
								<tr>
									<td />
									<td colspan="3">Total</td>
									<td class="we-r we-num">{{ totals.qtyByUom }}</td>
									<td />
									<td />
									<td class="we-r we-num">{{ formatCurrency(totals.amount) }}</td>
									<td v-if="!isReadOnly" />
								</tr>
							</tfoot>
						</table>
					</div>

					<!-- Mobile Row Cards (<= 640px) -->
					<div class="we-mobile-only">
						<div v-if="!form.work_details.length" class="we-empty-cell">No rows yet.</div>
						<div v-else class="we-rcards">
							<article
								v-for="(row, idx) in form.work_details"
								:key="row._key"
								class="we-rcard"
								:class="{ 'we-rcard--clickable': !isReadOnly, 'we-rcard--bad': rowIsBad(idx) }"
								@click="!isReadOnly && openEditRow(idx)"
							>
								<div class="we-rcard__head">
									<strong>Row {{ idx + 1 }}</strong>
									<span class="we-op-chip">{{ row.operation || "No operation" }}</span>
									<span class="we-rcard__title">{{ [row.lot, row.item].filter(Boolean).join(" · ") || "Empty row" }}</span>
									<span class="we-rcard__spacer" />
									<template v-if="!isReadOnly">
										<Button
											icon="pi pi-pencil"
											severity="secondary"
											text
											rounded
											size="small"
											aria-label="Edit row"
											@click.stop="openEditRow(idx)"
										/>
										<Button
											icon="pi pi-trash"
											severity="danger"
											text
											rounded
											size="small"
											aria-label="Delete row"
											@click.stop="deleteRow(idx)"
										/>
									</template>
								</div>
								<div v-if="rowLotIpd(row)" class="we-rcard__sub">
									{{ rowLotIpd(row) }}
								</div>
								<div class="we-rcard__stats">
									<div>
										<span>Qty · {{ row.uom || "Pcs" }}</span>
										<strong class="we-num">{{ formatQty(row.qty) }}</strong>
									</div>
									<div class="we-rcard__rate" @click.stop>
										<span>Rate</span>
										<strong class="we-num">
											<template v-if="rowApprovedRate(row) !== null">{{ formatCurrency(rowApprovedRate(row)) }}</template>
											<Tag v-else-if="rowRateRecord(row)?.status === 'Pending'" severity="warn" value="Pending" />
											<Button
												v-else-if="row.item && row.operation && !isReadOnly"
												label="Request rate"
												size="small"
												outlined
												@click="openRequestRateForRow(row)"
											/>
											<span v-else class="we-dash">—</span>
										</strong>
									</div>
									<div>
										<span>Value</span>
										<strong class="we-num">{{ rowApprovedRate(row) !== null ? formatCurrency(rowDisplayValue(row)) : "—" }}</strong>
									</div>
								</div>
								<div v-if="!isReadOnly && rowMessages(idx).length" class="we-rcard__msgs we-row-msg__list">
									<span v-for="(m, mi) in rowMessages(idx)" :key="mi" :class="m.cls">{{ m.text }}</span>
								</div>
							</article>
						</div>
						<div class="we-rcard-total">
							<span>Total · {{ totals.count }} {{ totals.count === 1 ? "row" : "rows" }}</span>
							<strong class="we-num">{{ totals.qtyByUom }}</strong>
							<strong class="we-num">{{ formatCurrency(totals.amount) }}</strong>
						</div>
					</div>

					<footer class="we-rows-card__foot">
						<template v-if="isReadOnly">
							{{ isCancelled ? "Cancelled · Read-only" : isCuttingDoc ? "From YRP manual cutting · Read-only" : "Submitted · Read-only" }}
						</template>
						<template v-else>
							<Button
								label="Add Row"
								icon="pi pi-plus"
								size="small"
								severity="secondary"
								outlined
								:disabled="!form.employee"
								@click="openAddRow"
							/>
							<span v-if="!form.employee">Select an employee to add rows</span>
						</template>
					</footer>
				</section>

				<DocumentActivity
					v-if="docName"
					class="erp-card we-activity-card"
					doctype="SD YRP Work Entry"
					:name="docName"
					:record="activityRecord"
				/>
			</div>
		</section>

		<!-- Add/Edit Row Modal -->
		<WorkEntryRowDialog
			v-model:visible="rowDialogVisible"
			:edit-index="rowDialogIndex"
			:initial-row="rowDialogSeed"
			:existing-rows="form.work_details"
			:grn-options="grnOptions"
			:rate-map="rateMap"
			:allowed-operations="context.allowed_operations"
			:uoms="context.uoms"
			:employee-label="employeeHeaderLabel"
			:entry-date="form.date"
			@save="onRowDialogSave"
			@request-rate="openRequestRateForRow"
		/>

		<!-- Inline Request Rate Modal (Item & Operation LOCKED!) -->
		<WorkEntryRateDialog
			v-model:visible="rateDialogVisible"
			mode="request"
			:record="rateDialogRecord"
			:prefill="rateDialogPrefill"
			:locked="true"
			:context="context"
			:department-scope="props.departmentScope"
			@saved="onRateRequestSaved"
		/>

		<!-- Print Modal -->
		<WorkEntryPrintDialog
			v-model:visible="printVisible"
			:entries="[printableCurrentDoc]"
		/>

		<!-- Simple Confirm Modal -->
		<WorkEntryConfirmDialog
			v-model:visible="confirmVisible"
			:title="confirmState.title"
			:message="confirmState.message"
			:confirm-label="confirmState.confirmLabel"
			:severity="confirmState.severity"
			:busy="saving"
			@confirm="executeConfirm"
		/>
	</DepartmentPage>
</template>

<script setup>
import "./workEntry.css"

import Button from "primevue/button"
import InputText from "primevue/inputtext"
import Message from "primevue/message"
import Select from "primevue/select"
import Tag from "primevue/tag"
import { useToast } from "primevue/usetoast"
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"

import DepartmentPage from "../../components/DepartmentPage.vue"
import DateField from "../../components/common/DateField.vue"
import DocumentNameCopy from "../../components/common/DocumentNameCopy.vue"
import ListPageSkeleton from "../../components/common/ListPageSkeleton.vue"
import WorkspaceLoadError from "../../components/common/WorkspaceLoadError.vue"
import DocumentActivity from "../../components/documents/DocumentActivity.vue"
import DocumentStatusBadge from "../../components/documents/DocumentStatusBadge.vue"
import DocumentStepButtons from "../../components/navigation/DocumentStepButtons.vue"
import InlinePageNavigation from "../../components/navigation/InlinePageNavigation.vue"
import WorkEntryConfirmDialog from "./WorkEntryConfirmDialog.vue"
import WorkEntryEmployeeCombo from "./WorkEntryEmployeeCombo.vue"
import WorkEntryPrintDialog from "./WorkEntryPrintDialog.vue"
import WorkEntryRateDialog from "./WorkEntryRateDialog.vue"
import WorkEntryRowDialog from "./WorkEntryRowDialog.vue"
import {
	bulkDeleteWorkEntries,
	cancelWorkEntry,
	getGrnOptions,
	getRateMap,
	getWorkEntry,
	getWorkEntryContext,
	listWorkEntries,
	saveWorkEntry,
} from "./workEntryApi.js"
import {
	UNIT_OPTIONS,
	approvedRateValue,
	commitAdvanceInput,
	computeWorkDetailsTotals,
	findAdjacentEntry,
	formatCurrency,
	formatDdmmyyyy,
	formatQty,
	getUomFactor,
	lookupRate,
	opsLabel,
	readWorkEntryNavSequence,
	resolveAllowedDesignations,
	round2,
	saveWorkEntryNavSequence,
	toNumber,
	todayIso,
	validateManualDoc,
	workEntryStatusLabel,
	workEntryStatusTone,
} from "./workEntryUtils.js"

const props = defineProps({
	entryId: { type: String, default: "" },
	departmentScope: { type: String, default: "finishing" },
})

const router = useRouter()
const route = useRoute()
const toast = useToast()

const initializing = ref(true)
const initError = ref("")
const context = ref({})
const grnOptions = ref({ lots: [], items: [], combinations: [] })
const rateMap = ref({})

const saving = ref(false)
const activeAction = ref("")
const dirty = ref(false)
const showErrors = ref(false)
const triedAction = ref("save")
const serverErrors = ref([])
const undoDeletedRow = ref(null)
const deletedRowNotice = ref("")

const advanceDraft = ref("")

const rowDialogVisible = ref(false)
const rowDialogIndex = ref(null)
const rowDialogSeed = ref(null)

const rateDialogVisible = ref(false)
const rateDialogRecord = ref(null)
const rateDialogPrefill = ref(null)

const printVisible = ref(false)

const confirmVisible = ref(false)
const confirmState = ref({
	action: "",
	title: "",
	message: "",
	confirmLabel: "Confirm",
	severity: "primary",
})

let rowKeySeq = 0

const isCuttingScope = computed(() => props.departmentScope === "cutting")
const backTo = computed(() => (isCuttingScope.value ? "/cutting/work-entry" : "/finishing/work-entry"))
const backLabel = computed(() => (isCuttingScope.value ? "Cutting Work Entry" : "Finishing Work Entry"))
const listRouteName = computed(() => (isCuttingScope.value ? "cutting-work-entry" : "finishing-work-entry"))
const docRouteName = computed(() => (isCuttingScope.value ? "cutting-work-entry-doc" : "finishing-work-entry-doc"))
const cuttingRouteName = "cutting-work-entry-new"
const resolvedEntryId = computed(() => props.entryId || String(route.params.entryId || ""))
const lotMetaMap = computed(() => new Map((grnOptions.value.lots || []).map((l) => [l.name, l])))

function cleanEmpName(name, id) {
	let s = String(name || "").trim()
	const cleanId = String(id || "").trim()
	if (!cleanId || !s) return s
	const suffix = `(${cleanId})`
	while (s.endsWith(suffix)) {
		s = s.slice(0, -suffix.length).trim()
	}
	return s
}

function makeRow(data = {}) {
	rowKeySeq += 1
	return {
		_key: `we-row-${rowKeySeq}`,
		name: data.name || "",
		lot: data.lot || "",
		item: data.item || "",
		operation: data.operation || "",
		uom: data.uom || "Pcs",
		qty: toNumber(data.qty),
		excess_qty: 0,
		set_part_count: data.set_part_count != null && data.set_part_count !== "" ? Number(data.set_part_count) : undefined,
		uom_factor: data.uom_factor != null && data.uom_factor !== "" ? Number(data.uom_factor) : undefined,
		rate: data.rate != null && data.rate !== "" ? toNumber(data.rate) : 0,
		rate_source: data.rate_source || "",
		amount: data.amount != null && data.amount !== "" ? toNumber(data.amount) : 0,
	}
}

function emptyForm() {
	return {
		name: "",
		docstatus: 0,
		status: "Draft",
		entry_type: "Manual",
		date: todayIso(),
		unit: context.value?.default_unit || "Unit - 2",
		employee: "",
		employee_name: "",
		employee_designation: "",
		advance: 0,
		work_details: [],
	}
}

const form = ref(emptyForm())
const docModified = ref("")

const docName = computed(() => form.value.name || resolvedEntryId.value || "")
const navSequence = ref([])
const adjacentEntries = computed(() => findAdjacentEntry(navSequence.value, docName.value))

async function ensureNavSequence(currentId) {
	if (!currentId) {
		navSequence.value = []
		return
	}
	const cached = readWorkEntryNavSequence(props.departmentScope)
	if (cached.some((item) => item.name === currentId)) {
		navSequence.value = cached
		return
	}
	try {
		const res = await listWorkEntries({
			department_scope: props.departmentScope,
			start: 0,
			page_length: 200,
		})
		const list = Array.isArray(res) ? res : Array.isArray(res?.rows) ? res.rows : []
		saveWorkEntryNavSequence(props.departmentScope, list)
		navSequence.value = readWorkEntryNavSequence(props.departmentScope)
	} catch {
		navSequence.value = cached
	}
}

function goToEntry(target) {
	if (!target?.name || saving.value || initializing.value) return
	if (target.entry_type === "Cutting" && target.status === "Draft") {
		router.replace({ name: cuttingRouteName, query: { draft: target.name } })
		return
	}
	router.replace({ name: docRouteName.value, params: { entryId: target.name } })
}
const statusLabel = computed(() => workEntryStatusLabel(form.value))
const statusTone = computed(() => workEntryStatusTone(form.value.status, form.value.docstatus))
const activityRecord = computed(() =>
	docName.value
		? {
				name: docName.value,
				doctype: "SD YRP Work Entry",
				modified: docModified.value,
				docstatus: form.value.docstatus,
				status: statusLabel.value,
			}
		: null,
)
const isSubmitted = computed(() => Number(form.value.docstatus) === 1 || statusLabel.value === "Submitted")
const isCancelled = computed(() => Number(form.value.docstatus) === 2 || statusLabel.value === "Cancelled")
const isReadOnly = computed(() => isSubmitted.value || isCancelled.value)
const isCuttingDoc = computed(
	() => form.value.entry_type === "Cutting"
		|| (form.value.work_details.length > 0 && form.value.work_details.every((r) => r.operation === "Cutting")),
)

const canCancel = computed(() => Boolean(context.value?.can_cancel_entries ?? context.value?.is_manager))
const canDelete = computed(() => Boolean(context.value?.can_delete_entries ?? context.value?.is_manager))
const unitList = computed(() => (context.value?.units?.length ? context.value.units : UNIT_OPTIONS))
const allowedDesignations = computed(() =>
	resolveAllowedDesignations(context.value?.allowed_designations, {
		departmentScope: props.departmentScope,
		isCuttingDoc: isCuttingDoc.value,
	}),
)

const pageTitle = computed(() => docName.value || "New Work Entry")
const headerSubtitle = computed(() => {
	if (!docName.value) return "New entry"
	const ops = opsLabel(form.value.work_details.map((r) => r.operation))
	const who = form.value.employee_name && form.value.employee_name !== form.value.employee
		? `${form.value.employee_name} (${form.value.employee})`
		: (form.value.employee || "")
	return [who, ops, formatDdmmyyyy(form.value.date)].filter(Boolean).join(" · ")
})

const effectiveRateMap = computed(() => (isReadOnly.value ? null : rateMap.value))
const totals = computed(() => computeWorkDetailsTotals(form.value.work_details, effectiveRateMap.value, lotMetaMap.value))

const employeeHeaderLabel = computed(() => {
	const id = String(form.value.employee || "").trim()
	const name = cleanEmpName(form.value.employee_name || "", id)
	if (name && id && name !== id) {
		return `${name} (${id})`
	}
	return name || id || ""
})

const docCheck = computed(() =>
	validateManualDoc(form.value, grnOptions.value.combinations, rateMap.value, {
		enforceGrn: false,
	}),
)

const errorBannerItems = computed(() => {
	const items = []
	if (showErrors.value) {
		for (const h of docCheck.value.header) items.push({ prefix: "", text: h, warn: false })
		docCheck.value.rows.forEach((x, i) => {
			x.issues.forEach((m) => items.push({ prefix: `Row ${i + 1}:`, text: m.text, warn: false }))
			if (x.incomplete && !x.issues.length) {
				items.push({ prefix: `Row ${i + 1}:`, text: x.incomplete, warn: false })
			}
		})
		if (triedAction.value === "submit") {
			for (const rMsg of docCheck.value.rates) items.push({ prefix: "", text: rMsg, warn: false })
		}
		docCheck.value.rows.forEach((x, i) => {
			if (x.dupOf != null && x.dupOf < i) {
				items.push({
					prefix: `Rows ${x.dupOf + 1} and ${i + 1}:`,
					text: "same operation, lot and item — merge them into one row.",
					warn: true,
				})
			}
		})
	}
	for (const err of serverErrors.value) {
		items.push({ prefix: "", text: err, warn: false })
	}
	return items
})

const summaryStat = computed(() => {
	if (isCancelled.value) {
		return { tone: "err", text: "Cancelled" }
	}
	if (isSubmitted.value) {
		return { tone: "ok", text: "Submitted" }
	}
	const shownBad = showErrors.value ? docCheck.value.badRows : docCheck.value.liveBad
	if (shownBad > 0) {
		return { tone: "err", text: `${shownBad} ${shownBad === 1 ? "row has" : "rows have"} errors` }
	}
	if (serverErrors.value.length > 0) {
		return { tone: "err", text: "Fix errors before continuing" }
	}
	if (!isReadOnly.value && docCheck.value.rates.length > 0) {
		const n = docCheck.value.rates.length
		return { tone: "warn", text: `${n} ${n === 1 ? "rate" : "rates"} not approved` }
	}
	return { tone: "ok", text: isCuttingDoc.value ? "Cutting rows ready" : "Ready to submit" }
})

const summaryTagSeverity = computed(() => {
	if (summaryStat.value.tone === "err") return "danger"
	if (summaryStat.value.tone === "warn") return "warn"
	return "success"
})

const saveStateClass = computed(() => {
	if (isCancelled.value) return "we-save-state--err"
	if (isSubmitted.value) return "we-save-state--ok"
	if (errorBannerItems.value.length) return "we-save-state--err"
	if (!docName.value || dirty.value) return "we-save-state--warn"
	return "we-save-state--ok"
})

const saveStateText = computed(() => {
	if (isCancelled.value) return "Cancelled"
	if (isSubmitted.value) return `Submitted ${formatDdmmyyyy(form.value.date)}`
	if (errorBannerItems.value.length) return `Fix errors to ${triedAction.value}`
	if (!docName.value) return "Not saved"
	if (dirty.value) return "Unsaved changes"
	return "Saved"
})

const printableCurrentDoc = computed(() => ({
	...form.value,
	total_qty: totals.value.qty,
	total_amount: totals.value.amount,
	work_details: form.value.work_details.map((r) => ({
		...r,
		rate: rowApprovedRate(r) ?? r.rate ?? 0,
		amount: rowDisplayValue(r),
	})),
}))

function rowRateRecord(row) {
	if (!row?.item || !row?.operation) return null
	return lookupRate(rateMap.value, row.item, row.operation, row.uom || "Pcs")
}

function rowApprovedRate(row) {
	if (isReadOnly.value) {
		return row.rate != null && Number(row.rate) > 0 ? Number(row.rate) : null
	}
	return approvedRateValue(rowRateRecord(row))
}

function rowUomFactor(row) {
	if (isCuttingDoc.value || row?.operation === "Cutting") {
		return String(row?.uom || "Pcs").trim() === "Dozen" ? 1 / 12 : 1
	}
	const fromMap = lotMetaMap.value.get(row?.lot)
	const lotMeta = fromMap
		? (fromMap.set_part_count != null ? fromMap : { ...row, ...fromMap, set_part_count: row?.set_part_count })
		: row
	if (isReadOnly.value && Number(row?.uom_factor) >= 1 && !lotMetaMap.value.has(row?.lot)) {
		return Number(row.uom_factor)
	}
	return getUomFactor(row?.uom, lotMeta)
}

function rowDisplayValue(row) {
	if (isReadOnly.value && row?.amount != null && Number(row.amount) > 0) {
		return round2(toNumber(row.amount))
	}
	const r = rowApprovedRate(row)
	if (r === null) return 0
	return round2(toNumber(row.qty) * rowUomFactor(row) * r)
}

function rowLotIpd(row) {
	const lotMeta = lotMetaMap.value.get(row.lot)
	return lotMeta?.production_detail || ""
}

function rowIsBad(idx) {
	const x = docCheck.value.rows[idx]
	if (!x) return false
	return x.issues.length > 0 || (showErrors.value && Boolean(x.incomplete))
}

function rowMessages(idx) {
	const x = docCheck.value.rows[idx]
	if (!x) return []
	const list = x.issues.map((m) => ({ cls: "we-msg-e", text: m.short }))
	if (x.incomplete && !x.issues.length) {
		list.push({ cls: showErrors.value ? "we-msg-e" : "we-msg-w", text: x.incomplete })
	}
	if (x.dupOf != null) {
		list.push({ cls: "we-msg-w", text: `Duplicate of row ${x.dupOf + 1}` })
	}
	return list
}

function markDirty() {
	dirty.value = true
	serverErrors.value = []
}

function onEmployeeIdUpdate(val) {
	const next = String(val || "").trim()
	if (next !== form.value.employee) {
		form.value.employee = next
		if (!next) {
			form.value.employee_name = ""
			form.value.employee_designation = ""
		}
		markDirty()
	}
}

function onEmployeeSelect(emp) {
	const id = String(emp?.name || "").trim()
	form.value.employee = id
	form.value.employee_name = cleanEmpName(emp?.employee_name || "", id)
	form.value.employee_designation = String(emp?.designation || "").trim()
	markDirty()
}

function onEmployeeClear() {
	form.value.employee = ""
	form.value.employee_name = ""
	form.value.employee_designation = ""
	markDirty()
}

function syncAdvanceDraft() {
	const num = toNumber(form.value.advance)
	advanceDraft.value = num > 0 ? String(num) : ""
}

function commitAdvance() {
	if (isCuttingDoc.value) {
		form.value.advance = 0
		advanceDraft.value = ""
		return
	}
	const committed = commitAdvanceInput(advanceDraft.value)
	const changed = form.value.advance !== committed.value
	form.value.advance = committed.value
	advanceDraft.value = committed.text
	if (changed) markDirty()
}

function onAdvanceEnter(event) {
	commitAdvance()
	event?.target?.blur?.()
}

function openAddRow() {
	if (!form.value.employee || isReadOnly.value) return
	rowDialogIndex.value = null
	rowDialogSeed.value = null
	rowDialogVisible.value = true
}

function openEditRow(idx) {
	if (isReadOnly.value) return
	rowDialogIndex.value = idx
	rowDialogSeed.value = { ...form.value.work_details[idx] }
	rowDialogVisible.value = true
}

function onRowDialogSave({ row, index }) {
	const item = makeRow(row)
	if (index === null) {
		form.value.work_details.push(item)
	} else {
		item.name = form.value.work_details[index]?.name || ""
		form.value.work_details[index] = item
	}
	undoDeletedRow.value = null
	deletedRowNotice.value = ""
	markDirty()
}

function deleteRow(idx) {
	const [removed] = form.value.work_details.splice(idx, 1)
	undoDeletedRow.value = { idx, row: removed }
	deletedRowNotice.value = `Deleted row ${idx + 1}${removed.lot ? ` · ${removed.operation} · ${removed.lot} · ${removed.item}` : ""}.`
	dirty.value = true
	serverErrors.value = []
}

function undoDeleteRow() {
	if (!undoDeletedRow.value) return
	const { idx, row } = undoDeletedRow.value
	form.value.work_details.splice(idx, 0, row)
	undoDeletedRow.value = null
	deletedRowNotice.value = ""
}

function openRequestRateForRow(row) {
	rateDialogRecord.value = rowRateRecord(row)
	rateDialogPrefill.value = {
		item: row.item,
		operation: row.operation,
		uom: row.uom || "Pcs",
	}
	rateDialogVisible.value = true
}

async function onRateRequestSaved({ message }) {
	try {
		const res = await getRateMap(props.departmentScope)
		rateMap.value = res?.by_key || res?.map || {}
	} catch { /* ignore */ }
	toast.add({
		severity: "success",
		summary: message || "Rate request submitted",
		life: 4000,
	})
}

function buildSavePayload() {
	commitAdvance()
	return {
		entry_type: form.value.entry_type || "Manual",
		date: form.value.date,
		unit: form.value.unit || context.value?.default_unit || "Unit - 2",
		employee: form.value.employee,
		employee_name: cleanEmpName(form.value.employee_name, form.value.employee),
		employee_designation: form.value.employee_designation || undefined,
		advance: isCuttingDoc.value ? 0 : toNumber(form.value.advance),
		details: form.value.work_details.map((r) => {
			const rate = rowApprovedRate(r) ?? 0
			return {
				name: r.name || undefined,
				lot: r.lot,
				item: r.item,
				operation: r.operation,
				uom: r.uom || "Pcs",
				qty: toNumber(r.qty),
				excess_qty: 0,
				rate,
				rate_source: rowRateRecord(r)?.name || r.rate_source || undefined,
				amount: round2(toNumber(r.qty) * rowUomFactor(r) * rate),
			}
		}),
	}
}

async function saveDraft() {
	if (saving.value || isReadOnly.value) return
	commitAdvance()
	serverErrors.value = []
	triedAction.value = "save"
	if (docCheck.value.blocked) {
		showErrors.value = true
		window.scrollTo({ top: 0, behavior: "smooth" })
		return
	}
	saving.value = true
	activeAction.value = "save"
	try {
		const saved = await saveWorkEntry(buildSavePayload(), {
			name: docName.value || null,
			submit: false,
			departmentScope: props.departmentScope,
		})
		hydrateDoc(saved)
		dirty.value = false
		showErrors.value = false
		undoDeletedRow.value = null
		deletedRowNotice.value = ""
		toast.add({
			severity: "success",
			summary: `Saved draft ${saved.name}`,
			life: 3500,
		})
		if (!resolvedEntryId.value && saved?.name) {
			router.replace({ name: docRouteName.value, params: { entryId: saved.name } })
		}
		await reloadGrnOptions(saved?.name)
	} catch (err) {
		serverErrors.value = [err?.message || "Unable to save work entry."]
		showErrors.value = true
		window.scrollTo({ top: 0, behavior: "smooth" })
	} finally {
		saving.value = false
		activeAction.value = ""
	}
}

function requestSubmit() {
	if (saving.value || isReadOnly.value) return
	commitAdvance()
	serverErrors.value = []
	triedAction.value = "submit"
	if (docCheck.value.blocked || docCheck.value.rates.length > 0) {
		showErrors.value = true
		window.scrollTo({ top: 0, behavior: "smooth" })
		return
	}
	openConfirm("submit")
}

function openConfirm(action) {
	const label = docName.value || "this entry"
	if (action === "submit") {
		confirmState.value = {
			action: "submit",
			title: `Submit ${docName.value || "entry"}?`,
			message: `Are you sure you want to submit ${label}?`,
			confirmLabel: "Submit",
			severity: "primary",
		}
	} else if (action === "cancel") {
		confirmState.value = {
			action: "cancel",
			title: `Cancel ${docName.value}?`,
			message: `Are you sure you want to cancel ${docName.value}?`,
			confirmLabel: "Cancel",
			severity: "danger",
		}
	} else {
		confirmState.value = {
			action: "delete",
			title: `Delete ${docName.value}?`,
			message: `Are you sure you want to delete ${docName.value}?`,
			confirmLabel: "Delete",
			severity: "danger",
		}
	}
	confirmVisible.value = true
}

async function executeConfirm() {
	const action = confirmState.value.action
	if (!action || saving.value) return
	saving.value = true
	activeAction.value = action
	serverErrors.value = []
	try {
		if (action === "submit") {
			const saved = await saveWorkEntry(buildSavePayload(), {
				name: docName.value || null,
				submit: true,
				departmentScope: props.departmentScope,
			})
			confirmVisible.value = false
			hydrateDoc(saved)
			dirty.value = false
			showErrors.value = false
			undoDeletedRow.value = null
			deletedRowNotice.value = ""
			toast.add({
				severity: "success",
				summary: `Submitted ${saved.name}`,
				life: 4000,
			})
			if (!resolvedEntryId.value && saved?.name) {
				ensureNavSequence(saved.name)
				router.replace({ name: docRouteName.value, params: { entryId: saved.name } })
			}
		} else if (action === "cancel") {
			const res = await cancelWorkEntry(docName.value, props.departmentScope)
			confirmVisible.value = false
			hydrateDoc(res)
			toast.add({
				severity: "success",
				summary: `Cancelled ${docName.value}`,
				life: 4000,
			})
		} else if (action === "delete") {
			const id = docName.value
			await bulkDeleteWorkEntries([id])
			confirmVisible.value = false
			router.push({ name: listRouteName.value, query: { flash: `Deleted ${id}.` } })
		}
	} catch (err) {
		confirmVisible.value = false
		serverErrors.value = [err?.message || `Unable to ${action} entry.`]
		showErrors.value = true
		window.scrollTo({ top: 0, behavior: "smooth" })
	} finally {
		saving.value = false
		activeAction.value = ""
	}
}

function openPrintDialog() {
	printVisible.value = true
}

function hydrateDoc(doc) {
	if (!doc) {
		docModified.value = ""
		form.value = emptyForm()
		syncAdvanceDraft()
		return
	}
	docModified.value = doc.modified || ""
	const details = doc.work_details || doc.details || doc.items || []
	const empId = String(doc.employee || "").trim()
	let empName = cleanEmpName(doc.employee_name || "", empId)
	if ((!empName || empName === empId) && form.value.employee === empId && form.value.employee_name) {
		const fallbackName = cleanEmpName(form.value.employee_name, empId)
		if (fallbackName) empName = fallbackName
	}
	const empDesignation = doc.employee_designation
		|| (form.value.employee === empId ? form.value.employee_designation : "")
		|| ""
	form.value = {
		name: doc.name || "",
		docstatus: Number(doc.docstatus ?? 0),
		status: workEntryStatusLabel(doc),
		entry_type: doc.entry_type || "Manual",
		date: doc.date || doc.posting_date || todayIso(),
		unit: doc.unit || doc.branch || context.value?.default_unit || "Unit - 2",
		employee: empId,
		employee_name: empName,
		employee_designation: empDesignation,
		advance: (doc.entry_type === "Cutting") ? 0 : toNumber(doc.advance),
		work_details: details.map((d) => makeRow(d)),
	}
	syncAdvanceDraft()
}

async function reloadGrnOptions(excludeId) {
	try {
		const opts = await getGrnOptions({ excludeEntry: excludeId || undefined })
		grnOptions.value = {
			lots: Array.isArray(opts?.lots) ? opts.lots : [],
			items: Array.isArray(opts?.items) ? opts.items : [],
			combinations: Array.isArray(opts?.combinations) ? opts.combinations : [],
		}
	} catch {
		grnOptions.value = { lots: [], items: [], combinations: [] }
	}
}

let initSeq = 0

async function init() {
	const seq = ++initSeq
	rowDialogVisible.value = false
	rateDialogVisible.value = false
	confirmVisible.value = false
	printVisible.value = false
	initializing.value = true
	initError.value = ""
	showErrors.value = false
	serverErrors.value = []
	undoDeletedRow.value = null
	deletedRowNotice.value = ""
	dirty.value = false

	try {
		const targetEntryId = resolvedEntryId.value
		const isCutScope = props.departmentScope === "cutting"
		const [ctx, ratesRes, doc] = await Promise.all([
			getWorkEntryContext(props.departmentScope),
			getRateMap(props.departmentScope).catch(() => ({ map: {} })),
			targetEntryId ? getWorkEntry(targetEntryId, props.departmentScope) : Promise.resolve(null),
			!isCutScope ? reloadGrnOptions(targetEntryId || null) : Promise.resolve(),
		])
		if (seq !== initSeq) return
		context.value = ctx || {}
		rateMap.value = ratesRes?.by_key || ratesRes?.map || {}

		if (targetEntryId) {
			if (doc && doc.entry_type === "Cutting" && Number(doc.docstatus) === 0) {
				router.replace({ name: cuttingRouteName, query: { draft: doc.name } })
				return
			}
			hydrateDoc(doc)
			ensureNavSequence(doc?.name)
		} else {
			hydrateDoc(null)
			navSequence.value = []
		}
	} catch (err) {
		if (seq === initSeq) {
			initError.value = err?.message || "Unable to load Work Entry."
		}
	} finally {
		if (seq === initSeq) initializing.value = false
	}
}

function onGlobalKeydown(event) {
	if (isReadOnly.value || rowDialogVisible.value || rateDialogVisible.value || confirmVisible.value || printVisible.value) return
	const ctrl = event.ctrlKey || event.metaKey
	if (ctrl && event.key.toLowerCase() === "s") {
		event.preventDefault()
		saveDraft()
	} else if (ctrl && event.key === "Enter" && form.value.employee) {
		event.preventDefault()
		openAddRow()
	}
}

watch(
	() => resolvedEntryId.value,
	(nextId, prevId) => {
		if (nextId !== prevId && (initError.value || nextId !== form.value.name)) init()
	},
)

onMounted(() => {
	document.addEventListener("keydown", onGlobalKeydown)
	init()
})

onBeforeUnmount(() => {
	initSeq++
	document.removeEventListener("keydown", onGlobalKeydown)
})
</script>

<style scoped>
.we-editor-shell {
	display: flex;
	width: 100%;
	min-height: calc(100dvh - var(--erp-shell-header-height) - 78px);
	flex-direction: column;
	gap: var(--erp-space-3);
}

.we-editor-header > .we-editor-leading {
	display: flex;
	min-width: 0;
	align-items: center;
	gap: 10px;
	flex-wrap: wrap;
}

.we-editor-identity {
	display: grid;
	min-width: 0;
	gap: 2px;
}

.we-editor-identity > span {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-min);
	font-weight: var(--erp-font-weight-semibold);
	letter-spacing: .06em;
	text-transform: uppercase;
}

.we-save-state {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
	font-weight: 500;
	white-space: nowrap;
}

.we-editor-body {
	display: grid;
	gap: var(--erp-space-3);
	min-width: 0;
}

.we-undo-message {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 12px;
	width: 100%;
	flex-wrap: wrap;
}

.we-error-list {
	display: grid;
	gap: 4px;
}

.we-error-list ul {
	margin: 2px 0 0;
	padding-left: 18px;
	font-size: var(--erp-font-size-caption);
}

.we-error-list__warn {
	color: var(--erp-attention-text);
}

/* 2-column top grid */
.we-editor-grid {
	display: grid;
	grid-template-columns: minmax(0, 2.2fr) minmax(0, 1fr);
	gap: var(--erp-space-3);
	min-width: 0;
}

.we-panel {
	padding: var(--erp-space-4);
	min-width: 0;
	box-shadow: var(--erp-shadow-xs);
}

.we-panel__header {
	margin-bottom: var(--erp-space-3);
}

.we-form-grid {
	display: grid;
	gap: var(--erp-space-3);
	align-items: start;
}

.we-form-grid--manual {
	grid-template-columns: minmax(250px, 1.8fr) repeat(3, minmax(0, 1fr));
}

.we-form-grid--3col {
	grid-template-columns: minmax(250px, 1.8fr) repeat(2, minmax(0, 1fr));
}

.we-form-field {
	display: grid;
	gap: 6px;
	min-width: 0;
}

.we-ro-value {
	display: flex;
	align-items: center;
	min-height: var(--erp-control-height);
	padding: 0 11px;
	border: 1px solid var(--erp-border);
	border-radius: var(--erp-control-radius);
	background: var(--erp-surface-muted);
	color: var(--erp-text);
	font-size: var(--erp-font-size-table);
	overflow: hidden;
	white-space: nowrap;
	text-overflow: ellipsis;
}

.we-ro-value--emp {
	min-width: 0;
	height: var(--erp-control-height);
	min-height: var(--erp-control-height);
	align-items: center;
	gap: 6px;
	flex-wrap: nowrap;
	padding: 0 11px;
	overflow: hidden;
	white-space: nowrap;
}

.we-ro-emp-name {
	min-width: 0;
	overflow: hidden;
	color: var(--erp-text);
	font-size: var(--erp-font-size-table);
	font-weight: 600;
	line-height: 1.25;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.we-ro-emp-id {
	flex: 0 0 auto;
	color: var(--erp-text-muted);
	font-family: var(--erp-font-family-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
	font-size: var(--erp-font-size-caption);
	font-weight: 500;
	line-height: 1.25;
	font-variant-numeric: tabular-nums;
}

.we-emp-selected-pill {
	display: flex;
	align-items: baseline;
	flex-wrap: wrap;
	gap: 6px;
	padding: 4px 10px;
	border: 1px solid var(--erp-border-subtle);
	border-radius: var(--erp-control-radius);
	background: var(--erp-surface-soft);
	line-height: 1.3;
}

.we-emp-selected-pill__name {
	color: var(--erp-text);
	font-size: 14.5px;
	font-weight: 700;
}

.we-emp-selected-pill__sep {
	color: var(--erp-text-subtle);
}

.we-emp-selected-pill__id {
	color: var(--erp-text-secondary);
	font-family: var(--erp-font-family-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
	font-size: 13px;
	font-weight: 600;
	font-variant-numeric: tabular-nums;
}

.we-ro-sub {
	color: var(--erp-text-muted);
	overflow: hidden;
	text-overflow: ellipsis;
}

.we-num {
	font-variant-numeric: tabular-nums;
}

.we-num-input {
	text-align: right;
	font-variant-numeric: tabular-nums;
}

/* Summary card */
.we-summary-grid {
	display: grid;
	grid-template-columns: repeat(2, minmax(0, 1fr));
	gap: 8px;
}

.we-summary-tile {
	display: flex;
	flex-direction: column;
	gap: 2px;
	padding: 8px 10px;
	background: var(--erp-surface-soft);
	border: 1px solid var(--erp-border-subtle);
	border-radius: var(--erp-control-radius);
}

.we-summary-tile__label {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
}

.we-summary-tile__val {
	color: var(--erp-text);
	font-size: var(--erp-font-size-section);
	font-weight: 700;
	font-variant-numeric: tabular-nums;
}

.we-summary-tile--total {
	grid-column: 1 / -1;
	background: linear-gradient(180deg, var(--erp-surface), var(--erp-accent-soft));
	border-color: var(--erp-accent-border);
}

.we-summary-tile__val--big {
	font-size: var(--erp-font-size-hero);
}

.we-summary-tile__sub {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
	font-variant-numeric: tabular-nums;
}

.we-summary-status {
	grid-column: 1 / -1;
	padding-top: 2px;
}

/* Work Rows Card */
.we-rows-card {
	min-width: 0;
	overflow: hidden;
	box-shadow: var(--erp-shadow-xs);
}

.we-editor-body > .we-activity-card {
	margin-top: 0;
	min-width: 0;
	box-shadow: var(--erp-shadow-xs);
}

.we-rows-card__header {
	padding: var(--erp-space-3) var(--erp-space-4);
	border-bottom: 1px solid var(--erp-border-subtle);
}

.we-rows-card__title {
	display: flex;
	align-items: baseline;
	gap: 10px;
	flex-wrap: wrap;
}

.we-rows-card__hint {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
}

.we-table-wrap {
	overflow-x: auto;
	-webkit-overflow-scrolling: touch;
}

.we-table {
	width: 100%;
	border-collapse: collapse;
	font-size: var(--erp-font-size-table);
}

.we-table th {
	padding: 7px 10px;
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-min);
	font-weight: 600;
	letter-spacing: .05em;
	text-transform: uppercase;
	text-align: left;
	white-space: nowrap;
	background: var(--erp-surface-muted);
	border-bottom: 1px solid var(--erp-border);
}

.we-table th:first-child,
.we-table td:first-child {
	padding-left: var(--erp-space-3);
}

.we-table th.we-r,
.we-table td.we-r {
	text-align: right;
}

.we-table td {
	height: 36px;
	padding: 5px 10px;
	color: var(--erp-text-secondary);
	line-height: 1.25;
	border-bottom: 1px solid var(--erp-border-subtle);
	vertical-align: middle;
	white-space: nowrap;
}

.we-table td:has(.we-row-actions) {
	padding-block: 2px;
}

.we-table tfoot td {
	height: 36px;
	padding: 6px 10px;
	background: var(--erp-surface-soft);
	color: var(--erp-text);
	font-weight: 600;
	border-top: 1px solid var(--erp-border);
	border-bottom: 0;
}

.we-row-clickable {
	cursor: pointer;
}

.we-row-clickable:hover td {
	background: var(--erp-accent-soft);
}

.we-row-bad td:first-child {
	box-shadow: inset 3px 0 0 var(--erp-danger);
}

.we-row-has-msg td {
	border-bottom: 0;
}

.we-row-msg td {
	padding: 0 10px 9px;
	white-space: normal;
	font-size: var(--erp-font-size-caption);
}

.we-row-msg__list span + span::before {
	content: " · ";
	color: var(--erp-text-subtle);
}

.we-msg-e { color: var(--erp-danger); }
.we-msg-w { color: var(--erp-attention-text); }

.we-muted-cell { color: var(--erp-text-muted); }
.we-cell-bold { color: var(--erp-text); font-weight: 600; }
.we-lot-link { color: var(--erp-accent-ink); font-weight: 500; }
.we-item-cell { color: var(--erp-text); font-weight: 500; }
.we-cell-cap { color: var(--erp-text-muted); font-size: var(--erp-font-size-min); margin-top: 2px; }
.we-cell-cap--danger { color: var(--erp-danger); }
.we-dash { color: var(--erp-text-subtle); }

.we-qty-over {
	color: var(--erp-danger);
	background: var(--erp-danger-soft);
}

.we-rate-inline {
	display: inline-flex;
	align-items: center;
	justify-content: flex-end;
	gap: 6px;
	flex-wrap: nowrap;
}

.we-table td :deep(.p-button-sm:not(.p-button-icon-only)) {
	min-height: 24px;
	height: 24px;
	padding: 0 8px;
	font-size: var(--erp-font-size-min);
}

.we-row-actions {
	display: inline-flex;
	align-items: center;
	gap: 2px;
}

.we-row-actions :deep(.p-button) {
	width: 26px;
	height: 26px;
	min-height: 26px;
	padding: 0;
}

.we-empty-cell {
	padding: 28px 16px !important;
	text-align: center;
	color: var(--erp-text-muted);
}

.we-rows-card__foot {
	display: flex;
	align-items: center;
	gap: 10px;
	flex-wrap: wrap;
	padding: 10px var(--erp-space-4);
	background: var(--erp-surface-soft);
	border-top: 1px solid var(--erp-border-subtle);
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
}

.we-desktop-only { display: block; }
.we-mobile-only { display: none; }

@media (max-width: 1080px) {
	.we-editor-grid {
		grid-template-columns: 1fr;
	}
}

@media (max-width: 900px) {
	.we-form-grid--manual,
	.we-form-grid--3col {
		grid-template-columns: repeat(2, minmax(0, 1fr));
	}
}

@media (max-width: 640px) {
	.we-editor-shell {
		padding-bottom: 112px;
	}

	.we-editor-identity > span {
		display: none;
	}

	.we-editor-actions {
		position: fixed;
		left: 0;
		right: 0;
		bottom: 0;
		z-index: var(--erp-layer-sticky);
		justify-content: stretch;
		padding: 10px 12px calc(10px + env(safe-area-inset-bottom));
		background: color-mix(in srgb, var(--erp-surface) 96%, transparent);
		backdrop-filter: blur(8px);
		border-top: 1px solid var(--erp-border);
		box-shadow: 0 -4px 14px rgb(16 32 28 / 8%);
	}

	.we-editor-actions :deep(.p-button) {
		flex: 1 1 auto;
		min-height: 42px;
	}

	.we-form-grid--manual,
	.we-form-grid--3col {
		grid-template-columns: 1fr;
	}

	.we-desktop-only { display: none; }
	.we-mobile-only { display: block; }

	.we-rcards {
		display: grid;
		gap: 10px;
		padding: 12px;
	}

	.we-rcard {
		display: grid;
		gap: 6px;
		padding: 10px 12px;
		border: 1px solid var(--erp-border);
		border-radius: var(--erp-panel-radius);
		background: var(--erp-surface);
	}

	.we-rcard--clickable { cursor: pointer; }
	.we-rcard--bad {
		border-color: color-mix(in srgb, var(--erp-danger) 40%, var(--erp-border));
		box-shadow: inset 3px 0 0 var(--erp-danger);
	}

	.we-rcard__head {
		display: flex;
		align-items: center;
		gap: 6px;
		min-width: 0;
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

	.we-rcard__title {
		overflow: hidden;
		color: var(--erp-text-secondary);
		font-size: var(--erp-font-size-table);
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.we-rcard__spacer { flex: 1; }

	.we-rcard__sub {
		color: var(--erp-text-muted);
		font-size: var(--erp-font-size-caption);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.we-rcard__stats {
		display: grid;
		grid-template-columns: auto 1fr auto;
		gap: 8px;
		padding-top: 8px;
		border-top: 1px dashed var(--erp-border);
	}

	.we-rcard__stats > div {
		display: grid;
		gap: 2px;
	}

	.we-rcard__stats span {
		color: var(--erp-text-muted);
		font-size: var(--erp-font-size-min);
		font-weight: 600;
	}

	.we-rcard__stats strong {
		color: var(--erp-text);
		font-size: var(--erp-font-size-body);
	}

	.we-rcard__stats small {
		display: block;
		color: var(--erp-text-muted);
		font-size: var(--erp-font-size-min);
		font-weight: 500;
	}

	.we-rcard__rate { text-align: center; }
	.we-rcard__stats > div:last-child { text-align: right; }

	.we-rcard__msgs {
		font-size: var(--erp-font-size-caption);
	}

	.we-rcard-total {
		display: flex;
		align-items: baseline;
		gap: 12px;
		padding: 10px 14px;
		background: var(--erp-surface-soft);
		border-top: 1px solid var(--erp-border-subtle);
		font-size: var(--erp-font-size-table);
		font-weight: 600;
	}

	.we-rcard-total span { flex: 1; color: var(--erp-text-muted); }
}
</style>

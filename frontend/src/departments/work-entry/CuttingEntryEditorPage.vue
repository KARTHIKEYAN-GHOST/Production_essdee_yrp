<template>
	<DepartmentPage title="Cutting Work Entry" back-to="/cutting/work-entry" back-label="Cutting Work Entry" :show-title="false" flat full-width inline-navigation>
		<ListPageSkeleton v-if="initializing" />
		<WorkspaceLoadError v-else-if="initError" :message="initError" :loading="initializing" @retry="init" />

		<section v-else class="erp-card erp-editor-shell we-editor-shell" aria-label="Cutting Work Entry editor">
			<header class="erp-editor-header we-editor-header">
				<div class="we-editor-leading">
					<InlinePageNavigation />
					<DocumentStepButtons
						v-if="draftName && (adjacentEntries.previous || adjacentEntries.next)"
						document-label="work entry"
						:previous-name="adjacentEntries.previous?.name || ''"
						:next-name="adjacentEntries.next?.name || ''"
						:disabled="busy || initializing"
						@previous="goToEntry(adjacentEntries.previous)"
						@next="goToEntry(adjacentEntries.next)"
					/>
					<div class="we-editor-identity">
						<span>{{ draftName ? formatDdmmyyyy(date) : "YRP Daily Production" }}</span>
						<h1 class="erp-doc-title">
							<DocumentNameCopy v-if="draftName" :name="draftName" />
							<template v-else>Cutting Work Entry</template>
						</h1>
					</div>
					<DocumentStatusBadge v-if="draftName" label="Draft" tone="warning" />
					<span class="we-save-state" :class="saveStateClass">{{ saveStateText }}</span>
				</div>

				<div class="erp-editor-actions we-editor-actions">
					<Button
						v-if="draftName && canDelete"
						label="Delete"
						icon="pi pi-trash"
						severity="danger"
						text
						:disabled="busy"
						@click="openConfirm('delete')"
					/>
					<Button
						:label="draftName ? 'Save' : 'Save as Draft'"
						icon="pi pi-save"
						severity="secondary"
						outlined
						:loading="busy && activeAction === 'save'"
						:disabled="busy"
						@click="saveDraft"
					/>
					<Button
						label="Submit"
						icon="pi pi-check"
						:loading="busy && activeAction === 'submit'"
						:disabled="busy"
						@click="requestSubmit"
					/>
				</div>
			</header>

			<div class="we-editor-body">
				<Message v-if="errorLines.length" severity="error" :closable="false">
					<div class="we-error-list">
						<strong>
							Can't {{ triedAction }} — {{ errorLines.length }}
							{{ errorLines.length === 1 ? "problem" : "problems" }} to fix
						</strong>
						<ul>
							<li v-for="(line, idx) in errorLines" :key="idx">{{ line }}</li>
						</ul>
					</div>
				</Message>

				<Message v-if="appliedDate && grouped.unlinkedCutters.length" severity="warn" :closable="false">
					{{ grouped.unlinkedCutters.length }} unlinked
					{{ grouped.unlinkedCutters.length === 1 ? "cutter" : "cutters" }}:
					<strong>{{ grouped.unlinkedCutters.join(", ") }}</strong>. Map employee in SD YRP Cutter before submitting.
				</Message>

				<!-- 2-Column Top Grid (NO Advance field anywhere!) -->
				<div class="we-editor-grid">
					<section class="erp-card we-panel">
						<header class="erp-section-header we-panel__header">
							<h2>Cutting Details</h2>
						</header>

						<div class="we-cut-form-grid">
							<div class="we-form-field">
								<label class="erp-field-label" for="we-cut-date">
									Date <span class="erp-required-mark" aria-hidden="true">*</span>
								</label>
								<DateField
									input-id="we-cut-date"
									v-model="date"
									aria-label="Date"
									required
									@change="dirty = true"
								/>
							</div>

							<div class="we-form-field">
								<label class="erp-field-label" for="we-cut-unit">Unit</label>
								<Select
									input-id="we-cut-unit"
									v-model="unit"
									:options="unitList"
									fluid
									aria-label="Unit"
									@change="dirty = true"
								/>
							</div>

							<div class="we-form-field">
								<label class="erp-field-label" for="we-cut-location">Cutting Location</label>
								<Select
									input-id="we-cut-location"
									v-model="cuttingLocation"
									:options="CUTTING_LOCATION_OPTIONS"
									option-label="label"
									option-value="value"
									fluid
									aria-label="Cutting Location"
									@change="onLocationChange"
								/>
							</div>

							<div class="we-cut-fetch">
								<Button
									label="Fetch from YRP"
									icon="pi pi-download"
									:loading="fetching"
									:disabled="fetching || !date"
									@click="fetchProduction()"
								/>
								<span v-if="dateChangedAfterFetch" class="we-fetch-hint">
									Date changed — press Fetch
								</span>
							</div>
						</div>
					</section>

					<section class="erp-card we-panel">
						<header class="erp-section-header we-panel__header">
							<h2>Summary</h2>
						</header>
						<div class="we-summary-grid">
							<div class="we-summary-tile">
								<span class="we-summary-tile__label">Cutters</span>
								<strong class="we-summary-tile__val">{{ grouped.cutterCount }}</strong>
							</div>
							<div class="we-summary-tile">
								<span class="we-summary-tile__label">Total Qty</span>
								<strong class="we-summary-tile__val">{{ grouped.grandQtyByUom }}</strong>
							</div>
							<div class="we-summary-tile we-summary-tile--total">
								<span class="we-summary-tile__label">Total Amount</span>
								<strong class="we-summary-tile__val we-summary-tile__val--big">{{ formatCurrency(grouped.grandAmount) }}</strong>
							</div>
							<div class="we-summary-status">
								<Tag :severity="summaryTagSeverity" :value="summaryStat.text" />
							</div>
						</div>
					</section>
				</div>

				<!-- Grouped Cutting Wage Table Card -->
				<section class="erp-card we-rows-card">
					<header class="erp-section-header we-rows-card__header">
						<h2>Cutting Rows</h2>
						<span v-if="appliedDate" class="we-src-note">
							YRP Daily Production · {{ formatDdmmyyyy(appliedDate) }} · Creates one entry per employee on submit
						</span>
					</header>

					<div v-if="!appliedDate" class="we-empty-wrap">
						<div class="erp-empty-state">
							<span class="erp-empty-state__icon"><i class="pi pi-download" aria-hidden="true" /></span>
							<strong>No data fetched yet</strong>
							<span>Select a date and click <strong>Fetch from YRP</strong>. Submitting creates one submitted entry per employee.</span>
						</div>
					</div>

					<div v-else-if="!grouped.groups.length" class="we-empty-wrap">
						<div class="erp-empty-state">
							<span class="erp-empty-state__icon"><i class="pi pi-inbox" aria-hidden="true" /></span>
							<strong>No piece-rate cutting production on {{ formatDdmmyyyy(appliedDate) }}</strong>
							<span>Select another date or change Cutting Location above.</span>
						</div>
					</div>

					<div v-else class="we-table-wrap">
						<table class="we-table we-wage">
							<thead>
								<tr>
									<th>Employee ID</th>
									<th>Cutter / Employee</th>
									<th>Lot</th>
									<th>Item</th>
									<th>UOM</th>
									<th class="we-r">Qty</th>
									<th class="we-r">Rate (₹)</th>
									<th class="we-r">Amount (₹)</th>
								</tr>
							</thead>
							<tbody>
								<template v-for="group in grouped.groups" :key="group.cutter">
									<tr v-for="(item, idx) in group.items" :key="`${group.cutter}-${item.lot}-${item.item}-${idx}`">
										<td>
											<template v-if="idx === 0">
												<strong v-if="group.linked" class="we-emp-id">{{ group.employee }}</strong>
												<Tag v-else severity="warn" value="Not linked" />
											</template>
										</td>
										<td>
											<template v-if="idx === 0">
												<div v-if="group.linked" class="we-cutter-inline" :title="`Cutter: ${group.cutter}`">
													<span class="we-emp-name">{{ group.employee_name || group.employee }}</span>
													<span v-if="group.cutter && group.cutter !== (group.employee_name || group.employee)" class="we-cutter-tag">({{ group.cutter }})</span>
												</div>
												<div v-else class="we-cutter-unlinked">
													<span class="we-emp-name">{{ group.cutter }}</span>
												</div>
											</template>
										</td>
										<td>
											<span class="we-lot-link" :title="item.production_detail ? `${item.lot || ''} · ${item.production_detail}` : (item.lot || '')">
												{{ item.lot || "—" }}
											</span>
										</td>
										<td>
											<span class="we-item-cell" :title="item.item_name && item.item_name !== item.item ? `${item.item} · ${item.item_name}` : item.item">
												{{ item.item }}
											</span>
										</td>
										<td>
											<span>{{ item.uom || "Pcs" }}</span>
										</td>
										<td class="we-r we-num"><strong>{{ formatQty(item.qty) }}</strong></td>
										<td class="we-r we-num">
											<template v-if="item.rate !== null">
												<span
													:title="item.uom === 'Dozen' ? `Dozen rate ${formatCurrency(item.rate)} = ₹${(Number(item.rate) / 12).toFixed(2)} / Pcs` : undefined"
												>{{ formatCurrency(item.rate) }}</span>
												<div
													v-if="item.uom === 'Dozen'"
													class="we-cell-cap"
													:title="`Dozen rate ${formatCurrency(item.rate)} = ₹${(Number(item.rate) / 12).toFixed(2)} / Pcs`"
												>
													(₹{{ (Number(item.rate) / 12).toFixed(2) }}/Pcs)
												</div>
											</template>
											<template v-else-if="item.rateRecord?.status === 'Pending'">
												<Tag severity="warn" value="Pending approval" />
											</template>
											<template v-else-if="item.rateRecord?.status === 'Expired'">
												<span class="we-rate-inline">
													<Tag severity="secondary" value="Expired" />
													<Button label="Request rate" size="small" outlined @click="openRequestRate(item)" />
												</span>
											</template>
											<template v-else-if="item.rateRecord?.status === 'Rejected'">
												<span class="we-rate-inline">
													<Tag severity="danger" value="Rejected" />
													<Button label="Request again" size="small" outlined @click="openRequestRate(item)" />
												</span>
											</template>
											<template v-else>
												<Button label="Request rate" size="small" outlined @click="openRequestRate(item)" />
											</template>
										</td>
										<td class="we-r we-num">
											<strong v-if="item.amount !== null">{{ formatCurrency(item.amount) }}</strong>
											<span v-else class="we-dash">—</span>
										</td>
									</tr>
									<tr class="we-subtotal-row">
										<td />
										<td />
										<td colspan="3">Subtotal</td>
										<td class="we-r we-num">{{ group.qtyByUom }}</td>
										<td />
										<td class="we-r we-num">{{ formatCurrency(group.amountSum) }}</td>
									</tr>
								</template>
							</tbody>
							<tfoot>
								<tr>
									<td />
									<td>Total</td>
									<td />
									<td />
									<td />
									<td class="we-r we-num">{{ grouped.grandQtyByUom }}</td>
									<td />
									<td class="we-r we-num">{{ formatCurrency(grouped.grandAmount) }}</td>
								</tr>
							</tfoot>
						</table>
					</div>
				</section>

				<DocumentActivity
					v-if="draftName"
					class="erp-card we-activity-card"
					doctype="SD YRP Work Entry"
					:name="draftName"
					:record="activityRecord"
				/>
			</div>
		</section>

		<!-- Inline Request Rate Modal (Locked Item + Operation='Cutting') -->
		<WorkEntryRateDialog
			v-model:visible="rateDialogVisible"
			mode="request"
			:record="rateDialogRecord"
			:prefill="rateDialogPrefill"
			:locked="true"
			:context="context"
			department-scope="cutting"
			@saved="onRateSaved"
		/>

		<!-- Simple Confirm Modal -->
		<WorkEntryConfirmDialog
			v-model:visible="confirmVisible"
			:title="confirmState.title"
			:message="confirmState.message"
			:confirm-label="confirmState.confirmLabel"
			:severity="confirmState.severity"
			:busy="busy"
			@confirm="executeConfirm"
		/>
	</DepartmentPage>
</template>

<script setup>
import "./workEntry.css"

import Button from "primevue/button"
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
import WorkEntryRateDialog from "./WorkEntryRateDialog.vue"
import {
	bulkDeleteWorkEntries,
	fetchCuttingProduction,
	getRateMap,
	getWorkEntry,
	getWorkEntryContext,
	listWorkEntries,
	saveWorkEntry,
	submitCuttingBatch,
} from "./workEntryApi.js"
import {
	UNIT_OPTIONS,
	UOM_OPTIONS,
	findAdjacentEntry,
	formatCurrency,
	formatDdmmyyyy,
	formatQty,
	groupCuttingRows,
	lookupCuttingRate,
	readWorkEntryNavSequence,
	resolveAllowedDesignations,
	round2,
	saveWorkEntryNavSequence,
	toNumber,
	todayIso,
} from "./workEntryUtils.js"

const router = useRouter()
const route = useRoute()
const toast = useToast()

const initializing = ref(true)
const initError = ref("")
const context = ref({})
const rateMap = ref({})

const DEFAULT_CUTTING_LOCATION = "Manual Cutting"

const CUTTING_LOCATION_OPTIONS = [
	{ label: "All locations", value: "" },
	{ label: "Manual Cutting", value: "Manual Cutting" },
	{ label: "Machine Cutting", value: "Machine Cutting" },
]

function normalizeCuttingLocation(val) {
	const s = String(val ?? "").trim()
	if (!s || s === "All" || s === "All locations") return ""
	if (s === "Manual") return "Manual Cutting"
	if (s === "Machine") return "Machine Cutting"
	return s
}

const draftName = ref("")
const draftModified = ref("")
const date = ref(todayIso())
const unit = ref("Unit - 2")
const cuttingLocation = ref(DEFAULT_CUTTING_LOCATION)
const appliedDate = ref("")
const rows = ref([])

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

const fetching = ref(false)
let fetchSeq = 0
let initSeq = 0
const busy = ref(false)
const activeAction = ref("")
const dirty = ref(false)
const showErrors = ref(false)
const triedAction = ref("save")
const serverErrors = ref([])

const rateDialogVisible = ref(false)
const rateDialogRecord = ref(null)
const rateDialogPrefill = ref(null)

const confirmVisible = ref(false)
const confirmState = ref({
	action: "",
	title: "",
	message: "",
	confirmLabel: "Submit",
	severity: "primary",
})

const unitList = computed(() => (context.value?.units?.length ? context.value.units : UNIT_OPTIONS))
const uomList = computed(() => (context.value?.uoms?.length ? context.value.uoms : UOM_OPTIONS))
const canDelete = computed(() => Boolean(context.value?.can_delete_entries ?? context.value?.is_manager))
const navSequence = ref([])
const adjacentEntries = computed(() => findAdjacentEntry(navSequence.value, draftName.value))
const activityRecord = computed(() =>
	draftName.value
		? {
				name: draftName.value,
				doctype: "SD YRP Work Entry",
				modified: draftModified.value,
				docstatus: 0,
				status: "Draft",
			}
		: null,
)

async function ensureNavSequence(currentId) {
	if (!currentId) {
		navSequence.value = []
		return
	}
	const cached = readWorkEntryNavSequence("cutting")
	if (cached.some((item) => item.name === currentId)) {
		navSequence.value = cached
		return
	}
	try {
		const res = await listWorkEntries({
			department_scope: "cutting",
			start: 0,
			page_length: 200,
		})
		const list = Array.isArray(res) ? res : Array.isArray(res?.rows) ? res.rows : []
		saveWorkEntryNavSequence("cutting", list)
		navSequence.value = readWorkEntryNavSequence("cutting")
	} catch {
		navSequence.value = cached
	}
}

function goToEntry(target) {
	if (!target?.name || busy.value || initializing.value) return
	if (target.entry_type === "Cutting" && target.status === "Draft") {
		router.replace({ name: "cutting-work-entry-new", query: { draft: target.name } })
		return
	}
	router.replace({ name: "cutting-work-entry-doc", params: { entryId: target.name } })
}
const cutterDesignations = computed(() =>
	resolveAllowedDesignations(context.value?.allowed_designations, {
		departmentScope: "cutting",
		isCuttingDoc: true,
	}),
)
const dateChangedAfterFetch = computed(() => Boolean(appliedDate.value && appliedDate.value !== date.value))

const grouped = computed(() => groupCuttingRows(rows.value, rateMap.value))

const checkIssues = computed(() => {
	const base = []
	if (!appliedDate.value || dateChangedAfterFetch.value) {
		base.push("Fetch from YRP for the selected date first.")
	} else if (!rows.value.length) {
		base.push("No piece-rate cutting production on this date.")
	}
	const submitOnly = [
		...grouped.value.missingRates.map((m) => `${m}.`),
		...grouped.value.unlinkedCutters.map((c) => `Map cutter ${c} to an employee in SD YRP Cutter.`),
	]
	return { base, submitOnly }
})

const errorLines = computed(() => {
	const list = []
	if (showErrors.value) {
		list.push(...checkIssues.value.base)
		if (triedAction.value === "submit") list.push(...checkIssues.value.submitOnly)
	}
	list.push(...serverErrors.value)
	return list
})

const summaryStat = computed(() => {
	if (errorLines.value.length > 0) {
		const n = errorLines.value.length
		return { tone: "err", text: `${n} ${n === 1 ? "problem" : "problems"} to fix` }
	}
	const pendingCount = checkIssues.value.submitOnly.length
	if (!appliedDate.value) return { tone: "warn", text: "Fetch data to begin" }
	if (pendingCount > 0) {
		return { tone: "warn", text: `${pendingCount} ${pendingCount === 1 ? "issue" : "issues"} before submit` }
	}
	return { tone: "ok", text: "Ready to submit" }
})

const summaryTagSeverity = computed(() => {
	if (summaryStat.value.tone === "err") return "danger"
	if (summaryStat.value.tone === "warn") return "warn"
	return "success"
})

const saveStateClass = computed(() => {
	if (errorLines.value.length) return "we-save-state--err"
	if (!draftName.value || dirty.value) return "we-save-state--warn"
	return "we-save-state--ok"
})

const saveStateText = computed(() => {
	if (errorLines.value.length) return `Fix errors to ${triedAction.value}`
	if (!draftName.value) return "Not saved"
	if (dirty.value) return "Unsaved changes"
	return "Saved"
})

async function fetchProduction(targetDate = null) {
	const useDate = targetDate || date.value
	if (!useDate) return
	const seq = ++fetchSeq
	const reqLocation = cuttingLocation.value
	date.value = useDate
	fetching.value = true
	serverErrors.value = []
	showErrors.value = false
	try {
		const res = await fetchCuttingProduction(useDate, reqLocation)
		if (seq !== fetchSeq) return
		appliedDate.value = res?.date || useDate
		cuttingLocation.value = res?.location !== undefined ? normalizeCuttingLocation(res.location) : reqLocation
		rows.value = Array.isArray(res?.rows)
			? res.rows.map((r) => {
				const cutter = String(r.cutter || "").trim()
				const empId = String(r.employee || "").trim()
				const empName = cleanEmpName(r.employee_name || "", empId)
				return {
					operation: "Cutting",
					cutter,
					employee: empId,
					employee_name: empName,
					lot: r.lot || "",
					production_detail: r.production_detail || "",
					item: r.item || "",
					item_name: r.item_name || "",
					uom: r.uom || r.rate_info?.uom || "Pcs",
					qty: toNumber(r.qty),
					laysheets: r.laysheets || [],
					rate_info: r.rate_info || null,
				}
			})
			: []
		dirty.value = true
	} catch (err) {
		if (seq === fetchSeq) {
			serverErrors.value = [err?.message || "Unable to fetch cutting production."]
		}
	} finally {
		if (seq === fetchSeq) fetching.value = false
	}
}

function onLocationChange() {
	dirty.value = true
	if (appliedDate.value && date.value) {
		fetchProduction(date.value)
	}
}

function onRowUomChange(rowIndex, nextUom) {
	if (rows.value[rowIndex]) {
		rows.value[rowIndex].uom = nextUom || "Pcs"
		dirty.value = true
	}
}

function openRequestRate(item) {
	const rec = lookupCuttingRate(rateMap.value, item.item, item.uom)
	rateDialogRecord.value = rec
	rateDialogPrefill.value = {
		item: item.item,
		operation: "Cutting",
		uom: rec?.uom || item.uom || "Pcs",
	}
	rateDialogVisible.value = true
}

async function onRateSaved({ message }) {
	try {
		const res = await getRateMap("cutting")
		rateMap.value = res?.by_key || res?.map || {}
	} catch { /* ignore */ }
	toast.add({
		severity: "success",
		summary: message || "Rate request sent",
		life: 4000,
	})
}

async function saveDraft() {
	if (busy.value) return
	serverErrors.value = []
	triedAction.value = "save"
	if (checkIssues.value.base.length > 0) {
		showErrors.value = true
		window.scrollTo({ top: 0, behavior: "smooth" })
		return
	}
	busy.value = true
	activeAction.value = "save"
	try {
		const payload = {
			entry_type: "Cutting",
			date: appliedDate.value || date.value,
			unit: unit.value || "Unit - 2",
			cutting_location: cuttingLocation.value || "All locations",
			advance: 0,
			details: grouped.value.rows.map((r) => ({
				operation: "Cutting",
				cutter: r.cutter,
				employee: r.employee || undefined,
				employee_name: r.employee_name || undefined,
				lot: r.lot,
				item: r.item,
				uom: r.uom || "Pcs",
				qty: toNumber(r.qty),
				excess_qty: 0,
				rate: r.rate ?? 0,
				amount: r.amount ?? 0,
			})),
		}
		const saved = await saveWorkEntry(payload, {
			name: draftName.value || null,
			submit: false,
			departmentScope: "cutting",
		})
		draftName.value = saved?.name || draftName.value
		draftModified.value = saved?.modified || ""
		dirty.value = false
		showErrors.value = false
		toast.add({
			severity: "success",
			summary: `Saved draft ${draftName.value}`,
			life: 3500,
		})
		if (draftName.value && route.query.draft !== draftName.value) {
			router.replace({ query: { draft: draftName.value } })
		}
	} catch (err) {
		serverErrors.value = [err?.message || "Unable to save cutting draft."]
		showErrors.value = true
	} finally {
		busy.value = false
		activeAction.value = ""
	}
}

function requestSubmit() {
	if (busy.value) return
	serverErrors.value = []
	triedAction.value = "submit"
	if (checkIssues.value.base.length > 0 || checkIssues.value.submitOnly.length > 0) {
		showErrors.value = true
		window.scrollTo({ top: 0, behavior: "smooth" })
		return
	}
	openConfirm("submit")
}

function openConfirm(action) {
	if (action === "delete") {
		confirmState.value = {
			action: "delete",
			title: `Delete ${draftName.value}?`,
			message: `Are you sure you want to delete ${draftName.value}?`,
			confirmLabel: "Delete",
			severity: "danger",
		}
	} else {
		const n = grouped.value.cutterCount
		confirmState.value = {
			action: "submit",
			title: `Submit cutting for ${formatDdmmyyyy(appliedDate.value)}?`,
			message: `Are you sure you want to submit ${n} ${n === 1 ? "employee entry" : "employee entries"} for ${formatDdmmyyyy(appliedDate.value)}?`,
			confirmLabel: "Submit",
			severity: "primary",
		}
	}
	confirmVisible.value = true
}

async function executeConfirm() {
	const action = confirmState.value.action
	if (!action || busy.value) return
	busy.value = true
	activeAction.value = action
	serverErrors.value = []
	try {
		if (action === "delete") {
			const id = draftName.value
			await bulkDeleteWorkEntries([id])
			confirmVisible.value = false
			router.push({ name: "cutting-work-entry", query: { flash: `Deleted draft ${id}.` } })
		} else {
			const values = {
				date: appliedDate.value,
				unit: unit.value || "Unit - 2",
				cutting_location: cuttingLocation.value || "All locations",
				rows: grouped.value.rows.map((r) => ({
					cutter: r.cutter,
					employee: r.employee,
					employee_name: r.employee_name,
					lot: r.lot,
					item: r.item,
					uom: r.uom || "Pcs",
					qty: round2(toNumber(r.qty)),
				})),
			}
			const res = await submitCuttingBatch(values, draftName.value || null)
			confirmVisible.value = false
			const created = Array.isArray(res?.created) ? res.created : []
			const count = res?.count ?? created.length
			const names = created
				.map((e) => (typeof e === "string" ? e : `${e.name}${e.employee_name ? ` ${e.employee_name}` : ""}`))
				.join(", ")
			const msg = `Created ${count} ${count === 1 ? "entry" : "entries"} for ${formatDdmmyyyy(appliedDate.value)}${names ? `: ${names}` : ""}`
			router.push({ name: "cutting-work-entry", query: { flash: msg } })
		}
	} catch (err) {
		confirmVisible.value = false
		serverErrors.value = [err?.message || `Unable to ${action} cutting batch.`]
		showErrors.value = true
		window.scrollTo({ top: 0, behavior: "smooth" })
	} finally {
		busy.value = false
		activeAction.value = ""
	}
}

async function init() {
	const seq = ++initSeq
	fetchSeq++
	fetching.value = false
	rateDialogVisible.value = false
	confirmVisible.value = false
	initializing.value = true
	initError.value = ""
	try {
		const draftId = route.query.draft ? String(route.query.draft) : ""
		const [ctx, ratesRes, doc] = await Promise.all([
			getWorkEntryContext("cutting"),
			getRateMap("cutting").catch(() => ({ map: {} })),
			draftId ? getWorkEntry(draftId, "cutting") : Promise.resolve(null),
		])
		if (seq !== initSeq) return
		context.value = ctx || {}
		rateMap.value = ratesRes?.by_key || ratesRes?.map || {}
		unit.value = ctx?.default_unit || "Unit - 2"

		if (draftId) {
			if (doc) {
				draftName.value = doc.name
				draftModified.value = doc.modified || ""
				date.value = doc.date || todayIso()
				unit.value = doc.unit || unit.value
				cuttingLocation.value = doc.cutting_location
					? normalizeCuttingLocation(doc.cutting_location)
					: DEFAULT_CUTTING_LOCATION
				appliedDate.value = doc.date || ""
				const details = doc.work_details || doc.details || []
				rows.value = details.map((d) => {
					const empId = String(d.employee || "").trim()
					return {
						operation: "Cutting",
						cutter: d.cutter || d.employee_name || d.employee || "",
						employee: empId,
						employee_name: cleanEmpName(d.employee_name || "", empId),
						lot: d.lot || "",
						production_detail: d.production_detail || "",
						item: d.item || "",
						item_name: d.item_name || "",
						uom: d.uom || "Pcs",
						qty: toNumber(d.qty),
					}
				})
				ensureNavSequence(doc.name)
			} else {
				draftName.value = ""
				draftModified.value = ""
			}
		} else {
			draftName.value = ""
			draftModified.value = ""
			cuttingLocation.value = DEFAULT_CUTTING_LOCATION
			appliedDate.value = ""
			rows.value = []
			navSequence.value = []
		}
	} catch (err) {
		if (seq === initSeq) {
			initError.value = err?.message || "Unable to load Cutting editor."
		}
	} finally {
		if (seq === initSeq) initializing.value = false
	}
}

watch(
	() => route.query.draft,
	(nextDraft, prevDraft) => {
		if (nextDraft !== prevDraft && (initError.value || String(nextDraft || "") !== draftName.value)) init()
	},
)

onMounted(() => {
	init()
})

onBeforeUnmount(() => {
	initSeq++
	fetchSeq++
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

.we-error-list {
	display: grid;
	gap: 4px;
}

.we-error-list ul {
	margin: 2px 0 0;
	padding-left: 18px;
	font-size: var(--erp-font-size-caption);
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

.we-cut-form-grid {
	display: grid;
	grid-template-columns: repeat(3, minmax(0, 1fr)) auto;
	gap: var(--erp-space-3);
	align-items: end;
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
}

.we-cut-fetch {
	display: flex;
	align-items: center;
	gap: 10px;
	flex-wrap: wrap;
}

.we-fetch-hint {
	color: var(--erp-attention-text);
	font-size: var(--erp-font-size-caption);
	font-weight: 600;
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

.we-summary-status {
	grid-column: 1 / -1;
	padding-top: 2px;
}

/* Cutting Rows Card */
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
	flex-wrap: wrap;
}

.we-src-note {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
}

.we-empty-wrap {
	padding: var(--erp-space-4);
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

.we-table tfoot td {
	height: 36px;
	padding: 6px 10px;
	background: var(--erp-surface-soft);
	color: var(--erp-text);
	font-weight: 600;
	border-top: 1px solid var(--erp-border);
	border-bottom: 0;
}

.we-subtotal-row td {
	height: 32px;
	padding: 4px 10px;
	background: var(--erp-surface-soft);
	color: var(--erp-text-secondary);
	font-size: var(--erp-font-size-caption);
	font-weight: 600;
	border-bottom: 1px solid var(--erp-border);
}

.we-num { font-variant-numeric: tabular-nums; }
.we-emp-name {
	color: var(--erp-text);
	font-size: var(--erp-font-size-table);
	font-weight: 500;
	line-height: 1.25;
}
.we-emp-id {
	color: var(--erp-accent-ink);
	font-family: var(--erp-font-family-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
	font-size: var(--erp-font-size-caption);
	font-weight: 600;
	font-variant-numeric: tabular-nums;
}
.we-lot-link { color: var(--erp-accent-ink); font-weight: 500; }
.we-item-cell { color: var(--erp-text); font-weight: 500; }
.we-cell-bold { color: var(--erp-text); font-weight: 600; }
.we-cell-cap { color: var(--erp-text-muted); font-size: var(--erp-font-size-min); margin-top: 2px; }
.we-dash { color: var(--erp-text-subtle); }

.we-cutter-inline {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	line-height: 1.25;
}

.we-cutter-tag {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
}

.we-cutter-unlinked {
	display: inline-flex;
	align-items: center;
	gap: 8px;
	flex-wrap: wrap;
}

.we-table td :deep(.p-button-sm:not(.p-button-icon-only)) {
	min-height: 24px;
	height: 24px;
	padding: 0 8px;
	font-size: var(--erp-font-size-min);
}

.we-uom-select {
	width: 96px;
}

.we-rate-inline {
	display: inline-flex;
	align-items: center;
	justify-content: flex-end;
	gap: 6px;
	flex-wrap: wrap;
}

@media (max-width: 1080px) {
	.we-editor-grid {
		grid-template-columns: 1fr;
	}
}

@media (max-width: 900px) {
	.we-cut-form-grid {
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

	.we-cut-form-grid {
		grid-template-columns: 1fr;
	}
}
</style>

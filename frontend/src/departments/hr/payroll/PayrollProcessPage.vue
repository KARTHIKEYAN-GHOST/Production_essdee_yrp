<template>
	<DepartmentPage :title="processId" back-to="/hr/payroll-process" back-label="Payroll Process" :show-title="false" flat full-width inline-navigation>
		<div v-if="p.loading.value && !doc" class="payroll-page" aria-label="Loading payroll process"><Skeleton height="44px" /><Skeleton height="72px" /><Skeleton height="360px" /></div>
		<WorkspaceLoadError v-else-if="p.loadError.value && !doc" title="This payroll process could not be loaded" :message="p.loadError.value" :loading="p.loading.value" @retry="p.load()" />
		<div v-else-if="doc" class="payroll-page">
			<header class="payroll-header">
				<h1><DocumentNameCopy :name="doc.name" /></h1>
				<span class="payroll-header__period">{{ formatDisplayDate(doc.from_date) }} → {{ formatDisplayDate(doc.to_date) }} · {{ doc.branch || "All units" }}<template v-if="doc.employment_type"> · {{ doc.employment_type }}</template><template v-if="doc.department"> · {{ doc.department }}</template><template v-if="doc.shift"> · {{ doc.shift }}</template><template v-if="doc.employee"> · {{ doc.employee }}</template> · {{ doc.company }}<template v-if="doc.employee_status"> · {{ doc.employee_status }} employees only</template></span>
				<span class="payroll-pill" :class="`payroll-pill--${statusTone(status)}`">{{ status }}</span>
				<span v-if="p.saving.value" class="payroll-hint"><i class="pi pi-spin pi-spinner" aria-hidden="true" /> Saving…</span>
				<span v-else-if="p.localEdits.value.size" class="payroll-hint">Unsaved changes</span>
				<div class="payroll-header__actions">
					<Button v-if="status === 'Draft'" label="Refetch from report" icon="pi pi-refresh" severity="secondary" outlined size="small" :disabled="busy" :loading="p.acting.value === 'refetch'" @click="confirmRefetch" />
					<Button as="a" :href="processDeskUrl(doc.name, p.access.value.deskUrl)" target="_blank" rel="noopener" label="Open in Desk" icon="pi pi-external-link" severity="secondary" text size="small" />
					<Button type="button" icon="pi pi-ellipsis-v" severity="secondary" text size="small" class="payroll-header__more" aria-label="More actions" title="More actions" aria-haspopup="menu" aria-controls="payroll-header-menu" :loading="exporting" :disabled="exporting" @click="toggleHeaderMenu" />
					<Menu id="payroll-header-menu" ref="headerMenu" :model="headerMenuItems" popup />
				</div>
			</header>
			<DocumentLiveBar :state="p.live.state.value" :modified-at="p.live.remoteModified.value" :dirty="p.isDirty.value" :reloading="p.live.reloading.value" @reload="p.live.refresh()" />
			<div v-if="p.saveError.value" class="payroll-alert payroll-alert--danger" role="alert">
				<i class="pi pi-exclamation-circle" aria-hidden="true" />
				<span class="payroll-spacer">Not saved: <template v-for="(segment, index) in messageSegments(p.saveError.value)" :key="index"><a v-if="segment.href" :href="segment.href" target="_blank" rel="noopener">{{ segment.text }}</a><template v-else>{{ segment.text }}</template></template></span>
				<Button label="Retry" size="small" severity="danger" text @click="p.flush()" />
				<Button label="Discard edits" size="small" severity="secondary" text @click="p.discardEdits()" />
			</div>
			<PayrollStepper :active-step="activeStep" :status="status" :reachable="reachable" @go="goToStep" />
			<div v-if="doc.rejection_reason && status === 'Draft'" class="payroll-alert payroll-alert--danger" role="alert">
				<i class="pi pi-times-circle" aria-hidden="true" /><span>Rejected: {{ doc.rejection_reason }}. Fix the wages and request again.</span>
			</div>
			<Message v-if="yrpDraftWorkEntriesCount > 0 && ['Draft', 'PF Pending'].includes(status)" severity="warn" :closable="false">
				{{ yrpDraftWorkEntriesCount }} draft YRP Work {{ yrpDraftWorkEntriesCount === 1 ? "Entry" : "Entries" }} in this period are not included yet — submit them in Finishing/Cutting Work Entry and click Refetch.
			</Message>

			<PayrollDone v-if="activeStep === 'done'" :doc="doc" :desk-url="p.access.value.deskUrl" @start-another="startAnother" />
			<template v-else>
				<div v-if="lockedNote" class="payroll-alert payroll-alert--warn"><i class="pi pi-lock" aria-hidden="true" /><span>{{ lockedNote }}</span></div>
				<PayrollPfPanel v-if="activeStep === 'pf'" :status="status" :is-approver="Boolean(p.access.value.isApprover)" :approved-by="doc.pf_approved_by || ''" :approved-on="doc.pf_approved_on || ''" :acting="p.acting.value" @request="requestPf" @approve="approve" @reject="rejectVisible = true" />
				<PayrollReview v-if="activeStep === 'review'" :doc="doc" :rows="rows" :can-fix="!['Submitted', 'Cancelled'].includes(status)" :edited-count="p.editedNames.value.size" @fix="fixRow" />
				<template v-else>
					<PayrollKpis :step="activeStep" :totals="totals" @select="view = $event" />
					<PayrollTable
						ref="table"
						v-model:search="search"
						v-model:department="department"
						v-model:employment-type="employmentType"
						v-model:view="view"
						v-model:issue-type="issueType"
						v-model:sort-field="sortField"
						v-model:sort-order="sortOrder"
						:step="activeStep"
						:branch="doc.branch || ''"
						:rows="visibleRows"
						:pool-rows="poolRows"
						:all-rows="rows"
						:status="status"
						:edit-context="p.editContext.value"
						:editable="tableEditable"
						:profiles="p.profiles.value"
						:edited-names="p.editedNames.value"
						:selected="selected"
						:delete-count="deletableSelectedRows.length"
						:can-delete-issue="canDeleteInIssues"
						@delete="confirmDeleteRows()"
						@delete-row="confirmDeleteSingleRow"
						@edit="editRow"
						@open="openEmployee"
						@fix="fixRow"
						@invalid="toast.add({ group: 'payroll', severity: 'error', summary: $event, life: 5000 })"
						@toggle="toggleRow"
						@toggle-all="toggleAll"
					/>
				</template>
			</template>

			<PayrollBulkBar :count="selectedRows.length" :actions="bulkConfig.actions" :hint="bulkConfig.hint" :busy="busy || p.saving.value" @apply="applyBulk" @clear="clearSelection" @missing-amount="toast.add({ severity: 'warn', summary: 'Enter an amount first', life: 3000 })" />
			<footer v-if="activeStep !== 'done'" class="payroll-footer">
				<div class="payroll-footer__inner">
					<Button v-if="activeStep !== 'wages'" label="Back" icon="pi pi-arrow-left" severity="secondary" outlined :disabled="busy" @click="goBack" />
					<span class="payroll-footer__note">{{ footer.note }}</span>
					<span class="payroll-spacer" />
					<Button v-if="footer.next" :label="footer.next.label" :icon="footer.next.icon || 'pi pi-arrow-right'" icon-pos="right" :severity="footer.next.severity" :disabled="busy || footer.next.disabled" :loading="footer.next.loading" @click="footer.next.run" />
				</div>
			</footer>
		</div>

		<PayrollEmployeeDialog v-model:visible="employeeVisible" :row="employeeRow" :status="status" :edit-context="p.editContext.value" :profiles="p.profiles.value" :branch="doc?.branch || ''" :saving="p.saving.value || p.acting.value === 'update_employee_details'" :issue="employeeIssue" :issue-position="issuePosition" :has-next-issue="Boolean(employeeIssue && nextIssueRow())" :error="employeeError" @save="saveEmployee" />
		<PayrollRejectDialog v-model:visible="rejectVisible" :busy="p.acting.value === 'reject_pf'" @confirm="reject" />
		<PayrollSubmitDialog v-model:visible="submitVisible" :busy="p.acting.value === 'submit'" :employees="slipRows.length" :issue-count="rows.length - slipRows.length" :net="slipNet" :initial-draft="Boolean(Number(doc?.slips_as_draft))" @confirm="submit" />
		<DocumentConfirmationDialog v-model:visible="confirmVisible" :title="confirmation.title" :message="confirmation.message" :confirm-label="confirmation.label" :confirm-icon="confirmation.icon" :severity="confirmation.severity" :cancel-label="confirmation.cancelLabel || 'Cancel'" :busy="busy || p.saving.value" @confirm="runConfirmation" />
		<DocumentErrorDialog :message="actionError" title="Payroll action could not be completed" @dismiss="actionError = ''" />
		<Toast group="payroll" position="bottom-right">
			<template #message="{ message }">
				<div class="payroll-toast"><div><strong>{{ message.summary }}</strong><p v-if="message.detail">{{ message.detail }}</p></div><Button v-if="message.undo" label="Undo" size="small" text @click="undo(message)" /></div>
			</template>
		</Toast>
	</DepartmentPage>
</template>

<script setup>
import Button from "primevue/button"
import Menu from "primevue/menu"
import Message from "primevue/message"
import Skeleton from "primevue/skeleton"
import Toast from "primevue/toast"
import { useToast } from "primevue/usetoast"
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue"
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from "vue-router"

import { messageSegments } from "../../../api/messageLinks.js"
import DocumentNameCopy from "../../../components/common/DocumentNameCopy.vue"
import WorkspaceLoadError from "../../../components/common/WorkspaceLoadError.vue"
import DepartmentPage from "../../../components/DepartmentPage.vue"
import DocumentConfirmationDialog from "../../../components/documents/DocumentConfirmationDialog.vue"
import DocumentErrorDialog from "../../../components/documents/DocumentErrorDialog.vue"
import DocumentLiveBar from "../../../components/documents/DocumentLiveBar.vue"
import { formatDisplayDate } from "../../../utils/dateFormat.js"
import PayrollBulkBar from "./components/PayrollBulkBar.vue"
import PayrollDone from "./components/PayrollDone.vue"
import PayrollEmployeeDialog from "./components/PayrollEmployeeDialog.vue"
import PayrollKpis from "./components/PayrollKpis.vue"
import PayrollPfPanel from "./components/PayrollPfPanel.vue"
import PayrollRejectDialog from "./components/PayrollRejectDialog.vue"
import PayrollReview from "./components/PayrollReview.vue"
import PayrollStepper from "./components/PayrollStepper.vue"
import PayrollSubmitDialog from "./components/PayrollSubmitDialog.vue"
import PayrollTable from "./components/PayrollTable.vue"
import { approvePf, backToEdit, exportPayrollProcessExcel, openReview, processDeskUrl, refetchProcess, rejectPf, requestPfApproval, submitPayrollProcess } from "./payrollApi.js"
import { BULK_LABELS, buildPayrollExportRows, bulkActionsFor, canDeleteIssueRows, columnsFor, filterRows, formatMoney, getTotals, hasIssueType, issueInfo, keepShownSelection, reachableSteps, sortRows, statusTone, stepForStatus } from "./payrollRules.js"
import { usePayrollProcess } from "./usePayrollProcess.js"
import "./payroll.css"

const props = defineProps({ processId: { type: String, required: true } })
const FILTER_DEFAULTS = { view: "all", search: "", department: "", employmentType: "", issueType: "", sortField: "", sortOrder: 0 }
const route = useRoute()
const router = useRouter()
const toast = useToast()
const p = usePayrollProcess(() => props.processId)
const table = ref(null)
const headerMenu = ref(null)
const exporting = ref(false)
const activeStep = ref("wages")
const search = ref("")
const department = ref("")
const employmentType = ref("")
const view = ref("all")
const issueType = ref("")
const sortField = ref("")
const sortOrder = ref(0)
const stepFilters = new Map()
const selected = ref(new Set())
const employeeVisible = ref(false)
const employeeName = ref("")
const employeeIssue = ref("")
const rejectVisible = ref(false)
const submitVisible = ref(false)
const confirmVisible = ref(false)
const confirmation = ref({})
const actionError = ref("")
const employeeError = ref("")
let stepInitialised = false

const doc = computed(() => p.doc.value)
const rows = computed(() => p.rows.value)
const status = computed(() => p.status.value)
const yrpDraftWorkEntriesCount = computed(() => Number(doc.value?.yrp_draft_work_entries || 0))
const reachable = computed(() => reachableSteps(status.value))
const busy = computed(() => Boolean(p.acting.value))
const headerMenuItems = computed(() => [
	{
		label: "Export Excel",
		icon: "pi pi-file-excel",
		disabled: !rows.value.length || exporting.value,
		command: () => exportExcel(),
	},
	{
		label: "Back",
		icon: "pi pi-arrow-left",
		disabled: busy.value || exporting.value,
		command: () => confirmLeaveToReport(),
	},
])
const canDeleteInIssues = computed(() => canDeleteIssueRows(status.value, p.editContext.value))
const deletableSelectedRows = computed(() => {
	if (status.value === "Draft") return selectedRows.value
	if (view.value === "issues" && canDeleteInIssues.value) return selectedRows.value.filter((row) => row.issueList.length)
	return []
})
const totals = computed(() => getTotals(rows.value))
const slipRows = computed(() => rows.value.filter((row) => !row.issueList.length))
const slipNet = computed(() => slipRows.value.reduce((sum, row) => sum + Number(row.net_amount || 0), 0))
const lockedNote = computed(() => {
	if (activeStep.value !== "wages" || status.value === "Draft") return ""
	return ["Submitted", "Cancelled"].includes(status.value) ? `Read only: this payroll is ${status.value.toLowerCase()}.` : "Wages are locked: PF approval was already requested."
})
const filterContext = computed(() => ({ profiles: p.profiles.value, editedNames: p.editedNames.value }))
const poolRows = computed(() => rows.value.filter((row) => (!department.value || row.department === department.value) && (!employmentType.value || row.employment_type === employmentType.value)))
const activeSortColumn = computed(() => {
	if (!sortField.value) return null
	return columnsFor(activeStep.value, view.value, { rows: rows.value }).columns.find((item) => item.key === sortField.value && item.sortable) || null
})
const visibleRows = computed(() => {
	const filtered = filterRows(poolRows.value, { search: search.value, view: view.value, context: filterContext.value })
		.filter((row) => view.value !== "issues" || !issueType.value || hasIssueType(row, issueType.value))
	return activeSortColumn.value && sortOrder.value
		? sortRows(filtered, { field: sortField.value, order: sortOrder.value }, { column: activeSortColumn.value, profiles: p.profiles.value })
		: filtered
})
const tableEditable = computed(() => activeStep.value === stepForStatus(status.value))
const bulkConfig = computed(() => (tableEditable.value || view.value === "issues"
	? bulkActionsFor(activeStep.value, view.value, status.value, { ...p.editContext.value, issueType: issueType.value })
	: { actions: [], hint: "" }))
/** Rows with issues in the order the table shows them, for "Save & next issue". */
const issueOrder = computed(() => (view.value === "issues" ? visibleRows.value : rows.value).filter((row) => row.issueList.length))
const issuePosition = computed(() => {
	const index = issueOrder.value.findIndex((row) => row.name === employeeName.value)
	return employeeIssue.value && index >= 0 ? `${index + 1} of ${issueOrder.value.length}` : ""
})
// Bulk actions only touch ticked rows the user can see under the current filters.
const selectedRows = computed(() => visibleRows.value.filter((row) => selected.value.has(row.name)))
const employeeRow = computed(() => rows.value.find((row) => row.name === employeeName.value) || null)
const canSubmit = computed(() => status.value === "Review" && Number(doc.value?.docstatus) === 0 && Boolean(p.access.value.canSubmit) && slipRows.value.length > 0 && !p.isDirty.value)
const footer = computed(() => {
	const t = totals.value
	const step = activeStep.value
	if (step === "wages") return { note: `${t.employees} employees · salary ${formatMoney(t.salary)}`, next: { label: status.value === "Draft" ? "Next: PF approval" : "Next", run: () => goToStep("pf") } }
	if (step === "pf") {
		const approved = reachable.value.includes("deductions")
		return { note: approved ? "PF approved" : "Approve PF to continue", next: { label: "Next: Deductions", disabled: !approved, run: () => goToStep("deductions") } }
	}
	if (step === "deductions") {
		const run = status.value === "PF Approved" ? openReviewStep : () => goToStep("review")
		return { note: `net ${formatMoney(t.net)} · ${t.issues} issue(s)`, next: { label: "Next: Review", loading: p.acting.value === "open_review", disabled: !reachable.value.includes("review") && status.value !== "PF Approved", run } }
	}
	if (status.value !== "Review") return { note: `${t.employees} slips · ${formatMoney(doc.value?.total_net)}`, next: stepForStatus(status.value) === "done" ? { label: "Result", run: () => goToStep("done") } : null }
	const issues = Number(doc.value?.issue_count || 0)
	const note = issues && issues >= t.employees ? "Every employee has an issue: fix at least one to submit" : issues ? `${issues} employee(s) with issues can be skipped at submit` : p.access.value.canSubmit ? `Ready · ${t.employees} slips · ${formatMoney(doc.value?.total_net)}` : "You do not have permission to submit"
	return { note, next: { label: "Submit payroll", icon: "pi pi-check", severity: "contrast", disabled: !canSubmit.value, run: () => { submitVisible.value = true } } }
})

watch(status, (next) => {
	if (!next) return
	const statusStep = stepForStatus(next)
	if (!stepInitialised) {
		stepInitialised = true
		const requested = String(route.query.step || "")
		activeStep.value = reachableSteps(next).includes(requested) ? requested : statusStep
		return
	}
	if (statusStep === "done" || (activeStep.value !== "done" && !reachable.value.includes(activeStep.value))) activeStep.value = statusStep
})
watch(() => props.processId, () => {
	// A different process starts clean: no filters, selection, dialogs or errors from the last one.
	stepInitialised = false
	stepFilters.clear()
	view.value = FILTER_DEFAULTS.view
	search.value = FILTER_DEFAULTS.search
	department.value = FILTER_DEFAULTS.department
	employmentType.value = FILTER_DEFAULTS.employmentType
	issueType.value = FILTER_DEFAULTS.issueType
	sortField.value = FILTER_DEFAULTS.sortField
	sortOrder.value = FILTER_DEFAULTS.sortOrder
	clearSelection()
	employeeVisible.value = false
	rejectVisible.value = false
	submitVisible.value = false
	actionError.value = ""
	employeeError.value = ""
})
watch(visibleRows, (shown) => { selected.value = keepShownSelection(selected.value, shown) })

/** Each step keeps its own chip, search and filters, so coming back finds them as left. */
function goToStep(step) {
	if (step !== "done" && !reachable.value.includes(step)) return
	stepFilters.set(activeStep.value, { view: view.value, search: search.value, department: department.value, employmentType: employmentType.value, issueType: issueType.value, sortField: sortField.value, sortOrder: sortOrder.value })
	const saved = { ...FILTER_DEFAULTS, ...stepFilters.get(step) }
	activeStep.value = step
	clearSelection()
	view.value = saved.view
	search.value = saved.search
	department.value = saved.department
	employmentType.value = saved.employmentType
	issueType.value = saved.issueType
	sortField.value = saved.sortField
	sortOrder.value = saved.sortOrder
	window.scrollTo?.({ top: 0 })
}

function clearSelection() {
	selected.value = new Set()
}

function toggleRow(name, checked) {
	const next = new Set(selected.value)
	if (checked) next.add(name)
	else next.delete(name)
	selected.value = next
}

function toggleAll(checked) {
	const next = new Set(selected.value)
	visibleRows.value.forEach((row) => (checked ? next.add(row.name) : next.delete(row.name)))
	selected.value = next
}

function editRow(name, values) {
	p.edit(name, values)
}

async function approveBankAccounts() {
	const targets = selectedRows.value.filter((row) => hasIssueType(row, "Bank account not approved"))
	if (!targets.length) return
	try {
		if (await p.updateEmployees(Object.fromEntries(targets.map((row) => [row.employee, { sd_bank_account_status: "Approved" }])))) {
			clearSelection()
			toast.add({ group: "payroll", severity: "success", summary: `${BULK_LABELS.approveBank}: ${targets.length} · saved to Employee`, life: 5000 })
		}
	} catch (reason) {
		actionError.value = reason?.message || "Unable to approve the bank accounts."
	}
}

async function applyBulk(action, amount) {
	if (busy.value || p.saving.value) return
	if (action === "approveBank") return approveBankAccounts()
	const label = BULK_LABELS[action]
	const result = p.bulk(selectedRows.value, action, amount)
	const names = [...result.changes.keys()]
	if (names.length && view.value !== "issues" && names.some((name) => !visibleRows.value.some((row) => row.name === name))) view.value = "edited"
	const saved = await result.saved
	const skipped = result.skipped.map((row) => row.employee_name || row.employee)
	const detail = skipped.length ? `Skipped: ${skipped.slice(0, 6).join(", ")}${skipped.length > 6 ? ` +${skipped.length - 6} more` : ""}` : ""
	if (saved) toast.add({ group: "payroll", severity: skipped.length ? "warn" : "success", summary: `${label}: ${names.length} updated${skipped.length ? ` · ${skipped.length} skipped` : ""}`, detail, undo: names.length > 0, life: 7000 })
}

async function undo(message) {
	toast.remove(message)
	if (await p.undo()) toast.add({ group: "payroll", severity: "warn", summary: "Change undone", life: 3000 })
}

function openEmployee(name, issue = "") {
	employeeError.value = ""
	employeeName.value = name
	employeeIssue.value = issue
	employeeVisible.value = true
}

function nextIssueRow() {
	const order = issueOrder.value
	const index = order.findIndex((row) => row.name === employeeName.value)
	return order.slice(index + 1).find((row) => row.issueList.length) || order.find((row) => row.name !== employeeName.value && row.issueList.length) || null
}

/** Row values go to the payroll, employee values to the Employee master; "next" opens the next employee with an issue. */
async function saveEmployee(name, values, employeeValues, next) {
	const row = rows.value.find((item) => item.name === name)
	const employeeChanges = Object.keys(employeeValues || {}).length ? { [row.employee]: employeeValues } : null
	employeeError.value = ""
	const failed = (reason) => { employeeError.value = reason?.message || p.saveError.value || "Unable to save the employee." }
	try {
		if (employeeChanges && !(await p.updateEmployees(employeeChanges))) return failed()
		if (Object.keys(values).length && !(await p.applyChanges(new Map([[name, values]]), "employee"))) return failed()
	} catch (reason) {
		return failed(reason)
	}
	if (employeeChanges || Object.keys(values).length) {
		toast.add({ group: "payroll", severity: "success", summary: `${row?.employee_name || name} updated${employeeChanges ? " · saved to Employee" : ""}`, undo: !employeeChanges && Object.keys(values).length > 0, life: 7000 })
	}
	const target = next ? nextIssueRow() : null
	if (target) openEmployee(target.name, target.issueList[0])
	else {
		employeeVisible.value = false
		if (next) toast.add({ group: "payroll", severity: "success", summary: "No more employees with issues", life: 3000 })
	}
}

async function runAction(key, command, { success = "", severity = "success", nextStep = "" } = {}) {
	try {
		if (!(await p.action(key, command))) return false
		if (nextStep) goToStep(nextStep)
		if (success) toast.add({ severity, summary: success, life: 3500 })
		return true
	} catch (reason) {
		actionError.value = reason?.message || "Unable to complete this payroll action."
		return false
	}
}

const requestPf = () => runAction("request_pf_approval", requestPfApproval, { success: "PF approval requested. Wages are locked." })
const approve = () => runAction("approve_pf", approvePf, { success: "PF approved" })
const openReviewStep = () => runAction("open_review", openReview, { nextStep: "review" })

async function reject(reason) {
	if (await runAction("reject_pf", (name) => rejectPf(name, reason), { success: "PF rejected. Back to wages.", severity: "warn", nextStep: "wages" })) rejectVisible.value = false
}

function askConfirmation(options) {
	confirmation.value = { icon: "pi pi-check", severity: "warn", ...options }
	confirmVisible.value = true
}

async function runConfirmation() {
	const run = confirmation.value.run
	confirmVisible.value = false
	await run?.()
}

function confirmDeleteRows(targets = deletableSelectedRows.value) {
	if (!targets.length) return
	const names = targets.map((row) => row.name)
	const people = targets.map((row) => row.employee_name || row.employee)
	askConfirmation({
		title: `Delete ${names.length} employee${names.length === 1 ? "" : "s"}?`,
		message: `${people.slice(0, 6).join(", ")}${people.length > 6 ? ` +${people.length - 6} more` : ""} will be removed from this payroll. No salary slip is made for them. Refetch from report brings them back.`,
		label: "Delete", icon: "pi pi-trash", severity: "danger",
		run: async () => {
			if (!(await p.removeRows(names))) return
			const next = new Set(selected.value)
			names.forEach((name) => next.delete(name))
			selected.value = next
			toast.add({ severity: "success", summary: `${names.length} employee${names.length === 1 ? "" : "s"} removed`, life: 4000 })
		},
	})
}

function confirmDeleteSingleRow(name) {
	const row = rows.value.find((item) => item.name === name)
	if (row) confirmDeleteRows([row])
}

function confirmRefetch() {
	askConfirmation({ title: "Refetch from report?", message: "This replaces every row with fresh wages from the Weekly Employee Report. Your edits on this process will be lost.", label: "Refetch", icon: "pi pi-refresh", run: () => runAction("refetch", refetchProcess, { success: "Rows refetched from the report" }) })
}

function confirmBackToEdit(then) {
	askConfirmation({ title: "Move back to editing?", message: "The payroll leaves Review and goes back to Deductions. Open the Review again before submitting.", label: "Back to edit", icon: "pi pi-pencil", run: async () => { if (await runAction("back_to_edit", backToEdit, { nextStep: "deductions" })) then?.() } })
}

function fixRow(name, issue = "") {
	const row = rows.value.find((item) => item.name === name)
	const target = issue || row?.issueList[0] || ""
	if (status.value === "Review" && issueInfo(target).target === "row") confirmBackToEdit(() => openEmployee(name, target))
	else openEmployee(name, target)
}

function goBack() {
	const previous = { pf: "wages", deductions: "pf", review: "deductions" }[activeStep.value]
	if (activeStep.value === "review" && status.value === "Review") confirmBackToEdit()
	else if (previous) goToStep(previous)
}

async function submit({ slipsAsDraft, skipIssues }) {
	if (await runAction("submit", (name) => submitPayrollProcess(name, { slipsAsDraft, skipIssues }), { nextStep: "done" })) submitVisible.value = false
}

function confirmLeaveToReport() {
	askConfirmation({
		title: "Return to Weekly Employee Report?",
		message: "This payroll process will stay saved as-is. Do you want to leave and return to the report screen?",
		label: "Confirm",
		cancelLabel: "Stay",
		icon: "pi pi-arrow-left",
		severity: "warn",
		run: async () => {
			if (p.isDirty.value) await p.flush()
			router.push({ name: "hr-payroll-process" })
		},
	})
}

function toggleHeaderMenu(event) {
	headerMenu.value?.toggle(event)
}

async function exportExcel() {
	if (exporting.value || !doc.value || !rows.value.length) return
	exporting.value = true
	try {
		if (p.isDirty.value) await p.flush()
		const exportRows = buildPayrollExportRows(rows.value, { branch: doc.value.branch || "", profiles: p.profiles.value })
		await exportPayrollProcessExcel(doc.value.name, exportRows)
	} catch (reason) {
		actionError.value = reason?.message || "Unable to export the payroll process."
	} finally {
		exporting.value = false
	}
}

function startAnother() {
	const { from_date: fromDate, to_date: toDate, company } = doc.value || {}
	router.push({ name: "hr-payroll-process", query: { from_date: fromDate, to_date: toDate, company } })
}

function isTyping(target) {
	return ["INPUT", "TEXTAREA", "SELECT"].includes(target?.tagName) || target?.isContentEditable
}

function onKeydown(event) {
	if (employeeVisible.value || rejectVisible.value || submitVisible.value || confirmVisible.value || !doc.value) return
	if (event.key === "Escape" && selected.value.size) clearSelection()
	if (isTyping(event.target)) return
	if (event.key === "/" && table.value) {
		event.preventDefault()
		table.value.focusSearch()
	}
	if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a" && table.value) {
		event.preventDefault()
		toggleAll(true)
	}
}

function beforeUnload(event) {
	if (!p.isDirty.value) return
	event.preventDefault()
	event.returnValue = ""
}

async function canLeave() {
	if (!p.isDirty.value || (await p.flush())) return true
	return window.confirm("Some payroll edits could not be saved. Leave and lose them?")
}
onBeforeRouteLeave(canLeave)
// Opening another process reuses this page, so it needs the same unsaved-edits guard.
onBeforeRouteUpdate((to, from) => (to.params.processId !== from.params.processId ? canLeave() : true))
onMounted(() => {
	window.addEventListener("keydown", onKeydown)
	window.addEventListener("beforeunload", beforeUnload)
})
onBeforeUnmount(() => {
	window.removeEventListener("keydown", onKeydown)
	window.removeEventListener("beforeunload", beforeUnload)
})
</script>

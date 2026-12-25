<template>
	<Dialog class="erp-dialog--lg payroll-employee-dialog" :visible="visible" modal :closable="!saving" :dismissable-mask="!saving" @update:visible="setVisible">
		<template #header>
			<div v-if="row" class="payroll-profile-head">
				<div class="payroll-avatar" aria-hidden="true">{{ initials(row.employee_name) }}</div>
				<div>
					<h3>{{ row.employee_name || row.employee }}</h3>
					<div class="payroll-hint">{{ row.employee }} · {{ profile.designation || "—" }}</div>
					<div class="payroll-profile-head__tags">
						<span v-for="tag in headerTags" :key="tag.label" class="payroll-tag" :class="tag.tone ? `payroll-tag--${tag.tone}` : ''">{{ tag.label }}</span>
					</div>
				</div>
			</div>
		</template>
		<div v-if="row" @keydown.enter="saveOnEnter">
			<div class="payroll-tabs" role="tablist">
				<button type="button" role="tab" :class="{ 'payroll-tab--on': tab === 'profile' }" :aria-selected="tab === 'profile'" @click="tab = 'profile'">Profile</button>
				<button type="button" role="tab" :class="{ 'payroll-tab--on': tab === 'pay' }" :aria-selected="tab === 'pay'" @click="tab = 'pay'">Pay &amp; edit<span v-if="!hasEditable" class="payroll-muted"> · read only</span></button>
			</div>
			<div v-if="tab === 'profile'">
				<section v-if="activeIssue" class="payroll-fix-panel" aria-live="polite">
					<div class="payroll-fix-panel__top">
						<i class="pi pi-exclamation-triangle" aria-hidden="true" />
						<h3>{{ activeIssue }}</h3>
						<span v-if="issuePosition" class="payroll-fix-panel__step">{{ issuePosition }}</span>
					</div>
					<p class="payroll-fix-panel__why">{{ issueInfo(activeIssue).why }}</p>
					<p v-if="fixLockedNote" class="payroll-fix-panel__note">{{ fixLockedNote }}</p>
					<div v-if="fixFields.length" class="payroll-fix-panel__fields">
						<template v-for="field in fixFields" :key="field">
							<div v-if="field === 'sd_bank_account_status'" class="payroll-option-cards" role="radiogroup" aria-label="Bank account status">
								<label class="payroll-option-card"><input v-model="fixDraft.sd_bank_account_status" type="radio" value="Pending Approval" :disabled="!isFieldOpen(field)"><i /><span><b>Not approved</b><small>Salary is held</small></span></label>
								<label class="payroll-option-card payroll-option-card--ok"><input v-model="fixDraft.sd_bank_account_status" type="radio" value="Approved" :disabled="!isFieldOpen(field)"><i /><span><b>Approved</b><small>Pay to this account</small></span></label>
								<small v-if="!isApprover" class="payroll-muted">Only an HR Manager can approve a bank account.</small>
							</div>
							<label v-else class="payroll-fix-field">
								<span>{{ FIX_LABELS[field] }}</span>
								<Select v-if="field === 'method'" v-model="fixDraft.method" :options="SLIP_METHODS.filter(Boolean)" size="small" append-to="self" :disabled="!isFieldOpen(field)" :class="{ 'payroll-input--bad': errors[field] }" />
								<span v-else-if="MONEY_FIELDS.has(field)" class="payroll-money-input" :class="{ 'payroll-input--bad': errors[field] }"><i>₹</i><input v-model="fixDraft[field]" type="number" min="0" step="any" inputmode="decimal" :autofocus="field === firstFixField" :disabled="!isFieldOpen(field)" @change="touch(field)"></span>
								<input v-else v-model="fixDraft[field]" type="text" autocomplete="off" :inputmode="field === 'bank_ac_no' ? 'numeric' : 'text'" :maxlength="MAX_LENGTH[field]" :placeholder="PLACEHOLDERS[field]" :class="{ 'payroll-input--bad': errors[field], 'payroll-input--upper': field === 'ifsc_code' }" :autofocus="field === firstFixField" :disabled="!isFieldOpen(field)" @change="touch(field)">
								<small v-if="errors[field]" class="payroll-field-error">{{ errors[field] }}</small>
							</label>
						</template>
					</div>
					<p v-if="otherIssues.length" class="payroll-fix-panel__more">Also:
						<button v-for="issue in otherIssues" :key="issue" type="button" class="payroll-issue-pill payroll-issue-pill--sm" @click="activeIssue = issue"><i class="pi pi-exclamation-circle" aria-hidden="true" />{{ issue }}</button>
					</p>
				</section>
				<section v-for="section in profileSections" :key="section.title" class="payroll-section">
					<h4>{{ section.title }}</h4>
					<div class="payroll-kv"><div v-for="item in section.items" :key="item[0]"><span>{{ item[0] }}</span><b :class="item[2] ? `payroll-tone--${item[2]}` : ''" :title="String(item[1])">{{ item[1] }}</b></div></div>
				</section>
			</div>
			<div v-else>
				<section class="payroll-section">
					<h4>Attendance &amp; wages</h4>
					<div class="payroll-kv payroll-kv--wide"><div v-for="item in attendance" :key="item[0]"><span>{{ item[0] }}</span><b>{{ item[1] }}</b></div></div>
				</section>
				<section class="payroll-section">
					<h4>Edit</h4>
					<fieldset v-for="group in groups" :key="group.title" class="payroll-edit-group" :class="{ 'payroll-edit-group--open': group.open }">
						<legend>{{ group.title }}<span v-if="!group.open" class="payroll-muted"> · locked</span></legend>
						<div class="payroll-edit-grid">
							<component :is="field.kind === 'readonly' ? 'div' : 'label'" v-for="field in group.fields" :key="field.key" class="payroll-edit-field">
								<span>{{ field.label }}</span>
								<div v-if="field.kind === 'readonly'" class="payroll-readonly-value payroll-num" :class="readonlyValue(field) > 0 ? (field.info ? 'payroll-readonly-value--info' : '') : 'payroll-muted'" :title="field.title">{{ readonlyValue(field) > 0 ? formatMoney(readonlyValue(field)) : "—" }}</div>
								<input v-else-if="field.kind === 'check'" v-model="draft[field.key]" type="checkbox" :true-value="1" :false-value="0" :disabled="field.locked || !isOpen(field.key)" @change="onCheckChange(field.key)">
								<Select v-else-if="field.options" v-model="draft[field.key]" :options="field.options.map((option) => ({ label: option || '—', value: option }))" option-label="label" option-value="value" size="small" append-to="self" class="payroll-edit-select" :disabled="!isOpen(field.key)" :ref="(select) => (selects[field.key] = select)" @click.capture="openBelow($event, field.key)" />
								<input v-else-if="field.kind === 'text'" v-model="draft[field.key]" type="text" :disabled="!isOpen(field.key)">
								<input v-else :value="draft[field.key]" type="number" min="0" :step="field.step || 'any'" :class="{ 'payroll-input--bad': payErrors[field.key] }" :title="payErrors[field.key] || ''" :disabled="!isOpen(field.key)" @input="setNumber(field.key, $event.target.value)">
							</component>
						</div>
					</fieldset>
				</section>
				<div class="payroll-preview" aria-live="polite">
					<div class="payroll-preview__line">
						<span>Salary <b class="payroll-num">{{ formatMoney(preview.salary_amount) }}</b></span>
						<span>Deductions <b class="payroll-num">{{ formatMoney(preview.total_deductions) }}</b></span>
						<span v-if="preview.total_additions">Additions <b class="payroll-num">{{ formatMoney(preview.total_additions) }}</b></span>
						<span>Net <b class="payroll-num" :class="{ 'payroll-net--negative': preview.net_amount < 0 }">{{ formatMoney(preview.net_amount) }}</b></span>
					</div>
					<div v-if="previewIssueList.length" class="payroll-preview__bad">⚠ {{ previewIssueList.join(", ") }}</div>
					<div v-else class="payroll-preview__good">✓ No issues</div>
				</div>
			</div>
		</div>
		<template #footer>
			<span class="payroll-hint payroll-employee-dialog__message" :class="{ 'payroll-employee-dialog__message--error': error }" :role="error ? 'alert' : undefined">{{ message }}</span>
			<Button label="Cancel" severity="secondary" text :disabled="saving" @click="setVisible(false)" />
			<Button label="Save" :severity="hasNextIssue ? 'secondary' : undefined" :outlined="hasNextIssue" icon="pi pi-check" :loading="saving && !savingNext" :disabled="!canSave || saving" @click="save(false)" />
			<Button v-if="hasNextIssue" :label="canFix ? 'Save & next issue' : 'Next issue'" icon="pi pi-arrow-right" icon-pos="right" :loading="saving && savingNext" :disabled="saving" @click="save(true)" />
		</template>
	</Dialog>
</template>

<script setup>
import Button from "primevue/button"
import Dialog from "primevue/dialog"
import Select from "primevue/select"
import { computed, nextTick, reactive, ref, watch } from "vue"

import { formatDisplayDate } from "../../../../utils/dateFormat.js"
import { calculateRow, canEdit, CHECK_FIELDS, fieldError, formatMoney, initials, isMigrant, issueFields, issueInfo, otShifts, pfLockReason, rowIssues, SALARY_MODES, SLIP_METHODS, TEXT_FIELDS, toNumber, toPaise, totalAdvanceBalance } from "../payrollRules.js"

const props = defineProps({
	visible: { type: Boolean, default: false },
	row: { type: Object, default: null },
	status: { type: String, default: "" },
	editContext: { type: Object, default: () => ({}) },
	profiles: { type: Map, default: () => new Map() },
	branch: { type: String, default: "" },
	saving: { type: Boolean, default: false },
	/** Issue the popup opens on; empty opens Pay & edit. */
	issue: { type: String, default: "" },
	/** "2 of 5" when stepping through issues. */
	issuePosition: { type: String, default: "" },
	hasNextIssue: { type: Boolean, default: false },
	/** Why the last save failed; shown here because the page banner sits behind this dialog. */
	error: { type: String, default: "" },
})
const emit = defineEmits(["update:visible", "save"])
const OVERLAY_ROOM = 250
const FIX_LABELS = { bank_name: "Bank name", bank_ac_no: "Account number", sd_bank_account_name: "Account holder name", ifsc_code: "IFSC", sd_staff_salary: "Staff salary per month", advance: "Advance", from_pay_later: "From pay later", method: "Salary slip method",
	canteen_amount: "Canteen", other_deductions: "Other deduction", pf: "PF", esi: "ESI" }
const PLACEHOLDERS = { bank_ac_no: "9 to 18 digits", ifsc_code: "e.g. SBIN0001234" }
const MAX_LENGTH = { bank_ac_no: 18, ifsc_code: 11 }
const MONEY_FIELDS = new Set(["sd_staff_salary", "advance", "from_pay_later", "canteen_amount", "other_deductions", "pf", "esi"])
const EMPLOYEE_FIELDS = new Set(["bank_name", "bank_ac_no", "sd_bank_account_name", "ifsc_code", "sd_staff_salary", "sd_bank_account_status"])
const CLOSED = ["Submitted", "Cancelled"]
const selects = {}
const tab = ref("pay")
const draft = reactive({})
const fixDraft = reactive({})
const touched = reactive({})
const showAllErrors = ref(false)
const savingNext = ref(false)
const activeIssue = ref("")
const STAY_FIELDS = [{ key: "canteen", label: "Canteen", kind: "check", locked: true }, { key: "canteen_amount", label: "Canteen ₹" }]
const WAGE_GROUP = [
	{ key: "shift_count", label: "Shifts", step: 0.25 }, { key: "shift_rate", label: "Rate ₹" }, { key: "shift_amount", label: "Shift amount ₹" },
	{ key: "piece_amount", label: "Piece amount ₹" }, { key: "salary_amount", label: "Salary ₹" }, { key: "payable_days", label: "General shifts", step: 0.25 },
	{ key: "gross_salary", label: "PF gross ₹" }, { key: "welfare_fund", label: "Welfare fund ₹" },
]
const DEDUCTION_GROUP = [
	{ key: "salary_mode", label: "Salary mode", options: SALARY_MODES }, { key: "method", label: "Slip method", options: SLIP_METHODS },
	{ key: "advance_balance", label: "Advance balance", kind: "readonly", title: "Existing Advance Ledger balance" },
	{ key: "yrp_advance", label: "YRP Adv", kind: "readonly", info: true, title: "YRP Work Entry advance for this period (added to Advance Ledger on submit)" },
	{ key: "full_advance_balance", label: "Full balance", kind: "readonly", read: totalAdvanceBalance, title: "Combined balance (Advance balance + YRP Adv)" },
	{ key: "advance", label: "Advance ₹" }, { key: "leave", label: "Leave ₹" }, { key: "other_deductions", label: "Other deduction ₹" },
	{ key: "employee_via_cash", label: "Via cash", kind: "check" }, { key: "via_cash", label: "Via cash ₹" }, { key: "add_to_pay_later", label: "Add to pay later ₹" }, { key: "ot_addition", label: "OT addition ₹" },
	{ key: "other_additions", label: "Other additions ₹" }, { key: "advance_addition", label: "Advance addition ₹" }, { key: "from_pay_later", label: "From pay later ₹" },
	{ key: "deduction_remarks", label: "Remarks", kind: "text" },
]

const profile = computed(() => props.profiles.get(props.row?.employee) || {})
const isApprover = computed(() => Boolean(props.editContext.isApprover))
const groups = computed(() => {
	const draftStatus = props.status === "Draft"
	const list = [
		{ title: "Wages", fields: [...WAGE_GROUP, ...(draftStatus ? STAY_FIELDS : [])] },
		{ title: "PF & ESI", fields: [{ key: "pf", label: "PF ₹" }, { key: "esi", label: "ESI ₹" }] },
		{ title: "Deductions & additions", fields: [...(draftStatus ? [] : STAY_FIELDS), ...DEDUCTION_GROUP] },
	]
	return list.map((group) => ({ ...group, open: group.fields.some((field) => field.kind !== "readonly" && isOpen(field.key)) }))
})
const editableKeys = computed(() => groups.value.flatMap((group) => group.fields.filter((field) => field.kind !== "readonly").map((field) => field.key)).filter(isOpen))
const hasEditable = computed(() => editableKeys.value.length > 0)
const fixFields = computed(() => (activeIssue.value ? issueFields(activeIssue.value) : []))
const firstFixField = computed(() => fixFields.value.find((field) => isFieldOpen(field) && !["method", "sd_bank_account_status"].includes(field)))
const otherIssues = computed(() => (props.row?.issueList || []).filter((issue) => issue !== activeIssue.value))
const rowFixValues = computed(() => Object.fromEntries(fixFields.value.filter((field) => !EMPLOYEE_FIELDS.has(field) && isFieldOpen(field)).map((field) => [field, fixDraft[field]])))
const preview = computed(() => calculateRow({ ...(props.row || {}), ...draft, ...numbers(rowFixValues.value) }))
const previewIssueList = computed(() => rowIssues(preview.value, true))
/** Advance / From pay later checks read the Fix panel value when it shows that field, like `preview`. */
const payErrors = computed(() => {
	const row = props.row || {}
	const values = { ...draft, ...numbers(rowFixValues.value) }
	const before = calculateRow({ ...row, ...values, advance: 0 })
	return {
		advance: isOpen("advance") ? fieldError("advance", values.advance, { ...row, advance: 0, net_amount: before.net_amount }) : "",
		from_pay_later: isOpen("from_pay_later") ? fieldError("from_pay_later", values.from_pay_later, row) : "",
	}
})
const errors = computed(() => Object.fromEntries(fixFields.value
	.filter((field) => isFieldOpen(field) && (touched[field] || showAllErrors.value))
	.map((field) => [field, fieldError(field, fixDraft[field], props.row || {})])
	.filter(([, error]) => error)))
const fixLockedNote = computed(() => {
	const locked = fixFields.value.filter((field) => !EMPLOYEE_FIELDS.has(field) && !isFieldOpen(field))
	if (!locked.length || CLOSED.includes(props.status)) return ""
	return "This is changed in the Deductions step, after PF approval."
})
const canFix = computed(() => fixFields.value.some(isFieldOpen))
const canSave = computed(() => (hasEditable.value || canFix.value) && !Object.values(payErrors.value).some(Boolean))
const message = computed(() => {
	if (props.error) return `Not saved: ${props.error}`
	if (!hasEditable.value && !canFix.value) return `Read only · status is ${props.status}`
	const error = Object.entries(payErrors.value).find(([, text]) => text)
	return error ? `${error[0] === "advance" ? "Advance" : "From pay later"}: ${error[1]}` : ""
})

const migrantLabel = computed(() => {
	if (!props.row) return "—"
	return isMigrant(props.row) ? "Migrant" : "Non-migrant"
})
const headerTags = computed(() => {
	const row = props.row
	const tags = [row.employment_type, profile.value.branch || props.branch || "All units", row.department].filter(Boolean).map((label) => ({ label }))
	tags.push(Number(row.pay_later) ? { label: "Pay later", tone: "later" } : { label: row.salary_mode || "No mode", tone: row.salary_mode === "Bank" ? "bank" : "cash" })
	if (Number(row.hostel) || Number(profile.value.hostel)) tags.push({ label: "Hostel", tone: "accent" })
	if (Number(row.canteen) || Number(profile.value.canteen)) tags.push({ label: "Canteen", tone: "accent" })
	if (migrantLabel.value !== "—") tags.push({ label: migrantLabel.value })
	tags.push(toNumber(row.pf) > 0 ? { label: toNumber(row.esi) > 0 ? "PF · ESI" : "PF", tone: "ok" } : { label: "No PF" })
	return tags
})
const profileSections = computed(() => {
	const row = props.row
	const value = (input, fallback = "—") => (input === null || input === undefined || input === "" ? fallback : input)
	const pay = [
		["Payment mode", Number(row.pay_later) ? `${value(row.salary_mode)} · pay later` : value(row.salary_mode)],
		["Bank account", ...bankStatus(row)],
		["Advance balance", formatMoney(row.advance_balance), toNumber(row.advance_balance) ? "" : "dim"],
		["YRP Adv", toNumber(row.yrp_advance) > 0 ? formatMoney(row.yrp_advance) : "—", toNumber(row.yrp_advance) > 0 ? "info" : "dim"],
		["Full balance", formatMoney(totalAdvanceBalance(row)), totalAdvanceBalance(row) ? "" : "dim"],
		["Pay later balance", formatMoney(row.pay_later_balance), toNumber(row.pay_later_balance) ? "" : "dim"],
		["UAN", value(profile.value.sd_uan, "sd_uan" in profile.value ? "No" : "—"), profile.value.sd_uan ? "" : "dim"],
		["ESIC", value(profile.value.sd_esic, "sd_esic" in profile.value ? "No" : "—"), profile.value.sd_esic ? "" : "dim"],
		["ESIC/UAN date", formatDisplayDate(profile.value.sd_esic_uan_date), profile.value.sd_esic_uan_date ? "" : "dim"],
		["Minimum wages", profile.value.sd_minimum_wages ? `${formatMoney(profile.value.sd_minimum_wages)} / day` : "—", profile.value.sd_minimum_wages ? "" : "dim"],
		["Shift rate", formatMoney(row.shift_rate)],
		["Salary slip method", value(row.method, "Not set"), row.method ? "" : "bad"],
	]
	if (row.employment_type === "Staff") pay.push(["Staff salary", profile.value.sd_staff_salary ? `${formatMoney(profile.value.sd_staff_salary)} / month` : "—"])
	return [
		{ title: "Employment", items: [
			["Employee ID", row.employee], ["Name", value(row.employee_name)], ["Department", value(row.department)],
			["Designation", value(profile.value.designation)], ["Employment type", value(row.employment_type)], ["Unit", profile.value.branch || props.branch || "All units"],
			["Date of joining", formatDisplayDate(profile.value.date_of_joining)], ["Mobile", value(profile.value.cell_number)], ["Worker", migrantLabel.value],
		] },
		{ title: "Pay & statutory", items: pay },
		{ title: "Hostel & canteen", items: [
			["Hostel", Number(row.hostel) || Number(profile.value.hostel) ? "Yes" : "No", Number(row.hostel) ? "" : "dim"],
			["Canteen", Number(row.canteen) || Number(profile.value.canteen) ? "Member" : "No", Number(row.canteen) ? "" : "dim"],
			["Canteen amount", formatMoney(row.canteen_amount)],
		] },
	]
})
const attendance = computed(() => {
	const row = props.row
	const minWages = toNumber(profile.value.sd_minimum_wages)
	return [
		["General", toNumber(row.payable_days)], ["OT shifts", otShifts(row)],
		["Total shifts", toNumber(row.shift_count)], ["Rate", formatMoney(row.shift_rate)],
		["Minimum wages", minWages ? formatMoney(minWages) : "—"], ["Shift amount", formatMoney(row.shift_amount)],
		["Piece amount", formatMoney(row.piece_amount)], ["Salary", formatMoney(row.salary_amount)],
	]
})

function readonlyValue(field) {
	return field.read ? toNumber(field.read(props.row)) : toNumber(props.row?.[field.key])
}

function numbers(values) {
	return Object.fromEntries(Object.entries(values).map(([field, value]) => [field, TEXT_FIELDS.has(field) ? value : toNumber(value)]))
}

function bankStatus(row) {
	if (row.salary_mode !== "Bank") return [`Not needed · ${row.salary_mode || "no mode"}`, "dim"]
	return row.bank_account_status === "Approved" ? ["Approved", "ok"] : [row.bank_account_status || "Not approved", "bad"]
}

function isOpen(field) {
	if (field === "via_cash" && !Number(draft.employee_via_cash ?? props.row?.employee_via_cash)) return false
	// Same rule as the table: no canteen is cut unless Canteen is ticked, so the amount stays closed.
	if (field === "canteen_amount" && !Number(draft.canteen ?? props.row?.canteen)) return false
	if ((field === "pf" || field === "esi") && pfLockReason(props.profiles.get(props.row?.employee))) return false
	return canEdit(props.status, field, props.editContext)
}

function onCheckChange(field) {
	if (field === "employee_via_cash" && !Number(draft.employee_via_cash)) draft.via_cash = 0
}

/** Employee fields stay open until submit, approval needs an HR Manager; row fields follow the status. */
function isFieldOpen(field) {
	if (CLOSED.includes(props.status)) return false
	if (field === "sd_bank_account_status") return isApprover.value
	return EMPLOYEE_FIELDS.has(field) || isOpen(field)
}

function touch(field) {
	touched[field] = true
}

function openBelow(event, key) {
	const select = selects[key]
	const scroller = event.currentTarget.closest(".p-dialog-content")
	if (!select || select.overlayVisible || !scroller) return
	const room = scroller.getBoundingClientRect().bottom - event.currentTarget.getBoundingClientRect().bottom
	if (room >= OVERLAY_ROOM) return
	event.stopPropagation()
	scroller.scrollTop += OVERLAY_ROOM - room
	nextTick(() => select.show())
}

function setNumber(field, input) {
	draft[field] = Math.max(toPaise(input), 0)
	if (props.row?.employment_type === "Piece Rate") {
		if (["shift_count", "shift_rate", "shift_amount", "piece_amount"].includes(field)) {
			draft.shift_amount = 0
			draft.salary_amount = toPaise(toNumber(draft.piece_amount))
		}
		return
	}
	if (field === "shift_count" || field === "shift_rate") draft.shift_amount = toPaise(toNumber(draft.shift_count) * toNumber(draft.shift_rate))
	if (["shift_count", "shift_rate", "shift_amount", "piece_amount"].includes(field)) draft.salary_amount = toPaise(toNumber(draft.shift_amount) + toNumber(draft.piece_amount))
}

function changedValues() {
	const values = Object.fromEntries(editableKeys.value
		.filter((key) => (
			TEXT_FIELDS.has(key)
				? String(draft[key] ?? "") !== String(props.row[key] ?? "")
				: CHECK_FIELDS.has(key)
					? Number(Boolean(Number(draft[key]))) !== Number(Boolean(Number(props.row[key])))
					: toNumber(draft[key]) !== toNumber(props.row[key])
		))
		.map((key) => [key, CHECK_FIELDS.has(key) ? (Number(draft[key]) ? 1 : 0) : draft[key]]))
	if (values.employee_via_cash === 0 && toNumber(props.row.via_cash) !== 0 && canEdit(props.status, "via_cash", props.editContext)) {
		values.via_cash = 0
	}
	Object.entries(numbers(rowFixValues.value)).forEach(([field, value]) => {
		if (String(value ?? "") !== String(props.row[field] ?? "")) values[field] = value
	})
	return values
}

function savedEmployeeValue(field) {
	return field === "sd_bank_account_status" ? profile.value.sd_bank_account_status ?? props.row?.bank_account_status : profile.value[field]
}

function employeeValues() {
	const clean = (field) => (field === "ifsc_code" ? String(fixDraft[field] || "").trim().toUpperCase() : field === "sd_staff_salary" ? toNumber(fixDraft[field]) : String(fixDraft[field] ?? "").trim())
	return Object.fromEntries(fixFields.value
		.filter((field) => EMPLOYEE_FIELDS.has(field) && isFieldOpen(field))
		.map((field) => [field, clean(field)])
		.filter(([field, value]) => String(value) !== String(savedEmployeeValue(field) ?? "")))
}

/** Checks every fix field like the server would; shows all errors and focuses the first. */
function hasFixErrors() {
	showAllErrors.value = true
	if (!fixFields.value.some((field) => isFieldOpen(field) && fieldError(field, fixDraft[field], props.row))) return false
	tab.value = "profile"
	nextTick(() => document.querySelector(".payroll-fix-panel .payroll-input--bad input, .payroll-fix-panel input.payroll-input--bad")?.focus())
	return true
}

function save(next) {
	if (props.saving || hasFixErrors()) return
	if (!next && !canSave.value) return
	if (Object.values(payErrors.value).some(Boolean)) return
	savingNext.value = next
	emit("save", props.row.name, changedValues(), employeeValues(), next)
}

function saveOnEnter(event) {
	if (event.isComposing || event.defaultPrevented) return
	if (["TEXTAREA", "SELECT", "BUTTON"].includes(event.target?.tagName)) return
	if (event.target?.closest?.(".p-select, .p-select-overlay, [role='combobox'], [role='listbox'], [role='option']")) return
	event.preventDefault()
	save(props.hasNextIssue)
}

function focusFix() {
	if (typeof document === "undefined") return
	document.querySelector(".payroll-fix-panel input:not(:disabled):not([type=radio])")?.focus()
}

function setVisible(visible) {
	if (!props.saving) emit("update:visible", visible)
}

function resetFixDraft() {
	Object.keys(fixDraft).forEach((key) => delete fixDraft[key])
	Object.keys(touched).forEach((key) => delete touched[key])
	showAllErrors.value = false
	for (const field of EMPLOYEE_FIELDS) fixDraft[field] = savedEmployeeValue(field) ?? ""
	for (const field of ["advance", "from_pay_later", "method", "canteen_amount", "other_deductions", "pf", "esi"]) fixDraft[field] = props.row[field] ?? ""
	if (fixDraft.sd_bank_account_status !== "Approved") fixDraft.sd_bank_account_status = "Pending Approval"
}

watch(() => [props.visible, props.row?.name, props.issue], ([visible]) => {
	if (!visible || !props.row) return
	Object.keys(draft).forEach((key) => delete draft[key])
	groups.value.forEach((group) => group.fields.forEach((field) => {
		if (field.kind === "readonly") return
		draft[field.key] = CHECK_FIELDS.has(field.key)
			? (Number(props.row[field.key]) ? 1 : 0)
			: props.row[field.key] ?? (TEXT_FIELDS.has(field.key) ? "" : 0)
	}))
	activeIssue.value = props.issue || ""
	resetFixDraft()
	tab.value = props.issue ? "profile" : hasEditable.value ? "pay" : "profile"
	if (props.issue) nextTick(focusFix)
}, { immediate: true })
watch(activeIssue, () => { showAllErrors.value = false })
</script>

<style scoped>
.payroll-employee-dialog__message { margin-right: auto; }
.payroll-employee-dialog__message--error { color: var(--erp-danger); font-weight: 600; }
</style>

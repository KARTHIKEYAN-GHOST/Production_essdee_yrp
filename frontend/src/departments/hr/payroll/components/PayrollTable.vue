<template>
	<section class="payroll-card">
		<div class="payroll-toolbar">
			<IconField>
				<InputIcon class="pi pi-search" />
				<InputText ref="searchField" :model-value="search" class="payroll-search" size="small" placeholder="Search name, ID, dept  ( / )" aria-label="Search employees" @update:model-value="emit('update:search', $event || '')" />
			</IconField>
			<Select :model-value="department" :options="departments" option-label="label" option-value="value" class="payroll-department" size="small" placeholder="All departments" show-clear aria-label="Filter by department" @update:model-value="emit('update:department', $event || '')" />
			<Select :model-value="employmentType" :options="employmentTypes" option-label="label" option-value="value" class="payroll-employment-type" size="small" placeholder="All types" show-clear aria-label="Filter by employment type" @update:model-value="emit('update:employmentType', $event || '')" />
			<div class="payroll-chips" role="group" aria-label="Filter rows">
				<button v-for="chip in chips" :key="chip.key" type="button" class="payroll-chip" :class="{ 'payroll-chip--on': view === chip.key, 'payroll-chip--danger': chip.tone === 'danger' }" :aria-pressed="view === chip.key" @click="emit('update:view', chip.key)">
					{{ chip.label }}<b>{{ chip.count }}</b>
				</button>
			</div>
			<span class="payroll-spacer" />
			<Button v-if="deleteCount" :label="`Delete ${deleteCount}`" icon="pi pi-trash" severity="danger" outlined size="small" title="Remove the ticked employees from this payroll" @click="emit('delete')" />
		</div>
		<div v-if="view === 'issues' && issueTypes.length" class="payroll-issue-groups" role="group" aria-label="Issue type">
			<span class="payroll-muted">Issue type:</span>
			<button type="button" class="payroll-chip" :class="{ 'payroll-chip--on': !issueType }" @click="emit('update:issueType', '')">All issues<b>{{ issuePool.length }}</b></button>
			<button v-for="[type, count] in issueTypes" :key="type" type="button" class="payroll-chip payroll-chip--danger" :class="{ 'payroll-chip--on': issueType === type }" :title="issueInfo(type).why" @click="emit('update:issueType', type)">{{ type }}<b>{{ count }}</b></button>
		</div>
		<div ref="tableWrap" class="payroll-table-wrap" data-arrow-nav>
			<table class="payroll-table" :class="{ 'payroll-table--focused': layout.focused, 'payroll-table--fix': Boolean(layout.issueText) }">
				<thead>
					<tr>
						<th class="payroll-select-cell"><input type="checkbox" :checked="allSelected" :disabled="!rows.length" title="Select all shown (Ctrl+A)" aria-label="Select all shown" @change="emit('toggle-all', $event.target.checked)"></th>
						<th>Employee</th>
						<th class="payroll-col-dept">Unit · Dept</th>
						<th v-if="layout.mode" class="payroll-col-mode">Mode</th>
						<th v-for="item in layout.columns" :key="item.key" class="payroll-right" :class="{ 'payroll-th--sortable': item.sortable, 'payroll-th--sorted': isSorted(item) }" :aria-sort="ariaSort(item)" :title="item.sortable ? undefined : item.title">
							<button v-if="item.sortable" type="button" class="payroll-sort-btn" :data-sort-key="item.key" :title="sortTitle(item)" @click="toggleSort(item.key)">
								<template v-if="item.short"><span class="payroll-label-full">{{ item.label }}</span><span class="payroll-label-short">{{ item.short }}</span></template>
								<template v-else>{{ item.label }}</template>
								<i class="pi payroll-sort-icon" :class="sortIcon(item)" aria-hidden="true" />
							</button>
							<template v-else-if="item.short"><span class="payroll-label-full">{{ item.label }}</span><span class="payroll-label-short">{{ item.short }}</span></template>
							<template v-else>{{ item.label }}</template>
						</th>
						<th v-if="layout.issueColumn || layout.issueText">{{ layout.issueText ? "Issue" : "Issues" }}</th>
						<th class="payroll-col-edit">{{ layout.issueText ? "Fix" : "Edit" }}</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="row in rows" :key="row.name" :class="{ 'payroll-row--selected': selected.has(row.name), 'payroll-row--issue': row.issueList.length }">
						<td class="payroll-select-cell"><input type="checkbox" :checked="selected.has(row.name)" :aria-label="`Select ${row.employee_name}`" @change="emit('toggle', row.name, $event.target.checked)"></td>
						<td><div class="payroll-employee"><button type="button" title="Open employee" @click="emit('open', row.name)">{{ row.employee_name || row.employee }}</button><span>{{ row.employee }} · {{ row.employment_type || "—" }}</span></div></td>
						<td class="payroll-col-dept"><span class="payroll-muted payroll-dept" :title="row.department">{{ profiles.get(row.employee)?.branch || branch || "All units" }} · {{ row.department || "—" }}</span><span v-if="isMigrant(row)" class="payroll-tag payroll-tag--inline">Migrant</span></td>
						<td v-if="layout.mode" class="payroll-col-mode"><span class="payroll-tag" :class="modeTone(row)">{{ modeLabel(row) }}</span></td>
						<td v-for="item in layout.columns" :key="item.key" class="payroll-right payroll-num" :class="{ 'payroll-muted': item.muted && !(item.info && toNumber(columnValue(row, item, profiles)) > 0), 'payroll-info-cell': item.info && toNumber(columnValue(row, item, profiles)) > 0, 'payroll-net': item.kind === 'net', 'payroll-net--negative': item.kind === 'net' && row.net_amount < 0 }" :title="item.info ? item.title : undefined">
							<template v-if="item.kind === 'check' && (item.locked || !isEditable(item))"><span v-if="Number(row[item.key])" :title="item.title">✓</span><span v-else class="payroll-muted" :title="item.title">—</span></template>
							<input v-else-if="item.kind === 'check'" type="checkbox" :checked="Boolean(Number(row[item.key]))" :title="item.title" :aria-label="`${item.label} for ${row.employee_name}`" @change="emit('edit', row.name, { [item.key]: $event.target.checked ? 1 : 0 })">
							<input
								v-else-if="item.kind === 'edit'"
								class="payroll-cell-input"
								:class="{ 'payroll-cell-input--changed': row.localFields.includes(item.key) }"
								type="number"
								min="0"
								:step="item.step || 'any'"
								:value="cellValue(row, item)"
								:data-key="item.key"
								:disabled="!isEditable(item) || Boolean(lockReason(row, item))"
								:title="lockReason(row, item)"
								:aria-label="`${item.label} for ${row.employee_name}`"
								@pointerdown="onCellPointerdown($event.target)"
								@input="onInput(row, item, $event.target)"
								@change="commitCell(row, item, $event.target)"
								@blur="commitCell(row, item, $event.target)"
								@keydown="onCellKeydown($event, row, item)"
							>
							<template v-else-if="item.kind === 'yes-no'"><span v-if="columnValue(row, item, profiles)">✓</span><span v-else class="payroll-muted">—</span></template>
							<span v-else-if="item.blankZero && !toNumber(columnValue(row, item, profiles))" class="payroll-muted">—</span>
							<template v-else-if="item.kind === 'number'">{{ toNumber(columnValue(row, item, profiles)) }}</template>
							<template v-else>{{ formatMoney(columnValue(row, item, profiles)) }}</template>
						</td>
						<td v-if="layout.issueColumn || layout.issueText">
							<div v-if="row.issueList.length" class="payroll-issue-pills">
								<button v-for="issue in shownIssues(row)" :key="issue" type="button" class="payroll-issue-pill" :title="`${issue}. ${issueInfo(issue).why} Click to fix.`" @click="emit('fix', row.name, issue)"><i class="pi pi-exclamation-circle" aria-hidden="true" /><span class="payroll-issue-pill__text">{{ issue }}</span></button>
							</div>
							<span v-else class="payroll-muted">—</span>
						</td>
						<td class="payroll-col-edit">
							<div v-if="layout.issueText" class="payroll-fix-actions">
								<Button :label="issueFields(shownIssues(row)[0]).length ? 'Fix' : 'View'" size="small" severity="secondary" outlined class="payroll-fix-button" @click="emit('fix', row.name, shownIssues(row)[0])" />
								<Button v-if="canDeleteIssue" icon="pi pi-trash" size="small" severity="danger" outlined class="payroll-delete-row-button" title="Delete from payroll" :aria-label="`Delete ${row.employee_name || row.employee}`" @click="emit('delete-row', row.name)" />
							</div>
							<button v-else type="button" class="payroll-edit-button" title="Edit" :aria-label="`Edit ${row.employee_name}`" @click="emit('open', row.name)"><i class="pi pi-pencil" aria-hidden="true" /></button>
						</td>
					</tr>
					<tr v-if="!rows.length">
						<td :colspan="layout.columns.length + 6" class="payroll-empty">
							<div v-if="view === 'issues'" class="payroll-issues-done"><i class="pi pi-check-circle" aria-hidden="true" /><b>No issues left</b><span>Every employee in this view is ready.</span></div>
							<template v-else>No employees match this view.</template>
						</td>
					</tr>
				</tbody>
			</table>
		</div>
	</section>
</template>

<script setup>
import Button from "primevue/button"
import IconField from "primevue/iconfield"
import InputIcon from "primevue/inputicon"
import InputText from "primevue/inputtext"
import Select from "primevue/select"
import { computed, ref, watch } from "vue"

import { isCaretAtEdge } from "../../../../components/common/childGrid/entryTable.js"
import { canEdit, chipsFor, columnsFor, columnValue, departmentOptions, fieldError, formatMoney, hasViaCash, isMigrant, issueFields, issueGroups, issueInfo, nextSortState, pfLockReason, toNumber, toPaise } from "../payrollRules.js"

const props = defineProps({
	step: { type: String, required: true },
	rows: { type: Array, required: true },
	poolRows: { type: Array, required: true },
	allRows: { type: Array, required: true },
	status: { type: String, default: "" },
	branch: { type: String, default: "" },
	editContext: { type: Object, default: () => ({}) },
	editable: { type: Boolean, default: false },
	profiles: { type: Map, default: () => new Map() },
	editedNames: { type: Set, default: () => new Set() },
	selected: { type: Set, default: () => new Set() },
	search: { type: String, default: "" },
	department: { type: String, default: "" },
	employmentType: { type: String, default: "" },
	/** Ticked rows that can be removed now; 0 hides the Delete button. */
	deleteCount: { type: Number, default: 0 },
	/** Whether issue rows in the Issues view can be deleted directly. */
	canDeleteIssue: { type: Boolean, default: false },
	view: { type: String, default: "all" },
	issueType: { type: String, default: "" },
	sortField: { type: String, default: "" },
	sortOrder: { type: Number, default: 0 },
})
const emit = defineEmits(["update:search", "update:department", "update:employmentType", "update:view", "update:issueType", "update:sortField", "update:sortOrder", "edit", "open", "fix", "invalid", "toggle", "toggle-all", "delete", "delete-row"])
const searchField = ref(null)
const tableWrap = ref(null)
// In-flight typed strings keyed by `rowName:field`, so background saves/re-renders never overwrite an active cell.
const drafts = ref(new Map())
const ARROW_KEYS = new Set(["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"])
const keyboardFocused = new WeakSet()
watch(() => [props.step, props.status], () => { if (drafts.value.size) drafts.value = new Map() })

const layout = computed(() => columnsFor(props.step, props.view, { rows: props.allRows }))
const context = computed(() => ({ profiles: props.profiles, editedNames: props.editedNames }))
const chips = computed(() => chipsFor(props.step, props.poolRows, context.value))
const departments = computed(() => departmentOptions(props.allRows))
const employmentTypes = computed(() => departmentOptions(props.allRows, "employment_type"))
const allSelected = computed(() => props.rows.length > 0 && props.rows.every((row) => props.selected.has(row.name)))
const issuePool = computed(() => props.poolRows.filter((row) => row.issueList.length))
const issueTypes = computed(() => issueGroups(issuePool.value))

function isEditable(item) {
	return props.editable && canEdit(props.status, item.key, props.editContext)
}

function isSorted(item) {
	return Boolean(item.sortable && props.sortField === item.key && (props.sortOrder === 1 || props.sortOrder === -1))
}

function ariaSort(item) {
	if (!item.sortable) return undefined
	if (!isSorted(item)) return "none"
	return props.sortOrder === 1 ? "ascending" : "descending"
}

function sortIcon(item) {
	if (!isSorted(item)) return "pi-sort-alt"
	return props.sortOrder === 1 ? "pi-sort-amount-up-alt payroll-sort-icon--active" : "pi-sort-amount-down payroll-sort-icon--active"
}

function sortTitle(item) {
	const action = !isSorted(item)
		? "Click to sort ascending"
		: props.sortOrder === 1
			? "Sorted ascending · click to sort descending"
			: "Sorted descending · click to reset"
	return item.title ? `${item.title} · ${action}` : action
}

function toggleSort(key) {
	const next = nextSortState(props.sortField, props.sortOrder, key)
	emit("update:sortField", next.field)
	emit("update:sortOrder", next.order)
}

function lockReason(row, item) {
	if (item.key === "canteen_amount" && !Number(row.canteen)) return "Canteen is not ticked on the Employee, so no canteen is cut"
	if (item.key === "via_cash" && !hasViaCash(row)) return "Via Cash is not ticked on the Employee"
	if (item.key === "pf" || item.key === "esi") return pfLockReason(props.profiles?.get?.(row.employee))
	return ""
}

/** In an issue-type view the matching issue comes first. */
function shownIssues(row) {
	if (!props.issueType) return row.issueList
	return [...row.issueList].sort((left, right) => Number(issueInfo(right).type === props.issueType) - Number(issueInfo(left).type === props.issueType))
}

function cellKey(row, item) {
	return `${row.name}:${item.key}`
}

function cellValue(row, item) {
	const key = cellKey(row, item)
	return drafts.value.has(key) ? drafts.value.get(key) : row[item.key]
}

function onCellPointerdown(input) {
	if (input) keyboardFocused.delete(input)
}

function focusCell(target) {
	target.focus()
	target.select()
	keyboardFocused.add(target)
}

function onInput(row, item, input) {
	if (input) keyboardFocused.delete(input)
	const next = new Map(drafts.value)
	next.set(cellKey(row, item), input.value)
	drafts.value = next
	markInvalid(row, item, input)
}

function markInvalid(row, item, input) {
	const error = fieldError(item.key, input.value, row)
	input.classList.toggle("payroll-cell-input--bad", Boolean(error))
	input.title = error
}

function commitCell(row, item, input) {
	const key = cellKey(row, item)
	const hadDraft = drafts.value.has(key)
	const raw = hadDraft ? drafts.value.get(key) : input.value
	if (hadDraft) {
		const next = new Map(drafts.value)
		next.delete(key)
		drafts.value = next
	}
	const error = fieldError(item.key, raw, row)
	input.classList.remove("payroll-cell-input--bad")
	input.title = lockReason(row, item)
	if (error) {
		input.value = row[item.key]
		emit("invalid", `${row.employee_name || row.employee}: ${item.label} ${error.charAt(0).toLowerCase()}${error.slice(1)}`)
		return
	}
	const value = Math.max(item.step ? toNumber(raw) : toPaise(raw), 0)
	const current = item.step ? toNumber(row[item.key]) : toPaise(row[item.key])
	// A negative becomes 0; when the row was already 0 nothing re-renders, so put 0 in the cell here.
	input.value = value
	if (!hadDraft && value === current && toNumber(raw) >= 0) return
	if (value !== current || toNumber(raw) < 0) emit("edit", row.name, { [item.key]: value })
}

function columnInputs(event, item) {
	const root = tableWrap.value?.querySelectorAll ? tableWrap.value : event.target?.closest?.("table")
	return [...(root?.querySelectorAll?.(`input[data-key="${item.key}"]:not(:disabled)`) || [])]
}

/** Handles Enter, Shift+Enter, and arrow-key navigation across editable cells. */
function onCellKeydown(event, row, item) {
	if (!ARROW_KEYS.has(event.key) && event.target) keyboardFocused.delete(event.target)
	if (event.isComposing) return
	if (event.key === "Enter") {
		if (event.ctrlKey || event.metaKey || event.altKey) return
		event.preventDefault()
		moveDown(event, row, item, event.shiftKey ? -1 : 1)
		return
	}
	if (event.key === "ArrowDown" || event.key === "ArrowUp") {
		event.preventDefault()
		if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
		moveVertical(event, row, item, event.key === "ArrowDown" ? 1 : -1)
		return
	}
	if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
		if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
		const canLeave = keyboardFocused.has(event.target) || isCaretAtEdge(event.target, event.key)
		if (!canLeave) return
		moveHorizontal(event, row, item, event.key === "ArrowRight" ? 1 : -1)
	}
}

/** Enter saves the cell and moves to the same column on the next row; Shift+Enter goes up. */
function moveDown(event, row, item, direction) {
	commitCell(row, item, event.target)
	const inputs = columnInputs(event, item)
	const index = inputs.indexOf(event.target)
	const target = index >= 0 ? inputs[index + direction] : null
	if (!target) {
		event.target.blur()
		return
	}
	focusCell(target)
}

/** ArrowDown/ArrowUp commits the cell and moves to the same column on the adjacent enabled row. */
function moveVertical(event, row, item, direction) {
	commitCell(row, item, event.target)
	const inputs = columnInputs(event, item)
	const index = inputs.indexOf(event.target)
	const target = index >= 0 ? inputs[index + direction] : null
	if (!target) return
	focusCell(target)
}

/** ArrowRight/ArrowLeft commits the cell and moves to the adjacent enabled editable cell on the same row. */
function moveHorizontal(event, row, item, direction) {
	commitCell(row, item, event.target)
	const inputs = [...(event.target?.closest?.("tr")?.querySelectorAll?.('input.payroll-cell-input:not(:disabled)') || [])]
	const index = inputs.indexOf(event.target)
	const target = index >= 0 ? inputs[index + direction] : null
	if (!target) return
	event.preventDefault()
	focusCell(target)
}

function modeLabel(row) {
	if (Number(row.pay_later)) return "Pay later"
	return row.salary_mode || "—"
}

function modeTone(row) {
	if (Number(row.pay_later)) return "payroll-tag--later"
	return row.salary_mode === "Bank" ? "payroll-tag--bank" : row.salary_mode ? "payroll-tag--cash" : ""
}

defineExpose({ focusSearch: () => searchField.value?.$el?.focus?.() })
</script>

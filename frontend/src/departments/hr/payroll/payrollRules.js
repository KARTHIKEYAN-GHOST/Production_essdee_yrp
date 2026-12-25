export const WAGE_FIELDS = ["shift_count", "shift_rate", "shift_amount", "piece_amount", "salary_amount", "payable_days", "gross_salary", "pf", "esi", "welfare_fund"]
export const DRAFT_DEDUCTION_FIELDS = ["canteen", "canteen_amount"]
export const DEDUCTION_FIELDS = ["salary_mode", "method", "canteen", "canteen_amount", "advance", "leave", "other_deductions", "employee_via_cash", "via_cash", "add_to_pay_later", "deduction_remarks", "ot_addition", "other_additions", "advance_addition", "from_pay_later"]
export const TEXT_FIELDS = new Set(["salary_mode", "method", "deduction_remarks"])
export const CHECK_FIELDS = new Set(["canteen", "employee_via_cash"])
export const SALARY_MODES = ["", "Cash", "Bank", "Cheque"]
export const SLIP_METHODS = ["", "Wages", "Salary", "Sales Expense", "Salary Statutory Benefits", "Wages Statutory Benefits", "Sales Incentives", "Training Stipend", "Intern Stipend", "Others"]
export const STATUSES = ["Draft", "PF Pending", "PF Approved", "Review", "Submitted", "Cancelled"]

export const STEPS = [
	{ key: "wages", label: "Wages & Canteen" },
	{ key: "pf", label: "PF Approval" },
	{ key: "deductions", label: "Deductions" },
	{ key: "review", label: "Review & Submit" },
]
const STEP_BY_STATUS = { "Draft": "wages", "PF Pending": "pf", "PF Approved": "deductions", "Review": "review", "Submitted": "done", "Cancelled": "done" }
const STATUS_TONES = { "Draft": "accent", "PF Pending": "warn", "PF Approved": "ok", "Review": "accent", "Submitted": "ok", "Cancelled": "muted" }

/** Mirrors the server's EDITABLE_FIELDS, including the PF Pending approver rule. */
export function editableFields(status, { isApprover = false } = {}) {
	if (status === "Draft") return [...WAGE_FIELDS, ...DRAFT_DEDUCTION_FIELDS]
	if (status === "PF Pending") return isApprover ? [...WAGE_FIELDS] : []
	if (status === "PF Approved") return [...DEDUCTION_FIELDS]
	return []
}

export function canEdit(status, field, context = {}) {
	return editableFields(status, context).includes(field)
}

export function stepForStatus(status) {
	return STEP_BY_STATUS[status] || "wages"
}

/** Steps up to the status step, plus PF in Draft to request approval; a submitted process opens every step read-only. */
export function reachableSteps(status) {
	const current = stepForStatus(status)
	if (current === "done") return STEPS.map((step) => step.key)
	const index = Math.max(STEPS.findIndex((step) => step.key === current), status === "Draft" ? 1 : 0)
	return STEPS.slice(0, index + 1).map((step) => step.key)
}

export function statusTone(status) {
	return STATUS_TONES[status] || "muted"
}

export function toNumber(value) {
	const number = Number(value)
	return Number.isFinite(number) ? number : 0
}

/** Amount kept to paise, like the server's flt(value, 2). */
export function toPaise(value) {
	return Math.round(toNumber(value) * 100) / 100
}

/** Combined advance balance (existing Advance Ledger balance + YRP Work Entry advance for this period). */
export function totalAdvanceBalance(row) {
	return toPaise(toNumber(row?.advance_balance) + toNumber(row?.yrp_advance))
}

/** Same as the server calculate_row: totals and net for one row. */
export function calculateRow(row) {
	const canteen = Number(row.canteen) ? toNumber(row.canteen_amount) : 0
	const totalDeductions = toNumber(row.advance) + canteen + toNumber(row.pf) + toNumber(row.esi)
		+ toNumber(row.welfare_fund) + toNumber(row.leave) + toNumber(row.other_deductions) + toNumber(row.via_cash) + toNumber(row.add_to_pay_later)
	const totalAdditions = toNumber(row.other_additions) + toNumber(row.advance_addition) + toNumber(row.ot_addition) + toNumber(row.from_pay_later)
	return { ...row, total_deductions: toPaise(totalDeductions), total_additions: toPaise(totalAdditions), net_amount: toPaise(toNumber(row.salary_amount) + totalAdditions - totalDeductions) }
}

function hasChanged(before, after) {
	if (typeof before === "number" || typeof after === "number") return toNumber(before) !== toNumber(after)
	return String(before ?? "") !== String(after ?? "")
}

/** Server row with local edits applied, wages mirrored like update_edited_wages, then totals. */
export function mergeRow(serverRow, edits = {}) {
	const row = { ...serverRow, ...edits }
	const changed = new Set(["shift_count", "shift_rate", "shift_amount", "piece_amount"].filter((field) => field in edits && hasChanged(serverRow[field], edits[field])))
	if (row.employment_type === "Piece Rate") {
		if (changed.size) {
			row.shift_amount = 0
			row.salary_amount = toPaise(toNumber(row.piece_amount))
		}
	} else {
		if ((changed.has("shift_count") || changed.has("shift_rate")) && !changed.has("shift_amount")) row.shift_amount = toPaise(toNumber(row.shift_count) * toNumber(row.shift_rate))
		if (changed.size) row.salary_amount = toPaise(toNumber(row.shift_amount) + toNumber(row.piece_amount))
	}
	return calculateRow(row)
}

const RECOMPUTED_ISSUE_PREFIXES = ["Bank account not approved", "Advance deduction", "Net pay below", "Net amount is 0 or less", "From Pay Later more than"]

/** Issues the client can recompute from the row alone; wording matches the server. */
export function previewIssues(row) {
	const issues = []
	const advance = toNumber(row.advance)
	const maxAdvance = totalAdvanceBalance(row)
	if (row.salary_mode === "Bank" && row.bank_account_status !== "Approved") issues.push("Bank account not approved")
	if (advance > maxAdvance) issues.push(`Advance deduction more than balance ${formatAmount(maxAdvance)}`)
	if (toNumber(row.from_pay_later) > toNumber(row.pay_later_balance)) issues.push(`From Pay Later more than balance ${formatAmount(row.pay_later_balance)}`)
	if (!row.method) issues.push("Default Salary Slip Method not set on the Employee")
	if (toNumber(row.net_amount) <= 0) issues.push("Net amount is 0 or less")
	return issues
}

export function splitIssues(text) {
	return String(text || "").split("\n").map((line) => line.trim()).filter(Boolean)
}

/** Server issues while a row is saved; with local edits, the preview plus server issues the client cannot recompute. */
export function rowIssues(mergedRow, hasEdits) {
	const server = splitIssues(mergedRow.issues)
	if (!hasEdits) return server
	const kept = server.filter((line) => !line.startsWith("Default Salary Slip Method") && !RECOMPUTED_ISSUE_PREFIXES.some((prefix) => line.startsWith(prefix)))
	return [...previewIssues(mergedRow), ...kept]
}

export function sumBy(rows, read) {
	return toPaise(rows.reduce((total, row) => total + toNumber(read(row)), 0))
}

export function getTotals(rows) {
	const canteenOf = (row) => (Number(row.canteen) ? row.canteen_amount : 0)
	return {
		employees: rows.length,
		salary: sumBy(rows, (row) => row.salary_amount),
		pf: sumBy(rows, (row) => row.pf),
		esi: sumBy(rows, (row) => row.esi),
		welfare: sumBy(rows, (row) => row.welfare_fund),
		leave: sumBy(rows, (row) => row.leave),
		canteen: sumBy(rows, canteenOf),
		advance: sumBy(rows, (row) => row.advance),
		viaCash: sumBy(rows, (row) => row.via_cash),
		other: sumBy(rows, (row) => row.other_deductions),
		payLaterAdd: sumBy(rows, (row) => row.add_to_pay_later),
		additions: sumBy(rows, (row) => row.total_additions),
		deductions: sumBy(rows, (row) => row.total_deductions),
		net: sumBy(rows, (row) => row.net_amount),
		issues: rows.filter((row) => row.issueList?.length).length,
		withPf: rows.filter((row) => toNumber(row.pf) > 0).length,
	}
}

/** Review figures from one row set: rows that have or will get a slip; issue rows without a slip are skipped. */
export function reviewTotals(rows) {
	const included = rows.filter((row) => row.salary_slip || !row.issueList?.length)
	const paidNow = included.filter((row) => !Number(row.pay_later))
	return {
		...getTotals(included),
		skipped: rows.length - included.length,
		bank: sumBy(paidNow.filter((row) => row.salary_mode === "Bank"), (row) => row.net_amount),
		cash: sumBy(paidNow.filter((row) => row.salary_mode !== "Bank"), (row) => row.net_amount),
		payLater: sumBy(included.filter((row) => Number(row.pay_later)), (row) => row.net_amount),
	}
}

/** Is Migrant as stored on the row when it was fetched. */
export function isMigrant(row) {
	return Boolean(Number(row.is_migrant))
}

export function hasViaCash(row) {
	return Boolean(Number(row.employee_via_cash))
}

const isHostel = (row) => Boolean(Number(row.hostel))
const isCanteen = (row) => Boolean(Number(row.canteen))

const CHIP_TESTS = {
	all: () => true,
	shift: (row) => toNumber(row.shift_count) > 0 && toNumber(row.shift_rate) > 0,
	piece: (row) => toNumber(row.piece_amount) > 0,
	issues: (row) => row.issueList.length > 0,
	canteen: isCanteen,
	hostel: isHostel,
	migrant: (row) => isCanteen(row) && isMigrant(row),
	nonmigrant: (row) => isCanteen(row) && !isMigrant(row),
	edited: (row, context) => Boolean(context.editedNames?.has(row.name)),
	pf: (row) => toNumber(row.pf) > 0,
	nopf: (row) => toNumber(row.pf) === 0,
	viaCash: hasViaCash,
	otherAmount: () => true,
	advanceBalance: (row) => totalAdvanceBalance(row) > 0,
	bank: (row) => row.salary_mode === "Bank",
	cash: (row) => row.salary_mode !== "Bank",
}
const CHIP_LABELS = {
	all: "All", issues: "Issues", shift: "Shift", piece: "Piece", canteen: "Canteen", hostel: "Hostel", migrant: "Migrant + Canteen", nonmigrant: "Non-migrant + Canteen", edited: "Edited here",
	pf: "With PF", nopf: "No PF", viaCash: "Via cash", otherAmount: "Other deduction", advanceBalance: "Has advance balance", bank: "Bank", cash: "Cash",
}
const STEP_CHIPS = {
	wages: ["all", "issues", "shift", "piece", "canteen", "hostel", "migrant", "nonmigrant", "pf", "nopf", "edited"],
	pf: ["all", "issues", "pf", "nopf", "edited"],
	deductions: ["all", "issues", "advanceBalance", "viaCash", "otherAmount", "bank", "cash", "hostel", "canteen", "migrant", "nonmigrant", "edited"],
}
const MIGRANT_CHIPS = new Set(["migrant", "nonmigrant"])

export function matchesChip(key, row, context = {}) {
	return (CHIP_TESTS[key] || CHIP_TESTS.all)(row, context)
}

/** Chips for a step with counts; the migrant + canteen chips hide when no row has Canteen ticked. */
export function chipsFor(step, rows, context = {}) {
	const anyCanteen = rows.some(isCanteen)
	return (STEP_CHIPS[step] || STEP_CHIPS.wages)
		.filter((key) => !MIGRANT_CHIPS.has(key) || anyCanteen)
		.map((key) => ({ key, label: CHIP_LABELS[key], tone: key === "issues" ? "danger" : "", count: rows.filter((row) => matchesChip(key, row, context)).length }))
}

export function departmentOptions(rows, field = "department") {
	const counts = new Map()
	rows.forEach((row) => { if (row[field]) counts.set(row[field], (counts.get(row[field]) || 0) + 1) })
	return [...counts].sort(([left], [right]) => left.localeCompare(right)).map(([value, count]) => ({ value, count, label: value }))
}

export function filterRows(rows, { search = "", department = "", view = "all", context = {} } = {}) {
	const query = search.trim().toLowerCase()
	return rows.filter((row) => {
		if (department && row.department !== department) return false
		if (query && ![row.employee_name, row.employee, row.department].some((value) => String(value || "").toLowerCase().includes(query))) return false
		return matchesChip(view, row, context)
	})
}

/** Cycles column sort state: none -> ascending (1) -> descending (-1) -> none (0). */
export function nextSortState(currentField, currentOrder, clickedField) {
	if (!clickedField) return { field: "", order: 0 }
	if (currentField !== clickedField || !currentOrder) return { field: clickedField, order: 1 }
	if (currentOrder === 1) return { field: clickedField, order: -1 }
	return { field: "", order: 0 }
}

/** Stable numeric sort by column value (or raw field), preserving original order on ties. */
export function sortRows(rows, { field = "", order = 0 } = {}, { column = null, profiles = null } = {}) {
	if (!field || !order || !Array.isArray(rows) || rows.length < 2) return rows
	const read = (row) => (column ? toNumber(columnValue(row, column, profiles)) : toNumber(row[field]))
	return [...rows].sort((a, b) => (order === 1 ? read(a) - read(b) : read(b) - read(a)))
}

/** Each applier returns the values to set, or null to skip the row. */
export const BULK_APPLIERS = {
	canteen: (row, amount) => (Number(row.canteen) ? { canteen_amount: amount } : null),
	advance: (row, amount) => (amount > totalAdvanceBalance(row) || amount > toNumber(row.net_amount) + toNumber(row.advance) ? null : { advance: amount }),
	advanceFull: (row) => {
		const amount = toPaise(Math.min(totalAdvanceBalance(row), toNumber(row.net_amount) + toNumber(row.advance)))
		return amount > 0 ? { advance: amount } : null
	},
	viaCash: (row, amount) => (!hasViaCash(row) || amount > toNumber(row.net_amount) + toNumber(row.via_cash) ? null : { via_cash: amount }),
	other: (_row, amount) => ({ other_deductions: amount }),
	advanceToBalance: (row) => ({ advance: toPaise(Math.max(Math.min(totalAdvanceBalance(row), toNumber(row.net_amount) + toNumber(row.advance)), 0)) }),
}
export const BULK_LABELS = { canteen: "Canteen", advance: "Advance", advanceFull: "Advance (full balance)", viaCash: "Via cash", other: "Other deduction", advanceToBalance: "Advance set to balance", approveBank: "Bank accounts approved" }

/** Splits rows into changes and skipped rows; fields the status does not allow skip the row too. */
export function applyBulk(rows, action, amount, { status, isApprover = false } = {}) {
	const changes = new Map()
	const skipped = []
	rows.forEach((row) => {
		const values = BULK_APPLIERS[action](row, toNumber(amount))
		const allowed = values && Object.keys(values).every((field) => canEdit(status, field, { isApprover }))
		if (allowed) changes.set(row.name, values)
		else skipped.push(row)
	})
	return { changes, skipped }
}

/** Deductions bulk actions follow the active filter, like Canteen in Wages. */
const DEDUCTION_VIEW_ACTIONS = { advanceBalance: ["advance", "advanceFull"], viaCash: ["viaCash"], otherAmount: ["other"] }

/** Issue rows can be removed in Draft, in PF Pending by an HR Manager, and in PF Approved. */
export function canDeleteIssueRows(status, { isApprover = false } = {}) {
	return status === "Draft" || status === "PF Approved" || (status === "PF Pending" && Boolean(isApprover))
}

/** Issue-type views offer the matching bulk fix, or say why it is not available here. */
function issueBulkActions(step, issueType, status, isApprover) {
	if (issueType === "Bank account not approved") {
		if (["Submitted", "Cancelled"].includes(status)) return { actions: [], hint: "" }
		return isApprover ? { actions: ["approveBank"], hint: "" } : { actions: [], hint: "Only an HR Manager can approve bank accounts" }
	}
	if (issueType === "Advance deduction more than balance") {
		return step === "deductions" && status === "PF Approved" ? { actions: ["advanceToBalance"], hint: "" } : { actions: [], hint: "Open the Deductions step to fix this" }
	}
	return { actions: [], hint: "" }
}

/** Bulk bar content for the step: `{ actions, hint }`, where an empty bar means it stays hidden. */
export function bulkActionsFor(step, view, status, { isApprover = false, issueType = "" } = {}) {
	if (view === "issues") return issueBulkActions(step, issueType, status, isApprover)
	const amountActions = view === "canteen" || view === "hostel" || MIGRANT_CHIPS.has(view) ? ["canteen"] : []
	const deductionActions = DEDUCTION_VIEW_ACTIONS[view] || amountActions
	if (step === "wages" && status === "Draft") {
		return { actions: amountActions, hint: "" }
	}
	if (step === "deductions" && status === "PF Approved") return { actions: deductionActions, hint: "" }
	return { actions: [], hint: "" }
}

const SLIP_SETTLED_PREFIXES = ["Skipped", "Salary slip not created"]

/** True when slip creation tried this row and gave up. */
export function isSlipFailed(row) {
	const issues = String(row.issues || "")
	return !row.salary_slip && SLIP_SETTLED_PREFIXES.some((prefix) => issues.startsWith(prefix))
}

/** True when the slip was made but its submit failed, so it stays as Draft. */
export function isSlipLeftInDraft(row) {
	return Boolean(row.salary_slip) && String(row.issues || "").includes("left in Draft")
}

/** True for an issue row the submit skipped on purpose. */
export function isSkippedAtSubmit(doc, row) {
	return Boolean(doc?.skip_issue_rows && row.issues && !row.salary_slip && !isSlipFailed(row))
}

/** True once slip creation has handled every row. */
export function isSlipCreationSettled(doc) {
	return (doc?.employees || []).every((row) => row.salary_slip || isSlipFailed(row) || isSkippedAtSubmit(doc, row))
}

/** Drops selected names the view no longer shows; returns the same Set when nothing is hidden. */
export function keepShownSelection(selected, shownRows) {
	const shown = new Set(shownRows.map((row) => row.name))
	return [...selected].every((name) => shown.has(name)) ? selected : new Set([...selected].filter((name) => shown.has(name)))
}

/** Matches the server's fmt_money(value, precision=0). */
export function formatAmount(value) {
	return Math.round(toNumber(value)).toLocaleString("en-IN")
}

/** Deduction amount with a minus sign; zero shows plain ₹0. */
export function formatDeduction(value) {
	return toPaise(value) ? `− ${formatMoney(value)}` : formatMoney(0)
}

export function formatMoney(value) {
	const amount = toPaise(value)
	return `${amount < 0 ? "−" : ""}₹${Math.abs(amount).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`
}

export function initials(name) {
	return String(name || "").split(/\s+/).filter(Boolean).map((word) => word[0]).join("").slice(0, 2).toUpperCase() || "?"
}

const column = (key, label, extra = {}) => ({ key, label, ...extra })
const NET = column("net_amount", "Net", { kind: "net" })
/** Columns that only appear when some row has a value, so Net still adds up. */
const OPTIONAL = { welfare_fund: column("welfare_fund", "Welfare") }
const STEP_COLUMNS = {
	wages: [
		column("shift_count", "Shifts", { kind: "edit", step: 0.25 }), column("shift_rate", "Shift rate", { short: "Rate", kind: "edit" }),
		column("shift_amount", "Shift pay"), column("piece_amount", "Piece ₹", { short: "Piece", kind: "edit" }), column("salary_amount", "Salary"),
		column("canteen", "Canteen", { kind: "check", locked: true, sortable: true, title: "From the Employee; not editable here" }),
		column("canteen_amount", "Canteen ₹", { short: "Canteen", kind: "edit", sortable: true, title: "Weekly hostel rate (migrant / non-migrant) for Canteen employees" }),
		column("pf", "PF"), column("esi", "ESI"), column("via_cash", "Via cash", { sortable: true }), OPTIONAL.welfare_fund, NET,
	],
	pf: [
		column("shift_rate", "Shift rate", { short: "Rate", blankZero: true }),
		column("sd_minimum_wages", "Min wages", { short: "Min", blankZero: true, fromProfile: true, title: "Minimum wages per day, from the Employee; PF is worked out on this" }),
		column("shift_count", "Shifts", { kind: "number", blankZero: true }),
		column("payable_days", "PF shifts", { short: "PF sh.", kind: "number", blankZero: true, title: "General shifts; PF is worked out on these" }),
		column("ot_shifts", "OT shifts", { short: "OT sh.", kind: "number", blankZero: true, title: "Shifts above the PF shifts" }),
		column("piece_amount", "Piece ₹", { short: "Piece", blankZero: true }),
		column("ot_amount", "OT amount", { short: "OT ₹", blankZero: true, title: "Statutory OT wages on OT shifts" }),
		column("pf_salary", "PF salary", { short: "PF sal.", blankZero: true, title: "PF wage base (PF shifts × Min wages)" }),
		column("pf_gross", "Gross", { short: "Gross", blankZero: true, title: "Statutory gross wages (PF salary + OT amount)" }),
		column("salary_amount", "Salary"),
		column("sd_uan", "UAN", { kind: "yes-no", title: "From Employee" }),
		column("sd_esic", "ESIC", { kind: "yes-no", title: "From Employee" }),
		column("pf", "PF", { kind: "edit", sortable: true }),
		column("esi", "ESI", { kind: "edit", sortable: true }),
		column("canteen_amount", "Canteen", { blankZero: true, deducted: true }),
		NET,
	],
	deductions: [
		column("salary_amount", "Salary"), column("pf", "PF"), column("esi", "ESI"), OPTIONAL.welfare_fund,
		column("canteen_amount", "Canteen", { kind: "edit", title: "Weekly hostel rate (migrant / non-migrant) for Canteen employees" }),
		column("advance_balance", "Advance balance", { short: "Balance", muted: true, sortable: true }),
		column("yrp_advance", "YRP Adv", { muted: true, info: true, blankZero: true, sortable: true, title: "YRP Work Entry advance for this period (added to Advance Ledger on submit)" }),
		column("advance", "Advance", { kind: "edit", sortable: true }),
		column("via_cash", "Via cash", { kind: "edit" }), column("other_deductions", "Other deduction", { short: "Other ded.", kind: "edit", sortable: true }), NET,
	],
}
/** Chip views show only the columns that matter for them; `mode` keeps the payment mode column. */
const VIEW_COLUMNS = {
	shift: { keys: ["shift_rate", "shift_count", "salary_amount", "net_amount"] },
	piece: { keys: ["piece_amount", "salary_amount", "net_amount"] },
	canteen: { keys: ["salary_amount", "canteen", "canteen_amount", "net_amount"] },
	hostel: { keys: ["salary_amount", "canteen", "canteen_amount", "net_amount"] },
	migrant: { keys: ["salary_amount", "canteen", "canteen_amount", "net_amount"] },
	nonmigrant: { keys: ["salary_amount", "canteen", "canteen_amount", "net_amount"] },
	pf: { keys: ["sd_minimum_wages", "shift_count", "payable_days", "ot_shifts", "piece_amount", "ot_amount", "pf_salary", "pf_gross", "salary_amount", "pf", "esi", "net_amount"] },
	nopf: { keys: ["salary_amount", "sd_uan", "sd_esic", "net_amount"] },
	advanceBalance: { keys: ["salary_amount", "advance_balance", "yrp_advance", "advance", "net_amount"], mode: true },
	viaCash: { keys: ["salary_amount", "via_cash", "net_amount"], mode: true },
	otherAmount: { keys: ["salary_amount", "other_deductions", "net_amount"] },
	bank: { keys: ["salary_amount", "net_amount"], mode: true },
	cash: { keys: ["salary_amount", "net_amount"], mode: true },
	issues: { keys: [], issues: true },
}
const ALL_COLUMNS = Object.values(STEP_COLUMNS).flat()

/** Table layout for a step and chip: `{ columns, focused, mode, issueColumn }`. */
export function columnsFor(step, view, { rows = [] } = {}) {
	const base = (STEP_COLUMNS[step] || STEP_COLUMNS.wages).filter((item) => !Object.values(OPTIONAL).includes(item) || rows.some((row) => toNumber(row[item.key]) > 0))
	const layout = VIEW_COLUMNS[view]
	if (!layout) return { columns: base, focused: false, mode: true, issueColumn: true }
	const find = (key) => base.find((item) => item.key === key) || ALL_COLUMNS.find((item) => item.key === key)
	return { columns: layout.keys.map(find), focused: true, mode: Boolean(layout.mode), issueColumn: false, issueText: Boolean(layout.issues) }
}

/** Value a column shows; canteen counts only when ticked, like the server. */
export function columnValue(row, item, profiles) {
	if (item.kind === "yes-no") {
		const profile = profiles?.get?.(row.employee)
		return profile && item.key in profile ? Boolean(profile[item.key]) : toNumber(row[item.key === "sd_uan" ? "pf" : "esi"]) > 0
	}
	if (item.fromProfile) return profiles?.get?.(row.employee)?.[item.key] ?? 0
	if (item.deducted && !Number(row.canteen)) return 0
	if (item.key === "ot_shifts") return otShifts(row)
	if (item.key === "ot_amount") return otAmount(row, profiles?.get?.(row.employee))
	if (item.key === "pf_salary") return pfSalaryAmount(row, profiles?.get?.(row.employee))
	if (item.key === "pf_gross") return pfGrossAmount(row, profiles?.get?.(row.employee))
	return row[item.key]
}

/** Rounds half up to whole rupees, matching server round_half_up (math.floor(x + 0.5)). */
export function roundHalfUp(value) {
	return Math.floor(toNumber(value) + 0.5)
}

function hasStatutoryPfEsi(row) {
	return toNumber(row?.pf) > 0 || toNumber(row?.esi) > 0
}

/** Statutory PF salary (PF shifts × Min wages), 0 when the employee has no PF/ESI. */
export function pfSalaryAmount(row, profile) {
	if (!hasStatutoryPfEsi(row)) return 0
	if (row?.employment_type !== "Piece Rate" && toNumber(row?.gross_salary) > 0) {
		return roundHalfUp(toNumber(row.gross_salary))
	}
	const minWages = toNumber(profile?.sd_minimum_wages)
	if (minWages > 0) return roundHalfUp(toNumber(row?.payable_days) * minWages)
	return roundHalfUp(toNumber(row?.gross_salary))
}

/** Statutory PF gross (PF salary + OT amount), 0 without PF/ESI. */
export function pfGrossAmount(row, profile) {
	if (!hasStatutoryPfEsi(row)) return 0
	return roundHalfUp(pfSalaryAmount(row, profile) + otAmount(row, profile))
}

/** Statutory OT amount ((Min wages for Piece Rate, Shift rate for Shift) ÷ 8 × 2 × OT shifts), 0 without PF/ESI. */
export function otAmount(row, profile) {
	if (!hasStatutoryPfEsi(row)) return 0
	const ot = Math.max(otShifts(row), 0)
	if (ot <= 0) return 0
	const baseRate = row?.employment_type === "Piece Rate" ? toNumber(profile?.sd_minimum_wages) : toNumber(row?.shift_rate)
	return baseRate > 0 ? roundHalfUp((baseRate / 8) * 2 * ot) : 0
}

/** PF and ESI need both UAN and ESIC on the Employee; a profile loaded without those fields is not locked. */
export function pfLockReason(profile) {
	if (!profile || !("sd_uan" in profile) || !("sd_esic" in profile) || (profile.sd_uan && profile.sd_esic)) return ""
	const missing = [!profile.sd_uan && "UAN", !profile.sd_esic && "ESIC"].filter(Boolean).join(" and ")
	return `${missing} not set on the Employee, so no PF or ESI`
}

/** OT shifts: every shift above the general (PF) shifts; clamped at 0 for older Piece Rate rows without shift_count. */
export function otShifts(row) {
	const diff = Number((toNumber(row?.shift_count) - toNumber(row?.payable_days)).toFixed(2))
	return row?.employment_type === "Piece Rate" ? Math.max(diff, 0) : diff
}

/** Server issue wording, what it means and which fields fix it; issues with no `fields` are shown only. */
export const ISSUE_TYPES = [
	{ type: "Bank account not approved", why: "Salary is paid by bank, so an HR Manager must approve the account first.", fields: ["sd_bank_account_status"], target: "employee" },
	{ type: "Bank details missing", why: "Salary is paid by bank. Add the missing bank details on the Employee.", fields: ["bank_name", "bank_ac_no", "sd_bank_account_name", "ifsc_code"], target: "employee" },
	{ type: "Staff salary not set", why: "Staff are paid a monthly salary. Set it on the Employee.", fields: ["sd_staff_salary"], target: "employee" },
	{ type: "Advance deduction more than balance", why: "The advance cut is more than what the employee still owes.", fields: ["advance"], target: "row" },
	{ type: "From Pay Later more than balance", why: "The amount taken from pay later is more than the pay later balance.", fields: ["from_pay_later"], target: "row" },
	{ type: "Default Salary Slip Method not set", why: "Every salary slip needs a method. Choose it for this payroll.", fields: ["method"], target: "row" },
	{ type: "Net amount is 0 or less", why: "Deductions are more than the wages, so there is nothing to pay. Reduce a deduction or skip this employee.", fields: ["advance", "canteen_amount", "other_deductions", "pf", "esi"], target: "row" },
	{ type: "Already has salary slip", why: "This employee already has a salary slip dated today, the date new slips get. Skip them at submit, so nobody is paid twice." },
]
const BANK_LABELS = { "Bank Name": "bank_name", "Bank Account No": "bank_ac_no", "Bank Account Name": "sd_bank_account_name", "IFSC Code": "ifsc_code" }

export function issueInfo(issue) {
	const text = String(issue || "")
	const known = ISSUE_TYPES.find((item) => text.startsWith(item.type))
	return known || { type: text, why: "" }
}

/** Fields to show for an issue; bank details list only the missing ones the server named. */
export function issueFields(issue) {
	const info = issueInfo(issue)
	if (info.type !== "Bank details missing") return info.fields || []
	const named = String(issue).split(":")[1]?.split(",").map((label) => BANK_LABELS[label.trim()]).filter(Boolean)
	return named?.length ? named : info.fields
}

/** `[[type, count]]` for rows with issues, most common first. */
export function issueGroups(rows) {
	const counts = new Map()
	rows.forEach((row) => new Set(row.issueList.map((issue) => issueInfo(issue).type)).forEach((type) => counts.set(type, (counts.get(type) || 0) + 1)))
	return [...counts].sort((left, right) => right[1] - left[1])
}

export function hasIssueType(row, type) {
	return row.issueList.some((issue) => issueInfo(issue).type === type)
}

/** Same rules as the server (Employee number rules and the payroll checks); "" when the value is fine. */
export function fieldError(field, value, row = {}) {
	const text = String(value ?? "").trim()
	const amount = toNumber(value)
	if (field === "bank_ac_no") {
		if (!text) return "Enter the account number"
		if (/\D/.test(text)) return "Digits only: no letters, spaces or symbols"
		if (text.length < 9 || text.length > 18) return `Must be 9 to 18 digits (now ${text.length})`
		return /^0+$/.test(text) ? "Can't be all zeros" : ""
	}
	if (field === "ifsc_code") {
		const code = text.toUpperCase()
		if (!code) return "Enter the IFSC"
		if (/[^A-Z0-9]/.test(code)) return "Letters and digits only: no spaces or symbols"
		if (code.length !== 11) return `Must be 11 characters (now ${code.length})`
		if (!/^[A-Z]{4}/.test(code)) return "First 4 characters must be letters (bank code)"
		return code[4] === "0" ? "" : "5th character must be 0"
	}
	if (field === "bank_name" || field === "sd_bank_account_name") return text ? "" : "Required"
	if (field === "sd_staff_salary") return amount > 0 ? "" : "Enter the monthly salary"
	if (field === "method") return text ? "" : "Choose a method"
	if (field === "advance") {
		const maxAdvance = totalAdvanceBalance(row)
		if (amount > maxAdvance) return `Can't be more than the balance ${formatMoney(maxAdvance)}`
		return amount > toNumber(row.net_amount) + toNumber(row.advance) ? "Can't be more than the salary" : ""
	}
	if (field === "via_cash" && amount > 0 && !hasViaCash(row)) return "Via Cash is not ticked on the Employee"
	if (field === "from_pay_later") return amount > toNumber(row.pay_later_balance) ? `Can't be more than the balance ${formatMoney(row.pay_later_balance)}` : ""
	return ""
}

const yesNoText = (flag) => (flag ? "Yes" : "No")
const hasProfileStat = (row, profile, profileField, fallbackField) => (
	profile && profileField in profile ? Boolean(profile[profileField]) : toNumber(row[fallbackField]) > 0
)

/** Row-wise Excel export columns covering every payroll employee record field. */
export const PAYROLL_EXPORT_COLUMNS = [
	{ label: "Employee ID", read: (row) => row.employee || "" },
	{ label: "Employee Name", read: (row) => row.employee_name || "" },
	{ label: "Unit", read: (row, { branch, profile }) => profile?.branch || branch || "" },
	{ label: "Department", read: (row) => row.department || "" },
	{ label: "Employment Type", read: (row) => row.employment_type || "" },
	{ label: "Mode", read: (row) => (Number(row.pay_later) ? "Pay later" : (row.salary_mode || "")) },
	{ label: "Slip Method", read: (row) => row.method || "" },
	{ label: "Bank Status", read: (row) => row.bank_account_status || "" },
	{ label: "Shifts", sum: true, read: (row) => toNumber(row.shift_count) },
	{ label: "PF Shifts", sum: true, read: (row) => toNumber(row.payable_days) },
	{ label: "OT Shifts", sum: true, read: (row) => otShifts(row) },
	{ label: "Shift Rate", read: (row) => toPaise(row.shift_rate) },
	{ label: "Min Wages", read: (_row, { profile }) => toPaise(profile?.sd_minimum_wages) },
	{ label: "Shift Pay", sum: true, read: (row) => toPaise(row.shift_amount) },
	{ label: "Piece Pay", sum: true, read: (row) => toPaise(row.piece_amount) },
	{ label: "OT Amount", sum: true, read: (row, { profile }) => otAmount(row, profile) },
	{ label: "PF Salary", sum: true, read: (row, { profile }) => pfSalaryAmount(row, profile) },
	{ label: "Gross", sum: true, read: (row, { profile }) => pfGrossAmount(row, profile) },
	{ label: "Salary", sum: true, read: (row) => toPaise(row.salary_amount) },
	{ label: "UAN", read: (row, { profile }) => yesNoText(hasProfileStat(row, profile, "sd_uan", "pf")) },
	{ label: "ESIC", read: (row, { profile }) => yesNoText(hasProfileStat(row, profile, "sd_esic", "esi")) },
	{ label: "PF", sum: true, read: (row) => toPaise(row.pf) },
	{ label: "ESI", sum: true, read: (row) => toPaise(row.esi) },
	{ label: "Welfare", sum: true, read: (row) => toPaise(row.welfare_fund) },
	{ label: "Hostel", read: (row) => yesNoText(Number(row.hostel)) },
	{ label: "Migrant", read: (row) => yesNoText(Number(row.is_migrant)) },
	{ label: "Canteen", read: (row) => yesNoText(Number(row.canteen)) },
	{ label: "Canteen Amount", sum: true, read: (row) => (Number(row.canteen) ? toPaise(row.canteen_amount) : 0) },
	{ label: "Advance Balance", sum: true, read: (row) => toPaise(row.advance_balance) },
	{ label: "YRP Adv", sum: true, read: (row) => toPaise(row.yrp_advance) },
	{ label: "Advance", sum: true, read: (row) => toPaise(row.advance) },
	{ label: "Via Cash Ticked", read: (row) => yesNoText(Number(row.employee_via_cash)) },
	{ label: "Via Cash", sum: true, read: (row) => toPaise(row.via_cash) },
	{ label: "Leave", sum: true, read: (row) => toPaise(row.leave) },
	{ label: "Other Deduction", sum: true, read: (row) => toPaise(row.other_deductions) },
	{ label: "Add to Pay Later", sum: true, read: (row) => toPaise(row.add_to_pay_later) },
	{ label: "Total Deductions", sum: true, read: (row) => toPaise(row.total_deductions) },
	{ label: "Total Additions", sum: true, read: (row) => toPaise(row.total_additions) },
	{ label: "Net Pay", sum: true, read: (row) => toPaise(row.net_amount) },
	{ label: "Remarks", read: (row) => row.deduction_remarks || "" },
	{ label: "Issues", read: (row) => (Array.isArray(row.issueList) ? row.issueList : splitIssues(row.issues)).join("; ") },
	{ label: "Salary Slip", read: (row) => row.salary_slip || "" },
]

/** Builds `[headers, ...employeeRows, totalRow]` for Excel export of all payroll records. */
export function buildPayrollExportRows(rows = [], { branch = "", profiles = null } = {}) {
	const header = PAYROLL_EXPORT_COLUMNS.map((col) => col.label)
	const dataRows = (rows || []).map((row) => {
		const profile = profiles?.get?.(row.employee) || null
		return PAYROLL_EXPORT_COLUMNS.map((col) => col.read(row, { branch, profile }))
	})
	if (!dataRows.length) return [header]
	const totalRow = PAYROLL_EXPORT_COLUMNS.map((col, idx) => {
		if (idx === 0) return "Total"
		if (!col.sum) return ""
		return toPaise(dataRows.reduce((acc, item) => acc + toNumber(item[idx]), 0))
	})
	return [header, ...dataRows, totalRow]
}

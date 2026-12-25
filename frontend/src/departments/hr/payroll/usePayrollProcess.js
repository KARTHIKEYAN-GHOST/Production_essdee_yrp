import { computed, onScopeDispose, ref, shallowRef, toValue, watch } from "vue"

import { getHrCapabilities } from "../../../api/hr.js"
import { useLiveDocument } from "../../../composables/useLiveDocument.js"
import { getEmployeeProfiles, getPayrollProcess, PAYROLL_DOCTYPE, savePayrollRows, updateEmployeeDetails } from "./payrollApi.js"
import { applyBulk, canEdit, mergeRow, rowIssues } from "./payrollRules.js"

const SAVE_DELAY_MS = 50

function sameValue(left, right) {
	if (typeof left === "number" || typeof right === "number") return Number(left || 0) === Number(right || 0)
	return String(left ?? "") === String(right ?? "")
}

/** Keeps YRP-enriched read-only fields across HRMS save responses that do not re-attach them. */
function preserveYrpReadOnlyFields(previous, next) {
	if (!next || !previous) return next
	const prevByName = new Map((previous.employees || []).map((row) => [row.name, row]))
	const employees = Array.isArray(next.employees)
		? next.employees.map((row) => {
			if ("yrp_advance" in row) return row
			const prev = prevByName.get(row.name)
			return prev && "yrp_advance" in prev ? { ...row, yrp_advance: prev.yrp_advance } : row
		})
		: next.employees
	const merged = { ...next, employees }
	if (!("yrp_draft_work_entries" in next) && "yrp_draft_work_entries" in previous) {
		merged.yrp_draft_work_entries = previous.yrp_draft_work_entries
	}
	return merged
}

/** Payroll roles and the HR site's desk URL from the HR capability, falling back to boot roles. */
export function getPayrollAccess(capability, boot = globalThis.window?.frappe?.boot) {
	const roles = boot?.user?.roles || []
	const isAdministrator = boot?.user?.name === "Administrator" || globalThis.window?.frappe?.session?.user === "Administrator"
	const hrManager = isAdministrator || roles.includes("HR Manager")
	return {
		isApprover: capability?.can_approve_pf ?? hrManager,
		canSubmit: capability?.can_submit ?? hrManager,
		deskUrl: capability?.desk_url || "",
	}
}

/**
 * One SD Payroll Process: the server doc, local edits saved through a queue, live sync and status actions.
 * `doc` is the only owner of saved state; `localEdits` holds `{ field: value }` per row name until saved.
 */
export function usePayrollProcess(processId) {
	const doc = shallowRef(null)
	const localEdits = ref(new Map())
	const editedNames = ref(new Set())
	const profiles = shallowRef(new Map())
	const access = ref(getPayrollAccess(null))
	const loading = ref(true)
	const loadError = ref("")
	const saveError = ref("")
	const saving = ref(false)
	const acting = ref("")
	const undoStack = ref([])
	let saveTimer = null
	let saveRunning = null
	let loadSequence = 0
	let disposed = false

	const status = computed(() => doc.value?.status || "")
	const editContext = computed(() => ({ isApprover: Boolean(access.value.isApprover) }))
	const rows = computed(() => (doc.value?.employees || []).map((serverRow) => {
		const edits = localEdits.value.get(serverRow.name)
		const row = mergeRow(serverRow, edits)
		return { ...row, issueList: rowIssues(row, Boolean(edits)), localFields: Object.keys(edits || {}) }
	}))
	const isDirty = computed(() => localEdits.value.size > 0 || saving.value)
	// The doc lives on the HR site, which this site's socket cannot watch: no subscription or version
	// checks. Saves and actions reload, and a stale save still shows the reload bar.
	const live = useLiveDocument({
		doctype: PAYROLL_DOCTYPE,
		name: () => "",
		localModified: () => doc.value?.modified || "",
		isDirty,
		isBusy: () => saving.value || Boolean(acting.value),
		reload,
	})

	async function load() {
		const sequence = ++loadSequence
		loading.value = true
		loadError.value = ""
		try {
			const next = await getPayrollProcess(toValue(processId))
			if (sequence !== loadSequence || disposed) return
			setDoc(next, { clearEdits: true })
			loadProfiles(next)
		} catch (reason) {
			if (sequence === loadSequence) loadError.value = reason?.message || "Unable to load this payroll process."
		} finally {
			if (sequence === loadSequence) loading.value = false
		}
	}

	async function reload({ discard = true } = {}) {
		if (!discard && isDirty.value) return false
		const id = toValue(processId)
		const next = await getPayrollProcess(id)
		if (disposed || toValue(processId) !== id || (!discard && isDirty.value)) return false
		const before = employeeKey(doc.value)
		setDoc(next, { clearEdits: discard })
		// Refetch or another user's change can bring new employees; their UAN, ESIC and Min wages come from the profiles.
		if (employeeKey(next) !== before) await loadProfiles(next)
		return true
	}

	function employeeKey(value) {
		return [...new Set((value?.employees || []).map((row) => row.employee))].sort().join(",")
	}

	function setDoc(next, { clearEdits = false } = {}) {
		if (doc.value && next?.status !== doc.value.status) undoStack.value = []
		doc.value = next
		if (clearEdits) {
			clearTimeout(saveTimer)
			localEdits.value = new Map()
			saveError.value = ""
		}
	}

	let profileSequence = 0

	async function loadProfiles(next) {
		const seq = ++profileSequence
		const loaded = await getEmployeeProfiles((next?.employees || []).map((row) => row.employee))
		if (!disposed && seq === profileSequence) profiles.value = loaded
	}

	async function loadAccess() {
		try {
			const capabilities = await getHrCapabilities()
			access.value = getPayrollAccess(capabilities?.sections?.payroll_process)
		} catch {
			access.value = getPayrollAccess(null)
		}
	}

	function serverRow(name) {
		return doc.value?.employees?.find((row) => row.name === name)
	}

	/** Records edits for one row; values equal to the saved row drop out, and fields the status locks are ignored. */
	function setEdits(name, values) {
		const saved = serverRow(name)
		if (!saved) return
		const next = new Map(localEdits.value)
		const edits = { ...(next.get(name) || {}) }
		Object.entries(values).forEach(([field, value]) => {
			if (!canEdit(status.value, field, editContext.value)) return
			if (sameValue(saved[field], value)) delete edits[field]
			else edits[field] = value
		})
		if (Object.keys(edits).length) next.set(name, edits)
		else next.delete(name)
		localEdits.value = next
		editedNames.value = new Set([...editedNames.value, name])
	}

	function edit(name, values) {
		setEdits(name, values)
		clearTimeout(saveTimer)
		saveTimer = setTimeout(() => flush(), SAVE_DELAY_MS)
	}

	/** Saves pending edits one request at a time; resolves true when nothing is left to save. */
	/** Saves until no edits are left; edits typed during a save go in the next round. False only when a save fails. */
	async function flush() {
		clearTimeout(saveTimer)
		for (;;) {
			while (saveRunning) await saveRunning
			if (!localEdits.value.size || !doc.value) return !localEdits.value.size
			saveRunning = saveSnapshot().finally(() => { saveRunning = null })
			if (!(await saveRunning)) return false
		}
	}

	async function saveSnapshot() {
		const targetName = doc.value.name
		const snapshot = new Map([...localEdits.value].map(([name, edits]) => [name, { ...edits }]))
		const employees = doc.value.employees.map((row) => ({ ...row, ...(snapshot.get(row.name) || {}) }))
		saving.value = true
		saveError.value = ""
		try {
			const saved = await savePayrollRows({ name: targetName, modified: doc.value.modified, employees })
			if (disposed || doc.value?.name !== targetName) return false
			doc.value = preserveYrpReadOnlyFields(doc.value, saved)
			dropSavedEdits(snapshot)
			return true
		} catch (reason) {
			if (!live.handleSaveError(reason)) saveError.value = reason?.message || "Unable to save the payroll changes."
			return false
		} finally {
			saving.value = false
		}
	}

	function dropSavedEdits(snapshot) {
		const next = new Map(localEdits.value)
		snapshot.forEach((sent, name) => {
			const current = { ...(next.get(name) || {}) }
			Object.entries(sent).forEach(([field, value]) => { if (sameValue(current[field], value)) delete current[field] })
			if (Object.keys(current).length) next.set(name, current)
			else next.delete(name)
		})
		localEdits.value = next
	}

	/** Applies several row edits at once, saves now and keeps an undo snapshot. */
	async function applyChanges(changes, label) {
		const previous = new Map()
		rows.value.forEach((row) => {
			const values = changes.get(row.name)
			if (values) previous.set(row.name, Object.fromEntries(Object.keys(values).map((field) => [field, row[field]])))
		})
		changes.forEach((values, name) => setEdits(name, values))
		if (previous.size) undoStack.value = [...undoStack.value.slice(-9), { label, status: status.value, previous }]
		return flush()
	}

	/** Removes employee rows (Draft only on the server) and saves the process. */
	async function removeRows(names) {
		if (!(await flush()) || !doc.value) return false
		const removed = new Set(names)
		saving.value = true
		saveError.value = ""
		try {
			const employees = doc.value.employees.filter((row) => !removed.has(row.name))
			doc.value = preserveYrpReadOnlyFields(doc.value, await savePayrollRows({ name: doc.value.name, modified: doc.value.modified, employees }))
			undoStack.value = []
			return true
		} catch (reason) {
			if (!live.handleSaveError(reason)) saveError.value = reason?.message || "Unable to remove the employees."
			return false
		} finally {
			saving.value = false
		}
	}

	function bulk(selectedRows, action, amount) {
		const result = applyBulk(selectedRows, action, amount, { status: status.value, ...editContext.value })
		return { ...result, saved: result.changes.size ? applyChanges(result.changes, action) : Promise.resolve(true) }
	}

	async function undo() {
		const entry = undoStack.value.at(-1)
		if (!entry || entry.status !== status.value) return false
		undoStack.value = undoStack.value.slice(0, -1)
		entry.previous.forEach((values, name) => setEdits(name, values))
		return flush()
	}

	/** Saves edits first, runs one status method, then reloads; double clicks are ignored. */
	async function action(key, command) {
		if (acting.value) return false
		acting.value = key
		try {
			if (!(await flush())) return false
			await command(doc.value.name)
			await reload({ discard: true })
			return true
		} catch (reason) {
			// The server may have changed the doc before failing; reload so a retry does not hit "modified".
			await reload({ discard: false }).catch(() => {})
			throw reason
		} finally {
			acting.value = ""
		}
	}

	/** Saves bank details, bank approval or staff salary to the Employees, then reloads rows and profiles. */
	async function updateEmployees(changes) {
		if (acting.value) return false
		acting.value = "update_employee_details"
		try {
			if (!(await flush())) return false
			await updateEmployeeDetails(doc.value.name, changes)
			await reload({ discard: true })
			await loadProfiles(doc.value)
			return true
		} finally {
			acting.value = ""
		}
	}

	function discardEdits() {
		clearTimeout(saveTimer)
		localEdits.value = new Map()
		saveError.value = ""
	}

	watch(() => toValue(processId), () => {
		profileSequence++
		discardEdits()
		editedNames.value = new Set()
		undoStack.value = []
		// Never show the previous process while the next one loads.
		doc.value = null
		profiles.value = new Map()
		load()
	}, { immediate: true })
	loadAccess()

	onScopeDispose(() => {
		disposed = true
		profileSequence++
		clearTimeout(saveTimer)
	})

	return {
		doc, rows, status, profiles, access, editContext, editedNames, localEdits, undoStack,
		loading, loadError, saveError, saving, acting, isDirty, live,
		load, reload, edit, flush, bulk, applyChanges, undo, action, discardEdits, removeRows, updateEmployees,
	}
}

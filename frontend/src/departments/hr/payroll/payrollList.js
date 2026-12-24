import { listQueryFingerprint } from "../../../components/common/listScrollState.js"

export const PAGE_SIZE = 50
export const MAX_PAGE_SIZE = 200
export const BULK_CANCEL_BATCH_SIZE = 5
export const BULK_DELETE_BATCH_SIZE = 20
export const STATUS_TABS = ["All", "Draft", "PF Pending", "PF Approved", "Review", "Submitted", "Cancelled"]
export const SORT_OPTIONS = [
	{ label: "Last Updated", value: "modified" },
	{ label: "Period Start", value: "from_date" },
	{ label: "Created On", value: "creation" },
	{ label: "Net Pay", value: "total_net" },
	{ label: "ID", value: "name" },
]

const STATUS_BADGE_TONES = {
	Draft: "neutral",
	"PF Pending": "warning",
	"PF Approved": "info",
	Review: "info",
	Submitted: "success",
	Cancelled: "danger",
}

export function payrollStatusTone(status) {
	return STATUS_BADGE_TONES[status] || "neutral"
}

function normalizePeriod(state = {}) {
	const [periodFrom, periodTo] = Array.isArray(state.period)
		? [state.period[0] || "", state.period[1] || ""]
		: state.period
			? [String(state.period), String(state.period)]
			: ["", ""]
	const fromDate = String(state.fromDate ?? state.from_date ?? periodFrom ?? "").trim()
	const toDate = String(state.toDate ?? state.to_date ?? periodTo ?? "").trim()
	return { fromDate, toDate }
}

function normalizeSortDirection(sortOrder) {
	if (sortOrder === 1 || String(sortOrder || "").toLowerCase() === "asc") return "asc"
	return "desc"
}

export function buildListQuery(state = {}, { start = 0, pageLength = PAGE_SIZE, includeCounts = true } = {}) {
	const search = String(state.search || "").trim()
	const rawStatus = String(state.status || "").trim()
	const status = rawStatus && rawStatus !== "All" ? rawStatus : ""
	const company = String(state.company || "").trim()
	const branch = String(state.branch || "").trim()
	const employmentType = String(state.employmentType ?? state.employment_type ?? "").trim()
	const { fromDate, toDate } = normalizePeriod(state)
	const sortField = String(state.sortField || "modified").trim() || "modified"
	const direction = normalizeSortDirection(state.sortOrder)

	const params = {
		start: Math.max(0, Math.floor(Number(start) || 0)),
		page_length: Math.min(MAX_PAGE_SIZE, Math.max(1, Math.floor(Number(pageLength) || PAGE_SIZE))),
		order_by: `${sortField} ${direction}`,
		include_counts: includeCounts ? 1 : 0,
	}
	if (search) params.search = search
	if (status) params.status = status
	if (company) params.company = company
	if (branch) params.branch = branch
	if (employmentType) params.employment_type = employmentType
	if (fromDate) params.from_date = fromDate
	if (toDate) params.to_date = toDate
	return params
}

export function mergeAppendedRows(existing = [], incoming = []) {
	const seen = new Set()
	const merged = []
	for (const row of [...(existing || []), ...(incoming || [])]) {
		if (!row) continue
		const key = row.name
		if (key != null && seen.has(key)) continue
		if (key != null) seen.add(key)
		merged.push(row)
	}
	return merged
}

export function listFingerprint(state = {}) {
	const {
		search = "",
		status = "",
		company = "",
		branch = "",
		employment_type = "",
		from_date = "",
		to_date = "",
		order_by = "modified desc",
	} = buildListQuery(state)
	return listQueryFingerprint({
		search,
		status,
		company,
		branch,
		employment_type,
		from_date,
		to_date,
		order_by,
	})
}

export function classifyBulkSelection(
	rows = [],
	selectedNames = [],
	{ canCancel = true, canDelete = true } = {},
) {
	const selectedSet = selectedNames instanceof Set ? selectedNames : new Set(selectedNames || [])
	const selectedRows = (rows || []).filter((row) => row && selectedSet.has(row.name))
	const isSubmitted = (row) => Number(row.docstatus) === 1 || row.status === "Submitted"
	const cancellableIds = canCancel ? selectedRows.filter(isSubmitted).map((row) => row.name) : []
	const deletableIds = canDelete ? selectedRows.filter((row) => !isSubmitted(row)).map((row) => row.name) : []
	return { selectedRows, cancellableIds, deletableIds }
}

export function chunkIds(ids = [], batchSize = BULK_DELETE_BATCH_SIZE) {
	const size = Math.max(1, Math.floor(Number(batchSize) || 1))
	const clean = [...new Set((ids || []).filter(Boolean))]
	const chunks = []
	for (let index = 0; index < clean.length; index += size) {
		chunks.push(clean.slice(index, index + size))
	}
	return chunks
}

export async function runBulkProcessBatches({
	action,
	ids = [],
	runBatch,
	batchSize = action === "cancel" ? BULK_CANCEL_BATCH_SIZE : BULK_DELETE_BATCH_SIZE,
}) {
	const isCancel = action === "cancel"
	const completedKey = isCancel ? "cancelled" : "deleted"
	const chunks = chunkIds(ids, batchSize)
	const completed = []
	const skipped = []
	let requestError = ""

	for (let index = 0; index < chunks.length; index += 1) {
		const chunk = chunks[index]
		try {
			const result = await runBatch(chunk)
			const batchDone = Array.isArray(result?.[completedKey]) ? result[completedKey] : []
			const batchSkipped = Array.isArray(result?.skipped) ? result.skipped : []
			completed.push(...batchDone)
			skipped.push(...batchSkipped)
		} catch (error) {
			const reason = String(error?.message || "").trim() || "Request failed"
			if (!requestError) requestError = reason
			for (const name of chunks.slice(index).flat()) {
				skipped.push({ name, reason })
			}
			break
		}
	}

	return {
		action,
		completed,
		skipped,
		hadRequestError: Boolean(requestError),
		requestError,
	}
}

export function selectionAfterBulkAction(rows = [], { completed = [], skipped = [] } = {}) {
	if (!Array.isArray(skipped) || !skipped.length) return new Set()
	const visible = new Set((rows || []).map((row) => row?.name).filter(Boolean))
	const completedSet = new Set(completed || [])
	const next = new Set()
	for (const item of skipped) {
		const name = item?.name
		if (name && !completedSet.has(name) && visible.has(name)) next.add(name)
	}
	return next
}

function pluralProcess(count) {
	return count === 1 ? "process" : "processes"
}

export function buildBulkActionToast(
	action,
	{ completed = [], skipped = [], hadRequestError = false, requestError = "" } = {},
) {
	const isCancel = action === "cancel"
	const completedCount = completed.length
	const detail = skipped.length
		? skipped.slice(0, 3).map((item) => `${item.name}: ${item.reason}`).join(" · ")
			+ (skipped.length > 3 ? ` +${skipped.length - 3} more` : "")
		: ""
	if (completedCount > 0 && !skipped.length) {
		return {
			severity: "success",
			summary: `${isCancel ? "Cancelled" : "Deleted"} ${completedCount} payroll ${pluralProcess(completedCount)}`,
			life: 4000,
		}
	}
	if (completedCount > 0) {
		return {
			severity: "warn",
			summary: `${isCancel ? "Cancelled" : "Deleted"} ${completedCount} · ${skipped.length} skipped`,
			detail,
			life: 6000,
		}
	}
	if (hadRequestError) {
		return {
			severity: "error",
			summary: `Unable to ${isCancel ? "cancel" : "delete"} payroll processes`,
			detail: requestError || detail,
			life: 6000,
		}
	}
	return {
		severity: "warn",
		summary: `No payroll processes were ${isCancel ? "cancelled" : "deleted"}`,
		detail,
		life: 6000,
	}
}

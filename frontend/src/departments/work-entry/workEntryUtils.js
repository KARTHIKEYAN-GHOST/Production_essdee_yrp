export const PAGE_SIZE = 50
export const MAX_PAGE_SIZE = 200

export const UOM_OPTIONS = ["Pcs", "Set", "Dozen"]
export const CUTTING_UOM_OPTIONS = ["Pcs", "Dozen"]
export const UNIT_OPTIONS = ["Unit - 1", "Unit - 2"]
export const ENTRY_TYPE_OPTIONS = ["Manual", "Cutting"]
export const MANUAL_OPERATIONS = ["Ironing", "Packing", "Box Folding"]
export const DEFAULT_OPERATIONS = ["Ironing", "Packing", "Box Folding", "Cutting", "Sewing"]

export const DEFAULT_CUTTING_DESIGNATIONS = [
	"CUTTER",
	"CUTTING MASTER",
	"HAND CUTTER",
	"SPREADER OPERATOR",
	"FUSHING OPERATOR",
	"FUSING OPERATOR",
	"Cutter",
	"Fushing Operator",
]

export const DEFAULT_FINISHING_DESIGNATIONS = [
	"IRONER",
	"PACKER",
	"HELPER",
	"COUNTING HELPER",
	"Ironer",
	"Packer",
	"Ironing & Packing Helper",
]

export function resolveAllowedDesignations(
	contextDesignations,
	{ departmentScope = "", isCuttingDoc = false } = {},
) {
	if (Array.isArray(contextDesignations) && contextDesignations.length) {
		return contextDesignations
	}
	if (departmentScope === "cutting" || isCuttingDoc) {
		return DEFAULT_CUTTING_DESIGNATIONS
	}
	if (departmentScope === "finishing") {
		return DEFAULT_FINISHING_DESIGNATIONS
	}
	return null
}

export const RATE_STATUS_TABS = ["All", "Pending", "Approved", "Rejected", "Expired"]
export const WORK_ENTRY_STATUS_TABS = ["All", "Draft", "Submitted", "Cancelled"]

export const RATE_RANK = { Approved: 0, Pending: 1, Rejected: 2, Expired: 3 }

const RATE_STATUS_TONES = {
	Approved: "success",
	Pending: "warning",
	Rejected: "danger",
	Expired: "neutral",
}

const WORK_ENTRY_STATUS_TONES = {
	Draft: "warning",
	Submitted: "success",
	Cancelled: "danger",
}

export function rateStatusTone(status) {
	return RATE_STATUS_TONES[status] || "neutral"
}

export function ratePillClass(status) {
	if (status === "Approved") return "ok"
	if (status === "Pending") return "warn"
	if (status === "Rejected") return "danger"
	return ""
}

export function workEntryStatusLabel(row = {}) {
	if (row?.status) return row.status
	const ds = Number(row?.docstatus)
	if (ds === 1) return "Submitted"
	if (ds === 2) return "Cancelled"
	return "Draft"
}

export function workEntryStatusTone(status, docstatus = null) {
	if (status && WORK_ENTRY_STATUS_TONES[status]) return WORK_ENTRY_STATUS_TONES[status]
	const ds = Number(docstatus)
	if (ds === 1) return "success"
	if (ds === 2) return "danger"
	return "warning"
}

export function workEntryPillClass(status, docstatus = null) {
	const label = status || workEntryStatusLabel({ docstatus })
	if (label === "Submitted") return "ok"
	if (label === "Draft") return "warn"
	if (label === "Cancelled") return "danger"
	if (label === "New") return "info"
	return ""
}

export function normalizeOperations(rows = []) {
	const seen = new Set()
	const list = []
	for (const row of rows || []) {
		const value = typeof row === "string"
			? row.trim()
			: String(row?.name || row?.operation_name || row?.operation || row?.label || "").trim()
		if (!value || seen.has(value)) continue
		seen.add(value)
		list.push(value)
	}
	return list
}

export function normalizeEmployeeOption(row) {
	if (!row) return null
	if (typeof row === "string") return { name: row, label: row, employee_name: "" }
	const name = String(row.name || row.employee || row.value || "").trim()
	const employeeName = String(
		row.employee_name || row.description || (row.label && row.label !== name ? row.label : ""),
	).trim()
	const label = String(row.label || (employeeName && employeeName !== name ? `${name} · ${employeeName}` : name)).trim()
	return {
		...row,
		name,
		label: label || name,
		employee_name: employeeName,
		description: row.description || (employeeName && label === name ? employeeName : ""),
	}
}

export function toNumber(value) {
	if (value === "" || value === null || value === undefined) return 0
	const num = Number(value)
	return Number.isFinite(num) ? num : 0
}

export function round2(value) {
	const num = toNumber(value)
	return Math.round((num + Number.EPSILON) * 100) / 100
}

export function isValidPositiveRate(text) {
	if (text === null || text === undefined) return false
	const str = String(text).trim()
	return /^\d*\.?\d+$/.test(str) && Number(str) > 0
}

export function commitAdvanceInput(rawValue) {
	if (rawValue === null || rawValue === undefined) return { value: 0, text: "" }
	const cleaned = String(rawValue)
		.replace(/[^0-9.]/g, "")
		.replace(/(\..*)\./g, "$1")
		.trim()
	if (!cleaned) return { value: 0, text: "" }
	const num = Math.max(0, round2(Number(cleaned)))
	if (!Number.isFinite(num) || num === 0) return { value: 0, text: "" }
	return { value: num, text: String(num) }
}

export function formatCurrency(value, { empty = "—" } = {}) {
	if (value === null || value === undefined || value === "") return empty
	const num = Number(value)
	if (!Number.isFinite(num)) return empty
	return `₹${num.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

export function formatRateNumber(value, { empty = "—" } = {}) {
	if (value === null || value === undefined || value === "") return empty
	const num = Number(value)
	if (!Number.isFinite(num)) return empty
	return num.toFixed(2)
}

export function formatQty(value) {
	const num = toNumber(value)
	return num.toLocaleString("en-IN", { maximumFractionDigits: 3 })
}

export function todayIso() {
	const now = new Date()
	const year = now.getFullYear()
	const month = String(now.getMonth() + 1).padStart(2, "0")
	const day = String(now.getDate()).padStart(2, "0")
	return `${year}-${month}-${day}`
}

export function daysAgoIso(days = 30) {
	const d = new Date()
	d.setDate(d.getDate() - days)
	const year = d.getFullYear()
	const month = String(d.getMonth() + 1).padStart(2, "0")
	const day = String(d.getDate()).padStart(2, "0")
	return `${year}-${month}-${day}`
}

export function formatDdmmyyyy(iso) {
	if (!iso) return "—"
	const s = String(iso).slice(0, 10)
	const parts = s.split("-")
	if (parts.length !== 3) return s
	return `${parts[2]}-${parts[1]}-${parts[0]}`
}

export function formatTimestamp(ts) {
	if (!ts) return "—"
	const str = String(ts).trim()
	if (str.length < 10) return str
	const datePart = formatDdmmyyyy(str.slice(0, 10))
	const timePart = str.slice(11, 16)
	return timePart ? `${datePart} ${timePart}` : datePart
}

export function rateKey(item, operation, uom = "Pcs") {
	const normOp = String(operation || "").trim()
	const normUom = String(uom || "Pcs").trim() || "Pcs"
	return `${String(item || "").trim()}||${normOp}||${normUom}`
}

export function pickBestRate(records = []) {
	if (!Array.isArray(records) || !records.length) return null
	const sorted = [...records].sort((a, b) => {
		const rankDiff = (RATE_RANK[a?.status] ?? 9) - (RATE_RANK[b?.status] ?? 9)
		if (rankDiff !== 0) return rankDiff
		const aTime = String(a?.decided_on || a?.requested_on || a?.modified || "")
		const bTime = String(b?.decided_on || b?.requested_on || b?.modified || "")
		return bTime.localeCompare(aTime)
	})
	return sorted[0] || null
}

export function lookupRate(rateMap, item, operation, uom = "Pcs") {
	if (!rateMap || !item || !operation) return null
	const normItem = String(item).trim()
	const normOp = String(operation).trim()
	if (!normItem || !normOp) return null
	const normUom = String(uom || "Pcs").trim() || "Pcs"
	const key3 = `${normItem}||${normOp}||${normUom}`
	const key2 = `${normItem}||${normOp}`
	if (rateMap instanceof Map) {
		if (rateMap.has(key3)) return rateMap.get(key3) || null
		if (normUom === "Pcs" && rateMap.has(key2)) {
			const fallback = rateMap.get(key2)
			if (fallback && (!fallback.uom || fallback.uom === "Pcs")) return fallback
		}
		return null
	}
	if (Array.isArray(rateMap)) {
		return pickBestRate(
			rateMap.filter((r) => {
				if (!r || String(r.item || "").trim() !== normItem || String(r.operation || "").trim() !== normOp) {
					return false
				}
				const rUom = String(r.uom || "Pcs").trim() || "Pcs"
				return rUom === normUom
			}),
		)
	}
	if (rateMap[key3]) return rateMap[key3]
	if (normUom === "Pcs" && rateMap[key2] && (!rateMap[key2].uom || rateMap[key2].uom === "Pcs")) {
		return rateMap[key2]
	}
	return null
}

export function lookupCuttingRate(rateMap, item, preferredUom = "") {
	if (!rateMap || !item) return null
	const normItem = String(item).trim()
	if (!normItem) return null
	const pref = String(preferredUom || "").trim()
	if (pref && CUTTING_UOM_OPTIONS.includes(pref)) {
		const exact = lookupRate(rateMap, normItem, "Cutting", pref)
		if (approvedRateValue(exact) !== null) return exact
	}
	const candidates = [
		lookupRate(rateMap, normItem, "Cutting", "Pcs"),
		lookupRate(rateMap, normItem, "Cutting", "Dozen"),
	]
	const key2 = `${normItem}||Cutting`
	if (rateMap instanceof Map && rateMap.has(key2)) {
		candidates.push(rateMap.get(key2))
	} else if (!Array.isArray(rateMap) && !(rateMap instanceof Map) && rateMap[key2]) {
		candidates.push(rateMap[key2])
	}
	return pickBestRate(candidates.filter(Boolean))
}

export function approvedRateValue(rateRecord) {
	if (!rateRecord || rateRecord.status !== "Approved") return null
	if (rateRecord.rate === null || rateRecord.rate === undefined || rateRecord.rate === "") return null
	const num = Number(rateRecord.rate)
	return Number.isFinite(num) && num > 0 ? num : null
}

export function resolveRowRate(row = {}, rateMap = null) {
	if (rateMap && row.item && row.operation) {
		const rec = row.operation === "Cutting"
			? lookupCuttingRate(rateMap, row.item, row.uom)
			: lookupRate(rateMap, row.item, row.operation, row.uom || "Pcs")
		const approved = approvedRateValue(rec)
		if (approved !== null) return approved
		// If rateMap is provided and no approved rate exists, a live editable row has null rate
		return null
	}
	if (row.rate === null || row.rate === undefined || row.rate === "") return null
	const num = Number(row.rate)
	return Number.isFinite(num) && num > 0 ? num : null
}

export function getCuttingUomFactor(uom) {
	return String(uom || "Pcs").trim() === "Dozen" ? 1 / 12 : 1
}

export function getUomFactor(uom, lotMeta = null) {
	const u = String(uom || "Pcs").trim() || "Pcs"
	if (u === "Dozen") return 12
	if (u === "Set") {
		const n = Number(lotMeta?.set_part_count ?? lotMeta?.uom_factor)
		return Number.isFinite(n) && n >= 1 ? Math.trunc(n) : 1
	}
	return 1
}

export function resolveLotMeta(lotMap, lot, fallbackRow = null) {
	const lotName = String(lot ?? fallbackRow?.lot ?? "").trim()
	let found = null
	if (lotMap && lotName) {
		if (lotMap instanceof Map) {
			found = lotMap.get(lotName) || null
		} else if (Array.isArray(lotMap)) {
			found = lotMap.find((l) => l && (l.name === lotName || l.lot === lotName)) || null
		} else if (typeof lotMap === "object") {
			if (lotMap[lotName] && typeof lotMap[lotName] === "object") {
				found = lotMap[lotName]
			} else if (Array.isArray(lotMap.lots)) {
				found = lotMap.lots.find((l) => l && (l.name === lotName || l.lot === lotName)) || null
			}
		}
	}
	if (found) {
		if (found.set_part_count != null || found.uom_factor != null || !fallbackRow) {
			return found
		}
		return { ...fallbackRow, ...found }
	}
	return fallbackRow || null
}

export function computeRowAmount(row = {}, options = {}) {
	const qty = toNumber(row?.qty)
	const hasExplicitFactor = options?.uomFactor != null
	let factor = 1
	if (hasExplicitFactor) {
		factor = Number(options.uomFactor) || 1
	} else if (row?.operation === "Cutting") {
		factor = getCuttingUomFactor(row?.uom)
	} else {
		const lotMeta = resolveLotMeta(options?.lotMap, row?.lot, row)
		factor = getUomFactor(row?.uom, lotMeta)
	}
	const cutRec = (!hasExplicitFactor && options?.rate == null && options?.rateMap && row?.operation === "Cutting")
		? lookupCuttingRate(options.rateMap, row.item, row.uom)
		: null
	const rate = options?.rate != null
		? toNumber(options.rate)
		: options?.rateMap
			? (cutRec ? (approvedRateValue(cutRec) ?? 0) : (resolveRowRate(row, options.rateMap) ?? 0))
			: toNumber(row?.rate)
	const cuttingUom = String(cutRec?.uom || row?.uom || "Pcs").trim()
	if (!hasExplicitFactor && row?.operation === "Cutting" && cuttingUom === "Dozen") {
		return round2((rate / 12) * qty)
	}
	return round2(qty * factor * rate)
}

export function formatQtyByUom(rows = []) {
	const byUom = {}
	for (const row of rows || []) {
		if (!row) continue
		const q = toNumber(row?.qty)
		if (!q) continue
		const u = String(row?.uom || "Pcs").trim() || "Pcs"
		byUom[u] = round2((byUom[u] || 0) + q)
	}
	const parts = Object.entries(byUom).map(([uom, val]) => `${formatQty(val)} ${uom}`)
	return parts.length ? parts.join(" · ") : "0"
}

export function computeWorkDetailsTotals(rows = [], rateMap = null, lotMap = null) {
	let qtySum = 0
	let rateSum = 0
	let amountSum = 0
	for (const r of rows || []) {
		if (!r) continue
		const qty = toNumber(r.qty)
		const isCutting = r.operation === "Cutting"
		const cutRec = (rateMap && isCutting) ? lookupCuttingRate(rateMap, r.item, r.uom) : null
		const rate = rateMap
			? (isCutting
				? (approvedRateValue(cutRec) ?? 0)
				: (approvedRateValue(lookupRate(rateMap, r.item, r.operation, r.uom || "Pcs")) ?? 0))
			: toNumber(r.rate)
		let rowAmt = 0
		if (!rateMap && r.amount != null && r.amount !== "" && toNumber(r.rate) === rate && r.uom_factor != null) {
			rowAmt = toNumber(r.amount)
		} else if (isCutting) {
			const cutUom = String((rateMap ? cutRec?.uom : null) || r.uom || "Pcs").trim()
			rowAmt = cutUom === "Dozen" ? round2((rate / 12) * qty) : round2(rate * qty)
		} else {
			const factor = getUomFactor(r.uom, resolveLotMeta(lotMap, r.lot, r))
			rowAmt = round2(qty * factor * rate)
		}
		qtySum += qty
		rateSum += rate
		amountSum += rowAmt
	}
	return {
		count: (rows || []).length,
		qty: round2(qtySum),
		excessQty: 0,
		totalQty: round2(qtySum),
		rate: round2(rateSum),
		amount: round2(amountSum),
		qtyByUom: formatQtyByUom(rows) || "0",
	}
}

export function opsLabel(ops = []) {
	const list = [...new Set((Array.isArray(ops) ? ops : []).filter(Boolean))]
	if (!list.length) return "—"
	return list.length > 2 ? `${list[0]} +${list.length - 1}` : list.join(", ")
}

export function sameWorkLine(a = {}, b = {}) {
	if (!a || !b) return false
	const aUom = String(a?.uom || "Pcs").trim() || "Pcs"
	const bUom = String(b?.uom || "Pcs").trim() || "Pcs"
	return Boolean(
		a.operation && a.lot && a.item
		&& a.operation === b.operation
		&& a.lot === b.lot
		&& a.item === b.item
		&& aUom === bUom,
	)
}

export function computeGrnRemaining(combinations = [], rows = [], currentIndex = -1, target = {}) {
	const lot = String(target.lot || "").trim()
	const item = String(target.item || "").trim()
	const operation = String(target.operation || "").trim()
	if (!lot || !item || !operation) {
		return { combo: null, grnQty: 0, usedOtherEntries: 0, usedInThisEntry: 0, remaining: 0, grnIds: [], overBy: 0 }
	}
	const combo = (combinations || []).find(
		(c) => c && c.lot === lot && c.item === item && c.operation === operation,
	) || null
	const usedInThisEntry = (rows || []).reduce((sum, r, idx) => {
		if (idx === currentIndex || !r) return sum
		if (r.lot === lot && r.item === item && r.operation === operation) {
			return sum + toNumber(r.qty)
		}
		return sum
	}, 0)
	if (!combo) {
		return {
			combo: null,
			grnQty: 0,
			usedOtherEntries: 0,
			usedInThisEntry: round2(usedInThisEntry),
			remaining: 0,
			grnIds: [],
			overBy: round2(toNumber(target.qty)),
		}
	}
	const grnQty = toNumber(combo.grn_qty)
	const usedOtherEntries = toNumber(combo.used_qty)
	const baseRemaining = combo.remaining_qty != null ? toNumber(combo.remaining_qty) : (grnQty - usedOtherEntries)
	const remaining = round2(baseRemaining - usedInThisEntry)
	const reqQty = toNumber(target.qty)
	const overBy = reqQty > remaining ? round2(reqQty - Math.max(remaining, 0)) : 0
	return {
		combo,
		grnQty: round2(grnQty),
		usedOtherEntries: round2(usedOtherEntries),
		usedInThisEntry: round2(usedInThisEntry),
		remaining,
		grnIds: Array.isArray(combo.grn_ids) ? combo.grn_ids : [],
		overBy,
	}
}

export function validateManualRow(
	row = {},
	index = -1,
	allRows = [],
	combinations = [],
	rateMapOrOptions = null,
	options = undefined,
) {
	let rateMap = null
	let opts = {}
	if (options !== undefined) {
		rateMap = rateMapOrOptions || null
		opts = options || {}
	} else if (
		rateMapOrOptions
		&& typeof rateMapOrOptions === "object"
		&& !(rateMapOrOptions instanceof Map)
		&& !Array.isArray(rateMapOrOptions)
		&& ("enforceGrn" in rateMapOrOptions || "lotMap" in rateMapOrOptions)
	) {
		opts = rateMapOrOptions
	} else {
		rateMap = rateMapOrOptions || null
	}
	const { enforceGrn = false } = opts

	const res = { issues: [], incomplete: null, info: null, dupOf: null, isQtyOver: false, rateRecord: null }
	const op = String(row?.operation || "").trim()
	const lot = String(row?.lot || "").trim()
	const item = String(row?.item || "").trim()
	const q = toNumber(row?.qty)
	const uom = String(row?.uom || "Pcs").trim() || "Pcs"

	if (!op && !lot && !item && q <= 0) {
		res.incomplete = "Empty row — fill it or delete it"
		return res
	}
	if (!op) { res.incomplete = "Select an operation"; return res }
	if (!lot) { res.incomplete = "Select a lot"; return res }

	if (rateMap && item && op) {
		res.rateRecord = lookupRate(rateMap, item, op, uom)
	}

	if (op === "Cutting") {
		if (q <= 0) res.incomplete = "Enter a quantity greater than 0"
		return res
	}
	if (enforceGrn && Array.isArray(combinations) && combinations.length > 0) {
		const lotHasOp = combinations.some((c) => c.lot === lot && c.operation === op)
		if (!item) {
			if (!lotHasOp) {
				res.issues.push({ cell: "lot", text: `Lot ${lot} — no GRN for this lot in ${op} yet`, short: `No GRN for this lot in ${op} yet` })
			} else {
				res.incomplete = "Select an item"
			}
			return res
		}
		const grnCheck = computeGrnRemaining(combinations, allRows, index, { lot, item, operation: op, qty: q })
		if (!grnCheck.combo) {
			res.issues.push({
				cell: "item",
				text: `${op} · Lot ${lot} · Item ${item} — no GRN for this lot and item in ${op} yet`,
				short: `No GRN for this lot and item in ${op} yet`,
			})
			return res
		}
		res.info = {
			grnIds: grnCheck.grnIds,
			remaining: grnCheck.remaining,
			grnQty: grnCheck.grnQty,
			productionDetail: grnCheck.combo.production_detail || "",
		}
		if (q > grnCheck.remaining) {
			const msg = `Only ${formatQty(Math.max(grnCheck.remaining, 0))} ${uom.toLowerCase()} remaining in GRN`
			res.issues.push({ cell: "qty", text: msg, short: msg })
			res.isQtyOver = true
		}
		if (q <= 0) res.incomplete = "Enter a quantity greater than 0"
	} else {
		if (!item) { res.incomplete = "Select an item"; return res }
		if (q <= 0) res.incomplete = "Enter a quantity greater than 0"
	}

	if (op && lot && item) {
		const dupIdx = (allRows || []).findIndex((o, j) => j !== index && sameWorkLine(o, row))
		if (dupIdx >= 0) res.dupOf = dupIdx
	}

	return res
}

export function collectUnapprovedRates(rows = [], rateMap = null) {
	if (!rateMap) return []
	const missing = new Map()
	for (const row of rows || []) {
		if (!row?.operation || !row?.item) continue
		const uom = String(row.uom || "Pcs").trim() || "Pcs"
		const rec = row.operation === "Cutting"
			? lookupCuttingRate(rateMap, row.item, row.uom)
			: lookupRate(rateMap, row.item, row.operation, uom)
		if (approvedRateValue(rec) !== null) continue
		const resolvedUom = rec?.uom || uom
		const label = resolvedUom !== "Pcs"
			? `${row.item} · ${row.operation} (${resolvedUom})`
			: `${row.item} · ${row.operation}`
		if (!missing.has(label)) missing.set(label, rec)
	}
	return [...missing.entries()].map(([label, rec]) => {
		if (rec?.status === "Pending") {
			const approverFirst = String(rec.approver || "manager").split(" ")[0]
			return `Rate for ${label} is waiting for ${approverFirst}'s approval`
		}
		if (rec?.status === "Rejected") {
			return `Rate for ${label} was rejected${rec.rejection_reason ? ` (${rec.rejection_reason})` : ""}`
		}
		if (rec?.status === "Expired") return `Rate for ${label} has expired`
		return `Rate for ${label} is not approved yet`
	})
}

export function validateManualDoc(doc = {}, combinations = [], rateMap = null, { enforceGrn = false } = {}) {
	const rows = Array.isArray(doc.work_details) ? doc.work_details : []
	const rowResults = rows.map((r, i) => validateManualRow(r, i, rows, combinations, rateMap, { enforceGrn }))
	const header = []
	if (!doc.employee) header.push("Select an employee")
	if (!doc.date) header.push("Select a date")
	if (!rows.length) header.push("Add at least one row")
	const badRows = rowResults.filter((x) => x.issues.length || x.incomplete).length
	const liveBad = rowResults.filter((x) => x.issues.length).length
	const rates = collectUnapprovedRates(rows, rateMap)
	return {
		header,
		rows: rowResults,
		badRows,
		liveBad,
		blocked: Boolean(header.length || badRows),
		rates,
	}
}

export function groupCuttingRows(rows = [], rateMap = null) {
	const enriched = (rows || []).map((row, idx) => {
		const rec = rateMap ? lookupCuttingRate(rateMap, row.item, row.uom) : (row.rate_info || null)
		const approved = approvedRateValue(rec)
		const rate = approved !== null ? approved : null
		const uom = String(rec?.uom || row.uom || "Pcs").trim() || "Pcs"
		const factor = getCuttingUomFactor(uom)
		const qty = toNumber(row.qty)
		const amount = rate !== null ? (uom === "Dozen" ? round2((rate / 12) * qty) : round2(rate * qty)) : null
		return { ...row, uom, uom_factor: factor, _idx: idx, rateRecord: rec, rate, amount }
	})

	const orderKey = (r) => `${r.employee || "ZZZ"}|${r.cutter || ""}`
	enriched.sort((a, b) =>
		orderKey(a).localeCompare(orderKey(b))
		|| String(a.lot || "").localeCompare(String(b.lot || ""))
		|| String(a.item || "").localeCompare(String(b.item || "")),
	)

	const groupsMap = new Map()
	for (const row of enriched) {
		const cutterKey = row.cutter || row.employee || "Unknown"
		if (!groupsMap.has(cutterKey)) {
			groupsMap.set(cutterKey, {
				cutter: cutterKey,
				employee: row.employee || "",
				employee_name: row.employee_name || "",
				linked: Boolean(row.employee),
				items: [],
			})
		}
		const group = groupsMap.get(cutterKey)
		if (!group.employee && row.employee) {
			group.employee = row.employee
			group.employee_name = row.employee_name || ""
			group.linked = true
		}
		group.items.push(row)
	}

	const groups = [...groupsMap.values()].map((g) => {
		const qtySum = round2(g.items.reduce((s, r) => s + toNumber(r.qty), 0))
		const rateSum = round2(g.items.reduce((s, r) => s + toNumber(r.rate), 0))
		const amountSum = round2(g.items.reduce((s, r) => s + toNumber(r.amount), 0))
		return {
			...g,
			qtySum,
			qtyByUom: formatQtyByUom(g.items),
			rateSum,
			amountSum,
		}
	})

	const grandQty = round2(enriched.reduce((s, r) => s + toNumber(r.qty), 0))
	const grandRateSum = round2(enriched.reduce((s, r) => s + toNumber(r.rate), 0))
	const grandAmount = round2(enriched.reduce((s, r) => s + toNumber(r.amount), 0))
	const unlinkedCutters = groups.filter((g) => !g.linked).map((g) => g.cutter)
	const missingRates = collectUnapprovedRates(
		enriched.map((r) => ({ item: r.item, operation: "Cutting", uom: r.uom })),
		rateMap,
	)

	return {
		rows: enriched,
		groups,
		cutterCount: groups.length,
		grandQty,
		grandQtyByUom: formatQtyByUom(enriched),
		grandRateSum,
		grandAmount,
		unlinkedCutters,
		missingRates,
	}
}

export function mergeUniqueRows(existing = [], incoming = []) {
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

export function classifyRateBulkSelection(rows = [], selectedNames = [], { canManage = false } = {}) {
	const selectedSet = selectedNames instanceof Set ? selectedNames : new Set(selectedNames || [])
	const selectedRows = (rows || []).filter((row) => row && selectedSet.has(row.name))
	if (!canManage) return { selectedRows, cancellableIds: [], deletableIds: [] }
	const cancellableIds = selectedRows
		.filter((row) => row.status === "Approved")
		.map((row) => row.name)
	const deletableIds = selectedRows.map((row) => row.name)
	return { selectedRows, cancellableIds, deletableIds }
}

export function classifyWorkEntryBulkSelection(
	rows = [],
	selectedNames = [],
	{ canSubmit = true, canCancel = true, canDelete = true } = {},
) {
	const selectedSet = selectedNames instanceof Set ? selectedNames : new Set(selectedNames || [])
	const selectedRows = (rows || []).filter((row) => row && selectedSet.has(row.name))
	const statusOf = (row) => workEntryStatusLabel(row)
	const submittableIds = canSubmit
		? selectedRows
				.filter(
					(row) =>
						statusOf(row) === "Draft" &&
						!(row.entry_type === "Cutting" && !String(row.employee || "").trim()),
				)
				.map((row) => row.name)
		: []
	const cancellableIds = canCancel
		? selectedRows.filter((row) => statusOf(row) === "Submitted").map((row) => row.name)
		: []
	const deletableIds = canDelete
		? selectedRows.filter((row) => statusOf(row) !== "Submitted").map((row) => row.name)
		: []
	return { selectedRows, submittableIds, cancellableIds, deletableIds }
}

/**
 * Builds print rows matching work_entry.html:
 * - Manual: 6 columns (Emp ID, Name, Operation, Advance, Total Qty, Total Value)
 * - Cutting-only: 5 columns omitting Advance (Emp ID, Name, Operation, Total Qty, Total Value)
 */
export function buildPrintRows(entries = []) {
	const list = (Array.isArray(entries) ? entries : [entries]).filter(Boolean)
	const isCuttingEntry = (e) => {
		if ((e.entry_type || "") === "Cutting") return true
		const details = e.work_details || e.details || e.items || []
		return details.length > 0 && details.every((d) => d.operation === "Cutting")
	}
	const showAdvance = list.some((e) => !isCuttingEntry(e))

	const rows = []
	for (const entry of list) {
		const isCut = isCuttingEntry(entry)
		const details = entry.work_details || entry.details || entry.items || []
		const ops = details.length
			? opsLabel(details.map((d) => d.operation))
			: (entry.operations_summary || entry.operations || (isCut ? "Cutting" : "—"))
		const totalQty = details.length
			? round2(details.reduce((s, d) => s + toNumber(d.qty), 0))
			: toNumber(entry.total_qty)
		const totalValue = details.length
			? round2(details.reduce((s, d) => s + (d.amount != null && Number(d.amount) > 0 ? toNumber(d.amount) : computeRowAmount(d)), 0))
			: toNumber(entry.total_amount)
		const advance = isCut ? 0 : Math.max(0, round2(toNumber(entry.advance)))
		rows.push({
			entryId: entry.name || "",
			empId: entry.employee || "—",
			name: entry.employee_name || entry.employee || "—",
			operation: ops,
			isCut,
			advance,
			totalQty,
			totalValue,
		})
	}

	const totalAdvance = round2(rows.reduce((s, r) => s + (r.isCut ? 0 : r.advance), 0))
	const totalQty = round2(rows.reduce((s, r) => s + r.totalQty, 0))
	const totalValue = round2(rows.reduce((s, r) => s + r.totalValue, 0))
	return {
		rows,
		showAdvance,
		columns: showAdvance
			? ["Emp ID", "Name", "Operation", "Advance", "Total Qty", "Total Value"]
			: ["Emp ID", "Name", "Operation", "Total Qty", "Total Value"],
		totalAdvance,
		totalQty,
		totalValue,
	}
}

function escapeHtml(text) {
	return String(text ?? "")
		.replaceAll("&", "&amp;")
		.replaceAll("<", "&lt;")
		.replaceAll(">", "&gt;")
		.replaceAll('"', "&quot;")
		.replaceAll("'", "&#39;")
}

/**
 * Legacy helper kept for backward-compatible unit tests & fallback printing.
 */
export function buildWorkEntryPrintHtml(entries = []) {
	const list = (Array.isArray(entries) ? entries : [entries]).filter(Boolean)
	const { rows, showAdvance, columns, totalAdvance, totalQty, totalValue } = buildPrintRows(list)

	const headerTitle = list.length === 1
		? `${list[0].name || "Work Entry"} (${list[0].entry_type || "Manual"})`
		: `Work Entries (${list.length})`
	const subtitle = list.length === 1
		? [list[0].unit || list[0].branch, list[0].date || list[0].posting_date, workEntryStatusLabel(list[0])].filter(Boolean).join(" · ")
		: `Printed on ${todayIso()}`

	const bodyHtml = rows.map((row) => {
		const cells = [
			`<td><strong>${escapeHtml(row.empId)}</strong></td>`,
			`<td>${escapeHtml(row.name)}</td>`,
			`<td>${escapeHtml(row.operation)}</td>`,
		]
		if (showAdvance) {
			cells.push(`<td class="num">${row.isCut ? "—" : escapeHtml(formatCurrency(row.advance))}</td>`)
		}
		cells.push(`<td class="num">${escapeHtml(formatQty(row.totalQty))}</td>`)
		cells.push(`<td class="num"><strong>${escapeHtml(formatCurrency(row.totalValue))}</strong></td>`)
		return `<tr>${cells.join("")}</tr>`
	}).join("")

	return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>${escapeHtml(headerTitle)}</title>
<style>
	body { font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #1f1e1b; margin: 24px; font-size: 13px; }
	header { display: flex; justify-content: space-between; align-items: baseline; border-bottom: 2px solid #1f1e1b; padding-bottom: 10px; margin-bottom: 16px; }
	h1 { margin: 0; font-size: 18px; }
	.meta { color: #6e6a5f; font-size: 12px; }
	table { width: 100%; border-collapse: collapse; }
	th, td { border: 1px solid #d6d2c6; padding: 8px 10px; text-align: left; }
	th { background: #f4f2ec; font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: #57534a; }
	th.num, td.num { text-align: right; font-variant-numeric: tabular-nums; }
	@media print { body { margin: 12mm; } }
</style>
</head>
<body>
<header>
	<h1>${escapeHtml(headerTitle)}</h1>
	<span class="meta">${escapeHtml(subtitle)}</span>
</header>
<table>
	<thead>
		<tr>${columns.map((label, idx) => `<th class="${idx >= 3 ? "num" : ""}">${escapeHtml(label)}</th>`).join("")}</tr>
	</thead>
	<tbody>${bodyHtml || `<tr><td colspan="${columns.length}" style="text-align:center;color:#6e6a5f;">No rows</td></tr>`}</tbody>
</table>
</body>
</html>`
}

export function openPrintWindow(html) {
	if (typeof window === "undefined") return false
	const win = window.open("", "_blank", "width=920,height=680")
	if (!win) return false
	win.opener = null
	win.document.open()
	win.document.write(html)
	win.document.close()
	win.focus()
	setTimeout(() => {
		try { win.print() } catch { /* user cancelled or blocked */ }
	}, 150)
	return true
}

const WE_NAV_STORAGE_PREFIX = "essdee:work-entry:nav:"

export function saveWorkEntryNavSequence(scope = "", rows = []) {
	if (typeof window === "undefined" || !window.sessionStorage) return
	const key = `${WE_NAV_STORAGE_PREFIX}${scope || "default"}`
	const items = (Array.isArray(rows) ? rows : [])
		.filter((r) => r?.name)
		.map((r) => ({
			name: String(r.name),
			entry_type: r.entry_type || "Manual",
			status: workEntryStatusLabel(r),
		}))
	try {
		window.sessionStorage.setItem(key, JSON.stringify(items))
	} catch { /* ignore storage quota errors */ }
}

export function readWorkEntryNavSequence(scope = "") {
	if (typeof window === "undefined" || !window.sessionStorage) return []
	const key = `${WE_NAV_STORAGE_PREFIX}${scope || "default"}`
	try {
		const raw = window.sessionStorage.getItem(key)
		const parsed = raw ? JSON.parse(raw) : []
		return Array.isArray(parsed) ? parsed.filter((r) => r?.name) : []
	} catch {
		return []
	}
}

export function findAdjacentEntry(sequence = [], currentName = "") {
	const name = String(currentName || "").trim()
	if (!name || !Array.isArray(sequence) || !sequence.length) {
		return { previous: null, next: null, index: -1 }
	}
	const index = sequence.findIndex((item) => item?.name === name)
	if (index < 0) return { previous: null, next: null, index: -1 }
	return {
		previous: index > 0 ? sequence[index - 1] : null,
		next: index < sequence.length - 1 ? sequence[index + 1] : null,
		index,
	}
}

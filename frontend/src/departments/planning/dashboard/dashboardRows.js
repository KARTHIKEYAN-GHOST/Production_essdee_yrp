import { csvText, formatQuantity, plural } from "./dashboardFormat.js"

export const NO_WORK_ORDER = "No Work Order yet"
export const PO_CREATED = "PO Created"
export const MATERIAL_RECEIVED = "Yarn / Fabric Received"
export const FABRIC_NOT_RECEIVED = "Fabric not received"
export const WAITING_FOR_CUTTING = "Waiting for cutting"
export const IN_CUTTING = "In cutting"
export const WAITING_FOR_SEWING = "Waiting for sewing"
export const READY_FOR_PACKING = "Ready for packing"
export const NO_DC_GRN_STATUSES = new Set([NO_WORK_ORDER, FABRIC_NOT_RECEIVED, WAITING_FOR_CUTTING, IN_CUTTING, WAITING_FOR_SEWING, READY_FOR_PACKING])
export const LOT_NOT_LINKED = "Lot not linked"
export const LOT_NOT_LINKED_PO_CREATED = "Lot not linked, PO created"
export const LOTS_CLOSED = "Lots closed, PPO open"
export const TA_NOT_CREATED = "T&A Not Created"
/** Statuses of an Open PPO shown without a lot row, with their status card caption. */
export const PPO_ONLY_CAPTIONS = {
	[LOT_NOT_LINKED]: "open PPOs with no lot",
	[LOT_NOT_LINKED_PO_CREATED]: "open PPOs with a PO but no lot",
	[LOTS_CLOSED]: "open PPOs whose lots are all closed",
}
export const LADDER_TONE = {
	[LOT_NOT_LINKED]: "red", [LOT_NOT_LINKED_PO_CREATED]: "red", [LOTS_CLOSED]: "red", [TA_NOT_CREATED]: "red", [PO_CREATED]: "amber", "Yarn / Fabric Received": "blue",
	"Fabric not received": "amber", "Waiting for cutting": "amber", "In cutting": "amber",
	"Waiting for sewing": "blue", "In sewing": "blue", "Ready for packing": "blue",
	"Packing in progress": "amber", Dispatched: "green",
}
export const TA_STATUS_TONE = {
	"On Time": "green",
	Delayed: "red",
	[TA_NOT_CREATED]: "red",
	Completed: "green",
	"In Progress": "blue",
}
const TA_STATUS_RANK = { [TA_NOT_CREATED]: 0, Delayed: 1, "In Progress": 2, Frozen: 3, Completed: 4, "On Time": 5 }
export const SUMMED_FIELDS = ["ppo_qty", "qty", "cut", "stitch", "packed", "dispatch", "balance"]
export const DASHBOARD_FILTERS = ["ppo", "lot", "item", "product_category", "location", "status"]

const sum = (rows, pick) => rows.reduce((total, row) => total + (Number(pick(row)) || 0), 0)
const isOpen = (row) => row.status !== "Dispatched"
/** Display order: ladder bottom to top by the server's `status_rank`, No Work Order yet last. */
const displayRank = (status, rank) => (status === NO_WORK_ORDER ? Infinity : rank ?? 0)

/** Pill tone; statuses outside the ladder are fabric process names. */
export function statusTone(status) {
	return LADDER_TONE[status] || (status === NO_WORK_ORDER ? "neutral" : "process")
}

/** Pill tone for the PPO-only T&A Status column. */
export function taStatusTone(status) {
	return TA_STATUS_TONE[status] || "neutral"
}

const UNLINKED_PPO_STATUSES = new Set([LOT_NOT_LINKED, LOT_NOT_LINKED_PO_CREATED])
const BALANCE_STATUSES = new Set(["Packing in progress", "Dispatched"])

/** True when the active Status filter selects only unlinked PPO statuses (Lot not linked / PO created). */
export function isPpoOnlyStatusFilter(statuses = []) {
	return statuses.length > 0 && statuses.every((status) => UNLINKED_PPO_STATUSES.has(status))
}

/** True when the active Status filter selects only PO Created. */
export function isPoCreatedStatusFilter(statuses = []) {
	return statuses.length === 1 && statuses[0] === PO_CREATED
}

/** T&A Status and Last Resc Date are shown as separate columns across all dashboard filters and Home. */
export function isSplitTaStatusFilter() {
	return true
}

/** True only when the Balance column should be shown (Packing in progress and Dispatched). */
export function showBalanceColumn(statuses = []) {
	return statuses.length > 0 && statuses.every((status) => BALANCE_STATUSES.has(status))
}

const CUTTING_STAGE_STATUSES = new Set([IN_CUTTING, WAITING_FOR_SEWING])

/** True when Cutting Start Date and Cutting End Date replace Last DC / Last GRN (In cutting, alone or with Waiting for sewing). */
export function showCuttingDatesColumn(statuses = []) {
	return statuses.length > 0 && statuses.includes(IN_CUTTING) && statuses.every((status) => CUTTING_STAGE_STATUSES.has(status))
}
const SEWING_STAGE_STATUSES = new Set(["In sewing", "Ready for packing"])
const PACKING_STAGE_STATUSES = new Set(["Packing in progress"])
const FULL_STAGE_STATUSES = new Set(["Dispatched", TA_NOT_CREATED, ...Object.keys(PPO_ONLY_CAPTIONS)])
const NON_PROCESS_STATUSES = new Set([
	NO_WORK_ORDER,
	PO_CREATED,
	MATERIAL_RECEIVED,
	FABRIC_NOT_RECEIVED,
	TA_NOT_CREATED,
	...Object.keys(PPO_ONLY_CAPTIONS),
])

/** True when every selected status is a production process stage (fabric processes, cutting, sewing, packing, dispatched). */
export function isProcessStatusFilter(statuses = []) {
	return statuses.length > 0 && statuses.every((status) => !NON_PROCESS_STATUSES.has(status))
}

/** True when the Previous Stage column should be shown; omits Knitting when no row has a prior Work Order. */
export function showPreviousStageColumn(statuses = [], rows = []) {
	if (!isProcessStatusFilter(statuses)) return false
	if (statuses.length === 1 && statuses[0] === "Knitting" && !rows.some((row) => row.previous_stage)) return false
	return true
}

/** True when every selected status is a production process that tracks Total Delivered / Total Received. */
export function isProcessTotalsFilter(statuses = []) {
	return isProcessStatusFilter(statuses) && !statuses.every((status) => status === WAITING_FOR_CUTTING)
}

function stageLevel(status) {
	if (CUTTING_STAGE_STATUSES.has(status)) return 1
	if (SEWING_STAGE_STATUSES.has(status)) return 2
	if (PACKING_STAGE_STATUSES.has(status)) return 3
	if (FULL_STAGE_STATUSES.has(status)) return 4
	return 0
}

/** Table column layout for the active Status filter; drops guaranteed-zero downstream columns and surfaces relevant docs. */
export function dashboardTableMode(statuses = []) {
	if (!statuses.length) return "default"
	if (isPpoOnlyStatusFilter(statuses)) return "ppo-only"
	if (isPoCreatedStatusFilter(statuses)) return "po-created"
	const maxLevel = Math.max(...statuses.map(stageLevel))
	if (maxLevel === 0) return "pre-cutting"
	if (maxLevel === 1) return "cutting"
	if (maxLevel === 2) return "sewing"
	if (maxLevel === 3) return "packing"
	return "default"
}

/** `{ status, status_rank, pieces }` a lot counts under (Cut pieces, else Lot Qty): its status, plus its PO Created share while still on PO. */
export function rowBuckets(row) {
	const pieces = Number(row.cut) || Number(row.qty) || 0
	const own = { status: row.status, status_rank: row.status_rank, pieces }
	const split = row.purchase_split
	return split ? [split, { ...own, pieces: Math.max((Number(pieces) || 0) - split.pieces, 0) }] : [own]
}

/** A PPO row without a lot (ungrouped, or a PPO group with no lot rows). */
export const isPpoOnlyRow = (row) => row.status in PPO_ONLY_CAPTIONS && !(row.isGroup ? row.lotCount : row.lot)

const rowStatuses = (row) => rowBuckets(row).map((bucket) => bucket.status)
const rowFilterStatuses = (row) => (row.ta_not_created ? [...rowStatuses(row), TA_NOT_CREATED] : rowStatuses(row))
const taRowPieces = (row) => (row.lot ? Number(row.cut) || Number(row.qty) || 0 : Number(row.ppo_qty) || 0)

function taMixLabel(lotCount, ppoCount) {
	const parts = []
	if (lotCount) parts.push(plural(lotCount, "lot"))
	if (ppoCount) parts.push(plural(ppoCount, "PPO"))
	return parts.join(" + ")
}

function taCaption(lotCount, ppoCount, pieces) {
	const mix = taMixLabel(lotCount, ppoCount)
	return lotCount || pieces ? `${mix} · ${formatQuantity(pieces)} pcs` : mix
}

function taInsertIndex(statuses) {
	let index = 0
	statuses.forEach((status, position) => {
		if (status in PPO_ONLY_CAPTIONS) index = position + 1
	})
	return index
}

/** Distinct statuses of `rows` in display order; a status ranks by its lowest row. */
export function orderStatuses(rows) {
	const ranks = new Map()
	rows.flatMap(rowBuckets).forEach(({ status, status_rank }) => ranks.set(status, Math.min(ranks.get(status) ?? Infinity, status_rank ?? 0)))
	return [...ranks.keys()].sort((a, b) => displayRank(a, ranks.get(a)) - displayRank(b, ranks.get(b)) || a.localeCompare(b))
}

function orderFilterStatuses(rows) {
	const ordered = orderStatuses(rows)
	if (!rows.some((row) => row.ta_not_created)) return ordered
	const insertAt = taInsertIndex(ordered)
	return [...ordered.slice(0, insertAt), TA_NOT_CREATED, ...ordered.slice(insertAt)]
}

export function emptyDashboardFilters() {
	return { ppo: [], lot: [], item: [], product_category: [], location: [], status: [] }
}

export function hasDashboardFilter(filters) {
	return DASHBOARD_FILTERS.some((kind) => filters[kind]?.length)
}

/** Rows matching every filter except `except`, so each filter's options narrow to the others. */
export function filterDashboardRows(rows, filters, except = null) {
	const values = (kind, row) => (kind === "status" ? rowFilterStatuses(row) : [row[kind]])
	const keep = (kind, row) => kind === except || !filters[kind]?.length || values(kind, row).some((value) => filters[kind].includes(value))
	return rows.filter((row) => DASHBOARD_FILTERS.every((kind) => keep(kind, row)))
}

/** `{ value, hint }` options of one filter from the rows matching the other filters. */
export function dashboardOptions(rows, filters, kind, ppos = {}) {
	const matching = filterDashboardRows(rows, filters, kind)
	if (kind === "lot") return matching.filter((row) => row.lot).map((row) => ({ value: row.lot, hint: row.item || "" }))
	const counts = new Map()
	matching.flatMap((row) => (kind === "status" ? rowFilterStatuses(row) : [row[kind]])).filter(Boolean).forEach((value) => counts.set(value, (counts.get(value) || 0) + 1))
	const statuses = kind === "status" ? orderFilterStatuses(matching) : null
	const entries = [...counts.entries()].sort((a, b) => (statuses ? statuses.indexOf(a[0]) - statuses.indexOf(b[0]) : String(a[0]).localeCompare(String(b[0]), undefined, { numeric: true })))
	if (kind === "ppo") return entries.map(([value]) => ({ value, hint: `${ppos[value]?.item_name || ppos[value]?.item || ""} · ${ppoLotHint(matching, value)}` }))
	const taRows = kind === "status" ? matching.filter((row) => row.ta_not_created) : []
	const taLotCount = taRows.filter((row) => row.lot).length
	const taHint = taMixLabel(taLotCount, taRows.length - taLotCount)
	return entries.map(([value, count]) => ({ value, hint: value === TA_NOT_CREATED ? taHint : plural(count, value in PPO_ONLY_CAPTIONS ? "PPO" : "lot") }))
}

function ppoLotHint(rows, ppo) {
	const count = rows.filter((row) => row.ppo === ppo && row.lot).length
	return count ? plural(count, "lot") : rows.find((row) => row.ppo === ppo)?.status
}

/** {PPO: {ppoQty, lotQty}} of `rows`, each PPO's share summed over its lots in `rows`. */
function byPpo(rows) {
	const groups = new Map()
	rows.forEach((row) => {
		const group = groups.get(row.ppo) || { ppoQty: 0, lotQty: 0 }
		group.ppoQty += Number(row.ppo_qty) || 0
		group.lotQty += Number(row.qty) || 0
		groups.set(row.ppo, group)
	})
	return groups
}

/** Card figures summed over `rows`; Not Planned is PPO Qty − Lot Qty per PPO, floored at 0, with the PPOs over plan listed. */
export function quantityTotals(rows, cutField = "cut") {
	const groups = [...byPpo(rows).entries()]
	return {
		ppoQty: sum(rows, (row) => row.ppo_qty),
		lotQty: sum(rows, (row) => row.qty),
		notPlanned: groups.reduce((total, [, group]) => total + Math.max(group.ppoQty - group.lotQty, 0), 0),
		overPlanned: groups.filter(([, group]) => group.lotQty - group.ppoQty >= 1).map(([name, group]) => ({ name, over: group.lotQty - group.ppoQty })),
		cut: sum(rows, (row) => row[cutField]),
		dispatched: sum(rows, (row) => row.dispatch),
		moved: sum(rows, (row) => row.to_alternative),
		balance: sum(rows, (row) => row.balance),
		setLots: rows.filter((row) => row.is_set).length,
	}
}

/** PPOs among `names` the cards cannot convert to pieces, and those converted other than by their Packing Combo. */
export function ppoConversions(names, ppos = {}) {
	const known = names.map((name) => ({ name, ...(ppos[name] || {}) }))
	return {
		withoutPieces: known.filter((ppo) => ppo.pieces == null).map((ppo) => ({ name: ppo.name, boxes: Number(ppo.boxes) || 0 })),
		inferred: known.filter((ppo) => ppo.pieces != null && ppo.conversion && ppo.conversion !== "packing combo")
			.map((ppo) => ({ name: ppo.name, boxes: Number(ppo.boxes) || 0, pieces: ppo.pieces, conversion: ppo.conversion })),
	}
}

/** Tile figures over the lot rows the table shows; `tableRows` adds the lot-less PPO rows. */
export function dashboardTotals(data, filters) {
	const tableRows = filterDashboardRows(data.lots || [], filters)
	const rows = tableRows.filter((row) => row.lot)
	const lots = rows.filter((row) => row.has_work_order)
	const open = lots.filter(isOpen)
	const ppoNames = [...new Set(rows.map((row) => row.ppo))]
	return {
		tableRows, rows, lots, open, ppoNames,
		allPpoCount: Object.keys(data.ppos || {}).length,
		ppoCount: ppoNames.length,
		ppoWithWorkOrders: new Set(lots.map((row) => row.ppo)).size,
		...ppoConversions(ppoNames, data.ppos),
		...quantityTotals(rows),
		late: open.filter((row) => row.delivery && row.delivery < data.as_of),
		notStarted: rows.filter((row) => !row.has_work_order),
	}
}

/** One card per status present: lot count and Σ total pcs (Lot pcs for lots with no Work Order); a lot still on PO adds its PO Created share, and T&A Not Created is an overlapping view of open lots and lot-less PPOs without a T&A. */
export function statusCards(rows) {
	const buckets = rows.flatMap(rowBuckets)
	const cards = orderStatuses(rows).map((status) => {
		const matching = buckets.filter((bucket) => bucket.status === status)
		return { status, isNoWorkOrder: status === NO_WORK_ORDER, ppoCaption: PPO_ONLY_CAPTIONS[status], count: matching.length, pieces: sum(matching, (bucket) => bucket.pieces) }
	})
	const taRows = rows.filter((row) => row.ta_not_created)
	if (!taRows.length) return cards
	const lotCount = taRows.filter((row) => row.lot).length
	const ppoCount = taRows.length - lotCount
	const pieces = sum(taRows, taRowPieces)
	const taCard = {
		status: TA_NOT_CREATED,
		isNoWorkOrder: false,
		lotCount,
		ppoCount,
		count: taRows.length,
		pieces,
		caption: taCaption(lotCount, ppoCount, pieces),
	}
	const insertAt = taInsertIndex(cards.map((card) => card.status))
	return [...cards.slice(0, insertAt), taCard, ...cards.slice(insertAt)]
}

function furthestBehind(lots) {
	const open = lots.filter(isOpen)
	if (!open.length) return lots[0]
	return open.reduce((behind, row) => ((row.status_rank ?? 0) < (behind.status_rank ?? 0) ? row : behind))
}

function docSortKey(doc) {
	if (!doc) return ""
	return `${doc.posting_date || ""}\t${doc.posting_time || ""}\t${doc.name || ""}`
}

function latestDocument(lots, field) {
	const docs = lots.map((row) => row[field]).filter(Boolean)
	if (!docs.length) return null
	return docs.reduce((best, doc) => (
		String(doc.posting_date || "").localeCompare(String(best.posting_date || "")) > 0
		|| (doc.posting_date === best.posting_date && String(doc.posting_time || "").localeCompare(String(best.posting_time || "")) > 0)
		|| (doc.posting_date === best.posting_date && (doc.posting_time || "") === (best.posting_time || "") && String(doc.name).localeCompare(String(best.name), undefined, { numeric: true }) > 0)
			? doc : best
	))
}

function groupedPreviousStage(behind, behindLots) {
	return behind?.previous_stage || behindLots.find((row) => row.previous_stage)?.previous_stage || null
}

function earliestDate(lots, field) {
	const dates = lots.map((row) => row[field]).filter(Boolean)
	if (!dates.length) return null
	return dates.reduce((best, date) => (String(date) < String(best) ? date : best))
}

function latestDate(lots, field) {
	const dates = lots.map((row) => row[field]).filter(Boolean)
	if (!dates.length) return null
	return dates.reduce((best, date) => (String(date) > String(best) ? date : best))
}

/** One row per PPO from the filtered lots: quantities summed, PPO Qty once, status = furthest-behind open lot. */
export function groupDashboardRows(rows) {
	const groups = new Map()
	rows.forEach((row) => groups.set(row.ppo, [...(groups.get(row.ppo) || []), row]))
	return [...groups.entries()].map(([ppo, lots]) => {
		const items = [...new Set(lots.map((row) => row.item))]
		const categories = [...new Set(lots.map((row) => row.product_category).filter(Boolean))]
		const mix = {}
		lots.flatMap(rowStatuses).forEach((name) => { mix[name] = (mix[name] || 0) + 1 })
		const behind = furthestBehind(lots)
		const { status, status_rank } = behind
		const behindLots = lots.filter((row) => row.status === status)
		const nullableFields = new Set(["ppo_qty", "balance"])
		const sums = Object.fromEntries(
			[...SUMMED_FIELDS, "to_alternative", "process_delivered", "process_received"].map((field) => [
				field,
				nullableFields.has(field) && lots.every((row) => row[field] == null) ? null : sum(lots, (row) => row[field]),
			]),
		)
		const uniqueUom = (field) => {
			const uoms = [...new Set(lots.map((row) => row[field]).filter(Boolean))]
			return uoms.length === 1 ? uoms[0] : null
		}
		const worstTa = lots.reduce(
			(best, row) => ((TA_STATUS_RANK[row.ta_status] ?? 99) < (TA_STATUS_RANK[best.ta_status] ?? 99) ? row : best),
			lots[0],
		)
		return {
			ppo, isGroup: true, lots, items, mix, status, status_rank, previous_stage: groupedPreviousStage(behind, behindLots), ...sums,
			process_delivered_uom: uniqueUom("process_delivered_uom"),
			process_received_uom: uniqueUom("process_received_uom"),
			is_set: lots.some((row) => row.is_set),
			lot: lots.map((row) => row.lot).filter(Boolean).join(", "),
			closed_lots: lots.map((row) => row.closed_lots).filter(Boolean).join(", ") || null,
			purchase_orders: [...new Map(lots.flatMap((row) => row.purchase_orders || []).map((order) => [order.name, order])).values()],
			last_dc: latestDocument(behindLots, "last_dc") || latestDocument(lots, "last_dc"),
			last_grn: latestDocument(behindLots, "last_grn") || latestDocument(lots, "last_grn"),
			po_last_grn: latestDocument(lots, "po_last_grn"),
			cutting_start_date: earliestDate(lots, "cutting_start_date"),
			cutting_end_date: latestDate(lots, "cutting_end_date"),
			delivery: worstTa?.delivery || lots[0]?.delivery || null,
			ta_name: worstTa?.ta_name || null,
			ta_status: worstTa?.ta_status || null,
			ta_last_action: worstTa?.ta_last_action || null,
			ta_last_rescheduled_date: worstTa?.ta_last_rescheduled_date || null,
			ta_last_actual_date: worstTa?.ta_last_actual_date || null,
			ta_expected_delivery: worstTa?.ta_expected_delivery || null,
			ta_expected_action: worstTa?.ta_expected_action || null,
			lotCount: lots.filter((row) => row.lot).length,
			item: items.length === 1 ? items[0] : `${items.length} items`,
			product_category: categories.length > 1 ? `${categories.length} categories` : categories[0] || null,
			statuses: orderStatuses(lots),
			otherStatuses: Object.keys(mix).length - 1,
			has_work_order: status !== NO_WORK_ORDER,
			breakdown: orderStatuses(lots).map((name) => `${name}: ${mix[name]}`).join("\n"),
		}
	})
}

const dateSortValue = (value) => value || ""

const SORT_VALUES = {
	ppo: (row) => row.ppo,
	lot: (row) => row.lotCount ?? row.lot,
	item: (row) => row.item,
	product_category: (row) => row.product_category,
	status: (row) => displayRank(row.status, row.status_rank),
	previous_stage: (row) => row.previous_stage || "",
	ppo_qty: (row, ppos = {}) => (isPpoOnlyRow(row) && row.ppo_qty == null ? ppos[row.ppo]?.pieces ?? ppos[row.ppo]?.boxes ?? row.ppo_qty : row.ppo_qty),
	qty: (row) => row.qty,
	cut: (row) => row.cut,
	stitch: (row) => row.stitch,
	packed: (row) => row.packed,
	dispatch: (row) => row.dispatch,
	balance: (row) => row.balance,
	process_delivered: (row) => Number(row.process_delivered) || 0,
	process_received: (row) => Number(row.process_received) || 0,
	purchase_orders: (row) => purchaseOrderNames(row),
	cutting_start_date: (row) => dateSortValue(row.cutting_start_date),
	cutting_end_date: (row) => dateSortValue(row.cutting_end_date),
	last_dc: (row) => docSortKey(row.last_dc),
	last_grn: (row) => docSortKey(row.last_grn),
	po_last_grn: (row) => docSortKey(row.po_last_grn),
	ta_status: (row) => TA_STATUS_RANK[row.ta_status] ?? 99,
	ta_expected_delivery: (row) => dateSortValue(row.ta_expected_delivery),
	ta_last_action: (row) => row.ta_last_action || "",
	ta_last_rescheduled_date: (row) => dateSortValue(row.ta_last_rescheduled_date),
	delivery: (row) => dateSortValue(row.delivery),
}

function compareValues(first, second) {
	if (typeof first === "number" && typeof second === "number") return first - second
	return String(first ?? "").localeCompare(String(second ?? ""), undefined, { numeric: true })
}

/** Sort by one column (`direction` 1 or -1), then PPO, then Lot. */
export function sortDashboardRows(rows, sort, ppos = {}) {
	const value = SORT_VALUES[sort.key] || SORT_VALUES.ppo
	return [...rows].sort((a, b) => compareValues(value(a, ppos), value(b, ppos)) * sort.direction
		|| compareValues(a.ppo, b.ppo) || compareValues(a.lot, b.lot))
}

export const purchaseOrderNames = (row) => (row.purchase_orders || []).map((order) => order.name).join(", ")

export function dashboardCsv(rows, grouped, ppos = {}, viewMode = false, options = {}) {
	const splitTaExpected = options.splitTaExpected ?? true
	const showBalance = options.showBalance ?? (viewMode === "packing")
	const dateHeaders = splitTaExpected ? ["PPO Delivery Date", "T&A Resc Date"] : ["PPO Delivery Date"]
	const dateValues = (row) => (
		splitTaExpected
			? [row.delivery || "", row.ta_expected_delivery || ""]
			: [row.delivery || ""]
	)
	const docDate = (doc) => doc?.posting_date || doc?.name || ""
	if (viewMode === true || viewMode === "ppo-only") {
		const { hideLot = false, lotLabel = null } = options
		const header = [
			"#", "PPO",
			...(hideLot ? [] : [lotLabel || (grouped ? "Lots" : "Lot")]),
			"Item", "Product Category", "Status", "PPO Qty", ...dateHeaders, "T&A Status",
		]
		const lines = rows.map((row, index) => [
			index + 1, row.ppo,
			...(hideLot ? [] : [row.lot || row.closed_lots || purchaseOrderNames(row)]),
			row.item, row.product_category || "", row.status,
			row.ppo_qty ?? ppos[row.ppo]?.pieces ?? ppos[row.ppo]?.boxes ?? "", ...dateValues(row), row.ta_status || "",
		])
		return csvText([header, ...lines])
	}
	if (viewMode === "po-created") {
		const header = [
			"#", "PPO", grouped ? "Lots" : "Lot", "Item", "Product Category", "Status",
			"PPO Qty", "Lot Qty", ...dateHeaders, "Purchase Order", "Last GRN Date", "T&A Status",
		]
		const lines = rows.map((row, index) => [
			index + 1, row.ppo, row.lot || row.closed_lots || purchaseOrderNames(row), row.item, row.product_category || "", row.status,
			row.ppo_qty ?? "", row.qty, ...dateValues(row), purchaseOrderNames(row), docDate(row.po_last_grn), row.ta_status || "",
		])
		return csvText([header, ...lines])
	}
	if (viewMode === "pre-cutting" || viewMode === "cutting" || viewMode === "sewing" || viewMode === "packing") {
		const { hideDc = false, hideGrn = false, showCuttingDates = false, showPreviousStage = false, showProcessTotals = false } = options
		const hasCut = viewMode === "cutting" || viewMode === "sewing" || viewMode === "packing"
		const hasStitch = viewMode === "sewing" || viewMode === "packing"
		const hasPacked = viewMode === "packing"
		const hasCuttingDates = viewMode === "cutting" && showCuttingDates
		const header = [
			"#", "PPO", grouped ? "Lots" : "Lot", "Item", "Product Category", "Status",
			...(showPreviousStage ? ["Previous Stage"] : []),
			"PPO Qty", "Lot Qty", ...dateHeaders,
			...(showProcessTotals ? ["Total Delivered", "Total Received"] : []),
			...(hasCut ? ["Cut Qty"] : []),
			...(hasStitch ? ["Stitching Qty"] : []),
			...(hasPacked ? ["Packed Qty", "Dispatched Qty", "Moved to alternative"] : []),
			...(showBalance ? ["Balance"] : []),
			...(hasCuttingDates ? ["Cutting Start Date", "Cutting End Date"] : []),
			...(hideDc ? [] : ["Last DC Date"]),
			...(hideGrn ? [] : ["Last GRN Date"]),
			"T&A Status",
		]
		const lines = rows.map((row, index) => [
			index + 1, row.ppo, row.lot || row.closed_lots || purchaseOrderNames(row), row.item, row.product_category || "", row.status,
			...(showPreviousStage ? [row.previous_stage || ""] : []),
			row.ppo_qty ?? "", row.qty, ...dateValues(row),
			...(showProcessTotals ? [row.process_delivered || 0, row.process_received || 0] : []),
			...(hasCut ? [row.cut] : []),
			...(hasStitch ? [row.stitch] : []),
			...(hasPacked ? [row.packed, row.dispatch, row.to_alternative || 0] : []),
			...(showBalance ? [row.balance ?? ""] : []),
			...(hasCuttingDates ? [row.cutting_start_date || "", row.cutting_end_date || ""] : []),
			...(hideDc ? [] : [docDate(row.last_dc)]),
			...(hideGrn ? [] : [docDate(row.last_grn)]),
			row.ta_status || "",
		])
		return csvText([header, ...lines])
	}
	const { showPreviousStage = false, showProcessTotals = false } = options
	const header = [
		"#", "PPO", grouped ? "Lots" : "Lot", "Item", "Product Category", "Status",
		...(showPreviousStage ? ["Previous Stage"] : []),
		"PPO Qty", "Lot Qty", ...dateHeaders,
		...(showProcessTotals ? ["Total Delivered", "Total Received"] : []),
		"Cut Qty", "Stitching Qty", "Packed Qty", "Dispatched Qty", "Moved to alternative",
		...(showBalance ? ["Balance"] : []),
		"T&A Status",
	]
	const lines = rows.map((row, index) => [
		index + 1, row.ppo, row.lot || row.closed_lots || purchaseOrderNames(row), row.item, row.product_category || "", row.status,
		...(showPreviousStage ? [row.previous_stage || ""] : []),
		row.ppo_qty ?? "", row.qty, ...dateValues(row),
		...(showProcessTotals ? [row.process_delivered || 0, row.process_received || 0] : []),
		row.cut, row.stitch, row.packed, row.dispatch, row.to_alternative || 0,
		...(showBalance ? [row.balance ?? ""] : []),
		row.ta_status || "",
	])
	return csvText([header, ...lines])
}

const lotNames = (rows) => rows.map((row) => row.lot)

/** PPO Tracking filters a Dashboard tile opens with. */
export function tileDrill(key, totals) {
	const drills = {
		ppos: { ppo: totals.ppoNames },
		lots: { lot: lotNames(totals.open) },
		ppoQty: { ppo: totals.ppoNames },
		lotQty: { ppo: totals.ppoNames },
		notPlanned: { ppo: totals.ppoNames },
		cut: { lot: lotNames(totals.lots.filter((row) => row.cut)), dispatched: true },
		dispatched: { lot: lotNames(totals.lots.filter((row) => row.dispatch)), dispatched: true },
		balance: { lot: lotNames(totals.lots.filter((row) => row.balance)), dispatched: true },
		late: { lot: lotNames(totals.late) },
	}
	const drill = drills[key] || {}
	return { ppo: drill.ppo || [], lot: drill.lot || [], dispatched: Boolean(drill.dispatched) }
}

/** PPO Tracking filters of a PPO link (`withLot` false) or Lot link in the table. */
export function rowDrill(row, withLot) {
	return { ppo: [row.ppo], lot: withLot ? [row.lot] : [], dispatched: row.status === "Dispatched" }
}

/** Plain left-click drills into PPO Tracking; Ctrl/Cmd/Shift/Alt or non-primary clicks let the PPO link open directly. */
export function shouldDrillPpoClick(event) {
	if (!event) return true
	return !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey && (event.button ?? 0) === 0
}

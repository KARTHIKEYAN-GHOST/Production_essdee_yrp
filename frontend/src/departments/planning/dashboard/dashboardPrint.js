import { escapeHtml } from "../../../components/reports/printElement.js"
import { formatDisplayDate } from "../../../utils/dateFormat.js"
import { formatQuantity, plural } from "./dashboardFormat.js"
import { LOTS_CLOSED, isPpoOnlyRow } from "./dashboardRows.js"

export const MANDATORY_PRINT_COLUMNS = new Set(["ppo", "lot", "item"])
export const PRINT_COLUMNS_STORAGE_PREFIX = "essdee-planning-dashboard-print-columns:"

const NUMERIC_PRINT_COLUMNS = new Set([
	"ppo_qty",
	"process_delivered",
	"process_received",
	"cut",
	"stitch",
	"dispatch",
	"balance",
])

const FILTER_LABELS = {
	ppo: "PPO",
	lot: "Lot",
	item: "Item",
	product_category: "Category",
	location: "Location",
	status: "Status",
}

const PRINT_STYLES = `
* { box-sizing: border-box; }
html, body {
	margin: 0;
	padding: 0;
	background: #ffffff;
	color: #0f172a;
	font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
	font-size: 10.5px;
	line-height: 1.35;
	-webkit-print-color-adjust: exact;
	print-color-adjust: exact;
}
.pd-print { width: 100%; }
.pd-print__header {
	display: flex;
	justify-content: space-between;
	align-items: flex-end;
	gap: 16px;
	padding-bottom: 8px;
	margin-bottom: 10px;
	border-bottom: 2px solid #1e293b;
}
.pd-print__title { margin: 0; font-size: 16px; font-weight: 700; letter-spacing: -0.01em; color: #0f172a; }
.pd-print__meta { margin: 3px 0 0; font-size: 10px; color: #475569; }
.pd-print__stamp { text-align: right; font-size: 9.5px; color: #475569; white-space: nowrap; }
.pd-print__stamp strong { display: block; color: #0f172a; font-size: 10px; }
.pd-print__filters {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 5px 8px;
	margin: 0 0 10px;
	padding: 6px 8px;
	font-size: 9.5px;
	color: #334155;
	background: #f8fafc;
	border: 1px solid #cbd5e1;
	border-radius: 4px;
}
.pd-print__filters-label { font-weight: 700; color: #0f172a; text-transform: uppercase; letter-spacing: .04em; font-size: 9px; }
.pd-print__filter-chip {
	display: inline-block;
	padding: 2px 6px;
	background: #ffffff;
	border: 1px solid #cbd5e1;
	border-radius: 3px;
	color: #1e293b;
}
.pd-print__filter-chip b { font-weight: 700; color: #0f172a; }
.pd-print__table {
	width: 100%;
	border-collapse: collapse;
	font-variant-numeric: tabular-nums;
}
.pd-print__table thead { display: table-header-group; }
.pd-print__table th {
	padding: 6px 7px;
	text-align: left;
	font-size: 9px;
	font-weight: 700;
	letter-spacing: .04em;
	text-transform: uppercase;
	color: #1e293b;
	background: #eef2f6;
	border: 1px solid #cbd5e1;
	border-bottom: 1.5px solid #64748b;
	vertical-align: bottom;
	white-space: nowrap;
}
.pd-print__table td {
	padding: 5.5px 7px;
	text-align: left;
	border: 1px solid #dbe2ea;
	vertical-align: top;
	overflow-wrap: break-word;
}
.pd-print__table tbody tr {
	break-inside: avoid;
	page-break-inside: avoid;
}
.pd-print__table tbody tr:nth-child(even) td { background: #f8fafc; }
.pd-print__table th.is-index, .pd-print__table td.is-index {
	width: 26px;
	text-align: right;
	color: #64748b;
	white-space: nowrap;
}
.pd-print__table th.is-number, .pd-print__table td.is-number { text-align: right; }
.pd-print__table td.is-nowrap, .pd-print__table th.is-nowrap { white-space: nowrap; }
.pd-print__table td.is-strong { font-weight: 600; color: #0f172a; }
.pd-print__table td.is-item { min-width: 120px; }
.pd-print__table td.is-negative { color: #b91c1c; font-weight: 700; }
.pd-print__table td.is-muted { color: #94a3b8; }
.pd-print__table tr.is-total td {
	font-weight: 700;
	color: #0f172a;
	background: #eef2f6 !important;
	border-top: 1.5px solid #64748b;
	border-bottom: 1.5px solid #64748b;
}
.pd-print__line { display: block; }
.pd-print__sub { display: block; margin-top: 2px; font-size: 8.5px; font-weight: 500; color: #64748b; }
.pd-print__empty { padding: 18px; text-align: center !important; color: #64748b; }

.pd-print--compact .pd-print__table th { padding: 5px 5px; font-size: 8.5px; }
.pd-print--compact .pd-print__table td { padding: 4.5px 5px; font-size: 9.5px; }
.pd-print--dense .pd-print__table th { padding: 4px 4px; font-size: 8px; }
.pd-print--dense .pd-print__table td { padding: 3.5px 4px; font-size: 8.5px; }
.pd-print--dense .pd-print__sub { font-size: 7.5px; }
`

export function isMandatoryPrintColumn(key) {
	return MANDATORY_PRINT_COLUMNS.has(key)
}

export function printColumnStorageKey(userId) {
	const id = String(userId || "").trim() || "default"
	return `${PRINT_COLUMNS_STORAGE_PREFIX}${id}`
}

/** Loads saved `{ [columnKey]: boolean }` print preferences for `userId`; returns `{}` if unavailable. */
export function loadPrintColumnPreferences(userId, storage = globalThis.localStorage) {
	try {
		const raw = storage?.getItem(printColumnStorageKey(userId))
		if (!raw) return {}
		const parsed = JSON.parse(raw)
		if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {}
		const clean = {}
		for (const [key, value] of Object.entries(parsed)) {
			if (typeof value === "boolean") clean[key] = value
		}
		return clean
	} catch {
		return {}
	}
}

/**
 * Merges the current view's column selections into `userId`'s saved preferences so choices for
 * columns hidden under other status filters are preserved.
 */
export function savePrintColumnPreferences(userId, columns, selectedKeys, storage = globalThis.localStorage) {
	const selected = new Set(selectedKeys || [])
	const merged = { ...loadPrintColumnPreferences(userId, storage) }
	for (const column of columns || []) {
		if (!column?.key || isMandatoryPrintColumn(column.key)) continue
		merged[column.key] = selected.has(column.key)
	}
	try {
		storage?.setItem(printColumnStorageKey(userId), JSON.stringify(merged))
	} catch {
		// Blocked or full storage only skips cross-session persistence.
	}
	return merged
}

/**
 * Resolves the ordered list of selected column keys for `columns`.
 * Mandatory columns present in `columns` are always included; optional columns honour `preferences`
 * and default to selected when not yet saved.
 */
export function resolveSelectedPrintColumns(columns, preferences = {}) {
	return (columns || [])
		.filter((column) => {
			if (!column?.key) return false
			if (isMandatoryPrintColumn(column.key)) return true
			return preferences[column.key] !== false
		})
		.map((column) => column.key)
}

/** Normalizes any user-picked keys so mandatory columns stay selected and column order is preserved. */
export function normalizeSelectedPrintColumns(columns, selectedKeys) {
	const selected = new Set(selectedKeys || [])
	return (columns || [])
		.filter((column) => column?.key && (isMandatoryPrintColumn(column.key) || selected.has(column.key)))
		.map((column) => column.key)
}

/** Summarizes active dashboard filters as `{ label, value }` pairs for the printed header. */
export function formatPrintFilterEntries(filters = {}) {
	const entries = []
	for (const [kind, label] of Object.entries(FILTER_LABELS)) {
		const values = filters?.[kind]
		if (Array.isArray(values) && values.length) {
			entries.push({ label, value: values.join(", ") })
		}
	}
	return entries
}

/** Summarizes active dashboard filters as strings for the printed header. */
export function formatPrintFilterSummary(filters = {}) {
	return formatPrintFilterEntries(filters).map(({ label, value }) => `${label}: ${value}`)
}

function ppoOnlyRow(row) {
	return row.isGroup ? row.lots?.[0] || row : row
}

function hasPurchaseOrders(row) {
	return isPpoOnlyRow(row) && Boolean(row.purchase_orders?.length)
}

function isUnlinkedNoQty(row) {
	return isPpoOnlyRow(row) && row.status !== LOTS_CLOSED
}

function formatDocumentDate(doc) {
	if (!doc) return ""
	return doc.posting_date ? formatDisplayDate(doc.posting_date) : doc.name || ""
}

function formatPrintedTimestamp(date) {
	if (!date) return ""
	const d = date instanceof Date ? date : new Date(date)
	if (Number.isNaN(d.getTime())) return ""
	const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
	const hours24 = d.getHours()
	const suffix = hours24 >= 12 ? "PM" : "AM"
	const hours12 = hours24 % 12 || 12
	const minutes = String(d.getMinutes()).padStart(2, "0")
	return `${formatDisplayDate(iso)}, ${hours12}:${minutes} ${suffix}`
}

function densityClass(columnCount) {
	if (columnCount >= 12) return "pd-print--dense"
	if (columnCount >= 8) return "pd-print--compact"
	return ""
}

/** Formats one dashboard cell into display lines/pills and optional subtext for print output. */
export function formatPrintCell(row, key, { ppos = {}, tableMode = "default", isGrouped = false } = {}) {
	const ppoInfo = ppos[row.ppo] || {}
	const boxes = ppoInfo.boxes
	const ppoPieces = row.ppo_qty != null ? row.ppo_qty : (ppoInfo.pieces ?? null)
	const isPpoOnlyView = tableMode === "ppo-only"
	const unlinkedNoQty = isUnlinkedNoQty(row)

	switch (key) {
		case "ppo": {
			const postingDate = hasPurchaseOrders(row) ? ppoOnlyRow(row)?.posting_date : null
			return {
				lines: [row.ppo || "—"],
				sub: postingDate ? `Posting Date ${formatDisplayDate(postingDate)}` : "",
				isNowrap: true,
				isStrong: true,
			}
		}
		case "lot": {
			if (isGrouped) {
				const lots = (row.lots || []).filter((entry) => entry.lot).map((entry) => entry.lot)
				if (lots.length) return { lines: [lots.join(", ")], isStrong: true }
				if (hasPurchaseOrders(row)) return { lines: (row.purchase_orders || []).map((order) => order.name) }
				return { lines: [row.closed_lots || "—"], isMuted: !row.closed_lots }
			}
			if (row.lot) return { lines: [row.lot], isNowrap: true, isStrong: true }
			if (hasPurchaseOrders(row)) return { lines: (row.purchase_orders || []).map((order) => order.name) }
			return { lines: [row.closed_lots || "—"], isMuted: !row.closed_lots }
		}
		case "item": {
			const extraName = isPpoOnlyRow(row) && ppoInfo.item_name && ppoInfo.item_name !== row.item ? ppoInfo.item_name : ""
			return { lines: [row.item || "—"], sub: extraName, isItem: true }
		}
		case "product_category":
			return { lines: [row.product_category || "—"], isMuted: !row.product_category }
		case "status": {
			const statuses = row.isGroup && row.statuses?.length
				? [...row.statuses]
				: [row.status, row.purchase_split?.status].filter(Boolean)
			return statuses.length ? { lines: statuses } : { lines: ["—"], isMuted: true }
		}
		case "previous_stage": {
			const stages = row.previous_stage ? String(row.previous_stage).split(/\s*,\s*/).filter(Boolean) : []
			return stages.length ? { lines: stages } : { lines: ["—"], isMuted: true }
		}
		case "ppo_qty": {
			if (isPpoOnlyView) {
				if (ppoPieces != null) return { lines: [formatQuantity(ppoPieces)], sub: "pcs", isNowrap: true, isNumber: true }
				if (boxes) return { lines: [formatQuantity(boxes)], sub: "boxes", isNowrap: true, isNumber: true }
				return { lines: ["—"], isMuted: true, isNumber: true }
			}
			if (unlinkedNoQty) {
				if (ppoPieces != null) return { lines: [`${formatQuantity(ppoPieces)} / —`], sub: "pcs", isNowrap: true, isNumber: true }
				if (boxes) return { lines: [`${formatQuantity(boxes)} / —`], sub: "boxes", isNowrap: true, isNumber: true }
				return { lines: ["—"], isMuted: true, isNumber: true }
			}
			const left = row.ppo_qty != null ? formatQuantity(row.ppo_qty) : (boxes ? `${formatQuantity(boxes)} boxes` : "—")
			return {
				lines: [`${left} / ${formatQuantity(row.qty)}`],
				sub: row.is_set ? "sets" : "",
				isNowrap: true,
				isNumber: true,
			}
		}
		case "delivery":
			return row.delivery ? { lines: [formatDisplayDate(row.delivery)], isNowrap: true } : { lines: ["—"], isMuted: true }
		case "ta_expected_delivery":
			return row.ta_expected_delivery
				? { lines: [formatDisplayDate(row.ta_expected_delivery)], sub: row.ta_expected_action || "", isNowrap: true }
				: { lines: ["—"], isMuted: true }
		case "purchase_orders": {
			const names = (row.purchase_orders || []).map((order) => order.name).filter(Boolean)
			return names.length ? { lines: names, isNowrap: true } : { lines: ["—"], isMuted: true }
		}
		case "po_last_grn": {
			const text = formatDocumentDate(row.po_last_grn)
			return text ? { lines: [text], isNowrap: true } : { lines: ["—"], isMuted: true }
		}
		case "process_delivered":
			return {
				lines: [formatQuantity(row.process_delivered, row.process_delivered_uom === "Kg")],
				sub: row.process_delivered && row.process_delivered_uom ? row.process_delivered_uom : "",
				isNowrap: true,
				isNumber: true,
			}
		case "process_received":
			return {
				lines: [formatQuantity(row.process_received, row.process_received_uom === "Kg")],
				sub: row.process_received && row.process_received_uom ? row.process_received_uom : "",
				isNowrap: true,
				isNumber: true,
			}
		case "cut":
			return unlinkedNoQty ? { lines: ["—"], isMuted: true, isNumber: true } : { lines: [formatQuantity(row.cut)], isNowrap: true, isNumber: true }
		case "stitch":
			return unlinkedNoQty ? { lines: ["—"], isMuted: true, isNumber: true } : { lines: [formatQuantity(row.stitch)], isNowrap: true, isNumber: true }
		case "dispatch":
			return unlinkedNoQty
				? { lines: ["—"], isMuted: true, isNumber: true }
				: {
					lines: [`${formatQuantity(row.packed)} / ${formatQuantity(row.dispatch)}`],
					sub: row.to_alternative ? `+${formatQuantity(row.to_alternative)} to alternative` : "",
					isNowrap: true,
					isNumber: true,
				}
		case "balance":
			if (unlinkedNoQty || row.balance == null) return { lines: ["—"], isMuted: true, isNumber: true }
			return { lines: [formatQuantity(row.balance)], isNegative: row.balance < 0, isNowrap: true, isNumber: true }
		case "cutting_start_date":
			return row.cutting_start_date ? { lines: [formatDisplayDate(row.cutting_start_date)], isNowrap: true } : { lines: ["—"], isMuted: true }
		case "cutting_end_date":
			return row.cutting_end_date ? { lines: [formatDisplayDate(row.cutting_end_date)], isNowrap: true } : { lines: ["—"], isMuted: true }
		case "last_dc": {
			const text = formatDocumentDate(row.last_dc)
			return text ? { lines: [text], isNowrap: true } : { lines: ["—"], isMuted: true }
		}
		case "last_grn": {
			const text = formatDocumentDate(row.last_grn)
			return text ? { lines: [text], isNowrap: true } : { lines: ["—"], isMuted: true }
		}
		case "ta_status":
			return row.ta_status ? { lines: [row.ta_status], isNowrap: true } : { lines: ["—"], isMuted: true }
		default:
			return { lines: [row[key] == null || row[key] === "" ? "—" : String(row[key])], isMuted: row[key] == null || row[key] === "" }
	}
}

function sumField(rows, pick) {
	return rows.reduce((total, row) => total + (Number(pick(row)) || 0), 0)
}

function uniqueProcessUom(rows, qtyField, uomField) {
	const uoms = [...new Set(rows.filter((row) => Number(row[qtyField])).map((row) => row[uomField]).filter(Boolean))]
	return uoms.length <= 1 ? (uoms[0] || "") : null
}

function formatTotalCell(rows, key, { ppos = {}, tableMode = "default" } = {}) {
	if (key === "ppo") return { lines: ["Total"], isNowrap: true }
	const lotRows = rows.filter((row) => !isUnlinkedNoQty(row))
	switch (key) {
		case "ppo_qty": {
			if (tableMode === "ppo-only") {
				const withPieces = rows.filter((row) => (row.ppo_qty ?? ppos[row.ppo]?.pieces) != null)
				if (!withPieces.length) return { lines: [""], isNumber: true }
				const pieces = sumField(withPieces, (row) => row.ppo_qty ?? ppos[row.ppo]?.pieces)
				return { lines: [formatQuantity(pieces)], sub: "pcs", isNowrap: true, isNumber: true }
			}
			const ppoValue = (row) => (row.ppo_qty != null ? row.ppo_qty : (isUnlinkedNoQty(row) ? (ppos[row.ppo]?.pieces ?? null) : null))
			const hasPpoQty = rows.some((row) => ppoValue(row) != null)
			if (!hasPpoQty && !lotRows.length) return { lines: ["—"], isMuted: true, isNumber: true }
			const ppoTotal = hasPpoQty ? formatQuantity(sumField(rows, ppoValue)) : "—"
			const lotTotal = lotRows.length ? formatQuantity(sumField(lotRows, (row) => row.qty)) : "—"
			return { lines: [`${ppoTotal} / ${lotTotal}`], isNowrap: true, isNumber: true }
		}
		case "process_delivered": {
			const uom = uniqueProcessUom(rows, "process_delivered", "process_delivered_uom")
			if (uom === null) return { lines: ["—"], isMuted: true, isNumber: true }
			const total = sumField(rows, (row) => row.process_delivered)
			return { lines: [formatQuantity(total, uom === "Kg")], sub: total && uom ? uom : "", isNowrap: true, isNumber: true }
		}
		case "process_received": {
			const uom = uniqueProcessUom(rows, "process_received", "process_received_uom")
			if (uom === null) return { lines: ["—"], isMuted: true, isNumber: true }
			const total = sumField(rows, (row) => row.process_received)
			return { lines: [formatQuantity(total, uom === "Kg")], sub: total && uom ? uom : "", isNowrap: true, isNumber: true }
		}
		case "cut":
			return lotRows.length
				? { lines: [formatQuantity(sumField(lotRows, (row) => row.cut))], isNowrap: true, isNumber: true }
				: { lines: ["—"], isMuted: true, isNumber: true }
		case "stitch":
			return lotRows.length
				? { lines: [formatQuantity(sumField(lotRows, (row) => row.stitch))], isNowrap: true, isNumber: true }
				: { lines: ["—"], isMuted: true, isNumber: true }
		case "dispatch": {
			if (!lotRows.length) return { lines: ["—"], isMuted: true, isNumber: true }
			const packed = sumField(lotRows, (row) => row.packed)
			const dispatched = sumField(lotRows, (row) => row.dispatch)
			const alt = sumField(lotRows, (row) => row.to_alternative)
			return {
				lines: [`${formatQuantity(packed)} / ${formatQuantity(dispatched)}`],
				sub: alt ? `+${formatQuantity(alt)} to alternative` : "",
				isNowrap: true,
				isNumber: true,
			}
		}
		case "balance": {
			const withBalance = lotRows.filter((row) => row.balance != null)
			if (!withBalance.length) return { lines: ["—"], isMuted: true, isNumber: true }
			const total = sumField(withBalance, (row) => row.balance)
			return { lines: [formatQuantity(total)], isNegative: total < 0, isNowrap: true, isNumber: true }
		}
		default:
			return { lines: [""] }
	}
}

function renderCellHtml(cell, columnKey) {
	const classes = [
		cell.isNumber ? "is-number" : "",
		cell.isNegative ? "is-negative" : "",
		cell.isMuted ? "is-muted" : "",
		cell.isNowrap ? "is-nowrap" : "",
		cell.isStrong ? "is-strong" : "",
		cell.isItem ? "is-item" : "",
	].filter(Boolean).join(" ")
	const classAttr = classes ? ` class="${classes}"` : ""
	const contentHtml = cell.lines.map((line) => (line ? `<span class="pd-print__line">${escapeHtml(line)}</span>` : "")).join("")
	const subHtml = cell.sub ? `<span class="pd-print__sub">${escapeHtml(cell.sub)}</span>` : ""
	return `<td${classAttr} data-print-col="${escapeHtml(columnKey)}">${contentHtml}${subHtml}</td>`
}

/** Builds a self-contained printable HTML document for the selected Dashboard columns and all filtered/sorted rows. */
export function buildDashboardPrintHtml({
	rows = [],
	columns = [],
	selectedKeys = [],
	ppos = {},
	tableMode = "default",
	isGrouped = false,
	unit = "lot",
	sortLabel = "",
	asOf = "",
	printedAt = new Date(),
	filters = {},
	title = "Planning Dashboard",
} = {}) {
	const activeKeys = new Set(normalizeSelectedPrintColumns(columns, selectedKeys))
	const activeColumns = columns.filter((column) => activeKeys.has(column.key))
	const rootClasses = ["pd-print", densityClass(activeColumns.length)].filter(Boolean).join(" ")

	const metaParts = [plural(rows.length, unit)]
	if (isGrouped) metaParts.push("Grouped by PPO")
	if (sortLabel) metaParts.push(`Sorted by ${sortLabel}`)

	const stampLines = []
	if (asOf) stampLines.push(`<strong>As of ${escapeHtml(formatDisplayDate(asOf))}</strong>`)
	const printedLabel = formatPrintedTimestamp(printedAt)
	if (printedLabel) stampLines.push(`Printed ${escapeHtml(printedLabel)}`)
	const stampHtml = stampLines.length ? `<div class="pd-print__stamp">${stampLines.join("")}</div>` : ""

	const filterEntries = formatPrintFilterEntries(filters)
	const filterHtml = filterEntries.length
		? `<div class="pd-print__filters"><span class="pd-print__filters-label">Filters</span>${filterEntries.map(({ label, value }) => `<span class="pd-print__filter-chip"><b>${escapeHtml(label)}:</b> ${escapeHtml(value)}</span>`).join("")}</div>`
		: ""

	const headerCells = [
		`<th class="is-index">#</th>`,
		...activeColumns.map((column) => {
			const headerClass = NUMERIC_PRINT_COLUMNS.has(column.key) ? ` class="is-number"` : ""
			return `<th${headerClass} data-print-col="${escapeHtml(column.key)}">${escapeHtml(column.label)}</th>`
		}),
	].join("")

	const hasSummableColumn = rows.length > 1 && activeColumns.some((column) => NUMERIC_PRINT_COLUMNS.has(column.key))
	const totalRowHtml = hasSummableColumn
		? `<tr class="is-total" data-print-total><td class="is-index"></td>${activeColumns.map((column) => renderCellHtml(formatTotalCell(rows, column.key, { ppos, tableMode }), column.key)).join("")}</tr>`
		: ""

	const bodyRows = rows.length
		? rows.map((row, index) => {
			const cells = [
				`<td class="is-index">${index + 1}</td>`,
				...activeColumns.map((column) => renderCellHtml(formatPrintCell(row, column.key, { ppos, tableMode, isGrouped }), column.key)),
			].join("")
			return `<tr>${cells}</tr>`
		}).join("") + totalRowHtml
		: `<tr><td colspan="${activeColumns.length + 1}" class="pd-print__empty">No ${escapeHtml(unit)}s match these filters.</td></tr>`

	return `<!doctype html><html><head><meta charset="utf-8"><title>${escapeHtml(title)}</title>`
		+ `<style>@page { margin: 10mm; }${PRINT_STYLES}</style></head>`
		+ `<body><div class="${rootClasses}">`
		+ `<header class="pd-print__header"><div><h1 class="pd-print__title">${escapeHtml(title)}</h1>`
		+ `<p class="pd-print__meta">${escapeHtml(metaParts.join(" · "))}</p></div>${stampHtml}</header>`
		+ `${filterHtml}`
		+ `<table class="pd-print__table"><thead><tr>${headerCells}</tr></thead><tbody>${bodyRows}</tbody></table>`
		+ `</div></body></html>`
}

/** Prints the generated Dashboard HTML using a hidden iframe so all filtered/sorted rows print cleanly. */
export function printDashboardTable(options) {
	const html = buildDashboardPrintHtml(options)
	for (const previous of document.querySelectorAll("iframe[data-dashboard-print]")) previous.remove()
	const frame = document.createElement("iframe")
	frame.setAttribute("aria-hidden", "true")
	frame.dataset.dashboardPrint = ""
	frame.style.cssText = "position: fixed; right: 0; bottom: 0; width: 0; height: 0; border: 0;"
	document.body.appendChild(frame)
	const frameDocument = frame.contentDocument
	frameDocument.open()
	frameDocument.write(html)
	frameDocument.close()
	frame.contentWindow.addEventListener("afterprint", () => frame.remove(), { once: true })
	frame.contentWindow.focus()
	frame.contentWindow.print()
	return frame
}

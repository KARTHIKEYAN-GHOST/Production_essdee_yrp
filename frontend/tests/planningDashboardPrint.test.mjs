import assert from "node:assert/strict"
import test from "node:test"

import {
	buildDashboardPrintHtml,
	formatPrintCell,
	formatPrintFilterSummary,
	isMandatoryPrintColumn,
	loadPrintColumnPreferences,
	normalizeSelectedPrintColumns,
	printColumnStorageKey,
	resolveSelectedPrintColumns,
	savePrintColumnPreferences,
} from "../src/departments/planning/dashboard/dashboardPrint.js"

function memoryStorage(initial = {}) {
	const store = new Map(Object.entries(initial))
	return {
		getItem(key) {
			return store.has(key) ? store.get(key) : null
		},
		setItem(key, value) {
			store.set(key, String(value))
		},
		removeItem(key) {
			store.delete(key)
		},
	}
}

const DEFAULT_COLUMNS = [
	{ key: "ppo", label: "PPO" },
	{ key: "lot", label: "Lot" },
	{ key: "item", label: "Item" },
	{ key: "product_category", label: "Category" },
	{ key: "status", label: "Status" },
	{ key: "ppo_qty", label: "PPO/Lot Qty" },
	{ key: "delivery", label: "PPO Delivery Date" },
	{ key: "ta_expected_delivery", label: "T&A Resc Date" },
	{ key: "cut", label: "Cut" },
	{ key: "stitch", label: "Stitch" },
	{ key: "dispatch", label: "Pack/Dispatch" },
	{ key: "ta_status", label: "T&A Status" },
]

const CUTTING_COLUMNS = [
	{ key: "ppo", label: "PPO" },
	{ key: "lot", label: "Lot" },
	{ key: "item", label: "Item" },
	{ key: "product_category", label: "Category" },
	{ key: "status", label: "Status" },
	{ key: "previous_stage", label: "Previous Stage" },
	{ key: "ppo_qty", label: "PPO/Lot Qty" },
	{ key: "delivery", label: "PPO Delivery Date" },
	{ key: "ta_expected_delivery", label: "T&A Resc Date" },
	{ key: "process_delivered", label: "Total Delivered" },
	{ key: "process_received", label: "Total Received" },
	{ key: "cut", label: "Cut" },
	{ key: "cutting_start_date", label: "Cutting Start Date" },
	{ key: "cutting_end_date", label: "Cutting End Date" },
	{ key: "ta_status", label: "T&A Status" },
]

test("PPO, Lot and Item are mandatory while T&A Status is optional", () => {
	assert.equal(isMandatoryPrintColumn("ppo"), true)
	assert.equal(isMandatoryPrintColumn("lot"), true)
	assert.equal(isMandatoryPrintColumn("item"), true)
	assert.equal(isMandatoryPrintColumn("ta_status"), false)
	assert.equal(isMandatoryPrintColumn("status"), false)
	assert.equal(isMandatoryPrintColumn("cut"), false)

	// Even if preferences explicitly mark mandatory columns false, they stay selected.
	const resolved = resolveSelectedPrintColumns(DEFAULT_COLUMNS, {
		ppo: false,
		lot: false,
		item: false,
		ta_status: false,
		status: false,
		cut: false,
		stitch: false,
		dispatch: false,
		product_category: false,
		ppo_qty: false,
		delivery: false,
		ta_expected_delivery: false,
	})
	assert.deepEqual(resolved, ["ppo", "lot", "item"])

	// Normalizing an empty selection keeps mandatory columns in original order.
	assert.deepEqual(normalizeSelectedPrintColumns(DEFAULT_COLUMNS, []), ["ppo", "lot", "item"])

	// When lot column is absent (e.g., Lot not linked filter), only ppo and item remain mandatory.
	const withoutLot = DEFAULT_COLUMNS.filter((column) => column.key !== "lot")
	assert.deepEqual(normalizeSelectedPrintColumns(withoutLot, []), ["ppo", "item"])
})

test("print column preferences persist across prints and across different dashboard filters", () => {
	const storage = memoryStorage()
	const userId = "planner@essdee.com"

	// First visit: all columns default to selected.
	assert.deepEqual(
		resolveSelectedPrintColumns(DEFAULT_COLUMNS, loadPrintColumnPreferences(userId, storage)),
		DEFAULT_COLUMNS.map((column) => column.key),
	)

	// User prints Home with only mandatory columns + Status and PPO Delivery Date.
	savePrintColumnPreferences(userId, DEFAULT_COLUMNS, ["ppo", "lot", "item", "status", "delivery"], storage)

	// Clicking Print again later restores the exact same columns.
	const restoredHome = resolveSelectedPrintColumns(DEFAULT_COLUMNS, loadPrintColumnPreferences(userId, storage))
	assert.deepEqual(restoredHome, ["ppo", "lot", "item", "status", "delivery"])

	// Switching to In cutting keeps Category/Cut/T&A Status unchecked while defaulting unseen cutting columns to checked.
	const inCutting = resolveSelectedPrintColumns(CUTTING_COLUMNS, loadPrintColumnPreferences(userId, storage))
	assert.equal(inCutting.includes("product_category"), false)
	assert.equal(inCutting.includes("cut"), false)
	assert.equal(inCutting.includes("ta_status"), false)
	assert.equal(inCutting.includes("status"), true)
	assert.equal(inCutting.includes("delivery"), true)
	assert.equal(inCutting.includes("cutting_start_date"), true)
	assert.equal(inCutting.includes("cutting_end_date"), true)

	// Saving from In cutting with cutting_end_date unchecked does not wipe out hidden Home columns (like dispatch).
	savePrintColumnPreferences(
		userId,
		CUTTING_COLUMNS,
		["ppo", "lot", "item", "status", "delivery", "cutting_start_date"],
		storage,
	)
	const backOnHome = resolveSelectedPrintColumns(DEFAULT_COLUMNS, loadPrintColumnPreferences(userId, storage))
	assert.deepEqual(backOnHome, ["ppo", "lot", "item", "status", "delivery"])

	// Preferences are scoped per user.
	assert.notEqual(printColumnStorageKey("user-a"), printColumnStorageKey("user-b"))
	assert.deepEqual(
		resolveSelectedPrintColumns(DEFAULT_COLUMNS, loadPrintColumnPreferences("other@essdee.com", storage)),
		DEFAULT_COLUMNS.map((column) => column.key),
	)
})

test("corrupted or unavailable storage falls back cleanly", () => {
	const brokenStorage = memoryStorage({ [printColumnStorageKey("u1")]: "{not-valid-json" })
	assert.deepEqual(loadPrintColumnPreferences("u1", brokenStorage), {})

	const throwingStorage = {
		getItem() { throw new Error("SecurityError") },
		setItem() { throw new Error("QuotaExceededError") },
	}
	assert.deepEqual(loadPrintColumnPreferences("u1", throwingStorage), {})
	assert.doesNotThrow(() => savePrintColumnPreferences("u1", DEFAULT_COLUMNS, ["ppo", "lot", "item", "ta_status"], throwingStorage))
})

test("buildDashboardPrintHtml renders mandatory columns, pills, totals, layout-open @page, and escaped HTML", () => {
	const rows = [
		{
			ppo: "PPO-00004",
			lot: "LOT-001",
			item: "Boys Vest <Special> & Co",
			product_category: "Innerwear",
			status: "In cutting",
			ppo_qty: 1200,
			qty: 600,
			is_set: false,
			delivery: "2026-12-30",
			ta_expected_delivery: "2026-12-28",
			ta_expected_action: "Dispatch",
			cut: 400,
			stitch: 0,
			packed: 0,
			dispatch: 0,
			ta_status: "On Time",
		},
		{
			ppo: "PPO-00005",
			lot: "LOT-002",
			item: "Mens Brief",
			product_category: "Innerwear",
			status: "Packing in progress",
			ppo_qty: 500,
			qty: 500,
			is_set: true,
			delivery: "2027-01-05",
			ta_expected_delivery: "2027-01-08",
			ta_expected_action: "Packing",
			cut: 500,
			stitch: 480,
			packed: 300,
			dispatch: 250,
			to_alternative: 20,
			balance: -10,
			ta_status: "Delayed",
		},
	]

	const narrowHtml = buildDashboardPrintHtml({
		rows,
		columns: DEFAULT_COLUMNS,
		selectedKeys: ["status", "delivery"], // mandatory ppo, lot, item must be auto-included; ta_status stays omitted
		ppos: { "PPO-00004": { pieces: 1200 }, "PPO-00005": { pieces: 500 } },
		unit: "lot",
		sortLabel: "PPO",
		asOf: "2026-12-24",
		printedAt: new Date(2026, 11, 24, 18, 5),
		filters: { location: ["Tiruppur"], status: ["In cutting"] },
	})

	// Keep @page without a fixed `size:` rule so browsers expose the Portrait/Landscape Layout selector.
	assert.match(narrowHtml, /@page \{ margin: 10mm; \}/)
	assert.doesNotMatch(narrowHtml, /@page \{[^}]*size:/)
	assert.match(narrowHtml, /data-print-col="ppo"/)
	assert.match(narrowHtml, /data-print-col="lot"/)
	assert.match(narrowHtml, /data-print-col="item"/)
	assert.match(narrowHtml, /data-print-col="status"/)
	assert.match(narrowHtml, /data-print-col="delivery"/)
	assert.doesNotMatch(narrowHtml, /data-print-col="ta_status"/)
	assert.doesNotMatch(narrowHtml, /data-print-col="cut"/)
	assert.doesNotMatch(narrowHtml, /data-print-col="stitch"/)
	assert.doesNotMatch(narrowHtml, /data-print-col="product_category"/)
	// No total row when no numeric column is selected.
	assert.doesNotMatch(narrowHtml, /data-print-total/)
	// Status and T&A Status render as plain text without boxed/colored pills.
	assert.doesNotMatch(narrowHtml, /pd-print__pill/)
	assert.match(narrowHtml, /<span class="pd-print__line">In cutting<\/span>/)
	// Escapes HTML safely.
	assert.doesNotMatch(narrowHtml, /<Special>/)
	assert.match(narrowHtml, /Boys Vest &#60;Special&#62; &#38; Co/)
	// Includes both rows, timestamp, & active filter chips.
	assert.match(narrowHtml, /PPO-00004/)
	assert.match(narrowHtml, /PPO-00005/)
	assert.match(narrowHtml, /Printed 24-12-2026, 6:05 PM/)
	assert.match(narrowHtml, /<b>Location:<\/b> Tiruppur/)
	assert.match(narrowHtml, /<b>Status:<\/b> In cutting/)

	const wideHtml = buildDashboardPrintHtml({
		rows,
		columns: DEFAULT_COLUMNS,
		selectedKeys: DEFAULT_COLUMNS.map((column) => column.key),
		ppos: { "PPO-00004": { pieces: 1200 }, "PPO-00005": { pieces: 500 } },
		printedAt: new Date(2026, 11, 24, 18, 5),
	})
	assert.match(wideHtml, /pd-print--dense/)
	assert.match(wideHtml, /data-print-total/)
	assert.match(wideHtml, /1,700 \/ 1,100/)
	assert.match(wideHtml, />900</)
	assert.match(wideHtml, /\+20 to alternative/)
	assert.match(wideHtml, /Dispatch/)
	assert.doesNotMatch(wideHtml, /<div class="pd-print__filters">/)
})

test("formatPrintCell handles special columns and filter summary", () => {
	assert.deepEqual(
		formatPrintFilterSummary({ ppo: ["PPO-1"], location: ["Tiruppur", "Chengapalli"], item: [] }),
		["PPO: PPO-1", "Location: Tiruppur, Chengapalli"],
	)

	const groupedRow = {
		ppo: "PPO-00010",
		isGroup: true,
		lots: [{ lot: "LOT-10" }, { lot: "LOT-11" }],
		statuses: ["In cutting", "In sewing"],
		previous_stage: "Dyeing, Compacting",
		balance: -5,
		process_delivered: 120.5,
		process_delivered_uom: "Kg",
		last_dc: { name: "DC-01", posting_date: "2026-12-20" },
		po_last_grn: { name: "GRN-09", posting_date: "2026-12-22" },
		purchase_orders: [{ name: "PO-001" }, { name: "PO-002" }],
		ta_status: "Delayed",
	}

	assert.deepEqual(formatPrintCell(groupedRow, "lot", { isGrouped: true }).lines, ["LOT-10, LOT-11"])
	assert.deepEqual(formatPrintCell(groupedRow, "status", { isGrouped: true }).lines, ["In cutting", "In sewing"])
	assert.equal(formatPrintCell(groupedRow, "status", { isGrouped: true }).pills, undefined)
	assert.deepEqual(formatPrintCell(groupedRow, "previous_stage").lines, ["Dyeing", "Compacting"])
	assert.equal(formatPrintCell(groupedRow, "balance").isNegative, true)
	assert.equal(formatPrintCell(groupedRow, "process_delivered").sub, "Kg")
	assert.deepEqual(formatPrintCell(groupedRow, "purchase_orders").lines, ["PO-001", "PO-002"])
	assert.equal(formatPrintCell(groupedRow, "last_dc").lines[0].length > 0, true)
	assert.equal(formatPrintCell(groupedRow, "po_last_grn").lines[0].length > 0, true)
	assert.deepEqual(formatPrintCell(groupedRow, "ta_status").lines, ["Delayed"])
	assert.equal(formatPrintCell(groupedRow, "ta_status").pills, undefined)

	const ppoOnlyRow = { ppo: "PPO-99", status: "Lot not linked", ppo_qty: 240 }
	const qtyCell = formatPrintCell(ppoOnlyRow, "ppo_qty", { tableMode: "ppo-only", ppos: { "PPO-99": { pieces: 240 } } })
	assert.deepEqual(qtyCell.lines, ["240"])
	assert.equal(qtyCell.sub, "pcs")
})

test("print totals include unlinked PPO quantities in PPO/Lot Qty for mixed and unlinked-only default views", () => {
	const ppos = {
		"PPO-1": { pieces: 1000 },
		"PPO-2": { pieces: 500 },
		"PPO-3": { pieces: 700 },
	}
	const linkedRow = { ppo: "PPO-1", lot: "LOT-1", item: "Vest", status: "In cutting", ppo_qty: 1000, qty: 1000, cut: 400 }
	const unlinkedRow1 = { ppo: "PPO-2", lot: null, item: "Brief", status: "Lot not linked", ppo_qty: null, qty: 0 }
	const unlinkedRow2 = { ppo: "PPO-3", lot: null, item: "Trunk", status: "Lot not linked, PO created", ppo_qty: 700, qty: 0 }

	const mixedHtml = buildDashboardPrintHtml({
		rows: [linkedRow, unlinkedRow1],
		columns: DEFAULT_COLUMNS,
		selectedKeys: ["ppo", "lot", "item", "ppo_qty", "cut"],
		ppos,
	})
	assert.match(mixedHtml, /data-print-total[\s\S]*1,500 \/ 1,000/)
	assert.match(mixedHtml, /data-print-total[\s\S]*>400</)

	const unlinkedOnlyHtml = buildDashboardPrintHtml({
		rows: [unlinkedRow1, unlinkedRow2],
		columns: DEFAULT_COLUMNS,
		selectedKeys: ["ppo", "lot", "item", "ppo_qty", "cut"],
		ppos,
	})
	assert.match(unlinkedOnlyHtml, /data-print-total[\s\S]*1,200 \/ —/)
})

import { collectManualKnittingContract, createFabricEntries, knittingInputRouteKey } from "../../composables/useFabricDeliverableContext.js"
import { buildFabricMatrices, carryMatrixSelection } from "./fabricMatrix.js"

const QUANTITY_PRECISION = 2
const QUANTITY_ROUNDING_RULE = roundHalfToEven
const CALCULATION_PRECISION = 3

function quantity(value) {
	return Number(value || 0)
}

function roundQuantity(value) {
	return QUANTITY_ROUNDING_RULE(value, QUANTITY_PRECISION)
}

/** Mirrors System Settings rounding_method "Banker's Rounding" and float_precision 2. */
function roundHalfToEven(value, precision) {
	if (value === 0) return 0
	const multiplier = 10 ** precision
	const scaled = Math.abs(value) * multiplier
	const floor = Math.floor(scaled)
	const decimal = scaled - floor
	const epsilon = 2 ** (Math.log2(Math.abs(scaled)) - 52)
	const isTie = epsilon < 0.5 ? Math.abs(decimal - 0.5) < epsilon : decimal === 0.5
	const rounded = isTie ? (floor % 2 === 0 ? floor : floor + 1) : Math.round(scaled)
	return value < 0 ? -rounded / multiplier : rounded / multiplier
}

function roundCalculation(value) {
	const scale = 10 ** CALCULATION_PRECISION
	return Math.round(value * scale) / scale
}

function displayQuantity(value) {
	return quantity(value).toLocaleString("en-IN", { maximumFractionDigits: 3 })
}

export function fabricSourceProcess(context) {
	return context.source_process?.value || context.source_process_options?.[0]?.value || null
}

export function fabricEntryLabel(entry) {
	const base = entry.display_label || entry.label || Object.values(entry.out_attrs || {}).join(" · ") || entry.key
	if (entry.fabric_type && !String(base).includes(entry.fabric_type)) return `${entry.fabric_type} · ${base}`
	return base
}

function hydrateEntry(source, index, colour, prefill, useInputPrefill = true) {
	const entry = {
		...source,
		input_key: `${source.key}:${colour || index}`,
		colour: colour || source.knit_colour,
		qty: roundQuantity(quantity(prefill)),
		secondary_qty: roundQuantity(quantity(source.secondary_prefill)) || null,
		secondary_uom: source.output_secondary_uom || "",
	}
	if (colour) entry.display_label = `${colour} · ${entry.label || Object.values(source.out_attrs || {}).join(" · ") || source.key}`
	entry.inputs = (source.knitting_inputs || []).map((input) => {
		const inputPrefill = useInputPrefill ? input.prefill : null
		return { ...input, qty: roundQuantity(quantity(inputPrefill ?? entry.qty * quantity(input.qty_per_output))) }
	})
	return entry
}

function hydrateRow(source, attributes) {
	const row = { ...source }
	row.multi_colour = isMultiColour(row)
	row.needs_colour = needsFabricColour(row)
	row.colour = row.needs_colour ? row.greige_colour || "" : ""
	row.entries = row.multi_colour
		? hydrateColourEntries(row)
		: (row.qty_rows || []).map((entry, index) => hydrateEntry(entry, index, null, entry.prefill))
	if (row.manual_io) {
		row.manualEntry = createFabricEntries({ rows: [source] })[0]
		preselectSavedDeliverables(row)
	}
	row.matrices = row.kind === "knitting" ? null : buildFabricMatrices(row.qty_rows, attributes)
	updateLegacyYarn(row)
	return row
}

function isMultiColour(row) {
	const colours = row.colour_options || []
	return row.kind === "knitting" && !row.reference_routed && row.has_colour && colours.length > 0 && colours.length <= 6
}

function hydrateColourEntries(row) {
	return row.colour_options.flatMap((colour) => {
		const isDefaultColour = colour === row.greige_colour
		return (row.qty_rows || []).map((entry, index) => (
			hydrateEntry(entry, index, colour, isDefaultColour ? entry.prefill : 0, isDefaultColour)
		))
	})
}

function needsFabricColour(row) {
	if (row.kind !== "knitting" || !row.has_colour || row.multi_colour) return false
	return !row.reference_routed || (row.qty_rows || []).some((entry) => !entry.knit_colour)
}

export function hydrateFabricRows(context) {
	return (context.rows || []).map((row) => hydrateRow(row, context.attributes))
}

/** Matrix quantity accessor over the row's entries, so entries stay the one owner of quantities. */
export function fabricMatrixQuantities(row) {
	return {
		get: (index) => quantity(row.entries[index].qty),
		set: (index, value) => setFabricClothQuantity(row, row.entries[index], value),
	}
}

export function fabricMatrixSecondaryQuantities(row) {
	return {
		get: (index) => quantity(row.entries[index].secondary_qty),
		set: (index, value) => { row.entries[index].secondary_qty = roundQuantity(quantity(value)) || null },
	}
}

/** Fill Quantity: keep the user's Dia/colour ticks on the refilled rows. */
export function carryFabricMatrixSelection(rows, previousRows) {
	for (const row of rows) {
		const previous = previousRows.find((candidate) => candidate.fabric_row === row.fabric_row)
		for (const matrix of row.matrices || []) {
			const source = previous?.matrices?.find((candidate) => candidate.title === matrix.title)
			if (source) carryMatrixSelection(matrix, source, fabricMatrixQuantities(row))
		}
	}
}

function updateLegacyYarn(row) {
	if (row.kind !== "knitting" || row.manual_io || row.reference_routed) return
	const total = row.entries.reduce((sum, entry) => sum + quantity(entry.qty), 0)
	row.yarn_qty = roundCalculation(total / (quantity(row.ratio) || 1))
}

export function setFabricClothQuantity(row, entry, value) {
	const next = roundQuantity(quantity(value))
	if (next === quantity(entry.qty)) return
	entry.qty = next
	if (row.manual_io) {
		for (const input of entry.inputs) input.qty = roundQuantity(roundCalculation(next * quantity(input.qty_per_output)))
	}
	updateLegacyYarn(row)
}

export function fabricEntryError(row, entry) {
	if (!row.manual_io) return ""
	const hasYarn = entry.inputs.some((input) => quantity(input.qty) > 0)
	if (quantity(entry.qty) <= 0 && hasYarn) return `Enter the expected cloth quantity for ${fabricEntryLabel(entry)}.`
	if (quantity(entry.qty) > 0 && !hasYarn) return `Enter at least one yarn deliverable quantity for ${fabricEntryLabel(entry)}.`
	return ""
}

export function fabricColourError(row) {
	if (row.kind !== "knitting" || !row.has_colour || row.colour) return ""
	const missing = row.entries.some((entry) => quantity(entry.qty) > 0 && !entry.colour)
	return missing ? `Select the cloth Colour for ${row.cloth_item}.` : ""
}

/** Manual knitting: the physical yarn/cloth contract, split back to matrix routes on save. */
export function fabricContractError(row) {
	if (!row.manualEntry) return ""
	const contract = collectManualKnittingContract(row, selectedManualEntry(row))
	const orphan = contract.orphanDeliverables[0]
	if (orphan) return `Enter a fabric receivable quantity before sending ${orphan.item}.`
	const missing = contract.routes.some((route) => route.qty > 0 && !route.manualInputs.some((input) => quantity(input.qty) > 0))
	return missing ? "Enter at least one yarn deliverable for every fabric receivable." : ""
}

function routeEntries(row) {
	if (!row.manualEntry) return row.entries
	return collectManualKnittingContract(row, selectedManualEntry(row)).routes.map((route) => ({
		...route.qr,
		colour: route.colour,
		qty: route.qty,
		secondary_qty: route.secondary_qty,
		inputs: route.manualInputs,
	}))
}

/** Receivables sharing a matrix route with the yarn deliverable. */
export function fabricDeliverableReceivables(row, deliverable) {
	const routeKeys = new Set(deliverable.members.map((member) => member.routeKey))
	return row.manualEntry.manualReceivables.filter((receivable) => receivable.members.some((member) => routeKeys.has(member.routeKey)))
}

/** Receivables of the ticked yarn deliverables; the rest stay hidden and out of the payload. */
export function fabricSelectedReceivables(row) {
	const selected = row.manualEntry.manualDeliverables.filter((deliverable) => deliverable.selected)
	const keys = new Set(selected.flatMap((deliverable) => fabricDeliverableReceivables(row, deliverable)).map((receivable) => receivable.key))
	return fabricSortedReceivables(row).filter((receivable) => keys.has(receivable.key))
}

function diaNumber(receivable) {
	const { Colour: _colour, ...rest } = receivable.attrs || {}
	const number = parseFloat(Object.values(rest).find((value) => /\d/.test(value || "")))
	return Number.isNaN(number) ? Infinity : number
}

/** Display order: the linked deliverable's order, Main Fabric first then accessories, Colour, Dia ascending. */
export function fabricSortedReceivables(row) {
	const rank = new Map()
	row.manualEntry.manualDeliverables.forEach((deliverable, index) => {
		for (const receivable of fabricDeliverableReceivables(row, deliverable)) if (!rank.has(receivable.key)) rank.set(receivable.key, index)
	})
	const colour = (receivable) => receivable.attrs?.Colour || ""
	const fabricRank = (receivable) => {
		const ft = receivable.fabric_type || ""
		if (!ft || ft === "Main Fabric") return [0, ft]
		return [1, ft]
	}
	return [...row.manualEntry.manualReceivables].sort((left, right) => {
		const [leftRank, leftFt] = fabricRank(left)
		const [rightRank, rightFt] = fabricRank(right)
		return (rank.get(left.key) ?? Infinity) - (rank.get(right.key) ?? Infinity)
			|| leftRank - rightRank
			|| leftFt.localeCompare(rightFt)
			|| colour(left).localeCompare(colour(right))
			|| diaNumber(left) - diaNumber(right)
	})
}

function selectedManualEntry(row) {
	return {
		...row.manualEntry,
		manualDeliverables: row.manualEntry.manualDeliverables.filter((deliverable) => deliverable.selected),
		manualReceivables: fabricSelectedReceivables(row),
	}
}

/** Recalculation: tick the deliverables whose stored receivables already carry quantity. */
function preselectSavedDeliverables(row) {
	const savedRoutes = new Set((row.qty_rows || []).flatMap((qtyRow, index) => (qtyRow.is_saved ? [knittingInputRouteKey(index)] : [])))
	for (const deliverable of row.manualEntry.manualDeliverables) {
		deliverable.selected = fabricDeliverableReceivables(row, deliverable).some((receivable) => (
			quantity(receivable.qty) > 0 && receivable.members.some((member) => savedRoutes.has(member.routeKey))
		))
	}
}

/** Contract row text: Colour then Dia as the title; Fabric Type alone when set, else item name. */
export function fabricContractItemText(item) {
	const { Colour: colour, ...rest } = item.attrs || {}
	const values = [colour, ...Object.values(rest)].filter(Boolean)
	const fabricType = item.fabric_type || ""
	return values.length
		? { title: values.join(" · "), subtitle: fabricType || item.item || "" }
		: { title: item.item, subtitle: fabricType }
}

export function fabricContractLists(row) {
	return [
		{ title: "Yarn Deliverables", hint: "What you send", items: row.manualEntry.manualDeliverables, selectable: true },
		{ title: "Fabric Receivables", hint: "What you expect back", items: fabricSelectedReceivables(row) },
	]
}

export function fabricEditableState(rows) {
	return JSON.stringify(rows.map((row) => [row.entries, row.manualEntry?.manualDeliverables, row.manualEntry?.manualReceivables]))
}

export function canCalculateFabric(rows) {
	if (rows.some((row) => fabricColourError(row) || fabricContractError(row))) return false
	if (rows.some((row) => !row.manualEntry && row.entries.some((entry) => fabricEntryError(row, entry)))) return false
	return rows.some((row) => routeEntries(row).some((entry) => quantity(entry.qty) > 0))
}

function buildManualEntry(entry) {
	const line = { key: entry.key, matrix_key: entry.matrix_key || entry.key, out_attrs: entry.out_attrs, qty: entry.qty, inputs: entry.inputs }
	if (entry.colour) line.colour = entry.colour
	if (entry.fabric_type) line.fabric_type = entry.fabric_type
	if (quantity(entry.secondary_qty) > 0) line.secondary_qty = roundQuantity(quantity(entry.secondary_qty))
	return line
}

function buildEntry(entry, manual) {
	const line = { key: entry.key, matrix_key: entry.matrix_key || entry.key, out_attrs: entry.out_attrs, qty: roundQuantity(quantity(entry.qty)) }
	if (entry.colour) line.colour = entry.colour
	if (entry.fabric_type) line.fabric_type = entry.fabric_type
	if (quantity(entry.secondary_qty) > 0) line.secondary_qty = roundQuantity(quantity(entry.secondary_qty))
	if (entry.source_item_variant) line.source_item_variant = entry.source_item_variant
	if (manual) line.inputs = entry.inputs.map((input) => ({ key: input.key, qty: roundQuantity(quantity(input.qty)) }))
	return line
}

function buildRow(row) {
	return {
		fabric_row: row.fabric_row,
		colour: row.colour || null,
		yarn_qty: !row.manual_io && !row.reference_routed && (row.yarns || []).length <= 1 ? row.yarn_qty || null : null,
		entries: row.manualEntry
			? routeEntries(row).filter((entry) => quantity(entry.qty) > 0).map(buildManualEntry)
			: row.entries.filter((entry) => quantity(entry.qty) > 0).map((entry) => buildEntry(entry, row.manual_io)),
	}
}

export function buildFabricPayload(context, rows) {
	return { source_process: fabricSourceProcess(context), rows: rows.map(buildRow).filter((row) => row.entries.length) }
}

export function fabricPlanningHint(row, entry) {
	if (entry.source_process) return fabricSourceHint(entry)
	if (row.kind !== "knitting" || entry.program == null) return ""
	return `Program ${displayQuantity(entry.program)} · Ordered ${displayQuantity(entry.ordered)} · Balance ${displayQuantity(entry.balance)}`
}

function fabricSourceHint(entry) {
	const hint = `Available from ${entry.source_process} GRNs: ${displayQuantity(entry.source_available)} Kg`
	return entry.source_shared ? `${hint} · Shared input — allocate it across these rows` : hint
}

export function fabricYarnTotals(row) {
	if (!row.manual_io) return legacyYarnTotals(row)
	const items = new Map()
	const inputs = row.manualEntry ? selectedManualEntry(row).manualDeliverables : row.entries.flatMap((entry) => entry.inputs)
	for (const input of inputs) items.set(input.item, (items.get(input.item) || 0) + quantity(input.qty))
	return yarnTotals([...items].map(([item, total]) => ({ item, qty: total })))
}

function legacyYarnTotals(row) {
	const total = quantity(row.yarn_qty)
	const items = (row.yarns || []).map((yarn) => ({ item: yarn.yarn_item, qty: roundCalculation(total * quantity(yarn.ratio) / 100) }))
	return yarnTotals(items)
}

function yarnTotals(items) {
	return {
		items: items.map((item) => ({ ...item, qty: roundCalculation(item.qty) })),
		total: roundCalculation(items.reduce((sum, item) => sum + item.qty, 0)),
	}
}

import assert from "node:assert/strict"
import test, { mock } from "node:test"

import {
	AUTOSAVE_DELAY, CUTTING_COLUMNS, createAutosave, cuttingInputValue, cuttingSaveField, isCuttingInput, mergeCuttingRows, savingLabel,
} from "../src/departments/planning/time-and-action/cutting-allocation/cuttingAllocation.js"
import { cellText, getSheetColumns } from "../src/departments/planning/time-and-action/sheet/sheetColumns.js"

const flush = () => new Promise((resolve) => setImmediate(resolve))

function autosave(reply = (name, values) => ({ rows: [{ name, ...values }] })) {
	const calls = []
	const saved = []
	const errors = []
	const saver = createAutosave({
		save: async (name, values) => {
			calls.push([name, { ...values }])
			return reply(name, values)
		},
		onSaved: (payload) => saved.push(payload),
		onError: (name, error) => errors.push([name, error.message]),
	})
	return { saver, calls, saved, errors }
}

test("columns follow the sheet: type, priority, read-only cutting qty, target, duration, start, end, dispatch; no fixed start column", () => {
	assert.deepEqual(CUTTING_COLUMNS.map((column) => column.key), [
		"cutting_type", "cutting_priority", "cutting_qty", "cutting_target", "cutting_duration",
		"planned_cutting_start_date", "planned_cutting_end_date", "planned_cutting_dispatch_date",
	])
	assert.deepEqual(CUTTING_COLUMNS.filter((column) => column.editable).map((column) => column.key), [
		"cutting_type", "cutting_priority", "cutting_target",
	])
	const cuttingQty = CUTTING_COLUMNS.find((column) => column.key === "cutting_qty")
	assert.equal(cuttingQty.label, "Cutting Qty")
	assert.equal(isCuttingInput(cuttingQty, { is_cutting_start: true }), false)
	assert.equal(cellText(cuttingQty, { cutting_qty: 2018 }), "2,018")
	assert.equal(getSheetColumns([]).filter((column) => column.key === "cutting_qty").length, 1)
	const keys = getSheetColumns([{ action: "CUTTING" }]).map((column) => column.key)
	assert.ok(keys.indexOf("cutting_type") > keys.indexOf("qty") && keys.indexOf("cutting_type") < keys.indexOf("CUTTING::planned"))
})

test("only the queue's first T&A types its Start, saved as the fixed cutting start", () => {
	const start = CUTTING_COLUMNS.find((column) => column.key === "planned_cutting_start_date")
	const priority = CUTTING_COLUMNS.find((column) => column.key === "cutting_priority")
	assert.equal(isCuttingInput(start, { is_cutting_start: true }), true)
	assert.equal(isCuttingInput(start, { is_cutting_start: false }), false)
	assert.equal(isCuttingInput(priority, {}), true)
	assert.equal(cuttingSaveField(start), "fixed_cutting_start_date")
	assert.equal(cuttingSaveField(priority), "cutting_priority")
	const rows = [{ name: "A", is_cutting_start: false }]
	mergeCuttingRows(rows, [{ name: "A", is_cutting_start: true, planned_cutting_start_date: "2026-12-01" }])
	assert.deepEqual(rows[0], { name: "A", is_cutting_start: true, planned_cutting_start_date: "2026-12-01" })
})

test("cutting cells show DD-MM-YYYY dates and a two-decimal duration", () => {
	const byKey = Object.fromEntries(CUTTING_COLUMNS.map((column) => [column.key, column]))
	const row = { cutting_duration: 6.6, planned_cutting_end_date: "2026-07-02", cutting_duration_zero: 0 }
	assert.equal(cellText(byKey.planned_cutting_end_date, row), "02-07-2026")
	assert.equal(cellText(byKey.cutting_duration, row), "6.60")
	assert.equal(cellText(byKey.cutting_duration, { cutting_duration: 0 }), "")
})

test("typed input becomes the saved value: blank numbers and dates are null", () => {
	assert.equal(cuttingInputValue({ input: "number" }, "4000"), 4000)
	assert.equal(cuttingInputValue({ input: "number" }, ""), null)
	assert.equal(cuttingInputValue({ input: "date" }, ""), null)
	assert.equal(cuttingInputValue({ input: "select" }, "Manual"), "Manual")
	assert.equal(cuttingInputValue({ input: "select" }, ""), null)
})

test("saves once, 800 ms after the last edit, with every field edited in the pause", async () => {
	mock.timers.enable({ apis: ["setTimeout"] })
	try {
		const { saver, calls } = autosave()
		saver.queue("TA-1", "cutting_priority", 3)
		mock.timers.tick(500)
		saver.queue("TA-1", "cutting_target", 4000)
		mock.timers.tick(AUTOSAVE_DELAY - 1)
		assert.equal(calls.length, 0)
		assert.equal(saver.state["TA-1"], "pending")
		mock.timers.tick(1)
		assert.deepEqual(calls, [["TA-1", { cutting_priority: 3, cutting_target: 4000 }]])
		assert.equal(saver.state["TA-1"], "saving")
		await flush()
		assert.equal(saver.state["TA-1"], "saved")
	} finally {
		mock.timers.reset()
	}
})

test("each T&A has its own pause and save", () => {
	mock.timers.enable({ apis: ["setTimeout"] })
	try {
		const { saver, calls } = autosave()
		saver.queue("TA-1", "cutting_priority", 1)
		saver.queue("TA-2", "cutting_priority", 2)
		mock.timers.tick(AUTOSAVE_DELAY)
		assert.deepEqual(calls.map(([name]) => name).sort(), ["TA-1", "TA-2"])
	} finally {
		mock.timers.reset()
	}
})

test("an edit made while saving is saved after that save returns", async () => {
	mock.timers.enable({ apis: ["setTimeout"] })
	try {
		let release
		const calls = []
		const saver = createAutosave({
			save: (name, values) => {
				calls.push({ ...values })
				return new Promise((resolve) => { release = () => resolve({ rows: [] }) })
			},
		})
		saver.queue("TA-1", "cutting_priority", 1)
		mock.timers.tick(AUTOSAVE_DELAY)
		saver.queue("TA-1", "cutting_priority", 2)
		mock.timers.tick(AUTOSAVE_DELAY)
		assert.equal(calls.length, 1)
		release()
		await flush()
		assert.deepEqual(calls, [{ cutting_priority: 1 }, { cutting_priority: 2 }])
	} finally {
		mock.timers.reset()
	}
})

test("settle sends queued edits at once and resolves when every save is done", async () => {
	mock.timers.enable({ apis: ["setTimeout"] })
	try {
		const calls = []
		const saver = createAutosave({ save: async (name, values) => { calls.push([name, { ...values }]); return { rows: [] } } })
		saver.queue("TA-1", "cutting_priority", 1)
		saver.queue("TA-2", "cutting_target", 4000)
		await saver.settle()
		assert.deepEqual(calls, [["TA-1", { cutting_priority: 1 }], ["TA-2", { cutting_target: 4000 }]])
		assert.deepEqual({ ...saver.state }, { "TA-1": "saved", "TA-2": "saved" })
		mock.timers.tick(AUTOSAVE_DELAY)
		await flush()
		assert.equal(calls.length, 2)
		await saver.settle()
	} finally {
		mock.timers.reset()
	}
})

test("a failed save keeps the error state and reports it", async () => {
	mock.timers.enable({ apis: ["setTimeout"] })
	try {
		const { saver, errors } = autosave(() => { throw new Error("Cutting Target cannot be negative.") })
		saver.queue("TA-1", "cutting_target", -1)
		mock.timers.tick(AUTOSAVE_DELAY)
		await flush()
		assert.equal(saver.state["TA-1"], "error")
		assert.deepEqual(errors, [["TA-1", "Cutting Target cannot be negative."]])
	} finally {
		mock.timers.reset()
	}
})

test("the reply's computed dates and renumbered Serial No replace the rows' and other typed inputs stay as typed", () => {
	const rows = [{ name: "TA-1", lot: "L1", cutting_priority: 1 }, { name: "TA-2", lot: "L2", cutting_priority: 25 }]
	const merged = mergeCuttingRows(rows, [{ name: "TA-2", cutting_priority: 2, cutting_target: 900, cutting_duration: 1.5, planned_cutting_start_date: "2026-12-04" }])
	assert.equal(merged, rows)
	assert.deepEqual(rows[1], { name: "TA-2", lot: "L2", cutting_priority: 2, cutting_duration: 1.5, planned_cutting_start_date: "2026-12-04" })
	assert.deepEqual(rows[0], { name: "TA-1", lot: "L1", cutting_priority: 1 })
})

test("indicator text: saving wins over saved, errors are named", () => {
	assert.equal(savingLabel({}), "")
	assert.equal(savingLabel({ a: "saved" }), "All changes saved")
	assert.equal(savingLabel({ a: "saved", b: "saving" }), "Saving…")
	assert.equal(savingLabel({ a: "pending" }), "Saving…")
	assert.equal(savingLabel({ a: "error" }), "Not saved")
})

test("the sheet edits cutting inputs in place only with write access, and the update editor has no cutting card", async () => {
	const { readFileSync } = await import("node:fs")
	const source = (path) => readFileSync(new URL(`../src/departments/planning/time-and-action/${path}`, import.meta.url), "utf8")
	assert.match(source("sheet/SheetGrid.vue"), /<CuttingCell v-if="isInput\(column, row\)"/)
	assert.match(source("sheet/SheetGrid.vue"), /props.canEdit && isCuttingInput\(column, row\) && \(column.key !== "cutting_priority" \|\| props.canEditSerialNo\)/)
	assert.match(source("sheet/TimeAndActionSheet.vue"), /canEditSerialNo.value = Boolean\(payload\?.can_edit_allocation\)/)
	assert.match(source("sheet/CuttingSheetView.vue"), /:can-edit-serial-no="canEditSerialNo"/)
	assert.match(source("sheet/TimeAndActionSheet.vue"), /:can-edit="canEditCutting"/)
	assert.match(source("sheet/CuttingSheetView.vue"), /:can-edit="canEdit"/)
	assert.match(source("sheet/TimeAndActionSheet.vue"), /role="status" aria-live="polite"/)
	assert.doesNotMatch(source("TimeAndActionEditor.vue"), /CuttingAllocation|Cutting Duration/)
	assert.doesNotMatch(source("cutting-allocation/CuttingCell.vue"), /\stitle=/)
})

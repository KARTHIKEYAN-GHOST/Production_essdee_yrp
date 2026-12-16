import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"
import { datetimeRangeValue, isReversedRange } from "../src/components/common/listDateRangeFilters.js"
import { parseTypedDatetime } from "../src/utils/dateFormat.js"

const tick = async () => { await new Promise(resolve => setImmediate(resolve)); await Vue.nextTick() }
const stub = name => (props, { slots }) => Vue.h(name, props, slots?.default?.())
const source = (path) => readFileSync(new URL(path, import.meta.url), "utf8")
const stamp = (date) => date && `${date.getFullYear()}-${date.getMonth() + 1}-${date.getDate()} ${date.getHours()}:${date.getMinutes()}:${date.getSeconds()}`

test("typed datetimes parse day-first with HH:mm, and a date alone takes the default time", () => {
	assert.equal(stamp(parseTypedDatetime("16-12-2026 09:00")), "2026-12-16 9:0:0")
	assert.equal(stamp(parseTypedDatetime("16/12/2026 9:05")), "2026-12-16 9:5:0")
	assert.equal(stamp(parseTypedDatetime("16-12-2026 18:30:15")), "2026-12-16 18:30:15")
	assert.equal(stamp(parseTypedDatetime("16-12-2026")), "2026-12-16 0:0:0")
	assert.equal(stamp(parseTypedDatetime("16-12-2026", "23:59")), "2026-12-16 23:59:0")
	assert.equal(parseTypedDatetime("16-12-2026 24:00"), null)
	assert.equal(parseTypedDatetime("16-12-2026 09:60"), null)
	assert.equal(parseTypedDatetime("31-02-2026 09:00"), null)
	assert.equal(parseTypedDatetime(""), null)
})

test("a datetime range sends the exact From and To, To covering its whole minute", () => {
	const from = new Date(2026, 11, 16, 9, 0)
	const to = new Date(2026, 11, 16, 18, 0)
	assert.deepEqual(datetimeRangeValue([from, to]), ["2026-12-16 09:00:00", "2026-12-16 18:00:59"])
	assert.deepEqual(datetimeRangeValue([from, null]), ["2026-12-16 09:00:00", ""])
	assert.deepEqual(datetimeRangeValue("bad"), ["", ""])
})

test("only a To earlier than From (as a datetime, not by date) is reversed", () => {
	const nine = new Date(2026, 11, 16, 9, 0)
	const six = new Date(2026, 11, 16, 18, 0)
	assert.equal(isReversedRange(nine, six), false)
	assert.equal(isReversedRange(nine, new Date(nine)), false)
	assert.equal(isReversedRange(six, nine), true)
	assert.equal(isReversedRange(nine, null), false)
})

function mountRange(modelValue, onUpdate) {
	const Component = loadComponent("frontend/src/components/common/DateTimeRangeFilter.vue", {
		"./DateTimeField.vue": stub("date-time-field"),
	})
	return mountComponent(Component, { modelValue, label: "Created On", "onUpdate:modelValue": onUpdate })
}

test("From and To are separate single datetime pickers with typed HH:mm and start/end-of-day defaults", async () => {
	const updates = []
	const from = new Date(2026, 11, 16, 9, 0)
	const root = mountRange([from, null], (value) => updates.push(value))
	await tick()
	const [fromField, toField] = findNodes(root, node => node.type === "date-time-field")
	assert.equal(fromField.props.label, "From")
	assert.equal(toField.props.label, "To")
	for (const field of [fromField, toField]) {
		assert.equal(field.props["selection-mode"], undefined)
		assert.ok("typed-time" in field.props)
		assert.equal(field.props["show-seconds"], false)
		assert.equal(field.props["value-type"], "date")
	}
	assert.equal(fromField.props["default-time"], "00:00")
	assert.equal(toField.props["default-time"], "23:59")
	assert.equal(fromField.props["model-value"], from)

	const sameDayEvening = new Date(2026, 11, 16, 18, 0)
	toField.props["onUpdate:modelValue"](sameDayEvening)
	assert.deepEqual(updates.at(-1), [from, sameDayEvening])
})

test("a To earlier than From is flagged, not blocked", async () => {
	const root = mountRange([new Date(2026, 11, 16, 18, 0), new Date(2026, 11, 16, 9, 0)], () => {})
	await tick()
	const toField = findNodes(root, node => node.type === "date-time-field")[1]
	assert.equal(toField.props.invalid, true)
	assert.match(toField.props.error, /earlier than From/)
})

test("the list filter uses the From/To range for Datetime Between and sends exact datetimes", () => {
	const filters = source("../src/components/common/ListviewFilters.vue")
	assert.match(filters, /<DateTimeRangeFilter\s+v-else-if="usesDateRangeEditor\(row\) && fieldFor\(row\)\?\.fieldtype === 'Datetime'"/)
	assert.doesNotMatch(filters, /<DateTimeField[^>]*selection-mode="range"/)
	assert.match(filters, /datetimeRangeValue\(value\)/)
})

test("datetime pickers can type the time and start a fresh pick at the default time", () => {
	const field = source("../src/components/common/TemporalFieldBase.vue")
	assert.match(field, /typedTime: \{ type: Boolean, default: false \}/)
	assert.match(field, /defaultTime: \{ type: String, default: "" \}/)
	assert.match(field, /parseTypedDatetime\(text, props\.defaultTime\)/)
	assert.match(field, /@show="onShow"/)
})

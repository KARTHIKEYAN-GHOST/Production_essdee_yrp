import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

import { stockCellValue } from "../src/components/reports/reportUtils.js"
import { formatDocumentOverviewValue } from "../src/utils/documentOverview.js"
import {
	formatDatesInText,
	formatDisplayByFieldtype,
	formatDisplayDate,
	formatDisplayDatetime,
	getDateParts,
	parseTypedDate,
} from "../src/utils/dateFormat.js"
import { formatFullDateTime } from "../src/utils/prettyDate.js"

const source = (path) => readFileSync(new URL(path, import.meta.url), "utf8")

test("dates display as DD-MM-YYYY from ISO strings, datetimes, Date objects and display strings", () => {
	assert.equal(formatDisplayDate("2026-10-23"), "23-10-2026")
	assert.equal(formatDisplayDate("2026-10-23 14:05:09.123456"), "23-10-2026")
	assert.equal(formatDisplayDate("2026-10-23T14:05:09"), "23-10-2026")
	assert.equal(formatDisplayDate(new Date(2026, 9, 3, 8, 4)), "03-10-2026")
	assert.equal(formatDisplayDate("23-10-2026"), "23-10-2026")
})

test("empty dates use the fallback and unparseable text is left alone", () => {
	assert.equal(formatDisplayDate(null), "—")
	assert.equal(formatDisplayDate(undefined), "—")
	assert.equal(formatDisplayDate(""), "—")
	assert.equal(formatDisplayDate("", ""), "")
	assert.equal(formatDisplayDate("Not set"), "Not set")
	assert.equal(formatDisplayDate(new Date("invalid")), "—")
	assert.equal(getDateParts(new Date("invalid")), null)
})

test("datetimes display as DD-MM-YYYY HH:mm, with seconds on request", () => {
	assert.equal(formatDisplayDatetime("2026-10-23 14:05:09.123456"), "23-10-2026 14:05")
	assert.equal(formatDisplayDatetime("2026-10-23T09:05"), "23-10-2026 09:05")
	assert.equal(formatDisplayDatetime("2026-10-23 9:05:07", { seconds: true }), "23-10-2026 09:05:07")
	assert.equal(formatDisplayDatetime(new Date(2026, 9, 23, 7, 3, 4)), "23-10-2026 07:03")
	assert.equal(formatDisplayDatetime("2026-10-23"), "23-10-2026")
	assert.equal(formatDisplayDatetime("23-10-2026 14:05:09"), "23-10-2026 14:05")
	assert.equal(formatDisplayDatetime(null), "—")
	assert.equal(formatDisplayDatetime("", { fallback: "" }), "")
})

test("fieldtype dispatch formats Date and Datetime only", () => {
	assert.equal(formatDisplayByFieldtype("2026-10-23 14:05:09", "Date"), "23-10-2026")
	assert.equal(formatDisplayByFieldtype("2026-10-23 14:05:09", "Datetime"), "23-10-2026 14:05")
	assert.equal(formatDisplayByFieldtype("2026-10-23", "Data"), "2026-10-23")
	assert.equal(formatDisplayByFieldtype("", "Date", { fallback: "" }), "")
})

test("ISO dates embedded in text become DD-MM-YYYY without touching document names", () => {
	assert.equal(formatDatesInText("Lot report 2026-10-01 to 2026-10-23"), "Lot report 01-10-2026 to 23-10-2026")
	assert.equal(formatDatesInText("Posted on 2026-10-23 14:05:09."), "Posted on 23-10-2026 14:05:09.")
	assert.equal(formatDatesInText("PO-2026-10-23-0001 and SE-2026-00012"), "PO-2026-10-23-0001 and SE-2026-00012")
	assert.equal(formatDatesInText(null), null)
})

test("shared formatters route through the date helper", () => {
	assert.equal(formatFullDateTime("2026-10-22 09:05:07.947516"), "22-10-2026 09:05:07")
	assert.equal(formatFullDateTime("bad"), "")
	assert.equal(stockCellValue("2026-10-23", { fieldtype: "Date" }), "23-10-2026")
	assert.equal(stockCellValue("2026-10-23 14:05:09", { fieldtype: "Datetime" }), "23-10-2026 14:05")
	assert.equal(stockCellValue("2026-10-23", { fieldtype: "Data" }), "2026-10-23")
})

test("stock balance Last Outward shows the server text or a dash", () => {
	const column = { fieldname: "last_outward", fieldtype: "Data" }
	assert.equal(stockCellValue("12 · 10-12-2026", column), "12 · 10-12-2026")
	assert.equal(stockCellValue("", column), "—")
	assert.equal(formatDocumentOverviewValue({ fieldtype: "Date", value: "2026-10-23" }), "23-10-2026")
	assert.equal(formatDocumentOverviewValue({ fieldtype: "Datetime", value: "2026-10-23 14:05:09" }), "23-10-2026 14:05")
})

test("shared list, side panel and transaction dialog use the date helper", () => {
	assert.match(source("../src/components/common/ListView.vue"), /\["Date", "Datetime"\]\.includes\(column\.fieldtype\)\) return formatDisplayByFieldtype\(value, column\.fieldtype\)/)
	assert.match(source("../src/components/common/DocumentSidePanel.vue"), /formatDisplayDatetime\(doc\.modified\)/)
	const dialog = source("../src/components/documents/DocumentTransactionDialog.vue")
	assert.match(dialog, /Updated \{\{ formatDisplayDatetime\(payload\.record\.modified\) \}\}/)
	assert.doesNotMatch(dialog, /function formatDate/)
	assert.match(source("../src/components/common/TemporalFieldBase.vue"), /const dateFormat = computed\(\(\) => "dd-mm-yy"\)/)
})

test("typed day-first dates parse with /, -, . or space and 2-digit years", () => {
	const iso = (value) => value && `${value.getFullYear()}-${value.getMonth() + 1}-${value.getDate()}`
	assert.equal(iso(parseTypedDate("07/12/2026")), "2026-12-7")
	assert.equal(iso(parseTypedDate("07-12-2026")), "2026-12-7")
	assert.equal(iso(parseTypedDate("7.12.26")), "2026-12-7")
	assert.equal(iso(parseTypedDate(" 1/2/30 ")), "2030-2-1")
	assert.equal(parseTypedDate("31/02/2026"), null)
	assert.equal(parseTypedDate("2026-12-07"), null)
	assert.equal(parseTypedDate("07/12/202"), null)
	assert.equal(parseTypedDate(""), null)
})

test("date fields commit typed dates on blur and Enter; Desk T&A Update accepts typed dates", () => {
	const field = source("../src/components/common/TemporalFieldBase.vue")
	assert.match(field, /@input="onInput"/)
	assert.match(field, /commitTypedDate\(event\?\.value \|\| typedText\)/)
	assert.match(field, /@blur="onBlur"/)
	assert.match(field, /@keydown="onKeydown"/)
	assert.match(field, /parseTypedDate\(text\)/)
	assert.match(source("../../essdee_yrp/public/js/TimeAndAction/TandAUpdate.vue"), /:text-input="\{ format: parseTypedDate \}"/)
})

import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import { itemListFilters } from "../src/departments/purchase/purchaseViews.js"

test("default item list shows every enabled item regardless of is_purchase_item", () => {
	assert.deepEqual(itemListFilters(), [["disabled", "=", 0]])
	assert.deepEqual(itemListFilters("all"), [["disabled", "=", 0]])
})

test("disabled mode shows only disabled items", () => {
	assert.deepEqual(itemListFilters("disabled"), [["disabled", "=", 1]])
})

test("items list defaults to the all mode without a purchase-only option", () => {
	const source = readFileSync(new URL("../src/departments/purchase/ItemsList.vue", import.meta.url), "utf8")
	assert.match(source, /const mode = ref\("all"\)/)
	assert.doesNotMatch(source, /is_purchase_item|value: "purchase"/)
})

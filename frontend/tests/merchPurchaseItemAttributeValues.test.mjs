import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

import { ITEM_ATTRIBUTE_VALUE_DOCTYPE, ITEM_ATTRIBUTE_VALUES_PATH } from "../src/departments/merch-purchase/item-attribute-value/itemAttributeValueViews.js"
import { MERCH_PURCHASE_ROUTES } from "../src/departments/merch-purchase/merchPurchaseRoutes.js"
import { merchPurchaseLauncherItems } from "../src/departments/merch-purchase/merchPurchaseViews.js"
import { visibleMerchLauncherItems } from "../src/departments/merch/merchViews.js"
import { getListDoctype } from "../src/router/listPermission.js"

const source = (path) => readFileSync(new URL(path, import.meta.url), "utf8")

test("Merch & Purchase shows an Item Attribute Value card before Reports, gated by its section", () => {
	const items = merchPurchaseLauncherItems()
	const keys = items.map((item) => item.key)
	assert.equal(keys.at(-2), "item_attribute_values")
	assert.equal(items.at(-2).to, ITEM_ATTRIBUTE_VALUES_PATH)
	assert.deepEqual(visibleMerchLauncherItems({ item_attribute_values: { can_read: false } }, items), [])
	assert.equal(visibleMerchLauncherItems({ item_attribute_values: { can_read: true } }, items)[0].key, "item_attribute_values")
})

test("the Item Attribute Value list needs read permission on its DocType", () => {
	assert.equal(getListDoctype(ITEM_ATTRIBUTE_VALUES_PATH), ITEM_ATTRIBUTE_VALUE_DOCTYPE)
})

test("list, new and record routes stay inside Merch & Purchase", () => {
	const router = source("../src/router/index.js")
	assert.match(router, /path: "\/merch-purchase\/item-attribute-values", name: MERCH_PURCHASE_ROUTES\.itemAttributeValues,/)
	assert.match(router, /path: "\/merch-purchase\/item-attribute-values\/new", name: MERCH_PURCHASE_ROUTES\.itemAttributeValueNew,/)
	assert.match(router, /path: "\/merch-purchase\/item-attribute-values\/:valueId", name: MERCH_PURCHASE_ROUTES\.itemAttributeValue,.*props: true/)
	assert.ok(MERCH_PURCHASE_ROUTES.itemAttributeValue)
})

test("the list filters by Attribute and New takes the filtered Attribute", () => {
	const list = source("../src/departments/merch-purchase/item-attribute-value/ItemAttributeValuesList.vue")
	assert.match(list, /:quick-filter-fields="ITEM_ATTRIBUTE_VALUE_FILTER_FIELDS"/)
	assert.match(source("../src/departments/merch-purchase/item-attribute-value/itemAttributeValueViews.js"), /ITEM_ATTRIBUTE_VALUE_FILTER_FIELDS = \["attribute_name"\]/)
	assert.match(source("../src/components/common/ListView.vue"), /inStandardFilter: Boolean\(field\.in_standard_filter\) \|\| props\.quickFilterFields\.includes\(field\.fieldname\)/)
	assert.match(source("../src/departments/merch-purchase/item-attribute-value/ItemAttributeValuePage.vue"), /takeNewDocumentDefaults\(ITEM_ATTRIBUTE_VALUE_DOCTYPE\)/)
})

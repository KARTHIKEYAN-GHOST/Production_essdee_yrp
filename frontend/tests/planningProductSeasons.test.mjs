import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

import { PLANNING_ROUTES } from "../src/departments/planning/planningRoutes.js"
import { PLANNING_WORKSPACES, visiblePlanningWorkspaces } from "../src/departments/planning/planningViews.js"
import {
	PRODUCT_SEASON_DOCTYPE,
	PRODUCT_SEASON_LIST_COLUMNS,
	PRODUCT_SEASONS_PATH,
} from "../src/departments/planning/product-season/productSeasonViews.js"
import { departments, getWorkspacePaths } from "../src/departments/registry.js"
import { getListDoctype } from "../src/router/listPermission.js"
import { webDocumentPath } from "../src/router/webDocumentRoutes.js"

const source = (path) => readFileSync(new URL(path, import.meta.url), "utf8")

test("Planning shows a Product Season card before Reports, gated by Product Season read", () => {
	const keys = PLANNING_WORKSPACES.map((item) => item.key)
	assert.equal(keys.at(-2), "product_seasons")
	const card = PLANNING_WORKSPACES.find((item) => item.key === "product_seasons")
	assert.equal(card.label, "Product Season")
	assert.equal(card.to, PRODUCT_SEASONS_PATH)
	assert.deepEqual(visiblePlanningWorkspaces({ product_seasons: { can_read: true } }).map((item) => item.to), [PRODUCT_SEASONS_PATH])
	assert.deepEqual(visiblePlanningWorkspaces({ product_seasons: { can_read: false } }), [])
	const planning = departments.find((department) => department.key === "planning")
	assert.equal(getWorkspacePaths(planning).product_seasons.includes(PRODUCT_SEASONS_PATH), true)
})

test("the Product Season list needs read permission on SD YRP Product Season", () => {
	assert.equal(getListDoctype(PRODUCT_SEASONS_PATH), PRODUCT_SEASON_DOCTYPE)
})

test("list, new and record routes stay inside Planning and document links point there", () => {
	const router = source("../src/router/index.js")
	assert.match(router, /path: "\/planning\/product-seasons", name: PLANNING_ROUTES\.productSeasons,/)
	assert.match(router, /path: "\/planning\/product-seasons\/new", name: PLANNING_ROUTES\.productSeasonNew,/)
	assert.match(router, /path: "\/planning\/product-seasons\/:seasonId", name: PLANNING_ROUTES\.productSeason,.*props: true/)
	assert.equal(webDocumentPath(PRODUCT_SEASON_DOCTYPE, "Summer 26", "/web/planning"), "/web/planning/product-seasons/Summer%2026")
})

test("list is full width and page creates new seasons while renaming saved seasons via Frappe rename", () => {
	const list = source("../src/departments/planning/product-season/ProductSeasonsList.vue")
	assert.match(list, /full-width/)
	assert.match(list, /:doctype="PRODUCT_SEASON_DOCTYPE"/)
	assert.match(list, /canCreateDoctype\(PRODUCT_SEASON_DOCTYPE\)/)
	assert.deepEqual(PRODUCT_SEASON_LIST_COLUMNS, ["owner", "creation", "modified"])

	const page = source("../src/departments/planning/product-season/ProductSeasonPage.vue")
	assert.match(page, /<FormView :doctype="PRODUCT_SEASON_DOCTYPE" :name="seasonId"/)
	assert.match(page, /readonly = computed\(\(\) => Boolean\(props\.seasonId\) \|\| !canCreateDoctype\(PRODUCT_SEASON_DOCTYPE\)\)/)
	assert.match(page, /useRenameAction\(\(\) => \[PRODUCT_SEASON_DOCTYPE, props\.seasonId\]\)/)
	assert.match(page, /<DocumentRenameDialog v-if="renameAction"/)
	assert.match(page, /<DocumentDeleteButton v-if="seasonId"/)
	assert.match(page, /<DocumentActionStrip :doctype="PRODUCT_SEASON_DOCTYPE" :docname="seasonId"/)
})

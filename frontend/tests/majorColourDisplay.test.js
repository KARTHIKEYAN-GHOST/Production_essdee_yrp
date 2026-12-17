import assert from "node:assert/strict"
import test from "node:test"

import { Vue, findNodes, loadComponent, mountComponent } from "../../scripts/helpers/vue_renderer.mjs"
import * as workOrderTotals from "../src/departments/fabric-store/workOrderTotals.js"
import { attributeDisplay, majorColour } from "../src/utils/attributeDisplay.js"
import { attributeValue } from "../src/components/reports/reportUtils.js"

const Link = { props: ["name", "label"], setup: (props) => () => Vue.h("span", props.label || props.name) }
const textContent = (node) => node.type === "comment" ? "" : node.text + node.children.map(textContent).join("")
const row = (colour, major) => ({ name: "Vest", attributes: { Panel: "Front", Colour: colour }, set_combination: `{\n "major_colour": "${major}"\n}`, values: { S: { qty: 5 } } })

test("Colour shows the major colour from the saved set combination when it differs", () => {
	assert.equal(attributeDisplay(row("White", "Wine"), "Colour"), "White (Wine)")
	assert.equal(attributeDisplay(row("Wine", "Wine"), "Colour"), "Wine")
	assert.equal(attributeDisplay(row("White", "Wine"), "Panel"), "Front")
	assert.equal(majorColour({ set_combination: { major_colour: "Navy" } }), "Navy")
	assert.equal(majorColour({ set_combination: "bad json" }), "")
	assert.equal(attributeValue(row("White", "Wine"), "Colour"), "White (Wine)")
})

test("Work Order matrix rows show the major colour beside the colour", () => {
	const Matrix = loadComponent("frontend/src/departments/fabric-store/WorkOrderItemMatrix.vue", { "../../components/common/DocumentLink.vue": Link, "./workOrderTotals.js": workOrderTotals })
	const root = mountComponent(Matrix, { groups: [{ attributes: ["Panel", "Colour"], primary_attribute: "Size", primary_attribute_values: ["S"], items: [row("White", "Wine"), row("White", "Olive")] }] })
	const text = textContent(root)
	assert.match(text, /White \(Wine\)/)
	assert.match(text, /White \(Olive\)/)
})

test("Delivery Challan stock matrix rows show the major colour beside the colour", () => {
	const Matrix = loadComponent("frontend/src/components/stock/StockItemMatrix.vue", {
		"../common/DocumentLink.vue": Link, "../../utils/linkTarget.js": { linkFieldTarget: () => "" },
		"../../engine/stock/groupItemsForDisplay.js": { groupItemsForDisplay: (groups) => groups },
		"../../utils/stockItemComposer.js": { formatTaxPercent: (value) => value, stockRateLabels: {} },
		"../../engine/stock/stockItemTotals.js": { cellAmount: () => 0, getUomTotals: () => [], rowAmount: () => 0 },
		"../../engine/stock/secondaryQuantities.js": { formatSecondaryQuantities: () => "" },
	})
	const root = mountComponent(Matrix, { doctype: "YRP Delivery Challan", groups: [{ attributes: ["Panel", "Colour"], primary_attribute: "Size", primary_attribute_values: ["S"], items: [row("White", "Airforce Navy")] }] })
	const cells = findNodes(root, (node) => node.type === "td").map(textContent)
	assert.ok(cells.some((cell) => cell.includes("White (Airforce Navy)")), cells.join(" | "))
})

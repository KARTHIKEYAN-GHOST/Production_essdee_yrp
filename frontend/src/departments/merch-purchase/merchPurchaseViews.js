import { ITEM_ATTRIBUTE_VALUES_PATH } from "./item-attribute-value/itemAttributeValueViews.js"
import { storeWorkspaces } from "../fabric-store/storeWorkspaces.js"
import { merchLauncherItems } from "../merch/merchViews.js"
import { PURCHASE_REPORT_KEYS, PURCHASE_STORE_WORKSPACE_KEYS, purchaseLauncherItems } from "../purchase/purchaseViews.js"

export const MERCH_PURCHASE_REPORTS_PATH = "/merch-purchase/reports"

/** Merch cards, then the Purchase cards Merch lacks, then one combined Reports card. */
export function merchPurchaseLauncherItems() {
	const purchaseStore = storeWorkspaces("/purchase", PURCHASE_REPORT_KEYS).filter((item) => PURCHASE_STORE_WORKSPACE_KEYS.includes(item.key))
	const items = [...merchLauncherItems(), ...purchaseLauncherItems(), ...purchaseStore].filter((item) => item.key !== "reports")
	return [
		...items.filter((item, index) => items.findIndex((other) => other.key === item.key) === index).map((item) => item.key === "lots" ? { ...item, to: "/merch-purchase/lots" } : item.key === "po_material_requests" ? { ...item, to: "/merch-purchase/po-material-requests" } : item),
		{
			key: "item_attribute_values",
			label: "Item Attribute Value",
			description: "Create attribute values for each Item Attribute.",
			icon: "pi pi-tags",
			to: ITEM_ATTRIBUTE_VALUES_PATH,
		},
		{
			key: "reports",
			label: "Reports",
			description: "Merch and Purchase reports in one place.",
			icon: "pi pi-chart-bar",
			to: MERCH_PURCHASE_REPORTS_PATH,
		},
	]
}

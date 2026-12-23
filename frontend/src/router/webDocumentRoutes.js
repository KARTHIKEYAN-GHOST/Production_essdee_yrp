const recordRoutes = {
	"SD YRP Essdee Quality Inspection": (name) => `/web/quality/inspections/${encodeURIComponent(name)}`,
	"Item": (name) => `/web/purchase/items/${encodeURIComponent(name)}`,
	"YRP Production Order": (name) => `/web/sales/production-orders/${encodeURIComponent(name)}`,
	"SD YRP Cutting Order": (name) => `/web/cutting/orders/${encodeURIComponent(name)}`,
	"SD YRP Cutting Bulk Lay Sheets": (name) => `/web/cutting/bulk-lay-sheets/${encodeURIComponent(name)}`,
	"SD YRP Cutting Laysheet Planner": (name) => `/web/cutting/lay-sheet-planner/${encodeURIComponent(name)}`,
	"YRP Debit": (name) => `/web/accounts/debits/${encodeURIComponent(name)}`,
	"SD YRP Lot": (name) => `/web/purchase/lots/${encodeURIComponent(name)}`,
	"YRP Work Order": (name) => `/web/fabric-store/work-orders/${encodeURIComponent(name)}`,
	"Purchase Order": (name) => `/web/fabric-store/purchase-orders/${encodeURIComponent(name)}`,
	"YRP Delivery Challan": (name) => `/web/fabric-store/delivery-challans/${encodeURIComponent(name)}`,
	"YRP Goods Received Note": (name) => `/web/fabric-store/goods-received-notes/${encodeURIComponent(name)}`,
	"SD YRP Cutting Plan": (name) => `/web/cutting/plans/${encodeURIComponent(name)}`,
	"SD YRP Finishing Plan": (name) => `/web/finishing/plans/${encodeURIComponent(name)}`,
	"SD YRP Finishing Plan Dispatch": (name) => `/web/finishing/dispatches/${encodeURIComponent(name)}`,
	"SD YRP Product": (name) => `/web/pd/products/${encodeURIComponent(name)}`,
	"SD YRP Product Release": (name) => `/web/pd/product-releases/${encodeURIComponent(name)}`,
	"SD YRP Product Season": (name) => `/web/planning/product-seasons/${encodeURIComponent(name)}`,
	"SD YRP Lotwise Item Profit": (name) => `/web/pd/lotwise-item-profits/${encodeURIComponent(name)}`,
	"YRP Purchase Invoice": (name) => `/web/accounts/purchase-invoices/${encodeURIComponent(name)}`,
	"YRP Bill Tracking": (name) => `/web/hr/bill-tracking/${encodeURIComponent(name)}`,
	"YRP Item Price": (name) => `/web/purchase/item-prices/${encodeURIComponent(name)}`,
	"YRP Item Production Detail": (name) => `/web/merch/item-production-details/${encodeURIComponent(name)}`,
	"YRP Process Cost": (name) => `/web/merch/process-costs/${encodeURIComponent(name)}`,
	"SD YRP Bulk Work Order": (name) => `/web/merch/bulk-work-orders/${encodeURIComponent(name)}`,
	"SD YRP Fabric Bill": (name) => `/web/merch/fabric-bills/${encodeURIComponent(name)}`,
	"SD YRP PO Material Request": (name) => `/web/merch-purchase/po-material-requests/${encodeURIComponent(name)}`,
	"SD YRP Material Request": (name) => `/web/fabric-store/material-requests/${encodeURIComponent(name)}`,
	"Supplier": (name) => `/web/merch/suppliers/${encodeURIComponent(name)}`,
	"YRP Stock Entry": (name) => `/web/fabric-store/stock-transfers?operation=stock_entry&name=${encodeURIComponent(name)}`,
	"YRP Stock Reconciliation": (name) => `/web/fabric-store/stock-transfers?operation=stock_reconciliation&name=${encodeURIComponent(name)}`,
	"YRP Stock Update": (name) => `/web/fabric-store/stock-transfers?operation=stock_update&name=${encodeURIComponent(name)}`,
	"SD YRP Lot Transfer": (name) => `/web/fabric-store/stock-transfers?operation=lot_transfer&name=${encodeURIComponent(name)}`,
	"SD YRP Item Conversion": (name) => `/web/fabric-store/item-conversions?name=${encodeURIComponent(name)}`,
}

/** Delivery Challan and GRN pages a Work Orders department owns under `basePath`. */
const documentRoutes = (basePath) => ({
	"YRP Delivery Challan": (name) => `/web${basePath}/delivery-challans/${encodeURIComponent(name)}`,
	"YRP Goods Received Note": (name) => `/web${basePath}/goods-received-notes/${encodeURIComponent(name)}`,
})

/** Stock Transfer modal routes a department owns under `basePath`. */
const stockTransferRoutes = (basePath) => ({
	"YRP Stock Entry": (name) => `/web${basePath}/stock-transfers?operation=stock_entry&name=${encodeURIComponent(name)}`,
	"YRP Stock Reconciliation": (name) => `/web${basePath}/stock-transfers?operation=stock_reconciliation&name=${encodeURIComponent(name)}`,
	"YRP Stock Update": (name) => `/web${basePath}/stock-transfers?operation=stock_update&name=${encodeURIComponent(name)}`,
	"SD YRP Lot Transfer": (name) => `/web${basePath}/stock-transfers?operation=lot_transfer&name=${encodeURIComponent(name)}`,
})

const itemConversionRoutes = (basePath) => ({
	"SD YRP Item Conversion": (name) => `/web${basePath}/item-conversions?name=${encodeURIComponent(name)}`,
})

const PLANNING_RECORD_ROUTES = {
	"SD YRP Lot": (name) => `/web/planning/lots/${encodeURIComponent(name)}`,
	"YRP Work Order": (name) => `/web/planning/work-orders/${encodeURIComponent(name)}`,
	"YRP Production Order": (name) => `/web/planning/production-orders/${encodeURIComponent(name)}`,
	"SD YRP Cutting Plan": (name) => `/web/planning/cutting-plans/${encodeURIComponent(name)}`,
	"SD YRP Finishing Plan": (name) => `/web/planning/finishing-plans/${encodeURIComponent(name)}`,
	"SD YRP Finishing Plan Dispatch": (name) => `/web/planning/dispatches/${encodeURIComponent(name)}`,
	"SD YRP Action Master": (name) => `/web/planning/action-masters/${encodeURIComponent(name)}`,
	"SD YRP Action Master Template": (name) => `/web/planning/action-master-templates/${encodeURIComponent(name)}`,
	...documentRoutes("/planning"),
}

const MERCH_RECORD_ROUTES = {
	"SD YRP Lot": (name) => `/web/merch/lots/${encodeURIComponent(name)}`,
	"YRP Work Order": (name) => `/web/merch/work-orders/${encodeURIComponent(name)}`,
	"SD YRP Bulk Work Order": (name) => `/web/merch/bulk-work-orders/${encodeURIComponent(name)}`,
	"SD YRP Fabric Bill": (name) => `/web/merch/fabric-bills/${encodeURIComponent(name)}`,
	"YRP Production Order": (name) => `/web/merch/production-orders/${encodeURIComponent(name)}`,
	"YRP Process Cost": (name) => `/web/merch/process-costs/${encodeURIComponent(name)}`,
	"SD YRP Cutting Plan": (name) => `/web/merch/cutting-plans/${encodeURIComponent(name)}`,
	"YRP Bill Tracking": (name) => `/web/merch/bill-tracking/${encodeURIComponent(name)}`,
	"YRP Purchase Invoice": (name) => `/web/merch/purchase-invoices/${encodeURIComponent(name)}`,
	"YRP Item Production Detail": (name) => `/web/merch/item-production-details/${encodeURIComponent(name)}`,
	"Supplier": (name) => `/web/merch/suppliers/${encodeURIComponent(name)}`,
	"SD YRP PO Material Request": (name) => `/web/merch/po-material-requests/${encodeURIComponent(name)}`,
	...documentRoutes("/merch"),
}

const lotRoute = (basePath) => (name) => `/web${basePath}/lots/${encodeURIComponent(name)}`

export const DEPARTMENT_RECORD_ROUTES = {
	"/merch-pd/lots": { ...MERCH_RECORD_ROUTES, "SD YRP Lot": lotRoute("/merch-pd"), "SD YRP PO Material Request": (name) => `/web/merch-pd/po-material-requests/${encodeURIComponent(name)}` },
	"/merch-purchase/lots": { ...MERCH_RECORD_ROUTES, "SD YRP Lot": lotRoute("/merch-purchase"), "SD YRP PO Material Request": (name) => `/web/merch-purchase/po-material-requests/${encodeURIComponent(name)}` },
	"/merch-purchase": { "SD YRP PO Material Request": (name) => `/web/merch-purchase/po-material-requests/${encodeURIComponent(name)}` },
	"/merch-pd": {
		"SD YRP PO Material Request": (name) => `/web/merch-pd/po-material-requests/${encodeURIComponent(name)}`,
		"SD YRP Work Order Assignment": (name) => `/web/merch-pd/work-order-assignments/${encodeURIComponent(name)}`,
		"YRP Work Order": (name) => `/web/merch-pd/work-order-assignments/work-orders/${encodeURIComponent(name)}`,
		"SD YRP Bulk Work Order": (name) => `/web/merch-pd/work-order-assignments/bulk-work-orders/${encodeURIComponent(name)}`,
	},
	"/accounts/lots": { ...MERCH_RECORD_ROUTES, "SD YRP Lot": lotRoute("/accounts") },
	"/quality/lots": { ...PLANNING_RECORD_ROUTES, "SD YRP Lot": lotRoute("/quality") },
	"/accounts": {
		"YRP Bill Tracking": (name) => `/web/accounts/bill-tracking/${encodeURIComponent(name)}`,
	},
	"/quality": {
		"YRP Work Order": (name) => `/web/quality/work-orders/${encodeURIComponent(name)}`,
		"SD YRP Essdee Quality Inspection": recordRoutes["SD YRP Essdee Quality Inspection"],
		...documentRoutes("/quality"),
	},
	"/sewing": {
		"YRP Work Order": (name) => `/web/sewing/work-orders/${encodeURIComponent(name)}`,
		"YRP Delivery Challan": (name) => `/web/sewing/delivery-challans/${encodeURIComponent(name)}`,
		"YRP Goods Received Note": (name) => `/web/sewing/goods-received-notes/${encodeURIComponent(name)}`,
		"SD YRP Finishing Plan": (name) => `/web/sewing/finishing-plans/${encodeURIComponent(name)}`,
		...stockTransferRoutes("/sewing"),
	},
	"/cutting": {
		...stockTransferRoutes("/cutting"),
	},
	"/finishing": {
		"YRP Work Order": (name) => `/web/finishing/work-orders/${encodeURIComponent(name)}`,
		...documentRoutes("/finishing"),
	},
	"/accessory-store": {
		"YRP Work Order": (name) => `/web/accessory-store/work-orders/${encodeURIComponent(name)}`,
		"SD YRP Material Request": (name) => `/web/accessory-store/material-requests/${encodeURIComponent(name)}`,
		...documentRoutes("/accessory-store"),
		...stockTransferRoutes("/accessory-store"),
		...itemConversionRoutes("/accessory-store"),
	},
	"/cut-panel-store": {
		"YRP Work Order": (name) => `/web/cut-panel-store/work-orders/${encodeURIComponent(name)}`,
		"YRP Delivery Challan": (name) => `/web/cut-panel-store/delivery-challans/${encodeURIComponent(name)}`,
		"YRP Goods Received Note": (name) => `/web/cut-panel-store/goods-received-notes/${encodeURIComponent(name)}`,
	},
	"/sales": {
		"SD YRP Lot": (name) => `/web/merch/lots/${encodeURIComponent(name)}`,
	},
	"/planning": {
		...PLANNING_RECORD_ROUTES,
		"YRP Item Production Detail": (name) => `/web/planning/item-production-details/${encodeURIComponent(name)}`,
		"YRP Process Cost": (name) => `/web/planning/process-costs/${encodeURIComponent(name)}`,
		...stockTransferRoutes("/planning"),
	},
	"/fabric-store": {
		"SD YRP Fabric Bill": (name) => `/web/fabric-store/fabric-bills/${encodeURIComponent(name)}`,
		...stockTransferRoutes("/fabric-store"),
		...itemConversionRoutes("/fabric-store"),
	},
	"/purchase": {
		"SD YRP Fabric Bill": (name) => `/web/purchase/fabric-bills/${encodeURIComponent(name)}`,
		"SD YRP PO Material Request": (name) => `/web/purchase/po-material-requests/${encodeURIComponent(name)}`,
		"YRP Production Order": (name) => `/web/purchase/production-orders/${encodeURIComponent(name)}`,
		"Purchase Order": (name) => `/web/purchase/purchase-orders/${encodeURIComponent(name)}`,
		"YRP Bill Tracking": (name) => `/web/purchase/bill-tracking/${encodeURIComponent(name)}`,
		"YRP Purchase Invoice": (name) => `/web/purchase/purchase-invoices/${encodeURIComponent(name)}`,
		"YRP Goods Received Note": (name) => `/web/purchase/goods-received-notes/${encodeURIComponent(name)}`,
		...stockTransferRoutes("/purchase"),
		...itemConversionRoutes("/purchase"),
	},
	"/pd": {
		"SD YRP Cutting Laysheet Planner": (name) => `/web/pd/lay-sheet-planner/${encodeURIComponent(name)}`,
	},
	"/merch": MERCH_RECORD_ROUTES,
}

function documentPage(doctype, currentPath = globalThis.location?.pathname) {
	const department = Object.keys(DEPARTMENT_RECORD_ROUTES).find(
		(path) => currentPath === `/web${path}` || currentPath?.startsWith(`/web${path}/`),
	)
	return DEPARTMENT_RECORD_ROUTES[department]?.[doctype] || recordRoutes[doctype]
}

export function hasWebDocumentPage(doctype, currentPath) {
	return Boolean(documentPage(doctype, currentPath))
}

export function webDocumentPath(doctype, name, currentPath = globalThis.location?.pathname) {
	if (!doctype || !name) return "/web/document-unavailable"
	const page = documentPage(doctype, currentPath)
	if (page) return page(String(name))
	const query = new URLSearchParams({ doctype: String(doctype), name: String(name) })
	return `/web/document-unavailable?${query.toString()}`
}

export function webDocumentRoute(doctype, name, currentPath) {
	return webDocumentPath(doctype, name, currentPath).replace(/^\/web(?=\/|$)/, "") || "/"
}

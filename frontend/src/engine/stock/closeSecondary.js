// Secondary Qty (Roll, Bag) left at the supplier when a Work Order closes; rows come from essdee_yrp.secondary_uom.close.

export function closeSecondaryPayload(rows) {
	return Object.fromEntries((rows || []).map((row) => [row.deliverable, row.quantities.map((quantity) => ({ uom: quantity.uom, qty: Number(quantity.qty) || 0 }))]))
}

export function closeSecondaryProblems(rows) {
	return (rows || []).flatMap((row) => row.quantities
		.filter((quantity) => Number(quantity.qty) < 0 || Number(quantity.qty) > Number(quantity.work_order_qty || 0) + 0.001)
		.map((quantity) => `${row.item_variant}: enter 0 to ${Number(quantity.work_order_qty || 0)} ${quantity.uom}.`))
}

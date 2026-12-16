/** Entered consumed quantities keyed by Work Order input row. */
export function manualConsumptionQuantities(context) {
	const quantities = {}
	for (const option of context?.options || []) {
		if (Number(option.quantity || 0) > 0) quantities[option.work_order_deliverable] = Number(option.quantity)
	}
	return quantities
}

/** The save payload: one positive quantity per Work Order input row. */
export function manualConsumptionPayload(quantities) {
	return Object.entries(quantities || {})
		.filter(([, quantity]) => Number(quantity || 0) > 0)
		.map(([work_order_deliverable, quantity]) => ({ work_order_deliverable, quantity: Number(quantity) }))
}

export function manualConsumptionTotal(quantities) {
	return Object.values(quantities || {}).reduce((sum, quantity) => sum + Number(quantity || 0), 0)
}

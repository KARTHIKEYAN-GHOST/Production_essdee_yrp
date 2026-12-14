const isBlank = (value) => value === null || value === undefined || value === ""

export function validateMaterialReceiptRows(rows) {
	if (!rows?.length) return "Keep at least one row to receive."
	for (const [index, row] of rows.entries()) {
		if (!(Number(row.qty) > 0)) return `Row ${index + 1}: Quantity must be greater than zero.`
		if (isBlank(row.rate) || Number(row.rate) < 0) return `Row ${index + 1}: Rate cannot be negative.`
	}
	return ""
}

export function materialReceiptPayload(rows) {
	return rows.map((row) => ({ deliverable: row.deliverable, qty: Number(row.qty), rate: Number(row.rate) }))
}

/** Local-timezone (IST-safe) YYYY-MM-DD helpers for Sewing IE screens. */

const pad2 = (n) => String(n).padStart(2, "0")

export function toLocalIsoDate(date = new Date()) {
	const d = date instanceof Date ? date : new Date(date)
	return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
}

export function todayLocalIso() {
	return toLocalIsoDate(new Date())
}

export function shiftLocalIsoDate(daysOffset, base = new Date()) {
	const d = new Date(base.getFullYear(), base.getMonth(), base.getDate() + daysOffset)
	return toLocalIsoDate(d)
}

export function monthStartLocalIso(base = new Date()) {
	return toLocalIsoDate(new Date(base.getFullYear(), base.getMonth(), 1))
}

const ISO_PATTERN = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{1,2}))?)?/
const DISPLAY_PATTERN = /^(\d{2})-(\d{2})-(\d{4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{1,2}))?)?/
const EMBEDDED_ISO_DATE = /(?<![\w-])(\d{4})-(\d{2})-(\d{2})(?![\w-])/g
const TYPED_DATE = /^(\d{1,2})[/.\- ](\d{1,2})[/.\- ](\d{2}|\d{4})$/
const TYPED_TIME = /^(\d{1,2}):(\d{2})(?::(\d{2}))?$/

const pad = (part) => String(part ?? 0).padStart(2, "0")

/** Split a Frappe date/datetime (ISO string, DD-MM-YYYY string or Date) into padded parts. */
export function getDateParts(value) {
	if (value instanceof Date) {
		if (Number.isNaN(value.getTime())) return null
		return {
			year: String(value.getFullYear()), month: pad(value.getMonth() + 1), day: pad(value.getDate()),
			hour: pad(value.getHours()), minute: pad(value.getMinutes()), second: pad(value.getSeconds()), hasTime: true,
		}
	}
	const text = String(value ?? "").trim()
	const iso = text.match(ISO_PATTERN)
	const display = iso ? null : text.match(DISPLAY_PATTERN)
	const match = iso || display
	if (!match) return null
	const [year, month, day] = iso ? [match[1], match[2], match[3]] : [match[3], match[2], match[1]]
	return { year, month, day, hour: pad(match[4]), minute: match[5] || "00", second: pad(match[6]), hasTime: Boolean(match[4]) }
}

/** Display a date as DD-MM-YYYY; unparseable text is returned unchanged, empty values as `fallback`. */
export function formatDisplayDate(value, fallback = "—") {
	if (value === null || value === undefined || value === "") return fallback
	const parts = getDateParts(value)
	if (!parts) return value instanceof Date ? fallback : String(value)
	return `${parts.day}-${parts.month}-${parts.year}`
}

/** Display a datetime as DD-MM-YYYY HH:mm (HH:mm:ss with `seconds`); date-only values show the date. */
export function formatDisplayDatetime(value, { seconds = false, fallback = "—" } = {}) {
	if (value === null || value === undefined || value === "") return fallback
	const parts = getDateParts(value)
	if (!parts) return value instanceof Date ? fallback : String(value)
	const date = `${parts.day}-${parts.month}-${parts.year}`
	if (!parts.hasTime) return date
	return `${date} ${parts.hour}:${parts.minute}${seconds ? `:${parts.second}` : ""}`
}

/** Display by Frappe fieldtype: Date and Datetime are formatted, anything else is returned as-is. */
export function formatDisplayByFieldtype(value, fieldtype, options = {}) {
	if (fieldtype === "Date") return formatDisplayDate(value, options.fallback)
	if (fieldtype === "Datetime") return formatDisplayDatetime(value, options)
	return value
}

/** Rewrite ISO dates embedded in free text (titles, server messages) as DD-MM-YYYY. */
export function formatDatesInText(text) {
	if (text === null || text === undefined) return text
	return String(text).replace(EMBEDDED_ISO_DATE, (_, year, month, day) => `${day}-${month}-${year}`)
}

/** A typed day-first date (DD/MM/YYYY, DD-MM-YYYY, DD.MM.YYYY; 2-digit years are 20YY) as a local Date, else null. */
export function parseTypedDate(text) {
	const match = String(text ?? "").trim().match(TYPED_DATE)
	if (!match) return null
	const [day, month] = [Number(match[1]), Number(match[2])]
	const year = Number(match[3].length === 2 ? `20${match[3]}` : match[3])
	const value = new Date(year, month - 1, day)
	return value.getFullYear() === year && value.getMonth() === month - 1 && value.getDate() === day ? value : null
}

/** A typed day-first date with optional `HH:mm[:ss]` (24h) as a local Date; a date alone takes `defaultTime`. */
export function parseTypedDatetime(text, defaultTime = "00:00") {
	const [datePart, timePart = defaultTime || "00:00"] = String(text ?? "").trim().split(/\s+(?=\d{1,2}:)/)
	const date = parseTypedDate(datePart)
	const time = String(timePart).match(TYPED_TIME)
	if (!date || !time) return null
	const [hours, minutes, seconds] = [Number(time[1]), Number(time[2]), Number(time[3] || 0)]
	if (hours > 23 || minutes > 59 || seconds > 59) return null
	date.setHours(hours, minutes, seconds, 0)
	return date
}

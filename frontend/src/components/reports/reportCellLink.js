import { hasWebDocumentPage } from "../../router/webDocumentRoutes.js"

function cleanString(value) {
	if (value === null || value === undefined) return ""
	return String(value).trim()
}

export function normalizeWebPath(routePath, fallback = globalThis.location?.pathname) {
	if (routePath) return routePath.startsWith("/web") ? routePath : `/web${routePath.startsWith("/") ? routePath : `/${routePath}`}`
	return fallback
}

export function isWebReportLinkable(doctype, name, currentPath) {
	const cleanDoctype = cleanString(doctype)
	const cleanName = cleanString(name)
	return Boolean(cleanDoctype && cleanName && hasWebDocumentPage(cleanDoctype, currentPath))
}

/**
 * Resolve a report column + row into a `/web`-only document link target.
 * Returns `{ doctype, name, label }` or `null`. Never returns DocTypes that lack a `/web` page.
 */
export function reportColumnLinkTarget(column, row, rawValue, currentPath) {
	if (!column || !row || row.is_total_row) return null
	const value = cleanString(rawValue)
	if (!value) return null

	let doctype = ""
	if (column.link_doctype) doctype = cleanString(column.link_doctype)
	else if (column.fieldtype === "Link") doctype = cleanString(column.options)
	else if (column.fieldtype === "Dynamic Link") doctype = cleanString(row[column.options])

	if (!isWebReportLinkable(doctype, value, currentPath)) return null
	return { doctype, name: value, label: value }
}

/**
 * Split a comma-separated string of document IDs into individual `/web`-linkable targets.
 * Returns an array of `{ doctype, name, label }` (or empty array if not linkable).
 */
export function splitWebLinkTargets(doctype, rawValue, currentPath) {
	const cleanDoctype = cleanString(doctype)
	const raw = cleanString(rawValue)
	if (!cleanDoctype || !raw || !hasWebDocumentPage(cleanDoctype, currentPath)) return []
	return raw.split(",").map((part) => part.trim()).filter(Boolean).map((name) => ({
		doctype: cleanDoctype,
		name,
		label: name,
	}))
}

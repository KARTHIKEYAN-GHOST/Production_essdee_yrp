import { packingDerived, stableStringify } from "../ipdEditor.js"

export function packingChanges(draft, patch) {
	const changes = { ...patch }
	if (Object.hasOwn(changes, "packing_mode")) {
		// FormField's Select clear control emits null for the Desk blank option.
		changes.packing_mode ??= ""
		if (changes.packing_mode === "Size Wise Packing" && draft.packing_mode !== changes.packing_mode) changes.packing_size_details = []
	}
	const next = { ...draft, ...changes }
	const derived = packingDerived(next)
	const detailsLengthChanged =
		Object.hasOwn(changes, "packing_attribute_details")
		&& (changes.packing_attribute_details?.length ?? 0) !== (draft.packing_attribute_details?.length ?? 0)
	if (!detailsLengthChanged) delete derived.packing_attribute_no
	const combined = { ...changes, ...derived }
	return Object.fromEntries(Object.entries(combined).filter(([key, value]) => stableStringify(value ?? null) !== stableStringify(draft[key] ?? null)))
}

export function isComboDerived(draft = {}) {
	return !Number(draft.based_on_other_attribute_mapping)
		? !Number(draft.auto_calculate)
		: ["Size Ratio Packing", "Size Wise Packing"].includes(draft.packing_mode)
}

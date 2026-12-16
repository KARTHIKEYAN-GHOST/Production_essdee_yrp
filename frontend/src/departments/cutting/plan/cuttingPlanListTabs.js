export const CUTTING_PLAN_STATUS_OPTIONS = ["Draft", "Planned", "Fabric Partially Received", "Ready to Cut", "Cutting In Progress", "Partially Completed", "Completed", "Cut Panel Dispatch Pending", "Cancelled"]

export const VERIFICATION_STATUS_OPTIONS = [
	{ label: "Not Verified", value: "Not Verified", filters: [["verification_status", "!=", "Verified"], ["cp_status", "=", "Completed"]] },
	{ label: "Verified", value: "Verified", filters: [["verification_status", "=", "Verified"]] },
]

/** CP Status tabs for everyone; Merchandising Manager Role holders (server flag) get the verification tabs first (after All) and the verification filter. */
export function getCuttingPlanListTabs(capability) {
	if (capability?.has_verification_tabs) {
		return { statusOptions: [...VERIFICATION_STATUS_OPTIONS, ...CUTTING_PLAN_STATUS_OPTIONS], excludedFilterFields: [] }
	}
	return { statusOptions: CUTTING_PLAN_STATUS_OPTIONS, excludedFilterFields: ["verification_status"] }
}

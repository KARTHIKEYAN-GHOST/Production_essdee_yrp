"""Seed the 16 standard NPT Issues from NPT-2025.xlsx."""

from __future__ import annotations

import frappe

DEFAULT_NPT_ISSUES = [
	("MACHINE BREAK DOWN", "MECHANIC", 1),
	("NO FEEDING", "CUTTING", 0),
	("WIP PROBLEM", "PRODUCTION", 0),
	("STYLE CHANGEOVER", "IE", 0),
	("LINE BALANCING", "IE", 0),
	("OPERATOR ABSENTEEISM", "PRODUCTION", 0),
	("QUALITY ISSUE / REWORK", "QUALITY", 0),
	("TRIM / ACCESSORY SHORTAGE", "STORES", 0),
	("THREAD SHORTAGE / CHANGE", "STORES", 0),
	("POWER FAILURE / GENERATOR", "ELECTRICAL", 0),
	("NEEDLE BREAKAGE / CHANGE", "MECHANIC", 1),
	("FOLDER / ATTACHMENT SETTING", "MECHANIC", 1),
	("PANEL MISMATCH / SHORTAGE", "CUTTING", 0),
	("FABRIC DEFECT / SHADING", "QUALITY", 0),
	("MEETING / TRAINING", "MANAGEMENT", 0),
	("COMPRESSOR / AIR PRESSURE", "MAINTENANCE", 1),
]


def ensure_default_npt_issues() -> int:
	created = 0
	for issue_name, dept, is_machine in DEFAULT_NPT_ISSUES:
		if not frappe.db.exists("SD YRP NPT Issue", issue_name):
			frappe.get_doc(
				{
					"doctype": "SD YRP NPT Issue",
					"issue_name": issue_name,
					"responsible_department": dept,
					"is_machine_issue": is_machine,
					"active": 1,
				}
			).insert(ignore_permissions=True)
			created += 1
	return created

# Copyright (c) 2026, Essdee and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from essdee_yrp.secondary_uom.rule import SecondaryQuantitiesRow


class SDYRPItemConversionDetail(SecondaryQuantitiesRow, Document):
	pass


ItemConversionDetail = SDYRPItemConversionDetail

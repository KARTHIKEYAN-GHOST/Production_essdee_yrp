# Copyright (c) 2026, Essdee and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from essdee_yrp.secondary_uom.rule import SecondaryQuantitiesRow


class SDYRPLotTransferItem(SecondaryQuantitiesRow, Document):
	pass


LotTransferItem = SDYRPLotTransferItem

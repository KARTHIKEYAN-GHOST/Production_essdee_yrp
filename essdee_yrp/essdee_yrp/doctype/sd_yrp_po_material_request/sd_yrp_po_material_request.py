# Copyright (c) 2026, anas@essdee.fit and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from yrp.attribute_links import value as attribute_value

from essdee_yrp.api.cloth_program import get_program_preview_rows, recalculate_cloth_program
from essdee_yrp.print_helpers import get_cloth_program_matrix
from essdee_yrp.report_helpers import make_purchase_order_mapped_doc
from essdee_yrp.yarn_requirement import get_lot_yarn_requirement


class SDYRPPOMaterialRequest(Document):
	"""Yarn needed for Lots' cloth programs; submit saves Add Weight on each Lot."""

	def validate(self):
		lots = self.lot_names
		self.set("cloth_programs", [row for row in self.cloth_programs if row.lot in lots])
		fetched = {row.lot for row in self.cloth_programs}
		for lot in lots:
			if lot not in fetched:
				self.set_lot_cloth_programs(lot, additions=None)
		self.set_yarns()

	def on_submit(self):
		for lot in self.lot_names:
			recalculate_cloth_program(lot, additions=self.get_lot_additions(lot))

	@property
	def lot_names(self):
		return list(dict.fromkeys(row.lot for row in self.lots if row.lot))

	@frappe.whitelist()
	def fetch_yarns(self):
		"""Reload every Lot's cloth program with the Lot's saved Add Weight."""
		self.set("cloth_programs", [])
		for lot in self.lot_names:
			self.set_lot_cloth_programs(lot, additions=None)
		self.set_yarns()

	def get_lot_additions(self, lot):
		return [
			{
				"cloth_item": row.cloth_item,
				"fabric_type": row.fabric_type,
				"colour": row.colour or "",
				"additional_weight": row.additional_weight or 0,
			}
			for row in self.cloth_programs
			if row.lot == lot
		]

	def get_lot_program(self, lot, additions):
		"""(lot doc, program rows, cloth program matrix) with ``additions`` applied in memory."""
		lot_doc = frappe.get_doc("SD YRP Lot", lot)
		lot_doc.check_permission("read")
		rows, fabric_types = get_program_preview_rows(lot_doc, additions=additions)
		return lot_doc, rows, get_cloth_program_matrix(lot_doc, rows, fabric_types)

	def set_lot_cloth_programs(self, lot, additions):
		_lot_doc, _rows, matrix = self.get_lot_program(lot, additions)
		for table in matrix["tables"]:
			for group in table["fabric_groups"]:
				for colour in table["colours"]:
					self.append(
						"cloth_programs",
						{
							"selected": 0,
							"lot": lot,
							"cloth_item": table["cloth_item"],
							"fabric_type": group["fabric_type"],
							"colour": "" if colour == "No Colour" else colour,
							"additional_weight": group["additions"][colour],
							"program_weight": group["colour_totals"][colour],
						},
					)

	def get_selected_colours(self, lot):
		"""(cloth item, colour) pairs ticked for ``lot``; only these are ordered."""
		return {
			(row.cloth_item, row.colour or "")
			for row in self.cloth_programs
			if row.lot == lot and row.selected
		}

	def set_yarns(self):
		self.set("yarns", [])
		for lot in self.lot_names:
			lot_doc, rows, matrix = self.get_lot_program(lot, self.get_lot_additions(lot))
			self.set_program_weights(lot, matrix)
			selected = self.get_selected_colours(lot)
			rows = [row for row in rows if (row.cloth_item, attribute_value(row.colour) or "") in selected]
			for yarn in get_lot_yarn_requirement(lot_doc, rows):
				self.append("yarns", {"lot": lot, **yarn})

	def set_program_weights(self, lot, matrix):
		weights = {
			(table["cloth_item"], group["fabric_type"], "" if colour == "No Colour" else colour): kg
			for table in matrix["tables"]
			for group in table["fabric_groups"]
			for colour, kg in group["colour_totals"].items()
		}
		for row in self.cloth_programs:
			if row.lot == lot:
				row.program_weight = weights.get((row.cloth_item, row.fabric_type, row.colour or ""), 0)

	def get_purchase_order_items(self, delivery_location, delivery_date):
		if self.docstatus != 1:
			frappe.throw(_("Submit the PO Material Request before creating a Purchase Order."))
		return [
			{
				"item": row.yarn_item,
				"lot": row.lot,
				"qty": row.qty,
				"delivery_location": delivery_location,
				"delivery_date": delivery_date,
			}
			for row in self.yarns
			if row.qty > 0
		]


@frappe.whitelist()
def make_purchase_order(name, delivery_location, delivery_date):
	doc = frappe.get_doc("SD YRP PO Material Request", name)
	doc.check_permission("read")
	purchase_order = make_purchase_order_mapped_doc(
		doc.get_purchase_order_items(delivery_location, delivery_date)
	)
	purchase_order.supplier = doc.supplier
	purchase_order.is_yrp_managed = 1
	purchase_order.naming_series = "YRP-PO-.YYYY.-"
	purchase_order.po_material_request = doc.name
	return purchase_order

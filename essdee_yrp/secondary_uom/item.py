import frappe

from essdee_yrp.secondary_uom.rule import (
	get_item_secondary_uoms,
	get_secondary_uom_stages,
	validate_secondary_uom_rows,
)


class SecondaryUOMItemMixin:
	"""Item keeps its Secondary UOMs in the secondary_uoms table."""

	def _validate_secondary_uom(self):
		super()._validate_secondary_uom()
		self.adopt_legacy_secondary_uom()
		validate_secondary_uom_rows(self.get("secondary_uoms"), get_secondary_uom_stages(self))

	def adopt_legacy_secondary_uom(self):
		"""Writers of the retired single field land in the table as its Default row."""
		legacy = self.get("secondary_unit_of_measure")
		if not legacy:
			return
		if not self.get("secondary_uoms"):
			self.append("secondary_uoms", {"uom": legacy, "is_default": 1})
		self.secondary_unit_of_measure = None


def validate_item_master_template(doc, method=None):
	validate_secondary_uom_rows(doc.get("secondary_uoms"), get_secondary_uom_stages(doc))


class SecondaryUOMItemMasterTemplateMixin:
	"""A new Item copies the template's Secondary UOM table, not the retired single field."""

	def prefill_item(self, item):
		from yrp.yrp_retail.item_template import rows_of

		legacy = item.get("secondary_unit_of_measure")
		super().prefill_item(item)
		item.secondary_unit_of_measure = legacy
		if self.get("secondary_uoms"):
			item.set("secondary_uoms", rows_of(self.secondary_uoms))


def copy_template_secondary_uoms(doc, method=None):
	"""A new variant takes the template's Secondary UOM rows; a staged template gives only the variant's stage, unstaged."""
	if not doc.get("variant_of") or doc.get("secondary_uoms"):
		return
	template = frappe.get_cached_doc("Item", doc.variant_of)
	doc.secondary_unit_of_measure = None
	rows = template.get("secondary_uoms") or []
	if template.get("dependent_attribute"):
		stage = doc.get("dependent_attribute_value")
		own = [row for row in rows if stage and row.get("stage") == stage]
		rows = [
			frappe._dict(uom=row.uom, is_default=row.is_default, is_mandatory=row.is_mandatory)
			for row in own or [row for row in rows if not row.get("stage")]
		]
	for row in rows:
		doc.append(
			"secondary_uoms",
			{
				"uom": row.uom,
				"stage": row.get("stage"),
				"is_default": row.is_default,
				"is_mandatory": row.is_mandatory,
			},
		)


@frappe.whitelist()
def get_attribute_details(item_name, dependent_attr_mapping=None):
	"""yrp's attribute details, with the Item's secondary rule and each stage's rule."""
	from yrp.yrp.doctype.yrp_item.yrp_item import get_attribute_details as get_base_attribute_details

	return add_secondary_uoms(get_base_attribute_details(item_name, dependent_attr_mapping))


def add_secondary_uoms(details):
	item = frappe.get_cached_doc("Item", details["item"])
	secondary = get_item_secondary_uoms(item)
	stages = (details.get("dependent_attribute_details") or {}).get("attr_list") or {}
	rules = []
	for stage, stage_details in stages.items():
		rule = get_item_secondary_uoms(item, stage)
		stage_details["secondary_uoms"] = rule.as_dict()
		rules.append(rule)
	if rules:
		secondary = next((rule for rule in rules if rule.uoms), secondary)
	details["secondary_uom"] = secondary.primary
	details["secondary_uoms"] = secondary.as_dict()
	return details

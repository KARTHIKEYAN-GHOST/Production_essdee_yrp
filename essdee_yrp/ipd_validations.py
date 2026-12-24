from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import cint, flt
from yrp import attribute_links as attribute_db
from yrp.attribute_links import value as _attribute_value
from yrp.attribute_values import get_mapping_document
from yrp.utils import update_if_string_instance
from yrp.yrp.doctype.yrp_item.yrp_item import has_attribute_value
from yrp.yrp.doctype.yrp_item_dependent_attribute_mapping.yrp_item_dependent_attribute_mapping import (
	get_dependent_attribute_details,
)

from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_settings.sd_yrp_ipd_settings import (
	get_colour_attribute,
	get_dia_attribute,
)
from essdee_yrp.fabric_requirement import get_unmapped_accessories
from essdee_yrp.ipd_approved_edits import get_approved_edit_changes


def is_cloth_ipd(doc):
	"""Cloth-item IPDs skip every garment validation/mutation in this module."""
	if doc.get("is_cloth_item"):
		return True
	if not doc.get("item"):
		return False
	return bool(frappe.db.get_value("Item", doc.item, "is_cloth_item"))


def before_validate(doc, method=None):
	from essdee_yrp.ipd_attribute_links import normalize_major_value

	validate_cloth_ipd_insert(doc)
	is_approved_edit = validate_approved_immutability(doc)
	normalize_major_value(doc)
	apply_ipd_settings_defaults(doc)
	if is_cloth_ipd(doc):
		sync_cloth_recipe_snapshot(doc)
		# Custom fabric steps are authored around the generated Dyeing/Compacting
		# stages. Re-resolve those managed transitions from the exact ordered route
		# before validation/matrix generation, so the previous step's output is
		# always the next step's input after a reorder.
		from essdee_yrp.fabric_ipd import reconcile_fabric_route_processes

		reconcile_fabric_route_processes(doc)
		return
	# Yarn recipes are operational Lot inputs owned by generated cloth IPDs.
	# Synced garment IPDs keep only the panel/process/accessory definition.
	if doc.meta.get_field("colour_yarn_recipes"):
		doc.set("colour_yarn_recipes", [])
	validate_duplicate_bom_items(doc)
	if not is_approved_edit:
		save_combination_detail_fields(doc)
	clear_set_item_fields_when_disabled(doc)
	strip_cloth_names(doc)
	validate_cloth_detail_names(doc)
	sync_cutting_cloth_select_list(doc)
	sync_marker_groups(doc)
	validate_set_item_defaults(doc)
	# The matrices read the panel colours, so they sync after the stitching rows are rebuilt.
	from essdee_yrp.panel_wise_consumption import sync_panel_wise_consumption_matrix

	sync_panel_wise_consumption_matrix(doc)
	from essdee_yrp.panel_wise_cloth_mapping import sync_panel_wise_cloth_mapping_matrix

	sync_panel_wise_cloth_mapping_matrix(doc)
	from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_compacting.sd_yrp_ipd_compacting import (
		stage_compacting_details_from_ipd,
	)

	stage_compacting_details_from_ipd(doc)


def validate_cloth_ipd_insert(doc):
	if not doc.is_new() or not is_cloth_ipd(doc):
		return
	if any(frappe.flags.get(flag) for flag in ("in_patch", "in_migrate", "in_install")):
		return
	if not frappe.flags.get("generated_cloth_ipd_insert"):
		frappe.throw(
			_("Cloth IPDs are created by Lot → Build Cloth Program."), frappe.PermissionError
		)


@contextmanager
def allow_generated_cloth_ipd_insert():
	"""Permit builder inserts within this server-only scope."""
	flag_name = "generated_cloth_ipd_insert"
	previous = frappe.flags.get(flag_name)
	frappe.flags[flag_name] = True
	try:
		yield
	finally:
		if previous is None:
			frappe.flags.pop(flag_name, None)
		else:
			frappe.flags[flag_name] = previous


def validate_approved_immutability(doc) -> bool:
	"""Approved garment IPDs accept IPD Processes, Packing mapping/combo, and Embellishment edits."""
	if doc.is_new() or frappe.flags.in_patch:
		return False
	allowed_names = frappe.flags.get("generated_cloth_ipd_updates") or set()
	if doc.name in allowed_names and is_cloth_ipd(doc):
		return False
	if attribute_db.get_value("YRP Item Production Detail", doc.name, "approval_status") != "Approved":
		return False
	before = doc.get_doc_before_save()
	if before is None or is_cloth_ipd(doc):
		throw_approved_lock(doc)
	locked, allowed = get_approved_edit_changes(doc, before)
	for label in _virtual_combination_changes(doc, before):
		if label not in locked:
			locked.append(label)
	if locked or not allowed:
		throw_approved_lock(doc, locked)
	return True


def _virtual_combination_changes(doc, before) -> list[str]:
	"""Detect edits passed through Desk's virtual set/stitching JSON without mutating stored rows."""
	changed = []
	for virtual_field, table_field, use_ipd in (
		("set_item_detail", "set_item_combination_details", False),
		("stiching_item_detail", "stiching_item_combination_details", True),
	):
		raw = doc.get(virtual_field)
		if not raw or (virtual_field == "set_item_detail" and not doc.is_set_item):
			continue
		incoming = [
			(
				cint(row.get("index")),
				_attribute_value(row.get("major_attribute_value")),
				_attribute_value(row.get("set_item_attribute_value")),
				_attribute_value(row.get("attribute_value")),
			)
			for row in save_item_details(raw, ipd_doc=doc if use_ipd else None)
		]
		stored = [
			(
				cint(row.index),
				_attribute_value(row.major_attribute_value),
				_attribute_value(row.set_item_attribute_value),
				_attribute_value(row.attribute_value),
			)
			for row in before.get(table_field) or []
		]
		if incoming != stored:
			df = doc.meta.get_field(table_field)
			changed.append(df.label if df and df.label else table_field)
	return changed


def throw_approved_lock(doc, locked=None):
	message = _("Item Production Detail {0} is Approved. Revert Approval before editing it.").format(doc.name)
	if locked:
		message += " " + _(
			"Only IPD Processes, Packing (Based on Other Attribute Mapping and Packing Combo), and Embellishment can change while it is Approved. Changed: {0}."
		).format(", ".join(_(label) for label in locked))
	frappe.throw(message)


@contextmanager
def allow_generated_cloth_ipd_update(doc):
	"""Permit one internal rebuild of an auto-managed cloth IPD.

	This deliberately remains a private Python-only capability: browser/API
	updates to an Approved IPD still have to use the role-gated Revert Approval
	action first. The allow-list is document-specific and is restored even when
	validation fails.
	"""
	if not is_cloth_ipd(doc):
		frappe.throw(_("Only cloth production details can use the generated-IPD update path."))

	flag_name = "generated_cloth_ipd_updates"
	previous = frappe.flags.get(flag_name)
	allowed_names = set(previous or ())
	if doc.name:
		allowed_names.add(doc.name)
	frappe.flags[flag_name] = allowed_names
	try:
		yield
	finally:
		if previous is None:
			frappe.flags.pop(flag_name, None)
		else:
			frappe.flags[flag_name] = previous


def sync_cloth_recipe_snapshot(doc):
	"""Keep the IPD's editable material recipe and colour snapshots aligned.

	``yarn_ratio_details`` is the user-facing, versioned IPD recipe.  The Item
	master seeds it when a cloth program is created, but later Item changes must
	not rewrite an existing IPD.  Colour-wise rows retain the per-route physical
	yarn Colour and are regenerated from the IPD composition when that composition
	is edited.  Old IPDs with only colour rows are backfilled once.
	"""
	colour_rows = doc.get("colour_yarn_recipes") or []
	recipe = [row for row in (doc.get("yarn_ratio_details") or []) if row.get("yarn_item")]
	backfilled_from_colours = False

	if not recipe and colour_rows:
		backfilled_from_colours = True
		first = colour_rows[0]
		first_key = (first.get("cloth_item") or doc.get("item"), _attribute_value(first.get("colour")))
		recipe = [
			row
			for row in colour_rows
			if (row.get("cloth_item") or doc.get("item"), _attribute_value(row.get("colour"))) == first_key
		]
		doc.set(
			"yarn_ratio_details",
			[
				{
					"yarn_item": row.get("yarn_item"),
					"ratio": flt(row.get("ratio")),
				}
				for row in recipe
				if row.get("yarn_item")
			],
		)
		recipe = doc.get("yarn_ratio_details") or []

	doc.yarn_item = recipe[0].get("yarn_item") if recipe else None
	if not recipe or not colour_rows or not doc.get("fabric_routes"):
		return

	# Existing colour-wise recipes may intentionally use a different Yarn Item
	# for each finished colour (for example, Greige yarn for Red and a dyed-yarn
	# Item for Navy).  Do not flatten those rows on every unrelated IPD save.
	# Rebuild them only when the user has actually edited this IPD's material
	# recipe; newly inserted/generated IPDs already arrive with their exact
	# colour-wise recipe from Build Cloth Program.
	previous = doc.get_doc_before_save()
	if not previous or backfilled_from_colours:
		return

	def recipe_signature(rows):
		return [(row.get("yarn_item"), flt(row.get("ratio"))) for row in (rows or []) if row.get("yarn_item")]

	if recipe_signature(recipe) == recipe_signature(previous.get("yarn_ratio_details")):
		return

	from essdee_yrp.api.cloth_program import _derive_colour_yarn_recipes

	routes = doc.get("fabric_routes") or []
	required_colours = list(
		dict.fromkeys(
			_attribute_value(row.get("finished_colour"))
			for row in routes
			if _attribute_value(row.get("finished_colour"))
		)
	)
	dyed_colours = list(
		dict.fromkeys(
			_attribute_value(row.get("finished_colour"))
			for row in routes
			if _attribute_value(row.get("finished_colour")) and cint(row.get("use_dyed_yarn"))
		)
	)
	source_colours = {
		_attribute_value(row.get("finished_colour")): _attribute_value(row.get("knitting_output_colour"))
		for row in routes
		if _attribute_value(row.get("finished_colour"))
		and _attribute_value(row.get("knitting_output_colour"))
	}
	derived = _derive_colour_yarn_recipes(
		[
			{
				"yarn_item": row.get("yarn_item"),
				"ratio": flt(row.get("ratio")),
			}
			for row in recipe
		],
		required_colours,
		dyed_colours,
		source_colours,
	)
	doc.set(
		"colour_yarn_recipes",
		[
			{
				"cloth_item": doc.get("item"),
				"colour": _attribute_value(row.get("colour")),
				"yarn_item": row.get("yarn_item"),
				"yarn_colour": _attribute_value(row.get("yarn_colour")),
				"ratio": flt(row.get("ratio")),
			}
			for row in derived
		],
	)


def validate(doc, method=None):
	validate_common(doc)
	validate_colour_yarn_recipes(doc)
	if is_cloth_ipd(doc):
		validate_cloth_ipd(doc)
	else:
		validate_garment_ipd(doc)


def validate_colour_yarn_recipes(doc):
	"""Validate Build Cloth Program recipe snapshots on generated cloth IPDs."""
	rows = doc.get("colour_yarn_recipes") or []
	if not rows:
		return
	cloth_ipd = is_cloth_ipd(doc)
	if not cloth_ipd:
		frappe.throw("Colour-wise Yarn Recipes belong only to generated cloth production details.")
	groups = {}
	seen = set()
	colour_attribute = get_colour_attribute()
	for row in rows:
		if row.cloth_item != doc.item:
			frappe.throw(
				f"Row {row.idx} of Colour-wise Yarn Recipes: Cloth Item must be "
				f"the cloth IPD item ({doc.item})."
			)
		if not has_attribute_value(colour_attribute, _attribute_value(row.colour)):
			frappe.throw(
				f"Row {row.idx} of Colour-wise Yarn Recipes: {_attribute_value(row.colour)} "
				f"is not a {colour_attribute} value."
			)
		key = (row.cloth_item, _attribute_value(row.colour))
		row_key = (*key, row.yarn_item)
		if row_key in seen:
			frappe.throw(
				f"Row {row.idx} of Colour-wise Yarn Recipes: duplicate Yarn Item "
				f"{row.yarn_item} for {row.cloth_item} / {_attribute_value(row.colour)}."
			)
		seen.add(row_key)
		ratio = flt(row.ratio)
		if ratio <= 0:
			frappe.throw(f"Row {row.idx} of Colour-wise Yarn Recipes: Ratio must be greater than zero.")
		attributes = set(
			frappe.get_all(
				"Item Variant Attribute",
				filters={
					"parent": row.yarn_item,
					"parenttype": "Item",
				},
				pluck="attribute",
			)
		)
		unsupported = sorted(attributes - {colour_attribute})
		if unsupported:
			frappe.throw(
				f"Row {row.idx} of Colour-wise Yarn Recipes: Yarn Item "
				f"{row.yarn_item} may only use the {colour_attribute} variant attribute; "
				f"remove {', '.join(unsupported)}."
			)
		has_colour_attribute = colour_attribute in attributes
		if has_colour_attribute and not _attribute_value(row.get("yarn_colour")):
			frappe.throw(
				f"Row {row.idx} of Colour-wise Yarn Recipes: Yarn Item "
				f"{row.yarn_item} requires a Yarn Colour."
			)
		if _attribute_value(row.get("yarn_colour")):
			if not has_colour_attribute:
				frappe.throw(
					f"Row {row.idx} of Colour-wise Yarn Recipes: Yarn Item "
					f"{row.yarn_item} does not define the {colour_attribute} attribute."
				)
			if not has_attribute_value(colour_attribute, _attribute_value(row.yarn_colour)):
				frappe.throw(
					f"Row {row.idx} of Colour-wise Yarn Recipes: "
					f"{_attribute_value(row.yarn_colour)} is not a {colour_attribute} value."
				)
		groups[key] = groups.get(key, 0) + ratio
	for (cloth, colour), total in groups.items():
		if abs(total - 100.0) > 0.001:
			frappe.throw(
				f"Colour-wise Yarn Recipes: {cloth} / {colour} must total exactly "
				f"100%. Current total is {flt(total, 3)}."
			)


def validate_common(doc):
	"""Runs for every IPD kind: the IPD must own its attribute mappings."""
	if doc.is_new():
		create_new_mapping_values(doc)
	ensure_ipd_owned_mappings(doc)
	update_mapping_values(doc)
	if is_cloth_ipd(doc):
		sync_cloth_attribute_mapping_values(doc)


def sync_cloth_attribute_mapping_values(doc):
	"""Populate cloth IPD Dia/Colour mappings from the recipe and exact routes.

	The route editor is the authoritative manual/Lot-built cloth definition.
	The Item Attributes section is a generated, readable index of every Dia and
	Colour used by that definition; it must not remain as two empty mapping
	shells after automatic IPD creation.
	"""
	from essdee_yrp.fabric_ipd import get_fabric_process_rows

	values = {
		get_dia_attribute(): [],
		get_colour_attribute(): [],
	}

	def add(attribute, value):
		if attribute in values and value and value not in values[attribute]:
			values[attribute].append(value)

	for row in doc.get("fabric_routes") or []:
		add(get_dia_attribute(), _attribute_value(row.get("finished_dia")))
		add(get_dia_attribute(), _attribute_value(row.get("knitting_output_dia")))
		add(get_colour_attribute(), _attribute_value(row.get("finished_colour")))
		add(get_colour_attribute(), _attribute_value(row.get("knitting_output_colour")))

	for row in doc.get("colour_yarn_recipes") or []:
		add(get_colour_attribute(), _attribute_value(row.get("colour")))

	for row in doc.get("knitting_dia_details") or []:
		add(get_dia_attribute(), _attribute_value(row.get("dia")))
	for row in doc.get("dyeing_colour_details") or []:
		add(get_dia_attribute(), _attribute_value(row.get("dia")))
		add(get_colour_attribute(), _attribute_value(row.get("from_colour")))
		add(get_colour_attribute(), _attribute_value(row.get("to_colour")))
	for row in doc.get("compacting_dia_details") or []:
		add(get_colour_attribute(), _attribute_value(row.get("colour")))
		add(get_dia_attribute(), _attribute_value(row.get("from_dia")))
		add(get_dia_attribute(), _attribute_value(row.get("to_dia")))
	for row in doc.get("compacting_reference_details") or []:
		add(get_colour_attribute(), _attribute_value(row.get("colour")))
		add(get_dia_attribute(), _attribute_value(row.get("input_dia")))
		add(get_dia_attribute(), _attribute_value(row.get("compacting_dia")))

	for process in get_fabric_process_rows(doc):
		for mapping in process.get("value_mappings") or []:
			attribute = mapping.get("attribute")
			add(attribute, mapping.get("from_value"))
			add(attribute, mapping.get("to_value"))

	for attribute_row in doc.get("item_attributes") or []:
		attribute = attribute_row.get("attribute")
		expected = values.get(attribute)
		if expected is None or not attribute_row.get("mapping"):
			continue
		mapping = get_mapping_document(attribute_row.get("mapping"))
		current = [
			_attribute_value(row.get("attribute_value"))
			for row in mapping.get("values") or []
			if _attribute_value(row.get("attribute_value"))
		]
		if mapping.get("attribute_name") == attribute and current == expected:
			continue
		mapping.attribute_name = attribute
		mapping.set("values", [{"attribute_value": value} for value in expected])
		mapping.save(ignore_permissions=True)
		frappe.clear_document_cache("YRP Item Item Attribute Mapping", mapping.name)


def validate_garment_ipd(doc):
	validate_packing_fields(doc)
	validate_stiching_fields(doc)
	validate_cutting_fields(doc)
	validate_accessory_fields(doc)
	sync_emblishment_processes(doc)


def validate_cloth_ipd(doc):
	"""Cloth IPDs skip every garment validation (packing/stitching/cutting).
	Fabric tabs: each mapping must be complete, and an exact (dia, from_colour,
	to_colour) / (colour, from_dia, to_dia) row may appear only once — a blank
	dia/colour means "applies to every value" and counts as its own key.
	Fan-out (several to-values per (dia, from)) is allowed; see
	validate_swap_rows for the invariant and its rationale."""
	from essdee_yrp.fabric_ipd import get_yarn_ratio_inputs, is_cloth_recipe_conversion

	validate_fabric_routes(doc)
	validate_compacting_references(doc)

	yarn_rows = doc.get("yarn_ratio_details") or []
	if yarn_rows:
		# Apply the same contract as the reusable Cloth Item recipe: real,
		# non-cloth, unique Yarn Items; Colour is their only supported variant
		# attribute; positive ratios total exactly 100%.
		from essdee_yrp.item_validations import _validate_yarn_rows

		_validate_yarn_rows(yarn_rows, cloth_item=doc.item)

		# Keep old single-yarn readers harmless during the transition.  The table
		# and combination-level matrix Item remain the source of truth.
		doc.yarn_item = yarn_rows[0].yarn_item
		for process_row in doc.get("fabric_processes") or []:
			if is_cloth_recipe_conversion(doc, process_row):
				process_row.input_item = doc.yarn_item

	# The engine resolves matrices per process_name with subset attr matching —
	# two fabric tabs sharing one Process master would cross-match groups.
	fabric_processes = [p for p in (doc.knitting_process, doc.dyeing_process, doc.compacting_process) if p]
	if len(fabric_processes) != len(set(fabric_processes)):
		frappe.throw("Knitting, Dyeing and Compacting must each use a DIFFERENT Process master.")

	# The Process master should declare each tab's transformation shape
	# (is_item_conversion / value_change_attributes) — warn when unmaintained.
	from essdee_yrp.fabric_ipd import validate_consume_mappings, validate_fabric_process_shapes

	validate_fabric_process_shapes(doc)

	# Extra chain steps (Re-Compacting etc.): distinct masters + complete mappings.
	from essdee_yrp.fabric_chain import validate_fabric_chain

	validate_fabric_chain(doc)

	# Consume-role shape rules on the generic fabric value mappings (2026-07-08):
	# from_value required, no Consume+Change on one attribute in a group, and
	# Consume/Introduce only across differing input/output items.
	validate_consume_mappings(doc)

	# Identity-process rows may only treat this IPD's cloth or its yarn.
	allowed_items = {doc.item}
	allowed_items.update(row.item for row in get_yarn_ratio_inputs(doc))
	for row in doc.get("ipd_processes") or []:
		if row.get("process_item") and row.process_item not in allowed_items:
			frappe.throw(
				f"Row {row.idx} of IPD Processes: Process Item {row.process_item} must be "
				f"this IPD's item ({doc.item}) or its yarn ({doc.get('yarn_item') or 'not set'})."
			)

	# A populated recipe is strict (unique, positive, exactly 100). Keep the
	# established blank-yarn draft/rebuild state valid: it deliberately records
	# the later cloth steps while omitting the knitting matrix until yarn is
	# selected. The IPD UI still requires a recipe before normal user save.
	if doc.knitting_process and flt(doc.get("cloth_per_kg_yarn")) <= 0:
		frappe.throw(
			"Enter 'Cloth Kgs per 1 Kg Yarn' on the Knitting tab — the Work Order "
			"needs the yarn to cloth quantity relationship."
		)
	if doc.dyeing_process:
		validate_swap_rows(
			doc.get("dyeing_colour_details") or [],
			"Dyeing Colour Detail",
			"dia",
			"from_colour",
			"to_colour",
		)
	if doc.compacting_process:
		validate_swap_rows(
			doc.get("compacting_dia_details") or [],
			"Compacting Dia Detail",
			"colour",
			"from_dia",
			"to_dia",
		)


def validate_fabric_routes(doc):
	"""Exact final -> knitting Colour/Dia routes on manually/Lot-built CPDs."""
	routes = doc.get("fabric_routes") or []
	if not routes:
		return
	seen = set()
	colour_attribute, dia_attribute = get_colour_attribute(), get_dia_attribute()
	recipe_colours = {
		_attribute_value(row.colour)
		for row in doc.get("colour_yarn_recipes") or []
		if row.cloth_item == doc.item and _attribute_value(row.colour)
	}
	for row in routes:
		values = (
			(_attribute_value(row.finished_colour), colour_attribute, "Finished Colour"),
			(_attribute_value(row.knitting_output_colour), colour_attribute, "Knitting Output Colour"),
			(_attribute_value(row.finished_dia), dia_attribute, "Finished Dia"),
			(_attribute_value(row.knitting_output_dia), dia_attribute, "Knitting Output Dia"),
		)
		for value, attribute, label in values:
			if not value:
				frappe.throw(f"Row {row.idx} of Fabric Routes: select {label}.")
			if not has_attribute_value(attribute, value):
				frappe.throw(f"Row {row.idx} of Fabric Routes: {value} is not a {attribute} value.")
		key = (_attribute_value(row.finished_dia), _attribute_value(row.finished_colour))
		if key in seen:
			frappe.throw(
				f"Row {row.idx} of Fabric Routes duplicates "
				f"{_attribute_value(row.finished_colour)} / {_attribute_value(row.finished_dia)}."
			)
		seen.add(key)
		if row.get("use_dyed_yarn") and _attribute_value(row.knitting_output_colour) != _attribute_value(
			row.finished_colour
		):
			frappe.throw(
				f"Row {row.idx} of Fabric Routes: a dyed-yarn route must use "
				"the Finished Colour as its Knitting Output Colour."
			)
		if recipe_colours and _attribute_value(row.finished_colour) not in recipe_colours:
			frappe.throw(
				f"Row {row.idx} of Fabric Routes: add a Colour-wise Yarn Recipe "
				f"for {_attribute_value(row.finished_colour)}."
			)
	routed_colours = {_attribute_value(row.finished_colour) for row in routes}
	missing_routes = sorted(recipe_colours - routed_colours)
	if missing_routes:
		frappe.throw(
			"Fabric Routes: add at least one finished Dia route for " + ", ".join(missing_routes) + "."
		)

	needs_dyeing = any(
		_attribute_value(row.knitting_output_colour) != _attribute_value(row.finished_colour)
		for row in routes
	)
	needs_compacting = any(
		_attribute_value(row.knitting_output_dia) != _attribute_value(row.finished_dia) for row in routes
	)
	from essdee_yrp.fabric_chain import get_fabric_steps

	change_attributes = set()
	for step in get_fabric_steps(doc):
		attributes = step.get("attribute")
		if not attributes:
			continue
		if not isinstance(attributes, (list, tuple)):
			attributes = [attributes]
		change_attributes.update(attributes)
	if needs_dyeing and colour_attribute not in change_attributes:
		frappe.throw(
			"Fabric Routes whose knitting and finished colours differ need a Colour-changing Fabric Process."
		)
	if needs_compacting and dia_attribute not in change_attributes:
		frappe.throw(
			"Fabric Routes whose knitting and finished Dias differ need a Dia-changing Fabric Process."
		)


def validate_compacting_references(doc):
	"""Validate data-only Compacting Details without feeding matrices or WOs.

	A blank Colour means the Dia mapping applies to every colour. A selected
	Colour is the override/special-case form.
	"""
	seen = set()
	colour_attribute, dia_attribute = get_colour_attribute(), get_dia_attribute()
	for row in doc.get("compacting_reference_details") or []:
		for fieldname, attribute, label in (
			("input_dia", dia_attribute, "Knitting/Input Dia"),
			("compacting_dia", dia_attribute, "Compacting Dia"),
		):
			value = _attribute_value(row.get(fieldname))
			if not value:
				frappe.throw(f"Row {row.idx} of Compacting Reference Details: select {label}.")
			if not has_attribute_value(attribute, value):
				frappe.throw(
					f"Row {row.idx} of Compacting Reference Details: {value} is not a {attribute} value."
				)
		if _attribute_value(row.get("colour")) and not has_attribute_value(
			colour_attribute, _attribute_value(row.get("colour"))
		):
			frappe.throw(
				f"Row {row.idx} of Compacting Details: "
				f"{_attribute_value(row.get('colour'))} is not a {colour_attribute} value."
			)
		key = (
			_attribute_value(row.colour),
			_attribute_value(row.input_dia),
			_attribute_value(row.compacting_dia),
		)
		if key in seen:
			frappe.throw(
				f"Row {row.idx} of Compacting Details duplicates "
				f"{_attribute_value(row.colour) or 'All Colours'} / "
				f"{_attribute_value(row.input_dia)} -> {_attribute_value(row.compacting_dia)}."
			)
		seen.add(key)


def validate_swap_rows(rows, table_label, pin_field, from_field, to_field):
	"""Reject exact duplicate swap rows; allow fan-out.

	The key is the full (pin, from, to) triple: the same (pin, from) mapping to
	SEVERAL distinct to-values is valid piece-dyed fan-out (one greige at one
	dia dyed into many colours — each row becomes its own matrix group with a
	distinct output combo). An EXACT duplicate row is the real hazard: it emits
	two identical matrix groups whose output projections collide, which
	fabric_plan._load_output_indexed_groups marks AMBIGUOUS and the backward
	solver then throws on. (Fan-IN — two froms to one to — stays allowed as
	before and is guarded at solve time by the same AMBIGUOUS marker.)

	Wildcard caveat (pre-existing behavior, unchanged): mixing a CONCRETE row
	with a blank-pin WILDCARD row for the same from-value keeps the classic
	"specific beats wildcard" expansion — the concrete row overrides the
	wildcard for ALL to-values at that pin (fabric_ipd._expand_mapping_indexes
	keys its covered-set on (attr, pin, change_from) only), so a wildcard
	fan-out branch does not surface at a concretely-pinned dia/colour. Loud
	failure mode (requirement entry blocks with "No chain path produces"), and
	the CPD auto-builder only ever emits concrete pins."""
	seen = set()
	for row in rows:
		if not row.get(from_field) or not row.get(to_field):
			frappe.throw(f"Row {row.idx} of {table_label}: enter both the from and to values.")
		key = (row.get(pin_field) or "", row.get(from_field), row.get(to_field))
		if key in seen:
			pin = row.get(pin_field) or "all"
			frappe.throw(
				f"Row {row.idx} of {table_label}: duplicate mapping "
				f"{row.get(from_field)} -> {row.get(to_field)} ({pin_field}: {pin})."
			)
		seen.add(key)


def on_update(doc, method=None):
	from essdee_yrp.essdee_yrp.doctype.sd_yrp_ipd_compacting.sd_yrp_ipd_compacting import (
		persist_staged_compacting_details,
	)

	persist_staged_compacting_details(doc)
	for mapping in getattr(frappe.flags, "delete_bom_mapping", []) or []:
		frappe.delete_doc(
			"YRP Item BOM Attribute Mapping",
			mapping,
			force=True,
			ignore_permissions=True,
			ignore_missing=True,
		)
	frappe.flags.delete_bom_mapping = []


def on_trash(doc, method=None):
	compacting = frappe.db.exists("SD YRP IPD Compacting", {"item_production_detail": doc.name})
	if compacting:
		frappe.delete_doc("SD YRP IPD Compacting", compacting, force=True, ignore_permissions=True)

	# Process matrices are generated dependents of the IPD, not independent
	# masters. Delete them before Frappe checks incoming links so their `ipd`
	# Link does not block deletion of the owning production detail. `force` is
	# required because the IPD still exists until this on_trash hook finishes.
	# If another real document still links the IPD, the later link check raises
	# and the request transaction rolls this cleanup back with the IPD deletion.
	for matrix_name in frappe.get_all(
		"YRP IPD Process Matrix",
		filters={"ipd": doc.name},
		pluck="name",
	):
		frappe.delete_doc(
			"YRP IPD Process Matrix",
			matrix_name,
			force=True,
			ignore_permissions=True,
		)

	# Never delete a mapping still referenced outside this IPD — by an Item or
	# another IPD (legacy cloth IPDs shared docs before ensure_ipd_owned_mappings).
	documents = {
		"YRP Item Item Attribute Mapping": [],
		"YRP Item Dependent Attribute Mapping": [],
		"YRP Item BOM Attribute Mapping": [],
	}
	for attribute in doc.get("item_attributes") or []:
		if attribute.mapping:
			if not is_mapping_shared("YRP Item Item Attribute Mapping", attribute.mapping, doc.name):
				documents["YRP Item Item Attribute Mapping"].append(attribute.mapping)
			attribute.mapping = None

	if doc.dependent_attribute_mapping:
		if not is_mapping_shared(
			"YRP Item Dependent Attribute Mapping", doc.dependent_attribute_mapping, doc.name
		):
			documents["YRP Item Dependent Attribute Mapping"].append(doc.dependent_attribute_mapping)
		doc.dependent_attribute_mapping = None

	for bom in doc.get("item_bom") or []:
		if bom.attribute_mapping:
			if not is_mapping_shared("YRP Item BOM Attribute Mapping", bom.attribute_mapping, doc.name):
				documents["YRP Item BOM Attribute Mapping"].append(bom.attribute_mapping)
			bom.attribute_mapping = None

	delete_docs(documents)


def validate_duplicate_bom_items(doc):
	"""Reject repeated unmapped BOM items; mapped rows, including copies awaiting their mapping, may repeat."""
	items = []
	for row in doc.get("item_bom") or []:
		if not row.based_on_attribute_mapping and not row.flags.pending_attribute_mapping:
			if row.item in items:
				frappe.throw(f"Duplicate Item in BOM {row.item} in Row {row.idx}")
			items.append(row.item)


def apply_ipd_settings_defaults(doc):
	if doc.flags.get("skip_ipd_settings_defaults"):
		return
	if not doc.is_new() or not frappe.db.exists("DocType", "SD YRP IPD Settings"):
		return

	settings = frappe.get_single("SD YRP IPD Settings")
	if is_cloth_ipd(doc):
		# A manually authored generic Fabric Processes chain is authoritative.
		# Filling hidden legacy process fields beside it changes how the builder
		# recognises Knitting/Dyeing and can collapse exact route matrices.
		defaults = {"cloth_per_kg_yarn": "default_cloth_per_kg_yarn"}
		if not doc.get("fabric_processes"):
			defaults.update(
				{
					"knitting_process": "default_knitting_process",
					"dyeing_process": "default_dyeing_process",
					"compacting_process": "default_compacting_process",
				}
			)
	else:
		defaults = {
			"packing_process": "default_packing_process",
			"pack_in_stage": "default_pack_in_stage",
			"pack_out_stage": "default_pack_out_stage",
			"packing_attribute": "default_packing_attribute",
			"stiching_process": "default_stitching_process",
			"stiching_attribute": "default_stitching_attribute",
			"stiching_in_stage": "default_stitching_in_stage",
			"stiching_out_stage": "default_stitching_out_stage",
			"cutting_process": "default_cutting_process",
		}
	for fieldname, setting_fieldname in defaults.items():
		if doc.meta.get_field(fieldname) and not doc.get(fieldname):
			doc.set(fieldname, settings.get(setting_fieldname))


def save_combination_detail_fields(doc):
	if doc.get("set_item_detail") and doc.is_set_item:
		doc.set("set_item_combination_details", save_item_details(doc.set_item_detail))

	if doc.get("stiching_item_detail"):
		doc.set(
			"stiching_item_combination_details",
			save_item_details(doc.stiching_item_detail, ipd_doc=doc),
		)


def clear_set_item_fields_when_disabled(doc):
	if doc.is_set_item:
		return

	doc.set("set_item_combination_details", [])
	doc.major_attribute_value = None
	doc.set_item_attribute = None


def _strip_label(value):
	return value.strip() if isinstance(value, str) else value


def _strip_labelled_json(doc, fieldname, item_key):
	value = update_if_string_instance(doc.get(fieldname))
	if not isinstance(value, dict) or not value:
		return
	if "select_list" in value:
		value["select_list"] = [_strip_label(label) for label in value.get("select_list") or []]
	for item in value.get("items") or []:
		if item_key in item:
			item[item_key] = _strip_label(item[item_key])
	doc.set(fieldname, value)


def strip_cloth_names(doc):
	"""Strip stray spaces from cloth names and every label that points at them."""
	for row in doc.get("cloth_detail") or []:
		row.name1 = _strip_label(row.name1)
	_strip_labelled_json(doc, "cutting_cloths_json", "Cloth")
	_strip_labelled_json(doc, "stiching_accessory_json", "cloth_type")
	mapping = update_if_string_instance(doc.get("panel_wise_cloth_mapping_json"))
	if not isinstance(mapping, dict) or not mapping:
		return
	mapping["cloth_options"] = [_strip_label(label) for label in mapping.get("cloth_options") or []]
	for panel in mapping.get("panels") or []:
		for row in panel.get("rows") or []:
			for cell in (row.get("values") or {}).values():
				if isinstance(cell, dict) and "cloth" in cell:
					cell["cloth"] = _strip_label(cell["cloth"])
	doc.panel_wise_cloth_mapping_json = mapping


def validate_cloth_detail_names(doc):
	names = [_strip_label(row.name1) for row in doc.get("cloth_detail") or []]
	if len(set(names)) != len(names):
		frappe.throw("Duplicates are occured in the cloth detail")


def sync_cutting_cloth_select_list(doc):
	cut_json = update_if_string_instance(doc.cutting_cloths_json)
	if not isinstance(cut_json, dict) or not cut_json:
		return

	cut_json["select_list"] = [_strip_label(row.name1) for row in doc.get("cloth_detail") or []]
	doc.cutting_cloths_json = cut_json


def sync_marker_groups(doc):
	if not doc.get("marker_details"):
		return

	group_rows = []
	for item in doc.marker_details:
		selected = item.get("selected") or []
		selected.sort()
		group_panels = ",".join(selected)
		if group_panels:
			group_rows.append({"group_panels": group_panels})
	doc.set("cutting_marker_groups", group_rows)


def validate_set_item_defaults(doc):
	if not doc.is_set_item or doc.is_new() or not frappe.db.exists("YRP Item Production Detail", doc.name):
		return

	previous_is_set_item = attribute_db.get_value("YRP Item Production Detail", doc.name, "is_set_item")
	if not previous_is_set_item:
		return

	mapping = get_attribute_mapping(doc, doc.set_item_attribute)
	if not mapping:
		frappe.throw(f"Mapping is required for Set Item Attribute {doc.set_item_attribute}")

	map_doc = get_mapping_document(mapping, cached=True)
	map_values = [_attribute_value(row.attribute_value) for row in map_doc.values]

	check_dict = {}
	for row in doc.get("stiching_item_details") or []:
		if row.is_default:
			if check_dict.get(_attribute_value(row.set_item_attribute_value)):
				frappe.throw(
					f"Select only one Is Default for {_attribute_value(row.set_item_attribute_value)}"
				)
			check_dict[_attribute_value(row.set_item_attribute_value)] = 1

	if len(check_dict) < len(map_values):
		frappe.throw("Select Is default for all Set Item Attributes")


def create_new_mapping_values(doc):
	for attribute in doc.get("item_attributes") or []:
		if attribute.mapping:
			source = get_mapping_document(attribute.mapping, cached=True)
			copy = frappe.copy_doc(source)
			copy.insert(ignore_permissions=True)
			attribute.mapping = copy.name

	if doc.dependent_attribute_mapping:
		source = frappe.get_cached_doc(
			"YRP Item Dependent Attribute Mapping", doc.dependent_attribute_mapping
		)
		copy = frappe.copy_doc(source)
		copy.insert(ignore_permissions=True)
		doc.dependent_attribute_mapping = copy.name

	for bom in doc.get("item_bom") or []:
		if bom.based_on_attribute_mapping and bom.attribute_mapping:
			source = frappe.get_doc("YRP Item BOM Attribute Mapping", bom.attribute_mapping)
			copy = frappe.copy_doc(source)
			set_if_has_field(copy, "item", doc.item)
			set_if_has_field(copy, "bom_item", bom.item)
			set_if_has_field(copy, "item_production_detail", doc.name)
			copy.insert(ignore_permissions=True)
			bom.attribute_mapping = copy.name
		else:
			bom.attribute_mapping = None


def ensure_ipd_owned_mappings(doc):
	"""An IPD must never share mapping documents with an Item or another IPD —
	it keeps its own copies so they can diverge. Replaces any shared mapping
	(legacy cloth IPDs, duplicated IPDs, re-selecting the item on a saved IPD)
	with a fresh copy."""
	for attribute in doc.get("item_attributes") or []:
		if attribute.mapping and is_mapping_shared(
			"YRP Item Item Attribute Mapping", attribute.mapping, doc.name
		):
			source = get_mapping_document(attribute.mapping, cached=True)
			copy = frappe.copy_doc(source)
			copy.insert(ignore_permissions=True)
			attribute.mapping = copy.name

	if doc.dependent_attribute_mapping and is_mapping_shared(
		"YRP Item Dependent Attribute Mapping", doc.dependent_attribute_mapping, doc.name
	):
		source = frappe.get_cached_doc(
			"YRP Item Dependent Attribute Mapping", doc.dependent_attribute_mapping
		)
		copy = frappe.copy_doc(source)
		copy.insert(ignore_permissions=True)
		doc.dependent_attribute_mapping = copy.name

	for bom in doc.get("item_bom") or []:
		if bom.attribute_mapping and is_mapping_shared(
			"YRP Item BOM Attribute Mapping", bom.attribute_mapping, doc.name
		):
			source = frappe.get_doc("YRP Item BOM Attribute Mapping", bom.attribute_mapping)
			copy = frappe.copy_doc(source)
			set_if_has_field(copy, "item", doc.item)
			set_if_has_field(copy, "bom_item", bom.item)
			copy.insert(ignore_permissions=True)
			bom.attribute_mapping = copy.name


def is_mapping_shared(doctype, name, ipd_name):
	"""True when a mapping doc is referenced outside this IPD — by an Item's
	attribute rows / dependent mapping, or by another IPD. Shared docs must
	never be deleted and get replaced by an owned copy on save. The current
	item alone is not enough to check: a legacy duplicate can carry mappings
	belonging to a DIFFERENT item than doc.item."""
	if doctype == "YRP Item Item Attribute Mapping":
		return bool(
			frappe.db.exists("YRP Item Item Attribute", {"mapping": name})
			or frappe.db.exists("Item Variant Attribute", {"mapping": name, "parenttype": "Item"})
			or frappe.db.exists("YRP IPD Item Attribute", {"mapping": name, "parent": ["!=", ipd_name]})
		)
	if doctype == "YRP Item Dependent Attribute Mapping":
		return bool(
			frappe.db.exists("Item", {"dependent_attribute_mapping": name})
			or frappe.db.exists(
				"YRP Item Production Detail", {"dependent_attribute_mapping": name, "name": ["!=", ipd_name]}
			)
		)
	if doctype == "YRP Item BOM Attribute Mapping":
		return bool(frappe.db.exists("YRP Item BOM", {"attribute_mapping": name, "parent": ["!=", ipd_name]}))
	return False


def update_mapping_values(doc):
	for attribute in doc.get("item_attributes") or []:
		if not attribute.mapping:
			mapping = frappe.new_doc("YRP Item Item Attribute Mapping")
			mapping.attribute_name = attribute.attribute
			mapping.insert(ignore_permissions=True)
			attribute.mapping = mapping.name

	frappe.flags.delete_bom_mapping = []
	for bom in doc.get("item_bom") or []:
		if bom.based_on_attribute_mapping and not bom.attribute_mapping:
			mapping = frappe.new_doc("YRP Item BOM Attribute Mapping")
			set_if_has_field(mapping, "item_production_detail", doc.name)
			set_if_has_field(mapping, "item", doc.item)
			set_if_has_field(mapping, "bom_item", bom.item)

			item_attribute_rows = []
			if doc.packing_attribute:
				item_attribute_rows.append({"attribute": doc.packing_attribute})
			mapping.set("item_attributes", item_attribute_rows)
			mapping.set("bom_item_attributes", get_item_attribute_rows(bom.item))
			mapping.flags.ignore_validate = True
			mapping.insert(ignore_permissions=True)
			bom.attribute_mapping = mapping.name

		elif not bom.based_on_attribute_mapping and bom.attribute_mapping:
			frappe.flags.delete_bom_mapping.append(bom.attribute_mapping)
			bom.attribute_mapping = None


def validate_packing_fields(doc):
	if doc.is_new():
		return

	if doc.based_on_other_attribute_mapping:
		if doc.packing_mode == "Size Ratio Packing":
			if any(row.quantity for row in doc.get("packing_size_details") or []):
				validate_packing_size_details(doc, ratio_mode=True)
		elif doc.packing_mode == "Size Wise Packing":
			doc.packing_combo = 1
		else:
			validate_packing_assortment(doc)
		return

	validate_packing_attribute_details(doc)


def validate_packing_attribute_details(doc):
	if cint(doc.packing_combo) == 0:
		frappe.throw("The packing combo should not be zero")

	if cint(doc.packing_attribute_no) == 0:
		frappe.throw("The packing attribute no should not be zero")

	if not doc.packing_attribute:
		frappe.throw("Packing Attribute is required")

	mapping = get_attribute_mapping(doc, doc.packing_attribute)
	if not mapping:
		frappe.throw(f"Mapping is required for Packing Attribute {doc.packing_attribute}")

	map_doc = get_mapping_document(mapping, cached=True)
	if len(map_doc.values) < cint(doc.packing_attribute_no):
		frappe.throw(
			f"The Packing attribute no is {doc.packing_attribute_no} "
			f"But there is only {len(map_doc.values)} attributes are available"
		)

	rows = doc.get("packing_attribute_details") or []
	if len(rows) != cint(doc.packing_attribute_no):
		frappe.throw(f"Only {doc.packing_attribute_no} {doc.packing_attribute}'s are required")

	attributes = set()
	if doc.auto_calculate:
		for row in rows:
			attributes.add(_attribute_value(row.attribute_value))
			row.quantity = 0
	else:
		total = 0.0
		for row in rows:
			if not row.quantity:
				frappe.throw(
					"Enter value in Packing Attribute Details, Zero is not considered as a valid quantity"
				)
			total += flt(row.quantity)
			attributes.add(_attribute_value(row.attribute_value))

		if total != flt(doc.packing_combo):
			frappe.throw(f"In Packing Attribute Details, the sum of quantity should be {doc.packing_combo}")

	if len(attributes) != len(rows):
		frappe.throw("Duplicate Attribute values are occured in Packing Attribute Details")


def validate_packing_size_details(doc, ratio_mode):
	rows = doc.get("packing_size_details") or []
	if not rows:
		frappe.throw("Enter the Packing Size Details for the selected Packing Mode.")

	valid_sizes = get_ipd_attribute_values(doc, doc.primary_item_attribute)
	seen = set()
	for row in rows:
		if not row.quantity or row.quantity <= 0:
			frappe.throw("Quantity should be greater than zero in Packing Size Details.")
		if _attribute_value(row.attribute_value) in seen:
			frappe.throw(f"Duplicate size '{_attribute_value(row.attribute_value)}' in Packing Size Details.")
		seen.add(_attribute_value(row.attribute_value))
		if valid_sizes and _attribute_value(row.attribute_value) not in valid_sizes:
			frappe.throw(
				f"'{_attribute_value(row.attribute_value)}' is not a valid {doc.primary_item_attribute} for this item."
			)

	if ratio_mode:
		if flt(doc.packing_combo) <= 0:
			frappe.throw(
				"The Packing Combo (pieces per box) should be greater than zero for Size Ratio Packing."
			)
		total = sum(flt(row.quantity) for row in rows)
		if total != flt(doc.packing_combo):
			frappe.throw(
				f"In Packing Size Details, the sum of quantity should be {doc.packing_combo} "
				"(the Packing Combo)."
			)


def validate_packing_assortment(doc):
	data = update_if_string_instance(doc.packing_assortment_json) or {}
	if not data.get("boxes"):
		frappe.throw("Generate the Packing Assortment (Get Packing Combination) before saving.")

	separator_attribute = resolve_packing_separator(doc)
	item_attr_names = {row.attribute for row in doc.get("item_attributes") or []}
	errors = check_assortment_data(data, separator_attribute, item_attr_names)
	if errors:
		frappe.throw("<br>".join(errors))


def validate_stiching_fields(doc):
	# Packing, Stitching, and Cutting tabs are intentionally hidden until the
	# garment IPD has been inserted once.  Allow that initial draft save; from
	# the second save onward the downstream configuration stays strict.
	if doc.is_new():
		return

	if not doc.stiching_process:
		return

	rows = doc.get("stiching_item_details") or []
	if len(rows) == 0:
		frappe.throw("Enter stiching attribute details")

	attributes = set()
	for row in rows:
		if not row.quantity:
			frappe.throw("Enter value in Stiching Item Details, Zero is not considered as a valid quantity")
		attributes.add(_attribute_value(row.stiching_attribute_value))

	if len(attributes) != len(rows):
		frappe.throw("Duplicate Attribute values are occured in Stiching Item Details")


def validate_cutting_fields(doc):
	if not doc.cutting_process:
		return

	cloth_attributes = [row.attribute for row in doc.get("cloth_attributes") or []]
	cutting_attributes = [row.attribute for row in doc.get("cutting_attributes") or []]
	accessory_attributes = [row.attribute for row in doc.get("accessory_attributes") or []]

	if (
		not doc.is_same_packing_attribute
		and doc.stiching_attribute
		and doc.stiching_attribute not in cutting_attributes
		and len(cutting_attributes) > 0
	):
		frappe.throw(f"{doc.stiching_attribute} Should be in Cutting Combination")

	if doc.stiching_attribute in cloth_attributes and doc.stiching_attribute not in cutting_attributes:
		frappe.throw(f"Please mention the {doc.stiching_attribute} in Cutting Combination")

	previous_is_set_item = None
	if not doc.is_new() and frappe.db.exists("YRP Item Production Detail", doc.name):
		previous_is_set_item = attribute_db.get_value("YRP Item Production Detail", doc.name, "is_set_item")

	if previous_is_set_item:
		if (
			doc.is_set_item
			and doc.set_item_attribute not in accessory_attributes
			and len(accessory_attributes) > 0
		):
			frappe.throw(f"{doc.set_item_attribute} should be in the Accessory Combination")

		if (
			doc.is_set_item
			and doc.set_item_attribute not in cutting_attributes
			and len(cutting_attributes) > 0
		):
			frappe.throw(f"{doc.set_item_attribute} Should be in the Cutting Combination")

	if doc.is_same_packing_attribute:
		for row in doc.get("stiching_item_combination_details") or []:
			row.attribute_value = _attribute_value(row.major_attribute_value)


def validate_accessory_fields(doc):
	if len(doc.get("accessory_attributes") or []) == 0:
		return
	if not update_if_string_instance(doc.cloth_accessory_json):
		return
	if not update_if_string_instance(doc.stiching_accessory_json):
		frappe.throw("Enter the Details for Stitching Accessory Combination")
	for fieldname, key, label in (
		("cloth_accessory_json", "Accessory", _("Accessory consumption")),
		("stiching_accessory_json", "accessory", _("Accessory colour and cloth")),
	):
		if unmapped := get_unmapped_accessories(doc, fieldname, key):
			frappe.throw(
				_("Accessory {0} has no row in {1}. Refresh that grid and fill it.").format(
					", ".join(unmapped), label
				)
			)


def sync_emblishment_processes(doc):
	emblishment_data = update_if_string_instance(doc.emblishment_details_json)
	if not isinstance(emblishment_data, dict) or not emblishment_data:
		return

	existing = {row.process_name: row for row in doc.get("ipd_processes") or []}
	for process_name in emblishment_data:
		if process_name in existing:
			row = existing[process_name]
			set_process_stage(row, _attribute_value(doc.stiching_in_stage))
		else:
			row = {"process_name": process_name}
			set_process_stage(row, _attribute_value(doc.stiching_in_stage))
			doc.append("ipd_processes", row)


def set_process_stage(row, stage):
	if not stage:
		return
	if isinstance(row, dict):
		row["in_stage"] = stage
		row["out_stage"] = stage
		return
	if row.meta.get_field("stage"):
		row.stage = stage
	else:
		row.in_stage = stage
		row.out_stage = stage


def get_attribute_mapping(doc, attribute):
	for row in doc.get("item_attributes") or []:
		if row.attribute == attribute:
			return row.mapping
	return None


def get_item_attribute_rows(item):
	if not item or not frappe.db.exists("Item", item):
		return []

	item_doc = frappe.get_cached_doc("Item", item)
	return [{"attribute": row.attribute} for row in item_doc.get("attributes") or []]


def get_ipd_attribute_values(doc, attribute):
	if not attribute:
		return []
	mapping = get_attribute_mapping(doc, attribute)
	if not mapping:
		return []

	map_doc = get_mapping_document(mapping, cached=True)
	return [_attribute_value(row.attribute_value) for row in map_doc.values]


def resolve_packing_separator(doc):
	dependent = get_dependent_attribute_details(doc.dependent_attribute_mapping)
	pack_stage_attrs = (
		dependent["attr_list"].get(_attribute_value(doc.pack_out_stage), {}).get("attributes") or []
	)
	if len(pack_stage_attrs) != 1:
		frappe.throw(
			"Packing assortment needs the pack-out stage to keep exactly ONE box attribute "
			f"(the separator), but it keeps {pack_stage_attrs}. Set the Item Dependent Attribute "
			"Mapping pack stage to keep just the box attribute."
		)
	return pack_stage_attrs[0]


def check_assortment_data(data, separator_attribute, item_attr_names):
	errors = []
	boxes = data.get("boxes") or []
	if not boxes:
		errors.append("Generate and fill the Packing Assortment before saving.")
		return errors

	for attr in data.get("assortment_attributes") or []:
		if attr not in item_attr_names:
			errors.append(f"Assortment attribute '{attr}' is not an attribute of this item.")

	for box in boxes:
		rows = box.get("rows") or []
		if sum((row.get("qty") or 0) for row in rows) <= 0:
			errors.append(f"Box '{box.get('box')}' has a zero total quantity.")
		separator_values = {row.get(separator_attribute) for row in rows if separator_attribute in row}
		if box.get("separator_value") is not None:
			separator_values.add(box.get("separator_value"))
		separator_values.discard(None)
		if len(separator_values) > 1:
			errors.append(
				f"Box '{box.get('box')}' mixes more than one {separator_attribute} "
				f"({sorted(separator_values)}). A box may vary only the assorted dimension."
			)
	return errors


def save_item_details(combination_item_detail, ipd_doc=None):
	combination_item_detail = update_if_string_instance(combination_item_detail)
	item_detail = []
	set_item_stitching_attrs = {}
	set_item_packing_combination = {}

	if ipd_doc and ipd_doc.is_set_item:
		set_item_stitching_attrs = get_stich_details(ipd_doc)
		for row in ipd_doc.get("set_item_combination_details") or []:
			set_item_packing_combination.setdefault(_attribute_value(row.major_attribute_value), {})
			set_item_packing_combination[_attribute_value(row.major_attribute_value)][
				_attribute_value(row.set_item_attribute_value)
			] = _attribute_value(row.attribute_value)

	values = combination_item_detail.get("values") or []
	if set_item_stitching_attrs:
		values = current_set_combination_values(values, set_item_packing_combination, ipd_doc)
	for idx, item in enumerate(values):
		for value in item.get("val") or {}:
			row = {
				"index": idx,
				"major_attribute_value": item.get("major_attribute"),
				"set_item_attribute_value": value,
				"attribute_value": item["val"][value],
			}
			if ipd_doc and ipd_doc.is_set_item and set_item_stitching_attrs.get(value):
				part = set_item_stitching_attrs[value]
				row["major_attribute_value"] = set_part_colour(set_item_packing_combination, item, part)
			item_detail.append(row)
	return item_detail


def current_set_combination_values(values, set_item_packing_combination, ipd_doc):
	"""Drops stale rows of colours removed from packing."""
	packed = {_attribute_value(row.attribute_value) for row in ipd_doc.get("packing_attribute_details") or []}
	return [
		item
		for item in values
		if item.get("major_attribute") in set_item_packing_combination or item.get("major_attribute") in packed
	]


def set_part_colour(set_item_packing_combination, item, part):
	major = item.get("major_attribute")
	if major not in set_item_packing_combination:
		frappe.throw(f"Fill the Set Item combination for {major} before the Stitching combination.")
	return set_item_packing_combination[major][part]


def get_stich_details(doc):
	return {
		_attribute_value(row.stiching_attribute_value): _attribute_value(row.set_item_attribute_value)
		for row in doc.get("stiching_item_details") or []
	}


def set_if_has_field(doc, fieldname, value):
	if doc.meta.get_field(fieldname):
		doc.set(fieldname, value)


def delete_docs(documents):
	for doctype, names in documents.items():
		if names:
			frappe.db.delete(doctype, {"name": ["in", names]})

import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

import { dirtyPatch, packingDerived, recordActions } from "../src/departments/merch/ipd/ipdEditor.js"
import { packingChanges } from "../src/departments/merch/ipd/sections/packingSection.js"

const source = (path) => readFileSync(new URL(`../src/${path}`, import.meta.url), "utf8")

test("approved IPD offers the Edit button only when the server allows approved_edits", () => {
	const allowed = { allowed: true, label: "Edit" }
	const keys = (capabilities) => recordActions({ approved: true, capabilities }).map((action) => action.key)
	assert.deepEqual(keys({ approved_edits: allowed, revert_approval: allowed }), ["edit", "revert_approval"])
	assert.deepEqual(keys({ approved_edits: { allowed: false }, revert_approval: allowed }), ["revert_approval"])
	assert.equal(recordActions({ approved: true, capabilities: { approved_edits: allowed } })[0].label, "Edit")
	assert.equal(recordActions({ approved: true, capabilities: { approved_edits: { allowed: true } } })[0].label, "Edit")
})

test("restricted editor opens full IPD Processes and Embellishment tables on Approved IPDs", () => {
	const section = source("departments/merch/ipd/sections/IpdProcessesSection.vue")
	assert.match(section, /part === 'general' && \(!editor\.readonly \|\| editor\.approvedEdits\)" label="Add process"/)
	assert.doesNotMatch(section, /lockSavedRows/)
	assert.match(section, /v-if="stageMismatches && \(!editor\.readonly \|\| editor\.approvedEdits\)"/)
	assert.match(section, /:model-value="embellishment\.model"\n\t+:readonly="editor\.readonly && !editor\.approvedEdits"/)
	assert.match(section, /:removable-rows="!editor\.readonly \|\| editor\.approvedEdits"\n\t+@update:model-value="updateEmbellishment"/)
	assert.match(section, /<div v-if="!editor\.readonly \|\| editor\.approvedEdits" class="ipd-inline-add">/)
	const editor = source("departments/merch/ipd/useIpdEditor.js")
	assert.match(editor, /const canEditMappings = computed\(\(\) => !viewOnly\.value\)/)
	assert.match(editor, /readonly: viewOnly, approvedEdits, canEdit, canEditMappings/)
	assert.match(editor, /if \(canEdit\(field\) && gridDiffers\(gridKey, merged\.value, draft\[field\]\)\)/)
})

test("editor is view only whenever the server denies edit, including no write permission", () => {
	const editor = source("departments/merch/ipd/useIpdEditor.js")
	assert.match(editor, /const viewOnly = computed\(\(\) => Boolean\(payload\.value\) && !capabilities\.value\.edit\?\.allowed\)/)
	const desk = readFileSync(new URL("../../essdee_yrp/public/js/item_production_detail.js", import.meta.url), "utf8")
	assert.match(desk, /return frm\.is_new\(\) \|\| frappe\.perm\.has_perm\(frm\.doctype, 0, "write", frm\.doc\)/)
	assert.match(desk, /const view_only = cloth \|\| !can_write_ipd\(frm\)/)
	const lock = readFileSync(new URL("../../essdee_yrp/public/js/ipd_mapping_lock.js", import.meta.url), "utf8")
	assert.match(lock, /__onload\?\.ipd_mapping_lock/)
	assert.match(lock, /frm\.disable_form\(\)/)
})

test("packingChanges never dirties locked packing_attribute_no and lets assortment edit packing_combo", () => {
	const draft = {
		based_on_other_attribute_mapping: 0,
		packing_mode: "",
		auto_calculate: 0,
		packing_combo: 4,
		packing_attribute_no: 99,
		packing_attribute_details: [{ attribute_value: "Red", quantity: 2 }, { attribute_value: "Blue", quantity: 2 }],
	}
	const toggled = packingChanges(draft, { based_on_other_attribute_mapping: 1 })
	assert.deepEqual(toggled, { based_on_other_attribute_mapping: 1 })
	assert.equal("packing_attribute_no" in toggled, false)

	const qtyEdited = packingChanges(draft, {
		packing_attribute_details: [{ attribute_value: "Red", quantity: 3 }, { attribute_value: "Blue", quantity: 3 }],
	})
	assert.deepEqual(qtyEdited, {
		packing_attribute_details: [{ attribute_value: "Red", quantity: 3 }, { attribute_value: "Blue", quantity: 3 }],
		packing_combo: 6,
	})
	assert.equal("packing_attribute_no" in qtyEdited, false)

	const assortmentDraft = { ...draft, based_on_other_attribute_mapping: 1, packing_mode: "" }
	assert.equal(packingDerived(assortmentDraft).packing_combo, undefined)
	const comboEdited = packingChanges(assortmentDraft, { packing_combo: 6 })
	assert.deepEqual(comboEdited, { packing_combo: 6 })

	// Quantity-only edit on packing_attribute_details must not append locked combination virtuals
	const cleanFull = {
		...draft,
		is_set_item: 1,
		set_item_detail: { attributes: ["Top"], values: [{ major_attribute: "Red", val: { Top: "Red" } }] },
		stiching_item_detail: { attributes: ["Front"], values: [{ major_attribute: "Red", val: { Front: "Red" } }] },
	}
	const qtyOnlyPatch = dirtyPatch({ ...cleanFull, ...qtyEdited }, cleanFull)
	assert.deepEqual(Object.keys(qtyOnlyPatch).sort(), ["packing_attribute_details", "packing_combo"])
	// Changing attribute values (draft IPD) still triggers combination virtuals
	const valuesChangedPatch = dirtyPatch(
		{ ...cleanFull, packing_attribute_details: [{ attribute_value: "Red", quantity: 2 }] },
		cleanFull,
	)
	assert.ok("set_item_detail" in valuesChangedPatch)
	assert.ok("stiching_item_detail" in valuesChangedPatch)
})

test("approved edits strictly limit editable controls in /web and Desk to the 3 allowed areas", () => {
	const editor = source("departments/merch/ipd/useIpdEditor.js")
	assert.match(editor, /const canEdit = \(fieldname\) => !viewOnly\.value \|\| approvedFields\.value\.has\(fieldname\)/)
	assert.match(editor, /capabilities\.value\.approved_edits\?\.fields/)
	assert.match(editor, /payload\.value\?\.matrix_regenerated \? "IPD saved & process matrix regenerated" : "IPD saved"/)
	const packing = source("departments/merch/ipd/sections/IpdPackingSection.vue")
	assert.match(packing, /ref="packingValues"[\s\S]*?:readonly="editor\.readonly"/)
	assert.match(packing, /ref="quantityGrid"[\s\S]*?:readonly="!editor\.canEdit\('packing_attribute_details'\)"/)
	const fields = source("departments/merch/ipd/sections/IpdFields.vue")
	assert.match(fields, /visibleFields\.value\.some\(\(field\) => editor\.canEdit\(field\.fieldname\)\)/)
	assert.match(fields, /:disabled="Boolean\(field\.disabled\) \|\| !editor\.canEdit\(field\.fieldname\)"/)
	const notice = source("departments/merch/ipd/sections/IpdGridNotice.vue")
	assert.match(notice, /GRID_FIELDS\[props\.gridKey\] \? editor\.canEdit\(GRID_FIELDS\[props\.gridKey\]\) : !editor\.readonly/)
	const page = source("departments/merch/ipd/IpdPage.vue")
	assert.match(page, /edit IPD Processes, Packing \(Based on Other Attribute Mapping and Packing Combo\), and Embellishment/)

	const desk = readFileSync(new URL("../../essdee_yrp/public/js/item_production_detail.js", import.meta.url), "utf8")
	const editableBlock = desk.match(/const APPROVED_IPD_EDITABLE_FIELDS = new Set\(\[([\s\S]*?)\]\);/)?.[1] || ""
	for (const allowedField of [
		"ipd_processes",
		"emblishment_details_html",
		"based_on_other_attribute_mapping",
		"packing_mode",
		"packing_size_details",
		"packing_assortment_attributes",
		"get_packing_combination",
		"packing_assortment_html",
		"packing_assortment_json",
		"packing_attribute_details",
		"packing_combo",
	]) {
		assert.match(editableBlock, new RegExp(`"${allowedField}"`))
	}
	for (const lockedField of [
		"auto_calculate",
		"packing_attribute_no",
		"stiching_items_html",
		"dependent_attribute_details_html",
		"cutting_items_html",
	]) {
		assert.doesNotMatch(editableBlock, new RegExp(`"${lockedField}"`))
	}
	assert.match(desk, /function is_combination_locked\(frm\) \{\n\treturn is_locked_ipd\(frm\);\n\}/)
	assert.match(desk, /function sync_approved_packing_combo_lock\(frm\)/)
	assert.match(desk, /function sync_derived_packing_combo\(frm\)/)
	assert.match(desk, /function set_packing_attribute_quantity_only\(frm, locked\)/)
	assert.match(desk, /update_docfield_property\("quantity", "read_only", locked && frm\.doc\.auto_calculate \? 1 : 0\)/)
	assert.match(desk, /frappe\.ui\.form\.on\("SD YRP Item Production Detail Packing Attribute Detail"/)
	assert.match(desk, /frappe\.ui\.form\.on\("SD YRP Item Production Detail Packing Size Detail"/)
	assert.match(desk, /based_on_other_attribute_mapping\(frm\)\{\n\t\tsync_approved_packing_combo_lock\(frm\)\n\t\tsync_derived_packing_combo\(frm\)/)
	assert.match(desk, /frm\.emblishment\.set_panels_only\(false\)/)
	const deskEmbellishment = readFileSync(new URL("../../essdee_yrp/public/js/Item_Po_detail/EmblishmentDetails.vue", import.meta.url), "utf8")
	assert.match(deskEmbellishment, /function delete_item\(process\)\{[\s\S]*?cur_frm\.dirty\(\)/)
	const approvedValidate = desk.match(/if\(is_approved_ipd\(frm\)\)\{([\s\S]*?)\n\t\t\}/)?.[1] || ""
	assert.ok(approvedValidate, "approved validate branch exists")
	assert.doesNotMatch(approvedValidate, /serialise_combination_widgets/)
	assert.match(approvedValidate, /delete frm\.doc\.set_item_detail/)
	assert.match(approvedValidate, /delete frm\.doc\.stiching_item_detail/)
})

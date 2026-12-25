<template>
	<Dialog
		:visible="visible"
		modal
		class="we-row-dialog"
		:dismissable-mask="false"
		@update:visible="onUpdateVisible"
	>
		<template #header>
			<div class="we-dialog-header">
				<div class="we-dialog-header__copy">
					<h3 class="we-dialog-header__title">{{ dialogTitle }}</h3>
					<span v-if="subtitle" class="we-dialog-subtitle">{{ subtitle }}</span>
				</div>
			</div>
		</template>

		<div class="we-dialog-body">
			<div class="we-form-grid we-form-grid--2">
				<div class="we-field">
					<label for="we-row-lot">Lot<span class="we-required" aria-hidden="true">*</span></label>
					<LinkField
						ref="lotFieldRef"
						input-id="we-row-lot"
						doctype="SD YRP Lot"
						:model-value="draft.lot"
						:reset-version="lotResetVersion"
						:search-handler="searchLots"
						:disabled="!lotChoices.length"
						:invalid="Boolean(errors.lot)"
						:show-open-button="false"
						:allow-create="false"
						:show-validation-message="false"
						:delay="0"
						show-clear
						aria-label="Lot"
						:placeholder="draft.item ? (lotChoices.length ? 'Search lot for item…' : 'No lots for item') : (lotChoices.length ? 'Search lot…' : 'No lots available')"
						@update:model-value="onLotModelUpdate"
						@select="onLotSelect"
						@clear="onLotClear"
					/>
					<span v-if="errors.lot" class="we-field-note we-field-note--bad">{{ errors.lot }}</span>
					<span v-else-if="selectedLotMeta?.production_detail" class="we-field-note">{{ selectedLotMeta.production_detail }}</span>
				</div>

				<div class="we-field">
					<label for="we-row-item">Item<span class="we-required" aria-hidden="true">*</span></label>
					<LinkField
						ref="itemFieldRef"
						input-id="we-row-item"
						doctype="Item"
						:model-value="draft.item"
						:reset-version="itemResetVersion"
						:search-handler="searchItems"
						:disabled="Boolean(draft.lot) || !itemChoices.length"
						:invalid="Boolean(errors.item)"
						:show-open-button="false"
						:allow-create="false"
						:show-validation-message="false"
						:delay="0"
						:show-clear="!draft.lot && Boolean(draft.item)"
						aria-label="Item"
						:placeholder="itemChoices.length ? 'Search item…' : 'No items available'"
						@update:model-value="onItemModelUpdate"
						@select="onItemSelect"
						@clear="onItemClear"
					/>
					<span v-if="errors.item" class="we-field-note we-field-note--bad">{{ errors.item }}</span>
					<span v-else-if="draft.lot" class="we-field-note">Auto-set from lot (clear lot to change)</span>
				</div>
			</div>

			<div class="we-form-grid we-form-grid--2">
				<div class="we-field">
					<label for="we-row-op">Operation<span class="we-required" aria-hidden="true">*</span></label>
					<LinkField
						input-id="we-row-op"
						doctype="SD YRP Work Entry Operation"
						:model-value="draft.operation"
						:reset-version="opResetVersion"
						:search-handler="searchOperations"
						:disabled="!operationChoices.length"
						:invalid="Boolean(errors.operation)"
						:show-open-button="false"
						:allow-create="false"
						:show-validation-message="false"
						:delay="0"
						show-clear
						aria-label="Operation"
						:placeholder="operationChoices.length ? 'Search operation…' : 'No operations available'"
						@update:model-value="onOperationModelUpdate"
						@select="onOperationSelect"
						@clear="onOperationClear"
					/>
					<span v-if="errors.operation" class="we-field-note we-field-note--bad">{{ errors.operation }}</span>
				</div>

				<div class="we-field">
					<label for="we-row-uom">UOM<span class="we-required" aria-hidden="true">*</span></label>
					<Select
						input-id="we-row-uom"
						:model-value="draft.uom"
						:options="uomList"
						fluid
						:invalid="Boolean(errors.uom)"
						@update:model-value="onUomChange"
					/>
					<span v-if="errors.uom" class="we-field-note we-field-note--bad">{{ errors.uom }}</span>
					<span
						v-else-if="draft.uom === 'Set' && selectedLotMeta?.set_part_count > 1"
						class="we-field-note"
					>1 Set = {{ selectedLotMeta.set_part_count }} Pcs<template v-if="selectedLotMeta.set_parts?.length"> ({{ selectedLotMeta.set_parts.join(", ") }})</template></span>
					<span v-else-if="draft.uom === 'Dozen'" class="we-field-note">1 Dozen = 12 Pcs</span>
				</div>
			</div>

			<Message v-if="dupIndex >= 0" severity="warn" :closable="false">
				Duplicate of row {{ dupIndex + 1 }} — consider merging.
			</Message>

			<div class="we-form-grid we-form-grid--2">
				<div class="we-field">
					<label for="we-row-qty">Quantity<span class="we-required" aria-hidden="true">*</span></label>
					<InputText
						id="we-row-qty"
						ref="qtyInputRef"
						:model-value="draft.qty"
						inputmode="decimal"
						fluid
						class="we-num-input"
						:invalid="Boolean(errors.qty)"
						placeholder="0"
						:disabled="!canEnterQty"
						@update:model-value="onQtyInput"
						@blur="commitValues"
						@keydown.enter.prevent="commitValues"
					/>
					<span v-if="errors.qty" class="we-field-note we-field-note--bad">{{ errors.qty }}</span>
				</div>
			</div>

			<div class="we-form-grid we-form-grid--2">
				<div class="we-field">
					<label>Rate (₹)</label>
					<div class="we-ro-value we-ro-value--rate we-num">
						<template v-if="!draft.item || !draft.operation">—</template>
						<strong v-else-if="approvedRate !== null">₹{{ approvedRate.toFixed(2) }}</strong>
						<template v-else>
							<Tag :value="rateStatusBadge.label" :severity="rateStatusBadge.severity" />
							<Button
								v-if="canRequestRate"
								type="button"
								:label="activeRateRecord?.status === 'Rejected' ? 'Request Again' : 'Request Rate'"
								icon="pi pi-send"
								size="small"
								outlined
								class="we-row-req-rate-btn"
								@click="emitRequestRate"
							/>
						</template>
					</div>
				</div>

				<div class="we-field">
					<label>Total Value (₹)</label>
					<div class="we-ro-value we-ro-value--rate we-num">
						<template v-if="committedRowQty <= 0 || approvedRate === null">—</template>
						<template v-else>
							<strong>{{ previewRowValueText }}</strong>
							<span class="we-muted">{{ uomFactor > 1 ? `${formatQty(committedRowQty)} ${draft.uom} (${formatQty(effectivePiecesQty)} Pcs)` : `${formatQty(committedRowQty)} ${draft.uom || "Pcs"}` }}</span>
						</template>
					</div>
				</div>
			</div>
		</div>

		<template #footer>
			<div class="we-dialog-footer">
				<Button label="Cancel" severity="secondary" text @click="close" />
				<Button
					v-if="editIndex === null"
					label="Save & Add Next"
					severity="secondary"
					outlined
					@click="submit(true)"
				/>
				<Button
					:label="editIndex === null ? 'Add Row' : 'Update Row'"
					icon="pi pi-check"
					@click="submit(false)"
				/>
			</div>
		</template>
	</Dialog>
</template>

<script setup>
import Button from "primevue/button"
import Dialog from "primevue/dialog"
import InputText from "primevue/inputtext"
import Message from "primevue/message"
import Select from "primevue/select"
import Tag from "primevue/tag"
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from "vue"

import LinkField from "../../components/common/LinkField.vue"
import {
	MANUAL_OPERATIONS,
	UOM_OPTIONS,
	approvedRateValue,
	formatCurrency,
	formatDdmmyyyy,
	formatQty,
	getUomFactor,
	lookupRate,
	round2,
	sameWorkLine,
	toNumber,
} from "./workEntryUtils.js"

const props = defineProps({
	visible: { type: Boolean, default: false },
	editIndex: { type: Number, default: null },
	initialRow: { type: Object, default: null },
	existingRows: { type: Array, default: () => [] },
	grnOptions: { type: Object, default: () => ({ lots: [], items: [], combinations: [] }) },
	rateMap: { type: Object, default: () => ({}) },
	allowedOperations: { type: Array, default: () => [...MANUAL_OPERATIONS] },
	uoms: { type: Array, default: () => [...UOM_OPTIONS] },
	employeeLabel: { type: String, default: "" },
	entryDate: { type: String, default: "" },
})

const emit = defineEmits(["update:visible", "save", "request-rate"])

const lotFieldRef = ref(null)
const itemFieldRef = ref(null)
const qtyInputRef = ref(null)
const itemAutoSetFromLot = ref(false)
const lotResetVersion = ref(0)
const itemResetVersion = ref(0)
const opResetVersion = ref(0)

const draft = reactive({
	lot: "",
	item: "",
	operation: "",
	uom: "Pcs",
	qty: "",
})

const committedQty = ref(0)

const errors = reactive({})

const uomList = computed(() => (props.uoms?.length ? props.uoms : UOM_OPTIONS))

const manualAllowedOps = computed(() => {
	const allowed = props.allowedOperations?.length ? props.allowedOperations : MANUAL_OPERATIONS
	const finishingSet = new Set(MANUAL_OPERATIONS)
	const filtered = allowed.filter((op) => finishingSet.has(op))
	return filtered.length ? filtered : [...MANUAL_OPERATIONS]
})

const normalizedLots = computed(() => {
	const map = new Map()
	const rawLots = Array.isArray(props.grnOptions?.lots) ? props.grnOptions.lots : []
	for (const l of rawLots) {
		if (!l?.name) continue
		map.set(l.name, {
			name: l.name,
			item: l.item || "",
			item_name: l.item_name || l.item || "",
			production_detail: l.production_detail || "",
			work_orders: Array.isArray(l.work_orders) ? l.work_orders : [],
			is_set_item: Boolean(l.is_set_item),
			set_part_count: Number(l.set_part_count) || 1,
			set_parts: Array.isArray(l.set_parts) ? l.set_parts : [],
		})
	}
	const rawCombos = Array.isArray(props.grnOptions?.combinations) ? props.grnOptions.combinations : []
	for (const c of rawCombos) {
		if (!c?.lot) continue
		const existing = map.get(c.lot)
		if (existing) {
			if (!existing.item && c.item) existing.item = c.item
			if (!existing.item_name && (c.item_name || c.item)) existing.item_name = c.item_name || c.item
			if (!existing.production_detail && c.production_detail) existing.production_detail = c.production_detail
			if (!existing.is_set_item && c.is_set_item) existing.is_set_item = Boolean(c.is_set_item)
			if (existing.set_part_count <= 1 && Number(c.set_part_count) > 1) {
				existing.set_part_count = Number(c.set_part_count)
			}
			if (!existing.set_parts.length && Array.isArray(c.set_parts) && c.set_parts.length) {
				existing.set_parts = c.set_parts
			}
			continue
		}
		map.set(c.lot, {
			name: c.lot,
			item: c.item || "",
			item_name: c.item_name || c.item || "",
			production_detail: c.production_detail || "",
			work_orders: Array.isArray(c.work_orders) ? c.work_orders : [],
			is_set_item: Boolean(c.is_set_item),
			set_part_count: Number(c.set_part_count) || 1,
			set_parts: Array.isArray(c.set_parts) ? c.set_parts : [],
		})
	}
	return [...map.values()]
})

const itemChoices = computed(() => {
	const map = new Map()
	const rawItems = Array.isArray(props.grnOptions?.items) ? props.grnOptions.items : []
	for (const it of rawItems) {
		if (!it?.name) continue
		map.set(it.name, {
			name: it.name,
			item_name: it.item_name || it.name,
			lots: new Set(Array.isArray(it.lots) ? it.lots.filter(Boolean) : []),
		})
	}
	for (const l of normalizedLots.value) {
		if (!l.item) continue
		const existing = map.get(l.item)
		if (existing) {
			existing.lots.add(l.name)
			if ((!existing.item_name || existing.item_name === existing.name) && l.item_name) {
				existing.item_name = l.item_name
			}
		} else {
			map.set(l.item, {
				name: l.item,
				item_name: l.item_name || l.item,
				lots: new Set([l.name]),
			})
		}
	}
	if (draft.item && !map.has(draft.item)) {
		map.set(draft.item, { name: draft.item, item_name: draft.item, lots: new Set() })
	}
	return [...map.values()].map((entry) => {
		const lotsArr = [...entry.lots]
		const count = lotsArr.length
		const parts = []
		if (entry.item_name && entry.item_name !== entry.name) parts.push(entry.item_name)
		if (count) parts.push(`${count} ${count === 1 ? "lot" : "lots"}`)
		return {
			name: entry.name,
			item_name: entry.item_name,
			lots: lotsArr,
			label: entry.item_name && entry.item_name !== entry.name ? `${entry.name} · ${entry.item_name}` : entry.name,
			subLabel: parts.join(" · "),
		}
	})
})

const selectedItemMeta = computed(() => itemChoices.value.find((it) => it.name === draft.item) || null)

const lotChoices = computed(() => {
	const allowedLotSet = selectedItemMeta.value?.lots?.length ? new Set(selectedItemMeta.value.lots) : null
	const list = []
	const seen = new Set()
	for (const l of normalizedLots.value) {
		if (draft.item) {
			const matchesItem = l.item === draft.item || (allowedLotSet && allowedLotSet.has(l.name))
			if (!matchesItem) continue
		}
		seen.add(l.name)
		const subParts = []
		if (l.production_detail) subParts.push(l.production_detail)
		if (!draft.item && l.item) subParts.push(l.item)
		list.push({
			...l,
			is_set_item: Boolean(l.is_set_item),
			set_part_count: Number(l.set_part_count) || 1,
			set_parts: Array.isArray(l.set_parts) ? l.set_parts : [],
			label: l.name,
			subLabel: subParts.join(" · "),
		})
	}
	if (draft.lot && !seen.has(draft.lot)) {
		const seedMatch = props.initialRow?.lot === draft.lot ? props.initialRow : null
		list.push({
			name: draft.lot,
			item: draft.item || "",
			item_name: "",
			production_detail: "",
			is_set_item: Boolean(seedMatch?.is_set_item || Number(seedMatch?.set_part_count) > 1),
			set_part_count: Number(seedMatch?.set_part_count ?? seedMatch?.uom_factor) || 1,
			set_parts: Array.isArray(seedMatch?.set_parts) ? seedMatch.set_parts : [],
			label: draft.lot,
			subLabel: "",
		})
	}
	return list
})

const selectedLotMeta = computed(() => lotChoices.value.find((l) => l.name === draft.lot) || null)
const uomFactor = computed(() => getUomFactor(draft.uom, selectedLotMeta.value))

const operationChoices = computed(() => {
	const seen = new Set()
	const ops = []
	for (const op of manualAllowedOps.value) {
		if (!op || seen.has(op)) continue
		seen.add(op)
		ops.push({ value: op, label: op })
	}
	if (draft.operation && !seen.has(draft.operation)) {
		ops.push({ value: draft.operation, label: draft.operation })
	}
	return ops
})

const canEnterQty = computed(() => Boolean(draft.lot && draft.item && draft.operation))

const dupIndex = computed(() => {
	if (!draft.lot || !draft.item || !draft.operation) return -1
	return (props.existingRows || []).findIndex(
		(row, idx) => idx !== props.editIndex && sameWorkLine(row, draft),
	)
})

const activeRateRecord = computed(() => lookupRate(props.rateMap, draft.item, draft.operation, draft.uom || "Pcs"))
const approvedRate = computed(() => approvedRateValue(activeRateRecord.value))
const canRequestRate = computed(
	() => Boolean(draft.item && draft.operation && approvedRate.value === null && activeRateRecord.value?.status !== "Pending"),
)

function emitRequestRate() {
	if (!draft.item || !draft.operation) return
	emit("request-rate", {
		item: draft.item,
		operation: draft.operation,
		uom: draft.uom || "Pcs",
	})
}

const rateStatusBadge = computed(() => {
	const st = activeRateRecord.value?.status
	if (st === "Pending") return { label: "Pending approval", severity: "warn" }
	if (st === "Rejected") return { label: "Rejected", severity: "danger" }
	if (st === "Expired") return { label: "Expired", severity: "secondary" }
	return { label: "Not approved yet", severity: "secondary" }
})

const committedRowQty = computed(() => round2(committedQty.value))
const effectivePiecesQty = computed(() => round2(committedRowQty.value * uomFactor.value))
const previewRowValueText = computed(() =>
	approvedRate.value === null || committedRowQty.value <= 0
		? "—"
		: formatCurrency(round2(effectivePiecesQty.value * approvedRate.value)),
)

const dialogTitle = computed(() => (props.editIndex === null ? "Add Row" : `Edit Row ${props.editIndex + 1}`))
const subtitle = computed(() => [props.employeeLabel, formatDdmmyyyy(props.entryDate)].filter(Boolean).join(" · "))

async function searchLots(query = "") {
	const q = String(query || "").trim().toLowerCase()
	return lotChoices.value
		.filter((l) => !q || l.name.toLowerCase().includes(q) || l.subLabel.toLowerCase().includes(q) || l.item.toLowerCase().includes(q))
		.map((l) => ({
			name: l.name,
			label: l.name,
			description: l.subLabel,
		}))
}

async function searchItems(query = "") {
	const q = String(query || "").trim().toLowerCase()
	return itemChoices.value
		.filter((it) => !q || it.name.toLowerCase().includes(q) || it.item_name.toLowerCase().includes(q) || it.subLabel.toLowerCase().includes(q))
		.map((it) => ({
			name: it.name,
			label: it.name,
			description: it.subLabel,
		}))
}

async function searchOperations(query = "") {
	const q = String(query || "").trim().toLowerCase()
	return operationChoices.value
		.filter((op) => !q || op.label.toLowerCase().includes(q))
		.map((op) => ({
			name: op.value,
			label: op.label,
			description: "",
		}))
}

function clearErrors() {
	for (const key of Object.keys(errors)) delete errors[key]
}

function syncUomFromRate() {
	if (!draft.uom) {
		draft.uom = "Pcs"
	}
}

function commitValues() {
	committedQty.value = round2(Math.max(0, toNumber(draft.qty)))
}

function hydrateDraft(seed) {
	clearErrors()
	itemAutoSetFromLot.value = false
	draft.lot = seed?.lot || ""
	draft.item = seed?.item || ""
	draft.operation = seed?.operation || ""
	draft.uom = seed?.uom || "Pcs"
	draft.qty = seed?.qty ? String(seed.qty) : ""
	committedQty.value = round2(Math.max(0, toNumber(draft.qty)))
	lotResetVersion.value += 1
	itemResetVersion.value += 1
	opResetVersion.value += 1
}

function focusQtyInput() {
	nextTick(() => {
		const el = qtyInputRef.value?.$el || qtyInputRef.value
		el?.focus?.()
	})
}

function onLotChange(val) {
	const nextLot = String(val || "").trim()
	draft.lot = nextLot
	delete errors.lot
	if (nextLot) {
		const lotMeta = normalizedLots.value.find((l) => l.name === nextLot)
		if (lotMeta?.item) {
			if (!draft.item) itemAutoSetFromLot.value = true
			draft.item = lotMeta.item
			delete errors.item
		}
		syncUomFromRate()
		if (canEnterQty.value) focusQtyInput()
	} else if (itemAutoSetFromLot.value) {
		draft.item = ""
		itemAutoSetFromLot.value = false
	}
}

function onLotModelUpdate(val) {
	const next = String(val || "").trim()
	if (next !== draft.lot) onLotChange(next)
}

function onLotSelect(payload) {
	onLotChange(payload?.name || "")
}

function onLotClear() {
	onLotChange("")
}

function onItemChange(val) {
	const nextItem = String(val || "").trim()
	draft.item = nextItem
	itemAutoSetFromLot.value = false
	delete errors.item
	lotResetVersion.value += 1
	if (!draft.item) {
		return
	}
	const matching = lotChoices.value
	if (matching.length === 1) {
		draft.lot = matching[0].name
		delete errors.lot
	}
	syncUomFromRate()
	if (canEnterQty.value) focusQtyInput()
}

function onItemModelUpdate(val) {
	const next = String(val || "").trim()
	if (next !== draft.item) onItemChange(next)
}

function onItemSelect(payload) {
	onItemChange(payload?.name || "")
}

function onItemClear() {
	onItemChange("")
}

function onOperationChange(val) {
	draft.operation = String(val || "").trim()
	delete errors.operation
	syncUomFromRate()
	if (canEnterQty.value) focusQtyInput()
}

function onOperationModelUpdate(val) {
	const next = String(val || "").trim()
	if (next !== draft.operation) onOperationChange(next)
}

function onOperationSelect(payload) {
	onOperationChange(payload?.name || "")
}

function onOperationClear() {
	onOperationChange("")
}

function onUomChange(val) {
	draft.uom = val || "Pcs"
	delete errors.uom
}

function sanitizeDecimal(raw) {
	return String(raw || "")
		.replace(/[^0-9.]/g, "")
		.replace(/(\..*)\./g, "$1")
}

function onQtyInput(raw) {
	draft.qty = sanitizeDecimal(raw)
	delete errors.qty
}

function validate() {
	clearErrors()
	if (!draft.lot) errors.lot = "Pick a lot"
	if (!draft.item) errors.item = "Pick an item"
	if (!draft.operation) errors.operation = "Pick an operation"
	if (!draft.uom) errors.uom = "Pick a UOM"
	const q = toNumber(draft.qty)
	if (canEnterQty.value && q <= 0) {
		errors.qty = "Enter a quantity above 0"
	}
	return Object.keys(errors).length === 0
}

function submit(addNext = false) {
	commitValues()
	if (!validate()) return
	const rate = approvedRate.value
	const rowPayload = {
		lot: draft.lot,
		item: draft.item,
		operation: draft.operation,
		uom: draft.uom || "Pcs",
		qty: committedRowQty.value,
		set_part_count: selectedLotMeta.value?.set_part_count || 1,
		uom_factor: uomFactor.value,
		rate: rate ?? 0,
		rate_source: activeRateRecord.value?.name || "",
		amount: rate !== null ? round2(effectivePiecesQty.value * rate) : 0,
	}
	emit("save", { row: rowPayload, index: props.editIndex, addNext })
	if (addNext) {
		hydrateDraft({ lot: draft.lot, item: draft.item, operation: draft.operation, uom: draft.uom, qty: "" })
		focusQtyInput()
	} else {
		close()
	}
}

function close() {
	emit("update:visible", false)
}

function onUpdateVisible(next) {
	emit("update:visible", next)
}

function onKeydown(event) {
	if (!props.visible || !event.target?.closest?.(".we-row-dialog")) return
	if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
		event.preventDefault()
		submit(props.editIndex === null)
	}
}

watch(
	() => props.visible,
	(open) => {
		if (open) {
			hydrateDraft(props.initialRow)
			document.addEventListener("keydown", onKeydown)
			nextTick(() => {
				if (canEnterQty.value) {
					focusQtyInput()
				} else {
					lotFieldRef.value?.$el?.querySelector?.("input")?.focus?.()
				}
			})
		} else {
			document.removeEventListener("keydown", onKeydown)
		}
	},
	{ immediate: true },
)

onBeforeUnmount(() => {
	document.removeEventListener("keydown", onKeydown)
})
</script>

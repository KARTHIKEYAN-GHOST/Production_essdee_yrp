<template>
	<div class="common-field link-multi-picker" :class="{ 'link-multi-picker--open': isOpen, 'link-multi-picker--disabled': disabled }">
		<label v-if="label" :id="labelId" class="common-field__label erp-field-label" @click="togglePanel">{{ label }}</label>
		<div
			ref="triggerRef"
			role="combobox"
			:tabindex="disabled ? -1 : 0"
			class="link-multi-picker__trigger"
			:aria-labelledby="label ? labelId : undefined"
			:aria-label="!label ? (ariaLabel || doctype) : undefined"
			:aria-expanded="isOpen"
			aria-haspopup="listbox"
			:aria-disabled="disabled ? 'true' : undefined"
			@click="togglePanel"
			@keydown.enter.prevent="togglePanel"
			@keydown.space.prevent="togglePanel"
		>
			<div class="link-multi-picker__value">
				<span v-if="!selectedValues.length" class="link-multi-picker__placeholder">{{ resolvedPlaceholder }}</span>
				<div v-else class="link-multi-picker__trigger-chips">
					<span v-for="val in selectedValues" :key="val" class="link-multi-picker__trigger-chip">
						<span class="link-multi-picker__trigger-chip-text" :title="displayLabel(val)">{{ displayLabel(val) }}</span>
						<button
							v-if="!disabled"
							type="button"
							class="link-multi-picker__trigger-chip-remove"
							:aria-label="`Remove ${displayLabel(val)}`"
							@click.stop="removeValue(val)"
						>
							<i class="pi pi-times" aria-hidden="true" />
						</button>
					</span>
				</div>
			</div>
			<div class="link-multi-picker__controls">
				<button
					v-if="selectedValues.length && !disabled"
					type="button"
					class="link-multi-picker__clear"
					:aria-label="`Clear selected ${label || doctype}`"
					title="Clear all"
					@click.stop="clearAll"
				>
					<i class="pi pi-times" aria-hidden="true" />
				</button>
				<i class="pi pi-chevron-down link-multi-picker__chevron" :class="{ 'is-open': isOpen }" aria-hidden="true" />
			</div>
		</div>
		<small v-if="helpText" class="common-field__help">{{ helpText }}</small>

		<Popover
			ref="popoverRef"
			class="link-multi-picker__popover"
			:pt="{ content: { style: 'padding: 0;' } }"
			@show="onShow"
			@hide="onHide"
		>
			<div class="link-multi-picker__panel" @keydown.esc.stop="closePanel">
				<div class="link-multi-picker__search">
					<i class="pi pi-search link-multi-picker__search-icon" aria-hidden="true" />
					<input
						ref="searchInputRef"
						v-model="query"
						type="search"
						class="link-multi-picker__search-input"
						:placeholder="`Search ${label || doctype}…`"
						:aria-label="`Search ${label || doctype}`"
						autocomplete="off"
						@input="queueSearch(query)"
					/>
					<i v-if="searching" class="pi pi-spin pi-spinner link-multi-picker__spinner" aria-hidden="true" />
					<button
						v-else-if="query"
						type="button"
						class="link-multi-picker__search-clear"
						aria-label="Clear search"
						@click="clearQuery"
					>
						<i class="pi pi-times" aria-hidden="true" />
					</button>
				</div>

				<div v-if="selectedValues.length" class="link-multi-picker__selected">
					<div class="link-multi-picker__selected-head">
						<span>Selected ({{ selectedValues.length }})</span>
						<button type="button" class="link-multi-picker__clear-all" @click="clearAll">Clear all</button>
					</div>
					<div class="link-multi-picker__chips">
						<span v-for="val in selectedValues" :key="val" class="link-multi-picker__chip">
							<span class="link-multi-picker__chip-text" :title="displayLabel(val)">{{ displayLabel(val) }}</span>
							<button
								type="button"
								class="link-multi-picker__chip-remove"
								:aria-label="`Remove ${displayLabel(val)}`"
								@click="removeValue(val)"
							>
								<i class="pi pi-times" aria-hidden="true" />
							</button>
						</span>
					</div>
				</div>

				<div class="link-multi-picker__list" role="listbox" aria-multiselectable="true" :aria-label="`${label || doctype} options`">
					<div v-if="searching && !suggestions.length" class="link-multi-picker__state">
						<i class="pi pi-spin pi-spinner" aria-hidden="true" /> Searching…
					</div>
					<div v-else-if="!suggestions.length" class="link-multi-picker__state">
						No {{ (label || doctype).toLowerCase() }} found
					</div>
					<button
						v-for="option in suggestions"
						:key="option.value"
						type="button"
						role="option"
						class="link-multi-picker__option"
						:class="{ 'is-selected': selectedSet.has(option.value) }"
						:aria-selected="selectedSet.has(option.value)"
						@click="toggleOption(option)"
					>
						<span class="link-multi-picker__checkbox" :class="{ 'is-checked': selectedSet.has(option.value) }" aria-hidden="true">
							<i v-if="selectedSet.has(option.value)" class="pi pi-check" />
						</span>
						<span class="link-multi-picker__option-text">
							<strong>{{ option.label }}</strong>
							<small v-if="optionSubtitle(option)">{{ optionSubtitle(option) }}</small>
						</span>
					</button>
				</div>

				<div class="link-multi-picker__footer">
					<span class="link-multi-picker__footer-status">
						{{ selectedValues.length ? `${selectedValues.length} selected` : resolvedPlaceholder }}
					</span>
					<button type="button" class="link-multi-picker__done" @click="closePanel">Done</button>
				</div>
			</div>
		</Popover>
	</div>
</template>

<script setup>
import Popover from "primevue/popover"
import { computed, nextTick, onBeforeUnmount, ref, useId } from "vue"

import { searchLink } from "../../api/frappe.js"
import { formatDatesInText } from "../../utils/dateFormat.js"

const props = defineProps({
	modelValue: { type: Array, default: () => [] },
	doctype: { type: String, required: true },
	label: { type: String, default: "" },
	ariaLabel: { type: String, default: "" },
	helpText: { type: String, default: "" },
	placeholder: { type: String, default: "" },
	filters: { type: Object, default: () => ({}) },
	disabled: { type: Boolean, default: false },
	allowVariants: { type: Boolean, default: false },
	searchHandler: { type: Function, default: null },
	pageLength: { type: Number, default: 30 },
	delay: { type: Number, default: 220 },
})
const emit = defineEmits(["update:modelValue"])

const componentId = useId()
const labelId = computed(() => `link-multi-picker-label-${componentId}`)
const triggerRef = ref(null)
const popoverRef = ref(null)
const searchInputRef = ref(null)
const isOpen = ref(false)
const query = ref("")
const suggestions = ref([])
const known = ref(new Map())
const searching = ref(false)

let sequence = 0
let timer = null

const selectedValues = computed(() => (Array.isArray(props.modelValue) ? props.modelValue.filter(Boolean) : []))
const selectedSet = computed(() => new Set(selectedValues.value))
const resolvedPlaceholder = computed(() => props.placeholder || `All ${props.label || props.doctype}s`)

function displayLabel(value) {
	return known.value.get(value)?.label || String(value)
}

function optionSubtitle(option) {
	const parts = []
	if (option.value && option.value !== option.label) parts.push(option.value)
	if (option.description) parts.push(formatDatesInText(option.description))
	return parts.join(" · ")
}

function togglePanel(event) {
	if (props.disabled) return
	popoverRef.value?.toggle(event, triggerRef.value)
}

function closePanel() {
	popoverRef.value?.hide()
}

async function onShow() {
	isOpen.value = true
	query.value = ""
	search("")
	await nextTick()
	searchInputRef.value?.focus?.()
}

function onHide() {
	isOpen.value = false
	clearTimeout(timer)
}

function toggleOption(option) {
	const nextKnown = new Map(known.value)
	nextKnown.set(option.value, option)
	known.value = nextKnown
	if (selectedSet.value.has(option.value)) {
		emit("update:modelValue", selectedValues.value.filter((v) => v !== option.value))
	} else {
		emit("update:modelValue", [...selectedValues.value, option.value])
	}
}

function removeValue(value) {
	emit("update:modelValue", selectedValues.value.filter((v) => v !== value))
}

function clearAll() {
	emit("update:modelValue", [])
}

function clearQuery() {
	query.value = ""
	search("")
	searchInputRef.value?.focus?.()
}

function queueSearch(text = "") {
	clearTimeout(timer)
	timer = setTimeout(() => search(text), props.delay)
}

async function search(text = "") {
	clearTimeout(timer)
	const request = ++sequence
	searching.value = true
	try {
		const allowVariants = props.allowVariants || /variant/i.test(props.label)
		const rows = props.searchHandler
			? await props.searchHandler(text)
			: await searchLink(props.doctype, text, props.filters, props.pageLength, true, { allowVariants })
		if (request !== sequence) return
		const mapped = (rows || []).map((row) => ({
			value: row.name,
			label: row.label || row.name,
			...(row.description ? { description: row.description } : {}),
		}))
		suggestions.value = mapped
		const nextKnown = new Map(known.value)
		for (const option of mapped) nextKnown.set(option.value, option)
		known.value = nextKnown
	} catch {
		if (request === sequence) suggestions.value = []
	} finally {
		if (request === sequence) searching.value = false
	}
}

onBeforeUnmount(() => clearTimeout(timer))

defineExpose({ search, togglePanel, closePanel })
</script>

<style scoped>
.link-multi-picker {
	display: grid;
	gap: 6px;
	width: 100%;
	min-width: 0;
}

.link-multi-picker__trigger {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 6px;
	width: 100%;
	min-width: 0;
	min-height: var(--erp-control-height);
	padding: 4px 8px 4px 10px;
	border: 1px solid var(--erp-border-strong);
	border-radius: var(--erp-control-radius);
	background: var(--erp-surface);
	color: var(--erp-text);
	font-size: var(--erp-font-size-table);
	cursor: pointer;
	transition: border-color 140ms ease, box-shadow 140ms ease;
}

.link-multi-picker__trigger:hover:not([aria-disabled="true"]) {
	border-color: var(--erp-accent);
}

.link-multi-picker__trigger:focus-visible,
.link-multi-picker--open .link-multi-picker__trigger {
	outline: none;
	border-color: var(--erp-accent);
	box-shadow: 0 0 0 2px color-mix(in srgb, var(--erp-accent) 22%, transparent);
}

.link-multi-picker--disabled .link-multi-picker__trigger {
	opacity: 0.6;
	cursor: not-allowed;
}

.link-multi-picker__value {
	display: flex;
	align-items: center;
	min-width: 0;
	flex: 1;
}

.link-multi-picker__placeholder {
	color: var(--erp-text-muted);
	white-space: nowrap;
	overflow: hidden;
	text-overflow: ellipsis;
}

.link-multi-picker__trigger-chips {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 5px;
	min-width: 0;
	width: 100%;
}

.link-multi-picker__trigger-chip {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	max-width: 100%;
	padding: 2px 4px 2px 8px;
	border: 1px solid color-mix(in srgb, var(--erp-accent) 45%, var(--erp-border));
	border-radius: var(--erp-pill-radius);
	background: color-mix(in srgb, var(--erp-accent-soft) 72%, var(--erp-surface));
	color: var(--erp-text);
	font-size: var(--erp-font-size-caption);
	font-weight: 600;
	line-height: 1.25;
}

.link-multi-picker__trigger-chip-text {
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.link-multi-picker__trigger-chip-remove {
	display: inline-grid;
	flex: 0 0 auto;
	width: 16px;
	height: 16px;
	padding: 0;
	border: 0;
	border-radius: 50%;
	place-items: center;
	background: transparent;
	color: var(--erp-text-muted);
	font-size: 9px;
	cursor: pointer;
}

.link-multi-picker__trigger-chip-remove:hover {
	background: var(--erp-surface-muted);
	color: var(--erp-danger);
}

.link-multi-picker__controls {
	display: inline-flex;
	flex: 0 0 auto;
	align-items: center;
	gap: 4px;
}

.link-multi-picker__clear {
	display: inline-grid;
	width: 20px;
	height: 20px;
	padding: 0;
	border: 0;
	border-radius: 50%;
	place-items: center;
	background: transparent;
	color: var(--erp-text-muted);
	font-size: 11px;
	cursor: pointer;
}

.link-multi-picker__clear:hover {
	background: var(--erp-surface-muted);
	color: var(--erp-text);
}

.link-multi-picker__chevron {
	color: var(--erp-text-muted);
	font-size: 11px;
	transition: transform 150ms ease;
}

.link-multi-picker__chevron.is-open {
	transform: rotate(180deg);
}

.link-multi-picker__panel {
	display: grid;
	width: min(360px, calc(100vw - 24px));
	background: var(--erp-surface);
	border-radius: var(--erp-panel-radius);
	overflow: hidden;
}

.link-multi-picker__search {
	position: relative;
	display: flex;
	align-items: center;
	gap: 8px;
	padding: 10px 12px;
	border-bottom: 1px solid var(--erp-border);
	background: var(--erp-surface-soft);
}

.link-multi-picker__search-icon,
.link-multi-picker__spinner {
	color: var(--erp-text-muted);
	font-size: 13px;
	flex: 0 0 auto;
}

.link-multi-picker__search-input {
	flex: 1;
	min-width: 0;
	padding: 4px 0;
	border: 0;
	background: transparent;
	color: var(--erp-text);
	font: inherit;
	font-size: var(--erp-font-size-table);
	outline: none;
}

.link-multi-picker__search-input::placeholder {
	color: var(--erp-text-muted);
}

.link-multi-picker__search-clear {
	display: inline-grid;
	width: 22px;
	height: 22px;
	padding: 0;
	border: 0;
	border-radius: 50%;
	place-items: center;
	background: transparent;
	color: var(--erp-text-muted);
	font-size: 11px;
	cursor: pointer;
}

.link-multi-picker__search-clear:hover {
	background: var(--erp-surface-muted);
	color: var(--erp-text);
}

.link-multi-picker__selected {
	display: grid;
	gap: 6px;
	padding: 8px 12px;
	border-bottom: 1px solid var(--erp-border);
	background: color-mix(in srgb, var(--erp-accent-soft) 35%, var(--erp-surface));
}

.link-multi-picker__selected-head {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	font-size: var(--erp-font-size-min);
	font-weight: 700;
	color: var(--erp-text-muted);
	text-transform: uppercase;
	letter-spacing: 0.04em;
}

.link-multi-picker__clear-all {
	padding: 0;
	border: 0;
	background: transparent;
	color: var(--erp-accent-ink);
	font: inherit;
	font-size: var(--erp-font-size-min);
	font-weight: 650;
	text-transform: none;
	letter-spacing: 0;
	cursor: pointer;
}

.link-multi-picker__clear-all:hover {
	text-decoration: underline;
}

.link-multi-picker__chips {
	display: flex;
	flex-wrap: wrap;
	gap: 5px;
	max-height: 84px;
	overflow-y: auto;
}

.link-multi-picker__chip {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	max-width: 100%;
	padding: 2px 4px 2px 9px;
	border: 1px solid color-mix(in srgb, var(--erp-accent) 45%, var(--erp-border));
	border-radius: var(--erp-pill-radius);
	background: var(--erp-surface);
	color: var(--erp-text);
	font-size: var(--erp-font-size-caption);
	font-weight: 600;
}

.link-multi-picker__chip-text {
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.link-multi-picker__chip-remove {
	display: inline-grid;
	width: 18px;
	height: 18px;
	padding: 0;
	border: 0;
	border-radius: 50%;
	place-items: center;
	background: transparent;
	color: var(--erp-text-muted);
	font-size: 10px;
	cursor: pointer;
}

.link-multi-picker__chip-remove:hover {
	background: var(--erp-surface-muted);
	color: var(--erp-danger);
}

.link-multi-picker__list {
	display: grid;
	max-height: 260px;
	overflow-y: auto;
	padding: 4px;
}

.link-multi-picker__state {
	display: flex;
	align-items: center;
	justify-content: center;
	gap: 8px;
	padding: 24px 12px;
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
}

.link-multi-picker__option {
	display: flex;
	align-items: flex-start;
	gap: 10px;
	width: 100%;
	padding: 8px 10px;
	border: 0;
	border-radius: var(--erp-control-radius);
	background: transparent;
	color: var(--erp-text);
	font: inherit;
	text-align: left;
	cursor: pointer;
	transition: background-color 120ms ease;
}

.link-multi-picker__option:hover {
	background: var(--erp-surface-soft);
}

.link-multi-picker__option.is-selected {
	background: color-mix(in srgb, var(--erp-accent-soft) 55%, var(--erp-surface));
}

.link-multi-picker__checkbox {
	display: inline-grid;
	flex: 0 0 auto;
	width: 16px;
	height: 16px;
	margin-top: 2px;
	place-items: center;
	border: 1.5px solid var(--erp-border-strong);
	border-radius: 4px;
	background: var(--erp-surface);
	color: var(--erp-on-accent, #fff);
	font-size: 10px;
	transition: background-color 120ms ease, border-color 120ms ease;
}

.link-multi-picker__checkbox.is-checked {
	border-color: var(--erp-accent);
	background: var(--erp-accent);
}

.link-multi-picker__option-text {
	display: grid;
	gap: 2px;
	min-width: 0;
	flex: 1;
}

.link-multi-picker__option-text strong {
	color: var(--erp-text);
	font-size: var(--erp-font-size-table);
	font-weight: 600;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.link-multi-picker__option-text small {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-min);
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.link-multi-picker__footer {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	padding: 8px 12px;
	border-top: 1px solid var(--erp-border);
	background: var(--erp-surface-soft);
}

.link-multi-picker__footer-status {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
}

.link-multi-picker__done {
	padding: 5px 14px;
	border: 0;
	border-radius: var(--erp-control-radius);
	background: var(--erp-accent);
	color: var(--erp-on-accent, #fff);
	font: inherit;
	font-size: var(--erp-font-size-caption);
	font-weight: 650;
	cursor: pointer;
}

.link-multi-picker__done:hover {
	filter: brightness(1.06);
}

.common-field__help {
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-caption);
}
</style>

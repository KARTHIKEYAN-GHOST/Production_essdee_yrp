<template>
	<div class="we-emp-combo" :class="{ 'we-emp-combo--compact': compact }">
		<LinkField
			:input-id="inputId || undefined"
			:reset-version="resetVersion"
			:model-value="modelValue"
			:value-label="selectedValueLabel"
			doctype="Employee"
			:search-handler="searchHandler"
			:placeholder="placeholder"
			:aria-label="ariaLabel"
			:disabled="disabled"
			:invalid="invalid || bad"
			:show-open-button="false"
			:allow-create="false"
			:show-validation-message="!compact"
			show-clear
			@update:model-value="onModelValueUpdate"
			@select="onLinkSelect"
			@clear="onLinkClear"
		/>
	</div>
</template>

<script setup>
import { computed, ref, watch } from "vue"

import LinkField from "../../components/common/LinkField.vue"
import { searchHrEmployees } from "./workEntryApi.js"

const props = defineProps({
	modelValue: { type: String, default: "" },
	employeeName: { type: String, default: "" },
	employeeDesignation: { type: String, default: "" },
	designations: { type: Array, default: null },
	localAllActive: { type: Boolean, default: false },
	excludeIds: { type: Array, default: () => [] },
	placeholder: { type: String, default: "Search employee…" },
	ariaLabel: { type: String, default: "Employee" },
	disabled: { type: Boolean, default: false },
	invalid: { type: Boolean, default: false },
	bad: { type: Boolean, default: false },
	compact: { type: Boolean, default: false },
	inputId: { type: String, default: "" },
})

const emit = defineEmits(["update:modelValue", "select", "clear"])

const employeeCache = new Map()
const resetVersion = ref(0)
let lastEmittedSelected = ""
let lastEmittedName = ""

function cleanEmployeeName(rawName, id) {
	let s = String(rawName || "").trim()
	const cleanId = String(id || "").trim()
	if (!cleanId || !s) return s
	const suffix = `(${cleanId})`
	while (s.endsWith(suffix)) {
		s = s.slice(0, -suffix.length).trim()
	}
	return s
}

const selectedValueLabel = computed(() => {
	const id = String(props.modelValue || "").trim()
	if (!id) return ""
	const name = cleanEmployeeName(props.employeeName || employeeCache.get(id)?.employee_name || "", id)
	return name && name !== id ? `${name} (${id})` : id
})

function toEmployeePayload(raw, fallbackId = "") {
	const name = String(raw?.name || fallbackId || "").trim()
	const empName = cleanEmployeeName(raw?.employee_name || raw?.label || "", name)
	return {
		name,
		employee_name: empName || name,
		designation: String(raw?.designation || "").trim(),
		department: String(raw?.department || "").trim(),
		branch: String(raw?.branch || "").trim(),
	}
}

watch(
	() => [props.modelValue, props.employeeName, props.employeeDesignation],
	([rawId, rawName, rawDesignation]) => {
		const id = String(rawId || "").trim()
		if (!id) {
			lastEmittedSelected = ""
			lastEmittedName = ""
			return
		}
		const cleanedName = cleanEmployeeName(rawName || "", id)
		const designation = String(rawDesignation || "").trim()
		const existing = employeeCache.get(id)
		if (!existing) {
			employeeCache.set(id, {
				name: id,
				employee_name: cleanedName,
				designation,
				department: "",
				branch: "",
			})
		} else {
			const existingName = cleanEmployeeName(existing.employee_name || "", id)
			const nextName = (existingName && existingName !== id)
				? existingName
				: (cleanedName || existingName)
			const nextDesignation = existing.designation || designation
			if (nextName !== existing.employee_name || nextDesignation !== existing.designation) {
				employeeCache.set(id, {
					...existing,
					employee_name: nextName,
					designation: nextDesignation,
				})
			}
		}
	},
	{ immediate: true },
)

watch(
	() => JSON.stringify([props.localAllActive, props.designations || null]),
	(next, prev) => {
		if (prev !== undefined && next !== prev) {
			resetVersion.value += 1
		}
	},
)

async function searchHandler(query = "") {
	const designations = props.localAllActive ? null : props.designations
	const rows = props.localAllActive
		? await searchHrEmployees(query, 25, designations, { localAllActive: props.localAllActive })
		: await searchHrEmployees(query, 25, designations)
	const excluded = new Set((props.excludeIds || []).filter((id) => id && id !== props.modelValue))
	const list = Array.isArray(rows) ? rows : []
	const mapped = []
	for (const emp of list) {
		if (!emp?.name || excluded.has(emp.name)) continue
		if (!props.localAllActive && emp.employment_type && String(emp.employment_type).trim() !== "Piece Rate") continue
		const empId = String(emp.name).trim()
		const empName = cleanEmployeeName(emp.employee_name || "", empId)
		const normalizedEmp = { ...emp, name: empId, employee_name: empName || empId }
		employeeCache.set(empId, normalizedEmp)
		mapped.push({
			name: empId,
			label: empName && empName !== empId ? `${empName} (${empId})` : empId,
			description: emp.designation || "",
			hideName: true,
			_raw: normalizedEmp,
		})
	}
	return mapped
}

function onModelValueUpdate(value) {
	const id = String(value || "").trim()
	emit("update:modelValue", id)
	if (!id) {
		lastEmittedSelected = ""
		lastEmittedName = ""
		return
	}
	const cached = employeeCache.get(id)
	if (cached && cached.employee_name && lastEmittedSelected !== id) {
		const empPayload = toEmployeePayload(cached, id)
		lastEmittedSelected = id
		lastEmittedName = empPayload.employee_name
		emit("select", empPayload)
	}
}

function onLinkSelect(payload) {
	const id = String(payload?.name || "").trim()
	if (!id) return
	const cached = employeeCache.get(id)
	const hasCachedName = Boolean(cached?.employee_name && cleanEmployeeName(cached.employee_name, id) !== id)
	const raw = payload?.row?._raw || (hasCachedName ? cached : null) || {
		...(cached || {}),
		name: id,
		employee_name: cleanEmployeeName(payload?.label || id, id),
	}
	const empPayload = toEmployeePayload(raw, id)
	employeeCache.set(id, { ...raw, name: id, employee_name: empPayload.employee_name })
	if (lastEmittedSelected !== id || lastEmittedName !== empPayload.employee_name) {
		lastEmittedSelected = id
		lastEmittedName = empPayload.employee_name
		emit("select", empPayload)
	}
}

function onLinkClear() {
	lastEmittedSelected = ""
	lastEmittedName = ""
	emit("clear")
}
</script>

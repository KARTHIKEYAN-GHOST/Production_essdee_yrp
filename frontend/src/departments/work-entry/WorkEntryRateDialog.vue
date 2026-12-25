<template>
	<Dialog
		:visible="visible"
		modal
		class="erp-dialog--md we-rate-dialog"
		:closable="!busy"
		:dismissable-mask="false"
		@update:visible="onUpdateVisible"
	>
		<template #header>
			<div class="we-dialog-header">
				<div class="we-dialog-header__copy">
					<h3 class="we-dialog-header__title">{{ dialogTitle }}</h3>
				</div>
				<Button
					v-if="currentMode === 'detail' && currentRecord"
					label="Duplicate"
					icon="pi pi-copy"
					severity="secondary"
					outlined
					size="small"
					:disabled="busy"
					@click="switchToDuplicate"
				/>
			</div>
		</template>

		<div class="we-dialog-body">
			<Message v-if="serverError" severity="error" :closable="false">{{ serverError }}</Message>

			<Message v-if="currentMode === 'detail' && currentRecord?.status === 'Expired'" severity="info" :closable="false">
				Expired rate cannot be edited. Use Duplicate to create a new rate.
			</Message>

			<div class="we-form-grid we-form-grid--2">
				<!-- ADD MODE -->
				<template v-if="currentMode === 'add'">
					<div class="we-field">
						<label for="we-rate-item">Item<span class="we-required" aria-hidden="true">*</span></label>
						<LinkField
							input-id="we-rate-item"
							:model-value="form.item"
							doctype="Item"
							:search-handler="searchItems"
							:show-open-button="false"
							:allow-create="false"
							:disabled="busy"
							:invalid="Boolean(fieldError.item)"
							placeholder="Search item…"
							show-clear
							@update:model-value="onItemUpdate"
						/>
						<span v-if="fieldError.item" class="we-field-note we-field-note--bad">{{ fieldError.item }}</span>
					</div>

					<div class="we-field">
						<label for="we-rate-op">Operation<span class="we-required" aria-hidden="true">*</span></label>
						<Select
							input-id="we-rate-op"
							v-model="form.operation"
							:options="operationOptions"
							filter
							fluid
							:disabled="busy"
							:invalid="Boolean(fieldError.operation)"
							placeholder="Select operation"
							@update:model-value="delete fieldError.operation"
						/>
						<span v-if="fieldError.operation" class="we-field-note we-field-note--bad">{{ fieldError.operation }}</span>
					</div>

					<div class="we-field">
						<label for="we-rate-uom">UOM<span class="we-required" aria-hidden="true">*</span></label>
						<Select
							input-id="we-rate-uom"
							v-model="form.uom"
							:options="uomList"
							fluid
							:disabled="busy"
						/>
					</div>

					<div class="we-field">
						<label for="we-rate-val">Rate (₹)<span class="we-required" aria-hidden="true">*</span></label>
						<InputText
							id="we-rate-val"
							ref="rateInputRef"
							v-model="form.rate"
							inputmode="decimal"
							fluid
							class="we-num-input"
							:invalid="Boolean(fieldError.rate)"
							placeholder="0.00"
							:disabled="busy"
							@update:model-value="delete fieldError.rate"
						/>
						<span v-if="fieldError.rate" class="we-field-note we-field-note--bad">{{ fieldError.rate }}</span>
					</div>

					<div class="we-field">
						<label for="we-rate-note">Note</label>
						<InputText
							id="we-rate-note"
							v-model="form.note"
							fluid
							placeholder="Optional note"
							:disabled="busy"
						/>
					</div>
				</template>

				<!-- REQUEST MODE -->
				<template v-else-if="currentMode === 'request'">
					<div v-if="locked" class="we-field">
						<label>Item</label>
						<div class="we-ro-value" :title="form.item">{{ form.item }}</div>
					</div>
					<div v-else class="we-field">
						<label for="we-req-item">Item<span class="we-required" aria-hidden="true">*</span></label>
						<LinkField
							input-id="we-req-item"
							:model-value="form.item"
							doctype="Item"
							:search-handler="searchItems"
							:show-open-button="false"
							:allow-create="false"
							:disabled="busy"
							:invalid="Boolean(fieldError.item)"
							placeholder="Search item…"
							show-clear
							@update:model-value="onItemUpdate"
						/>
						<span v-if="fieldError.item" class="we-field-note we-field-note--bad">{{ fieldError.item }}</span>
					</div>

					<div v-if="locked" class="we-field">
						<label>Operation</label>
						<div class="we-ro-value">{{ form.operation }}</div>
					</div>
					<div v-else class="we-field">
						<label for="we-req-op">Operation<span class="we-required" aria-hidden="true">*</span></label>
						<Select
							input-id="we-req-op"
							v-model="form.operation"
							:options="operationOptions"
							filter
							fluid
							:disabled="busy"
							:invalid="Boolean(fieldError.operation)"
							placeholder="Select operation"
							@update:model-value="delete fieldError.operation"
						/>
						<span v-if="fieldError.operation" class="we-field-note we-field-note--bad">{{ fieldError.operation }}</span>
					</div>

					<div class="we-field">
						<label for="we-req-uom">UOM<span class="we-required" aria-hidden="true">*</span></label>
						<div v-if="locked" class="we-ro-value">{{ form.uom || "Pcs" }}</div>
						<Select
							v-else
							input-id="we-req-uom"
							v-model="form.uom"
							:options="uomList"
							fluid
							:disabled="busy"
						/>
					</div>

					<div class="we-field">
						<label for="we-req-rate">Proposed Rate (₹)</label>
						<InputText
							id="we-req-rate"
							ref="rateInputRef"
							v-model="form.rate"
							inputmode="decimal"
							fluid
							class="we-num-input"
							:invalid="Boolean(fieldError.rate)"
							placeholder="Optional"
							:disabled="busy"
							@update:model-value="delete fieldError.rate"
						/>
						<span v-if="fieldError.rate" class="we-field-note we-field-note--bad">{{ fieldError.rate }}</span>
					</div>

					<div v-if="approverOptions.length" class="we-field we-field--wide">
						<label for="we-req-approver">Approver<span class="we-required" aria-hidden="true">*</span></label>
						<Select
							input-id="we-req-approver"
							v-model="form.approver"
							:options="approverOptions"
							option-label="label"
							option-value="name"
							fluid
							:disabled="busy"
							:invalid="Boolean(fieldError.approver)"
							placeholder="Select approver"
							@update:model-value="delete fieldError.approver"
						/>
						<span v-if="fieldError.approver" class="we-field-note we-field-note--bad">{{ fieldError.approver }}</span>
					</div>

					<div class="we-field">
						<label for="we-req-note">Note</label>
						<InputText
							id="we-req-note"
							v-model="form.note"
							fluid
							placeholder="Optional note"
							:disabled="busy"
						/>
					</div>
				</template>

				<!-- DETAIL MODE -->
				<template v-else-if="currentRecord">
					<div class="we-field">
						<label>Item</label>
						<div class="we-ro-value" :title="currentRecord.item">{{ currentRecord.item }}</div>
					</div>

					<div class="we-field">
						<label>Operation</label>
						<div class="we-ro-value">{{ currentRecord.operation }}</div>
					</div>

					<div class="we-field">
						<label for="we-det-rate">
							Rate (₹)<span v-if="isDetailEditable" class="we-required" aria-hidden="true">*</span>
						</label>
						<InputText
							v-if="isDetailEditable"
							id="we-det-rate"
							ref="rateInputRef"
							v-model="form.rate"
							inputmode="decimal"
							fluid
							class="we-num-input"
							:invalid="Boolean(fieldError.rate)"
							placeholder="0.00"
							:disabled="busy"
							@update:model-value="delete fieldError.rate"
						/>
						<div v-else class="we-ro-value we-num">
							{{ currentRecord.rate != null && Number(currentRecord.rate) > 0 ? formatCurrency(currentRecord.rate) : "—" }}
						</div>
						<span v-if="fieldError.rate" class="we-field-note we-field-note--bad">{{ fieldError.rate }}</span>
					</div>

					<div class="we-field">
						<label for="we-det-uom">UOM</label>
						<Select
							v-if="isDetailEditable"
							input-id="we-det-uom"
							v-model="form.uom"
							:options="uomList"
							fluid
							:disabled="busy"
						/>
						<div v-else class="we-ro-value">{{ currentRecord.uom || "Pcs" }}</div>
					</div>

					<div class="we-field we-field--wide">
						<label for="we-det-status">Status</label>
						<Select
							v-if="canEditStatus"
							input-id="we-det-status"
							v-model="form.status"
							:options="editableStatusOptions"
							fluid
							:disabled="busy"
						/>
						<div v-else class="we-ro-value">
							<Tag :value="currentRecord.status" :severity="rateTagSeverity(currentRecord.status)" />
						</div>
					</div>

					<div v-if="showEditableRejectReason" class="we-field we-field--wide">
						<label for="we-det-reason">Reject reason</label>
						<InputText
							id="we-det-reason"
							v-model="form.rejection_reason"
							fluid
							:invalid="Boolean(fieldError.rejection_reason)"
							placeholder="Required only if rejecting"
							:disabled="busy"
							@update:model-value="delete fieldError.rejection_reason"
						/>
						<span v-if="fieldError.rejection_reason" class="we-field-note we-field-note--bad">
							{{ fieldError.rejection_reason }}
						</span>
					</div>

					<div
						v-else-if="currentRecord.status === 'Rejected' && currentRecord.rejection_reason"
						class="we-field we-field--wide"
					>
						<label>Reject reason</label>
						<div class="we-ro-value we-ro-value--wrap we-ro-value--danger">
							{{ currentRecord.rejection_reason }}
						</div>
					</div>

					<div class="we-field">
						<label for="we-det-note">Note</label>
						<InputText
							v-if="isDetailEditable"
							id="we-det-note"
							v-model="form.note"
							fluid
							placeholder="Optional note"
							:disabled="busy"
						/>
						<div v-else class="we-ro-value we-ro-value--wrap">{{ currentRecord.note || "—" }}</div>
					</div>

					<div class="we-field we-field--wide">
						<label>Requested by</label>
						<div class="we-ro-value">
							{{ currentRecord.requested_by || "—" }}
							<template v-if="currentRecord.requested_on"> · {{ formatTimestamp(currentRecord.requested_on) }}</template>
						</div>
					</div>

					<div v-if="currentRecord.approver" class="we-field we-field--wide">
						<label>Approver</label>
						<div class="we-ro-value">{{ currentRecord.approver }}</div>
					</div>

					<div v-if="currentRecord.decided_on" class="we-field we-field--wide">
						<label>{{ decidedLabel }}</label>
						<div class="we-ro-value">
							{{ currentRecord.decided_by || "—" }} · {{ formatTimestamp(currentRecord.decided_on) }}
						</div>
					</div>
				</template>
			</div>
		</div>

		<template #footer>
			<div class="we-dialog-footer">
				<template v-if="currentMode === 'add'">
					<Button label="Cancel" severity="secondary" text :disabled="busy" @click="close" />
					<Button
						label="Add Rate"
						icon="pi pi-check"
						:loading="busy && activeAction === 'add'"
						:disabled="busy"
						@click="submitAdd"
					/>
				</template>

				<template v-else-if="currentMode === 'request'">
					<Button label="Cancel" severity="secondary" text :disabled="busy" @click="close" />
					<Button
						label="Send Request"
						icon="pi pi-send"
						:loading="busy && activeAction === 'request'"
						:disabled="busy"
						@click="submitRequest"
					/>
				</template>

				<template v-else-if="canDecidePending">
					<Button label="Cancel" severity="secondary" text :disabled="busy" @click="close" />
					<Button
						label="Reject"
						icon="pi pi-times"
						severity="danger"
						:loading="busy && activeAction === 'reject'"
						:disabled="busy"
						@click="submitReject"
					/>
					<Button
						label="Approve"
						icon="pi pi-check"
						:loading="busy && activeAction === 'approve'"
						:disabled="busy"
						@click="submitApprove"
					/>
				</template>

				<template v-else-if="isApprovedDetail">
					<Button
						v-if="isManager"
						label="Expire"
						icon="pi pi-ban"
						severity="danger"
						outlined
						:loading="busy && activeAction === 'expire'"
						:disabled="busy"
						@click="submitExpire"
					/>
					<span class="we-spacer" />
					<Button label="Close" severity="secondary" text :disabled="busy" @click="close" />
				</template>

				<template v-else-if="canEditRejected">
					<span class="we-spacer" />
					<Button label="Cancel" severity="secondary" text :disabled="busy" @click="close" />
					<Button
						:label="saveDetailLabel"
						icon="pi pi-check"
						:loading="busy && activeAction === 'edit'"
						:disabled="busy"
						@click="submitEdit"
					/>
				</template>

				<template v-else>
					<Button label="Close" severity="secondary" text @click="close" />
				</template>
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
import { computed, nextTick, reactive, ref, watch } from "vue"

import LinkField from "../../components/common/LinkField.vue"
import { approveRate, expireRate, rejectRate, saveRate, searchLocalLink } from "./workEntryApi.js"
import {
	CUTTING_UOM_OPTIONS,
	DEFAULT_OPERATIONS,
	MANUAL_OPERATIONS,
	UOM_OPTIONS,
	formatCurrency,
	formatTimestamp,
	isValidPositiveRate,
	round2,
} from "./workEntryUtils.js"

const props = defineProps({
	visible: { type: Boolean, default: false },
	mode: { type: String, default: "add" }, // 'add' | 'request' | 'detail'
	record: { type: Object, default: null },
	prefill: { type: Object, default: null },
	locked: { type: Boolean, default: false },
	context: { type: Object, default: () => ({}) },
	departmentScope: { type: String, default: "" },
})

const emit = defineEmits(["update:visible", "saved"])

const currentMode = ref("add")
const currentRecord = ref(null)
const busy = ref(false)
const activeAction = ref("")
const serverError = ref("")
const rateInputRef = ref(null)

const form = reactive({
	item: "",
	operation: "",
	uom: "Pcs",
	rate: "",
	status: "Pending",
	approver: "",
	note: "",
	rejection_reason: "",
})

const fieldError = reactive({})

const resolvedDepartmentScope = computed(() => props.departmentScope || props.context?.department_scope || "")
const isManager = computed(() => Boolean(props.context?.is_manager || props.context?.can_approve_rates))
const isCuttingContext = computed(
	() =>
		resolvedDepartmentScope.value === "cutting"
		|| form.operation === "Cutting"
		|| currentRecord.value?.operation === "Cutting",
)
const uomList = computed(() => {
	if (isCuttingContext.value) return CUTTING_UOM_OPTIONS
	return props.context?.uoms?.length ? props.context.uoms : UOM_OPTIONS
})
const operationOptions = computed(() => {
	if (props.context?.allowed_operations?.length) return props.context.allowed_operations
	if (resolvedDepartmentScope.value === "cutting") return ["Cutting"]
	if (resolvedDepartmentScope.value === "finishing") return MANUAL_OPERATIONS
	if (props.context?.operations?.length) return props.context.operations
	return DEFAULT_OPERATIONS
})
const approverOptions = computed(() => (Array.isArray(props.context?.approvers) ? props.context.approvers : []))

const isApprovedDetail = computed(
	() => currentMode.value === "detail" && currentRecord.value?.status === "Approved",
)
const canDecidePending = computed(
	() => currentMode.value === "detail" && isManager.value && currentRecord.value?.status === "Pending",
)
const canEditRejected = computed(
	() => currentMode.value === "detail" && isManager.value && currentRecord.value?.status === "Rejected",
)
const isDetailEditable = computed(() => canDecidePending.value || canEditRejected.value)
const canEditStatus = computed(() => canEditRejected.value)

const editableStatusOptions = computed(() => ["Rejected", "Approved", "Pending"])

const showEditableRejectReason = computed(
	() => canDecidePending.value || (canEditRejected.value && form.status === "Rejected"),
)

const saveDetailLabel = computed(() => {
	if (currentRecord.value?.status === "Rejected" && form.status === "Approved") return "Save & Approve"
	return "Save Changes"
})

const decidedLabel = computed(() => {
	const st = currentRecord.value?.status
	if (st === "Approved") return "Approved by"
	if (st === "Expired") return "Expired by"
	return "Rejected by"
})

const dialogTitle = computed(() => {
	if (currentMode.value === "add") return "New Item Rate"
	if (currentMode.value === "request") return "Request Rate"
	return "Item Rate"
})

function rateTagSeverity(status) {
	if (status === "Approved") return "success"
	if (status === "Pending") return "warn"
	if (status === "Rejected") return "danger"
	return "secondary"
}

function resetErrors() {
	serverError.value = ""
	for (const k of Object.keys(fieldError)) delete fieldError[k]
}

function hydrate() {
	resetErrors()
	currentMode.value = props.mode || "add"
	currentRecord.value = props.record || null
	const defaultSingleOp = operationOptions.value.length === 1 ? operationOptions.value[0] : ""

	if (currentMode.value === "add") {
		form.item = props.prefill?.item || ""
		form.operation = props.prefill?.operation || defaultSingleOp
		form.uom = props.prefill?.uom || props.context?.default_uom || "Pcs"
		form.rate = props.prefill?.rate != null && props.prefill.rate !== "" ? Number(props.prefill.rate).toFixed(2) : ""
		form.status = isManager.value ? "Approved" : "Pending"
		form.approver = ""
		form.note = props.prefill?.note || ""
		form.rejection_reason = ""
	} else if (currentMode.value === "request") {
		form.item = props.prefill?.item || props.record?.item || ""
		form.operation = props.prefill?.operation || props.record?.operation || defaultSingleOp
		form.uom = props.prefill?.uom || props.record?.uom || props.context?.default_uom || "Pcs"
		form.rate = props.record?.rate != null && Number(props.record.rate) > 0 ? Number(props.record.rate).toFixed(2) : ""
		form.status = "Pending"
		form.approver = props.record?.approver || approverOptions.value[0]?.name || ""
		form.note = ""
		form.rejection_reason = ""
	} else if (currentRecord.value) {
		form.item = currentRecord.value.item || ""
		form.operation = currentRecord.value.operation || ""
		form.uom = currentRecord.value.uom || "Pcs"
		form.rate = currentRecord.value.rate != null && Number(currentRecord.value.rate) > 0 ? Number(currentRecord.value.rate).toFixed(2) : ""
		form.status = currentRecord.value.status === "Rejected" ? "Approved" : (currentRecord.value.status || "Pending")
		form.approver = currentRecord.value.approver || ""
		form.note = currentRecord.value.note || ""
		form.rejection_reason = currentRecord.value.rejection_reason || ""
	}
}

function focusRateInput(selectAll = false) {
	nextTick(() => {
		const el = rateInputRef.value?.$el || rateInputRef.value
		el?.focus?.()
		if (selectAll) el?.select?.()
	})
}

function switchToDuplicate() {
	if (!currentRecord.value) return
	const r = currentRecord.value
	resetErrors()
	currentMode.value = isManager.value ? "add" : "request"
	currentRecord.value = null
	form.item = r.item || ""
	form.operation = r.operation || ""
	form.uom = r.uom || "Pcs"
	form.rate = r.rate != null && Number(r.rate) > 0 ? Number(r.rate).toFixed(2) : ""
	form.status = isManager.value ? "Approved" : "Pending"
	form.approver = approverOptions.value[0]?.name || ""
	form.note = r.note || ""
	focusRateInput(true)
}

async function searchItems(query = "") {
	const rows = await searchLocalLink("Item", query, 25)
	return (Array.isArray(rows) ? rows : []).map((opt) => ({
		name: opt.name,
		label: opt.name,
		description: opt.description && opt.description !== opt.name ? opt.description : "",
	}))
}

function onItemUpdate(val) {
	form.item = String(val || "").trim()
	delete fieldError.item
}

async function submitAdd() {
	resetErrors()
	if (!form.item.trim()) { fieldError.item = "Select an item"; return }
	if (!form.operation) { fieldError.operation = "Select an operation"; return }
	if (!isValidPositiveRate(form.rate)) { fieldError.rate = "Enter a rate above 0"; return }
	busy.value = true
	activeAction.value = "add"
	try {
		const rateNum = round2(Number(form.rate))
		const saved = await saveRate(
			{
				item: form.item.trim(),
				operation: form.operation,
				uom: form.uom || "Pcs",
				rate: rateNum,
				note: form.note.trim(),
				status: isManager.value ? "Approved" : "Pending",
			},
			null,
			resolvedDepartmentScope.value,
		)
		emit("saved", {
			record: saved,
			message: `Added ₹${rateNum.toFixed(2)} · ${form.item.trim()} · ${form.operation}`,
		})
		emit("update:visible", false)
	} catch (err) {
		serverError.value = err?.message || "Unable to add rate."
	} finally {
		busy.value = false
		activeAction.value = ""
	}
}

async function submitRequest() {
	resetErrors()
	if (!form.item.trim()) { fieldError.item = "Select an item"; return }
	if (!form.operation) { fieldError.operation = "Select an operation"; return }
	if (form.rate.trim() && !isValidPositiveRate(form.rate)) {
		fieldError.rate = "Enter a rate above 0"
		return
	}
	if (approverOptions.value.length && !form.approver) {
		fieldError.approver = "Choose an approver"
		return
	}
	busy.value = true
	activeAction.value = "request"
	try {
		const rateNum = form.rate.trim() ? round2(Number(form.rate)) : null
		const saved = await saveRate(
			{
				item: form.item.trim(),
				operation: form.operation,
				uom: form.uom || "Pcs",
				rate: rateNum,
				approver: form.approver || undefined,
				note: form.note.trim(),
				status: "Pending",
				request_only: true,
			},
			null,
			resolvedDepartmentScope.value,
		)
		const approverLabel = approverOptions.value.find((a) => a.name === form.approver)?.label || form.approver || "manager"
		const first = String(approverLabel).split(" ")[0]
		const msg = rateNum != null
			? `Requested ₹${rateNum.toFixed(2)} · ${form.item.trim()} · ${form.operation} → ${first}`
			: `Requested rate · ${form.item.trim()} · ${form.operation} → ${first}`
		emit("saved", { record: saved, message: msg })
		emit("update:visible", false)
	} catch (err) {
		serverError.value = err?.message || "Unable to submit rate request."
	} finally {
		busy.value = false
		activeAction.value = ""
	}
}

async function submitApprove() {
	resetErrors()
	if (!isValidPositiveRate(form.rate)) { fieldError.rate = "Enter a rate above 0"; return }
	busy.value = true
	activeAction.value = "approve"
	try {
		const rateNum = round2(Number(form.rate))
		if (form.uom && form.uom !== currentRecord.value.uom) {
			const updated = await saveRate({ uom: form.uom, rate: rateNum }, currentRecord.value.name, resolvedDepartmentScope.value)
			currentRecord.value = { ...currentRecord.value, ...(updated || {}), uom: form.uom, rate: rateNum }
		}
		const saved = await approveRate(currentRecord.value.name, rateNum)
		emit("saved", {
			record: saved,
			message: `Approved ₹${rateNum.toFixed(2)} · ${currentRecord.value.item} · ${currentRecord.value.operation}`,
		})
		emit("update:visible", false)
	} catch (err) {
		serverError.value = err?.message || "Unable to approve rate."
	} finally {
		busy.value = false
		activeAction.value = ""
	}
}

async function submitReject() {
	resetErrors()
	if (!form.rejection_reason.trim()) {
		fieldError.rejection_reason = "Enter a reason"
		return
	}
	busy.value = true
	activeAction.value = "reject"
	try {
		const saved = await rejectRate(currentRecord.value.name, form.rejection_reason.trim())
		emit("saved", {
			record: saved,
			message: `Rejected · ${currentRecord.value.item} · ${currentRecord.value.operation}`,
		})
		emit("update:visible", false)
	} catch (err) {
		serverError.value = err?.message || "Unable to reject rate."
	} finally {
		busy.value = false
		activeAction.value = ""
	}
}

async function submitExpire() {
	resetErrors()
	busy.value = true
	activeAction.value = "expire"
	try {
		const saved = await expireRate(currentRecord.value.name)
		emit("saved", {
			record: saved,
			message: `Expired · ${currentRecord.value.item} · ${currentRecord.value.operation}`,
		})
		emit("update:visible", false)
	} catch (err) {
		serverError.value = err?.message || "Unable to expire rate."
	} finally {
		busy.value = false
		activeAction.value = ""
	}
}

async function submitEdit() {
	resetErrors()
	if (form.status === "Rejected") {
		await submitReject()
		return
	}
	if (!isValidPositiveRate(form.rate)) { fieldError.rate = "Enter a rate above 0"; return }
	busy.value = true
	activeAction.value = "edit"
	try {
		const rateNum = round2(Number(form.rate))
		const targetStatus = form.status === "Pending" ? "Pending" : "Approved"
		const saved = await saveRate(
			{
				item: currentRecord.value.item,
				operation: currentRecord.value.operation,
				uom: form.uom || "Pcs",
				rate: rateNum,
				note: form.note.trim(),
				status: targetStatus,
			},
			currentRecord.value.name,
			resolvedDepartmentScope.value,
		)
		emit("saved", {
			record: saved,
			message: `Updated ₹${rateNum.toFixed(2)} · ${currentRecord.value.item} · ${currentRecord.value.operation}`,
		})
		emit("update:visible", false)
	} catch (err) {
		serverError.value = err?.message || "Unable to update rate."
	} finally {
		busy.value = false
		activeAction.value = ""
	}
}

function close() {
	if (busy.value) return
	emit("update:visible", false)
}

function onUpdateVisible(next) {
	if (busy.value && !next) return
	emit("update:visible", next)
}

watch(
	() => form.operation,
	(op) => {
		if (op === "Cutting" && !CUTTING_UOM_OPTIONS.includes(form.uom)) {
			form.uom = "Pcs"
		}
	},
)

watch(
	[() => props.visible, () => props.record?.name, () => props.mode],
	([open]) => {
		if (open) {
			hydrate()
			if (isCuttingContext.value && !CUTTING_UOM_OPTIONS.includes(form.uom)) {
				form.uom = "Pcs"
			}
			if (currentMode.value !== "add") focusRateInput()
		}
	},
	{ immediate: true },
)
</script>

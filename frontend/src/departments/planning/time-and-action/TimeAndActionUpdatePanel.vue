<template>
	<section class="ta-update erp-workspace" aria-label="Time and Action Update">
		<TimeAndActionQueue v-model:lot="filters.lot" v-model:item="filters.item" v-model:action="filters.action" :rows="rows" :selected="selected" :loading="loading" :load-error="loadError" @select="select" @retry="load" />
		<TimeAndActionEditor v-if="selected" :key="selected" :name="selected" @dirty="setDirty" @saved="saved" @completed="completed" @reverted="reverted" />
		<div v-else-if="!loading" class="erp-empty-state ta-update__empty">
			<div><i class="pi pi-calendar-clock" /><strong>Select a Time and Action</strong><span>Pick one from the queue to update its actual dates.</span></div>
		</div>
		<DocumentConfirmationDialog v-model:visible="discardVisible" :title="`Discard changes to ${selected}?`" :message="discardMessage" confirm-label="Discard changes" cancel-label="Keep editing" @confirm="confirmDiscard" />
	</section>
</template>

<script setup>
import { computed, reactive, ref, watch } from "vue"

import { getOpenTimeAndActions } from "../../../api/timeAndAction.js"
import DocumentConfirmationDialog from "../../../components/documents/DocumentConfirmationDialog.vue"
import { removeFromQueue, resolveQueueSelection } from "./timeAndAction.js"
import TimeAndActionEditor from "./TimeAndActionEditor.vue"
import TimeAndActionQueue from "./TimeAndActionQueue.vue"

/** Split master-detail: the open T&A queue on the left, the selected T&A in the cockpit on the right; used by the Update page and the sheet pop-up. */
const props = defineProps({
	lot: { type: String, default: "" },
	item: { type: String, default: "" },
	action: { type: String, default: "" },
	ta: { type: String, default: "" },
})
const emit = defineEmits(["navigate", "changed", "dirty"])
const filters = reactive({ lot: props.lot, item: props.item, action: props.action })
const rows = ref([])
const loading = ref(false)
const loadError = ref("")
const selected = ref(props.ta)
const dirty = ref(0)
const discardVisible = ref(false)
const pendingTarget = ref("")
let sequence = 0

const discardMessage = computed(() => {
	const count = dirty.value
	return `${selected.value} has ${count} unsaved ${count === 1 ? "change" : "changes"}. Opening ${pendingTarget.value} discards ${count === 1 ? "it" : "them"}.`
})

async function load() {
	const current = ++sequence
	loading.value = true
	loadError.value = ""
	try {
		const payload = await getOpenTimeAndActions(filters)
		if (current !== sequence) return
		const previousRows = rows.value
		const nextRows = payload || []
		rows.value = nextRows
		const nextSelected = resolveQueueSelection(previousRows, nextRows, selected.value)
		if (nextSelected !== selected.value) open(nextSelected)
	} catch (reason) {
		if (current === sequence) loadError.value = reason?.message || "Unable to load open Time and Actions."
	} finally {
		if (current === sequence) loading.value = false
	}
}

const navigate = () => emit("navigate", { lot: filters.lot || undefined, item: filters.item || undefined, action: filters.action || undefined, ta: selected.value || undefined })

function setDirty(count) {
	dirty.value = count
	emit("dirty", count)
}

function open(name) {
	discardVisible.value = false
	pendingTarget.value = ""
	selected.value = name
	setDirty(0)
	navigate()
}

function select(name) {
	if (name === selected.value) return
	if (dirty.value) {
		pendingTarget.value = name
		discardVisible.value = true
		return
	}
	open(name)
}

function confirmDiscard() {
	open(pendingTarget.value)
}

function saved() {
	emit("changed")
	load()
}

function reverted(name) {
	sequence += 1
	loading.value = false
	const queue = removeFromQueue(rows.value, name)
	rows.value = queue.rows
	emit("changed")
	open(queue.next)
}

function completed() {
	emit("changed")
	load()
}

watch(() => [filters.lot, filters.item, filters.action], () => {
	selected.value = ""
	setDirty(0)
	navigate()
	load()
})
load()
</script>

<style scoped>
.ta-update { display: grid; grid-template-columns: minmax(260px, 300px) minmax(0, 1fr); align-items: start; width: 100%; min-width: 0; gap: var(--erp-space-4); padding: var(--erp-space-2) 0 var(--erp-space-5); }
.ta-update > .ta-queue { position: sticky; top: var(--erp-space-3); }
.ta-update__empty { min-height: 320px; background: var(--erp-surface); border: 1px solid var(--erp-border); border-radius: var(--erp-radius-lg); }
@media (max-width: 1023px) {
	.ta-update { grid-template-columns: minmax(0, 1fr); }
	.ta-update > .ta-queue { position: static; }
}
</style>

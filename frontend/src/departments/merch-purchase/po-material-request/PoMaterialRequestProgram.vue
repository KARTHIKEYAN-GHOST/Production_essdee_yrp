<template>
	<section v-if="lots.length && fetched" class="pmr-program">
		<h2>Cloth Program <span v-if="updating" class="pmr-program__updating">Updating…</span></h2>
		<Message v-if="previewError" severity="error" :closable="false">{{ previewError }}</Message>
		<Tabs v-model:value="activeTab" class="lot-tabs erp-tabs pmr-program__tabs">
			<TabList class="lot-tablist">
				<Tab v-for="lot in lots" :key="lot.lot" :value="lot.lot">{{ lot.lot }} <span class="pmr-program__tab-item">{{ lot.item }}</span></Tab>
				<Tab :value="SUMMARY_TAB" class="pmr-program__summary-tab"><span class="pmr-program__sigma" aria-hidden="true">Σ</span> All Lots · Yarn Summary</Tab>
			</TabList>
			<TabPanels class="lot-panels">
				<TabPanel v-for="lot in lots" :key="lot.lot" :value="lot.lot">
					<PoMaterialRequestLotProgram
						v-if="activeTab === lot.lot"
						:lot="lot"
						:preview="previews[lot.lot]"
						:cloth-programs="clothPrograms"
						:yarns="yarns.filter((row) => row.lot === lot.lot)"
						:selected-cloth="selectedCloths[lot.lot] || ''"
						:editable="editable"
						:dirty="dirty"
						@select="selectedCloths[lot.lot] = $event"
						@addition="(...args) => emit('addition', lot.lot, ...args)"
						@selection="(...args) => emit('selection', lot.lot, ...args)"
						@cloth-selection="(...args) => emit('cloth-selection', lot.lot, ...args)"
					/>
				</TabPanel>
				<TabPanel :value="SUMMARY_TAB">
					<PoMaterialRequestSummary v-if="activeTab === SUMMARY_TAB" :lots="lots" :yarns="yarns" :dirty="dirty" />
				</TabPanel>
			</TabPanels>
		</Tabs>
	</section>
	<section v-else class="pmr-program pmr-program--empty">Select Lots, then <strong>Fetch Yarns</strong> to load each Lot’s cloth program.</section>
</template>

<script setup>
import Message from "primevue/message"
import Tab from "primevue/tab"
import TabList from "primevue/tablist"
import TabPanel from "primevue/tabpanel"
import TabPanels from "primevue/tabpanels"
import Tabs from "primevue/tabs"
import { reactive, ref, watch } from "vue"
import PoMaterialRequestLotProgram from "./PoMaterialRequestLotProgram.vue"
import PoMaterialRequestSummary from "./PoMaterialRequestSummary.vue"
import { SUMMARY_TAB } from "./poMaterialRequestViews.js"
import "../lot/lot.css"

const props = defineProps({
	lots: { type: Array, default: () => [] },
	previews: { type: Object, default: () => ({}) },
	clothPrograms: { type: Array, default: () => [] },
	yarns: { type: Array, default: () => [] },
	editable: Boolean,
	dirty: Boolean,
	fetched: Boolean,
	updating: Boolean,
	previewError: { type: String, default: "" },
})
const emit = defineEmits(["addition", "selection", "cloth-selection"])
const activeTab = ref("")
const selectedCloths = reactive({})
watch(() => props.lots.map((row) => row.lot), (names) => {
	if (activeTab.value !== SUMMARY_TAB && !names.includes(activeTab.value)) activeTab.value = names[0] || ""
}, { immediate: true })
</script>

<style scoped>
.pmr-program { min-width: 0; margin-bottom: var(--erp-space-3); padding: 18px; border: 1px solid var(--erp-border); border-radius: var(--erp-panel-radius); background: var(--erp-surface); }
.pmr-program h2 { margin: 0 0 var(--erp-space-3); font-size: var(--erp-font-size-section); }
.pmr-program__updating, .pmr-program__tab-item { color: var(--erp-text-muted); font-size: var(--erp-font-size-caption); font-weight: 400; }
.pmr-program--empty { padding: 28px; color: var(--erp-text-muted); text-align: center; }
.pmr-program__tabs :deep(.lot-panels) { overflow-y: visible; overscroll-behavior: auto; }
.pmr-program__tabs :deep(.p-tablist-tab-list) { flex-wrap: wrap; }
.pmr-program__tabs :deep(.p-tablist-active-bar) { display: none; }
.pmr-program__tabs :deep(.p-tab) { border-bottom: 2px solid transparent; white-space: nowrap; }
.pmr-program__tabs :deep(.p-tab-active) { border-bottom-color: var(--erp-accent); color: var(--erp-accent-ink); }
.pmr-program__tabs :deep(.pmr-program__summary-tab) { margin-left: auto; border-left: 1px solid var(--erp-border); color: var(--erp-success); }
.pmr-program__tabs :deep(.pmr-program__summary-tab.p-tab-active) { border-bottom-color: var(--erp-success); background: var(--erp-success-soft); color: var(--erp-success); }
.pmr-program__sigma { display: inline-grid; width: 20px; height: 20px; margin-right: var(--erp-space-1); place-items: center; border-radius: 50%; background: var(--erp-success); color: var(--erp-on-accent); font-size: var(--erp-font-size-caption); }
@media (max-width: 640px) {
	.pmr-program { padding: var(--erp-space-3); }
	.pmr-program__tabs :deep(.p-tab) { white-space: normal; }
	.pmr-program__tabs :deep(.pmr-program__summary-tab) { margin-left: 0; border-left: 0; }
}
</style>

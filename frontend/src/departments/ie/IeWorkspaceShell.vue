<template>
	<DepartmentPage
		:title="title"
		:back-to="backTo"
		:back-label="backLabel"
		:show-title="false"
		flat
		full-width
		inline-navigation
	>
		<section class="ie-page erp-workspace" :aria-label="title" :aria-busy="loading">
			<div v-if="loading" class="ie-shell-loading" role="status">
				<Skeleton v-for="idx in section ? 2 : 5" :key="idx" height="110px" />
			</div>
			<WorkspaceLoadError
				v-else-if="failed"
				message="Unable to load Sewing IE permissions. Retry to continue."
				:loading="loading"
				@retry="loadCapabilities"
			/>
			<Message v-else-if="section && !capability?.can_read" severity="warn" :closable="false">
				You do not have permission to view {{ title }}.
			</Message>
			<slot v-else :capabilities="capabilities" :capability="capability" />
		</section>
	</DepartmentPage>
</template>

<script setup>
import Message from "primevue/message"
import Skeleton from "primevue/skeleton"
import { computed, onMounted, onUnmounted, ref } from "vue"

import { getIeCapabilities } from "../../api/ie.js"
import DepartmentPage from "../../components/DepartmentPage.vue"
import WorkspaceLoadError from "../../components/common/WorkspaceLoadError.vue"
import "./ie.css"

const props = defineProps({
	title: { type: String, default: "IE" },
	section: { type: String, default: "" },
})

const backTo = computed(() => (props.section ? "/ie" : "/"))
const backLabel = computed(() => (props.section ? "IE" : "Workspaces"))

const capabilities = ref({})
const capability = computed(() => capabilities.value?.sections?.[props.section] || null)
const loading = ref(true)
const failed = ref(false)
let loadSeq = 0

async function loadCapabilities() {
	const seq = ++loadSeq
	loading.value = true
	try {
		const payload = (await getIeCapabilities()) || {}
		if (seq === loadSeq) {
			capabilities.value = payload
			failed.value = false
		}
	} catch {
		if (seq === loadSeq) {
			capabilities.value = {}
			failed.value = true
		}
	} finally {
		if (seq === loadSeq) loading.value = false
	}
}

onMounted(loadCapabilities)
onUnmounted(() => {
	loadSeq++
})
</script>

<style scoped>
.ie-shell-loading {
	display: grid;
	grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
	gap: 14px;
	padding-top: 8px;
}
</style>

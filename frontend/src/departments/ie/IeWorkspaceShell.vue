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
		<section class="ie-page erp-workspace" :aria-label="title">
			<slot />
		</section>
	</DepartmentPage>
</template>

<script setup>
import { computed } from "vue"
import DepartmentPage from "../../components/DepartmentPage.vue"
import "./ie.css"

const props = defineProps({
	title: { type: String, default: "IE" },
	section: { type: String, default: "" },
})

const backTo = computed(() => (props.section ? "/ie" : "/"))
const backLabel = computed(() => (props.section ? "IE" : "Workspaces"))
</script>

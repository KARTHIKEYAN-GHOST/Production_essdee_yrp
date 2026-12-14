<template>
	<DocumentLink v-if="linkable" :doctype="doctype" :name="name" :label="label" :current-path="resolvedPath" @click="onClick"><slot>{{ displayText }}</slot></DocumentLink>
	<span v-else><slot>{{ displayText }}</slot></span>
</template>

<script setup>
import { computed } from "vue"
import { useRoute } from "vue-router"

import DocumentLink from "../common/DocumentLink.vue"
import { isWebReportLinkable, normalizeWebPath } from "./reportCellLink.js"

const props = defineProps({
	doctype: { type: String, default: "" },
	name: { type: [String, Number], default: "" },
	label: { type: [String, Number], default: undefined },
	currentPath: { type: String, default: undefined },
	stopPropagation: { type: Boolean, default: false },
})

const route = useRoute()
const resolvedPath = computed(() => props.currentPath || normalizeWebPath(route?.path))
const displayText = computed(() => props.label ?? props.name)
const linkable = computed(() => isWebReportLinkable(props.doctype, props.name, resolvedPath.value))

function onClick(event) {
	if (props.stopPropagation) event.stopPropagation()
}
</script>

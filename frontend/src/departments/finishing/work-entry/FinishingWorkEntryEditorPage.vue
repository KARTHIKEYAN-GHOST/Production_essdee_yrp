<template>
	<WorkEntryEditorPage :entry-id="entryId" department-scope="finishing" />
</template>

<script setup>
import WorkEntryEditorPage from "../../work-entry/WorkEntryEditorPage.vue"

defineProps({
	entryId: { type: String, default: "" },
})
</script>

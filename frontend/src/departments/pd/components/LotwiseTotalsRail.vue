<template>
	<aside class="lotwise-totals" aria-label="Lotwise totals">
		<header>
			<div>
				<span>Live summary</span>
				<h2>Costing totals</h2>
			</div>
			<label class="lotwise-totals__per-piece">
				<Checkbox v-model="perPiece" binary input-id="lotwise-per-piece" />
				<span>Per Piece</span>
			</label>
		</header>
		<div class="lotwise-totals__items">
			<div v-for="metric in metrics" :key="metric.fieldname" class="lotwise-totals__metric">
				<span :title="metric.label">{{ metric.label }}</span>
				<strong>{{ metric.display }}</strong>
			</div>
		</div>
	</aside>
</template>

<script setup>
import Checkbox from "primevue/checkbox"
import { computed, ref } from "vue"

import { lotwiseSummaryMetrics } from "../lotwiseTotals.js"

const props = defineProps({
	values: { type: Object, default: () => ({}) },
})

const perPiece = ref(false)
const metrics = computed(() => lotwiseSummaryMetrics(props.values, perPiece.value))
</script>

<style scoped>
.lotwise-totals {
	position: sticky;
	top: calc(var(--erp-shell-header-height) + 12px);
	min-width: 0;
	align-self: start;
	overflow: hidden;
	border: 1px solid var(--erp-border);
	border-radius: var(--erp-panel-radius);
	background: var(--erp-surface);
	box-shadow: var(--erp-shadow-sm);
}

.lotwise-totals header {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 10px;
	padding: 13px 14px 11px;
	border-bottom: 1px solid var(--erp-border);
	background: var(--erp-surface-soft);
}

.lotwise-totals header span {
	color: var(--erp-accent-hover);
	font-size: var(--erp-font-size-min);
	font-weight: 760;
	letter-spacing: 0.05em;
	text-transform: uppercase;
}

.lotwise-totals header .lotwise-totals__per-piece {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	color: var(--erp-text);
	cursor: pointer;
	font-size: var(--erp-font-size-min);
	font-weight: 680;
	white-space: nowrap;
}

.lotwise-totals header .lotwise-totals__per-piece span {
	color: inherit;
	font-size: inherit;
	font-weight: inherit;
	letter-spacing: 0;
	text-transform: none;
}

.lotwise-totals h2 {
	margin: 3px 0 0;
	color: var(--erp-text);
	font-size: var(--erp-font-size-section);
}

.lotwise-totals__items {
	display: grid;
	grid-template-columns: repeat(2, minmax(0, 1fr));
}

.lotwise-totals__metric {
	display: grid;
	min-width: 0;
	gap: 3px;
	padding: 10px 12px;
	border-right: 1px solid var(--erp-border-subtle);
	border-bottom: 1px solid var(--erp-border-subtle);
}

.lotwise-totals__metric:nth-child(2n) {
	border-right: 0;
}

.lotwise-totals__metric span {
	overflow: hidden;
	color: var(--erp-text-muted);
	font-size: var(--erp-font-size-min);
	font-weight: 680;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.lotwise-totals__metric strong {
	overflow: hidden;
	color: var(--erp-text);
	font-size: 0.92rem;
	font-variant-numeric: tabular-nums;
	text-overflow: ellipsis;
	white-space: nowrap;
}

@media (max-width: 1120px) {
	.lotwise-totals {
		position: static;
	}

	.lotwise-totals__items {
		grid-template-columns: repeat(4, minmax(0, 1fr));
	}

	.lotwise-totals__metric:nth-child(2n) {
		border-right: 1px solid var(--erp-border-subtle);
	}

	.lotwise-totals__metric:nth-child(4n) {
		border-right: 0;
	}
}

@media (max-width: 640px) {
	.lotwise-totals header {
		padding: 10px 12px 9px;
	}

	.lotwise-totals__items {
		grid-template-columns: repeat(2, minmax(0, 1fr));
	}

	.lotwise-totals__metric:nth-child(4n) {
		border-right: 1px solid var(--erp-border-subtle);
	}

	.lotwise-totals__metric:nth-child(2n) {
		border-right: 0;
	}
}
</style>

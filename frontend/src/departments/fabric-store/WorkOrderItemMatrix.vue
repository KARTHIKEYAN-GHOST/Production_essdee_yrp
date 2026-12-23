<template>
	<div v-if="itemSections.length" class="work-order-matrix-stack">
		<section v-for="section in itemSections" :key="section.key" class="work-order-item-group work-order-item-matrix">
			<header class="work-order-item-group__header">
				<div>
					<strong><DocumentLink doctype="Item" :name="section.name" :label="section.name || 'Unspecified item'" /></strong>
					<span v-if="section.lot"><DocumentLink doctype="SD YRP Lot" :name="section.lot" /></span>
					<template v-if="processCostViewRouteName">
						<RouterLink v-for="name in processCostNames(section.items)" :key="name" :to="{ name: processCostViewRouteName, params: { processCostId: name } }">Process Cost · {{ name }}</RouterLink>
					</template>
				</div>
				<span>{{ section.items.length }} {{ section.items.length === 1 ? "combination" : "combinations" }}</span>
			</header>
			<div v-synced-horizontal-scroll class="erp-table-wrap erp-pinned-table work-order-item-matrix__scroll" role="region" :aria-label="`${section.name || 'Work Order item'} quantities`">
				<table class="erp-data-table work-order-item-matrix__table">
					<thead>
						<tr v-if="mode === 'items' && !hasPrimaryBreakdown(section.group)">
							<th v-if="hasFabricType(section)">Fabric Type</th>
							<th v-for="attribute in identityAttributes(section.group)" :key="attribute">{{ attribute }}</th>
							<th class="erp-number">Quantity</th>
							<th class="erp-number matrix-pending-heading">Pending</th>
							<th v-if="hasSecondary(section.group)" class="erp-number">Secondary Qty</th>
							<th v-if="hasCost(section.group)" class="erp-number matrix-cost-heading">Unit Cost</th>
							<th v-if="hasTotalCost(section.group)" class="erp-number matrix-cost-heading">Total Cost</th>
							<th v-if="hasProcessCost(section.group)">Process Cost</th>
							<th v-if="hasComments(section)">Comments</th>
						</tr>
						<tr v-else-if="mode === 'items'">
							<th v-if="hasFabricType(section)">Fabric Type</th>
							<th v-for="attribute in identityAttributes(section.group)" :key="attribute">{{ attribute }}</th>
							<th>Details</th>
							<th v-for="value in primaryValues(section.group)" :key="value" class="erp-number">{{ value }}</th>
							<th class="erp-number">Total</th>
							<th v-if="hasComments(section)">Comments</th>
						</tr>
						<tr v-else>
							<th v-if="hasFabricType(section)">Fabric Type</th>
							<th v-for="attribute in identityAttributes(section.group)" :key="attribute">{{ attribute }}</th>
							<th>Details</th>
							<th v-for="value in primaryValues(section.group)" :key="value" class="erp-number">{{ value === "default" ? "Qty" : value }}</th>
							<th class="erp-number">Total</th>
						</tr>
					</thead>
					<tbody v-if="mode === 'items' && !hasPrimaryBreakdown(section.group)">
						<tr v-for="(item, itemIndex) in section.items" :key="`${section.key}-${itemIndex}`">
							<td v-if="hasFabricType(section)">{{ item.fabric_type || "—" }}</td>
							<td v-for="attribute in identityAttributes(section.group)" :key="attribute">
								{{ attributeValue(item, attribute) }}
							</td>
							<td class="erp-number matrix-quantity"><strong>{{ quantity(metric(item, "default", "planned")) }}</strong></td>
							<td class="erp-number matrix-pending">{{ pendingQuantity(metric(item, "default", "pending")) }}</td>
							<td v-if="hasSecondary(section.group)" class="erp-number matrix-secondary">{{ secondaryText(item) }}</td>
							<td v-if="hasCost(section.group)" class="erp-number matrix-cost">{{ money(item.values?.default?.cost) }}</td>
							<td v-if="hasTotalCost(section.group)" class="erp-number matrix-cost">{{ money(item.values?.default?.total_cost) }}</td>
							<td v-if="hasProcessCost(section.group)" class="matrix-process-cost"><DocumentLink doctype="YRP Process Cost" :name="item.process_cost" :label="item.process_cost || '—'" /></td>
							<td v-if="hasComments(section)" class="matrix-comments">{{ item.comments || "—" }}</td>
						</tr>
					</tbody>
					<tbody v-else-if="mode === 'items'">
						<template v-for="(item, itemIndex) in section.items" :key="`${section.key}-${itemIndex}`">
							<tr v-for="(stage, stageIndex) in itemStages(item, section.group)" :key="stage.key" :class="`matrix-stage matrix-stage--${stage.key}`">
								<template v-if="stageIndex === 0"><td v-if="hasFabricType(section)" :rowspan="itemStages(item, section.group).length">{{ item.fabric_type || "—" }}</td><td v-for="attribute in identityAttributes(section.group)" :key="attribute" :rowspan="itemStages(item, section.group).length">{{ attributeValue(item, attribute) }}</td></template>
								<td class="matrix-stage-label"><span>{{ stage.label }}</span></td>
								<td v-for="value in primaryValues(section.group)" :key="value" class="erp-number">{{ stageValue(stage, value) }}</td>
								<td class="erp-number matrix-total">{{ stageTotal(stage) }}</td>
								<td v-if="stageIndex === 0 && hasComments(section)" class="matrix-comments" :rowspan="itemStages(item, section.group).length">{{ item.comments || "—" }}</td>
							</tr>
						</template>
					</tbody>
					<tbody v-else>
						<template v-for="(item, itemIndex) in section.items" :key="`${section.key}-${itemIndex}`">
							<tr v-for="(stage, stageIndex) in stageRows(item, section.group)" :key="stage.key" :class="`matrix-stage matrix-stage--${stage.key}`">
								<template v-if="stageIndex === 0">
									<td v-if="hasFabricType(section)" :rowspan="stageRows(item, section.group).length">{{ item.fabric_type || "—" }}</td>
									<td v-for="attribute in identityAttributes(section.group)" :key="attribute" :rowspan="stageRows(item, section.group).length">
										{{ attributeValue(item, attribute) }}
									</td>
								</template>
								<td class="matrix-stage-label"><span>{{ stage.label }}</span></td>
								<td v-for="value in primaryValues(section.group)" :key="value" class="erp-number">{{ quantity(stage.values[value]) }}</td>
								<td class="erp-number matrix-total">{{ quantity(stage.total) }}</td>
							</tr>
						</template>
					</tbody>
					<tfoot v-if="section.items.length > 1 && mode === 'items' && !hasPrimaryBreakdown(section.group)" class="work-order-item-matrix__footer">
						<tr>
							<th v-if="identityColumnCount(section)" :colspan="identityColumnCount(section)">Total</th>
							<td class="erp-number">{{ quantity(sectionTotal(section, "planned")?.total) }}</td>
							<td class="erp-number matrix-pending">{{ pendingQuantity(sectionTotal(section, "pending")?.total) }}</td>
							<td v-if="hasSecondary(section.group)" class="erp-number">{{ quantity(sectionTotal(section, "secondary_qty")?.total) }}</td>
							<td v-if="hasCost(section.group)" class="erp-number matrix-cost" />
							<td v-if="hasTotalCost(section.group)" class="erp-number matrix-cost">{{ money(sectionTotal(section, "total_cost")?.total) }}</td>
							<td v-if="hasProcessCost(section.group)" />
							<td v-if="hasComments(section)" />
						</tr>
					</tfoot>
					<tfoot v-else-if="section.items.length > 1" class="work-order-item-matrix__footer">
						<tr v-for="(stage, stageIndex) in sectionTotals.get(section.key)" :key="stage.key" :class="`matrix-stage matrix-stage--${stage.key}`">
							<th v-if="stageIndex === 0 && identityColumnCount(section)" :colspan="identityColumnCount(section)" :rowspan="sectionTotals.get(section.key).length">Total</th>
							<td class="matrix-stage-label"><span>{{ identityColumnCount(section) ? stage.label : `Total ${stage.label}` }}</span></td>
							<td v-for="value in primaryValues(section.group)" :key="value" class="erp-number">{{ stageValue(stage, value) }}</td>
							<td class="erp-number matrix-total">{{ stageTotal(stage) }}</td>
							<td v-if="stageIndex === 0 && hasComments(section)" :rowspan="sectionTotals.get(section.key).length" />
						</tr>
					</tfoot>
				</table>
				<div class="erp-pinned-table__scrollbar" data-horizontal-scrollbar aria-hidden="true" hidden><div /></div>
			</div>
		</section>
	</div>
	<div v-else class="erp-empty-state work-order-matrix-empty">
		<div><i class="pi pi-inbox" /><strong>No item details</strong><span>No rows are available for this section.</span></div>
	</div>
</template>

<script setup>
import { computed } from "vue"
import DocumentLink from "../../components/common/DocumentLink.vue"
import { vSyncedHorizontalScroll } from "../../components/common/childGrid/syncedHorizontalScroll.js"
import { sumStageRows } from "./workOrderTotals.js"
import { attributeDisplay } from "../../utils/attributeDisplay.js"

const props = defineProps({
	groups: { type: Array, default: () => [] },
	mode: { type: String, default: "items" },
	processCostViewRouteName: { type: String, default: "" },
})

const itemSections = computed(() => props.groups.flatMap((group, groupIndex) => {
	const sections = new Map()
	for (const item of group.items || []) {
		const name = item.name || ""
		const lot = item.dimensions?.lot || item.lot || ""
		const key = `${groupIndex}-${name || "item"}-${lot}`
		if (!sections.has(key)) sections.set(key, { group, name, lot, key, items: [] })
		sections.get(key).items.push(item)
	}
	return Array.from(sections.values())
}))

const sectionTotals = computed(() => new Map(itemSections.value.map((section) => {
	const stages = props.mode === "items" ? (item) => itemStages(item, section.group) : (item) => stageRows(item, section.group)
	return [section.key, sumStageRows(section.items.map(stages), primaryValues(section.group))]
})))

function sectionTotal(section, key) { return sectionTotals.value.get(section.key)?.find((stage) => stage.key === key) }

function primaryValues(group) {
	return group.primary_attribute_values?.length ? group.primary_attribute_values : ["default"]
}

function processCostNames(items) {
	return [...new Set(items.map((item) => item.process_cost).filter(Boolean))]
}

function hasPrimaryBreakdown(group) {
	const values = primaryValues(group)
	return values.length > 1 || values[0] !== "default"
}

function hasValueField(group, fieldname) {
	return (group.items || []).some((item) => Object.values(item.values || {}).some((value) => value?.[fieldname] !== undefined && value?.[fieldname] !== null))
}

function hasCost(group) { return hasValueField(group, "cost") }
function hasSecondary(group) { return props.mode === "items" && (group.items || []).some((item) => Object.values(item.values || {}).some((value) => Number(value?.secondary_qty || 0) !== 0)) }
function secondaryText(item) {
	const value = item.values?.default || {}
	if (!Number(value.secondary_qty || 0)) return "—"
	return `${quantity(value.secondary_qty)} ${value.secondary_uom || item.secondary_uom || ""}`.trim()
}
function hasTotalCost(group) { return hasValueField(group, "total_cost") }
function hasProcessCost(group) { return (group.items || []).some((item) => Boolean(item.process_cost)) }
function hasComments(section) { return props.mode === "items" && section.items.some((item) => String(item.comments || "").trim()) }
function hasFabricType(section) { return (section.items || []).some((item) => Boolean(item.fabric_type)) }
function identityColumnCount(section) { return identityAttributes(section.group).length + (hasFabricType(section) ? 1 : 0) }

function identityAttributes(group) {
	const values = [...(group.attributes || [])]
	if (group.pack_attr && !values.includes(group.pack_attr)) values.unshift(group.pack_attr)
	return values.filter((value) => value && value !== group.primary_attribute)
}

function attributeValue(item, attribute) {
	return attributeDisplay(item, attribute) || "—"
}

function metric(item, primary, key) {
	const values = item.values?.[primary] || {}
	if (props.mode === "additional") return Math.abs(Math.min(0, Number(values.pending_qty ?? values.pending_quantity ?? 0)))
	if (key === "pending") {
		if (props.mode === "summary") return Number(values.delivered || 0) - Number(values.received || 0)
		return values.pending_qty ?? values.pending_quantity ?? 0
	}
	if (key === "planned") return values.qty ?? values.quantity ?? 0
	return values[key] ?? 0
}

function metricTotal(item, group, key) {
	if (props.mode === "summary") {
		if (key === "planned") return item.total_qty
		if (key === "delivered") return item.total_delivered
		if (key === "received") return item.total_received
		if (key === "pending") return Number(item.total_delivered || 0) - Number(item.total_received || 0)
	}
	return primaryValues(group).reduce((total, value) => total + Number(metric(item, value, key) || 0), 0)
}

function valueTotal(item, group, key) {
	return primaryValues(group).reduce((total, value) => total + Number(item.values?.[value]?.[key] || 0), 0)
}

function itemStages(item, group) {
	const definitions = [["planned", "Quantity"], ["pending", "Pending"]]
	if (hasSecondary(group)) definitions.push(["secondary_qty", "Secondary"])
	if (hasCost(group)) definitions.push(["cost", "Unit cost"])
	if (hasTotalCost(group)) definitions.push(["total_cost", "Total cost"])
	return definitions.map(([key, label]) => ({
		key,
		label,
		values: Object.fromEntries(primaryValues(group).map((value) => [value, key === "planned" || key === "pending" ? metric(item, value, key) : item.values?.[value]?.[key]])),
		total: key === "cost" ? null : key === "planned" || key === "pending" ? metricTotal(item, group, key) : valueTotal(item, group, key),
	}))
}
function stageValue(stage, value) { return ["cost", "total_cost"].includes(stage.key) ? money(stage.values[value]) : quantity(stage.values[value]) }
function stageTotal(stage) { return stage.total === null ? "—" : ["cost", "total_cost"].includes(stage.key) ? money(stage.total) : quantity(stage.total) }

function stageDefinitions() {
	if (props.mode === "additional") return [["additional", "Additional"]]
	if (props.mode === "recut") return [["planned", "Quantity"]]
	return props.mode === "summary"
		? [["planned", "Planned"], ["delivered", "Delivered"], ["received", "Received"], ["pending", "Pending"]]
		: [["planned", "Quantity"], ["pending", "Pending"]]
}

function stageRows(item, group) {
	return stageDefinitions().map(([key, label]) => ({
		key,
		label,
		values: Object.fromEntries(primaryValues(group).map((value) => [value, metric(item, value, key)])),
		total: metricTotal(item, group, key),
	}))
}

function quantity(value) {
	if (value === null || value === undefined || value === "") return "—"
	const parsed = Number(value)
	return parsed.toLocaleString("en-IN", { maximumFractionDigits: 3 })
}

function pendingQuantity(value) {
	const parsed = Number(value || 0)
	return parsed.toLocaleString("en-IN", { maximumFractionDigits: 3 })
}

function money(value) {
	if (value === null || value === undefined || value === "") return "—"
	return Number(value || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
</script>

<style scoped>
.work-order-matrix-stack { display: grid; min-width: 0; gap: var(--erp-space-3); }
.work-order-item-matrix { overflow: clip; min-width: 0; background: var(--erp-surface); border: 1px solid var(--erp-border); border-radius: var(--erp-control-radius); box-shadow: 0 3px 10px rgb(28 61 45 / 3%); }
.work-order-item-group__header { display: flex; min-height: 42px; align-items: center; justify-content: space-between; gap: 12px; padding: 7px 10px; background: color-mix(in srgb, var(--erp-surface-soft) 76%, var(--erp-surface)); border-bottom: 1px solid var(--erp-border); }
.work-order-item-group__header > div { display: grid; min-width: 0; gap: 2px; }
.work-order-item-group__header strong,
.work-order-item-group__header span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.work-order-item-group__header strong { color: var(--erp-text); font-size: var(--erp-font-size-md); font-weight: 700; }
.work-order-item-group__header span { color: var(--erp-text-muted); font-size: var(--erp-font-size-min); font-weight: 700; }
.work-order-item-group__header > span { flex: 0 0 auto; padding: 3px 7px; background: var(--erp-surface); border: 1px solid var(--erp-border); border-radius: var(--erp-pill-radius); }
.work-order-item-matrix__table { min-width: 620px; }
.work-order-item-matrix__table th,
.work-order-item-matrix__table td { white-space: nowrap; }
.work-order-item-matrix__table :is(th, td) { padding-top: 7px; padding-bottom: 7px; }
.matrix-quantity { min-width: 76px; }
.matrix-quantity strong { display: block; color: var(--erp-text); font-size: var(--erp-font-size-caption); font-weight: 750; }
.matrix-pending-heading, .matrix-pending { background: #fffaf0; }
.matrix-cost-heading, .matrix-cost { background: #f4faf7; }
.matrix-cost, .matrix-process-cost { color: var(--erp-text); font-size: var(--erp-font-size-caption); font-weight: 700; }
.matrix-comments { min-width: 160px; max-width: 320px; color: var(--erp-text); white-space: pre-wrap; vertical-align: top; }
.matrix-pending { min-width: 76px; color: #765b20; font-size: var(--erp-font-size-caption); font-weight: 750; }
.matrix-stage-label span { display: inline-flex; min-width: 68px; color: var(--erp-text-muted); font-size: var(--erp-font-size-min); font-weight: 750; }
.matrix-stage--pending td { background: #fffaf0; }
.matrix-stage--received .matrix-stage-label span,
.matrix-stage--delivered .matrix-stage-label span { color: var(--erp-success-text); }
.matrix-total { color: var(--erp-text); font-weight: 800; }
.work-order-item-matrix__footer :is(th, td) { color: var(--erp-text); font-weight: 800; background: var(--erp-accent-soft); }
.work-order-item-matrix__footer th { text-align: left; vertical-align: top; }
.work-order-matrix-empty { min-height: 130px; }
.work-order-matrix-empty div { display: grid; justify-items: center; gap: 6px; }
@media (max-width: 620px) {
	.work-order-matrix-empty { min-height: 78px; padding: 12px; }
	.work-order-matrix-empty div { grid-template-columns: auto 1fr; align-items: center; justify-items: start; column-gap: 9px; }
	.work-order-matrix-empty i { grid-row: 1 / span 2; }
	.work-order-matrix-empty span { text-align: left; }
}
@media (max-width: 640px) { .work-order-item-group__header { flex-wrap: wrap; gap: 6px 10px; } }
</style>

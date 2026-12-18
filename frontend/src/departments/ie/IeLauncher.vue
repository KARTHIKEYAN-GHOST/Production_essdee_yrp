<template>
	<IeWorkspaceShell v-if="!reportCards" v-slot="{ capabilities }" title="IE">
		<header class="ie-header">
			<div class="ie-header__lead">
				<InlinePageNavigation />
				<div>
					<p class="ie-header__eyebrow">Industrial Engineering · Sewing</p>
					<h1>IE Command Center</h1>
					<p class="ie-header__sub">
						Operation Bulletins, daily line allocation, dynamic hourly tracking, downtime logging, and 10 live Sewing analytics reports.
					</p>
				</div>
			</div>
			<div v-if="capabilities?.can_configure_workstations" class="ie-header__actions">
				<button type="button" class="ie-btn ie-btn--soft" @click="openWsModal">
					<i class="pi pi-sliders-h"></i>
					Workstation HR Setup
				</button>
			</div>
		</header>

		<div v-if="visibleCards(capabilities).length" class="ie-card-grid">
			<RouterLink
				v-for="card in visibleCards(capabilities)"
				:key="card.key"
				:to="card.to"
				class="ie-launcher-card"
			>
				<div class="ie-launcher-card__top">
					<span class="ie-launcher-card__icon">
						<i :class="card.icon"></i>
					</span>
					<span v-if="capabilities?.counts?.[card.key] !== undefined" class="ie-badge ie-badge--accent">
						{{ capabilities.counts[card.key] }} {{ card.countLabel }}
					</span>
				</div>
				<h3>{{ card.label }}</h3>
				<p>{{ card.description }}</p>
				<span class="ie-launcher-card__cta">
					Open workspace <i class="pi pi-arrow-right"></i>
				</span>
			</RouterLink>
		</div>
		<div v-else class="ie-alert ie-alert--warn">
			You do not have permission to open any Sewing IE workspaces. Contact your System Manager for IE User / IE Manager access.
		</div>

		<!-- Workstation HR Mapping Modal -->
		<div v-if="wsModalOpen" class="ie-modal-backdrop" @click.self="wsModalOpen = false">
			<div class="ie-modal ie-modal--lg">
				<div class="ie-modal__head">
					<div>
						<h3>Workstation HR Mapping (Live HRMS Options)</h3>
						<p style="margin:2px 0 0;font-size:12px;color:var(--erp-text-muted);">
							Options fetched live from HRMS and stored into YRP Work Station Data fields.
						</p>
					</div>
					<button type="button" class="ie-btn ie-btn--sm" @click="wsModalOpen = false">Close</button>
				</div>
				<div class="ie-modal__body">
					<div v-if="wsError" class="ie-alert ie-alert--danger">{{ wsError }}</div>
					<div v-if="wsLoading" class="ie-empty">Loading Stitching Work Stations &amp; HRMS options...</div>
					<div v-else class="ie-table-scroll">
						<table class="ie-table">
							<thead>
								<tr>
									<th>Work Station</th>
									<th>Sewing Unit</th>
									<th style="min-width:165px;">HR Branch</th>
									<th style="min-width:165px;">HR Department</th>
									<th style="min-width:190px;">Supervisor (HRMS)</th>
									<th class="num">Shift Hrs</th>
									<th class="num">Plan Eff %</th>
									<th></th>
								</tr>
							</thead>
							<tbody>
								<tr v-for="ws in wsRows" :key="ws.name">
									<td><strong>{{ ws.name }}</strong></td>
									<td>{{ ws.warehouse || '-' }}</td>
									<td>
										<IeSearchSelect v-model="ws.hr_branch" :options="hrOptions.branches" placeholder="Select branch" show-clear compact />
									</td>
									<td>
										<IeSearchSelect v-model="ws.hr_department" :options="hrOptions.departments" placeholder="Select dept" show-clear compact />
									</td>
									<td>
										<IeSearchSelect v-model="ws.supervisor" :options="supervisorOptions" placeholder="Select supervisor" show-clear compact />
									</td>
									<td class="num">
										<input v-model.number="ws.standard_shift_hours" type="number" step="0.5" min="1" class="ie-cell-input ie-cell-input--num" />
									</td>
									<td class="num">
										<input v-model.number="ws.default_plan_eff_percent" type="number" step="1" min="1" max="150" class="ie-cell-input ie-cell-input--num" />
									</td>
									<td>
										<button type="button" class="ie-btn ie-btn--primary ie-btn--sm" :disabled="savingWs === ws.name" @click="saveWs(ws)">
											{{ savingWs === ws.name ? 'Saving...' : 'Save' }}
										</button>
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</div>
		</div>

	</IeWorkspaceShell>
</template>

<script setup>
import { useToast } from "primevue/usetoast"
import { computed, inject, ref } from "vue"
import { RouterLink } from "vue-router"

import {
	getHrWorkstationOptions,
	getIeReferenceOptions,
	updateWorkstationIeConfig,
} from "../../api/ie.js"
import InlinePageNavigation from "../../components/navigation/InlinePageNavigation.vue"
import { workspaceCardsSinkKey } from "../../components/navigation/moduleSidebar.js"
import { IE_WORKSPACES } from "../launcherCards.js"
import IeSearchSelect from "./IeSearchSelect.vue"
import IeWorkspaceShell from "./IeWorkspaceShell.vue"

const COUNT_LABELS = {
	ob: "active OBs",
	line_allocation: "days logged",
	hourly: "details",
	npt: "incidents",
	reports: "reports",
}

const cards = IE_WORKSPACES.map((c) => ({ ...c, countLabel: COUNT_LABELS[c.key] || "" }))
const reportCards = inject(workspaceCardsSinkKey, null)
if (reportCards) reportCards(cards)

const primeToast = useToast()
const wsModalOpen = ref(false)
const wsLoading = ref(false)
const wsError = ref("")
const wsRows = ref([])
const hrOptions = ref({ branches: [], departments: [], supervisors: [] })
const savingWs = ref("")

function visibleCards(capabilities) {
	const sections = capabilities?.sections || {}
	return cards.filter((card) => sections[card.key]?.can_read)
}

const supervisorOptions = computed(() =>
	(hrOptions.value.supervisors || []).map((s) => ({
		value: s.employee_name,
		label: s.designation ? `${s.employee_name} (${s.designation})` : s.employee_name,
	}))
)

function showToast(msg, severity = "success") {
	primeToast.add({ severity, summary: msg, life: 2600 })
}

async function openWsModal() {
	wsModalOpen.value = true
	wsLoading.value = true
	wsError.value = ""
	try {
		const [refs, hr] = await Promise.all([getIeReferenceOptions(), getHrWorkstationOptions()])
		hrOptions.value = hr || { branches: [], departments: [], supervisors: [] }
		wsRows.value = (refs?.workstations || []).map((w) => ({
			...w,
			hr_branch: w.hr_branch || "",
			hr_department: w.hr_department || "",
			supervisor: w.supervisor || "",
			standard_shift_hours: Number(w.standard_shift_hours || 8),
			default_plan_eff_percent: Number(w.default_plan_eff_percent || 65),
		}))
	} catch (e) {
		wsError.value = e?.message || "Failed to load HR options."
	} finally {
		wsLoading.value = false
	}
}

async function saveWs(ws) {
	savingWs.value = ws.name
	try {
		await updateWorkstationIeConfig({
			work_station: ws.name,
			hr_branch: ws.hr_branch,
			hr_department: ws.hr_department,
			supervisor: ws.supervisor,
			standard_shift_hours: ws.standard_shift_hours,
			default_plan_eff_percent: ws.default_plan_eff_percent,
		})
		showToast(`Saved HR mapping for ${ws.name}`)
	} catch (e) {
		wsError.value = e?.message || "Save failed"
	} finally {
		savingWs.value = ""
	}
}
</script>

<style scoped>
.ie-card-grid {
	display: grid;
	grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
	gap: 14px;
}

.ie-launcher-card {
	display: flex;
	flex-direction: column;
	gap: 10px;
	padding: 18px 20px;
	background: var(--erp-surface);
	border: 1px solid var(--erp-border);
	border-radius: 12px;
	text-decoration: none;
	color: inherit;
	box-shadow: var(--erp-shadow-xs);
	transition: transform 160ms ease, border-color 160ms ease, box-shadow 160ms ease;
}

.ie-launcher-card:hover {
	transform: translateY(-2px);
	border-color: var(--erp-accent-300);
	box-shadow: var(--erp-shadow-card);
}

.ie-launcher-card__top {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
}

.ie-launcher-card__icon {
	width: 38px;
	height: 38px;
	border-radius: 10px;
	background: var(--erp-accent-soft);
	color: var(--erp-accent);
	display: inline-flex;
	align-items: center;
	justify-content: center;
	font-size: 17px;
}

.ie-launcher-card h3 {
	margin: 2px 0 0;
	font-size: 16px;
	font-weight: 700;
	color: var(--erp-text);
}

.ie-launcher-card p {
	margin: 0;
	font-size: 13px;
	line-height: 1.48;
	color: var(--erp-text-muted);
	flex: 1;
}

.ie-launcher-card__cta {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	font-size: 12.5px;
	font-weight: 600;
	color: var(--erp-accent-ink);
	margin-top: 4px;
}
</style>

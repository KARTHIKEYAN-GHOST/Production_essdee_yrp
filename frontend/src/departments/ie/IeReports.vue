<template>
	<IeWorkspaceShell v-slot="{ capabilities }" title="IE Reports" section="reports">
		<ReportWorkspace
			:reports="permittedTabs(capabilities)"
			label="IE reports"
			query-key="tab"
			storage-key="ie"
			v-slot="{ report }"
		>
			<div class="ie-report-pane">
				<header class="ie-header">
					<div class="ie-header__lead">
						<InlinePageNavigation />
						<div>
							<p class="ie-header__eyebrow">IE · {{ report.group }}</p>
							<h1>{{ report.label }}</h1>
							<p class="ie-header__sub">{{ report.desc }}</p>
						</div>
					</div>
					<div class="ie-header__actions">
						<button type="button" class="ie-btn" @click="exportCsv" :disabled="!data">
							<i class="pi pi-download"></i> Export CSV
						</button>
						<button type="button" class="ie-btn ie-btn--primary" @click="loadReport" :disabled="loading">
							<i class="pi pi-refresh"></i> {{ loading ? 'Loading...' : 'Refresh' }}
						</button>
					</div>
				</header>

				<!-- Collapsible Filters Section -->
				<div class="ie-filter-card" :class="{ 'ie-filter-card--open': filtersOpen }">
					<div
						class="ie-filter-card__head"
						role="button"
						tabindex="0"
						:aria-expanded="filtersOpen"
						@click="filtersOpen = !filtersOpen"
						@keydown.enter.prevent="filtersOpen = !filtersOpen"
						@keydown.space.prevent="filtersOpen = !filtersOpen"
					>
						<div class="ie-filter-card__left">
							<span class="ie-filter-card__title">
								<i class="pi pi-filter"></i>
								Filters
							</span>
							<span class="ie-badge ie-badge--accent">
								{{ fmtDate(filters.from_date) }} → {{ fmtDate(filters.to_date) }}
							</span>
							<span v-for="chip in activeFilterChips" :key="chip.label" class="ie-badge ie-badge--info">
								{{ chip.label }}: {{ chip.value }}
							</span>
						</div>
						<div class="ie-filter-card__right">
							<button
								v-if="activeFilterChips.length"
								type="button"
								class="ie-btn ie-btn--sm"
								@click.stop="clearExtraFilters"
							>
								Clear
							</button>
							<span>{{ filtersOpen ? 'Hide Filters' : 'Show Filters' }}</span>
							<i :class="filtersOpen ? 'pi pi-chevron-up' : 'pi pi-chevron-down'"></i>
						</div>
					</div>

					<div v-show="filtersOpen" class="ie-filter-card__body">
						<div class="ie-preset-group">
							<span style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:var(--erp-text-muted);margin-right:2px;">Period:</span>
							<button
								v-for="p in DATE_PRESETS"
								:key="p.key"
								type="button"
								class="ie-preset-btn"
								:class="{ 'ie-preset-btn--active': activePreset === p.key }"
								@click="applyDatePreset(p.key)"
							>
								{{ p.label }}
							</button>
						</div>

						<div class="ie-filter-grid">
							<div class="ie-field" style="min-width:165px;">
								<DateField v-model="filters.from_date" label="From Date" @update:model-value="activePreset = ''; loadReport()" />
							</div>
							<div class="ie-field" style="min-width:165px;">
								<DateField v-model="filters.to_date" label="To Date" @update:model-value="activePreset = ''; loadReport()" />
							</div>
							<div class="ie-field" style="min-width:205px;">
								<LinkField
									v-model="filters.supplier"
									doctype="Supplier"
									label="Sewing Unit"
									placeholder="All Units"
									:filters="{ is_company_location: 1 }"
									:show-open-button="false"
									show-clear
									@update:model-value="loadReport"
								/>
							</div>
							<div class="ie-field" style="min-width:190px;">
								<LinkField
									v-model="filters.work_station"
									doctype="YRP Work Station"
									label="Workstation / Line"
									placeholder="All Lines"
									:filters="{ process_name: 'Stitching', disabled: 0 }"
									:show-open-button="false"
									show-clear
									@update:model-value="loadReport"
								/>
							</div>
							<div class="ie-field" style="min-width:175px;">
								<LinkField
									v-model="filters.lot"
									doctype="SD YRP Lot"
									label="Lot"
									placeholder="All Lots"
									:filters="{ item: ['is', 'set'] }"
									:show-open-button="false"
									show-clear
									@update:model-value="loadReport"
								/>
							</div>
							<div class="ie-field" style="min-width:175px;">
								<LinkField
									v-model="filters.item"
									doctype="Item"
									label="Style / Item"
									placeholder="All Styles"
									:filters="{ item_group: 'Products', disabled: 0 }"
									:show-open-button="false"
									show-clear
									@update:model-value="loadReport"
								/>
							</div>
							<div v-if="showSourceFilter" class="ie-field" style="min-width:175px;">
								<IeSearchSelect
									v-model="filters.source"
									:options="SOURCE_OPTIONS"
									label="Data Source"
									:filter="false"
									@change="loadReport"
								/>
							</div>
							<div v-if="activeKey === 'operator_performance' || activeKey === 'checker_performance'" class="ie-field">
								<label>Employee Search</label>
								<input v-model="filters.employee" class="ie-input" placeholder="Name or ID..." @change="loadReport" />
							</div>
							<div v-if="activeKey === 'operator_performance'" class="ie-field" style="min-width:190px;">
								<LinkField
									v-model="filters.operation"
									doctype="SD YRP Sewing Operation"
									label="Operation"
									placeholder="All Operations"
									:show-open-button="false"
									show-clear
									@update:model-value="loadReport"
								/>
							</div>
						</div>
					</div>
				</div>

		<div v-if="errorMsg" class="ie-alert ie-alert--danger">{{ errorMsg }}</div>
		<div v-if="loading" class="ie-empty">Computing {{ currentTabMeta.label }}...</div>

		<!-- Status Filter Strip (Daily Cadre) + Traffic-Light Legend -->
		<div v-if="!loading && data && activeKey === 'daily_cadre'" class="ie-preset-bar">
			<div class="ie-preset-group">
				<span style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:var(--erp-text-muted);margin-right:2px;">Status:</span>
				<button type="button" class="ie-preset-btn" :class="{ 'ie-preset-btn--active': statusFilter === 'all' }" @click="statusFilter = 'all'">All ({{ data.rows.length }})</button>
				<button type="button" class="ie-preset-btn ie-preset-btn--good" :class="{ 'ie-preset-btn--active': statusFilter === 'good' }" @click="statusFilter = 'good'">On Target ({{ dailyStatusCounts.good }})</button>
				<button type="button" class="ie-preset-btn ie-preset-btn--warn" :class="{ 'ie-preset-btn--active': statusFilter === 'warn' }" @click="statusFilter = 'warn'">Watch ({{ dailyStatusCounts.warn }})</button>
				<button type="button" class="ie-preset-btn ie-preset-btn--bad" :class="{ 'ie-preset-btn--active': statusFilter === 'bad' }" @click="statusFilter = 'bad'">Action ({{ dailyStatusCounts.bad }})</button>
			</div>
		</div>

		<div v-if="!loading && data" class="ie-legend">
			<span class="ie-legend__item"><span class="ie-dot ie-dot--good"></span> On Target / Profit (Eff &ge; 65% · NPT &le; 1% · AQL &ge; 95%)</span>
			<span class="ie-legend__item"><span class="ie-dot ie-dot--warn"></span> Watch (Eff 50–64% · NPT 1–2.5% · AQL 90–94%)</span>
			<span class="ie-legend__item"><span class="ie-dot ie-dot--bad"></span> Action Needed / Loss (Eff &lt; 50% · Over Budget · High NPT / Idle)</span>
		</div>

		<!-- ==================== 1. DAILY SEWING CADRE ==================== -->
		<template v-if="!loading && data && activeKey === 'daily_cadre'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi ie-kpi--accent">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Line Output</div>
						<span class="ie-badge ie-badge--accent">{{ data.summary.pcs_per_head }} /md</span>
					</div>
					<div class="ie-kpi__value">{{ fmtInt(data.summary.total_output) }} pcs</div>
					<div class="ie-kpi__sub">Checking: {{ fmtInt(data.summary.total_checking_output) }} pcs</div>
				</div>
				<div class="ie-kpi" :class="effKpiCls(data.summary.gross_eff_percent)">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Gross / Net Efficiency</div>
						<span class="ie-badge" :class="effCls(data.summary.gross_eff_percent)">{{ effStatus(data.summary.gross_eff_percent) }}</span>
					</div>
					<div class="ie-kpi__value">{{ data.summary.gross_eff_percent }}% / {{ data.summary.net_eff_percent }}%</div>
					<div class="ie-kpi__sub">NPT {{ data.summary.npt_percent }}% ({{ fmtInt(data.summary.total_npt_mins) }}m lost)</div>
				</div>
				<div class="ie-kpi" :class="data.summary.zero_rate_mandays > 0 ? 'ie-kpi--warn' : 'ie-kpi--info'">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Mandays (Rated / ₹0)</div>
						<span v-if="data.summary.zero_rate_mandays > 0" class="ie-badge ie-badge--warn">₹0 Rate Alert</span>
					</div>
					<div class="ie-kpi__value">{{ data.summary.rated_mandays }} / {{ data.summary.zero_rate_mandays }}</div>
					<div class="ie-kpi__sub">Total {{ data.summary.total_mandays }} md · OH ₹{{ data.cost_settings.overhead_per_manday }}/md</div>
				</div>
				<div class="ie-kpi" :class="costKpiCls(data.summary.cost_per_pc_with_oh, data.summary.avg_budget_per_pc)">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Cost/Pc (w/o · w/ OH)</div>
						<span
							v-if="Number(data.summary.cost_per_pc_with_oh) > 0 && Number(data.summary.avg_budget_per_pc) > 0"
							class="ie-badge"
							:class="costBadgeCls(data.summary.cost_per_pc_with_oh, data.summary.avg_budget_per_pc)"
						>
							{{ Number(data.summary.cost_per_pc_with_oh) <= Number(data.summary.avg_budget_per_pc) ? 'Under Budget' : 'Over Budget' }}
						</span>
					</div>
					<div class="ie-kpi__value">₹{{ data.summary.cost_per_pc_wo_oh }} · ₹{{ data.summary.cost_per_pc_with_oh }}</div>
					<div class="ie-kpi__sub">Budget ₹{{ data.summary.avg_budget_per_pc }}/pc</div>
				</div>
				<div class="ie-kpi" :class="data.summary.total_pnl >= 0 ? 'ie-kpi--success' : 'ie-kpi--danger'">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Net P&amp;L vs Budget</div>
						<span class="ie-badge" :class="data.summary.total_pnl >= 0 ? 'ie-badge--success' : 'ie-badge--danger'">
							{{ data.summary.total_pnl >= 0 ? 'Profit' : 'Loss' }}
						</span>
					</div>
					<div class="ie-kpi__value">{{ fmtSignedCur(data.summary.total_pnl) }}</div>
					<div class="ie-kpi__sub">Wages {{ fmtCur(data.summary.total_wages) }} + OH {{ fmtCur(data.summary.total_overhead) }}</div>
				</div>
			</div>

			<!-- Visual Trend & Health Charts -->
			<IeReportVisuals report-key="daily_cadre" :data="data" />

			<!-- HR Action Alert Strip -->
			<div v-if="data.zero_rate_exceptions.length || data.absent_exceptions.length" class="ie-alert ie-alert--warn">
				<div>
					<strong>HR Action Required:</strong>
					<span v-if="data.zero_rate_exceptions.length"> {{ data.zero_rate_exceptions.length }} worker-day(s) have ₹0 HR Shift Rate (excluded from wage rate, split below).</span>
					<span v-if="data.absent_exceptions.length"> {{ data.absent_exceptions.length }} allocated worker-day(s) marked Absent / Missed Punch in HR (split below).</span>
				</div>
			</div>

			<div class="ie-panel">
				<div class="ie-panel__head">
					<h2>Daily Sewing Cadre Breakdown ({{ filteredDailyRows.length }} rows)</h2>
				</div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr>
								<th>Date</th>
								<th>Line</th>
								<th>Supervisor</th>
								<th>Style / Lot</th>
								<th>Src</th>
								<th class="num">MD (R/0)</th>
								<th class="num">Output</th>
								<th class="num">SAM</th>
								<th class="num">Gross %</th>
								<th class="num">NPT %</th>
								<th class="num">Net %</th>
								<th class="num">Wages</th>
								<th class="num">Cost/Pc</th>
								<th class="num">Budget</th>
								<th class="num">P&amp;L</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="!filteredDailyRows.length">
								<td colspan="15" class="ie-empty">No Daily Cadre rows match the current filters.</td>
							</tr>
							<tr v-for="(r, i) in filteredDailyRows" :key="i" :class="cadreRowCls(r)">
								<td style="white-space:nowrap;">{{ fmtDate(r.date) }}</td>
								<td><strong>{{ r.work_station }}</strong></td>
								<td>{{ r.supervisor || '-' }}</td>
								<td><strong>{{ r.item }}</strong><br /><small style="color:var(--erp-text-muted);">{{ r.lot || r.work_order || '' }}</small></td>
								<td><span class="ie-badge" :class="r.data_source === 'IE Hourly' ? 'ie-badge--info' : 'ie-badge--accent'">{{ r.data_source }}</span></td>
								<td class="num">{{ r.rated_mandays }}<span v-if="r.zero_rate_mandays" style="color:var(--erp-danger);font-weight:700;"> / {{ r.zero_rate_mandays }}</span></td>
								<td class="num"><strong>{{ fmtInt(r.output) }}</strong></td>
								<td class="num">{{ Number(r.sam || 0).toFixed(2) }}</td>
								<td class="num">
									<div class="ie-meter-cell">
										<span class="ie-badge" :class="effCls(r.gross_eff_percent)">{{ r.gross_eff_percent }}%</span>
										<div class="ie-meter"><div class="ie-meter__fill" :class="effMeterCls(r.gross_eff_percent)" :style="{ width: meterWidth(r.gross_eff_percent) }"></div></div>
									</div>
								</td>
								<td class="num" :class="nptCellCls(r.npt_percent)">{{ r.npt_percent }}%</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.net_eff_percent)">{{ r.net_eff_percent }}%</span></td>
								<td class="num">{{ fmtCur(r.wages) }}</td>
								<td class="num" :class="costCellCls(r.cost_per_pc_with_oh, r.budget_cost)">₹{{ r.cost_per_pc_with_oh }}</td>
								<td class="num">₹{{ Number(r.budget_cost || 0).toFixed(2) }}</td>
								<td class="num">
									<span class="ie-pnl-chip" :class="r.pnl >= 0 ? 'ie-pnl-chip--pos' : 'ie-pnl-chip--neg'">
										{{ fmtSignedCur(r.pnl) }}
									</span>
								</td>
							</tr>
						</tbody>
						<tfoot v-if="filteredDailyRows.length">
							<tr>
								<td colspan="5">Grand Total ({{ filteredDailyRows.length }} rows)</td>
								<td class="num">{{ filteredDailySummary.rated_mandays }} / {{ filteredDailySummary.zero_rate_mandays }}</td>
								<td class="num">{{ fmtInt(filteredDailySummary.total_output) }}</td>
								<td class="num">-</td>
								<td class="num">{{ filteredDailySummary.gross_eff_percent }}%</td>
								<td class="num">{{ filteredDailySummary.npt_percent }}%</td>
								<td class="num">{{ filteredDailySummary.net_eff_percent }}%</td>
								<td class="num">{{ fmtCur(filteredDailySummary.total_wages) }}</td>
								<td class="num">₹{{ filteredDailySummary.cost_per_pc_with_oh }}</td>
								<td class="num">₹{{ filteredDailySummary.avg_budget_per_pc }}</td>
								<td class="num">
									<span class="ie-pnl-chip" :class="filteredDailySummary.total_pnl >= 0 ? 'ie-pnl-chip--pos' : 'ie-pnl-chip--neg'">
										{{ fmtSignedCur(filteredDailySummary.total_pnl) }}
									</span>
								</td>
							</tr>
						</tfoot>
					</table>
				</div>
			</div>

			<!-- Split Exception Tables -->
			<div v-if="data.zero_rate_exceptions.length" class="ie-panel">
				<div class="ie-panel__head">
					<h3 style="color:var(--erp-danger);">Zero Shift-Rate Workers — HR Action Required ({{ data.zero_rate_exceptions.length }})</h3>
				</div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr><th>Date</th><th>Employee</th><th>Role</th><th>Agent</th><th>Line(s)</th><th class="num">Mandays</th><th>Action Needed</th></tr>
						</thead>
						<tbody>
							<tr v-for="(z, idx) in data.zero_rate_exceptions" :key="idx" class="ie-row--bad">
								<td style="white-space:nowrap;">{{ fmtDate(z.date) }}</td>
								<td><strong>{{ z.employee_name }}</strong> ({{ z.employee }})</td>
								<td>{{ z.designation }}</td>
								<td>{{ z.manpower_agent }}</td>
								<td>{{ z.work_stations }}</td>
								<td class="num">{{ z.mandays }}</td>
								<td><span class="ie-badge ie-badge--danger">{{ z.reason }}</span></td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>

			<div v-if="data.absent_exceptions.length" class="ie-panel">
				<div class="ie-panel__head">
					<h3 style="color:var(--erp-attention-text);">Allocated on Floor / Absent in HR — Missed Punch Audit ({{ data.absent_exceptions.length }})</h3>
				</div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr><th>Date</th><th>Employee</th><th>Role</th><th>Agent</th><th>Allocated Line(s)</th><th>HR Status</th></tr>
						</thead>
						<tbody>
							<tr v-for="(a, idx) in data.absent_exceptions" :key="idx" class="ie-row--warn">
								<td style="white-space:nowrap;">{{ fmtDate(a.date) }}</td>
								<td><strong>{{ a.employee_name }}</strong> ({{ a.employee }})</td>
								<td>{{ a.designation }}</td>
								<td>{{ a.manpower_agent }}</td>
								<td>{{ a.work_stations }}</td>
								<td><span class="ie-badge ie-badge--warn">{{ a.reason }}</span></td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 2. WEEKLY DASHBOARD (WoW) ==================== -->
		<template v-else-if="!loading && data && activeKey === 'weekly_dashboard'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi ie-kpi--info">
					<div class="ie-kpi__label">Prev Week ({{ fmtDateRange(data.periods.prev_week) }})</div>
					<div class="ie-kpi__value">{{ fmtInt(data.prev_summary.output) }} pcs</div>
					<div class="ie-kpi__sub">Eff {{ data.prev_summary.gross_eff }}% · Cost ₹{{ data.prev_summary.cost_per_pc }}</div>
				</div>
				<div class="ie-kpi ie-kpi--accent">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Current Week ({{ fmtDateRange(data.periods.curr_week) }})</div>
						<span class="ie-delta" :class="deltaCls(data.curr_summary.output - data.prev_summary.output)">
							{{ deltaArrow(data.curr_summary.output - data.prev_summary.output) }} {{ fmtSignedInt(data.curr_summary.output - data.prev_summary.output) }}
						</span>
					</div>
					<div class="ie-kpi__value">{{ fmtInt(data.curr_summary.output) }} pcs</div>
					<div class="ie-kpi__sub">Eff {{ data.curr_summary.gross_eff }}% · Cost ₹{{ data.curr_summary.cost_per_pc }}</div>
				</div>
				<div class="ie-kpi" :class="data.curr_summary.gross_eff >= data.prev_summary.gross_eff ? 'ie-kpi--success' : 'ie-kpi--danger'">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">WoW Efficiency Delta</div>
						<span class="ie-badge" :class="data.curr_summary.gross_eff >= data.prev_summary.gross_eff ? 'ie-badge--success' : 'ie-badge--danger'">
							{{ data.curr_summary.gross_eff >= data.prev_summary.gross_eff ? 'Improved' : 'Dropped' }}
						</span>
					</div>
					<div class="ie-kpi__value">{{ deltaArrow(data.curr_summary.gross_eff - data.prev_summary.gross_eff) }} {{ (data.curr_summary.gross_eff - data.prev_summary.gross_eff).toFixed(1) }}%</div>
					<div class="ie-kpi__sub">Current NPT: {{ data.curr_summary.npt_pct }}%</div>
				</div>
				<div class="ie-kpi" :class="data.curr_summary.pnl >= 0 ? 'ie-kpi--success' : 'ie-kpi--danger'">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Current Week P&amp;L</div>
						<span class="ie-badge" :class="data.curr_summary.pnl >= 0 ? 'ie-badge--success' : 'ie-badge--danger'">
							{{ data.curr_summary.pnl >= 0 ? 'Profit' : 'Loss' }}
						</span>
					</div>
					<div class="ie-kpi__value">{{ fmtSignedCur(data.curr_summary.pnl) }}</div>
					<div class="ie-kpi__sub">Prev Week {{ fmtSignedCur(data.prev_summary.pnl) }}</div>
				</div>
			</div>

			<IeReportVisuals report-key="weekly_dashboard" :data="data" />

			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Week-over-Week by Sewing Line</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr>
								<th>Workstation / Line</th>
								<th class="num">Prev Out</th><th class="num">Curr Out</th><th class="num">Out Δ</th>
								<th class="num">Prev Eff%</th><th class="num">Curr Eff%</th><th class="num">Eff Δ</th>
								<th class="num">Prev Cost/Pc</th><th class="num">Curr Cost/Pc</th><th class="num">Budget</th>
								<th class="num">Curr P&amp;L</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="!data.by_line.length">
								<td colspan="11" class="ie-empty">No Weekly line data in this date range.</td>
							</tr>
							<tr v-for="r in data.by_line" :key="r.label" :class="effRowCls(r.curr_eff, r.curr_pnl)">
								<td><strong>{{ r.label }}</strong></td>
								<td class="num">{{ fmtInt(r.prev_output) }}</td>
								<td class="num"><strong>{{ fmtInt(r.curr_output) }}</strong></td>
								<td class="num">
									<span class="ie-delta" :class="deltaCls(r.output_delta)">
										{{ deltaArrow(r.output_delta) }} {{ fmtSignedInt(r.output_delta) }}
									</span>
								</td>
								<td class="num">{{ r.prev_eff }}%</td>
								<td class="num">
									<div class="ie-meter-cell">
										<span class="ie-badge" :class="effCls(r.curr_eff)">{{ r.curr_eff }}%</span>
										<div class="ie-meter"><div class="ie-meter__fill" :class="effMeterCls(r.curr_eff)" :style="{ width: meterWidth(r.curr_eff) }"></div></div>
									</div>
								</td>
								<td class="num">
									<span class="ie-delta" :class="deltaCls(r.eff_delta)">
										{{ deltaArrow(r.eff_delta) }} {{ r.eff_delta >= 0 ? '+' : '' }}{{ r.eff_delta }}%
									</span>
								</td>
								<td class="num">₹{{ r.prev_cost_pc }}</td>
								<td class="num" :class="costCellCls(r.curr_cost_pc, r.curr_budget_pc)">₹{{ r.curr_cost_pc }}</td>
								<td class="num">₹{{ r.curr_budget_pc }}</td>
								<td class="num">
									<span class="ie-pnl-chip" :class="r.curr_pnl >= 0 ? 'ie-pnl-chip--pos' : 'ie-pnl-chip--neg'">
										{{ fmtSignedCur(r.curr_pnl) }}
									</span>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>

			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Week-over-Week by Style / Item</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr>
								<th>Style / Item</th>
								<th class="num">Prev Out</th><th class="num">Curr Out</th><th class="num">Out Δ</th>
								<th class="num">Prev Eff%</th><th class="num">Curr Eff%</th>
								<th class="num">Curr Cost/Pc</th><th class="num">Budget</th><th class="num">Curr P&amp;L</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="!data.by_style.length">
								<td colspan="9" class="ie-empty">No Weekly style data in this date range.</td>
							</tr>
							<tr v-for="r in data.by_style" :key="r.label" :class="effRowCls(r.curr_eff, r.curr_pnl)">
								<td><strong>{{ r.label }}</strong></td>
								<td class="num">{{ fmtInt(r.prev_output) }}</td>
								<td class="num"><strong>{{ fmtInt(r.curr_output) }}</strong></td>
								<td class="num">
									<span class="ie-delta" :class="deltaCls(r.output_delta)">
										{{ deltaArrow(r.output_delta) }} {{ fmtSignedInt(r.output_delta) }}
									</span>
								</td>
								<td class="num">{{ r.prev_eff }}%</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.curr_eff)">{{ r.curr_eff }}%</span></td>
								<td class="num" :class="costCellCls(r.curr_cost_pc, r.curr_budget_pc)">₹{{ r.curr_cost_pc }}</td>
								<td class="num">₹{{ r.curr_budget_pc }}</td>
								<td class="num">
									<span class="ie-pnl-chip" :class="r.curr_pnl >= 0 ? 'ie-pnl-chip--pos' : 'ie-pnl-chip--neg'">
										{{ fmtSignedCur(r.curr_pnl) }}
									</span>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 3. WO TARGET VS ACTUAL ==================== -->
		<template v-else-if="!loading && data && activeKey === 'wo_target_vs_actual'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi ie-kpi--info"><div class="ie-kpi__label">Stitching WOs</div><div class="ie-kpi__value">{{ data.summary.total_wos }}</div></div>
				<div class="ie-kpi"><div class="ie-kpi__label">Planned Qty</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_planned) }} pcs</div></div>
				<div class="ie-kpi ie-kpi--accent"><div class="ie-kpi__label">Actual Output</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_actual) }} pcs</div></div>
				<div class="ie-kpi ie-kpi--warn"><div class="ie-kpi__label">Pending Qty</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_pending) }} pcs</div></div>
				<div class="ie-kpi" :class="data.summary.total_pnl >= 0 ? 'ie-kpi--success' : 'ie-kpi--danger'">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Net P&amp;L</div>
						<span class="ie-badge" :class="data.summary.total_pnl >= 0 ? 'ie-badge--success' : 'ie-badge--danger'">{{ data.summary.total_pnl >= 0 ? 'Profit' : 'Loss' }}</span>
					</div>
					<div class="ie-kpi__value">{{ fmtSignedCur(data.summary.total_pnl) }}</div>
				</div>
			</div>
			<IeReportVisuals report-key="wo_target_vs_actual" :data="data" />
			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Stitching Work Order Target vs Actual</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr>
								<th>Work Order</th><th>Unit</th><th>Lot</th><th>Style</th><th>Lines</th>
								<th class="num">Planned</th><th class="num">Actual</th><th class="num">Pending</th>
								<th class="num">Done %</th><th class="num">Eff %</th><th class="num">Cost/Pc</th><th class="num">Budget</th><th class="num">P&amp;L</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="!data.rows.length">
								<td colspan="13" class="ie-empty">No Stitching Work Orders match the current filters.</td>
							</tr>
							<tr v-for="r in data.rows" :key="r.work_order" :class="r.actual_output > 0 ? effRowCls(r.gross_eff, r.pnl) : ''">
								<td><strong>{{ r.work_order }}</strong></td>
								<td>{{ r.supplier }}</td>
								<td><strong>{{ r.lot }}</strong></td>
								<td>{{ r.item }}</td>
								<td>{{ r.lines }}</td>
								<td class="num">{{ fmtInt(r.planned_qty) }}</td>
								<td class="num"><strong>{{ fmtInt(r.actual_output) }}</strong></td>
								<td class="num">{{ fmtInt(r.pending_qty) }}</td>
								<td class="num">
									<div class="ie-meter-cell">
										<span class="ie-badge" :class="r.completion_pct >= 80 ? 'ie-badge--success' : (r.completion_pct >= 40 ? 'ie-badge--warn' : 'ie-badge--info')">{{ r.completion_pct }}%</span>
										<div class="ie-meter"><div class="ie-meter__fill" :class="r.completion_pct >= 80 ? 'ie-meter__fill--good' : (r.completion_pct >= 40 ? 'ie-meter__fill--warn' : 'ie-meter__fill--info')" :style="{ width: meterWidth(r.completion_pct) }"></div></div>
									</div>
								</td>
								<td class="num"><span v-if="r.actual_output > 0" class="ie-badge" :class="effCls(r.gross_eff)">{{ r.gross_eff }}%</span><span v-else>-</span></td>
								<td class="num" :class="r.actual_output > 0 ? costCellCls(r.cost_per_pc, r.budget_per_pc) : ''">₹{{ r.cost_per_pc }}</td>
								<td class="num">₹{{ r.budget_per_pc }}</td>
								<td class="num">
									<span v-if="r.actual_output > 0" class="ie-pnl-chip" :class="r.pnl >= 0 ? 'ie-pnl-chip--pos' : 'ie-pnl-chip--neg'">{{ fmtSignedCur(r.pnl) }}</span>
									<span v-else style="color:var(--erp-text-muted);">-</span>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 4. MONTHLY SEWING SUMMARY ==================== -->
		<template v-else-if="!loading && data && activeKey === 'monthly_summary'">
			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Overall Monthly Totals</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr><th>Month</th><th class="num">Days</th><th class="num">Output</th><th class="num">Mandays</th><th class="num">Gross Eff%</th><th class="num">Net Eff%</th><th class="num">NPT %</th><th class="num">Total Cost</th><th class="num">Cost/Pc</th><th class="num">Budget/Pc</th><th class="num">P&amp;L</th></tr>
						</thead>
						<tbody>
							<tr v-if="!data.overall.length">
								<td colspan="11" class="ie-empty">No monthly Sewing summary data in this range.</td>
							</tr>
							<tr v-for="r in data.overall" :key="r.month" :class="effRowCls(r.gross_eff, r.pnl)">
								<td><strong>{{ fmtMonth(r.month) }}</strong></td>
								<td class="num">{{ r.days }}</td>
								<td class="num"><strong>{{ fmtInt(r.output) }}</strong></td>
								<td class="num">{{ r.mandays }}</td>
								<td class="num">
									<div class="ie-meter-cell">
										<span class="ie-badge" :class="effCls(r.gross_eff)">{{ r.gross_eff }}%</span>
										<div class="ie-meter"><div class="ie-meter__fill" :class="effMeterCls(r.gross_eff)" :style="{ width: meterWidth(r.gross_eff) }"></div></div>
									</div>
								</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.net_eff)">{{ r.net_eff }}%</span></td>
								<td class="num" :class="nptCellCls(r.npt_pct)">{{ r.npt_pct }}%</td>
								<td class="num">{{ fmtCur(r.total_cost) }}</td>
								<td class="num" :class="costCellCls(r.cost_per_pc, r.budget_per_pc)">₹{{ r.cost_per_pc }}</td>
								<td class="num">₹{{ r.budget_per_pc }}</td>
								<td class="num">
									<span class="ie-pnl-chip" :class="r.pnl >= 0 ? 'ie-pnl-chip--pos' : 'ie-pnl-chip--neg'">{{ fmtSignedCur(r.pnl) }}</span>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Month × Workstation / Line</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr><th>Month</th><th>Unit</th><th>Line</th><th class="num">Output</th><th class="num">Mandays</th><th class="num">Gross Eff%</th><th class="num">Cost/Pc</th><th class="num">P&amp;L</th></tr>
						</thead>
						<tbody>
							<tr v-if="!data.by_line.length">
								<td colspan="8" class="ie-empty">No monthly workstation data in this range.</td>
							</tr>
							<tr v-for="(r, i) in data.by_line" :key="i" :class="effRowCls(r.gross_eff, r.pnl)">
								<td>{{ fmtMonth(r.month) }}</td>
								<td>{{ r.supplier }}</td>
								<td><strong>{{ r.work_station }}</strong></td>
								<td class="num"><strong>{{ fmtInt(r.output) }}</strong></td>
								<td class="num">{{ r.mandays }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.gross_eff)">{{ r.gross_eff }}%</span></td>
								<td class="num" :class="costCellCls(r.cost_per_pc, r.budget_per_pc)">₹{{ r.cost_per_pc }}</td>
								<td class="num">
									<span class="ie-pnl-chip" :class="r.pnl >= 0 ? 'ie-pnl-chip--pos' : 'ie-pnl-chip--neg'">{{ fmtSignedCur(r.pnl) }}</span>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 5. ARTICLE & MONTH COST ANALYSIS ==================== -->
		<template v-else-if="!loading && data && activeKey === 'article_cost_analysis'">
			<IeReportVisuals report-key="article_cost_analysis" :data="data" />
			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Article × Month Cost Analysis (Wages, OH &amp; Budget Variance)</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr>
								<th>Style / Article</th><th>Month</th><th class="num">Output</th><th class="num">Mandays</th><th class="num">Eff %</th>
								<th class="num">Wages</th><th class="num">Overhead</th><th class="num">Cost/Pc (w/o OH)</th>
								<th class="num">Cost/Pc (w/ OH)</th><th class="num">Budget/Pc</th><th class="num">Var/Pc</th><th class="num">P&amp;L</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="!data.rows.length">
								<td colspan="12" class="ie-empty">No article cost data in this range.</td>
							</tr>
							<tr v-for="(r, i) in data.rows" :key="i" :class="r.pnl < 0 ? 'ie-row--bad' : 'ie-row--good'">
								<td><strong>{{ r.item }}</strong></td>
								<td>{{ fmtMonth(r.month) }}</td>
								<td class="num"><strong>{{ fmtInt(r.output) }}</strong></td>
								<td class="num">{{ r.mandays }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.gross_eff)">{{ r.gross_eff }}%</span></td>
								<td class="num">{{ fmtCur(r.wages) }}</td>
								<td class="num">{{ fmtCur(r.overhead) }}</td>
								<td class="num">₹{{ r.cost_per_pc_wo_oh }}</td>
								<td class="num" :class="costCellCls(r.cost_per_pc_with_oh, r.budget_per_pc)"><strong>₹{{ r.cost_per_pc_with_oh }}</strong></td>
								<td class="num">₹{{ r.budget_per_pc }}</td>
								<td class="num" :class="r.variance_per_pc >= 0 ? 'ie-cell--good' : 'ie-cell--bad'">{{ r.variance_per_pc >= 0 ? '+' : '' }}₹{{ r.variance_per_pc }}</td>
								<td class="num">
									<span class="ie-pnl-chip" :class="r.pnl >= 0 ? 'ie-pnl-chip--pos' : 'ie-pnl-chip--neg'">{{ fmtSignedCur(r.pnl) }}</span>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 6. NPT & ROOT-CAUSE ANALYTICS ==================== -->
		<template v-else-if="!loading && data && activeKey === 'npt_analytics'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi" :class="data.summary.within_target ? 'ie-kpi--success' : 'ie-kpi--danger'">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">NPT % (Target &le; {{ data.summary.target_npt_percent }}%)</div>
						<span class="ie-badge" :class="data.summary.within_target ? 'ie-badge--success' : 'ie-badge--danger'">
							{{ data.summary.within_target ? 'Within Target' : 'Over Target' }}
						</span>
					</div>
					<div class="ie-kpi__value">{{ data.summary.npt_percent }}%</div>
					<div class="ie-kpi__sub">{{ data.summary.total_incidents }} incidents · {{ fmtInt(data.summary.total_lost_minutes) }} mins lost</div>
				</div>
				<div class="ie-kpi ie-kpi--danger">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Lost Production Value</div>
						<span class="ie-badge ie-badge--danger">Downtime Cost</span>
					</div>
					<div class="ie-kpi__value">{{ fmtCur(data.summary.total_lost_value) }}</div>
					<div class="ie-kpi__sub">{{ data.summary.total_lost_pieces }} lost pieces</div>
				</div>
				<div class="ie-kpi" :class="data.summary.mechanic_avg_response <= 10 ? 'ie-kpi--success' : 'ie-kpi--warn'">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Mechanic Avg Response SLA</div>
						<span class="ie-badge" :class="data.summary.mechanic_avg_response <= 10 ? 'ie-badge--success' : 'ie-badge--warn'">
							{{ data.summary.mechanic_avg_response <= 10 ? 'Fast SLA' : 'Slow SLA' }}
						</span>
					</div>
					<div class="ie-kpi__value">{{ data.summary.mechanic_avg_response }} min</div>
					<div class="ie-kpi__sub">Avg Repair Time: {{ data.summary.mechanic_avg_repair }} min</div>
				</div>
			</div>

			<IeReportVisuals report-key="npt_analytics" :data="data" />

			<div class="ie-two-col">
				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Issue Pareto (Top Root Causes)</h2></div>
					<div class="ie-table-scroll">
						<table class="ie-table">
							<thead><tr><th>Issue</th><th class="num">Incidents</th><th class="num">Lost Mins</th><th class="num">Share %</th><th class="num">Lost ₹</th></tr></thead>
							<tbody>
								<tr v-if="!data.by_issue.length">
									<td colspan="5" class="ie-empty">No NPT incidents logged in this range.</td>
								</tr>
								<tr v-for="(r, idx) in data.by_issue" :key="r.label" :class="idx === 0 && r.share_pct >= 25 ? 'ie-row--bad' : ''">
									<td><strong>{{ r.label }}</strong></td>
									<td class="num"><span class="ie-badge" :class="r.incidents >= 3 ? 'ie-badge--danger' : 'ie-badge--warn'">{{ r.incidents }}</span></td>
									<td class="num"><strong>{{ r.lost_minutes }}</strong></td>
									<td class="num">
										<div class="ie-meter-cell">
											<span><strong>{{ r.share_pct }}%</strong></span>
											<div class="ie-meter"><div class="ie-meter__fill" :class="r.share_pct >= 30 ? 'ie-meter__fill--bad' : (r.share_pct >= 15 ? 'ie-meter__fill--warn' : 'ie-meter__fill--info')" :style="{ width: meterWidth(r.share_pct) }"></div></div>
										</div>
									</td>
									<td class="num ie-cell--bad">{{ fmtCur(r.lost_value) }}</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Department Responsibility Scorecard</h2></div>
					<div class="ie-table-scroll">
						<table class="ie-table">
							<thead><tr><th>Department</th><th class="num">Incidents</th><th class="num">Lost Mins</th><th class="num">Avg Resp</th><th class="num">Lost ₹</th></tr></thead>
							<tbody>
								<tr v-if="!data.by_department.length">
									<td colspan="5" class="ie-empty">No department downtime logged in this range.</td>
								</tr>
								<tr v-for="r in data.by_department" :key="r.label">
									<td><span class="ie-badge" :class="deptBadgeCls(r.label)">{{ r.label }}</span></td>
									<td class="num">{{ r.incidents }}</td>
									<td class="num"><strong>{{ r.lost_minutes }}</strong></td>
									<td class="num" :class="r.avg_response_mins > 10 ? 'ie-cell--warn' : ''">{{ r.avg_response_mins }}m</td>
									<td class="num ie-cell--bad">{{ fmtCur(r.lost_value) }}</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</div>

			<div class="ie-two-col">
				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Line-Wise NPT</h2></div>
					<div class="ie-table-scroll">
						<table class="ie-table">
							<thead><tr><th>Line</th><th class="num">Incidents</th><th class="num">Lost Mins</th><th class="num">Lost Pcs</th><th class="num">Lost ₹</th></tr></thead>
							<tbody>
								<tr v-if="!data.by_line.length">
									<td colspan="5" class="ie-empty">No line downtime logged in this range.</td>
								</tr>
								<tr v-for="r in data.by_line" :key="r.label" :class="r.lost_minutes >= 200 ? 'ie-row--bad' : (r.lost_minutes >= 90 ? 'ie-row--warn' : '')">
									<td><strong>{{ r.label }}</strong></td>
									<td class="num">{{ r.incidents }}</td>
									<td class="num"><strong>{{ r.lost_minutes }}</strong></td>
									<td class="num">{{ r.lost_pieces }}</td>
									<td class="num ie-cell--bad">{{ fmtCur(r.lost_value) }}</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Repeat-Failing Machines &amp; Mechanic SLA</h2></div>
					<div class="ie-table-scroll">
						<table class="ie-table">
							<thead><tr><th>Machine No</th><th>Type</th><th>Line</th><th class="num">Breaks</th><th class="num">Resp (m)</th><th class="num">Repair (m)</th><th class="num">Lost ₹</th></tr></thead>
							<tbody>
								<tr v-if="!data.repeat_machines.length">
									<td colspan="7" class="ie-empty">No machine breakdown records in this range.</td>
								</tr>
								<tr v-for="m in data.repeat_machines" :key="m.machine_no" :class="m.breakdowns >= 3 ? 'ie-row--bad' : (m.breakdowns >= 2 ? 'ie-row--warn' : '')">
									<td><strong>{{ m.machine_no }}</strong></td>
									<td>{{ m.machine_type }}</td>
									<td>{{ m.work_station }}</td>
									<td class="num"><span class="ie-badge" :class="m.breakdowns >= 3 ? 'ie-badge--danger' : 'ie-badge--warn'">{{ m.breakdowns }}{{ m.breakdowns >= 3 ? ' Repeat!' : '' }}</span></td>
									<td class="num" :class="m.avg_response_mins > 10 ? 'ie-cell--warn' : 'ie-cell--good'">{{ m.avg_response_mins }}</td>
									<td class="num">{{ m.avg_repair_mins }}</td>
									<td class="num ie-cell--bad">{{ fmtCur(m.lost_value) }}</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</div>
		</template>

		<!-- ==================== 7. HOURLY PRODUCTION REPORT ==================== -->
		<template v-else-if="!loading && data && activeKey === 'hourly_production'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi ie-kpi--accent"><div class="ie-kpi__label">Line Output (Last Op)</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_line_output) }} pcs</div></div>
				<div class="ie-kpi ie-kpi--info"><div class="ie-kpi__label">Checking Output</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_checking_output) }} pcs</div></div>
				<div class="ie-kpi" :class="effKpiCls(data.summary.avg_eff_percent)">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Avg Line Efficiency</div>
						<span class="ie-badge" :class="effCls(data.summary.avg_eff_percent)">{{ effStatus(data.summary.avg_eff_percent) }}</span>
					</div>
					<div class="ie-kpi__value">{{ data.summary.avg_eff_percent }}%</div>
				</div>
				<div class="ie-kpi"><div class="ie-kpi__label">Earned / Avail Mins</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_earned_mins) }} / {{ fmtInt(data.summary.total_avail_mins) }}</div></div>
			</div>
			<IeReportVisuals report-key="hourly_production" :data="data" />
			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Hourly Line Production (H1 – H{{ data.max_hours }})</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr>
								<th>Date</th><th>Line</th><th>Supervisor</th><th>Style / Lot</th>
								<th v-for="h in data.max_hours" :key="h" class="num">H{{ h }}</th>
								<th class="num">Line Out</th><th class="num">Chk Out</th><th class="num">Eff %</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="!data.rows.length">
								<td :colspan="data.max_hours + 7" class="ie-empty">No Hourly Production entries in this range.</td>
							</tr>
							<tr v-for="r in data.rows" :key="r.name" :class="effRowCls(r.eff_percent, 1)">
								<td style="white-space:nowrap;">{{ fmtDate(r.date) }}</td>
								<td><strong>{{ r.work_station }}</strong></td>
								<td>{{ r.supervisor || '-' }}</td>
								<td><strong>{{ r.item }}</strong><br /><small style="color:var(--erp-text-muted);">{{ r.lot || '' }}</small></td>
								<td v-for="h in data.max_hours" :key="h" class="num" :class="hourlyHeatCls(r.hourly[String(h)], r)">{{ r.hourly[String(h)] ?? '-' }}</td>
								<td class="num"><strong>{{ fmtInt(r.line_output) }}</strong></td>
								<td class="num" :class="r.checking_output > 0 && r.checking_output < r.line_output * 0.85 ? 'ie-cell--warn' : ''">{{ fmtInt(r.checking_output) }}</td>
								<td class="num">
									<div class="ie-meter-cell">
										<span class="ie-badge" :class="effCls(r.eff_percent)">{{ r.eff_percent }}%</span>
										<div class="ie-meter"><div class="ie-meter__fill" :class="effMeterCls(r.eff_percent)" :style="{ width: meterWidth(r.eff_percent) }"></div></div>
									</div>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 8. OPERATOR & OPERATION PERFORMANCE ==================== -->
		<template v-else-if="!loading && data && activeKey === 'operator_performance'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi ie-kpi--info"><div class="ie-kpi__label">Operators Tracked</div><div class="ie-kpi__value">{{ data.summary.operators }}</div></div>
				<div class="ie-kpi"><div class="ie-kpi__label">Operations</div><div class="ie-kpi__value">{{ data.summary.operations }}</div></div>
				<div class="ie-kpi ie-kpi--accent"><div class="ie-kpi__label">Total Op Pieces</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_pcs) }}</div></div>
				<div class="ie-kpi" :class="effKpiCls(data.summary.avg_eff)">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Overall Operator Eff</div>
						<span class="ie-badge" :class="effCls(data.summary.avg_eff)">{{ effStatus(data.summary.avg_eff) }}</span>
					</div>
					<div class="ie-kpi__value">{{ data.summary.avg_eff }}%</div>
				</div>
			</div>

			<IeReportVisuals report-key="operator_performance" :data="data" />

			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Employee-Wise Operator Efficiency Ranking</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr>
								<th>Operator</th><th>Agent</th><th>Line(s)</th><th>Operation(s)</th>
								<th class="num">Days</th><th class="num">Hrs</th><th class="num">Total Pcs</th>
								<th class="num">Earned / Avail (m)</th><th class="num">Eff %</th><th class="num">Cap Eff %</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="!data.by_employee.length">
								<td colspan="10" class="ie-empty">No operator performance records in this range.</td>
							</tr>
							<tr v-for="r in data.by_employee" :key="r.employee" :class="effRowCls(r.efficiency_percent, 1)">
								<td>
									<strong>{{ r.employee_name }}</strong>
									<span v-if="r.efficiency_percent >= 75" class="ie-badge ie-badge--success" style="margin-left:5px;">★ Top</span>
									<br /><small style="color:var(--erp-text-muted);">{{ r.employee }}</small>
								</td>
								<td>{{ r.manpower_agent }}</td>
								<td>{{ r.lines }}</td>
								<td>{{ r.operations }}</td>
								<td class="num">{{ r.days }}</td>
								<td class="num">{{ r.hours_worked }}</td>
								<td class="num"><strong>{{ fmtInt(r.total_pcs) }}</strong></td>
								<td class="num">{{ fmtInt(r.earned_mins) }} / {{ fmtInt(r.avail_mins) }}</td>
								<td class="num">
									<div class="ie-meter-cell">
										<span class="ie-badge" :class="effCls(r.efficiency_percent)">{{ r.efficiency_percent }}%</span>
										<div class="ie-meter"><div class="ie-meter__fill" :class="effMeterCls(r.efficiency_percent)" :style="{ width: meterWidth(r.efficiency_percent) }"></div></div>
									</div>
								</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.capacity_eff_percent)">{{ r.capacity_eff_percent }}%</span></td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>

			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Operation-Wise Performance &amp; Bottleneck Spotlight (Lowest Eff First)</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr><th>Operation</th><th>Machine</th><th class="num">SAM</th><th class="num">Operators</th><th class="num">Hours</th><th class="num">Total Pcs</th><th class="num">Pcs/Hr</th><th class="num">Avg Eff %</th></tr>
						</thead>
						<tbody>
							<tr v-if="!data.by_operation.length">
								<td colspan="8" class="ie-empty">No operation performance records in this range.</td>
							</tr>
							<tr v-for="r in data.by_operation" :key="r.operation_name" :class="effRowCls(r.efficiency_percent, 1)">
								<td>
									<strong>{{ r.operation_name }}</strong>
									<span v-if="r.efficiency_percent < 55" class="ie-badge ie-badge--danger" style="margin-left:5px;">Bottleneck</span>
								</td>
								<td><span class="ie-badge">{{ r.machine_type || '-' }}</span></td>
								<td class="num">{{ r.sam }}</td>
								<td class="num">{{ r.operators_count }}</td>
								<td class="num">{{ r.hours_worked }}</td>
								<td class="num">{{ fmtInt(r.total_pcs) }}</td>
								<td class="num"><strong>{{ r.pcs_per_hour }}</strong></td>
								<td class="num">
									<div class="ie-meter-cell">
										<span class="ie-badge" :class="effCls(r.efficiency_percent)">{{ r.efficiency_percent }}%</span>
										<div class="ie-meter"><div class="ie-meter__fill" :class="effMeterCls(r.efficiency_percent)" :style="{ width: meterWidth(r.efficiency_percent) }"></div></div>
									</div>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 9. CHECKER & AQL AUDIT ==================== -->
		<template v-else-if="!loading && data && activeKey === 'checker_performance'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi ie-kpi--info"><div class="ie-kpi__label">Checkers</div><div class="ie-kpi__value">{{ data.summary.checkers }}</div></div>
				<div class="ie-kpi ie-kpi--accent"><div class="ie-kpi__label">Total Checked</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_checked) }} pcs</div></div>
				<div class="ie-kpi ie-kpi--warn"><div class="ie-kpi__label">Rework Found</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_rework) }} pcs</div></div>
				<div class="ie-kpi" :class="effKpiCls(data.summary.avg_eff)">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">Avg Checker Eff</div>
						<span class="ie-badge" :class="effCls(data.summary.avg_eff)">{{ effStatus(data.summary.avg_eff) }}</span>
					</div>
					<div class="ie-kpi__value">{{ data.summary.avg_eff }}%</div>
				</div>
				<div class="ie-kpi" :class="aqlKpiCls(data.summary.avg_aql_quality)">
					<div class="ie-kpi__head">
						<div class="ie-kpi__label">AQL Quality Perf</div>
						<span class="ie-badge" :class="aqlBadgeCls(data.summary.avg_aql_quality)">{{ data.summary.avg_aql_quality >= 95 ? 'PASS' : (data.summary.avg_aql_quality >= 90 ? 'WATCH' : 'FAIL') }}</span>
					</div>
					<div class="ie-kpi__value">{{ data.summary.avg_aql_quality }}%</div>
				</div>
			</div>
			<IeReportVisuals report-key="checker_performance" :data="data" />
			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Checker-Wise Efficiency &amp; AQL Audit Performance</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr>
								<th>Checker</th><th>Agent</th><th>Lines</th><th class="num">Days</th><th class="num">Hrs</th>
								<th class="num">Pass</th><th class="num">Rework</th><th class="num">Recheck</th>
								<th class="num">Total Chk</th><th class="num">AQL Pass/Tot</th><th class="num">Eff %</th><th class="num">Quality %</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="!data.by_checker.length">
								<td colspan="12" class="ie-empty">No checker performance records in this range.</td>
							</tr>
							<tr v-for="r in data.by_checker" :key="r.checker" :class="r.quality_performance_percent < 90 ? 'ie-row--bad' : (r.quality_performance_percent < 95 ? 'ie-row--warn' : 'ie-row--good')">
								<td><strong>{{ r.checker_name }}</strong><br /><small style="color:var(--erp-text-muted);">{{ r.checker }}</small></td>
								<td>{{ r.manpower_agent }}</td>
								<td>{{ r.lines }}</td>
								<td class="num">{{ r.days }}</td>
								<td class="num">{{ r.working_hours }}</td>
								<td class="num">{{ fmtInt(r.pass_qty) }}</td>
								<td class="num" :class="r.rework_qty > 150 ? 'ie-cell--warn' : ''">{{ fmtInt(r.rework_qty) }}</td>
								<td class="num">{{ fmtInt(r.recheck_qty) }}</td>
								<td class="num"><strong>{{ fmtInt(r.total_checked_qty) }}</strong></td>
								<td class="num">{{ r.aql_pass_qty }} / {{ r.aql_total_qty }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.efficiency_percent)">{{ r.efficiency_percent }}%</span></td>
								<td class="num">
									<div class="ie-meter-cell">
										<span class="ie-badge" :class="aqlBadgeCls(r.quality_performance_percent)">{{ r.quality_performance_percent }}%</span>
										<div class="ie-meter"><div class="ie-meter__fill" :class="r.quality_performance_percent >= 95 ? 'ie-meter__fill--good' : (r.quality_performance_percent >= 90 ? 'ie-meter__fill--warn' : 'ie-meter__fill--bad')" :style="{ width: meterWidth(r.quality_performance_percent) }"></div></div>
									</div>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 10. WORKSTATION / UNIT SUMMARY & HR-VS-IE AUDIT ==================== -->
		<template v-else-if="!loading && data && activeKey === 'workstation_unit_audit'">
			<IeReportVisuals report-key="workstation_unit_audit" :data="data" />
			<div class="ie-two-col">
				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Unit-Wise Sewing Rollup</h2></div>
					<div class="ie-table-scroll">
						<table class="ie-table">
							<thead><tr><th>Sewing Unit</th><th class="num">Output</th><th class="num">Mandays</th><th class="num">Gross Eff%</th><th class="num">Cost/Pc</th><th class="num">P&amp;L</th></tr></thead>
							<tbody>
								<tr v-if="!data.by_unit.length">
									<td colspan="6" class="ie-empty">No unit summary data in this range.</td>
								</tr>
								<tr v-for="r in data.by_unit" :key="r.label" :class="effRowCls(r.gross_eff, r.pnl)">
									<td><strong>{{ r.label }}</strong></td>
									<td class="num"><strong>{{ fmtInt(r.output) }}</strong></td>
									<td class="num">{{ r.mandays }}</td>
									<td class="num"><span class="ie-badge" :class="effCls(r.gross_eff)">{{ r.gross_eff }}%</span></td>
									<td class="num" :class="costCellCls(r.cost_per_pc, r.budget_per_pc)">₹{{ r.cost_per_pc }}</td>
									<td class="num">
										<span class="ie-pnl-chip" :class="r.pnl >= 0 ? 'ie-pnl-chip--pos' : 'ie-pnl-chip--neg'">{{ fmtSignedCur(r.pnl) }}</span>
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Workstation / Line-Wise Rollup</h2></div>
					<div class="ie-table-scroll">
						<table class="ie-table">
							<thead><tr><th>Workstation</th><th>Supervisor</th><th class="num">Output</th><th class="num">Gross / Net %</th><th class="num">NPT (m)</th><th class="num">P&amp;L</th></tr></thead>
							<tbody>
								<tr v-if="!data.by_workstation.length">
									<td colspan="6" class="ie-empty">No workstation summary data in this range.</td>
								</tr>
								<tr v-for="r in data.by_workstation" :key="r.label" :class="effRowCls(r.gross_eff, r.pnl)">
									<td><strong>{{ r.label }}</strong></td>
									<td>{{ r.supervisor || '-' }}</td>
									<td class="num"><strong>{{ fmtInt(r.output) }}</strong></td>
									<td class="num">
										<span class="ie-badge" :class="effCls(r.gross_eff)">{{ r.gross_eff }}%</span>
										<span style="margin:0 3px;color:var(--erp-text-muted);">/</span>
										<span class="ie-badge" :class="effCls(r.net_eff)">{{ r.net_eff }}%</span>
									</td>
									<td class="num" :class="r.npt_mins >= 200 ? 'ie-cell--bad' : (r.npt_mins >= 90 ? 'ie-cell--warn' : '')">{{ r.npt_mins }}</td>
									<td class="num">
										<span class="ie-pnl-chip" :class="r.pnl >= 0 ? 'ie-pnl-chip--pos' : 'ie-pnl-chip--neg'">{{ fmtSignedCur(r.pnl) }}</span>
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</div>

			<div class="ie-panel">
				<div class="ie-panel__head">
					<h2>HR-vs-IE Hidden Idle-Time Audit (Employee-Wise Paid Mins vs IE Tracked Mins)</h2>
				</div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr>
								<th>Employee</th><th>Role</th><th class="num">HR Paid Mins</th><th class="num">IE Tracked Mins</th>
								<th class="num">Untracked Gap (m)</th><th class="num">IE Earned (m)</th><th class="num">IE Eff %</th><th class="num">HR Eff %</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="!data.idle_audit.length">
								<td colspan="8" class="ie-empty">No overlapping HR + IE Hourly entries in this date range.</td>
							</tr>
							<tr v-for="r in data.idle_audit" :key="r.employee" :class="r.untracked_gap_mins > 60 ? 'ie-row--bad' : (r.untracked_gap_mins > 30 ? 'ie-row--warn' : 'ie-row--good')">
								<td><strong>{{ r.employee_name }}</strong> <small style="color:var(--erp-text-muted);">({{ r.employee }})</small></td>
								<td>{{ r.designation }}</td>
								<td class="num">{{ fmtInt(r.hr_paid_mins) }}</td>
								<td class="num">{{ fmtInt(r.ie_tracked_mins) }}</td>
								<td class="num">
									<span class="ie-badge" :class="r.untracked_gap_mins > 60 ? 'ie-badge--danger' : (r.untracked_gap_mins > 30 ? 'ie-badge--warn' : 'ie-badge--success')">
										{{ fmtInt(r.untracked_gap_mins) }}m{{ r.untracked_gap_mins > 60 ? ' Leakage' : (r.untracked_gap_mins <= 30 ? ' Clean' : '') }}
									</span>
								</td>
								<td class="num">{{ fmtInt(r.ie_earned_mins) }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.ie_eff_pct)">{{ r.ie_eff_pct }}%</span></td>
								<td class="num"><span class="ie-badge" :class="effCls(r.hr_eff_pct)">{{ r.hr_eff_pct }}%</span></td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>
			</div>
		</ReportWorkspace>
	</IeWorkspaceShell>
</template>

<script setup>
import { computed, onMounted, ref, watch } from "vue"
import { useRoute } from "vue-router"

import { runIeReport } from "../../api/ie.js"
import DateField from "../../components/common/DateField.vue"
import LinkField from "../../components/common/LinkField.vue"
import InlinePageNavigation from "../../components/navigation/InlinePageNavigation.vue"
import ReportWorkspace from "../../components/reports/ReportWorkspace.vue"
import { chooseReport, readRememberedReport } from "../../components/reports/reportWorkspace.js"
import { formatDisplayDate } from "../../utils/dateFormat.js"
import { monthStartLocalIso, shiftLocalIsoDate, todayLocalIso } from "./ieHelpers.js"
import IeReportVisuals from "./IeReportVisuals.vue"
import IeSearchSelect from "./IeSearchSelect.vue"
import IeWorkspaceShell from "./IeWorkspaceShell.vue"

const DATE_PRESETS = [
	{ key: "today", label: "Today" },
	{ key: "7d", label: "Last 7 Days" },
	{ key: "14d", label: "Last 14 Days" },
	{ key: "month", label: "This Month" },
	{ key: "30d", label: "Last 30 Days" },
]

const SOURCE_OPTIONS = [
	{ value: "auto", label: "Auto (IE → HR)" },
	{ value: "hr", label: "HR + Line Allocation" },
	{ value: "ie", label: "IE Hourly Only" },
]

const REPORT_TABS = [
	{ value: "daily_cadre", label: "Daily Cadre", group: "Production Cadre", icon: "pi pi-table", desc: "Line × Style efficiency, wages, OH, P&L, NPT %, plus Zero-Rate & Absent HR Action splits." },
	{ value: "weekly_dashboard", label: "Weekly WoW", group: "Production Cadre", icon: "pi pi-chart-line", desc: "Week-over-Week comparison by Sewing Line and Style/Item." },
	{ value: "wo_target_vs_actual", label: "WO Target vs Actual", group: "Production Cadre", icon: "pi pi-briefcase", desc: "Stitching Work Order planned quantity vs actual output, pending pcs, efficiency & P&L." },
	{ value: "monthly_summary", label: "Monthly Summary", group: "Production Cadre", icon: "pi pi-calendar", desc: "Monthly Sewing rollups overall, by Workstation/Line, and by Style." },
	{ value: "article_cost_analysis", label: "Article Cost", group: "Production Cadre", icon: "pi pi-indian-rupee", desc: "Style × Month wages, overhead, Cost/Pc w/o & with OH vs Budget variance." },
	{ value: "npt_analytics", label: "NPT & Root Cause", group: "Floor & Downtime", icon: "pi pi-exclamation-triangle", desc: "Downtime Pareto, Dept Scorecard, Line NPT, Mechanic Response/Repair SLA & Repeat Machines." },
	{ value: "hourly_production", label: "Hourly Production", group: "Floor & Downtime", icon: "pi pi-clock", desc: "Hour-by-hour Line Output (Last Op) & Checking Output across dynamic shift hours." },
	{ value: "operator_performance", label: "Operator & Ops", group: "Performance & Audit", icon: "pi pi-users", desc: "Employee-wise operator efficiency, capacity efficiency & operation-wise bottleneck ranking." },
	{ value: "checker_performance", label: "Checker & AQL", group: "Performance & Audit", icon: "pi pi-verified", desc: "Checker-wise checking efficiency, rework/recheck volume & AQL quality audit performance." },
	{ value: "workstation_unit_audit", label: "Unit / Line & Audit", group: "Performance & Audit", icon: "pi pi-building", desc: "Unit & Workstation rollups plus Employee-wise HR Paid Mins vs IE Tracked Mins audit." },
]

const route = useRoute()
const remembered = ref(readRememberedReport("ie"))
const activeKey = computed(() => chooseReport(REPORT_TABS, route.query?.tab, remembered.value))
const loading = ref(false)
const errorMsg = ref("")
const data = ref(null)
const activePreset = ref("30d")
const statusFilter = ref("all")
const filtersOpen = ref(true)

function permittedTabs(capabilities) {
	const reports = capabilities?.reports
	if (!reports) return REPORT_TABS
	return REPORT_TABS.filter((tab) => reports[tab.value]?.can_read)
}

const activeFilterChips = computed(() => {
	const chips = []
	if (filters.value.supplier) chips.push({ label: "Unit", value: filters.value.supplier })
	if (filters.value.work_station) chips.push({ label: "Line", value: filters.value.work_station })
	if (filters.value.lot) chips.push({ label: "Lot", value: filters.value.lot })
	if (filters.value.item) chips.push({ label: "Style", value: filters.value.item })
	if (showSourceFilter.value && filters.value.source && filters.value.source !== "auto") {
		const opt = SOURCE_OPTIONS.find((o) => o.value === filters.value.source)
		chips.push({ label: "Source", value: opt?.label || filters.value.source })
	}
	if (filters.value.employee) chips.push({ label: "Emp", value: filters.value.employee })
	if (filters.value.operation) chips.push({ label: "Op", value: filters.value.operation })
	return chips
})

function clearExtraFilters() {
	filters.value.supplier = ""
	filters.value.work_station = ""
	filters.value.lot = ""
	filters.value.item = ""
	filters.value.employee = ""
	filters.value.operation = ""
	filters.value.source = "auto"
	loadReport()
}

function applyDatePreset(key) {
	activePreset.value = key
	const now = new Date()
	let fromStr = shiftLocalIsoDate(-30, now)
	if (key === "today") {
		fromStr = todayLocalIso()
	} else if (key === "7d") {
		fromStr = shiftLocalIsoDate(-6, now)
	} else if (key === "14d") {
		fromStr = shiftLocalIsoDate(-13, now)
	} else if (key === "month") {
		fromStr = monthStartLocalIso(now)
	}
	filters.value.from_date = fromStr
	filters.value.to_date = todayLocalIso()
	loadReport()
}

const dailyStatusCounts = computed(() => {
	const rows = data.value?.rows || []
	let good = 0, warn = 0, bad = 0
	for (const r of rows) {
		const cls = cadreRowCls(r)
		if (cls === "ie-row--bad") bad++
		else if (cls === "ie-row--warn") warn++
		else good++
	}
	return { good, warn, bad }
})

const filteredDailyRows = computed(() => {
	const rows = data.value?.rows || []
	if (statusFilter.value === "all") return rows
	return rows.filter((r) => cadreRowCls(r) === `ie-row--${statusFilter.value}`)
})

const filteredDailySummary = computed(() => {
	const rows = filteredDailyRows.value
	if (!rows.length) {
		return {
			rated_mandays: 0,
			zero_rate_mandays: 0,
			total_output: 0,
			gross_eff_percent: 0,
			npt_percent: 0,
			net_eff_percent: 0,
			total_wages: 0,
			cost_per_pc_with_oh: 0,
			avg_budget_per_pc: 0,
			total_pnl: 0,
		}
	}
	let ratedMd = 0
	let zeroMd = 0
	let out = 0
	let avail = 0
	let npt = 0
	let earned = 0
	let wages = 0
	let totalCost = 0
	let budgetVal = 0
	for (const r of rows) {
		ratedMd += Number(r.rated_mandays || 0)
		zeroMd += Number(r.zero_rate_mandays || 0)
		out += Number(r.output || 0)
		avail += Number(r.avail_mins || 0)
		npt += Number(r.npt_mins || 0)
		earned += Number(r.earned_mins || 0)
		wages += Number(r.wages || 0)
		totalCost += Number(r.total_cost || 0)
		budgetVal += Number(r.budget_value || 0)
	}
	const onStd = Math.max(avail - npt, 0)
	return {
		rated_mandays: Number(ratedMd.toFixed(2)),
		zero_rate_mandays: Number(zeroMd.toFixed(2)),
		total_output: Math.round(out),
		gross_eff_percent: avail > 0 ? Number(((earned / avail) * 100).toFixed(1)) : 0,
		npt_percent: avail > 0 ? Number(((npt / avail) * 100).toFixed(2)) : 0,
		net_eff_percent: onStd > 0 ? Number(((earned / onStd) * 100).toFixed(1)) : 0,
		total_wages: Number(wages.toFixed(2)),
		cost_per_pc_with_oh: out > 0 ? Number((totalCost / out).toFixed(2)) : 0,
		avg_budget_per_pc: out > 0 ? Number((budgetVal / out).toFixed(2)) : 0,
		total_pnl: Number((budgetVal - totalCost).toFixed(2)),
	}
})

const filters = ref({
	from_date: shiftLocalIsoDate(-30),
	to_date: todayLocalIso(),
	supplier: "",
	work_station: "",
	lot: "",
	item: "",
	employee: "",
	operation: "",
	source: "auto",
})

const currentTabMeta = computed(() => REPORT_TABS.find((t) => t.value === activeKey.value) || REPORT_TABS[0])
const showSourceFilter = computed(() =>
	["daily_cadre", "weekly_dashboard", "wo_target_vs_actual", "monthly_summary", "article_cost_analysis", "npt_analytics", "workstation_unit_audit"].includes(activeKey.value)
)

const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

function fmtDate(v) {
	return formatDisplayDate(v, "-")
}
function fmtDateRange(v) {
	if (!v) return ""
	return String(v).replace(/(\d{4})-(\d{2})-(\d{2})/g, "$3-$2-$1")
}
function fmtMonth(v) {
	if (!v) return "-"
	const m = String(v).match(/^(\d{4})-(\d{2})$/)
	if (!m) return v
	return `${MONTH_NAMES[Number(m[2]) - 1] || m[2]} ${m[1]}`
}
function fmtInt(v) {
	return Math.round(Number(v || 0)).toLocaleString("en-IN")
}
function fmtSignedInt(v) {
	const n = Math.round(Number(v || 0))
	return `${n > 0 ? "+" : ""}${n.toLocaleString("en-IN")}`
}
function fmtCur(v) {
	const n = Number(v || 0)
	const sign = n < 0 ? "-" : ""
	return `${sign}₹${Math.abs(n).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`
}
function fmtSignedCur(v) {
	const n = Number(v || 0)
	const sign = n > 0 ? "+" : (n < 0 ? "-" : "")
	return `${sign}₹${Math.abs(n).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`
}
function effCls(e) {
	const n = Number(e || 0)
	if (n >= 65) return "ie-badge--success"
	if (n >= 50) return "ie-badge--warn"
	return "ie-badge--danger"
}
function effStatus(e) {
	const n = Number(e || 0)
	if (n >= 65) return "On Target"
	if (n >= 50) return "Watch"
	return "Below Plan"
}
function effKpiCls(e) {
	const n = Number(e || 0)
	if (n >= 65) return "ie-kpi--success"
	if (n >= 50) return "ie-kpi--warn"
	return "ie-kpi--danger"
}
function effMeterCls(e) {
	const n = Number(e || 0)
	if (n >= 65) return "ie-meter__fill--good"
	if (n >= 50) return "ie-meter__fill--warn"
	return "ie-meter__fill--bad"
}
function meterWidth(pct) {
	const n = Math.max(0, Math.min(100, Number(pct || 0)))
	return `${n}%`
}
function effRowCls(eff, pnl = 0) {
	const e = Number(eff || 0)
	const p = Number(pnl || 0)
	if (e < 50 || p < 0) return "ie-row--bad"
	if (e < 65) return "ie-row--warn"
	return "ie-row--good"
}
function cadreRowCls(r) {
	if (Number(r.gross_eff_percent || 0) < 50 || Number(r.pnl || 0) < 0) return "ie-row--bad"
	if (Number(r.gross_eff_percent || 0) < 65 || Number(r.npt_percent || 0) > 2.5) return "ie-row--warn"
	return "ie-row--good"
}
function nptCellCls(pct) {
	const n = Number(pct || 0)
	if (n > 2.5) return "ie-cell--bad"
	if (n > 1.0) return "ie-cell--warn"
	if (n > 0) return "ie-cell--good"
	return ""
}
function costCellCls(cost, budget) {
	const c = Number(cost || 0)
	const b = Number(budget || 0)
	if (!c || !b) return ""
	if (c <= b) return "ie-cell--good"
	if (c <= b * 1.15) return "ie-cell--warn"
	return "ie-cell--bad"
}
function costKpiCls(cost, budget) {
	const c = Number(cost || 0)
	const b = Number(budget || 0)
	if (!c || !b) return "ie-kpi--info"
	return c <= b ? "ie-kpi--success" : "ie-kpi--danger"
}
function costBadgeCls(cost, budget) {
	const c = Number(cost || 0)
	const b = Number(budget || 0)
	return c <= b ? "ie-badge--success" : "ie-badge--danger"
}
function deltaCls(v) {
	const n = Number(v || 0)
	if (n > 0) return "ie-delta--up"
	if (n < 0) return "ie-delta--down"
	return "ie-delta--flat"
}
function deltaArrow(v) {
	const n = Number(v || 0)
	if (n > 0) return "▲"
	if (n < 0) return "▼"
	return "•"
}
function aqlBadgeCls(q) {
	const n = Number(q || 0)
	if (n >= 95) return "ie-badge--success"
	if (n >= 90) return "ie-badge--warn"
	return "ie-badge--danger"
}
function aqlKpiCls(q) {
	const n = Number(q || 0)
	if (n >= 95) return "ie-kpi--success"
	if (n >= 90) return "ie-kpi--warn"
	return "ie-kpi--danger"
}
function deptBadgeCls(dept) {
	const d = String(dept || "").toUpperCase()
	if (d.includes("MECHANIC") || d.includes("MAINT")) return "ie-badge--danger"
	if (d.includes("CUTTING")) return "ie-badge--info"
	if (d.includes("STORE") || d.includes("ACCESS")) return "ie-badge--purple"
	if (d.includes("QUALITY")) return "ie-badge--teal"
	if (d.includes("PROD")) return "ie-badge--warn"
	return "ie-badge--accent"
}
function hourlyHeatCls(val, row) {
	if (val === undefined || val === null || val === "") return ""
	const vals = Object.values(row.hourly || {}).map(Number).filter((x) => x > 0)
	if (!vals.length) return ""
	const avg = vals.reduce((a, b) => a + b, 0) / vals.length
	const n = Number(val)
	if (n >= avg * 1.04) return "ie-cell--good"
	if (n <= avg * 0.88) return "ie-cell--warn"
	return ""
}

watch(activeKey, (nextKey, prevKey) => {
	if (nextKey && nextKey !== prevKey) {
		remembered.value = nextKey
		statusFilter.value = "all"
		loadReport()
	}
})

let loadSeq = 0

async function loadReport() {
	const seq = ++loadSeq
	const key = activeKey.value
	loading.value = true
	errorMsg.value = ""
	data.value = null
	try {
		const res = await runIeReport(key, filters.value)
		if (seq === loadSeq) data.value = res
	} catch (e) {
		if (seq === loadSeq) {
			errorMsg.value = e?.message || "Failed to run report"
			data.value = null
		}
	} finally {
		if (seq === loadSeq) loading.value = false
	}
}

function escapeCsvCell(val) {
	if (val === null || val === undefined) return '""'
	let text = String(val)
	// Prevent spreadsheet formula injection (CSV / DDE injection)
	if (/^[=+\-@\t\r]/.test(text)) {
		text = `'${text}`
	}
	return `"${text.replace(/"/g, '""')}"`
}

function getExportRows() {
	if (!data.value) return []
	switch (activeKey.value) {
		case "daily_cadre":
			return filteredDailyRows.value
		case "weekly_dashboard":
			return data.value.by_line || []
		case "wo_target_vs_actual":
		case "article_cost_analysis":
			return data.value.rows || []
		case "monthly_summary":
			return data.value.overall || []
		case "npt_analytics":
			return data.value.by_issue || []
		case "hourly_production": {
			const maxH = Number(data.value.max_hours || 8)
			return (data.value.rows || []).map((r) => {
				const flat = {
					date: r.date,
					work_station: r.work_station,
					supervisor: r.supervisor,
					lot: r.lot,
					item: r.item,
				}
				for (let h = 1; h <= maxH; h++) {
					flat[`H${h}`] = r.hourly?.[String(h)] ?? ""
				}
				flat.line_output = r.line_output
				flat.checking_output = r.checking_output
				flat.avail_mins = r.avail_mins
				flat.earned_mins = r.earned_mins
				flat.eff_percent = r.eff_percent
				return flat
			})
		}
		case "operator_performance":
			return data.value.by_employee || []
		case "checker_performance":
			return data.value.by_checker || []
		case "workstation_unit_audit":
			return data.value.by_workstation || []
		default:
			return data.value.rows || []
	}
}

function exportCsv() {
	const rows = getExportRows()
	if (!rows.length) return
	const cols = Object.keys(rows[0]).filter((k) => rows[0][k] === null || typeof rows[0][k] !== "object")
	const csv = [
		cols.map(escapeCsvCell).join(","),
		...rows.map((r) => cols.map((c) => escapeCsvCell(r[c])).join(",")),
	].join("\r\n")
	const blob = new Blob([`\uFEFF${csv}`], { type: "text/csv;charset=utf-8;" })
	const url = URL.createObjectURL(blob)
	const a = document.createElement("a")
	a.href = url
	a.download = `ie-${activeKey.value}-${filters.value.from_date}-to-${filters.value.to_date}.csv`
	a.click()
	setTimeout(() => URL.revokeObjectURL(url), 1000)
}

onMounted(() => {
	loadReport()
})
</script>

<style scoped>
.ie-report-pane {
	display: flex;
	flex-direction: column;
	gap: var(--erp-space-3);
	min-width: 0;
}

.ie-two-col {
	display: grid;
	grid-template-columns: repeat(auto-fit, minmax(420px, 1fr));
	gap: 14px;
}

@media (max-width: 720px) {
	.ie-two-col { grid-template-columns: 1fr; }
}
</style>

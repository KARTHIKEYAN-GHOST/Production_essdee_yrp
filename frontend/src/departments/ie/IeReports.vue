<template>
	<IeWorkspaceShell title="IE Reports" section="reports">
		<ReportWorkspace
			:reports="REPORT_TABS"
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

				<!-- Filter Bar (Standard DateField, LinkField & Searchable Select) -->
		<div class="ie-toolbar">
			<div class="ie-field" style="min-width:165px;">
				<DateField v-model="filters.from_date" label="From Date" @update:model-value="loadReport" />
			</div>
			<div class="ie-field" style="min-width:165px;">
				<DateField v-model="filters.to_date" label="To Date" @update:model-value="loadReport" />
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

		<div v-if="errorMsg" class="ie-alert ie-alert--danger">{{ errorMsg }}</div>
		<div v-if="loading" class="ie-empty">Computing {{ currentTabMeta.label }}...</div>

		<!-- ==================== 1. DAILY SEWING CADRE ==================== -->
		<template v-else-if="data && activeKey === 'daily_cadre'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi ie-kpi--accent">
					<div class="ie-kpi__label">Line Output</div>
					<div class="ie-kpi__value">{{ fmtInt(data.summary.total_output) }} pcs</div>
					<div class="ie-kpi__sub">{{ data.summary.pcs_per_head }} pcs/manday · Chk {{ fmtInt(data.summary.total_checking_output) }}</div>
				</div>
				<div class="ie-kpi ie-kpi--success">
					<div class="ie-kpi__label">Gross / Net Efficiency</div>
					<div class="ie-kpi__value">{{ data.summary.gross_eff_percent }}% / {{ data.summary.net_eff_percent }}%</div>
					<div class="ie-kpi__sub">NPT {{ data.summary.npt_percent }}% ({{ fmtInt(data.summary.total_npt_mins) }}m lost)</div>
				</div>
				<div class="ie-kpi">
					<div class="ie-kpi__label">Mandays (Rated / ₹0)</div>
					<div class="ie-kpi__value">{{ data.summary.rated_mandays }} / {{ data.summary.zero_rate_mandays }}</div>
					<div class="ie-kpi__sub">Total {{ data.summary.total_mandays }} md · OH ₹{{ data.cost_settings.overhead_per_manday }}/md</div>
				</div>
				<div class="ie-kpi">
					<div class="ie-kpi__label">Cost/Pc (w/o OH · w/ OH)</div>
					<div class="ie-kpi__value">₹{{ data.summary.cost_per_pc_wo_oh }} · ₹{{ data.summary.cost_per_pc_with_oh }}</div>
					<div class="ie-kpi__sub">Budget ₹{{ data.summary.avg_budget_per_pc }}/pc</div>
				</div>
				<div class="ie-kpi" :class="data.summary.total_pnl >= 0 ? 'ie-kpi--success' : 'ie-kpi--danger'">
					<div class="ie-kpi__label">Net P&amp;L vs Budget</div>
					<div class="ie-kpi__value">{{ fmtCur(data.summary.total_pnl) }}</div>
					<div class="ie-kpi__sub">Wages {{ fmtCur(data.summary.total_wages) }} + OH {{ fmtCur(data.summary.total_overhead) }}</div>
				</div>
			</div>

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
					<h2>Daily Sewing Cadre Breakdown ({{ data.rows.length }} rows)</h2>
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
							<tr v-for="(r, i) in data.rows" :key="i">
								<td>{{ r.date }}</td>
								<td><strong>{{ r.work_station }}</strong></td>
								<td>{{ r.supervisor || '-' }}</td>
								<td><strong>{{ r.item }}</strong><br /><small style="color:var(--erp-text-muted);">{{ r.lot || r.work_order || '' }}</small></td>
								<td><span class="ie-badge" :class="r.data_source === 'IE Hourly' ? 'ie-badge--info' : ''">{{ r.data_source }}</span></td>
								<td class="num">{{ r.rated_mandays }}<span v-if="r.zero_rate_mandays" style="color:var(--erp-danger);"> / {{ r.zero_rate_mandays }}</span></td>
								<td class="num"><strong>{{ fmtInt(r.output) }}</strong></td>
								<td class="num">{{ Number(r.sam || 0).toFixed(2) }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.gross_eff_percent)">{{ r.gross_eff_percent }}%</span></td>
								<td class="num">{{ r.npt_percent }}%</td>
								<td class="num"><strong>{{ r.net_eff_percent }}%</strong></td>
								<td class="num">{{ fmtCur(r.wages) }}</td>
								<td class="num">₹{{ r.cost_per_pc_with_oh }}</td>
								<td class="num">₹{{ Number(r.budget_cost || 0).toFixed(2) }}</td>
								<td class="num" :style="{ color: r.pnl >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)', fontWeight: 700 }">
									{{ fmtCur(r.pnl) }}
								</td>
							</tr>
						</tbody>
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
							<tr v-for="(z, idx) in data.zero_rate_exceptions" :key="idx">
								<td>{{ z.date }}</td>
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
							<tr v-for="(a, idx) in data.absent_exceptions" :key="idx">
								<td>{{ a.date }}</td>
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
		<template v-else-if="data && activeKey === 'weekly_dashboard'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi">
					<div class="ie-kpi__label">Prev Week ({{ data.periods.prev_week }})</div>
					<div class="ie-kpi__value">{{ fmtInt(data.prev_summary.output) }} pcs</div>
					<div class="ie-kpi__sub">Eff {{ data.prev_summary.gross_eff }}% · Cost ₹{{ data.prev_summary.cost_per_pc }}</div>
				</div>
				<div class="ie-kpi ie-kpi--accent">
					<div class="ie-kpi__label">Current Week ({{ data.periods.curr_week }})</div>
					<div class="ie-kpi__value">{{ fmtInt(data.curr_summary.output) }} pcs</div>
					<div class="ie-kpi__sub">Eff {{ data.curr_summary.gross_eff }}% · Cost ₹{{ data.curr_summary.cost_per_pc }}</div>
				</div>
				<div class="ie-kpi" :class="data.curr_summary.gross_eff >= data.prev_summary.gross_eff ? 'ie-kpi--success' : 'ie-kpi--danger'">
					<div class="ie-kpi__label">WoW Efficiency Delta</div>
					<div class="ie-kpi__value">{{ (data.curr_summary.gross_eff - data.prev_summary.gross_eff).toFixed(1) }}%</div>
					<div class="ie-kpi__sub">NPT {{ data.curr_summary.npt_pct }}%</div>
				</div>
				<div class="ie-kpi" :class="data.curr_summary.pnl >= 0 ? 'ie-kpi--success' : 'ie-kpi--danger'">
					<div class="ie-kpi__label">Current Week P&amp;L</div>
					<div class="ie-kpi__value">{{ fmtCur(data.curr_summary.pnl) }}</div>
					<div class="ie-kpi__sub">Prev Week {{ fmtCur(data.prev_summary.pnl) }}</div>
				</div>
			</div>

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
							<tr v-for="r in data.by_line" :key="r.label">
								<td><strong>{{ r.label }}</strong></td>
								<td class="num">{{ fmtInt(r.prev_output) }}</td>
								<td class="num"><strong>{{ fmtInt(r.curr_output) }}</strong></td>
								<td class="num" :style="{ color: r.output_delta >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)' }">{{ r.output_delta >= 0 ? '+' : '' }}{{ fmtInt(r.output_delta) }}</td>
								<td class="num">{{ r.prev_eff }}%</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.curr_eff)">{{ r.curr_eff }}%</span></td>
								<td class="num" :style="{ color: r.eff_delta >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)' }">{{ r.eff_delta >= 0 ? '+' : '' }}{{ r.eff_delta }}%</td>
								<td class="num">₹{{ r.prev_cost_pc }}</td>
								<td class="num">₹{{ r.curr_cost_pc }}</td>
								<td class="num">₹{{ r.curr_budget_pc }}</td>
								<td class="num" :style="{ color: r.curr_pnl >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)', fontWeight: 700 }">{{ fmtCur(r.curr_pnl) }}</td>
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
								<th class="num">Prev Out</th><th class="num">Curr Out</th>
								<th class="num">Prev Eff%</th><th class="num">Curr Eff%</th>
								<th class="num">Curr Cost/Pc</th><th class="num">Budget</th><th class="num">Curr P&amp;L</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="r in data.by_style" :key="r.label">
								<td><strong>{{ r.label }}</strong></td>
								<td class="num">{{ fmtInt(r.prev_output) }}</td>
								<td class="num"><strong>{{ fmtInt(r.curr_output) }}</strong></td>
								<td class="num">{{ r.prev_eff }}%</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.curr_eff)">{{ r.curr_eff }}%</span></td>
								<td class="num">₹{{ r.curr_cost_pc }}</td>
								<td class="num">₹{{ r.curr_budget_pc }}</td>
								<td class="num" :style="{ color: r.curr_pnl >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)', fontWeight: 700 }">{{ fmtCur(r.curr_pnl) }}</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 3. WO TARGET VS ACTUAL ==================== -->
		<template v-else-if="data && activeKey === 'wo_target_vs_actual'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi"><div class="ie-kpi__label">Stitching WOs</div><div class="ie-kpi__value">{{ data.summary.total_wos }}</div></div>
				<div class="ie-kpi"><div class="ie-kpi__label">Planned Qty</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_planned) }} pcs</div></div>
				<div class="ie-kpi ie-kpi--accent"><div class="ie-kpi__label">Actual Output</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_actual) }} pcs</div></div>
				<div class="ie-kpi ie-kpi--warn"><div class="ie-kpi__label">Pending Qty</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_pending) }} pcs</div></div>
				<div class="ie-kpi" :class="data.summary.total_pnl >= 0 ? 'ie-kpi--success' : 'ie-kpi--danger'"><div class="ie-kpi__label">Net P&amp;L</div><div class="ie-kpi__value">{{ fmtCur(data.summary.total_pnl) }}</div></div>
			</div>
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
							<tr v-for="r in data.rows" :key="r.work_order">
								<td><strong>{{ r.work_order }}</strong></td>
								<td>{{ r.supplier }}</td>
								<td>{{ r.lot }}</td>
								<td>{{ r.item }}</td>
								<td>{{ r.lines }}</td>
								<td class="num">{{ fmtInt(r.planned_qty) }}</td>
								<td class="num"><strong>{{ fmtInt(r.actual_output) }}</strong></td>
								<td class="num">{{ fmtInt(r.pending_qty) }}</td>
								<td class="num"><span class="ie-badge" :class="r.completion_pct >= 90 ? 'ie-badge--success' : 'ie-badge--warn'">{{ r.completion_pct }}%</span></td>
								<td class="num">{{ r.gross_eff }}%</td>
								<td class="num">₹{{ r.cost_per_pc }}</td>
								<td class="num">₹{{ r.budget_per_pc }}</td>
								<td class="num" :style="{ color: r.pnl >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)', fontWeight: 700 }">{{ fmtCur(r.pnl) }}</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 4. MONTHLY SEWING SUMMARY ==================== -->
		<template v-else-if="data && activeKey === 'monthly_summary'">
			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Overall Monthly Totals</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr><th>Month</th><th class="num">Days</th><th class="num">Output</th><th class="num">Mandays</th><th class="num">Gross Eff%</th><th class="num">Net Eff%</th><th class="num">NPT %</th><th class="num">Total Cost</th><th class="num">Cost/Pc</th><th class="num">Budget/Pc</th><th class="num">P&amp;L</th></tr>
						</thead>
						<tbody>
							<tr v-for="r in data.overall" :key="r.month">
								<td><strong>{{ r.month }}</strong></td>
								<td class="num">{{ r.days }}</td>
								<td class="num"><strong>{{ fmtInt(r.output) }}</strong></td>
								<td class="num">{{ r.mandays }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.gross_eff)">{{ r.gross_eff }}%</span></td>
								<td class="num">{{ r.net_eff }}%</td>
								<td class="num">{{ r.npt_pct }}%</td>
								<td class="num">{{ fmtCur(r.total_cost) }}</td>
								<td class="num">₹{{ r.cost_per_pc }}</td>
								<td class="num">₹{{ r.budget_per_pc }}</td>
								<td class="num" :style="{ color: r.pnl >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)', fontWeight: 700 }">{{ fmtCur(r.pnl) }}</td>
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
							<tr v-for="(r, i) in data.by_line" :key="i">
								<td>{{ r.month }}</td>
								<td>{{ r.supplier }}</td>
								<td><strong>{{ r.work_station }}</strong></td>
								<td class="num"><strong>{{ fmtInt(r.output) }}</strong></td>
								<td class="num">{{ r.mandays }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.gross_eff)">{{ r.gross_eff }}%</span></td>
								<td class="num">₹{{ r.cost_per_pc }}</td>
								<td class="num" :style="{ color: r.pnl >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)', fontWeight: 700 }">{{ fmtCur(r.pnl) }}</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 5. ARTICLE & MONTH COST ANALYSIS ==================== -->
		<template v-else-if="data && activeKey === 'article_cost_analysis'">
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
							<tr v-for="(r, i) in data.rows" :key="i">
								<td><strong>{{ r.item }}</strong></td>
								<td>{{ r.month }}</td>
								<td class="num">{{ fmtInt(r.output) }}</td>
								<td class="num">{{ r.mandays }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.gross_eff)">{{ r.gross_eff }}%</span></td>
								<td class="num">{{ fmtCur(r.wages) }}</td>
								<td class="num">{{ fmtCur(r.overhead) }}</td>
								<td class="num">₹{{ r.cost_per_pc_wo_oh }}</td>
								<td class="num"><strong>₹{{ r.cost_per_pc_with_oh }}</strong></td>
								<td class="num">₹{{ r.budget_per_pc }}</td>
								<td class="num" :style="{ color: r.variance_per_pc >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)' }">{{ r.variance_per_pc >= 0 ? '+' : '' }}₹{{ r.variance_per_pc }}</td>
								<td class="num" :style="{ color: r.pnl >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)', fontWeight: 700 }">{{ fmtCur(r.pnl) }}</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 6. NPT & ROOT-CAUSE ANALYTICS ==================== -->
		<template v-else-if="data && activeKey === 'npt_analytics'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi" :class="data.summary.within_target ? 'ie-kpi--success' : 'ie-kpi--danger'">
					<div class="ie-kpi__label">NPT % (Target &le; {{ data.summary.target_npt_percent }}%)</div>
					<div class="ie-kpi__value">{{ data.summary.npt_percent }}%</div>
					<div class="ie-kpi__sub">{{ data.summary.total_incidents }} incidents · {{ fmtInt(data.summary.total_lost_minutes) }} mins lost</div>
				</div>
				<div class="ie-kpi ie-kpi--danger">
					<div class="ie-kpi__label">Lost Production Value</div>
					<div class="ie-kpi__value">{{ fmtCur(data.summary.total_lost_value) }}</div>
					<div class="ie-kpi__sub">{{ data.summary.total_lost_pieces }} lost pieces</div>
				</div>
				<div class="ie-kpi ie-kpi--warn">
					<div class="ie-kpi__label">Mechanic Avg Response SLA</div>
					<div class="ie-kpi__value">{{ data.summary.mechanic_avg_response }} min</div>
					<div class="ie-kpi__sub">Avg Repair Time: {{ data.summary.mechanic_avg_repair }} min</div>
				</div>
			</div>

			<div class="ie-two-col">
				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Issue Pareto (Top Root Causes)</h2></div>
					<div class="ie-table-scroll">
						<table class="ie-table">
							<thead><tr><th>Issue</th><th class="num">Incidents</th><th class="num">Lost Mins</th><th class="num">Share %</th><th class="num">Lost ₹</th></tr></thead>
							<tbody>
								<tr v-for="r in data.by_issue" :key="r.label">
									<td><strong>{{ r.label }}</strong></td>
									<td class="num">{{ r.incidents }}</td>
									<td class="num"><strong>{{ r.lost_minutes }}</strong></td>
									<td class="num">{{ r.share_pct }}%</td>
									<td class="num" style="color:var(--erp-danger);">{{ fmtCur(r.lost_value) }}</td>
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
								<tr v-for="r in data.by_department" :key="r.label">
									<td><span class="ie-badge">{{ r.label }}</span></td>
									<td class="num">{{ r.incidents }}</td>
									<td class="num"><strong>{{ r.lost_minutes }}</strong></td>
									<td class="num">{{ r.avg_response_mins }}m</td>
									<td class="num" style="color:var(--erp-danger);">{{ fmtCur(r.lost_value) }}</td>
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
								<tr v-for="r in data.by_line" :key="r.label">
									<td><strong>{{ r.label }}</strong></td>
									<td class="num">{{ r.incidents }}</td>
									<td class="num">{{ r.lost_minutes }}</td>
									<td class="num">{{ r.lost_pieces }}</td>
									<td class="num">{{ fmtCur(r.lost_value) }}</td>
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
								<tr v-for="m in data.repeat_machines" :key="m.machine_no">
									<td><strong>{{ m.machine_no }}</strong></td>
									<td>{{ m.machine_type }}</td>
									<td>{{ m.work_station }}</td>
									<td class="num"><span class="ie-badge ie-badge--danger">{{ m.breakdowns }}</span></td>
									<td class="num">{{ m.avg_response_mins }}</td>
									<td class="num">{{ m.avg_repair_mins }}</td>
									<td class="num">{{ fmtCur(m.lost_value) }}</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</div>
		</template>

		<!-- ==================== 7. HOURLY PRODUCTION REPORT ==================== -->
		<template v-else-if="data && activeKey === 'hourly_production'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi ie-kpi--accent"><div class="ie-kpi__label">Line Output (Last Op)</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_line_output) }} pcs</div></div>
				<div class="ie-kpi"><div class="ie-kpi__label">Checking Output</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_checking_output) }} pcs</div></div>
				<div class="ie-kpi ie-kpi--success"><div class="ie-kpi__label">Avg Line Efficiency</div><div class="ie-kpi__value">{{ data.summary.avg_eff_percent }}%</div></div>
				<div class="ie-kpi"><div class="ie-kpi__label">Earned / Avail Mins</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_earned_mins) }} / {{ fmtInt(data.summary.total_avail_mins) }}</div></div>
			</div>
			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Hourly Line Production (H1 – H{{ data.max_hours }})</h2></div>
				<div class="ie-table-scroll">
					<table class="ie-table">
						<thead>
							<tr>
								<th>Date</th><th>Line</th><th>Supervisor</th><th>Style</th>
								<th v-for="h in data.max_hours" :key="h" class="num">H{{ h }}</th>
								<th class="num">Line Out</th><th class="num">Chk Out</th><th class="num">Eff %</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="r in data.rows" :key="r.name">
								<td>{{ r.date }}</td>
								<td><strong>{{ r.work_station }}</strong></td>
								<td>{{ r.supervisor || '-' }}</td>
								<td>{{ r.item }}</td>
								<td v-for="h in data.max_hours" :key="h" class="num">{{ r.hourly[String(h)] ?? '-' }}</td>
								<td class="num"><strong>{{ fmtInt(r.line_output) }}</strong></td>
								<td class="num">{{ fmtInt(r.checking_output) }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.eff_percent)">{{ r.eff_percent }}%</span></td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 8. OPERATOR & OPERATION PERFORMANCE ==================== -->
		<template v-else-if="data && activeKey === 'operator_performance'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi"><div class="ie-kpi__label">Operators Tracked</div><div class="ie-kpi__value">{{ data.summary.operators }}</div></div>
				<div class="ie-kpi"><div class="ie-kpi__label">Operations</div><div class="ie-kpi__value">{{ data.summary.operations }}</div></div>
				<div class="ie-kpi ie-kpi--accent"><div class="ie-kpi__label">Total Op Pieces</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_pcs) }}</div></div>
				<div class="ie-kpi ie-kpi--success"><div class="ie-kpi__label">Overall Operator Eff</div><div class="ie-kpi__value">{{ data.summary.avg_eff }}%</div></div>
			</div>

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
							<tr v-for="r in data.by_employee" :key="r.employee">
								<td><strong>{{ r.employee_name }}</strong> <small style="color:var(--erp-text-muted);">({{ r.employee }})</small></td>
								<td>{{ r.manpower_agent }}</td>
								<td>{{ r.lines }}</td>
								<td>{{ r.operations }}</td>
								<td class="num">{{ r.days }}</td>
								<td class="num">{{ r.hours_worked }}</td>
								<td class="num"><strong>{{ fmtInt(r.total_pcs) }}</strong></td>
								<td class="num">{{ fmtInt(r.earned_mins) }} / {{ fmtInt(r.avail_mins) }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.efficiency_percent)">{{ r.efficiency_percent }}%</span></td>
								<td class="num">{{ r.capacity_eff_percent }}%</td>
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
							<tr v-for="r in data.by_operation" :key="r.operation_name">
								<td><strong>{{ r.operation_name }}</strong></td>
								<td>{{ r.machine_type || '-' }}</td>
								<td class="num">{{ r.sam }}</td>
								<td class="num">{{ r.operators_count }}</td>
								<td class="num">{{ r.hours_worked }}</td>
								<td class="num">{{ fmtInt(r.total_pcs) }}</td>
								<td class="num">{{ r.pcs_per_hour }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.efficiency_percent)">{{ r.efficiency_percent }}%</span></td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 9. CHECKER & AQL AUDIT ==================== -->
		<template v-else-if="data && activeKey === 'checker_performance'">
			<div class="ie-kpi-grid">
				<div class="ie-kpi"><div class="ie-kpi__label">Checkers</div><div class="ie-kpi__value">{{ data.summary.checkers }}</div></div>
				<div class="ie-kpi ie-kpi--accent"><div class="ie-kpi__label">Total Checked</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_checked) }} pcs</div></div>
				<div class="ie-kpi ie-kpi--warn"><div class="ie-kpi__label">Rework Found</div><div class="ie-kpi__value">{{ fmtInt(data.summary.total_rework) }} pcs</div></div>
				<div class="ie-kpi ie-kpi--success"><div class="ie-kpi__label">Avg Checker Eff</div><div class="ie-kpi__value">{{ data.summary.avg_eff }}%</div></div>
				<div class="ie-kpi ie-kpi--success"><div class="ie-kpi__label">AQL Quality Perf</div><div class="ie-kpi__value">{{ data.summary.avg_aql_quality }}%</div></div>
			</div>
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
							<tr v-for="r in data.by_checker" :key="r.checker">
								<td><strong>{{ r.checker_name }}</strong> <small>({{ r.checker }})</small></td>
								<td>{{ r.manpower_agent }}</td>
								<td>{{ r.lines }}</td>
								<td class="num">{{ r.days }}</td>
								<td class="num">{{ r.working_hours }}</td>
								<td class="num">{{ fmtInt(r.pass_qty) }}</td>
								<td class="num">{{ fmtInt(r.rework_qty) }}</td>
								<td class="num">{{ fmtInt(r.recheck_qty) }}</td>
								<td class="num"><strong>{{ fmtInt(r.total_checked_qty) }}</strong></td>
								<td class="num">{{ r.aql_pass_qty }} / {{ r.aql_total_qty }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.efficiency_percent)">{{ r.efficiency_percent }}%</span></td>
								<td class="num"><span class="ie-badge" :class="r.quality_performance_percent >= 95 ? 'ie-badge--success' : 'ie-badge--warn'">{{ r.quality_performance_percent }}%</span></td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ==================== 10. WORKSTATION / UNIT SUMMARY & HR-VS-IE AUDIT ==================== -->
		<template v-else-if="data && activeKey === 'workstation_unit_audit'">
			<div class="ie-two-col">
				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Unit-Wise Sewing Rollup</h2></div>
					<div class="ie-table-scroll">
						<table class="ie-table">
							<thead><tr><th>Sewing Unit</th><th class="num">Output</th><th class="num">Mandays</th><th class="num">Gross Eff%</th><th class="num">Cost/Pc</th><th class="num">P&amp;L</th></tr></thead>
							<tbody>
								<tr v-for="r in data.by_unit" :key="r.label">
									<td><strong>{{ r.label }}</strong></td>
									<td class="num">{{ fmtInt(r.output) }}</td>
									<td class="num">{{ r.mandays }}</td>
									<td class="num"><span class="ie-badge" :class="effCls(r.gross_eff)">{{ r.gross_eff }}%</span></td>
									<td class="num">₹{{ r.cost_per_pc }}</td>
									<td class="num" :style="{ color: r.pnl >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)', fontWeight: 700 }">{{ fmtCur(r.pnl) }}</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Workstation / Line-Wise Rollup</h2></div>
					<div class="ie-table-scroll">
						<table class="ie-table">
							<thead><tr><th>Workstation</th><th>Supervisor</th><th class="num">Output</th><th class="num">Gross/Net %</th><th class="num">NPT (m)</th><th class="num">P&amp;L</th></tr></thead>
							<tbody>
								<tr v-for="r in data.by_workstation" :key="r.label">
									<td><strong>{{ r.label }}</strong></td>
									<td>{{ r.supervisor || '-' }}</td>
									<td class="num">{{ fmtInt(r.output) }}</td>
									<td class="num">{{ r.gross_eff }}% / <strong>{{ r.net_eff }}%</strong></td>
									<td class="num">{{ r.npt_mins }}</td>
									<td class="num" :style="{ color: r.pnl >= 0 ? 'var(--erp-success)' : 'var(--erp-danger)', fontWeight: 700 }">{{ fmtCur(r.pnl) }}</td>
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
							<tr v-for="r in data.idle_audit" :key="r.employee">
								<td><strong>{{ r.employee_name }}</strong> <small>({{ r.employee }})</small></td>
								<td>{{ r.designation }}</td>
								<td class="num">{{ fmtInt(r.hr_paid_mins) }}</td>
								<td class="num">{{ fmtInt(r.ie_tracked_mins) }}</td>
								<td class="num" :style="{ color: r.untracked_gap_mins > 60 ? 'var(--erp-danger)' : 'var(--erp-text)', fontWeight: 700 }">
									{{ fmtInt(r.untracked_gap_mins) }}
								</td>
								<td class="num">{{ fmtInt(r.ie_earned_mins) }}</td>
								<td class="num"><span class="ie-badge" :class="effCls(r.ie_eff_pct)">{{ r.ie_eff_pct }}%</span></td>
								<td class="num">{{ r.hr_eff_pct }}%</td>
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

import { getIeReferenceOptions, runIeReport } from "../../api/ie.js"
import DateField from "../../components/common/DateField.vue"
import LinkField from "../../components/common/LinkField.vue"
import InlinePageNavigation from "../../components/navigation/InlinePageNavigation.vue"
import ReportWorkspace from "../../components/reports/ReportWorkspace.vue"
import { chooseReport, readRememberedReport } from "../../components/reports/reportWorkspace.js"
import IeSearchSelect from "./IeSearchSelect.vue"
import IeWorkspaceShell from "./IeWorkspaceShell.vue"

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
const refs = ref({ suppliers: [], workstations: [], items: [] })
const loading = ref(false)
const errorMsg = ref("")
const data = ref(null)

const today = new Date()
const thirtyAgo = new Date(today.getTime() - 30 * 86400000)

const filters = ref({
	from_date: thirtyAgo.toISOString().slice(0, 10),
	to_date: today.toISOString().slice(0, 10),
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
	["daily_cadre", "weekly_dashboard", "wo_target_vs_actual", "monthly_summary", "article_cost_analysis", "workstation_unit_audit"].includes(activeKey.value)
)

function fmtInt(v) {
	return Math.round(Number(v || 0)).toLocaleString("en-IN")
}
function fmtCur(v) {
	const n = Number(v || 0)
	const sign = n < 0 ? "-" : ""
	return `${sign}₹${Math.abs(n).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`
}
function effCls(e) {
	const n = Number(e || 0)
	if (n >= 65) return "ie-badge--success"
	if (n >= 45) return "ie-badge--warn"
	return "ie-badge--danger"
}

watch(activeKey, (nextKey, prevKey) => {
	if (nextKey && nextKey !== prevKey) {
		remembered.value = nextKey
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

function exportCsv() {
	if (!data.value) return
	const rows =
		data.value.rows ||
		data.value.by_employee ||
		data.value.by_checker ||
		data.value.by_line ||
		data.value.by_issue ||
		data.value.overall ||
		data.value.by_workstation ||
		[]
	if (!rows.length) return
	const cols = Object.keys(rows[0]).filter((k) => typeof rows[0][k] !== "object")
	const csv = [
		cols.join(","),
		...rows.map((r) => cols.map((c) => JSON.stringify(r[c] ?? "")).join(",")),
	].join("\n")
	const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" })
	const a = document.createElement("a")
	a.href = URL.createObjectURL(blob)
	a.download = `ie-${activeKey.value}-${filters.value.from_date}-to-${filters.value.to_date}.csv`
	a.click()
}

onMounted(async () => {
	refs.value = (await getIeReferenceOptions()) || { suppliers: [], workstations: [], items: [] }
	await loadReport()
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

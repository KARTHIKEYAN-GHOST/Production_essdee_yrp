<template>
	<div v-if="data" class="ie-visuals">
		<!-- 1. DAILY CADRE: Daily Trend Bar Chart + Health Distribution -->
		<template v-if="reportKey === 'daily_cadre' && dailyTrend.length">
			<div class="ie-visual-grid">
				<div class="ie-panel">
					<div class="ie-panel__head">
						<h2>Daily Efficiency &amp; Output Trend</h2>
						<span class="ie-badge ie-badge--accent">Target: 65% Eff</span>
					</div>
					<div class="ie-panel__body">
						<div class="ie-bar-chart-wrap">
							<div class="ie-bar-chart">
								<div class="ie-bar-chart__target" :style="targetLineStyle(dailyMaxEff)">
									<span>65% Target</span>
								</div>
								<div v-for="d in dailyTrend" :key="d.date" class="ie-bar-col" :title="`${fmtDate(d.date)} · ${fmtInt(d.output)} pcs · Eff ${d.eff}% · P&L ${fmtSignedCur(d.pnl)}`">
									<span class="ie-bar-col__val" :class="effTextCls(d.eff)">{{ d.eff }}%</span>
									<div class="ie-bar-col__track">
										<div
											class="ie-bar-col__bar"
											:class="effBarCls(d.eff)"
											:style="{ height: `${Math.max(4, Math.min(100, (d.eff / dailyMaxEff) * 100))}%` }"
										></div>
									</div>
									<span class="ie-bar-col__lbl">{{ fmtShortDate(d.date) }}</span>
									<span class="ie-bar-col__sub">{{ fmtCompact(d.output) }}</span>
								</div>
							</div>
						</div>
					</div>
				</div>

				<div class="ie-panel">
					<div class="ie-panel__head">
						<h2>Line-Day Health &amp; Spotlight</h2>
						<span class="ie-badge">{{ data.rows.length }} line-days</span>
					</div>
					<div class="ie-panel__body ie-stack-gap">
						<div class="ie-stacked-bar">
							<div v-if="healthStats.goodPct" class="ie-stacked-bar__seg ie-bg--good" :style="{ width: `${healthStats.goodPct}%` }" :title="`On Target: ${healthStats.good}`"></div>
							<div v-if="healthStats.warnPct" class="ie-stacked-bar__seg ie-bg--warn" :style="{ width: `${healthStats.warnPct}%` }" :title="`Watch: ${healthStats.warn}`"></div>
							<div v-if="healthStats.badPct" class="ie-stacked-bar__seg ie-bg--bad" :style="{ width: `${healthStats.badPct}%` }" :title="`Action Needed: ${healthStats.bad}`"></div>
						</div>
						<div class="ie-health-pills">
							<div class="ie-health-pill ie-health-pill--good">
								<span>On Target</span>
								<strong>{{ healthStats.good }} ({{ healthStats.goodPct }}%)</strong>
							</div>
							<div class="ie-health-pill ie-health-pill--warn">
								<span>Watch</span>
								<strong>{{ healthStats.warn }} ({{ healthStats.warnPct }}%)</strong>
							</div>
							<div class="ie-health-pill ie-health-pill--bad">
								<span>Action Needed</span>
								<strong>{{ healthStats.bad }} ({{ healthStats.badPct }}%)</strong>
							</div>
						</div>
						<div v-if="dailySpotlight.best || dailySpotlight.worst" class="ie-spotlight-grid">
							<div v-if="dailySpotlight.best" class="ie-spotlight ie-spotlight--good">
								<span class="ie-spotlight__tag">★ Best Line-Day</span>
								<strong>{{ dailySpotlight.best.work_station }} · {{ fmtDate(dailySpotlight.best.date) }}</strong>
								<small>{{ dailySpotlight.best.gross_eff_percent }}% Eff · {{ fmtInt(dailySpotlight.best.output) }} pcs · {{ fmtSignedCur(dailySpotlight.best.pnl) }}</small>
							</div>
							<div v-if="dailySpotlight.worst" class="ie-spotlight ie-spotlight--bad">
								<span class="ie-spotlight__tag">! Needs Attention</span>
								<strong>{{ dailySpotlight.worst.work_station }} · {{ fmtDate(dailySpotlight.worst.date) }}</strong>
								<small>{{ dailySpotlight.worst.gross_eff_percent }}% Eff · {{ fmtInt(dailySpotlight.worst.output) }} pcs · {{ fmtSignedCur(dailySpotlight.worst.pnl) }}</small>
							</div>
						</div>
					</div>
				</div>
			</div>
		</template>

		<!-- 2. WEEKLY WoW: Prev vs Current Week Grouped Bars + Spotlight -->
		<template v-else-if="reportKey === 'weekly_dashboard' && (data.by_line || []).length">
			<div class="ie-visual-grid">
				<div class="ie-panel">
					<div class="ie-panel__head">
						<h2>Line Efficiency: Prev Week vs Current Week</h2>
						<div style="display:flex;gap:10px;font-size:11.5px;color:var(--erp-text-muted);">
							<span class="ie-legend__item"><span class="ie-dot ie-dot--info"></span> Prev Week</span>
							<span class="ie-legend__item"><span class="ie-dot ie-dot--good"></span> Current (&ge;65%)</span>
							<span class="ie-legend__item"><span class="ie-dot ie-dot--bad"></span> Current (&lt;50%)</span>
						</div>
					</div>
					<div class="ie-panel__body">
						<div class="ie-bar-chart-wrap">
							<div class="ie-bar-chart">
								<div class="ie-bar-chart__target" :style="targetLineStyle(wowMaxEff)">
									<span>65% Target</span>
								</div>
								<div v-for="r in data.by_line" :key="r.label" class="ie-bar-col ie-bar-col--grouped">
									<span class="ie-delta" :class="deltaCls(r.eff_delta)" style="font-size:10px;padding:1px 5px;">
										{{ r.eff_delta > 0 ? '▲' : (r.eff_delta < 0 ? '▼' : '•') }}{{ r.eff_delta >= 0 ? '+' : '' }}{{ r.eff_delta }}%
									</span>
									<div class="ie-bar-col__pair">
										<div class="ie-bar-col__track ie-bar-col__track--narrow" :title="`Prev Week: ${r.prev_eff}% (${fmtInt(r.prev_output)} pcs)`">
											<div class="ie-bar-col__bar ie-bg--info" :style="{ height: `${Math.max(4, Math.min(100, (r.prev_eff / wowMaxEff) * 100))}%` }"></div>
										</div>
										<div class="ie-bar-col__track ie-bar-col__track--narrow" :title="`Curr Week: ${r.curr_eff}% (${fmtInt(r.curr_output)} pcs)`">
											<div class="ie-bar-col__bar" :class="effBarCls(r.curr_eff)" :style="{ height: `${Math.max(4, Math.min(100, (r.curr_eff / wowMaxEff) * 100))}%` }"></div>
										</div>
									</div>
									<span class="ie-bar-col__lbl">{{ r.label.replace('Sewing ', '') }}</span>
									<span class="ie-bar-col__sub">{{ r.curr_eff }}%</span>
								</div>
							</div>
						</div>
					</div>
				</div>

				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Weekly Executive Spotlight</h2></div>
					<div class="ie-panel__body ie-stack-gap">
						<div v-if="wowSpotlight.topLine" class="ie-spotlight ie-spotlight--good">
							<span class="ie-spotlight__tag">★ Top Performing Line</span>
							<strong>{{ wowSpotlight.topLine.label }}</strong>
							<small>{{ wowSpotlight.topLine.curr_eff }}% Eff · {{ fmtInt(wowSpotlight.topLine.curr_output) }} pcs · {{ fmtSignedCur(wowSpotlight.topLine.curr_pnl) }}</small>
						</div>
						<div
							v-if="wowSpotlight.focusLine"
							class="ie-spotlight"
							:class="wowSpotlight.focusNeedsAttention ? 'ie-spotlight--bad' : 'ie-spotlight--info'"
						>
							<span class="ie-spotlight__tag">{{ wowSpotlight.focusNeedsAttention ? '! Biggest Focus Area' : 'Lowest WoW Gain (On Target)' }}</span>
							<strong>{{ wowSpotlight.focusLine.label }}</strong>
							<small>{{ wowSpotlight.focusLine.curr_eff }}% Eff ({{ wowSpotlight.focusLine.eff_delta >= 0 ? '+' : '' }}{{ wowSpotlight.focusLine.eff_delta }}% WoW) · Cost ₹{{ wowSpotlight.focusLine.curr_cost_pc }} vs Budget ₹{{ wowSpotlight.focusLine.curr_budget_pc }}</small>
						</div>
						<div v-if="wowSpotlight.topStyle" class="ie-spotlight ie-spotlight--info">
							<span class="ie-spotlight__tag">Top Volume Style</span>
							<strong>{{ wowSpotlight.topStyle.label }}</strong>
							<small>{{ fmtInt(wowSpotlight.topStyle.curr_output) }} pcs this week · {{ wowSpotlight.topStyle.curr_eff }}% Eff · {{ fmtSignedCur(wowSpotlight.topStyle.curr_pnl) }}</small>
						</div>
					</div>
				</div>
			</div>
		</template>

		<!-- 3. WO TARGET VS ACTUAL: Top Active WOs Progress Bars -->
		<template v-else-if="reportKey === 'wo_target_vs_actual' && activeWos.length">
			<div class="ie-panel">
				<div class="ie-panel__head">
					<h2>Active Work Orders — Completion Progress</h2>
					<span class="ie-badge ie-badge--accent">Top {{ activeWos.length }} active orders</span>
				</div>
				<div class="ie-panel__body ie-hbar-list">
					<div v-for="w in activeWos" :key="w.work_order" class="ie-hbar-row">
						<div class="ie-hbar-row__meta">
							<strong>{{ w.work_order }}</strong>
							<span class="ie-hbar-row__sub">{{ w.lot }} · {{ w.item }}</span>
						</div>
						<div class="ie-hbar-row__track">
							<div
								class="ie-hbar-row__fill"
								:class="w.completion_pct >= 80 ? 'ie-bg--good' : (w.completion_pct >= 40 ? 'ie-bg--warn' : 'ie-bg--info')"
								:style="{ width: `${Math.max(4, Math.min(100, w.completion_pct))}%` }"
							></div>
						</div>
						<div class="ie-hbar-row__val">
							<strong>{{ w.completion_pct }}%</strong>
							<small>{{ fmtInt(w.actual_output) }} / {{ fmtInt(w.planned_qty) }}</small>
						</div>
					</div>
				</div>
			</div>
		</template>

		<!-- 5. ARTICLE COST: Actual Cost/Pc vs Budget/Pc Visual Comparison -->
		<template v-else-if="reportKey === 'article_cost_analysis' && (data.rows || []).length">
			<div class="ie-panel">
				<div class="ie-panel__head">
					<h2>Cost/Pc vs Budget/Pc by Style (Under Budget = Green · Over Budget = Red)</h2>
				</div>
				<div class="ie-panel__body ie-hbar-list">
					<div v-for="(r, idx) in data.rows.slice(0, 8)" :key="idx" class="ie-hbar-row">
						<div class="ie-hbar-row__meta">
							<strong>{{ r.item }}</strong>
							<span class="ie-hbar-row__sub">{{ fmtInt(r.output) }} pcs · Eff {{ r.gross_eff }}%</span>
						</div>
						<div class="ie-hbar-row__track ie-hbar-row__track--tall">
							<div
								class="ie-hbar-row__fill"
								:class="Number(r.cost_per_pc_with_oh) <= Number(r.budget_per_pc) ? 'ie-bg--good' : 'ie-bg--bad'"
								:style="{ width: `${Math.max(6, Math.min(100, (Number(r.cost_per_pc_with_oh) / articleMaxCost) * 100))}%` }"
							></div>
							<div
								v-if="Number(r.budget_per_pc) > 0"
								class="ie-hbar-row__marker"
								:style="{ left: `${Math.min(98, (Number(r.budget_per_pc) / articleMaxCost) * 100)}%` }"
								:title="`Budget: ₹${r.budget_per_pc}/pc`"
							></div>
						</div>
						<div class="ie-hbar-row__val">
							<span class="ie-pnl-chip" :class="Number(r.cost_per_pc_with_oh) <= Number(r.budget_per_pc) ? 'ie-pnl-chip--pos' : 'ie-pnl-chip--neg'">
								₹{{ r.cost_per_pc_with_oh }} / ₹{{ r.budget_per_pc }}
							</span>
						</div>
					</div>
				</div>
			</div>
		</template>

		<!-- 6. NPT & ROOT CAUSE: Pareto Bars + Department Share Stacked Bar -->
		<template v-else-if="reportKey === 'npt_analytics' && (data.by_issue || []).length">
			<div class="ie-visual-grid">
				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Top Downtime Killers (Lost Minutes Pareto)</h2></div>
					<div class="ie-panel__body ie-hbar-list">
						<div v-for="(iss, idx) in data.by_issue.slice(0, 6)" :key="iss.label" class="ie-hbar-row">
							<div class="ie-hbar-row__meta">
								<strong>{{ iss.label }}</strong>
								<span class="ie-hbar-row__sub">{{ iss.incidents }} incident(s) · {{ fmtCur(iss.lost_value) }}</span>
							</div>
							<div class="ie-hbar-row__track">
								<div
									class="ie-hbar-row__fill"
									:class="idx === 0 ? 'ie-bg--bad' : (idx === 1 ? 'ie-bg--warn' : 'ie-bg--info')"
									:style="{ width: `${Math.max(5, iss.share_pct)}%` }"
								></div>
							</div>
							<div class="ie-hbar-row__val">
								<strong>{{ iss.lost_minutes }}m</strong>
								<small>{{ iss.share_pct }}%</small>
							</div>
						</div>
					</div>
				</div>

				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Department Downtime Share</h2></div>
					<div class="ie-panel__body ie-stack-gap">
						<div class="ie-stacked-bar ie-stacked-bar--lg">
							<div
								v-for="d in deptNormalizedShares"
								:key="d.label"
								class="ie-stacked-bar__seg"
								:class="deptBgCls(d.label)"
								:style="{ flex: `0 0 ${d.normPct}%`, minWidth: '3px' }"
								:title="`${d.label}: ${d.lost_minutes} mins (${d.share_pct}%)`"
							></div>
						</div>
						<div class="ie-dept-chips">
							<div v-for="d in data.by_department" :key="d.label" class="ie-dept-chip">
								<span class="ie-dot" :class="deptDotCls(d.label)"></span>
								<strong>{{ d.label }}</strong>
								<span>{{ d.lost_minutes }}m ({{ d.share_pct }}%)</span>
							</div>
						</div>
					</div>
				</div>
			</div>
		</template>

		<!-- 7. HOURLY PRODUCTION: Hour-by-Hour Factory Output Rhythm (H1..Hn) -->
		<template v-else-if="reportKey === 'hourly_production' && hourlyCurve.length">
			<div class="ie-panel">
				<div class="ie-panel__head">
					<h2>Hourly Factory Output Rhythm (Total Pieces per Hour Slot)</h2>
					<span class="ie-badge ie-badge--info">Spot startup, lunch &amp; OT dips</span>
				</div>
				<div class="ie-panel__body">
					<div class="ie-bar-chart-wrap">
						<div class="ie-bar-chart">
							<div v-for="slot in hourlyCurve" :key="slot.h" class="ie-bar-col" :title="`H${slot.h}: ${fmtInt(slot.pcs)} pcs across ${slot.lines} entries`">
								<span class="ie-bar-col__val">{{ fmtCompact(slot.pcs) }}</span>
								<div class="ie-bar-col__track">
									<div
										class="ie-bar-col__bar"
										:class="slot.pcs >= hourlyAvg * 1.03 ? 'ie-bg--good' : (slot.pcs <= hourlyAvg * 0.85 ? 'ie-bg--warn' : 'ie-bg--info')"
										:style="{ height: `${Math.max(4, Math.min(100, (slot.pcs / hourlyMax) * 100))}%` }"
									></div>
								</div>
								<span class="ie-bar-col__lbl">H{{ slot.h }}</span>
								<span class="ie-bar-col__sub">{{ slot.lines }}L</span>
							</div>
						</div>
					</div>
				</div>
			</div>
		</template>

		<!-- 8. OPERATOR & OPS: Top 5 Star Operators vs Bottom 5 Bottleneck Operations -->
		<template v-else-if="reportKey === 'operator_performance' && ((data.by_employee || []).length || (data.by_operation || []).length)">
			<div class="ie-visual-grid">
				<div class="ie-panel">
					<div class="ie-panel__head">
						<h2>★ Top 5 Star Operators</h2>
						<span class="ie-badge ie-badge--success">Highest Eff %</span>
					</div>
					<div class="ie-panel__body ie-hbar-list">
						<div v-for="e in (data.by_employee || []).slice(0, 5)" :key="e.employee" class="ie-hbar-row">
							<div class="ie-hbar-row__meta">
								<strong>{{ e.employee_name }}</strong>
								<span class="ie-hbar-row__sub">{{ e.operations }}</span>
							</div>
							<div class="ie-hbar-row__track">
								<div class="ie-hbar-row__fill" :class="effBarCls(e.efficiency_percent)" :style="{ width: `${Math.min(100, e.efficiency_percent)}%` }"></div>
							</div>
							<div class="ie-hbar-row__val">
								<strong>{{ e.efficiency_percent }}%</strong>
								<small>{{ fmtInt(e.total_pcs) }} pcs</small>
							</div>
						</div>
					</div>
				</div>

				<div class="ie-panel">
					<div class="ie-panel__head">
						<h2>! Top 5 Bottleneck Operations</h2>
						<span class="ie-badge ie-badge--danger">Lowest Eff % First</span>
					</div>
					<div class="ie-panel__body ie-hbar-list">
						<div v-for="o in (data.by_operation || []).slice(0, 5)" :key="o.operation_name" class="ie-hbar-row">
							<div class="ie-hbar-row__meta">
								<strong>{{ o.operation_name }}</strong>
								<span class="ie-hbar-row__sub">{{ o.machine_type || '-' }} · {{ o.pcs_per_hour }} pcs/hr</span>
							</div>
							<div class="ie-hbar-row__track">
								<div class="ie-hbar-row__fill" :class="effBarCls(o.efficiency_percent)" :style="{ width: `${Math.min(100, o.efficiency_percent)}%` }"></div>
							</div>
							<div class="ie-hbar-row__val">
								<strong>{{ o.efficiency_percent }}%</strong>
								<small>SAM {{ o.sam }}</small>
							</div>
						</div>
					</div>
				</div>
			</div>
		</template>

		<!-- 9. CHECKER & AQL: SVG Quality & Efficiency Donut Gauges -->
		<template v-else-if="reportKey === 'checker_performance' && (data.by_checker || []).length">
			<div class="ie-visual-grid">
				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Quality &amp; Checking Gauges</h2></div>
					<div class="ie-panel__body ie-gauge-row">
						<div class="ie-gauge-card">
							<svg
								viewBox="0 0 100 100"
								class="ie-gauge-svg"
								role="img"
								:aria-label="`AQL Quality Score: ${data.summary.avg_aql_quality}%`"
							>
								<circle cx="50" cy="50" r="40" class="ie-gauge-bg" />
								<circle
									cx="50" cy="50" r="40"
									class="ie-gauge-fg"
									:class="data.summary.avg_aql_quality >= 95 ? 'ie-stroke--good' : (data.summary.avg_aql_quality >= 90 ? 'ie-stroke--warn' : 'ie-stroke--bad')"
									:stroke-dasharray="`${Math.min(100, data.summary.avg_aql_quality) * 2.513} 251.3`"
								/>
								<text x="50" y="53" text-anchor="middle" class="ie-gauge-num">{{ data.summary.avg_aql_quality }}%</text>
							</svg>
							<div>
								<strong>AQL Quality Score</strong>
								<div class="ie-kpi__sub">Target &ge; 95.0% Pass Rate</div>
							</div>
						</div>
						<div class="ie-gauge-card">
							<svg
								viewBox="0 0 100 100"
								class="ie-gauge-svg"
								role="img"
								:aria-label="`Checker Efficiency: ${data.summary.avg_eff}%`"
							>
								<circle cx="50" cy="50" r="40" class="ie-gauge-bg" />
								<circle
									cx="50" cy="50" r="40"
									class="ie-gauge-fg"
									:class="data.summary.avg_eff >= 65 ? 'ie-stroke--good' : (data.summary.avg_eff >= 50 ? 'ie-stroke--warn' : 'ie-stroke--bad')"
									:stroke-dasharray="`${Math.min(100, data.summary.avg_eff) * 2.513} 251.3`"
								/>
								<text x="50" y="53" text-anchor="middle" class="ie-gauge-num">{{ data.summary.avg_eff }}%</text>
							</svg>
							<div>
								<strong>Checker Efficiency</strong>
								<div class="ie-kpi__sub">{{ fmtInt(data.summary.total_checked) }} pcs checked</div>
							</div>
						</div>
					</div>
				</div>

				<div class="ie-panel">
					<div class="ie-panel__head"><h2>Checker Pass vs Rework Volume</h2></div>
					<div class="ie-panel__body ie-hbar-list">
						<div v-for="c in data.by_checker" :key="c.checker" class="ie-hbar-row">
							<div class="ie-hbar-row__meta">
								<strong>{{ c.checker_name }}</strong>
								<span class="ie-hbar-row__sub">AQL {{ c.quality_performance_percent }}% · Rework {{ fmtInt(c.rework_qty) }}</span>
							</div>
							<div class="ie-hbar-row__track">
								<div class="ie-hbar-row__fill ie-bg--good" :style="{ width: `${Math.min(100, (c.pass_qty / Math.max(c.total_checked_qty, 1)) * 100)}%` }"></div>
							</div>
							<div class="ie-hbar-row__val">
								<strong>{{ fmtInt(c.total_checked_qty) }}</strong>
								<small>{{ c.efficiency_percent }}% eff</small>
							</div>
						</div>
					</div>
				</div>
			</div>
		</template>

		<!-- 10. UNIT / LINE & AUDIT: Line Comparison + Top Idle Leakage -->
		<template v-else-if="reportKey === 'workstation_unit_audit' && (data.by_workstation || []).length">
			<div class="ie-panel">
				<div class="ie-panel__head"><h2>Workstation Efficiency Comparison (Gross % vs 65% Target)</h2></div>
				<div class="ie-panel__body ie-hbar-list">
					<div v-for="w in data.by_workstation" :key="w.label" class="ie-hbar-row">
						<div class="ie-hbar-row__meta">
							<strong>{{ w.label }}</strong>
							<span class="ie-hbar-row__sub">{{ w.supervisor || '-' }} · {{ fmtInt(w.output) }} pcs</span>
						</div>
						<div class="ie-hbar-row__track ie-hbar-row__track--tall">
							<div class="ie-hbar-row__fill" :class="effBarCls(w.gross_eff)" :style="{ width: `${Math.max(4, Math.min(100, w.gross_eff))}%` }"></div>
							<div class="ie-hbar-row__marker" style="left: 65%;" title="65% Target"></div>
						</div>
						<div class="ie-hbar-row__val">
							<strong>{{ w.gross_eff }}%</strong>
							<small :style="{ color: w.pnl >= 0 ? 'var(--erp-success-text)' : 'var(--erp-danger)', fontWeight: 700 }">{{ fmtSignedCur(w.pnl) }}</small>
						</div>
					</div>
				</div>
			</div>
		</template>
	</div>
</template>

<script setup>
import { computed } from "vue"
import { formatDisplayDate } from "../../utils/dateFormat.js"

const props = defineProps({
	reportKey: { type: String, required: true },
	data: { type: Object, default: null },
})

const TRACK_HEIGHT_PX = 112
const TRACK_BOTTOM_OFFSET_PX = 38

function targetLineStyle(maxEff) {
	const pct = Math.min(100, (65 / Math.max(Number(maxEff || 100), 1)) * 100)
	return { bottom: `${(TRACK_BOTTOM_OFFSET_PX + (TRACK_HEIGHT_PX * pct) / 100).toFixed(1)}px` }
}

function fmtDate(v) {
	return formatDisplayDate(v, "-")
}
function fmtShortDate(v) {
	const m = String(v || "").match(/^(\d{4})-(\d{2})-(\d{2})/)
	return m ? `${m[3]}/${m[2]}` : String(v || "")
}
function fmtInt(v) {
	return Math.round(Number(v || 0)).toLocaleString("en-IN")
}
function fmtCompact(v) {
	const n = Number(v || 0)
	if (n >= 1000) return `${(n / 1000).toFixed(1)}k`
	return String(Math.round(n))
}
function fmtCur(v) {
	const n = Number(v || 0)
	return `${n < 0 ? "-" : ""}₹${Math.abs(n).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`
}
function fmtSignedCur(v) {
	const n = Number(v || 0)
	return `${n > 0 ? "+" : (n < 0 ? "-" : "")}₹${Math.abs(n).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`
}
function effBarCls(e) {
	const n = Number(e || 0)
	if (n >= 65) return "ie-bg--good"
	if (n >= 50) return "ie-bg--warn"
	return "ie-bg--bad"
}
function effTextCls(e) {
	const n = Number(e || 0)
	if (n >= 65) return "ie-text--good"
	if (n >= 50) return "ie-text--warn"
	return "ie-text--bad"
}
function deltaCls(v) {
	const n = Number(v || 0)
	return n > 0 ? "ie-delta--up" : (n < 0 ? "ie-delta--down" : "ie-delta--flat")
}
function deptBgCls(dept) {
	const d = String(dept || "").toUpperCase()
	if (d.includes("MECHANIC") || d.includes("MAINT")) return "ie-bg--bad"
	if (d.includes("CUTTING")) return "ie-bg--info"
	if (d.includes("STORE") || d.includes("ACCESS")) return "ie-bg--purple"
	if (d.includes("QUALITY")) return "ie-bg--teal"
	if (d.includes("PROD")) return "ie-bg--warn"
	return "ie-bg--accent"
}
function deptDotCls(dept) {
	const d = String(dept || "").toUpperCase()
	if (d.includes("MECHANIC") || d.includes("MAINT")) return "ie-dot--bad"
	if (d.includes("CUTTING")) return "ie-dot--info"
	if (d.includes("STORE") || d.includes("ACCESS")) return "ie-dot--purple"
	if (d.includes("QUALITY")) return "ie-dot--teal"
	if (d.includes("PROD")) return "ie-dot--warn"
	return "ie-dot--good"
}

// 1. Daily Cadre aggregations
const dailyTrend = computed(() => {
	if (props.reportKey !== "daily_cadre" || !props.data?.rows?.length) return []
	const map = {}
	for (const r of props.data.rows) {
		const b = (map[r.date] ||= { date: r.date, output: 0, earned: 0, avail: 0, pnl: 0 })
		b.output += Number(r.output || 0)
		b.earned += Number(r.earned_mins || 0)
		b.avail += Number(r.avail_mins || 0)
		b.pnl += Number(r.pnl || 0)
	}
	return Object.values(map)
		.sort((a, b) => a.date.localeCompare(b.date))
		.slice(-14)
		.map((d) => ({
			...d,
			eff: d.avail > 0 ? Number(((d.earned / d.avail) * 100).toFixed(1)) : 0,
		}))
})
const dailyMaxEff = computed(() => Math.max(100, ...dailyTrend.value.map((d) => d.eff)))

const healthStats = computed(() => {
	const rows = props.data?.rows || []
	let good = 0, warn = 0, bad = 0
	for (const r of rows) {
		const e = Number(r.gross_eff_percent || 0)
		const p = Number(r.pnl || 0)
		const npt = Number(r.npt_percent || 0)
		if (e < 50 || p < 0) bad++
		else if (e < 65 || npt > 2.5) warn++
		else good++
	}
	const tot = Math.max(rows.length, 1)
	return {
		good, warn, bad,
		goodPct: Math.round((good / tot) * 100),
		warnPct: Math.round((warn / tot) * 100),
		badPct: Math.round((bad / tot) * 100),
	}
})

const dailySpotlight = computed(() => {
	const rows = (props.data?.rows || []).filter((r) => Number(r.output || 0) > 0)
	if (!rows.length) return { best: null, worst: null }
	const sorted = [...rows].sort((a, b) => Number(b.gross_eff_percent || 0) - Number(a.gross_eff_percent || 0))
	return { best: sorted[0], worst: sorted.length > 1 ? sorted[sorted.length - 1] : null }
})

// 2. Weekly WoW
const wowMaxEff = computed(() => {
	const lines = props.data?.by_line || []
	return Math.max(100, ...lines.flatMap((r) => [Number(r.prev_eff || 0), Number(r.curr_eff || 0)]))
})
const wowSpotlight = computed(() => {
	const lines = props.data?.by_line || []
	const styles = props.data?.by_style || []
	const byEff = [...lines].sort((a, b) => Number(b.curr_eff || 0) - Number(a.curr_eff || 0))
	const byDelta = [...lines].sort((a, b) => Number(a.eff_delta || 0) - Number(b.eff_delta || 0))
	const byVol = [...styles].sort((a, b) => Number(b.curr_output || 0) - Number(a.curr_output || 0))
	const focusLine = byDelta[0] || null
	const focusNeedsAttention = Boolean(
		focusLine && (Number(focusLine.eff_delta || 0) < 0 || Number(focusLine.curr_eff || 0) < 65)
	)
	return {
		topLine: byEff[0] || null,
		focusLine,
		focusNeedsAttention,
		topStyle: byVol[0] || null,
	}
})

// 6. NPT department stacked bar normalized strictly to 100%
const deptNormalizedShares = computed(() => {
	const depts = props.data?.by_department || []
	const total = depts.reduce((s, d) => s + Math.max(Number(d.share_pct || 0), 0), 0)
	if (total <= 0) return []
	return depts.map((d) => ({
		...d,
		normPct: (Math.max(Number(d.share_pct || 0), 0) / total) * 100,
	}))
})

// 3. WO Target vs Actual
const activeWos = computed(() =>
	(props.data?.rows || []).filter((w) => Number(w.actual_output || 0) > 0).slice(0, 6)
)

// 5. Article Cost
const articleMaxCost = computed(() => {
	const rows = props.data?.rows || []
	return Math.max(10, ...rows.flatMap((r) => [Number(r.cost_per_pc_with_oh || 0), Number(r.budget_per_pc || 0)])) * 1.1
})

// 7. Hourly Production Rhythm
const hourlyCurve = computed(() => {
	if (props.reportKey !== "hourly_production" || !props.data?.rows?.length) return []
	const maxH = Number(props.data.max_hours || 10)
	const slots = []
	for (let h = 1; h <= maxH; h++) {
		let pcs = 0, lines = 0
		for (const r of props.data.rows) {
			const v = Number(r.hourly?.[String(h)] || 0)
			if (v > 0) { pcs += v; lines++ }
		}
		if (pcs > 0 || h <= 10) slots.push({ h, pcs, lines })
	}
	return slots
})
const hourlyMax = computed(() => Math.max(10, ...hourlyCurve.value.map((s) => s.pcs)))
const hourlyAvg = computed(() => {
	const nonZero = hourlyCurve.value.filter((s) => s.pcs > 0)
	return nonZero.length ? nonZero.reduce((a, b) => a + b.pcs, 0) / nonZero.length : 0
})
</script>

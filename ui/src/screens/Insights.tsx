import { useState, type CSSProperties, type ReactNode } from 'react'
import { catVar, stateVar } from '../utils/design'
import { fmtDur } from '../utils/time'
import { useInsightsData, fmtPct, deltaPct } from '../hooks/useInsightsData'
import type { InsightsPeriod, InsightsSummary, ComparisonMetric } from '../api/types'
import { PageHeader, Segmented, EmptyState, SectionLabel } from '../ui-kit'

const PERIODS: readonly InsightsPeriod[] = ['day', 'week', 'month']

// Unified Insights: one set of small CSS/SVG charts and one behaviour for both
// skins. A skin changes only the look, through the --k-* tokens (category and
// state colours: hue in modern, intensity in minimal) and the .k-ins-* classes
// in ui-kit/kit.css. Data + period live in useInsightsData.
export default function Insights() {
  const { selectedDate, period, setPeriod, summary, isLoading, isError } = useInsightsData()

  const subtitle = summary && summary.observed_seconds > 0 ? `${fmtDur(summary.observed_seconds)} on screen` : undefined

  return (
    <div style={{ padding: 'var(--k-page-pad)' }}>
      <PageHeader title="Insights" subtitle={subtitle} right={<Segmented value={period} options={PERIODS} onChange={setPeriod} />} />

      {isLoading ? (
        <div style={{ fontSize: 'var(--k-text-body)', color: 'var(--k-muted)' }}>Loading…</div>
      ) : isError ? (
        <EmptyState icon="warn" title="Couldn't load insights">The daemon may be unavailable.</EmptyState>
      ) : !summary || summary.categories.length === 0 ? (
        <EmptyState dashed icon="insights"
          title={`No data for ${summary?.range.span_days === 1 ? selectedDate : `the past ${summary?.range.span_days ?? ''} days`}`} />
      ) : (
        <Charts summary={summary} />
      )}
    </div>
  )
}

const tint = (c: string) => ({ '--c': c }) as CSSProperties
const hh = (h: number) => `${String(h).padStart(2, '0')}:00`

function Card({ title, wide, children }: { title: string; wide?: boolean; children: ReactNode }) {
  return (
    <section className="k-ins-card" aria-label={title} style={{ gridColumn: wide ? '1 / -1' : undefined }}>
      <SectionLabel>{title}</SectionLabel>
      {children}
    </section>
  )
}

function Charts({ summary }: { summary: InsightsSummary }) {
  return (
    <div className="k-ins-grid page-enter">
      <Card title="Time by category"><CategoryBars summary={summary} /></Card>
      <Card title="Productivity split"><StateDonut summary={summary} /></Card>
      <Card title="Top apps" wide><TopApps summary={summary} /></Card>
      <Card title="Hour-of-day activity" wide><HourStrip summary={summary} /></Card>
      <Card title={`vs ${summary.comparison.baseline_label}`}>
        <ComparisonRow label="Active" metric={summary.comparison.active} positiveGood />
        <ComparisonRow label="Productive" metric={summary.comparison.productive} positiveGood />
        <ComparisonRow label="Distracted" metric={summary.comparison.distracted} positiveGood={false} />
      </Card>
      <Card title="Recurring activities"><Recurring summary={summary} /></Card>
    </div>
  )
}

// ── Time by category: vertical bars on a 0..max axis ──────────────────────────
function CategoryBars({ summary }: { summary: InsightsSummary }) {
  const max = Math.max(1, ...summary.categories.map(c => c.pct))
  return (
    <div className="k-ins-bars">
      <div className="k-ins-axis" aria-hidden="true">
        {[max, (max * 2) / 3, max / 3, 0].map((v, i) => <span key={i}>{fmtPct(v)}</span>)}
      </div>
      <div className="k-ins-bar-row">
        {summary.categories.map(c => (
          <div key={c.task_category} className="k-ins-bar-col">
            <div className="k-ins-bar-track">
              <div className="k-ins-bar k-tip" tabIndex={0} role="img" style={{ ...tint(catVar(c.task_category)), height: `${(c.pct / max) * 100}%` }}
                aria-label={`${c.task_category}: ${fmtPct(c.pct)} of captures`} data-tip={`${c.task_category} · ${fmtPct(c.pct)}`} />
            </div>
            <span className="k-ins-bar-label">{c.task_category}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

// ── Productivity split: SVG donut; hovering or focusing a segment names it ────
const R = 40
const CIRC = 2 * Math.PI * R

function StateDonut({ summary }: { summary: InsightsSummary }) {
  const states = summary.productivity_states
  const total = states.reduce((s, x) => s + x.pct, 0) || 1
  const [active, setActive] = useState<number | null>(null)
  const shown = states[active ?? 0]
  let offset = 0
  return (
    <div className="k-ins-donut">
      <div className="k-ins-donut-chart">
        <svg viewBox="0 0 100 100" width="150" height="150" onMouseLeave={() => setActive(null)}>
          <g transform="rotate(-90 50 50)">
            {states.map((s, i) => {
              const len = (s.pct / total) * CIRC
              const seg = (
                <circle key={s.productivity_state} className="k-ins-seg" cx="50" cy="50" r={R} fill="none"
                  style={tint(stateVar(s.productivity_state))} data-active={active === i || undefined}
                  strokeDasharray={`${Math.max(len - 0.6, 0.1)} ${CIRC}`} strokeDashoffset={-offset}
                  tabIndex={0} role="img" aria-label={`${s.productivity_state}: ${fmtPct(s.pct)}`}
                  onMouseEnter={() => setActive(i)} onFocus={() => setActive(i)} onBlur={() => setActive(null)} />
              )
              offset += len
              return seg
            })}
          </g>
        </svg>
        {shown && (
          <div className="k-ins-donut-center" aria-hidden="true">
            <span className="k-ins-donut-pct">{fmtPct(shown.pct)}</span>
            <span className="k-ins-donut-name">{shown.productivity_state}</span>
          </div>
        )}
      </div>
      <div className="k-ins-legend">
        {states.map((s, i) => (
          <span key={s.productivity_state} className="k-ins-legend-item" data-active={active === i || undefined} style={tint(stateVar(s.productivity_state))}>
            <span aria-hidden="true" className="k-dot" />{s.productivity_state} {fmtPct(s.pct)}
          </span>
        ))}
      </div>
    </div>
  )
}

// ── Top apps: horizontal bars, relative to the busiest app ────────────────────
function TopApps({ summary }: { summary: InsightsSummary }) {
  const apps = summary.top_apps.slice(0, 8)
  const max = Math.max(1, ...apps.map(a => a.pct))
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {apps.map(app => (
        <div key={app.app_name} className="k-ins-app">
          <span className="k-ins-app-name">{app.app_name || 'Unknown'}</span>
          <div className="k-ins-app-track"><div className="k-ins-app-bar" style={{ width: `${(app.pct / max) * 100}%` }} /></div>
          <span className="k-ins-num">{fmtDur(app.seconds)} · {fmtPct(app.pct)}</span>
        </div>
      ))}
    </div>
  )
}

// ── Hour of day: height = share of the period, colour = the hour's main state ─
function HourStrip({ summary }: { summary: InsightsSummary }) {
  const max = Math.max(1, ...summary.hourly_heatmap.map(c => c.pct))
  return (
    <div>
      <div className="k-ins-hours">
        {summary.hourly_heatmap.map(cell => {
          const tip = cell.pct === 0 ? `${hh(cell.hour)} · no activity` : `${hh(cell.hour)} · ${fmtPct(cell.pct)}${cell.dominant_state ? ` · ${cell.dominant_state}` : ''}`
          return (
            <div key={cell.hour} className="k-ins-hour k-tip" tabIndex={0} role="img" aria-label={tip} data-tip={tip}
              data-empty={cell.pct === 0 || undefined}
              style={{ ...tint(stateVar(cell.dominant_state)), height: cell.pct === 0 ? 4 : `${12 + (cell.pct / max) * 88}%` }} />
          )
        })}
      </div>
      <div className="k-ins-hour-labels" aria-hidden="true">
        {summary.hourly_heatmap.map(cell => <span key={cell.hour}>{cell.hour % 3 === 0 ? String(cell.hour).padStart(2, '0') : ''}</span>)}
      </div>
    </div>
  )
}

function ComparisonRow({ label, metric, positiveGood }: { label: string; metric: ComparisonMetric; positiveGood: boolean }) {
  const pct = deltaPct(metric.current_pct, metric.baseline_pct)
  const tone = pct === null || pct === 0 ? undefined : (positiveGood ? pct > 0 : pct < 0) ? 'good' : 'bad'
  return (
    <div className="k-ins-cmp">
      <span className="k-ins-cmp-label">{label}</span>
      <span className="k-ins-cmp-value">{fmtPct(metric.current_pct)}</span>
      <span className="k-ins-num">vs {fmtPct(metric.baseline_pct)}</span>
      <span className="k-ins-delta" data-tone={tone}>{pct === null ? '—' : `${pct > 0 ? '▲' : pct < 0 ? '▼' : '='} ${Math.abs(pct)}%`}</span>
    </div>
  )
}

function Recurring({ summary }: { summary: InsightsSummary }) {
  if (summary.recurring_activities.length === 0) {
    return <div className="k-ins-quiet">No recurring patterns detected.</div>
  }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {summary.recurring_activities.map((r, i) => (
        <div key={i} className="k-ins-rec">
          <span className="k-ins-rec-dur">≈{fmtDur(r.approx_seconds)}</span>
          <div style={{ minWidth: 0 }}>
            <div className="k-ins-rec-title">{r.canonical_summary}</div>
            <div className="k-ins-quiet">{r.occurrences} occurrence{r.occurrences === 1 ? '' : 's'}{r.variant_count > 1 ? ` · ${r.variant_count} variants` : ''}</div>
          </div>
        </div>
      ))}
    </div>
  )
}

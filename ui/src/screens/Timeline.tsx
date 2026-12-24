import { memo, useCallback, useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { catVar, stateVar } from '../utils/design'
import { fmtDur } from '../utils/time'
import { activityTitle, fmtHour } from '../utils/timeline'
import type { ActivityRecord, SessionsResponse } from '../api/types'
import { useTimelineFeed, ALL_CATEGORIES, ALL_STATES } from '../hooks/useTimelineFeed'
import { useHourScroll } from '../hooks/useHourScroll'
import { stateInk } from './minimal/minimalDesign'
import { PageHeader, Button, SectionLabel, EmptyState, Icon } from '../ui-kit'

// Unified Timeline: one tree and one behaviour for both skins. A skin changes
// only the look, through the --k-* tokens and the .k-tl-* / .k-tag / .k-fchip
// classes in ui-kit/kit.css. The hour-rail interaction lives in useHourScroll.

const fmtClock = (ts: number | string) =>
  new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

/** `--c` for the .k-dot / .k-tag / .k-fchip / .k-tl-block colour. */
const tint = (c: string) => ({ '--c': c }) as CSSProperties

// The session lanes and the filters share one row and stack only when the
// window is too narrow for both.
const TOP_ROW_ITEM: CSSProperties = { flex: '1 1 340px', minWidth: 0, boxSizing: 'border-box' }

// Category / State chips stay on one line and scroll sideways when they don't fit.
// No scrollbar: the arrows show the row continues, and they, the trackpad and
// Shift + wheel scroll it.
const CHIP_SCROLL: CSSProperties = { display: 'flex', flexWrap: 'nowrap', overflowX: 'auto', minWidth: 0, scrollbarWidth: 'none' }

// The scroll arrow fades the chips into the background layers behind the row
// (--k-fade-1 over --k-fade-2, top first): modern's surface is a translucent tint
// over its base, so fading into the tint alone wouldn't hide the chips. The arrow
// is a bare chevron in the strongest text colour, over the solid end of the fade.
const FADE_LAYERS = ['var(--k-fade-1)', 'var(--k-fade-2)']

/** A one-line chip row that scrolls sideways, with an arrow at each end that has
 *  more chips (macOS hides the scrollbar, so nothing else shows the row continues).
 *  Clicking an arrow scrolls the row. */
function ChipScroller({ label, gap, children }: { label: string; gap: CSSProperties['gap']; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  const [more, setMore] = useState({ left: false, right: false })
  const update = useCallback(() => {
    const el = ref.current
    if (!el) return
    const left = el.scrollLeft > 1
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 1
    setMore(m => (m.left === left && m.right === right ? m : { left, right }))
  }, [])
  useEffect(() => {
    update()
    const el = ref.current
    if (!el || typeof ResizeObserver === 'undefined') return
    // The row's own width and the chips' widths (e.g. once fonts load) both matter.
    const ro = new ResizeObserver(update)
    ro.observe(el)
    for (const chip of el.children) ro.observe(chip)
    return () => ro.disconnect()
  }, [update])
  const scroll = (dir: 1 | -1) => {
    const el = ref.current
    el?.scrollBy({ left: dir * el.clientWidth * 0.7, behavior: 'smooth' })
  }
  const arrow = (dir: 1 | -1) => {
    const side = dir > 0 ? 'right' : 'left'
    const ramp = `linear-gradient(to ${side}, transparent, black 45%)`
    const fade = FADE_LAYERS.map(c => `linear-gradient(to ${side}, transparent, ${c} 65%)`).join(', ')
    return (
      <button type="button" onClick={() => scroll(dir)} aria-label={`Scroll ${label.toLowerCase()} filters ${side}`}
        style={{ position: 'absolute', top: 0, bottom: 0, [side]: 0, width: 52, display: 'flex', alignItems: 'center',
          justifyContent: dir > 0 ? 'flex-end' : 'flex-start', padding: 0, border: 'none', background: 'none', cursor: 'pointer' }}>
        {/* Blur and fade the chips under the arrow, ramping in so there's no hard edge. */}
        <span aria-hidden="true" style={{ position: 'absolute', inset: 0, backdropFilter: 'blur(3px)', WebkitBackdropFilter: 'blur(3px)',
          background: fade, maskImage: ramp, WebkitMaskImage: ramp }} />
        <span aria-hidden="true" style={{ position: 'relative', width: 22, height: 22, display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--k-fg)' }}>
          <svg width="14" height="14" viewBox="0 0 10 10" fill="none">
            <path d={dir > 0 ? 'M3.5 2L6.5 5L3.5 8' : 'M6.5 2L3.5 5L6.5 8'} stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </span>
      </button>
    )
  }
  return (
    <div style={{ position: 'relative', flex: 1, minWidth: 0 }}>
      <div ref={ref} role="group" aria-label={`${label} filters`} onScroll={update} style={{ ...CHIP_SCROLL, gap }}>
        {children}
      </div>
      {more.left && arrow(-1)}
      {more.right && arrow(1)}
    </div>
  )
}

// ── Session lanes: one lane per monitor, blocks at their real times ───────────
/** The monitor's name as the OS reported it (most common across its blocks),
 *  else "Monitor N" — older captures and some systems record no name. */
function laneName(blocks: SessionsResponse['blocks'], monitor: number): string {
  const counts = new Map<string, number>()
  for (const b of blocks) {
    if (b.monitor_index === monitor && b.monitor_name) counts.set(b.monitor_name, (counts.get(b.monitor_name) ?? 0) + 1)
  }
  const [name] = [...counts].sort((a, b) => b[1] - a[1])[0] ?? []
  return name ?? `Monitor ${monitor}`
}

function SessionLanes({ sessions }: { sessions: SessionsResponse }) {
  const { blocks, totals } = sessions
  if (blocks.length === 0) return null
  const t0 = Math.min(...blocks.map(b => Date.parse(b.start)))
  const t1 = Math.max(...blocks.map(b => Date.parse(b.end)))
  const span = Math.max(t1 - t0, 1)
  const monitors = [...new Set(blocks.map(b => b.monitor_index))].sort((a, b) => a - b)
  const catTotals = Object.entries(totals.by_category).filter(([, s]) => s > 0).sort((a, b) => b[1] - a[1])
  return (
    <section aria-label="Sessions" className="k-tl-panel" style={TOP_ROW_ITEM}>
      <div style={{ display: 'flex', justifyContent: 'flex-end', fontSize: 11, fontFamily: 'var(--k-font-mono)', color: 'var(--k-dim)' }}>
        {fmtDur(totals.observed_seconds)} on screen
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {monitors.map(m => (
          <div key={m} role="group" aria-label={laneName(blocks, m)}>
            {monitors.length > 1 && <div className="k-tl-lane-label">{laneName(blocks, m)}</div>}
            <div className="k-tl-lane">
              {blocks.filter(b => b.monitor_index === m).map((b, i) => {
                const left = ((Date.parse(b.start) - t0) / span) * 100
                const width = Math.max(((Date.parse(b.end) - Date.parse(b.start)) / span) * 100, 0.35)
                const tip = [`${b.app_name ?? 'unknown'} · ${b.task_category ?? 'other'} · ${fmtDur(b.duration_seconds)}`, `${fmtClock(b.start)}–${fmtClock(b.end)}`, b.summary ?? ''].filter(Boolean).join('\n')
                return <div key={i} title={tip} className="k-tl-block" style={{ ...tint(catVar(b.task_category)), left: `${left}%`, width: `${width}%` }} />
              })}
            </div>
          </div>
        ))}
      </div>
      <div className="k-tl-axis" style={{ marginTop: -4 }}>
        <span>{fmtClock(t0)}</span><span>{fmtClock(t1)}</span>
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
        {catTotals.map(([cat, secs]) => (
          <span key={cat} className="k-tag" style={tint(catVar(cat))}>
            <span aria-hidden="true" className="k-dot" />{cat} {fmtDur(secs)}
          </span>
        ))}
      </div>
    </section>
  )
}

// ── Hour rail tick: shaded by the hour's most productive state ────────────────
// It keeps its own hover, so pointing at the rail redraws one tick, not the list.
// Its width has room for the hovered line (44px), the gap and the hour: a rail that
// grew on hover would lay out every row again.
function HourTick({ hour, has, color, count, isActive, onClick }: {
  hour: number; has: boolean; color: string; count: number
  isActive: boolean; onClick: () => void
}) {
  const [isHover, setIsHover] = useState(false)
  const lit = isActive || isHover
  const lineColor = lit ? 'var(--k-accent)' : has ? color : 'var(--k-rule)'
  const lineW = isHover ? 44 : has ? Math.min(16 + count * 6, 34) : 12
  return (
    <button type="button" onClick={onClick} onMouseEnter={() => setIsHover(true)} onMouseLeave={() => setIsHover(false)} title={fmtHour(hour)}
      style={{ display: 'flex', alignItems: 'center', gap: 10, height: 26, width: '100%', minWidth: 'calc(56px + 8 * (1ch + 0.05em))', fontSize: 10, fontFamily: 'var(--k-font-mono)', background: 'none', border: 'none', padding: 0, cursor: 'pointer' }}>
      <span aria-hidden="true" style={{ height: lit || has ? 2 : 1, width: lineW, background: lineColor, flex: '0 0 auto', borderRadius: 1, transition: 'width 0.18s ease, background 0.18s ease, height 0.18s ease' }} />
      <span style={{ letterSpacing: '0.05em', whiteSpace: 'nowrap', pointerEvents: 'none', color: isActive ? 'var(--k-fg)' : 'var(--k-dim)', opacity: lit ? 1 : 0, transition: 'opacity 0.18s ease' }}>
        {fmtHour(hour)}
      </span>
    </button>
  )
}

// ── Activity row: click to expand ─────────────────────────────────────────────
// The title is the summary (or app · window when there is none). Expanding wraps
// it to full length and, under a summary, names the app and window it came from.
const TimelineRow = memo(function TimelineRow({ act, selected, onToggle }: { act: ActivityRecord; selected: boolean; onToggle: (act: ActivityRecord) => void }) {
  const source = act.summary?.trim() ? [act.app_name, act.window_title].filter(Boolean).join(' · ') : ''
  return (
    <button type="button" className="k-tl-row" aria-expanded={selected} onClick={() => onToggle(act)}>
      <div className="k-tl-row-main">
        <span className="k-tl-row-time">{fmtClock(act.started_at)}</span>
        <span aria-hidden="true" className="k-dot" style={tint(catVar(act.task_category))} />
        <span className="k-tl-row-text">
          <span className="k-tl-row-title">{activityTitle(act)}</span>
          {selected && source && <span className="k-tl-row-detail">{source}</span>}
        </span>
        <span className="k-tl-row-tags">
          <span className="k-tag" style={tint(catVar(act.task_category))}>{act.task_category ?? 'other'}</span>
          <span className="k-tag" style={tint(stateVar(act.productivity_state))}>
            <span aria-hidden="true" className="k-dot" />{act.productivity_state ?? '—'}
          </span>
        </span>
      </div>
    </button>
  )
})

export default function Timeline() {
  const {
    selectedDate, activities, sessions, loading,
    filtered, presentCategories, presentStates,
    selected, setSelected, categoryFilter, setCategoryFilter,
    stateFilter, setStateFilter, search, setSearch, hasFilters, clearFilters,
  } = useTimelineFeed()
  const { byHour, activeHours, railHours, activeHour, goToHour, scrollRef, setHourRef } = useHourScroll(filtered)

  const toggleRow = useCallback((act: ActivityRecord) => setSelected(cur => (cur?.id === act.id ? null : act)), [setSelected])

  // The hour's most productive state colours its rail tick.
  const hourColor = (h: number) => {
    const bucket = byHour.get(h) ?? []
    const best = bucket.reduce<ActivityRecord | undefined>((top, a) => (!top || stateInk(a.productivity_state) > stateInk(top.productivity_state) ? a : top), undefined)
    return stateVar(best?.productivity_state)
  }

  const filters = !loading && activities.length > 0 && (
    <TimelineFilters
      search={search} setSearch={setSearch}
      categoryFilter={categoryFilter} setCategoryFilter={setCategoryFilter}
      stateFilter={stateFilter} setStateFilter={setStateFilter}
      presentCategories={presentCategories} presentStates={presentStates}
    />
  )

  const waiting = sessions?.waiting_count ?? 0
  const captures = sessions && `${sessions.capture_count} captures`
  const subtitle = loading ? undefined : (hasFilters
    ? [`${filtered.length} of ${activities.length} activities`, captures]
    : [captures, `${activities.length} activities`]
  ).filter(Boolean).join(' · ')

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', padding: 'var(--k-page-pad)', boxSizing: 'border-box' }}>
      <div style={{ flex: '0 0 auto' }}>
        <PageHeader
          title="Timeline" subtitle={subtitle}
          right={hasFilters ? <Button onClick={clearFilters}>Clear filters</Button> : undefined}
        />
        {!loading && (
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'stretch', gap: 'var(--k-tl-gap)', marginBottom: 'var(--k-tl-gap)' }}>
            {sessions && <SessionLanes sessions={sessions} />}
            {filters}
          </div>
        )}
      </div>

      {loading ? (
        <div style={{ fontSize: 'var(--k-text-body)', color: 'var(--k-muted)' }}>Loading…</div>
      ) : activities.length === 0 && waiting > 0 ? (
        <EmptyState icon="timeline" title={`${waiting.toLocaleString()} ${waiting === 1 ? 'capture' : 'captures'} from this day ${waiting === 1 ? 'is' : 'are'} waiting for your AI model`}>
          They'll show up here once it has read them.
        </EmptyState>
      ) : activities.length === 0 ? (
        <EmptyState icon="timeline" title={`No activity recorded for ${selectedDate}`} />
      ) : filtered.length === 0 ? (
        <EmptyState icon="insights" title="No activities match the current filters">
          <Button variant="soft" onClick={clearFilters}>Clear filters</Button>
        </EmptyState>
      ) : (
        <div style={{ flex: 1, minHeight: 0, display: 'flex', gap: 'var(--k-space-lg)' }}>
          <div style={{ flex: '0 0 auto', display: 'flex', flexDirection: 'column', gap: 2, paddingTop: 'var(--k-space-sm)', paddingRight: 'var(--k-space-md)', borderRight: '1px solid var(--k-rule)', overflowY: 'auto' }}>
            {railHours.map(h => (
              <HourTick key={h} hour={h} has={byHour.has(h)} count={byHour.get(h)?.length ?? 0}
                color={hourColor(h)}
                isActive={activeHour === h} onClick={() => goToHour(h)} />
            ))}
          </div>
          <div ref={scrollRef} style={{ flex: 1, minHeight: 0, overflowY: 'auto', paddingRight: 'var(--k-space-sm)' }}>
            {activeHours.map(h => (
              <section key={h} ref={el => setHourRef(h, el)} style={{ marginBottom: 'var(--k-space-md)' }}>
                <div style={{ position: 'sticky', top: 0, background: 'var(--k-bg)', zIndex: 1, display: 'flex', alignItems: 'center', gap: 'var(--k-space-sm)', padding: 'var(--k-space-xs) 0' }}>
                  <span style={{ fontSize: 10, letterSpacing: '0.1em', fontFamily: 'var(--k-font-mono)', color: activeHour === h ? 'var(--k-accent)' : 'var(--k-dim)', transition: 'color 0.2s ease' }}>{fmtHour(h)}</span>
                  <span style={{ flex: 1, height: 1, background: activeHour === h ? 'var(--k-accent)' : 'var(--k-rule)', transition: 'background 0.2s ease' }} />
                </div>
                <div className="k-tl-list">
                  {byHour.get(h)!.map(act => (
                    <TimelineRow key={act.id} act={act} selected={selected?.id === act.id} onToggle={toggleRow} />
                  ))}
                </div>
              </section>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

// ── Filters: search plus Category / State chips ───────────────────────────────
function TimelineFilters({ search, setSearch, categoryFilter, setCategoryFilter, stateFilter, setStateFilter, presentCategories, presentStates }: {
  search: string; setSearch: (v: string) => void
  categoryFilter: string | null; setCategoryFilter: (v: never | null) => void
  stateFilter: string | null; setStateFilter: (v: never | null) => void
  presentCategories: Set<string | null>; presentStates: Set<string | null>
}) {
  return (
    <section aria-label="Filters" className="k-tl-panel" style={TOP_ROW_ITEM}>
      <label className="k-tl-search" data-active={search ? 'true' : undefined}>
        <Icon name="search" size={15} />
        <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search activities…" aria-label="Search activities" />
      </label>
      <div className="k-tl-filters">
        <SectionLabel>Category</SectionLabel>
        <ChipScroller label="Category" gap={6}>
          {ALL_CATEGORIES.map(c => (
            <FilterChip key={c} label={c} color={catVar(c)} active={categoryFilter === c} present={presentCategories.has(c)}
              onClick={() => setCategoryFilter((categoryFilter === c ? null : c) as never)} />
          ))}
        </ChipScroller>
        <SectionLabel>State</SectionLabel>
        <ChipScroller label="State" gap={6}>
          {ALL_STATES.map(s => (
            <FilterChip key={s} label={s === 'in-meeting' ? 'meeting' : s} color={stateVar(s)} active={stateFilter === s} present={presentStates.has(s)}
              onClick={() => setStateFilter((stateFilter === s ? null : s) as never)} />
          ))}
        </ChipScroller>
      </div>
    </section>
  )
}

function FilterChip({ label, color, active, present, onClick }: {
  label: string; color: string; active: boolean; present: boolean; onClick: () => void
}) {
  return (
    <button type="button" className="k-fchip" style={tint(color)} aria-pressed={active} disabled={!present} onClick={onClick}>
      <span aria-hidden="true" className="k-dot" />{label}
    </button>
  )
}

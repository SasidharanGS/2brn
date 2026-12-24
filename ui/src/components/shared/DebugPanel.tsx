import React, { useState, useLayoutEffect, useRef, useCallback } from 'react'
import { useDebugLogs, useDebugStatus } from '../../hooks/useDebugData'
import type { LogLine } from '../../api/types'
import { SectionLabel } from '../../ui-kit'

interface Props {
  onClose: () => void
}

type Tab = 'logs' | 'status'
type LevelFilter = 'INFO' | 'WARNING' | 'ERROR'

const MIN_WIDTH = 220
const MAX_WIDTH = 700
const DEFAULT_WIDTH = 320

export default function DebugPanel({ onClose }: Props) {
  const [tab, setTab] = useState<Tab>('logs')
  const [filters, setFilters] = useState<Set<LevelFilter>>(
    new Set(['INFO', 'WARNING', 'ERROR'])
  )
  /** Key of the newest line when 'clear' was pressed: only later lines show. */
  const [clearedAt, setClearedAt] = useState<string | null>(null)
  const [width, setWidth] = useState(DEFAULT_WIDTH)
  const isDragging = useRef(false)
  const startX = useRef(0)
  const startWidth = useRef(DEFAULT_WIDTH)

  const handleDragMouseDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault()
    isDragging.current = true
    startX.current = e.clientX
    startWidth.current = width

    function onMouseMove(ev: MouseEvent) {
      if (!isDragging.current) return
      // Dragging left increases width (panel is on the right)
      const delta = startX.current - ev.clientX
      const next = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, startWidth.current + delta))
      setWidth(next)
    }

    function onMouseUp() {
      isDragging.current = false
      document.removeEventListener('mousemove', onMouseMove)
      document.removeEventListener('mouseup', onMouseUp)
    }

    document.addEventListener('mousemove', onMouseMove)
    document.addEventListener('mouseup', onMouseUp)
  }, [width])

  const logsData   = useDebugLogs(tab === 'logs')
  // Always on while the panel is open: the header dot shows daemon health on both tabs.
  const statusData = useDebugStatus(true)

  const lines = withKeys(logsData?.lines ?? [])
  // Not found (never cleared, or scrolled out of the daemon's window) means show all.
  const visible = lines
    .slice(lines.findIndex(l => l.key === clearedAt) + 1)
    .filter(l => filters.has(l.level as LevelFilter))

  function toggleFilter(f: LevelFilter) {
    setFilters(prev => {
      const next = new Set(prev)
      if (next.has(f)) next.delete(f)
      else next.add(f)
      return next
    })
  }

  // ── Header dot: daemon health ─────────────────────────────────
  const daemonStatus = statusData?.daemon?.status
  const dotColour = daemonStatus === 'capturing'
    ? 'var(--k-health-ok)'
    : daemonStatus === 'paused'
    ? 'var(--k-health-warn)'
    : 'var(--k-health-err)'

  return (
    <aside className="k-side-panel k-debug" style={{ width }} aria-label="Debug">
      {/* Drag handle — left edge */}
      <div onMouseDown={handleDragMouseDown} className="k-debug-resize" title="Drag to resize" />

      {/* Header */}
      <div className="k-debug-bar">
        <span aria-hidden="true" style={{ width: 6, height: 6, borderRadius: '50%', background: dotColour }} />
        <span className="k-debug-title">debug</span>
        <button type="button" onClick={onClose} className="k-debug-quiet">close</button>
      </div>

      {/* Tabs */}
      <div className="k-debug-tabs" role="tablist">
        {(['logs', 'status'] as Tab[]).map(t => (
          <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)} className="k-debug-tab">
            {t}
          </button>
        ))}
      </div>

      {/* Body */}
      {tab === 'logs' && <LogList lines={visible} />}

      {tab === 'status' && (
        <div className="k-debug-body">
          {!statusData ? (
            <p style={{ margin: 0, color: 'var(--k-dim)' }}>loading…</p>
          ) : (
            <>
              <StatusSection label="daemon">
                <StatusRow k="status" v={statusData.daemon.status} tone={statusData.daemon.status === 'capturing' ? 'ok' : 'warn'} />
                <StatusRow k="captures today" v={String(statusData.daemon.capture_count_today)} tone="strong" />
                <StatusRow k="last capture" v={statusData.daemon.last_captured_at ? statusData.daemon.last_captured_at.slice(11, 19) : '—'} />
                <StatusRow k="paused" v={String(statusData.daemon.paused)} />
              </StatusSection>

              <StatusSection label="gateway">
                <StatusRow k="url" v={statusData.gateway.url} />
                <StatusRow k="reachable" v={statusData.gateway.reachable ? '● yes' : '● no'} tone={statusData.gateway.reachable ? 'ok' : 'err'} />
                <StatusRow k="model" v={statusData.gateway.model} />
              </StatusSection>

              <StatusSection label="search index">
                <StatusRow k="activity memories" v={statusData.search_index.activity_memories.toLocaleString()} tone="strong" />
                <StatusRow k="note memories" v={statusData.search_index.note_memories.toLocaleString()} tone="strong" />
              </StatusSection>

              <StatusSection label="last error">
                {statusData.last_error ? (
                  <>
                    <StatusRow k="msg" v={statusData.last_error.msg} tone="err" />
                    <StatusRow k="at" v={statusData.last_error.ts} />
                  </>
                ) : (
                  <StatusRow k="none" v="—" />
                )}
              </StatusSection>
            </>
          )}
        </div>
      )}

      {/* Footer — level filters and clear, logs tab only */}
      {tab === 'logs' && (
        <div className="k-debug-foot">
          {(['INFO', 'WARNING', 'ERROR'] as LevelFilter[]).map(f => (
            <button key={f} type="button" onClick={() => toggleFilter(f)} aria-pressed={filters.has(f)} className="k-debug-level">
              {f === 'INFO' ? 'inf' : f === 'WARNING' ? 'wrn' : 'err'}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setClearedAt(lines.at(-1)?.key ?? null)}
            className="k-debug-quiet"
          >
            clear
          </button>
        </div>
      )}
    </aside>
  )
}

// ── Small helpers ────────────────────────────────────────────────────────────

type KeyedLine = LogLine & { key: string }

/** Give each line a key that survives polling, so React keeps its row (and any
 *  selected text). Identical lines in the same second are told apart by number. */
function withKeys(lines: LogLine[]): KeyedLine[] {
  const seen = new Map<string, number>()
  return lines.map(line => {
    const id = `${line.ts}|${line.level}|${line.msg}`
    const n = seen.get(id) ?? 0
    seen.set(id, n + 1)
    return { ...line, key: `${id}|${n}` }
  })
}

/** The log rows. Stays at the newest line unless the user has scrolled up. */
function LogList({ lines }: { lines: KeyedLine[] }) {
  const ref = useRef<HTMLDivElement>(null)
  const atBottom = useRef(true)
  useLayoutEffect(() => {
    const el = ref.current
    if (el && atBottom.current) el.scrollTop = el.scrollHeight
  })
  return (
    <div
      ref={ref}
      onScroll={e => {
        const el = e.currentTarget
        atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 8
      }}
      className="k-debug-body"
    >
      {lines.map(line => (
        <div key={line.key} className="k-debug-line">
          <span className="k-debug-ts">{line.ts}</span>
          <span className="k-debug-lvl" data-level={line.level}>{line.level.slice(0, 3)}</span>
          <span className="k-debug-msg">{line.msg}</span>
        </div>
      ))}
    </div>
  )
}

function StatusSection({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="k-debug-section">
      <SectionLabel style={{ marginBottom: 4 }}>{label}</SectionLabel>
      {children}
    </div>
  )
}

function StatusRow({ k, v, tone }: { k: string; v: string; tone?: 'strong' | 'ok' | 'warn' | 'err' }) {
  return (
    <div className="k-debug-row" data-tone={tone}>
      <span>{k}</span>
      <span>{v}</span>
    </div>
  )
}

import React, { useState, useEffect, useRef, useCallback } from 'react'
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
const MAX_LOG_ROWS = 200

/* ── Helpers for imperative log rendering ─────────────────────── */

/** Content-based fingerprint: two lines are the same iff ts+level+msg match. */
function logFingerprint(line: LogLine): string {
  return `${line.ts}|${line.level}|${line.msg}`
}

/** Check whether the user has an active text selection inside a container. */
function hasSelectionIn(container: HTMLElement): boolean {
  const sel = window.getSelection()
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) return false
  return container.contains(sel.anchorNode)
}

/** Create a DOM element for a single log row (styled by .k-debug-* in kit.css). */
function createLogRowEl(line: LogLine): HTMLDivElement {
  const row = document.createElement('div')
  row.className = 'k-debug-line'

  const tsSpan = document.createElement('span')
  tsSpan.className = 'k-debug-ts'
  tsSpan.textContent = line.ts

  const levelSpan = document.createElement('span')
  levelSpan.className = 'k-debug-lvl'
  levelSpan.dataset.level = line.level
  levelSpan.textContent = line.level.slice(0, 3)

  const msgSpan = document.createElement('span')
  msgSpan.className = 'k-debug-msg'
  msgSpan.textContent = line.msg

  row.appendChild(tsSpan)
  row.appendChild(levelSpan)
  row.appendChild(msgSpan)
  return row
}

export default function DebugPanel({ onClose }: Props) {
  const [tab, setTab] = useState<Tab>('logs')
  const [filters, setFilters] = useState<Set<LevelFilter>>(
    new Set(['INFO', 'WARNING', 'ERROR'])
  )
  const [cleared, setCleared] = useState(false)
  const [width, setWidth] = useState(DEFAULT_WIDTH)
  const isDragging = useRef(false)
  const startX = useRef(0)
  const startWidth = useRef(DEFAULT_WIDTH)
  const scrollRef = useRef<HTMLDivElement>(null)
  const userScrolledUp = useRef(false)
  /** Ordered fingerprints of every line we've appended to the DOM. */
  const renderedFingerprintsRef = useRef<string[]>([])
  const clearedTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => () => { if (clearedTimerRef.current) clearTimeout(clearedTimerRef.current) }, [])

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

  // ── Imperatively sync log rows into the DOM ───────────────────
  // React re-rendering destroys all DOM nodes and kills the browser's
  // text selection.  Instead we manage the row elements ourselves:
  //   • Compare fingerprints to find genuinely new tail lines
  //   • appendChild only those new lines (existing nodes untouched)
  //   • Prune old rows from the top, skipping any that hold a selection
  //   • Adjust scrollTop so the user's view doesn't jump
  useEffect(() => {
    const container = scrollRef.current
    if (!container) return

    if (cleared) {
      container.innerHTML = ''
      renderedFingerprintsRef.current = []
      return
    }

    const allLines: LogLine[] = logsData?.lines ?? []
    const visibleLines = allLines.filter(l => filters.has(l.level as LevelFilter))
    const incomingFps = visibleLines.map(logFingerprint)

    // ── Find overlap ──────────────────────────────────────────
    // The server returns a sliding window of the last N lines.
    // We need to find where the incoming batch overlaps with what
    // we've already rendered, then only append the new tail.
    const rendered = renderedFingerprintsRef.current
    let newStartIdx = 0 // index into incomingFps where new lines begin

    if (rendered.length > 0) {
      // Find the last rendered fingerprint in the incoming batch
      const lastRendered = rendered[rendered.length - 1]
      // Search backward from the end of incoming for efficiency
      let matchIdx = -1
      for (let i = incomingFps.length - 1; i >= 0; i--) {
        if (incomingFps[i] === lastRendered) {
          matchIdx = i
          break
        }
      }
      if (matchIdx >= 0) {
        // Everything after matchIdx is new
        newStartIdx = matchIdx + 1
      } else {
        // No overlap at all — server window jumped past our buffer.
        // Wipe and re-render everything.
        container.innerHTML = ''
        rendered.length = 0
        newStartIdx = 0
      }
    }

    if (newStartIdx >= incomingFps.length) {
      // Nothing new — skip entirely
      return
    }

    // ── Measure state before mutating ─────────────────────────
    const selectionActive = hasSelectionIn(container)
    const scrollBefore = container.scrollTop
    const scrollHeightBefore = container.scrollHeight

    // ── Append new rows ───────────────────────────────────────
    for (let i = newStartIdx; i < visibleLines.length; i++) {
      const el = createLogRowEl(visibleLines[i])
      container.appendChild(el)
      rendered.push(incomingFps[i])
    }

    // ── Prune old rows from top ───────────────────────────────
    while (container.children.length > MAX_LOG_ROWS) {
      const first = container.firstElementChild
      if (!first) break
      // Don't remove rows that are part of the user's selection
      if (selectionActive) {
        const sel = window.getSelection()
        if (sel && (first.contains(sel.anchorNode) || first.contains(sel.focusNode))) {
          break
        }
      }
      container.removeChild(first)
      rendered.shift()
    }

    // ── Scroll anchoring ──────────────────────────────────────
    const scrollHeightAfter = container.scrollHeight
    const heightDelta = scrollHeightAfter - scrollHeightBefore

    if (selectionActive) {
      // Keep the selected text at the same visual position.
      // New rows were appended at the bottom → scrollHeight grew.
      // If we also pruned from the top → content shifted up.
      // Adjust scrollTop to compensate for both.
      container.scrollTop = scrollBefore + heightDelta
    } else if (!userScrolledUp.current) {
      container.scrollTop = container.scrollHeight
    }
  }, [logsData, cleared, filters])

  function handleScroll() {
    const el = scrollRef.current
    if (!el) return
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 8
    userScrolledUp.current = !atBottom
  }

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
      {tab === 'logs' && (
        // Log rows are imperatively managed — see useEffect above.
        // React never touches the children of this div.
        <div ref={scrollRef} onScroll={handleScroll} className="k-debug-body" />
      )}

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
            onClick={() => {
              setCleared(true)
              if (clearedTimerRef.current) clearTimeout(clearedTimerRef.current)
              clearedTimerRef.current = setTimeout(() => setCleared(false), 2100)
            }}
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

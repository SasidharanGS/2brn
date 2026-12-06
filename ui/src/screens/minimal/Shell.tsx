import { useState, type ReactNode } from 'react'
import Sidebar from './chrome/Sidebar'
import TitleBar from './chrome/TitleBar'
import TopBar from './chrome/TopBar'
import CalendarPanel from '../../components/shared/CalendarPanel'
import DebugPanel from '../../components/shared/DebugPanel'

// Minimal app chrome: full-width 38px title bar (wordmark + window drag region),
// then a fixed sidebar, a 40px status strip spanning the area right of it,
// routed content, and the shared calendar / debug side panels.

export default function Shell({ calendarApplies, children }: { calendarApplies: boolean; children: ReactNode }) {
  // Open by default, as in modern: it's how you pick the day being viewed.
  const [calendarOpen, setCalendarOpen] = useState(true)
  const [debugOpen, setDebugOpen] = useState(false)
  const calOpen = calendarApplies && calendarOpen

  return (
    <div style={{
      display: 'flex', flexDirection: 'column', height: '100vh', overflow: 'hidden',
      background: 'var(--bg)', color: 'var(--fg)',
    }}>
      <TitleBar />
      <div style={{ flex: 1, minHeight: 0, display: 'flex' }}>
        <Sidebar
          calendarApplies={calendarApplies}
          calendarOpen={calOpen}
          onToggleCalendar={() => setCalendarOpen(v => !v)}
          debugOpen={debugOpen}
          onToggleDebug={() => setDebugOpen(v => !v)}
        />
        <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column' }}>
          <TopBar />
          <div style={{ flex: 1, minHeight: 0, display: 'flex' }}>
            <main style={{ flex: 1, minWidth: 0, overflowY: 'auto' }}>
              {children}
            </main>
            {calOpen && <CalendarPanel onClose={() => setCalendarOpen(false)} />}
            {debugOpen && <DebugPanel onClose={() => setDebugOpen(false)} />}
          </div>
        </div>
      </div>
    </div>
  )
}

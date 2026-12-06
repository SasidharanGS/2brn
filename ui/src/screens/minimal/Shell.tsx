import { useState, type ReactNode } from 'react'
import Sidebar from './chrome/Sidebar'
import TitleBar from './chrome/TitleBar'
import TopBar from './chrome/TopBar'
import CalendarPanel from './chrome/CalendarPanel'
import DebugPanel from './chrome/DebugPanel'

// Minimal app chrome: full-width 38px title bar (wordmark + window drag region),
// then a fixed sidebar, a 40px status strip spanning the area right of it,
// routed content, optional 300px right panels.

export default function Shell({ calendarApplies, children }: { calendarApplies: boolean; children: ReactNode }) {
  const [calendarOpen, setCalendarOpen] = useState(false)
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

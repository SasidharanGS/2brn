import { useState, type ReactNode } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import CalendarPanel from '../components/shared/CalendarPanel'
import DaemonStatus from '../components/shared/DaemonStatus'
import DebugPanel from '../components/shared/DebugPanel'
import { useTopBarStats } from '../hooks/useTopBarStats'
import { ROUTES, type AppRoute } from '../theme/routes'
import { useTheme, type ThemeMode } from '../theme/ThemeContext'
import { TileIcon, type IconName } from '../ui-kit'
import { catVar, stateVar, tint } from '../utils/design'
import { fmtDur } from '../utils/time'

const MODES: { mode: ThemeMode; icon: IconName; label: string }[] = [
  { mode: 'light',  icon: 'sun',     label: 'light mode'  },
  { mode: 'system', icon: 'monitor', label: 'system mode' },
  { mode: 'dark',   icon: 'moon',    label: 'dark mode'   },
]

function StatusStrip() {
  const { mode, setMode } = useTheme()
  const { topState, topCategory, observed, focusPct } = useTopBarStats()
  const onHome = useLocation().pathname === '/' // Home shows the same figures, larger
  return (
    <header className="k-strip">
      {!onHome && (
        <>
          <div className="k-stat">now <b className="k-tag k-stat-now" style={tint(stateVar(topState))}>{topState ?? '—'}</b></div>
          <div className="k-stat k-stat--extra">top <b className="k-tag" style={tint(catVar(topCategory))}>{topCategory ?? '—'}</b></div>
          <div className="k-stat k-stat--extra">screen <b>{observed > 0 ? fmtDur(observed) : '—'}</b></div>
          <div className="k-stat k-stat--extra">focused <b data-tone={focusPct === null ? undefined : focusPct > 50 ? 'ok' : focusPct > 25 ? 'warn' : undefined}>{focusPct === null ? '—' : `${focusPct}%`}</b></div>
        </>
      )}
      <div className="k-modes" role="group" aria-label="light or dark">
        {MODES.map(m => (
          <button key={m.mode} type="button" title={m.label} aria-label={m.label} aria-pressed={mode === m.mode} onClick={() => setMode(m.mode)}>
            <TileIcon name={m.icon} />
          </button>
        ))}
      </div>
    </header>
  )
}

function PanelButton({ icon, label, open, onClick }: { icon: IconName; label: string; open: boolean; onClick: () => void }) {
  return (
    <button type="button" className="k-panel-btn" aria-label={label} aria-pressed={open} onClick={onClick}>
      <TileIcon name={icon} /><span className="k-nav-label" aria-hidden="true">{label}</span>
    </button>
  )
}

function NavItem({ to, screen, end }: AppRoute) {
  return (
    <NavLink to={to} end={end} className="k-nav" aria-label={screen}>
      <TileIcon name={screen} /><span className="k-nav-label" aria-hidden="true">{screen}</span>
    </NavLink>
  )
}

const MORE = ROUTES.filter(r => r.inMore)

/** The screens you need less often. Opens by itself when you're on one of them. */
function MoreGroup() {
  const { pathname } = useLocation()
  const inside = MORE.some(r => r.to === pathname)
  const [choice, setChoice] = useState({ inside, open: inside })
  // Going in or out of the group forgets a click made before, but going out leaves it open
  const open = choice.inside === inside ? choice.open : inside || choice.open
  return (
    <>
      <button type="button" className="k-nav" aria-expanded={open} aria-controls="nav-more" aria-label="more" onClick={() => setChoice({ inside, open: !open })}>
        <TileIcon name={open ? 'chevronD' : 'chevronR'} /><span className="k-nav-label" aria-hidden="true">more</span>
      </button>
      <div id="nav-more" className="k-nav-group" hidden={!open}>{MORE.map(r => <NavItem key={r.to} {...r} />)}</div>
    </>
  )
}

/** The window around every screen: title bar, sidebar, status strip, calendar and debug panels. */
export default function Shell({ calendarApplies, children }: { calendarApplies: boolean; children: ReactNode }) {
  const [calendarOpen, setCalendarOpen] = useState(true)
  const [debugOpen, setDebugOpen] = useState(false)
  return (
    <div className="k-shell">
      <div className="k-titlebar">2<span>brn</span></div>
      <div className="k-shell-body">
        <aside className="k-sidebar">
          <nav>
            {ROUTES.filter(r => !r.inMore).map(r => <NavItem key={r.to} {...r} />)}
            <MoreGroup />
          </nav>
          {calendarApplies && <PanelButton icon="calendar" label="calendar" open={calendarOpen} onClick={() => setCalendarOpen(o => !o)} />}
          <PanelButton icon="dot" label="debug" open={debugOpen} onClick={() => setDebugOpen(o => !o)} />
          <DaemonStatus />
        </aside>
        <div className="k-shell-main">
          <StatusStrip />
          <div className="k-shell-body">
            <main>{children}</main>
            {calendarApplies && calendarOpen && <CalendarPanel onClose={() => setCalendarOpen(false)} />}
            {debugOpen && <DebugPanel onClose={() => setDebugOpen(false)} />}
          </div>
        </div>
      </div>
    </div>
  )
}

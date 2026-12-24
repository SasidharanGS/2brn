import { useEffect } from 'react'
import { Routes, Route, useLocation, useNavigate } from 'react-router-dom'
import DaemonBanner from './components/shared/DaemonBanner'
import ErrorBoundary from './components/shared/ErrorBoundary'
import { DateProvider } from './context/DateContext'
import { ChatSessionProvider } from './context/ChatContext'
import { useTheme } from './theme/ThemeContext'
import { KitProvider } from './ui-kit'
import { SCREENS } from './theme/registry'
import { ROUTES } from './theme/routes'
import { useFirstRun } from './hooks/useFirstRun'
import Setup from './screens/Setup'
import Shell from './screens/Shell'

export default function App() {
  const location = useLocation()
  const navigate = useNavigate()
  const { skin } = useTheme()
  const firstRun = useFirstRun()

  useEffect(() => {
    window.electronAPI.getPlatform().then(platform => {
      document.documentElement.classList.toggle('macos', platform === 'darwin')
    })
  }, [])

  // The wizard lives at /setup (full window, no app chrome) so it stays up
  // until finished even once a provider is saved part-way through.
  useEffect(() => {
    if (firstRun.needed) navigate('/setup', { replace: true })
  }, [firstRun.needed, navigate])

  if (location.pathname === '/setup') {
    return (
      <KitProvider skin={skin}>
        <Setup onDone={() => { firstRun.finish(); navigate('/', { replace: true }) }} />
      </KitProvider>
    )
  }

  const calendarApplies =
    ROUTES.find(r => r.to === location.pathname || (r.end && location.pathname === '/'))?.hasCalendar ?? false

  return (
    <KitProvider skin={skin}>
      <DateProvider>
        <ChatSessionProvider>
          {/* A screen that crashes keeps the sidebar; this outer one is for the sidebar and panels */}
          <ErrorBoundary>
            <Shell calendarApplies={calendarApplies}>
              <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
                <DaemonBanner />
                <div style={{ flex: 1, minHeight: 0, overflowY: 'auto' }}>
                  <ErrorBoundary>
                    <Routes>
                      {ROUTES.map(({ to, screen }) => {
                        const Screen = SCREENS[screen]
                        return <Route key={to} path={to} element={<Screen />} />
                      })}
                    </Routes>
                  </ErrorBoundary>
                </div>
              </div>
            </Shell>
          </ErrorBoundary>
        </ChatSessionProvider>
      </DateProvider>
    </KitProvider>
  )
}

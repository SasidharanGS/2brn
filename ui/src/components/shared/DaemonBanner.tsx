import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useDaemonStatus } from '../../hooks/useDaemonStatus'
import { useRestartDaemon } from '../../hooks/useRestartDaemon'
import { Button } from '../../ui-kit'

// The window opens before the daemon is ready, so at first no answer means it's starting.
const STARTUP_MS = 20_000

/** Says above every screen that the daemon isn't answering, and refreshes the screens
 *  when it is back. */
export default function DaemonBanner() {
  const qc = useQueryClient()
  const { down } = useDaemonStatus()
  const { restart, restarting } = useRestartDaemon()
  const [launching, setLaunching] = useState(true)
  const [owned, setOwned] = useState(false)
  const starting = launching || restarting

  useEffect(() => {
    const timer = setTimeout(() => setLaunching(false), STARTUP_MS)
    return () => clearTimeout(timer)
  }, [])

  useEffect(() => {
    if (!down) return
    return () => { void qc.invalidateQueries() }
  }, [down, qc])

  useEffect(() => {
    if (down && !starting) void window.electronAPI.isDaemonOwned().then(setOwned)
  }, [down, starting])

  // The status region is always there: screen readers only announce text added to one.
  return (
    <div role="status">
      {down && (
        <div className="k-notice k-daemon-banner">
          {starting
            ? "Starting 2brn's background service…"
            : "2brn's background service isn't running, so nothing is being recorded."}
          {!starting && owned && <Button onClick={() => restart()}>Restart</Button>}
        </div>
      )}
    </div>
  )
}

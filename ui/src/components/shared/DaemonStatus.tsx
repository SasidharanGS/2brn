import { useDaemonStatus } from '../../hooks/useDaemonStatus'

// New captures wait a few seconds for the model too, so a handful is no backlog.
const BACKLOG_FROM = 6

/** The sidebar's last lines: what the daemon is doing, and how many captures the model
 *  still has to describe. */
export default function DaemonStatus() {
  const { status } = useDaemonStatus()
  const waiting = status?.unclassified_count ?? 0
  const text = status ? `${status.status} · ${status.capture_count_today.toLocaleString()}` : 'offline'
  return (
    <div className="k-daemon" data-status={status?.status} title={text}>
      <div className="k-daemon-status"><span className="k-nav-label">{text}</span></div>
      {waiting >= BACKLOG_FROM && (
        <div className="k-daemon-waiting k-nav-label" title="Captures waiting for your AI model">
          catching up, {waiting.toLocaleString()} left
        </div>
      )}
    </div>
  )
}

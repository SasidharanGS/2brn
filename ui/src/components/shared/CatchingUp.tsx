// New captures wait a few seconds for the model too, so a handful is no backlog.
const BACKLOG_FROM = 6

/** Under the capture status: how many captures the model still has to describe. */
export default function CatchingUp({ waiting = 0 }: { waiting?: number }) {
  if (waiting < BACKLOG_FROM) return null
  return (
    <div className="m-cap-label" title="Captures waiting for your AI model" style={{
      marginTop: 'var(--k-space-2xs)', fontSize: 'var(--k-text-label)',
      fontFamily: 'var(--k-font)', color: 'var(--k-muted)',
    }}>
      catching up, {waiting.toLocaleString()} left
    </div>
  )
}

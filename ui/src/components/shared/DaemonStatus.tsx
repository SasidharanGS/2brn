import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import { queryKeys } from '../../api/queryKeys'
import { BACKLOG_FROM, useDaemonStatus } from '../../hooks/useDaemonStatus'

/** The sidebar's last lines: what the daemon is doing, and how many captures the model
 *  still has to describe. */
export default function DaemonStatus() {
  const { status } = useDaemonStatus()
  const { data: settings } = useQuery({ queryKey: queryKeys.settings(), queryFn: api.getSettings })
  const noModel = !!settings && !settings.chat_provider.model
  const waiting = status?.unclassified_count ?? 0
  const text = status ? `${status.status} · ${status.capture_count_today.toLocaleString()}` : 'offline'
  return (
    <div className="k-daemon" data-status={status?.status} title={text}>
      <div className="k-daemon-status"><span className="k-nav-label">{text}</span></div>
      {waiting >= BACKLOG_FROM && (
        <div className="k-daemon-waiting k-nav-label" title="Captures your AI model hasn't described yet">
          {noModel ? `${waiting.toLocaleString()} waiting for an AI model` : `catching up, ${waiting.toLocaleString()} left`}
        </div>
      )}
    </div>
  )
}

import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { queryKeys } from '../api/queryKeys'
import { isRestartPending, lanStatus } from '../lib/lanStatus'

/** How often to re-check while a restart is pending. */
const RESTART_POLL_MS = 3000

/**
 * `/connection-info` plus its derived LAN status, shared by Settings and Devices.
 *
 * While the saved LAN setting and the daemon's actual bind disagree (a restart is
 * pending), poll so the screen notices the restart on its own — whether it came from
 * the in-app button or from launchd/the terminal — instead of showing a stale
 * "restart needed" until the 30s staleTime expires.
 */
export function useConnectionInfo() {
  const query = useQuery({
    queryKey: queryKeys.connectionInfo(),
    queryFn: api.getConnectionInfo,
    refetchInterval: q => (isRestartPending(lanStatus(q.state.data, q.state.status)) ? RESTART_POLL_MS : false),
  })
  return { connInfo: query.data, lan: lanStatus(query.data, query.status) }
}

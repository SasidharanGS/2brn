import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { queryKeys } from '../api/queryKeys'

/** New captures wait a few seconds for the model too, so a handful is no backlog. */
export const BACKLOG_FROM = 6

/** Live daemon status. `status` is undefined while the daemon doesn't answer (the query
 *  itself keeps its last answer); `down` is true from the first request that failed. */
export function useDaemonStatus() {
  const { data, isError, errorUpdateCount } = useQuery({
    queryKey: queryKeys.status(),
    queryFn: api.getStatus,
    refetchInterval: q => (q.state.status === 'success' ? 5_000 : 2_000),
    retry: false,
  })
  const status = isError ? undefined : data
  return { status, down: !status && errorUpdateCount > 0 }
}

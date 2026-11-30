import { useCallback, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { queryKeys } from '../api/queryKeys'
import { isSetupDone, markSetupDone } from '../lib/setup'

/** Whether to show the setup wizard on launch: no chat provider is configured
 *  and the user hasn't finished or skipped setup on this install. */
export function useFirstRun() {
  const [done, setDone] = useState(isSetupDone)
  // Keep retrying: on a first launch the daemon can still be starting up.
  const { data: settings } = useQuery({
    queryKey: queryKeys.settings(), queryFn: api.getSettings, retry: true, enabled: !done,
  })
  const finish = useCallback(() => { markSetupDone(); setDone(true) }, [])
  return { needed: !done && !!settings && !settings.chat_provider.model, finish }
}

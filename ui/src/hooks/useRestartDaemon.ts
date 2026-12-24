import { useIsMutating, useMutation, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'

const KEY = ['restart-daemon']
const ANSWER_WITHIN_MS = 30_000

/** Restart the daemon and wait until it answers. `restarting` is shared, so Settings and
 *  the banner agree whichever of them started it. */
export function useRestartDaemon() {
  const qc = useQueryClient()
  const { mutate: restart } = useMutation({
    mutationKey: KEY,
    mutationFn: async () => {
      const { ok } = await window.electronAPI.restartDaemon()
      if (!ok) throw new Error('not restarted')
      const deadline = Date.now() + ANSWER_WITHIN_MS
      for (;;) {
        try {
          return await api.getStatus()
        } catch (e) {
          if (Date.now() >= deadline) throw e
          await new Promise(r => setTimeout(r, 1000))
        }
      }
    },
    onSuccess: () => { void qc.invalidateQueries() },
  })
  return { restart, restarting: useIsMutating({ mutationKey: KEY }) > 0 }
}

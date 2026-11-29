import type { ConnectionInfo } from '../api/types'

/**
 * Can a phone on the LAN reach the daemon right now, and if not, why?
 *
 * - `unknown`        — connection info hasn't loaded (or the request failed): say nothing
 * - `off`            — LAN access isn't enabled
 * - `restart-on`     — enabled in settings, but the daemon is still loopback-only
 * - `restart-off`    — disabled in settings, but the daemon is still listening on the LAN
 * - `no-address`     — listening on the LAN, but this machine has no LAN IP
 * - `ready`          — reachable at a LAN URL
 */
export type LanStatus = 'unknown' | 'off' | 'restart-on' | 'restart-off' | 'no-address' | 'ready'

/** TanStack query status, so a failed fetch isn't mistaken for "LAN off". */
type QueryStatus = 'pending' | 'error' | 'success'

export function lanStatus(info: ConnectionInfo | undefined, status: QueryStatus = 'success'): LanStatus {
  if (!info || status === 'error') return 'unknown'
  // Older daemons don't send lan_configured; treat the bind state as the setting.
  const configured = info.lan_configured ?? info.lan_access
  if (configured && !info.lan_access) return 'restart-on'
  if (!configured && info.lan_access) return 'restart-off'
  if (!info.lan_access) return 'off'
  return info.lan_urls.length > 0 ? 'ready' : 'no-address'
}

/** The saved setting and the live bind disagree until the daemon restarts. */
export function isRestartPending(s: LanStatus): boolean {
  return s === 'restart-on' || s === 'restart-off'
}

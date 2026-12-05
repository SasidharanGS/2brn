// What the menu-bar icon shows and offers, as plain data (no Electron imports, so it's
// unit-testable). tray.ts turns this into the real Tray and menu.

/** null: the background service isn't answering. locked: screenshot encryption is on
 *  but its password isn't loaded, so nothing is being captured. unavailable: excluded apps
 *  can't be checked on this system (the daemon's unavailable_reason), so nothing is captured. */
export type CaptureState = {
  paused: boolean
  resumeAt: Date | null
  locked?: boolean
  unavailable?: string | null
} | null

export type TrayAction = 'pause' | 'pause-hour' | 'resume' | 'open' | 'quit'

export type TrayItem =
  | { kind: 'label'; label: string }
  | { kind: 'separator' }
  | { kind: 'action'; label: string; action: TrayAction }

const time = (d: Date) => d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

// Why capture is stopped where excluded apps can't be checked, by unavailable_reason.
const UNAVAILABLE_WHY: Record<string, string> = {
  wayland: "Wayland isn't supported yet, log in with an X11 session",
  gnome_extension: "2brn's GNOME extension is off: install it in Settings → Run setup again, then log out and back in",
  wayland_capture: 'screen capture on Wayland is coming soon',
}
const unavailableWhy = (reason: string) =>
  UNAVAILABLE_WHY[reason] ?? "can't see open windows to skip excluded apps"

export function trayTooltip(state: CaptureState): string {
  if (!state) return '2brn: background service not running'
  if (state.locked) return '2brn: stopped, screenshot password needed'
  if (state.unavailable && !state.paused) return `2brn: stopped, ${unavailableWhy(state.unavailable)}`
  return state.paused ? '2brn: paused' : '2brn: recording your screen'
}

export function trayItems(state: CaptureState): TrayItem[] {
  const controls: TrayItem[] = !state
    ? [{ kind: 'label', label: 'Background service not running' }]
    : state.locked
      ? [{ kind: 'label', label: 'Stopped: enter your screenshot password in Settings' }]
      : state.unavailable && !state.paused
      ? [{ kind: 'label', label: `Stopped: ${unavailableWhy(state.unavailable)}` }]
      : state.paused
      ? [
          { kind: 'label', label: state.resumeAt ? `Paused until ${time(state.resumeAt)}` : 'Paused' },
          { kind: 'separator' },
          { kind: 'action', label: 'Resume', action: 'resume' },
        ]
      : [
          { kind: 'label', label: 'Recording' },
          { kind: 'separator' },
          { kind: 'action', label: 'Pause', action: 'pause' },
          { kind: 'action', label: 'Pause for 1 hour', action: 'pause-hour' },
        ]
  return [
    ...controls,
    { kind: 'separator' },
    { kind: 'action', label: 'Open 2brn', action: 'open' },
    { kind: 'action', label: 'Quit 2brn', action: 'quit' },
  ]
}

import { useState } from 'react'
import { Badge, Button, Heading, Notice } from '../../ui-kit'
import { ScreenSharingNotice } from './ScreenSharingStep'

export type GnomeExtensionState = 'active' | 'installed' | 'missing'

// GNOME on Wayland only: install 2brn's GNOME extension, which tells 2brn which windows
// are open. Without it 2brn can't keep excluded apps out of screenshots, so it records
// nothing. GNOME loads a new extension only at the next login.
export default function GnomeExtensionStep({ state, onChange }: {
  state: GnomeExtensionState
  onChange: (state: GnomeExtensionState) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const install = async () => {
    setBusy(true)
    setError(null)
    try {
      const result = await window.electronAPI.installGnomeExtension()
      if (!result.ok) setError(result.error)
      onChange(await window.electronAPI.getGnomeExtension() ?? state)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Heading>Let 2brn see which windows are open</Heading>
      <p className="k-field-hint" style={{ marginTop: 0, fontSize: 'var(--k-text-body)' }}>
        GNOME doesn’t tell apps which windows are on screen, so on its own 2brn can’t tell when
        an app you’ve excluded, like your password manager, is showing. 2brn comes with a small
        GNOME extension that tells it each open window’s app, title and position, and nothing
        else. Until the extension is on, 2brn records nothing.
      </p>
      <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--k-space-sm)' }}>
        <span style={{ fontSize: 'var(--k-text-body)', color: 'var(--k-fg)' }}>Extension:</span>
        {state === 'active' ? <Badge tone="ok">On</Badge>
          : state === 'installed' ? <Badge>Installed, on after you log in again</Badge>
          : <Badge>Not installed</Badge>}
      </div>
      {state !== 'active' && (
        <div>
          <Button variant="primary" disabled={busy} onClick={() => { void install() }}>
            {state === 'installed' ? 'Install again' : 'Install the extension'}
          </Button>
        </div>
      )}
      {error && (
        <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-danger)' }}>
          Couldn’t install the extension: {error}
        </p>
      )}
      {state !== 'active' && (
        <Notice>
          GNOME only turns on a new extension when you log in. After installing it, log out and
          back in, and 2brn can see your windows.
        </Notice>
      )}
      <ScreenSharingNotice />
    </>
  )
}

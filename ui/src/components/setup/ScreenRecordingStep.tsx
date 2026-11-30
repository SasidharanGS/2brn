import { useEffect, useState } from 'react'
import { Badge, Button, Heading, Notice } from '../../ui-kit'

// macOS Screen Recording permission: explain it, open the right System Settings
// pane, and show the live grant state (polled while this step is on screen).
export default function ScreenRecordingStep() {
  const [status, setStatus] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    const check = () => {
      window.electronAPI.getScreenAccess()
        .then(s => { if (!cancelled) setStatus(s) })
        .catch(() => {})
    }
    check()
    const timer = setInterval(check, 2000)
    return () => { cancelled = true; clearInterval(timer) }
  }, [])

  const granted = status === 'granted'

  return (
    <>
      <Heading>Let 2brn see your screen</Heading>
      <p className="k-field-hint" style={{ marginTop: 0, fontSize: 'var(--k-text-body)' }}>
        2brn reads the text on your screen to understand what you’re working on, so macOS needs
        you to allow it under <strong>Screen Recording</strong>. Screenshots stay on this Mac.
      </p>
      <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--k-space-sm)' }}>
        <span style={{ fontSize: 'var(--k-text-body)', color: 'var(--k-fg)' }}>Permission:</span>
        {status === null ? <Badge>Checking…</Badge> : granted ? <Badge tone="ok">Allowed</Badge> : <Badge>Not allowed yet</Badge>}
      </div>
      {!granted && (
        <>
          <ol className="k-field-hint" style={{ marginTop: 0, paddingLeft: 20, display: 'flex', flexDirection: 'column', gap: 4 }}>
            <li>Click <strong>Open System Settings</strong>.</li>
            <li>Find <strong>2brn</strong> in the list and switch it on.</li>
            <li>If macOS offers <strong>Quit &amp; Reopen</strong>, choose it — or come back here and click <strong>Relaunch 2brn</strong>.</li>
          </ol>
          <div>
            <Button variant="primary" onClick={() => { void window.electronAPI.openScreenSettings() }}>Open System Settings</Button>
          </div>
        </>
      )}
      <Notice>
        macOS usually only applies this permission after 2brn restarts. If you’ve just allowed it,
        relaunch 2brn to put it into effect.
        <div style={{ marginTop: 'var(--k-space-sm)' }}>
          <Button onClick={() => { void window.electronAPI.relaunchApp() }}>Relaunch 2brn</Button>
        </div>
      </Notice>
    </>
  )
}

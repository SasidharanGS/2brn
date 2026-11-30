import { useEffect, useState } from 'react'
import { Section, SettingRow, Button } from '../../ui-kit'
import UpdateCheck from './UpdateCheck'

// Settings → "About & support": the app version plus the same two actions as the
// Help menu. 2brn never sends diagnostics on its own — they go to the clipboard
// for the user to read and paste into a bug report if they choose.
export default function AboutSupport() {
  const [version, setVersion] = useState<string | null>(null)
  const [copy, setCopy] = useState<'idle' | 'copying' | 'copied' | 'failed'>('idle')

  useEffect(() => {
    window.electronAPI.getAppVersion().then(setVersion).catch(() => setVersion(null))
  }, [])

  const copyDiagnostics = () => {
    setCopy('copying')
    window.electronAPI.copyDiagnostics().then(() => setCopy('copied'), () => setCopy('failed'))
  }

  return (
    <Section title="About & support">
      <SettingRow label="Version" hint="Include this when you report a bug.">
        <span style={{ fontFamily: 'var(--k-font-mono)', fontSize: 'var(--k-text-body)', color: 'var(--k-fg)' }}>
          {version ?? '—'}
        </span>
      </SettingRow>
      <UpdateCheck />
      <SettingRow
        label="Copy diagnostics"
        hint="Copies the app version, OS, daemon status and recent logs to the clipboard — with no screen content, window titles, keys or tokens. Nothing is sent."
      >
        <Button onClick={copyDiagnostics} disabled={copy === 'copying'}>
          {copy === 'copying' ? 'Copying…' : copy === 'copied' ? 'Copied' : 'Copy diagnostics'}
        </Button>
      </SettingRow>
      {copy === 'failed' && <p className="k-field-hint" style={{ marginTop: 0 }}>Couldn’t copy diagnostics.</p>}
      <SettingRow label="Report a bug" hint="Opens the bug-report form on GitHub in your browser. Paste the diagnostics there.">
        <Button onClick={() => { void window.electronAPI.reportBug() }}>Report a bug</Button>
      </SettingRow>
    </Section>
  )
}

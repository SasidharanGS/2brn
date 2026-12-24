import { useEffect, useState } from 'react'
import { SettingRow, Button, Switch } from '../../ui-kit'

// Settings → About & support → updates. 2brn can't update itself (it isn't signed
// with an Apple Developer ID), so it can only tell you a new version exists. It asks
// GitHub only when you click, or at launch if you turn that on (off by default:
// even this request reveals your IP address to GitHub).
export const AUTO_CHECK_KEY = '2brn.checkUpdatesAtLaunch'

type Result = Awaited<ReturnType<Window['electronAPI']['checkForUpdates']>>

function readAutoCheck(): boolean {
  try { return localStorage.getItem(AUTO_CHECK_KEY) === 'true' } catch { return false }
}

export default function UpdateCheck() {
  const [checking, setChecking] = useState(false)
  const [result, setResult] = useState<Result | null>(null)
  const [autoCheck, setAutoCheck] = useState(readAutoCheck)

  const check = async () => {
    setChecking(true)
    try {
      setResult(await window.electronAPI.checkForUpdates())
    } finally {
      setChecking(false)
    }
  }

  useEffect(() => {
    // Once per launch (the Settings screen may mount several times in a session).
    const w = window as unknown as { __2brnCheckedUpdates?: boolean }
    if (readAutoCheck() && !w.__2brnCheckedUpdates) {
      w.__2brnCheckedUpdates = true
      void check()
    }
  }, [])

  const toggleAutoCheck = () => {
    const next = !autoCheck
    setAutoCheck(next)
    try { localStorage.setItem(AUTO_CHECK_KEY, String(next)) } catch { /* per-device convenience only */ }
  }

  return (
    <>
      <SettingRow label="Updates" hint={hintFor(result)}>
        {result?.status === 'available'
          ? <Button variant="primary" onClick={() => { void window.electronAPI.openRelease(result.url) }}>Download {result.latest}</Button>
          : <Button onClick={() => { void check() }} disabled={checking}>{checking ? 'Checking…' : 'Check for updates'}</Button>}
      </SettingRow>
      <SettingRow label="Check automatically at launch" hint="Off by default. Checking asks GitHub for the latest release, which shares your IP address with GitHub.">
        <Switch label="Check automatically at launch" on={autoCheck} onToggle={toggleAutoCheck} />
      </SettingRow>
    </>
  )
}

function hintFor(result: Result | null): string {
  if (!result) return 'Asks GitHub whether a newer version has been released. Nothing else is sent.'
  if (result.status === 'available') return `Version ${result.latest} is available (you have ${result.current}). Download it and replace the app in Applications; your data is kept.`
  if (result.status === 'up-to-date') return `You have the latest version (${result.current}).`
  return `Couldn’t check for updates: ${result.message}.`
}

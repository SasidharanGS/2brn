import { useEffect, useState } from 'react'
import { SettingRow, Switch } from '../../ui-kit'

// "Launch 2brn at login": a capture app that isn't running captures nothing.
// The setting lives in the OS (login items on macOS and Windows, an autostart
// entry on Linux); hidden where it isn't available (dev builds return null).
export default function LaunchAtLogin() {
  const [enabled, setEnabled] = useState<boolean | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let cancelled = false
    window.electronAPI.getLaunchAtLogin()
      .then(value => { if (!cancelled) setEnabled(value) })
      .catch(() => { if (!cancelled) setEnabled(null) })
    return () => { cancelled = true }
  }, [])

  if (enabled === null) return null

  const toggle = async () => {
    setSaving(true)
    try {
      const value = await window.electronAPI.setLaunchAtLogin(!enabled)
      if (value !== null) setEnabled(value)
    } finally {
      setSaving(false)
    }
  }

  return (
    <SettingRow label="Launch 2brn at login" hint="Start capturing automatically when you log in.">
      <Switch label="Launch 2brn at login" on={enabled} onToggle={toggle} disabled={saving} />
    </SettingRow>
  )
}

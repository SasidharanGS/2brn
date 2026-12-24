import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { Section, SettingRow, Field, Input, Switch, Button } from '../../ui-kit'

export const DELETE_CONFIRMATION = 'DELETE'

type ExportState = { kind: 'idle' } | { kind: 'exporting' } | { kind: 'saved'; path: string } | { kind: 'error'; message: string }
type DeleteState = 'idle' | 'deleting' | 'restarting' | 'stuck' | 'error'

const POLL_MS = 1000
const RESTART_TIMEOUT_MS = 90_000

// Settings → Data: export everything as a readable zip, or delete it all.
export default function DataSection() {
  const [includeScreenshots, setIncludeScreenshots] = useState(false)
  const [exportState, setExportState] = useState<ExportState>({ kind: 'idle' })
  const [confirmText, setConfirmText] = useState('')
  const [deleteState, setDeleteState] = useState<DeleteState>('idle')

  // After delete-all the daemon exits and wipes its data; its supervisor (the app or
  // launchd) restarts it, and a start finishes any wipe that was interrupted before
  // it serves anything. So once it's back, the data is gone: reload, so the UI picks
  // up the new API token and starts from a clean first-run state.
  useEffect(() => {
    if (deleteState !== 'restarting') return
    let sawDown = false
    const started = Date.now()
    const timer = setInterval(() => {
      api.getStatus().then(
        () => { if (sawDown) window.location.reload() },
        () => { sawDown = true },
      )
      if (Date.now() - started > RESTART_TIMEOUT_MS) {
        clearInterval(timer)
        setDeleteState('stuck')
      }
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [deleteState])

  async function exportData() {
    setExportState({ kind: 'exporting' })
    try {
      const result = await window.electronAPI.exportData(includeScreenshots)
      if (result.ok && result.path) setExportState({ kind: 'saved', path: result.path })
      else if (result.canceled) setExportState({ kind: 'idle' })
      else setExportState({ kind: 'error', message: result.error ?? 'Export failed' })
    } catch (e) {
      setExportState({ kind: 'error', message: e instanceof Error ? e.message : 'Export failed' })
    }
  }

  async function deleteAll() {
    setDeleteState('deleting')
    try {
      await api.deleteAllData(confirmText)
      try { localStorage.clear() } catch { /* nothing stored */ }
      setDeleteState('restarting')
    } catch {
      setDeleteState('error')
    }
  }

  const busy = deleteState !== 'idle' && deleteState !== 'error'

  return (
    <Section title="Data">
      <SettingRow label="Export my data" hint="Journals, blog posts and chats as Markdown, activities as JSON, in a zip you can open without 2brn.">
        <Button variant="primary" onClick={exportData} disabled={exportState.kind === 'exporting' || busy}>
          {exportState.kind === 'exporting' ? 'Exporting…' : 'Export…'}
        </Button>
      </SettingRow>
      <SettingRow label="Include screenshots" hint="Can make the zip very large. Encrypted screenshots are exported as plain JPEGs.">
        <Switch label="Include screenshots" on={includeScreenshots} onToggle={() => setIncludeScreenshots(!includeScreenshots)} disabled={exportState.kind === 'exporting'} />
      </SettingRow>
      {exportState.kind === 'saved' && <div className="k-ok-banner">Saved to {exportState.path}</div>}
      {exportState.kind === 'error' && <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-danger)' }}>{exportState.message}</p>}

      <div style={{ borderTop: '1px solid var(--k-rule)', paddingTop: 'var(--k-space-md)', display: 'flex', flexDirection: 'column', gap: 'var(--k-space-md)' }}>
        {deleteState === 'restarting' ? (
          <div className="k-ok-banner">Deleting your data… 2brn restarts as a fresh install when it’s done.</div>
        ) : deleteState === 'stuck' ? (
          <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-danger)' }}>
            2brn’s background service hasn’t come back, so your data may not all be deleted yet. Quit and reopen 2brn to finish.
          </p>
        ) : (
          <Field
            label="Delete all my data"
            hint="Stops capture and permanently deletes everything 2brn stores in ~/.2brn (database, search index, screenshots, settings) and its keychain entries (API keys, screenshot password, plugin secrets). This can’t be undone, so export first if you want a copy."
          >
            <div style={{ display: 'flex', gap: 'var(--k-space-sm)', alignItems: 'flex-end' }}>
              <Input value={confirmText} onChange={e => setConfirmText(e.target.value)} aria-label={`Type ${DELETE_CONFIRMATION} to confirm`}
                placeholder={`Type ${DELETE_CONFIRMATION} to confirm`} autoComplete="off" spellCheck={false} disabled={busy} />
              <Button variant="danger" onClick={deleteAll} disabled={confirmText !== DELETE_CONFIRMATION || busy}>
                {deleteState === 'deleting' ? 'Deleting…' : 'Delete all my data'}
              </Button>
            </div>
          </Field>
        )}
        {deleteState === 'error' && (
          <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-danger)' }}>
            Couldn’t delete your data. Check that 2brn is running and try again.
          </p>
        )}
      </div>
    </Section>
  )
}

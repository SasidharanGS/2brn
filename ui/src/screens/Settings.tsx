import { useNavigate } from 'react-router-dom'
import { useTheme, type Skin } from '../theme/ThemeContext'
import { useSettingsForm } from '../hooks/useSettingsForm'
import { Page, PageHeader, Section, Field, SettingRow, Input, Select, Switch, Button, QuietButton } from '../ui-kit'
import AboutSupport from '../components/shared/AboutSupport'
import LaunchAtLogin from '../components/shared/LaunchAtLogin'
import DataSection from '../components/shared/DataSection'
import ProviderFields from '../components/shared/ProviderFields'
import NoSecretStoreNotice from '../components/shared/NoSecretStoreNotice'

// Unified Settings — one component for both skins. All form state, mutations
// and password validation live in useSettingsForm; the view is token-driven.
export default function Settings() {
  const { skin, setSkin } = useTheme()
  const navigate = useNavigate()
  const s = useSettingsForm()
  const { settings, exclusions, form, setField, tuning, setTuningField, saveMessage } = s

  if (!settings) {
    return <Page max={640}><div style={{ fontSize: 'var(--k-text-body)', color: 'var(--k-muted)' }}>Loading…</div></Page>
  }

  return (
    <Page max={640}>
      <PageHeader title="Settings" subtitle="~/.2brn/config.json" />

      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--k-space-md)' }}>
        {saveMessage && <div className="k-ok-banner">{saveMessage}</div>}

        <Section title="Appearance">
          <Field label="Theme" hint="Stored locally, applies instantly.">
            <Select value={skin} onChange={e => setSkin(e.target.value as Skin)}
              options={[
                { value: 'modern', label: 'Modern — the original look' },
                { value: 'minimal', label: 'Minimal — monochrome, text-first' },
              ]} />
          </Field>
        </Section>

        <Section title="Capture">
          <SettingRow label={settings.paused ? 'Capture paused' : 'Capture active'} hint="Toggle background screen capture.">
            <Switch label="Capture" on={!settings.paused} onToggle={() => s.togglePause.mutate(!settings.paused)} disabled={s.togglePause.isPending} />
          </SettingRow>
          <LaunchAtLogin />
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 'var(--k-space-md)' }}>
            <Field label="Heartbeat interval" hint="Seconds between forced captures.">
              <Input type="number" min={1} step={1} value={tuning.interval} onChange={e => setTuningField('interval', e.target.value)} />
            </Field>
            <Field label="Change cooldown" hint="Min seconds between change captures.">
              <Input type="number" min={0} step={0.5} value={tuning.cooldown} onChange={e => setTuningField('cooldown', e.target.value)} />
            </Field>
            <Field label="Max idle tick" hint="Sampling backoff ceiling, seconds.">
              <Input type="number" min={1} step={1} value={tuning.idleTick} onChange={e => setTuningField('idleTick', e.target.value)} />
            </Field>
            <Field label="Similarity threshold" hint="phash duplicate cutoff (0.5–1.0).">
              <Input type="number" min={0.51} max={1} step={0.01} value={tuning.threshold} onChange={e => setTuningField('threshold', e.target.value)} />
            </Field>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 'var(--k-space-sm)' }}>
            <span className="k-field-hint" style={{ marginTop: 0 }}>Applied on the next daemon restart</span>
            <Button variant="primary" onClick={() => s.saveTuning.mutate()} disabled={s.saveTuning.isPending}>
              {s.saveTuning.isPending ? 'Saving…' : 'Save capture settings'}
            </Button>
          </div>
        </Section>

        <Section title="Setup">
          <SettingRow label="Run setup again" hint="Walk through the screen-recording permission and choosing an AI provider again.">
            <Button onClick={() => navigate('/setup')}>Run setup again</Button>
          </SettingRow>
        </Section>

        <ProviderFields form={form} setField={setField} hasChatKey={settings.has_chat_key}
          secretStore={settings.secret_store_available}>
          <div>
            <Button variant="primary" onClick={() => s.saveProviders.mutate()} disabled={s.saveProviders.isPending}>
              {s.saveProviders.isPending ? 'Saving…' : 'Save provider settings'}
            </Button>
          </div>
        </ProviderFields>

        <Section title="Excluded Apps">
          <p className="k-field-hint" style={{ marginTop: 0 }}>Apps listed here will never be captured — add password managers, banking apps, etc.</p>
          <div style={{ display: 'flex', gap: 'var(--k-space-sm)', alignItems: 'flex-end' }}>
            <Input value={s.newApp} onChange={e => s.setNewApp(e.target.value)} list="seen-apps" aria-label="App name"
              onKeyDown={e => e.key === 'Enter' && s.newApp.trim() && s.addExclusion.mutate()} placeholder="App name (e.g. 1Password)" />
            <datalist id="seen-apps">
              {s.appSuggestions.map(name => <option key={name} value={name} />)}
            </datalist>
            <Button variant="primary" onClick={() => s.newApp.trim() && s.addExclusion.mutate()} disabled={s.addExclusion.isPending || !s.newApp.trim()}>Add</Button>
          </div>
          {s.newAppUnseen && (
            <p className="k-field-hint" style={{ marginTop: 0 }}>2brn hasn't seen an app with this name yet. Check the spelling.</p>
          )}
          {exclusions.length === 0 ? (
            <p className="k-field-hint" style={{ marginTop: 0 }}>No excluded apps.</p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column' }}>
              {exclusions.map(ex => (
                <div key={ex.app_name} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderTop: '1px solid var(--k-rule)', padding: 'var(--k-space-xs) 0' }}>
                  <span style={{ fontSize: 'var(--k-text-body)', color: 'var(--k-fg)' }}>{ex.app_name}</span>
                  <QuietButton danger onClick={() => s.removeExclusion.mutate(ex.app_name)}>Remove</QuietButton>
                </div>
              ))}
            </div>
          )}
        </Section>

        <Section title="Screenshot Encryption">
          <p className="k-field-hint" style={{ marginTop: 0 }}>
            Encrypt every screenshot image at rest with AES-256-GCM. The password is stored in your OS keychain;
            if you forget it, all encrypted screenshots are unrecoverable. The text read from your screen,
            its summaries and the search index are not encrypted.
          </p>
          {!settings.secret_store_available && <NoSecretStoreNotice />}
          {settings.screenshot_encryption_locked && (
            <>
              <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-danger)' }}>
                Capture is stopped: encryption is on, but 2brn couldn’t load your screenshot password from the
                keychain. Enter it to resume capture.
              </p>
              <Field label="Screenshot password">
                <Input type="password" value={s.encUnlockPwd} onChange={e => s.setEncUnlockPwd(e.target.value)} autoComplete="current-password" />
              </Field>
              <div>
                <Button variant="primary" onClick={() => s.unlockEncryption.mutate()} disabled={s.unlockEncryption.isPending || !s.encUnlockPwd}>
                  {s.unlockEncryption.isPending ? 'Unlocking…' : 'Unlock and resume capture'}
                </Button>
              </div>
            </>
          )}
          {!settings.screenshot_encryption_enabled ? (
            <>
              <p className="k-field-hint" style={{ marginTop: 0 }}>Status: disabled — screenshots are stored as plain JPEGs.</p>
              <Field label="Password" hint="Min 8 characters.">
                <Input type="password" disabled={!settings.secret_store_available} value={s.encPwd} onChange={e => s.setEncPwd(e.target.value)} placeholder="Choose a password…" autoComplete="new-password" />
              </Field>
              <Field label="Confirm Password">
                <Input type="password" disabled={!settings.secret_store_available} value={s.encPwdConfirm} onChange={e => s.setEncPwdConfirm(e.target.value)} placeholder="Re-enter password…" autoComplete="new-password" />
              </Field>
              <div>
                <Button variant="primary" onClick={s.submitEnableEncryption} disabled={!settings.secret_store_available || s.enableEncryption.isPending || !s.encPwd || !s.encPwdConfirm}>
                  {s.enableEncryption.isPending ? 'Enabling…' : 'Enable encryption'}
                </Button>
              </div>
            </>
          ) : s.encMode === 'idle' ? (
            <>
              <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-fg)' }}>Status: enabled — new screenshots are encrypted at capture time.</p>
              <div style={{ display: 'flex', gap: 'var(--k-space-sm)' }}>
                <Button onClick={() => s.setEncMode('change')} disabled={!settings.secret_store_available}>Change password</Button>
                <Button variant="danger" onClick={() => s.setEncMode('disable')}>Disable encryption</Button>
              </div>
            </>
          ) : s.encMode === 'change' ? (
            <>
              <Field label="Current Password"><Input type="password" value={s.encOldPwd} onChange={e => s.setEncOldPwd(e.target.value)} autoComplete="current-password" /></Field>
              <Field label="New Password" hint="Min 8 characters."><Input type="password" value={s.encNewPwd} onChange={e => s.setEncNewPwd(e.target.value)} autoComplete="new-password" /></Field>
              <Field label="Confirm New Password"><Input type="password" value={s.encNewPwdConfirm} onChange={e => s.setEncNewPwdConfirm(e.target.value)} autoComplete="new-password" /></Field>
              <div style={{ display: 'flex', gap: 'var(--k-space-sm)' }}>
                <Button variant="primary" onClick={s.submitChangeEncryption} disabled={s.changeEncryption.isPending || !s.encOldPwd || !s.encNewPwd}>
                  {s.changeEncryption.isPending ? 'Changing…' : 'Change password'}
                </Button>
                <Button onClick={() => { s.setEncMode('idle'); s.setEncOldPwd(''); s.setEncNewPwd(''); s.setEncNewPwdConfirm('') }}>Cancel</Button>
              </div>
            </>
          ) : (
            <>
              <p style={{ margin: 0, fontSize: 'var(--k-text-meta)', color: 'var(--k-danger)' }}>This will decrypt every existing screenshot and store them as plain JPEGs.</p>
              <Field label="Confirm with Current Password"><Input type="password" value={s.encDisablePwd} onChange={e => s.setEncDisablePwd(e.target.value)} autoComplete="current-password" /></Field>
              <div style={{ display: 'flex', gap: 'var(--k-space-sm)' }}>
                <Button variant="danger" onClick={() => s.disableEncryption.mutate()} disabled={s.disableEncryption.isPending || !s.encDisablePwd}>
                  {s.disableEncryption.isPending ? 'Disabling…' : 'Disable & decrypt all'}
                </Button>
                <Button onClick={() => { s.setEncMode('idle'); s.setEncDisablePwd('') }}>Cancel</Button>
              </div>
            </>
          )}
        </Section>

        <Section title="Storage">
          <p className="k-field-hint" style={{ marginTop: 0 }}>
            Auto-purge: screenshots older than <span style={{ color: 'var(--k-fg)' }}>{settings.purge_months} months</span> are automatically deleted.
            Data stored at <code style={{ fontFamily: 'var(--k-font-mono)', fontSize: '0.85em', color: 'var(--k-fg)' }}>~/.2brn/</code>
          </p>
        </Section>

        <DataSection />

        <Section title="Maintenance">
          <SettingRow label="Re-classify missed captures" hint="Re-runs AI inference for captures that were observed but never classified (provider outages, queue overflows). Uses your LLM provider.">
            <Button variant="primary" onClick={() => { if (window.confirm('Re-run AI inference for unclassified captures? This uses your LLM provider.')) s.runBackfill.mutate() }} disabled={s.runBackfill.isPending}>
              {s.runBackfill.isPending ? 'Running…' : 'Run'}
            </Button>
          </SettingRow>
          <SettingRow label="Include screens without readable text" hint="Videos, images — ~1 LLM call per window title.">
            <Switch label="Include screens without readable text" on={s.includeSparse} onToggle={() => s.setIncludeSparse(!s.includeSparse)} />
          </SettingRow>
          {s.backfillResult && <p className="k-field-hint" style={{ marginTop: 0 }}>{s.backfillResult}</p>}
          <div style={{ borderTop: '1px solid var(--k-rule)', paddingTop: 'var(--k-space-md)' }}>
            <SettingRow label="Re-sync search index" hint="Adds activities and phone notes missing from the search index that chat uses. Runs in the background, on your computer.">
              <Button variant="primary" onClick={() => { if (window.confirm('Add what is missing from the search index? This runs on your computer.')) s.runResync.mutate() }} disabled={s.runResync.isPending}>
                {s.runResync.isPending ? 'Running…' : 'Run'}
              </Button>
            </SettingRow>
            {s.resyncResult && <p className="k-field-hint">{s.resyncResult}</p>}
          </div>
        </Section>

        <Section title="Network">
          <SettingRow label="Phone access over Wi-Fi" hint="Lets a paired phone reach 2brn on your home network. Every request still needs that phone's own token. Off by default.">
            <Switch label="Phone access over Wi-Fi" on={settings.lan_access ?? false} onToggle={() => s.toggleLan.mutate(!settings.lan_access)} disabled={s.toggleLan.isPending} />
          </SettingRow>
          {(s.lan === 'restart-on' || s.lan === 'restart-off') && (
            <p className="k-field-hint" style={{ marginTop: 0 }}>
              {s.daemonOwned
                ? 'Restart the daemon (below) to apply this change.'
                : 'Restart the daemon to apply this change — it runs outside the app, e.g. launchctl kickstart -k gui/$(id -u)/com.2brn.daemon'}
            </p>
          )}
        </Section>

        <Section title="Integrations">
          <SettingRow label="Joplin sync" hint="Embed your notes into the same semantic index as screen activity. Reads the local Joplin SQLite DB every 60s — purely additive, no writes to Joplin. To send things back, add the Joplin MCP server in Plugins.">
            <Switch label="Joplin sync" on={settings.joplin_enabled} onToggle={() => s.saveJoplin.mutate({ joplin_enabled: !settings.joplin_enabled })} />
          </SettingRow>
          {settings.joplin_enabled && (
            <Field label="Joplin database path" hint="Leave blank for the default ~/.config/joplin-desktop/database.sqlite">
              <Input type="text" value={s.joplinPath} onChange={e => s.setJoplinPath(e.target.value)} placeholder="/Users/me/.config/joplin-desktop/database.sqlite" spellCheck={false} style={{ fontFamily: 'var(--k-font-mono)' }} />
            </Field>
          )}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 'var(--k-space-sm)' }}>
            <span className="k-field-hint" style={{ marginTop: 0 }}>Applied on the next daemon restart</span>
            {settings.joplin_enabled && (
              <Button variant="primary" onClick={() => s.saveJoplin.mutate({ joplin_db_path: s.joplinPath.trim() })} disabled={s.saveJoplin.isPending}>
                {s.saveJoplin.isPending ? 'Saving…' : 'Save database path'}
              </Button>
            )}
          </div>
        </Section>

        <Section title="Daemon">
          {s.daemonOwned === false ? (
            <p className="k-field-hint" style={{ marginTop: 0 }}>Daemon was started externally — restart not available.</p>
          ) : (
            <SettingRow label="Restart daemon" hint="Stops and restarts the background process.">
              <Button variant="primary" onClick={s.handleRestartDaemon} disabled={s.restartState === 'restarting' || s.daemonOwned === null}>
                {s.restartState === 'restarting' ? 'Restarting…' : 'Restart daemon'}
              </Button>
            </SettingRow>
          )}
        </Section>

        <AboutSupport />
      </div>
    </Page>
  )
}

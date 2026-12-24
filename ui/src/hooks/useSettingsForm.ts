import { useState, useEffect, useMemo } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { queryKeys } from '../api/queryKeys'
import { useConnectionInfo } from './useConnectionInfo'

// ── Provider catalogues ──────────────────────────────────────────────────────

// `url` is the example shown in the Base URL field: the address the daemon uses when the
// field is empty (_DEFAULT_URLS in llm.py), except for the two types that need one.
export const CHAT_PROVIDER_OPTIONS = [
  { value: 'openai_compatible', label: 'OpenAI-Compatible (LM Studio, local gateway, etc.)', url: 'http://localhost:1234/v1 (LM Studio)' },
  { value: 'openai',            label: 'OpenAI',         url: 'https://api.openai.com/v1' },
  { value: 'anthropic',         label: 'Anthropic',      url: 'https://api.anthropic.com/v1' },
  { value: 'azure',             label: 'Azure OpenAI',   url: 'https://YOUR-RESOURCE.openai.azure.com/openai/v1' },
  { value: 'ollama',            label: 'Ollama (local)', url: 'http://localhost:11434' },
  { value: 'groq',              label: 'Groq',           url: 'https://api.groq.com/openai/v1' },
  { value: 'together',          label: 'Together AI',    url: 'https://api.together.ai/v1' },
  { value: 'cohere',            label: 'Cohere',         url: 'https://api.cohere.ai/compatibility/v1' },
]

export type ProviderFormState = { chatType: string; chatUrl: string; chatModel: string; chatKey: string }

// Capture tuning fields are kept as strings while editing; parsed on save.
export type TuningState = { interval: string; cooldown: string; idleTick: string; threshold: string }

export type EncryptionMode = 'idle' | 'change' | 'disable'

/** All Settings-screen data, form state, and mutations — presentation-free. */
export function useSettingsForm() {
  const qc = useQueryClient()
  // Only what the user changed: the rest of each form shows the saved settings, so a
  // refresh (pausing, say) never touches an unsaved edit. Saving a form clears its edits.
  const [providerEdits, setProviderEdits] = useState<Partial<ProviderFormState>>({})
  const setField = <K extends keyof ProviderFormState>(key: K, value: ProviderFormState[K]) =>
    setProviderEdits(prev => ({ ...prev, [key]: value }))
  const [tuningEdits, setTuningEdits] = useState<Partial<TuningState>>({})
  const setTuningField = <K extends keyof TuningState>(key: K, value: string) =>
    setTuningEdits(prev => ({ ...prev, [key]: value }))
  const [joplinPathEdit, setJoplinPath] = useState<string | null>(null)
  // Maintenance actions
  const [includeSparse, setIncludeSparse] = useState(false)
  const [backfillResult, setBackfillResult] = useState('')
  const [resyncResult, setResyncResult] = useState('')
  const [newApp, setNewApp]       = useState('')
  const [saveMessage, setSaveMessage] = useState('')
  const [daemonOwned, setDaemonOwned] = useState<boolean | null>(null)
  const [restartState, setRestartState] = useState<'idle' | 'restarting'>('idle')

  // Screenshot encryption form state
  const [encPwd, setEncPwd]         = useState('')
  const [encPwdConfirm, setEncPwdConfirm] = useState('')
  const [encOldPwd, setEncOldPwd]   = useState('')
  const [encNewPwd, setEncNewPwd]   = useState('')
  const [encNewPwdConfirm, setEncNewPwdConfirm] = useState('')
  const [encDisablePwd, setEncDisablePwd] = useState('')
  const [encUnlockPwd, setEncUnlockPwd] = useState('')
  const [encMode, setEncMode]       = useState<EncryptionMode>('idle')

  const { data: settings }     = useQuery({ queryKey: queryKeys.settings(),   queryFn: api.getSettings })
  const form: ProviderFormState = {
    chatType: settings?.chat_provider.type ?? '',
    chatUrl: settings?.chat_provider.base_url ?? '',
    chatModel: settings?.chat_provider.model ?? '',
    chatKey: '',
    ...providerEdits,
  }
  const tuning: TuningState = {
    interval: String(settings?.capture_interval_seconds ?? ''),
    cooldown: String(settings?.change_cooldown_seconds ?? ''),
    idleTick: String(settings?.max_idle_tick_seconds ?? ''),
    threshold: String(settings?.similarity_threshold ?? ''),
    ...tuningEdits,
  }
  const joplinPath = joplinPathEdit ?? settings?.joplin_db_path ?? ''
  const { data: exclusions = [] } = useQuery({ queryKey: queryKeys.exclusions(), queryFn: api.getExclusions })
  // Apps 2brn has captured: suggested while typing an exclusion, because a name
  // that doesn't match what the OS reports silently excludes nothing.
  const { data: seenApps } = useQuery({ queryKey: queryKeys.seenApps(), queryFn: api.getSeenApps })
  const appSuggestions = useMemo(() => {
    const excluded = new Set(exclusions.map(ex => ex.app_name.toLowerCase()))
    return (seenApps ?? []).filter(name => !excluded.has(name.toLowerCase()))
  }, [seenApps, exclusions])
  // Hint at a typo only when no seen app contains the typed text (ignoring case),
  // so partly typing a real name ("VSC" for "VSCodium") shows nothing.
  const typedApp = newApp.trim().toLowerCase()
  const newAppUnseen = seenApps !== undefined && typedApp !== ''
    && !seenApps.some(name => name.toLowerCase().includes(typedApp))
  // Actual vs saved LAN state, so the Network section can say when a restart is needed.
  const { lan } = useConnectionInfo()

  useEffect(() => {
    window.electronAPI.isDaemonOwned().then(setDaemonOwned).catch(() => setDaemonOwned(false))
  }, [])

  const flash = (msg: string) => { setSaveMessage(msg); setTimeout(() => setSaveMessage(''), 3000) }

  async function handleRestartDaemon() {
    setRestartState('restarting')
    // Resolves once the old daemon has gone, so whatever answers after this is the new one.
    const { ok } = await window.electronAPI.restartDaemon().catch(() => ({ ok: false }))
    const deadline = Date.now() + 15_000
    let up = false
    while (ok && !up && Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 1000))
      up = await api.getStatus().then(() => true, () => false)
    }
    setRestartState('idle')
    flash(up ? 'Daemon restarted successfully' : 'Daemon did not come back up')
    // The bind address (LAN on/off) only changes on restart, so refresh it.
    if (up) qc.invalidateQueries({ queryKey: queryKeys.connectionInfo() })
  }

  const saveProviders = useMutation({
    mutationFn: () => api.updateSettings({
      chat_provider: {
        type: form.chatType, base_url: form.chatUrl, model: form.chatModel,
        ...(form.chatKey ? { api_key: form.chatKey } : {}),
      },
    }),
    onMutate: () => providerEdits,
    onSuccess: async (_data, _vars, saved) => {
      flash('Settings saved')
      await qc.invalidateQueries({ queryKey: queryKeys.settings() })
      // Anything typed while it was saving stays.
      setProviderEdits(now => (now === saved ? {} : now))
    },
    onError: () => flash('Failed to save'),
  })

  const saveJoplin = useMutation({
    mutationFn: (change: { joplin_enabled: boolean } | { joplin_db_path: string }) => api.updateSettings(change),
    onMutate: () => joplinPathEdit,
    onSuccess: async (_data, change, saved) => {
      flash('Joplin settings saved. Restart the daemon to apply them.')
      await qc.invalidateQueries({ queryKey: queryKeys.settings() })
      if ('joplin_db_path' in change) setJoplinPath(now => (now === saved ? null : now))
    },
    onError: () => flash('Failed to save the Joplin settings'),
  })

  const toggleLan = useMutation({
    mutationFn: (on: boolean) => api.updateSettings({ lan_access: on }),
    onSuccess: (_data, on) => {
      // Whether a restart is needed is shown by the Network section's live status hint.
      flash(on ? 'Phone access turned on' : 'Phone access turned off')
      qc.invalidateQueries({ queryKey: queryKeys.settings() })
      qc.invalidateQueries({ queryKey: queryKeys.connectionInfo() })
    },
    onError: () => flash('Failed to update phone access'),
  })

  const togglePause = useMutation({
    mutationFn: (paused: boolean) => api.setPaused(paused),
    onSuccess:  () => qc.invalidateQueries({ queryKey: queryKeys.settings() }),
  })

  const saveTuning = useMutation({
    mutationFn: () => {
      const interval  = parseInt(tuning.interval, 10)
      const cooldown  = parseFloat(tuning.cooldown)
      const idleTick  = parseFloat(tuning.idleTick)
      const threshold = parseFloat(tuning.threshold)
      if ([interval, cooldown, idleTick, threshold].some(Number.isNaN)) {
        return Promise.reject(new Error('invalid number'))
      }
      return api.updateSettings({
        capture_interval_seconds: interval,
        change_cooldown_seconds: cooldown,
        max_idle_tick_seconds: idleTick,
        similarity_threshold: threshold,
      })
    },
    onMutate: () => tuningEdits,
    onSuccess: async (_data, _vars, saved) => {
      flash('Capture settings saved — restart the daemon to apply')
      await qc.invalidateQueries({ queryKey: queryKeys.settings() })
      setTuningEdits(now => (now === saved ? {} : now))
    },
    onError: () => flash('Failed to save capture settings (check the values)'),
  })

  const runBackfill = useMutation({
    mutationFn: () => api.backfillActivities(includeSparse),
    onSuccess: (r) => {
      const parts = [`${r.queued} captures queued for inference`]
      if (r.remaining > 0) parts.push(`${r.remaining} more will follow in the background`)
      if (r.sparse_cloned !== undefined) {
        parts.push(`${r.sparse_cloned} cloned from matching window titles`)
        if (r.sparse_queued) parts.push(`${r.sparse_queued} window titles queued`)
        if (r.sparse_deferred) parts.push(`${r.sparse_deferred} deferred — run again once inference lands`)
      }
      setBackfillResult(parts.join(' · '))
    },
    onError: () => setBackfillResult('Backfill failed — is the daemon running?'),
  })

  const runResync = useMutation({
    mutationFn: () => api.resyncSearch(),
    onSuccess: (r) => setResyncResult(r.message || 'Re-sync started in background'),
    onError: () => setResyncResult('Re-sync failed — is the daemon running?'),
  })

  const addExclusion = useMutation({
    mutationFn: () => api.addExclusion(newApp.trim()),
    onSuccess:  () => { setNewApp(''); qc.invalidateQueries({ queryKey: queryKeys.exclusions() }) },
    onError:    () => flash('Already excluded'),
  })

  const removeExclusion = useMutation({
    mutationFn: (name: string) => api.removeExclusion(name),
    onSuccess:  () => qc.invalidateQueries({ queryKey: queryKeys.exclusions() }),
  })

  // ── Screenshot encryption mutations ────────────────────────────────────
  const enableEncryption = useMutation({
    mutationFn: () => api.setScreenshotPassword(encPwd, true),
    onSuccess: (r) => {
      setEncPwd(''); setEncPwdConfirm('')
      flash(r.message || 'Encryption enabled. Encrypting existing screenshots in background…')
      qc.invalidateQueries({ queryKey: queryKeys.settings() })
    },
    onError: () => flash('Failed to enable encryption'),
  })

  const changeEncryption = useMutation({
    mutationFn: () => api.changeScreenshotPassword(encOldPwd, encNewPwd),
    onSuccess: (r) => {
      setEncOldPwd(''); setEncNewPwd(''); setEncNewPwdConfirm(''); setEncMode('idle')
      flash(r.message || 'Password changed. Re-encrypting in background…')
      qc.invalidateQueries({ queryKey: queryKeys.settings() })
    },
    onError: () => flash('Failed to change password (check old password)'),
  })

  const unlockEncryption = useMutation({
    mutationFn: () => api.unlockScreenshotPassword(encUnlockPwd),
    onSuccess: (r) => {
      setEncUnlockPwd('')
      flash(r.message || 'Unlocked. Capture has resumed.')
      qc.invalidateQueries({ queryKey: queryKeys.settings() })
      qc.invalidateQueries({ queryKey: queryKeys.status() })
    },
    onError: () => flash("That isn't the screenshot password"),
  })

  const disableEncryption = useMutation({
    mutationFn: () => api.disableScreenshotPassword(encDisablePwd, true),
    onSuccess: (r) => {
      setEncDisablePwd(''); setEncMode('idle')
      flash(r.message || 'Encryption disabled. Screenshots decrypted.')
      qc.invalidateQueries({ queryKey: queryKeys.settings() })
    },
    onError: () => flash('Failed to disable (check password)'),
  })

  // Client-side password validation lives here (it was duplicated verbatim in
  // both skins' screens — finding U-02). The view just calls these.
  function submitEnableEncryption() {
    if (encPwd.length < 8) { flash('Password must be at least 8 characters'); return }
    if (encPwd !== encPwdConfirm) { flash('Passwords do not match'); return }
    enableEncryption.mutate()
  }
  function submitChangeEncryption() {
    if (encNewPwd.length < 8) { flash('Password must be at least 8 characters'); return }
    if (encNewPwd !== encNewPwdConfirm) { flash('Passwords do not match'); return }
    changeEncryption.mutate()
  }

  return {
    settings, exclusions,
    form, setField, tuning, setTuningField, joplinPath, setJoplinPath,
    saveMessage, flash,
    daemonOwned, restartState, handleRestartDaemon,
    includeSparse, setIncludeSparse, backfillResult, resyncResult,
    newApp, setNewApp, appSuggestions, newAppUnseen,
    encPwd, setEncPwd, encPwdConfirm, setEncPwdConfirm,
    encOldPwd, setEncOldPwd, encNewPwd, setEncNewPwd,
    encNewPwdConfirm, setEncNewPwdConfirm, encDisablePwd, setEncDisablePwd, encUnlockPwd, setEncUnlockPwd,
    encMode, setEncMode,
    lan, toggleLan,
    saveProviders, togglePause, saveTuning, saveJoplin,
    runBackfill, runResync, addExclusion, removeExclusion,
    enableEncryption, changeEncryption, disableEncryption, unlockEncryption,
    submitEnableEncryption, submitChangeEncryption,
  }
}

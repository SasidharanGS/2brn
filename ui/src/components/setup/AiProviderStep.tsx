import { useState, type CSSProperties } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { queryKeys } from '../../api/queryKeys'
import type { SettingsUpdateRequest } from '../../api/types'
import { useSettingsForm } from '../../hooks/useSettingsForm'
import { Button, Field, Heading, Input, Notice } from '../../ui-kit'
import { OPENAI_CHAT_MODEL, OPENAI_EMBED_MODEL, OPENAI_KEYS_URL, OPENAI_URL, hostOf, isLocalUrl } from '../../lib/setup'
import ProviderFields from '../shared/ProviderFields'
import NoSecretStoreNotice from '../shared/NoSecretStoreNotice'
import CloudNotice from './CloudNotice'
import LocalAiPanel from './LocalAiPanel'

type Path = 'local' | 'openai' | 'advanced'

const PATHS: { id: Path; title: string; body: string }[] = [
  {
    id: 'local',
    title: 'Private & free',
    body: 'Runs on this computer with the free Ollama app (or LM Studio). Nothing you do leaves your computer. Needs a reasonably powerful computer.',
  },
  {
    id: 'openai',
    title: 'Easiest',
    body: 'Paste an OpenAI API key. Quick, and works on any computer — but it costs money (OpenAI bills you for use), and the text 2brn reads from your screen is sent to OpenAI.',
  },
  {
    id: 'advanced',
    title: 'Advanced',
    body: 'Any other OpenAI-compatible service or address (Anthropic, Groq, Azure, a company gateway…). You enter the details yourself.',
  },
]

// The AI provider step: three paths, each ending in a save. A cloud provider
// is only saved after the user has seen and accepted the data-flow notice.
export default function AiProviderStep({ onSaved }: { onSaved: () => void }) {
  const [path, setPath] = useState<Path | null>(null)
  const qc = useQueryClient()
  const save = useMutation({
    mutationFn: (body: SettingsUpdateRequest) => api.updateSettings(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.settings() })
      onSaved()
    },
  })

  return (
    <>
      <Heading>Choose the AI 2brn uses</Heading>
      <p className="k-field-hint" style={{ marginTop: 0, fontSize: 'var(--k-text-body)' }}>
        2brn uses an AI model to summarise what you do, write your journal and answer your
        questions. Pick how you’d like to run it — you can change this later in Settings.
      </p>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--k-space-sm)' }}>
        {PATHS.map(p => (
          <button key={p.id} type="button" className="k-choice" aria-pressed={path === p.id} onClick={() => { setPath(p.id); save.reset() }}>
            <span style={{ fontSize: 'var(--k-text-body)', fontWeight: 'var(--k-emphasis-weight)' as CSSProperties['fontWeight'] }}>{p.title}</span>
            <span className="k-field-hint" style={{ marginTop: 0 }}>{p.body}</span>
          </button>
        ))}
      </div>
      {save.isError && (
        <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-danger)' }}>
          Couldn’t save — is 2brn’s background service running? Try again in a moment.
        </p>
      )}
      {path === 'local' && <LocalAiPanel saving={save.isPending} onSave={body => save.mutate(body)} />}
      {path === 'openai' && <OpenAiPanel saving={save.isPending} onSave={body => save.mutate(body)} />}
      {path === 'advanced' && <AdvancedPanel onSaved={onSaved} />}
    </>
  )
}

function OpenAiPanel({ saving, onSave }: { saving: boolean; onSave: (body: SettingsUpdateRequest) => void }) {
  const [key, setKey] = useState('')
  const [confirming, setConfirming] = useState(false)
  const { data: settings } = useQuery({ queryKey: queryKeys.settings(), queryFn: api.getSettings })
  const noSecretStore = settings?.secret_store_available === false
  const provider = (model: string) => ({ type: 'openai', base_url: OPENAI_URL, model, api_key: key.trim() })

  return (
    <>
      {noSecretStore && <NoSecretStoreNotice />}
      <Field
        label="OpenAI API key"
        hint={<>Create one at <a className="k-link" href={OPENAI_KEYS_URL} target="_blank" rel="noreferrer">platform.openai.com/api-keys</a>. It’s stored in your Mac’s keychain, never in a file.</>}
      >
        <Input type="password" disabled={noSecretStore} value={key} onChange={e => { setKey(e.target.value); setConfirming(false) }} placeholder="sk-…" autoComplete="off" />
      </Field>
      <Notice>
        This costs money: OpenAI bills your account for what 2brn uses. 2brn will use{' '}
        <code>{OPENAI_CHAT_MODEL}</code> for writing and chat and <code>{OPENAI_EMBED_MODEL}</code> for search.
      </Notice>
      {confirming ? (
        <CloudNotice
          provider="OpenAI" saving={saving} onCancel={() => setConfirming(false)}
          onConfirm={() => onSave({ chat_provider: provider(OPENAI_CHAT_MODEL), embed_provider: provider(OPENAI_EMBED_MODEL) })}
        />
      ) : (
        <div><Button variant="primary" disabled={noSecretStore || !key.trim()} onClick={() => setConfirming(true)}>Continue</Button></div>
      )}
    </>
  )
}

function AdvancedPanel({ onSaved }: { onSaved: () => void }) {
  const s = useSettingsForm()
  const [confirming, setConfirming] = useState(false)
  if (!s.settings) return <p className="k-field-hint" style={{ marginTop: 0 }}>Loading…</p>

  // Where the text would go: every provider address that isn't this computer.
  const cloudHosts = [...new Set([s.form.chatUrl, s.form.embedUrl]
    .filter(url => !isLocalUrl(url))
    .map(url => hostOf(url) || 'your AI provider'))]
  const saveNow = () => s.saveProviders.mutate(undefined, { onSuccess: onSaved })

  return (
    <>
      <ProviderFields form={s.form} setField={(k, v) => { s.setField(k, v); setConfirming(false) }}
        hasChatKey={s.settings.has_chat_key} hasEmbedKey={s.settings.has_embed_key}
        secretStore={s.settings.secret_store_available}>
        {!confirming && (
          <div>
            <Button variant="primary" disabled={s.saveProviders.isPending}
              onClick={() => (cloudHosts.length ? setConfirming(true) : saveNow())}>
              {s.saveProviders.isPending ? 'Saving…' : 'Save'}
            </Button>
          </div>
        )}
      </ProviderFields>
      {confirming && (
        <CloudNotice provider={cloudHosts.join(' and ')} saving={s.saveProviders.isPending}
          onCancel={() => setConfirming(false)} onConfirm={saveNow} />
      )}
      {s.saveMessage && <div className="k-ok-banner">{s.saveMessage}</div>}
    </>
  )
}

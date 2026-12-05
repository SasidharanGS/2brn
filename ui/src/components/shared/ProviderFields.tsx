import type { ReactNode } from 'react'
import { CHAT_PROVIDER_OPTIONS, EMBED_PROVIDER_OPTIONS, type SettingsFormState } from '../../hooks/useSettingsForm'
import { Section, Field, Input, Select } from '../../ui-kit'
import NoSecretStoreNotice from './NoSecretStoreNotice'

// The raw chat + embed provider fields, shared by Settings and the setup
// wizard's "Advanced" path. State lives in useSettingsForm; `children` goes at
// the end of the embed section (the save button). Without a secret store the API
// key fields are disabled, since there's nowhere safe to keep a key.
export default function ProviderFields({ form, setField, hasChatKey, hasEmbedKey, secretStore, children }: {
  form: SettingsFormState
  setField: <K extends keyof SettingsFormState>(key: K, value: SettingsFormState[K]) => void
  hasChatKey: boolean
  hasEmbedKey: boolean
  secretStore: boolean
  children?: ReactNode
}) {
  return (
    <>
      {!secretStore && <NoSecretStoreNotice />}
      <Section title="Chat Provider">
        <Field label="Provider">
          <Select id="chat-type" options={CHAT_PROVIDER_OPTIONS} value={form.chatType} onChange={e => setField('chatType', e.target.value)} />
        </Field>
        <Field label="Base URL">
          <Input id="chat-url" value={form.chatUrl} onChange={e => setField('chatUrl', e.target.value)} placeholder="e.g. http://localhost:11434/v1 (Ollama)" />
        </Field>
        <Field label="Model">
          <Input id="chat-model" value={form.chatModel} onChange={e => setField('chatModel', e.target.value)} placeholder="e.g. gpt-4o / claude-sonnet-4-6" />
        </Field>
        <Field label="API Key" hint={hasChatKey ? 'Stored in the OS keychain — never written to disk.' : 'Not set.'}>
          <Input type="password" disabled={!secretStore} value={form.chatKey} onChange={e => setField('chatKey', e.target.value)} placeholder="Enter new key to update…" />
        </Field>
      </Section>

      <Section title="Embed Provider">
        <Field label="Format" hint="OpenAI covers most providers; custom is for gateways with a non-standard response shape.">
          <Select id="embed-type" options={EMBED_PROVIDER_OPTIONS} value={form.embedType} onChange={e => setField('embedType', e.target.value)} />
        </Field>
        <Field label="Base URL">
          <Input id="embed-url" value={form.embedUrl} onChange={e => setField('embedUrl', e.target.value)} placeholder="e.g. http://localhost:11434/v1 (Ollama)" />
        </Field>
        <Field label="Model">
          <Input id="embed-model" value={form.embedModel} onChange={e => setField('embedModel', e.target.value)} placeholder="e.g. text-embedding-3-large" />
        </Field>
        <Field label="API Key" hint={hasEmbedKey ? 'Stored in the OS keychain.' : 'Not set.'}>
          <Input type="password" disabled={!secretStore} value={form.embedKey} onChange={e => setField('embedKey', e.target.value)} placeholder="Enter new key to update…" />
        </Field>
        {children}
      </Section>
    </>
  )
}

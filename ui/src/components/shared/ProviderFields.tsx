import type { ReactNode } from 'react'
import { CHAT_PROVIDER_OPTIONS, type SettingsFormState } from '../../hooks/useSettingsForm'
import { Section, Field, Input, Select } from '../../ui-kit'
import NoSecretStoreNotice from './NoSecretStoreNotice'

// The provider fields, shared by Settings and the setup wizard's "Advanced" path.
// State lives in useSettingsForm; `children` goes at the end (the save button).
// Without a secret store the API key field is disabled, since there's nowhere safe
// to keep a key. Search has no fields: its model is built in.
export default function ProviderFields({ form, setField, hasChatKey, secretStore, children }: {
  form: SettingsFormState
  setField: <K extends keyof SettingsFormState>(key: K, value: SettingsFormState[K]) => void
  hasChatKey: boolean
  secretStore: boolean
  children?: ReactNode
}) {
  return (
    <>
      {!secretStore && <NoSecretStoreNotice />}
      <Section title="AI model">
        <Field label="Provider">
          <Select id="chat-type" options={CHAT_PROVIDER_OPTIONS} value={form.chatType} onChange={e => setField('chatType', e.target.value)} />
        </Field>
        <Field label="Base URL">
          <Input id="chat-url" value={form.chatUrl} onChange={e => setField('chatUrl', e.target.value)} placeholder={form.chatType === 'ollama' ? 'e.g. http://localhost:11434' : 'e.g. http://localhost:1234/v1 (LM Studio)'} />
        </Field>
        <Field label="Model">
          <Input id="chat-model" value={form.chatModel} onChange={e => setField('chatModel', e.target.value)} placeholder="e.g. gpt-4o / claude-sonnet-4-6" />
        </Field>
        <Field label="API Key" hint={hasChatKey ? 'Stored in the OS keychain — never written to disk.' : 'Not set.'}>
          <Input type="password" disabled={!secretStore} value={form.chatKey} onChange={e => setField('chatKey', e.target.value)} placeholder="Enter new key to update…" />
        </Field>
        {children}
      </Section>
    </>
  )
}

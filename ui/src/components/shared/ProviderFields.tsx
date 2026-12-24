import type { ReactNode } from 'react'
import { CHAT_PROVIDER_OPTIONS, type ProviderFormState } from '../../hooks/useSettingsForm'
import { Section, Field, Input, Select } from '../../ui-kit'
import NoSecretStoreNotice from './NoSecretStoreNotice'

// The provider fields, shared by Settings and the setup wizard's "Advanced" path.
// State lives in useSettingsForm; `children` goes at the end (the save button).
// Without a secret store the API key field is disabled, since there's nowhere safe
// to keep a key. Search has no fields: its model is built in.
export default function ProviderFields({ form, setField, hasChatKey, secretStore, children }: {
  form: ProviderFormState
  setField: <K extends keyof ProviderFormState>(key: K, value: ProviderFormState[K]) => void
  hasChatKey: boolean
  secretStore: boolean
  children?: ReactNode
}) {
  const urlExample = CHAT_PROVIDER_OPTIONS.find(o => o.value === form.chatType)?.url
  return (
    <>
      {!secretStore && <NoSecretStoreNotice />}
      <Section title="AI model">
        <Field label="Provider">
          <Select options={CHAT_PROVIDER_OPTIONS} value={form.chatType} onChange={e => setField('chatType', e.target.value)} />
        </Field>
        <Field label="Base URL">
          <Input value={form.chatUrl} onChange={e => setField('chatUrl', e.target.value)} placeholder={urlExample && `e.g. ${urlExample}`} />
        </Field>
        <Field label="Model">
          <Input value={form.chatModel} onChange={e => setField('chatModel', e.target.value)} placeholder="e.g. gpt-4o / claude-sonnet-4-6" />
        </Field>
        <Field label="API Key" hint={hasChatKey ? 'Stored in the OS keychain — never written to disk.' : 'Not set.'}>
          <Input type="password" disabled={!secretStore} value={form.chatKey} onChange={e => setField('chatKey', e.target.value)} placeholder="Enter new key to update…" />
        </Field>
        {children}
      </Section>
    </>
  )
}

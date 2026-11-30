import { useMutation } from '@tanstack/react-query'
import { api } from '../../api/client'
import type { ProviderCheck } from '../../api/types'
import { Badge, Button, Heading, SettingRow } from '../../ui-kit'

// Last step: one tiny request to each saved provider, with plain-language results.
export default function TestConnectionStep() {
  const test = useMutation({ mutationFn: api.testProviders })
  const result = test.data

  return (
    <>
      <Heading>Check that it works</Heading>
      <p className="k-field-hint" style={{ marginTop: 0, fontSize: 'var(--k-text-body)' }}>
        2brn will send one tiny test message to your AI and wait for an answer. A local model can
        take up to a minute the first time.
      </p>
      <div>
        <Button variant="primary" onClick={() => test.mutate()} disabled={test.isPending}>
          {test.isPending ? 'Testing…' : result ? 'Test again' : 'Test connection'}
        </Button>
      </div>
      {test.isError && (
        <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-danger)' }}>
          Couldn’t run the test — is 2brn’s background service running?
        </p>
      )}
      {result && (
        <>
          <CheckRow label="Writing & chat" check={result.chat} />
          <CheckRow label="Search" check={result.embed} />
          <p className="k-field-hint" style={{ marginTop: 0 }}>
            {result.chat.ok && result.embed.ok
              ? 'All set — 2brn is ready.'
              : 'You can go back to fix this, or finish now and change it later in Settings.'}
          </p>
        </>
      )}
    </>
  )
}

function CheckRow({ label, check }: { label: string; check: ProviderCheck }) {
  return (
    <SettingRow label={label} hint={check.ok ? undefined : <span style={{ color: 'var(--k-danger)' }}>{check.error}</span>}>
      {check.ok ? <Badge tone="ok">Working</Badge> : <Badge>Not working</Badge>}
    </SettingRow>
  )
}

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { queryKeys } from '../../api/queryKeys'
import { Button, Field, Heading, Input, Notice } from '../../ui-kit'
import NoSecretStoreNotice from '../shared/NoSecretStoreNotice'

const MIN_LENGTH = 8

// Optional: encrypt screenshots from the start. Uses the same route as Settings,
// with encrypt_existing on, so anything captured before this step (the daemon
// already runs while the wizard is open) is encrypted too.
export default function ScreenshotPasswordStep({ onSaved }: { onSaved: () => void }) {
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const qc = useQueryClient()
  const { data: settings } = useQuery({ queryKey: queryKeys.settings(), queryFn: api.getSettings })
  const save = useMutation({
    mutationFn: () => api.setScreenshotPassword(password, true),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.settings() })
      onSaved()
    },
  })

  const noSecretStore = settings?.secret_store_available === false
  const tooShort = password.length > 0 && password.length < MIN_LENGTH
  const mismatch = confirm.length > 0 && confirm !== password
  const ready = password.length >= MIN_LENGTH && confirm === password

  return (
    <>
      <Heading>Protect your screenshots with a password</Heading>
      <p className="k-field-hint" style={{ marginTop: 0, fontSize: 'var(--k-text-body)' }}>
        This is optional. With a password, 2brn encrypts every screenshot it saves. You can also
        turn it on later in Settings.
      </p>
      <p className="k-field-hint" style={{ marginTop: 0, fontSize: 'var(--k-text-body)' }}>
        Only the screenshots are encrypted. The text 2brn reads from your screen and the summaries
        are not.
      </p>
      {settings?.screenshot_encryption_enabled ? (
        <div className="k-ok-banner">
          Your screenshots are already protected with a password. You can change it or turn it off in Settings.
        </div>
      ) : (
        <>
          <Notice>
            If you forget this password, your screenshots can’t be recovered. Nobody can reset it.
            Save it in a password manager.
          </Notice>
          {noSecretStore && <NoSecretStoreNotice />}
          <Field label="Password" hint={tooShort ? `Use at least ${MIN_LENGTH} characters.` : `At least ${MIN_LENGTH} characters.`}>
            <Input type="password" aria-label="Password" disabled={noSecretStore} value={password} onChange={e => setPassword(e.target.value)} autoComplete="new-password" />
          </Field>
          <Field
            label="Type it again"
            hint={mismatch ? <span role="alert" style={{ color: 'var(--k-danger)' }}>The passwords don’t match.</span> : undefined}
          >
            <Input type="password" aria-label="Type it again" disabled={noSecretStore} value={confirm} onChange={e => setConfirm(e.target.value)} autoComplete="new-password" aria-invalid={mismatch} />
          </Field>
          {save.isError && (
            <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-danger)' }}>
              Couldn’t turn it on — is 2brn’s background service running? Try again in a moment.
            </p>
          )}
          <div>
            <Button variant="primary" disabled={noSecretStore || !ready || save.isPending} onClick={() => save.mutate()}>
              {save.isPending ? 'Turning on…' : 'Turn on password'}
            </Button>
          </div>
        </>
      )}
    </>
  )
}

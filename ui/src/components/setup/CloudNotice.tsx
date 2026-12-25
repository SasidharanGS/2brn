import { Button, Card, SectionLabel } from '../../ui-kit'
import { PRIVACY_URL } from '../../lib/setup'

// Shown before a cloud AI provider is saved: exactly what 2brn will send, and to
// whom. Nothing is saved until the user confirms.
export default function CloudNotice({ provider, saving, onConfirm, onCancel }: {
  provider: string
  saving: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <Card>
      <SectionLabel>Before you save: what goes to {provider}</SectionLabel>
      <div style={{ fontSize: 'var(--k-text-body)', color: 'var(--k-fg)', lineHeight: 1.6 }}>
        To summarise your day, write your journal, answer your questions and search your history,
        2brn will send <strong>{provider}</strong>:
        <ul style={{ margin: '6px 0', paddingLeft: 20 }}>
          <li>the text it reads from your screen, with the app name and window title</li>
          <li>your activity summaries, instructions, chat messages and notes, to write journals
            and blog posts, answer chat and power search</li>
        </ul>
        The screenshots themselves stay on this computer. Once sent, that text is covered by{' '}
        {provider}’s own privacy policy and terms, so pick a provider you trust. 2brn’s authors
        receive nothing.{' '}
        <a className="k-link" href={PRIVACY_URL} target="_blank" rel="noreferrer">Read 2brn’s privacy notice</a>
      </div>
      <div style={{ display: 'flex', gap: 'var(--k-space-sm)' }}>
        <Button variant="primary" onClick={onConfirm} disabled={saving}>
          {saving ? 'Saving…' : 'I understand — save'}
        </Button>
        <Button onClick={onCancel} disabled={saving}>Go back</Button>
      </div>
    </Card>
  )
}

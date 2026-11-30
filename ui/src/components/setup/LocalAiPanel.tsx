import { useCallback, useEffect, useState } from 'react'
import type { SettingsUpdateRequest } from '../../api/types'
import { Badge, Button, Card, Field, Notice, Select, SectionLabel } from '../../ui-kit'
import { LM_STUDIO_URL, OLLAMA_DOWNLOAD_URL, OLLAMA_MODELS, OLLAMA_URL, hasModel } from '../../lib/setup'

type Detected = { ollama: string[] | null; lmstudio: string[] | null }

/** The provider shapes a local OpenAI-compatible app is saved with. */
export function localProviders(baseUrl: string, chatModel: string, embedModel: string): SettingsUpdateRequest {
  return {
    chat_provider: { type: 'openai_compatible', base_url: baseUrl, model: chatModel },
    embed_provider: { type: 'openai', base_url: baseUrl, model: embedModel },
  }
}

// "Private & free": find Ollama / LM Studio running on this computer, help get
// the recommended models into Ollama, then save. Nothing leaves the computer.
export default function LocalAiPanel({ saving, onSave }: {
  saving: boolean
  onSave: (body: SettingsUpdateRequest) => void
}) {
  const [detected, setDetected] = useState<Detected | null>(null)
  const [pulling, setPulling] = useState<string | null>(null)
  const [percent, setPercent] = useState<number | null>(null)
  const [pullError, setPullError] = useState('')

  const detect = useCallback(() => {
    setDetected(null)
    window.electronAPI.detectLocalAI()
      .then(setDetected)
      .catch(() => setDetected({ ollama: null, lmstudio: null }))
  }, [])
  useEffect(detect, [detect])

  const pull = async (model: string) => {
    setPulling(model)
    setPercent(null)
    setPullError('')
    const stop = window.electronAPI.onOllamaPullProgress(p => { if (p.model === model) setPercent(p.percent) })
    const result = await window.electronAPI.ollamaPull(model).catch(() => ({ ok: false, error: 'Download failed.' }))
    stop()
    setPulling(null)
    if (!result.ok) setPullError(result.error ?? 'Download failed.')
    detect()
  }

  const warning = (
    <Notice>
      Running AI on your own computer needs a reasonably powerful one. On an older or low-memory
      computer it can be slow and make everything else feel sluggish — if so, the Easiest option
      may suit you better.
    </Notice>
  )

  if (detected === null) {
    return <>{warning}<p className="k-field-hint" style={{ marginTop: 0 }}>Looking for Ollama and LM Studio on this computer…</p></>
  }

  const { ollama, lmstudio } = detected
  if (ollama === null && lmstudio === null) {
    return (
      <>
        {warning}
        <Card>
          <SectionLabel>Install Ollama (free)</SectionLabel>
          <ol style={{ margin: 0, paddingLeft: 20, fontSize: 'var(--k-text-body)', color: 'var(--k-fg)', lineHeight: 1.7 }}>
            <li>Download Ollama from <a className="k-link" href={OLLAMA_DOWNLOAD_URL} target="_blank" rel="noreferrer">ollama.com</a> and install it like any other app.</li>
            <li>Open Ollama. It runs quietly in the menu bar.</li>
            <li>Come back here and click <strong>Check again</strong>.</li>
          </ol>
          <div><Button onClick={detect}>Check again</Button></div>
        </Card>
      </>
    )
  }

  return (
    <>
      {warning}
      {ollama !== null && (
        <Card>
          <SectionLabel>Ollama is running</SectionLabel>
          <p className="k-field-hint" style={{ marginTop: 0 }}>
            2brn needs two models: one to understand and write, one to search. Download both (once).
          </p>
          {([
            ['Writing & chat', OLLAMA_MODELS.chat],
            ['Search', OLLAMA_MODELS.embed],
          ] as const).map(([label, model]) => (
            <div key={model.name} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 'var(--k-space-sm)' }}>
              <span style={{ fontSize: 'var(--k-text-body)', color: 'var(--k-fg)' }}>
                {label}: <code style={{ fontFamily: 'var(--k-font-mono)' }}>{model.name}</code>{' '}
                <span style={{ color: 'var(--k-muted)' }}>({model.size})</span>
              </span>
              {hasModel(ollama, model.name)
                ? <Badge tone="ok">Downloaded</Badge>
                : (
                  <Button onClick={() => { void pull(model.name) }} disabled={pulling !== null}>
                    {pulling === model.name ? (percent === null ? 'Downloading…' : `Downloading… ${percent}%`) : 'Download'}
                  </Button>
                )}
            </div>
          ))}
          {pulling && <p className="k-field-hint" style={{ marginTop: 0 }}>Downloading — this can take several minutes. Keep 2brn open.</p>}
          {pullError && <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-danger)' }}>{pullError}</p>}
          <div>
            <Button
              variant="primary"
              disabled={saving || !hasModel(ollama, OLLAMA_MODELS.chat.name) || !hasModel(ollama, OLLAMA_MODELS.embed.name)}
              onClick={() => onSave(localProviders(OLLAMA_URL, OLLAMA_MODELS.chat.name, OLLAMA_MODELS.embed.name))}
            >
              {saving ? 'Saving…' : 'Use Ollama'}
            </Button>
          </div>
        </Card>
      )}
      {lmstudio !== null && <LmStudioCard models={lmstudio} saving={saving} onSave={onSave} onRecheck={detect} />}
    </>
  )
}

function LmStudioCard({ models, saving, onSave, onRecheck }: {
  models: string[]
  saving: boolean
  onSave: (body: SettingsUpdateRequest) => void
  onRecheck: () => void
}) {
  const embedGuess = models.find(m => m.includes('embed')) ?? models[0] ?? ''
  const [chat, setChat] = useState(models.find(m => !m.includes('embed')) ?? models[0] ?? '')
  const [embed, setEmbed] = useState(embedGuess)
  const options = models.map(m => ({ value: m, label: m }))

  return (
    <Card>
      <SectionLabel>LM Studio is running</SectionLabel>
      {models.length === 0 ? (
        <>
          <p className="k-field-hint" style={{ marginTop: 0 }}>
            Download a chat model and an embedding model in LM Studio, then click Check again.
          </p>
          <div><Button onClick={onRecheck}>Check again</Button></div>
        </>
      ) : (
        <>
          <Field label="Chat model"><Select value={chat} onChange={e => setChat(e.target.value)} options={options} /></Field>
          <Field label="Embedding model" hint="Used for search. Its name usually contains “embed”.">
            <Select value={embed} onChange={e => setEmbed(e.target.value)} options={options} />
          </Field>
          <div>
            <Button variant="primary" disabled={saving || !chat || !embed} onClick={() => onSave(localProviders(LM_STUDIO_URL, chat, embed))}>
              {saving ? 'Saving…' : 'Use LM Studio'}
            </Button>
          </div>
        </>
      )}
    </Card>
  )
}

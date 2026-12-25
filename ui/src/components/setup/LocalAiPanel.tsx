import { useCallback, useEffect, useState, type ReactNode } from 'react'
import type { SettingsUpdateRequest } from '../../api/types'
import { Button, Card, Field, Notice, Select, SectionLabel } from '../../ui-kit'
import { LM_STUDIO_URL, OLLAMA_DOWNLOAD_URL, OLLAMA_STARTER_MODEL, OLLAMA_URL, chatModels } from '../../lib/setup'

type Detected = { ollama: string[] | null; lmstudio: string[] | null }

// "Private & free": find Ollama / LM Studio running on this computer, help get
// a model into Ollama if it has none, then save. Nothing leaves the computer.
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
            <li>Open Ollama. It runs quietly in the background.</li>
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
        <LocalModelCard app="Ollama" type="ollama" url={OLLAMA_URL} models={chatModels(ollama)} saving={saving} onSave={onSave}>
          <p className="k-field-hint" style={{ marginTop: 0 }}>
            2brn needs one model. This one is small enough for most computers; if you already use a
            larger one in Ollama, it will write better summaries.
          </p>
          <div>
            <Button onClick={() => { void pull(OLLAMA_STARTER_MODEL.name) }} disabled={pulling !== null}>
              {pulling === null
                ? `Download ${OLLAMA_STARTER_MODEL.name} (${OLLAMA_STARTER_MODEL.size})`
                : percent === null ? 'Downloading…' : `Downloading… ${percent}%`}
            </Button>
          </div>
          {pulling && <p className="k-field-hint" style={{ marginTop: 0 }}>Downloading — this can take several minutes. Keep 2brn open.</p>}
          {pullError && <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-danger)' }}>{pullError}</p>}
        </LocalModelCard>
      )}
      {lmstudio !== null && (
        <LocalModelCard app="LM Studio" type="openai_compatible" url={LM_STUDIO_URL} models={chatModels(lmstudio)} saving={saving} onSave={onSave}>
          <p className="k-field-hint" style={{ marginTop: 0 }}>Download a model in LM Studio, then click Check again.</p>
          <div><Button onClick={detect}>Check again</Button></div>
        </LocalModelCard>
      )}
    </>
  )
}

/** A running local AI app: pick one of its models, or `children` when it has none. */
function LocalModelCard({ app, type, url, models, saving, onSave, children }: {
  app: string
  type: string
  url: string
  models: string[]
  saving: boolean
  onSave: (body: SettingsUpdateRequest) => void
  children: ReactNode
}) {
  const [picked, setPicked] = useState('')
  const model = models.includes(picked) ? picked : models[0]

  return (
    <Card>
      <SectionLabel>{app} is running</SectionLabel>
      {models.length === 0 ? children : (
        <>
          <Field label="Model" hint="Used to understand your activity, write and chat. Search is built in.">
            <Select value={model} onChange={e => setPicked(e.target.value)} options={models.map(m => ({ value: m, label: m }))} />
          </Field>
          <div>
            <Button variant="primary" disabled={saving}
              onClick={() => onSave({ chat_provider: { type, base_url: url, model } })}>
              {saving ? 'Saving…' : `Use ${app}`}
            </Button>
          </div>
        </>
      )}
    </Card>
  )
}

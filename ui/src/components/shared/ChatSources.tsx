import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { api, ApiError } from '../../api/client'
import type { ChatEvidence, ChatSource } from '../../api/types'
import { formatPeriod, formatSourceTime } from '../../lib/chatHistory'
import { Icon } from '../../ui-kit'

/**
 * What an answer was based on (#383): a collapsed line under it that opens into the
 * entries it cited, numbered as in its text, each with its screenshot. Screenshots are
 * read from this computer, and only once the list is opened.
 */
export function ChatSources({ evidence }: { evidence: ChatEvidence }) {
  const [open, setOpen] = useState(false)
  const { sources, period } = evidence
  const searched = period ? `searched ${formatPeriod(period).toLowerCase()}` : 'searched all dates'

  if (sources.length === 0) {
    return period ? <div className="k-sources">{searched}</div> : null
  }
  return (
    <div className="k-sources">
      <button type="button" className="k-sources-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name={open ? 'chevronD' : 'chevronR'} size={12} />
        {sources.length} {sources.length === 1 ? 'source' : 'sources'} · {searched}
      </button>
      {open && (
        <ol className="k-sources-list">
          {sources.map((s, i) => (
            <li key={i} className="k-source" data-kind={s.kind}>
              {s.kind === 'activity' && <Screenshot source={s} />}
              <div>
                <div className="k-source-title">[{i + 1}] {s.title}</div>
                <div className="k-source-meta">
                  {[s.kind === 'note' && 'note', formatSourceTime(s), s.detail].filter(Boolean).join(' · ')}
                </div>
                <p className="k-source-text">{s.text}</p>
              </div>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}

type Shot = { url: string } | { missing: string } | null

/** The screenshot behind a source: a thumbnail that opens full size, or why there is none. */
function Screenshot({ source }: { source: ChatSource }) {
  const [shot, setShot] = useState<Shot>(null)
  const [enlarged, setEnlarged] = useState(false)
  const thumb = useRef<HTMLButtonElement>(null)
  const captureId = source.capture_id

  useEffect(() => {
    if (captureId === null) {
      setShot({ missing: 'Screenshot no longer saved' })
      return
    }
    let url: string | null = null
    let gone = false
    api.getCaptureImage(captureId).then(
      blob => {
        if (gone) return
        url = URL.createObjectURL(blob)
        setShot({ url })
      },
      e => {
        if (gone) return
        const status = e instanceof ApiError ? e.status : 0
        setShot({
          missing: status === 404 ? 'Screenshot no longer saved'
            : status === 503 ? 'Locked: password not loaded'
            : 'Couldn’t load the screenshot',
        })
      },
    )
    return () => {
      gone = true
      if (url) URL.revokeObjectURL(url)
    }
  }, [captureId])

  if (!shot || 'missing' in shot) {
    return (
      <div className="k-source-shot">
        {shot ? <span className="k-source-noshot">{shot.missing}</span> : <Icon name="image" size={16} />}
      </div>
    )
  }
  const label = [source.title, formatSourceTime(source)].filter(Boolean).join(', ')
  return (
    <>
      <button ref={thumb} type="button" className="k-source-shot" onClick={() => setEnlarged(true)} aria-label={`enlarge screenshot: ${label}`}>
        <img src={shot.url} alt="" />
      </button>
      {enlarged && (
        <Lightbox url={shot.url} label={label} onClose={() => { setEnlarged(false); thumb.current?.focus() }} />
      )}
    </>
  )
}

function Lightbox({ url, label, onClose }: { url: string; label: string; onClose: () => void }) {
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close.current() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return createPortal(
    <figure className="k-lightbox" role="dialog" aria-modal="true" aria-label={`screenshot: ${label}`} style={{ margin: 0 }} onClick={onClose}>
      <img src={url} alt={`Screenshot: ${label}`} onClick={e => e.stopPropagation()} />
      <figcaption>{label}</figcaption>
      <button type="button" className="k-lightbox-close" aria-label="close" autoFocus onClick={onClose}>
        <Icon name="close" size={14} />
      </button>
    </figure>,
    document.body,
  )
}

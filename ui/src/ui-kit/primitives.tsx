import { memo } from 'react'
import type { CSSProperties, ReactNode, InputHTMLAttributes, SelectHTMLAttributes } from 'react'
import ReactMarkdown from 'react-markdown'
import { useKit } from './KitProvider'
import Icon, { ICON_EMOJI, type IconName } from './Icon'
import { categoryChip } from '../utils/design'

// Shared presentation primitives. Each renders ONE markup tree for both skins;
// all skin variation comes from the `--k-*` token contract (theme/tokens.css)
// plus a handful of structural branches on `useKit().skin` where the designs
// genuinely diverge (e.g. emoji vs SVG icons).

export type { IconName }
export { Icon }

/** Centered (modern) / left-aligned (minimal) page container with skin padding. */
export function Page({ children, max, enter = true, style }: {
  children: ReactNode; max?: number | string; enter?: boolean; style?: CSSProperties
}) {
  const { skin } = useKit()
  return (
    <div
      className={skin === 'modern' && enter ? 'page-enter' : undefined}
      style={{ padding: 'var(--k-page-pad)', ...style }}
    >
      <div style={{ maxWidth: max ?? 'var(--k-page-max)', margin: '0 var(--k-page-align)' }}>
        {children}
      </div>
    </div>
  )
}

/** Page title (h1). */
export function Heading({ children, style }: { children: ReactNode; style?: CSSProperties }) {
  return (
    <h1 style={{
      margin: 0, color: 'var(--k-fg)', fontFamily: 'var(--k-font)',
      fontSize: 'var(--k-text-hero)', fontWeight: 'var(--k-heading-weight)' as CSSProperties['fontWeight'],
      letterSpacing: 'var(--k-tracking-tight)', lineHeight: 1.2,
      textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'], ...style,
    }}>
      {children}
    </h1>
  )
}

/** Dim secondary line under a heading (dates, counts). */
export function Caption({ children, style }: { children: ReactNode; style?: CSSProperties }) {
  return (
    <div style={{
      color: 'var(--k-dim)', fontSize: 'var(--k-text-sm)',
      fontWeight: 'var(--k-body-weight)' as CSSProperties['fontWeight'],
      textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'], ...style,
    }}>
      {children}
    </div>
  )
}

/** Tiny tracked section micro-label (UPPERCASE in modern, lowercase in minimal). */
export function SectionLabel({ children, style }: { children: ReactNode; style?: CSSProperties }) {
  return (
    <div style={{
      color: 'var(--k-dim)', fontSize: 'var(--k-text-label)',
      fontWeight: 'var(--k-label-weight)' as CSSProperties['fontWeight'],
      letterSpacing: 'var(--k-label-tracking)',
      textTransform: 'var(--k-label-transform)' as CSSProperties['textTransform'], ...style,
    }}>
      {children}
    </div>
  )
}

/** Ask/search row — controlled input + submit button. Submits on Enter or click. */
export function AskBox({ value, onChange, onSubmit, placeholder, submitLabel = 'Ask' }: {
  value: string
  onChange: (v: string) => void
  onSubmit: () => void
  placeholder?: string
  submitLabel?: string
}) {
  return (
    <form
      className="k-askbox"
      onSubmit={e => { e.preventDefault(); onSubmit() }}
    >
      <input
        className="k-askbox-input"
        value={value}
        onChange={e => onChange(e.target.value)}
        placeholder={placeholder}
        style={{
          padding: 'var(--k-space-sm) var(--k-space-md)',
          fontSize: 'var(--k-text-body)',
          fontWeight: 'var(--k-body-weight)' as CSSProperties['fontWeight'],
        }}
      />
      <button
        type="submit"
        className="k-askbox-btn"
        disabled={!value.trim()}
        style={{
          padding: 'var(--k-space-sm) var(--k-space-lg)',
          fontSize: 'var(--k-text-sm)',
          fontWeight: 'var(--k-emphasis-weight)' as CSSProperties['fontWeight'],
          textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'],
        }}
      >
        {submitLabel}
      </button>
    </form>
  )
}

/** Icon that follows the skin: emoji in modern, line-SVG in minimal. */
export function TileIcon({ name, size = 16 }: { name: IconName; size?: number }) {
  const { skin } = useKit()
  if (skin === 'minimal') return <Icon name={name} size={size} />
  const emoji = ICON_EMOJI[name]
  return emoji
    ? <span aria-hidden="true" style={{ fontSize: size, lineHeight: 1 }}>{emoji}</span>
    : <Icon name={name} size={size} />
}

/** Screen header — title (cased per skin), optional subtitle, right-side actions. */
export function PageHeader({ title, subtitle, right }: {
  title: ReactNode; subtitle?: ReactNode; right?: ReactNode
}) {
  return (
    <header style={{
      display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between',
      gap: 'var(--k-space-md)', flexWrap: 'wrap', marginBottom: 'var(--k-space-lg)',
    }}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--k-space-xs)' }}>
        <h1 style={{
          margin: 0, color: 'var(--k-fg)', fontFamily: 'var(--k-font)',
          fontSize: 'var(--k-text-heading)', fontWeight: 'var(--k-heading-weight)' as CSSProperties['fontWeight'],
          letterSpacing: 'var(--k-tracking-tight)', lineHeight: 1.2,
          textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'],
        }}>
          {title}
        </h1>
        {subtitle && (
          <div style={{
            fontSize: 'var(--k-text-body)', color: 'var(--k-muted)',
            fontWeight: 'var(--k-body-weight)' as CSSProperties['fontWeight'],
            textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'],
          }}>
            {subtitle}
          </div>
        )}
      </div>
      {right && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--k-space-sm)', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
          {right}
        </div>
      )}
    </header>
  )
}

/** Small status pill. `tone='ok'` is a success/health badge (green / neutral). */
export function Badge({ children, tone = 'default' }: { children: ReactNode; tone?: 'default' | 'ok' }) {
  const bg = tone === 'ok' ? 'var(--k-badge-ok-bg)' : 'var(--k-badge-bg)'
  const fg = tone === 'ok' ? 'var(--k-badge-ok-fg)' : 'var(--k-badge-fg)'
  return (
    <span style={{
      display: 'inline-block', background: bg, color: fg,
      borderRadius: 'var(--k-radius-pill)', padding: '2px 8px',
      fontSize: 'var(--k-text-label)', fontWeight: 'var(--k-label-weight)' as CSSProperties['fontWeight'],
      textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'], whiteSpace: 'nowrap',
    }}>
      {children}
    </span>
  )
}

export type ButtonVariant = 'ghost' | 'primary' | 'soft' | 'danger'

/** Action button. `primary` = filled accent (modern) / accent-on-hover (minimal);
 *  `soft` = a tinted accent action; `ghost`/`danger` as named. */
export function Button({ children, onClick, disabled, variant = 'ghost', type = 'button' }: {
  children: ReactNode; onClick?: () => void; disabled?: boolean
  variant?: ButtonVariant; type?: 'button' | 'submit'
}) {
  return (
    <button type={type} onClick={onClick} disabled={disabled} className={`k-btn k-btn--${variant}`}>
      {children}
    </button>
  )
}

/** Quiet inline text action (card-row edit / delete / run / confirm). */
export function QuietButton({ children, onClick, danger, accent, disabled }: {
  children: ReactNode; onClick?: () => void; danger?: boolean; accent?: boolean; disabled?: boolean
}) {
  const mod = danger ? ' k-quiet--danger' : accent ? ' k-quiet--accent' : ''
  return (
    <button type="button" onClick={onClick} disabled={disabled} className={`k-quiet${mod}`}>
      {children}
    </button>
  )
}

/** Generic bordered surface card. `dim` fades disabled rows. */
export function Card({ children, dim, style }: { children: ReactNode; dim?: boolean; style?: CSSProperties }) {
  return (
    <div style={{
      background: 'var(--k-surface)', border: '1px solid var(--k-rule)', borderRadius: 'var(--k-radius)',
      padding: 'var(--k-space-md)', display: 'flex', flexDirection: 'column', gap: 'var(--k-space-sm)',
      opacity: dim ? 0.55 : 1, ...style,
    }}>
      {children}
    </div>
  )
}

/** On/off pill switch (instructions, settings, plugins). */
export function Switch({ on, onToggle, disabled, label }: {
  on: boolean; onToggle: () => void; disabled?: boolean; label: string
}) {
  return (
    <button
      type="button" role="switch" aria-checked={on} aria-label={label}
      onClick={onToggle} disabled={disabled}
      style={{
        position: 'relative', flex: '0 0 auto', width: 34, height: 18, borderRadius: 9, padding: 0,
        cursor: disabled ? 'default' : 'pointer', opacity: disabled ? 0.5 : 1,
        background: on ? 'var(--k-accent)' : 'var(--k-switch-off-bg)',
        border: `1px solid ${on ? 'var(--k-accent)' : 'var(--k-switch-off-border)'}`,
        transition: 'background 0.2s ease, border-color 0.2s ease',
      }}
    >
      <span style={{
        position: 'absolute', top: 2, left: on ? 17 : 2, width: 12, height: 12, borderRadius: '50%',
        background: on ? 'var(--k-switch-knob-on)' : 'var(--k-switch-knob-off)', transition: 'left 0.2s ease',
      }} />
    </button>
  )
}

/** Bordered reading card for generated documents, with an optional action footer. */
export function ReadingCard({ children, footer }: { children: ReactNode; footer?: ReactNode }) {
  return (
    <article style={{
      border: '1px solid var(--k-rule)', borderRadius: 'var(--k-radius)',
      background: 'var(--k-surface)', padding: 'var(--k-card-pad)',
    }}>
      {children}
      {footer && (
        <div style={{
          borderTop: '1px solid var(--k-rule)', marginTop: 'var(--k-space-lg)',
          paddingTop: 'var(--k-space-md)', display: 'flex', gap: 'var(--k-space-sm)', flexWrap: 'wrap',
        }}>
          {footer}
        </div>
      )}
    </article>
  )
}

/** Large empty/error state — icon follows the skin (emoji / line-SVG). */
export function EmptyState({ icon, title, children, dashed }: {
  icon?: IconName; title?: ReactNode; children?: ReactNode; dashed?: boolean
}) {
  const { skin } = useKit()
  const boxed = skin === 'modern' && !dashed
  return (
    <div style={{
      border: dashed ? '1px dashed var(--k-rule)' : boxed ? '1px solid var(--k-rule)' : 'none',
      borderRadius: 'var(--k-radius)', background: boxed ? 'var(--k-surface)' : 'transparent',
      padding: 'var(--k-empty-pad)', textAlign: 'center', display: 'flex', flexDirection: 'column',
      alignItems: 'center', justifyContent: 'center', gap: 'var(--k-space-md)', minHeight: 280,
    }}>
      {icon && <EmptyIcon name={icon} />}
      {title && (
        <div style={{
          fontSize: skin === 'minimal' ? 'var(--k-text-lg)' : 'var(--k-text-body)',
          color: skin === 'minimal' ? 'var(--k-fg)' : 'var(--k-muted)',
          fontWeight: 'var(--k-body-weight)' as CSSProperties['fontWeight'],
          textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'],
        }}>
          {title}
        </div>
      )}
      {children && (
        <div style={{
          fontSize: 'var(--k-text-body)', color: 'var(--k-muted)', maxWidth: 440, lineHeight: 1.6,
          fontWeight: 'var(--k-body-weight)' as CSSProperties['fontWeight'],
          textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'],
        }}>
          {children}
        </div>
      )}
    </div>
  )
}

function EmptyIcon({ name }: { name: IconName }) {
  const { skin } = useKit()
  if (skin === 'minimal') {
    return <span style={{ color: 'var(--k-muted)', opacity: 0.6 }}><Icon name={name} size={28} strokeWidth={1.2} /></span>
  }
  const emoji = ICON_EMOJI[name]
  return emoji
    ? <span aria-hidden="true" style={{ fontSize: 36, lineHeight: 1, opacity: 0.2 }}>{emoji}</span>
    : <Icon name={name} size={28} />
}

const SAFE_URL_RE = /^(https?:|mailto:)/i

/** Markdown body. Modern uses the simple `.k-prose` style; minimal uses the
 *  elaborate per-variant `.m-prose` reading style (a genuine per-skin leaf).
 *  Memoised because parsing is slow: typing in Chat re-renders every earlier answer. */
export const Markdown = memo(function Markdown({ content, variant }: { content: string; variant: 'journal' | 'blog' | 'chat' }) {
  const { skin } = useKit()
  const className = skin === 'minimal' ? `m-prose m-prose--${variant}` : 'k-prose'
  return (
    <div className={className}>
      <ReactMarkdown urlTransform={url => (SAFE_URL_RE.test(url) ? url : '')}>
        {content}
      </ReactMarkdown>
    </div>
  )
})

/** Suggested-prompt pill (chat empty state). */
export function PromptPill({ children, onClick }: { children: ReactNode; onClick?: () => void }) {
  return <button type="button" onClick={onClick} className="k-pill">{children}</button>
}

/** Inline notice / warning banner. */
export function Notice({ children }: { children: ReactNode }) {
  return <div className="k-notice">{children}</div>
}

/** Titled settings section (a card with a section label). */
export function Section({ title, children, style }: { title: ReactNode; children: ReactNode; style?: CSSProperties }) {
  return (
    <section style={{
      background: 'var(--k-surface)', border: '1px solid var(--k-rule)', borderRadius: 'var(--k-radius)',
      padding: 'var(--k-space-md)', display: 'flex', flexDirection: 'column', gap: 'var(--k-space-md)', ...style,
    }}>
      <SectionLabel>{title}</SectionLabel>
      {children}
    </section>
  )
}

/** Labelled form field: label on top, optional hint below the control. The hint stays
 *  outside the <label>, or it would become part of the control's name. */
export function Field({ label, hint, children }: { label: ReactNode; hint?: ReactNode; children: ReactNode }) {
  return (
    <div>
      <label style={{ display: 'block' }}>
        <span className="k-field-label">{label}</span>
        {children}
      </label>
      {hint && <div className="k-field-hint">{hint}</div>}
    </div>
  )
}

/** Label + hint on the left, a control (switch/button) on the right. */
export function SettingRow({ label, hint, children }: { label: ReactNode; hint?: ReactNode; children: ReactNode }) {
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: 'var(--k-space-md)', alignItems: 'start' }}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <div style={{ fontSize: 'var(--k-text-body)', color: 'var(--k-fg)', textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'] }}>{label}</div>
        {hint && <div className="k-field-hint" style={{ marginTop: 0 }}>{hint}</div>}
      </div>
      {children}
    </div>
  )
}

/** Token-driven text input (full-bordered modern / bottom-rule minimal). */
export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={`k-input ${props.className ?? ''}`} style={{ width: '100%', fontSize: 'var(--k-text-sm)', ...props.style }} />
}

/** Token-driven select. */
export function Select({ options, ...rest }: SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string }[] }) {
  return (
    <select {...rest} className={`k-input ${rest.className ?? ''}`} style={{ width: '100%', fontSize: 'var(--k-text-sm)', cursor: 'pointer', ...rest.style }}>
      {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  )
}

/** Segmented control — display casing follows the skin (Day/day). */
export function Segmented<T extends string>({ value, options, onChange }: {
  value: T; options: readonly T[]; onChange: (v: T) => void
}) {
  return (
    <div className="k-seg">
      {options.map(o => (
        <button key={o} type="button" className="k-seg-btn" data-active={o === value} aria-pressed={o === value} onClick={() => onChange(o)}>
          {o}
        </button>
      ))}
    </div>
  )
}

/** Read-only labelled value box (select-all), e.g. a pairing URL or token. */
export function TokenField({ label, value, mono }: { label: ReactNode; value: string; mono?: boolean }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
      <SectionLabel>{label}</SectionLabel>
      <code style={{
        fontSize: 'var(--k-text-meta)', color: 'var(--k-fg)', wordBreak: 'break-all', userSelect: 'all',
        fontFamily: mono ? 'var(--k-font-mono)' : 'var(--k-font)', background: 'var(--k-surface)',
        border: '1px solid var(--k-rule)', borderRadius: 'var(--k-radius-sm)', padding: '6px 8px',
      }}>
        {value}
      </code>
    </div>
  )
}

/** Multi-select category filter chip. Modern is colour-coded per category;
 *  minimal is monochrome (accent fill + × when selected) — a per-skin leaf. */
export function CategoryChip({ label, cat, active, onClick }: {
  label: string; cat?: string; active: boolean; onClick: () => void
}) {
  const { skin } = useKit()
  if (skin === 'minimal') {
    return (
      <button type="button" className="k-catpill" data-active={active} aria-pressed={active} onClick={onClick}>
        {label}
        {active && <span aria-hidden="true" style={{ fontSize: 'var(--text-xs)', lineHeight: 1, opacity: 0.85 }}>×</span>}
      </button>
    )
  }
  const chip = cat ? categoryChip(cat) : null
  const activeStyle: CSSProperties = active
    ? (chip
        ? { background: chip.bg, color: chip.text, border: `1px solid ${chip.text}40` }
        : { background: 'var(--accent-glow)', color: 'var(--accent)', border: '1px solid rgba(129,140,248,0.35)' })
    : { background: 'var(--bg-surface-2)', color: 'var(--text-muted)', border: '1px solid var(--border)' }
  return (
    <button
      type="button" onClick={onClick} aria-pressed={active}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: 6, borderRadius: 999,
        padding: '4px 10px', cursor: 'pointer', fontSize: 11, fontWeight: 500,
        transition: 'background 0.1s ease, color 0.1s ease, border-color 0.1s ease', ...activeStyle,
      }}
    >
      {chip && <span style={{ width: 6, height: 6, borderRadius: '50%', background: chip.dot }} />}
      {label}
    </button>
  )
}

export interface ChatMsg { id: string; role: 'user' | 'assistant'; content: string; streaming?: boolean }

/** One chat message — a bubble (modern) or a labelled block (minimal). `children` go
 *  under the text: an answer's sources and actions. `waiting` stands in for an answer
 *  until its first words. */
export function ChatMessage({ msg, waiting, children }: { msg: ChatMsg; waiting: string; children?: ReactNode }) {
  const { skin } = useKit()
  const answer = msg.streaming && !msg.content
    ? <span role="status" className="k-chat-waiting">{waiting}</span>
    : <Markdown content={msg.content} variant="chat" />
  if (skin === 'minimal') {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--k-space-xs)' }}>
        <SectionLabel>{msg.role === 'user' ? 'you' : '2brn'}</SectionLabel>
        {msg.role === 'assistant'
          ? answer
          : <p style={{ margin: 0, fontSize: 'var(--k-text-body)', lineHeight: 1.7, color: 'var(--k-fg)', whiteSpace: 'pre-wrap' }}>{msg.content}</p>}
        {children}
      </div>
    )
  }
  return (
    <div style={{ display: 'flex', justifyContent: msg.role === 'user' ? 'flex-end' : 'flex-start' }}>
      <div className="k-bubble" data-role={msg.role}>
        {msg.role === 'assistant' ? answer : msg.content}
        {msg.streaming && (
          <span className="pulse" style={{
            display: 'inline-block', width: 6, height: 14, marginLeft: 4, borderRadius: 2,
            verticalAlign: 'middle', background: 'var(--k-accent)',
          }} />
        )}
        {children}
      </div>
    </div>
  )
}

/** Chat composer — joined accent button (modern) / bordered icon row (minimal). Enter
 *  sends and Shift+Enter adds a line. While an answer streams the box stays editable, for
 *  the next question, and the button stops the answer. */
export function ChatComposer({ value, onChange, onSubmit, onStop, loading }: {
  value: string; onChange: (v: string) => void; onSubmit: () => void; onStop: () => void; loading: boolean
}) {
  const { skin } = useKit()
  const minimal = skin === 'minimal'
  const submit = () => { if (!loading && value.trim()) onSubmit() }
  const buttonClass = minimal ? 'm-fill-btn k-composer-btn' : 'k-composer-send'
  return (
    <form className="k-composer" onSubmit={e => { e.preventDefault(); submit() }}>
      <textarea
        value={value} onChange={e => onChange(e.target.value)} rows={1}
        // Enter while composing (an IME suggestion, say Japanese) only accepts the suggestion.
        onKeyDown={e => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit() }
        }}
        placeholder="Ask your second brain…" aria-label="Ask your second brain" className={minimal ? 'k-askbox-input' : 'k-composer-input'}
      />
      {loading ? (
        // The keys keep these two apart: as one element, stopping turns it into the submit
        // button mid-click, and the browser then submits the draft.
        <button key="stop" type="button" aria-label="stop" title="Stop answering" className={buttonClass} onClick={onStop}>
          <Icon name="stop" size={minimal ? 16 : 14} />
        </button>
      ) : (
        <button key="send" type="submit" aria-label="send" disabled={!value.trim()} className={buttonClass}>
          {minimal ? <Icon name="send" size={16} /> : '↵'}
        </button>
      )}
    </form>
  )
}

/** Monospace editing textarea (journal/blog edit mode). */
export function TextArea({ value, onChange, rows = 22 }: {
  value: string; onChange: (v: string) => void; rows?: number
}) {
  return (
    <textarea
      value={value}
      onChange={e => onChange(e.target.value)}
      rows={rows}
      style={{
        width: '100%', boxSizing: 'border-box', resize: 'vertical',
        background: 'var(--k-surface)', border: '1px solid var(--k-rule-strong)',
        borderRadius: 'var(--k-radius)', padding: 'var(--k-space-md)',
        color: 'var(--k-fg)', fontFamily: 'var(--k-font-mono)', fontSize: 'var(--k-text-body)',
        fontWeight: 'var(--k-body-weight)' as CSSProperties['fontWeight'], lineHeight: 1.7, outline: 'none',
      }}
    />
  )
}

/** Navigation tile — icon + title + description, used by Home. */
export function NavTile({ icon, title, desc, onClick }: {
  icon: IconName; title: string; desc: string; onClick: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="k-navtile"
      style={{
        padding: 'var(--k-space-md)', display: 'flex', flexDirection: 'column',
        gap: 'var(--k-space-2xs)',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--k-space-sm)', color: 'var(--k-fg)' }}>
        <TileIcon name={icon} />
        <span style={{
          fontSize: 'var(--k-text-title)', color: 'var(--k-fg)',
          fontWeight: 'var(--k-emphasis-weight)' as CSSProperties['fontWeight'],
          textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'],
        }}>
          {title}
        </span>
      </div>
      <span style={{
        fontSize: 'var(--k-text-meta)', color: 'var(--k-muted)',
        fontWeight: 'var(--k-body-weight)' as CSSProperties['fontWeight'],
        textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'],
      }}>
        {desc}
      </span>
    </button>
  )
}

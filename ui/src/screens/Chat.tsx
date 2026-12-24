import { useEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { queryKeys } from '../api/queryKeys'
import { ChatSources } from '../components/shared/ChatSources'
import type { ChatMessage as Message } from '../context/ChatContext'
import { useChatSession, CHAT_CATEGORIES, SUGGESTED_PROMPTS } from '../hooks/useChatSession'
import { formatConversationTime, waitingText, withoutCitations } from '../lib/chatHistory'
import { SectionLabel, CategoryChip, ChatMessage, PromptPill, ChatComposer, Icon, useKit } from '../ui-kit'

// Unified Chat — one component for both skins. The session lives in ChatContext (above
// the routes, so it survives navigation); the chrome is token-driven CSS, and the
// genuinely-divergent pieces (message bubble vs labelled block, colour vs monochrome
// chips, joined vs bordered composer) are ui-kit leaves that branch on skin.
function ChatEmptyIcon() {
  const { skin } = useKit()
  if (skin === 'minimal') {
    return <span style={{ color: 'var(--k-muted)', opacity: 0.5 }}><Icon name="chat" size={34} strokeWidth={1.2} /></span>
  }
  return <span aria-hidden="true" style={{ fontSize: 48, opacity: 0.15 }}>💬</span>
}

/** Copy (every answer) and regenerate (the latest one). */
function AnswerActions({ message, onRegenerate, busy }: {
  message: Message; onRegenerate?: () => void; busy: boolean
}) {
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const t = setTimeout(() => setCopied(false), 1500)
    return () => clearTimeout(t)
  }, [copied])
  const copy = () => navigator.clipboard
    .writeText(withoutCitations(message.content, message.evidence?.sources.length ?? 0))
    .then(() => setCopied(true))
  return (
    <div className="k-chat-actions">
      <button type="button" className="k-chat-action" onClick={() => void copy()}>
        <Icon name={copied ? 'check' : 'copy'} size={12} /> {copied ? 'copied' : 'copy'}
      </button>
      {onRegenerate && (
        <button type="button" className="k-chat-action" disabled={busy} onClick={onRegenerate}>
          <Icon name="refresh" size={12} /> regenerate
        </button>
      )}
    </div>
  )
}

/** Saved conversations, newest first: click one to reopen it, ✎ to rename it, × to
 *  delete it (confirmed inline). */
function ChatHistoryPanel({ activeId, busy, onOpen, onDeleteActive }: {
  activeId: string; busy: boolean; onOpen: (id: string) => void; onDeleteActive: () => void
}) {
  const queryClient = useQueryClient()
  const { data, isLoading, isError } = useQuery({
    queryKey: queryKeys.chatConversations(),
    queryFn: api.listChatConversations,
    staleTime: 0,
  })
  const [confirming, setConfirming] = useState<string | null>(null)
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null)

  // Closing the box can also blur it, so Enter mustn't save twice, nor Escape save at all.
  const editing = useRef(false)
  const rename = async (from: string) => {
    if (!renaming || !editing.current) return
    editing.current = false
    const { id, title } = renaming
    setRenaming(null)
    if (!title.trim() || title.trim() === from) return
    await api.renameChatConversation(id, title.trim())
    void queryClient.invalidateQueries({ queryKey: queryKeys.chatConversations() })
  }

  const remove = async (id: string) => {
    setConfirming(null)
    await api.deleteChatConversation(id)
    // Asking on in a deleted conversation would bring it back, without its past.
    if (id === activeId) onDeleteActive()
    void queryClient.invalidateQueries({ queryKey: queryKeys.chatConversations() })
  }

  return (
    <aside className="k-chat-history" aria-label="previous conversations">
      <SectionLabel>History</SectionLabel>
      {isLoading && <p className="k-chat-history-note">Loading…</p>}
      {isError && <p className="k-chat-history-note">Couldn't load your conversations.</p>}
      {data?.length === 0 && <p className="k-chat-history-note">No saved conversations yet. Ask something to start one.</p>}
      <ul className="k-chat-history-list">
        {data?.map(c => (
          <li key={c.id} className="k-chat-history-item" data-active={c.id === activeId}>
            {confirming === c.id ? (
              <div className="k-chat-history-confirm">
                <span>Delete this conversation?</span>
                <button type="button" className="k-quiet k-quiet--danger" onClick={() => void remove(c.id)}>delete</button>
                <button type="button" className="k-quiet" onClick={() => setConfirming(null)}>cancel</button>
              </div>
            ) : renaming?.id === c.id ? (
              <input
                className="k-chat-history-rename" aria-label="conversation title" autoFocus maxLength={200}
                value={renaming.title}
                onChange={e => setRenaming({ id: c.id, title: e.target.value })}
                onFocus={e => e.target.select()}
                onBlur={() => void rename(c.title)}
                onKeyDown={e => {
                  if (e.key === 'Enter' && !e.nativeEvent.isComposing) void rename(c.title)
                  if (e.key === 'Escape') { editing.current = false; setRenaming(null) }
                }}
              />
            ) : (
              <>
                <button
                  type="button" className="k-chat-history-open" disabled={busy}
                  title={busy ? 'Wait for the current answer to finish' : undefined}
                  aria-current={c.id === activeId ? 'true' : undefined}
                  onClick={() => onOpen(c.id)}
                >
                  <span className="k-chat-history-title">{c.title}</span>
                  {c.preview && c.preview !== c.title && <span className="k-chat-history-preview">{c.preview}</span>}
                  <span className="k-chat-history-when">{formatConversationTime(c.updated_at)}</span>
                </button>
                <div className="k-chat-history-tools">
                  <button
                    type="button" className="k-chat-history-tool" aria-label={`rename “${c.title}”`}
                    onClick={() => { editing.current = true; setRenaming({ id: c.id, title: c.title }) }}
                  >
                    <Icon name="edit" size={12} />
                  </button>
                  <button
                    type="button" className="k-chat-history-tool" disabled={busy} aria-label={`delete “${c.title}”`}
                    onClick={() => setConfirming(c.id)}
                  >
                    <Icon name="close" size={12} />
                  </button>
                </div>
              </>
            )}
          </li>
        ))}
      </ul>
    </aside>
  )
}

export default function Chat() {
  const {
    conversationId, messages, input, setInput, loading, categories, toggleCategory, setCategories, send,
    stop, regenerate, newChat, openConversation, historyOpen, setHistoryOpen, scrollRef, onScroll,
  } = useChatSession()

  return (
    <div className="k-chat">
      <div className="k-chat-filter">
        <button
          type="button" className="k-chat-tool" data-active={historyOpen} aria-expanded={historyOpen}
          onClick={() => setHistoryOpen(!historyOpen)}
        >
          <Icon name="history" size={13} /> history
        </button>
        <button
          type="button" className="k-chat-tool" disabled={loading || messages.length === 0}
          title="Start a new conversation" aria-label="new chat"
          onClick={() => newChat()}
        >
          <Icon name="plus" size={13} /> new
        </button>
        <span className="k-chat-filter-sep" aria-hidden="true" />
        <SectionLabel style={{ marginRight: 'var(--k-space-xs)' }}>Filter</SectionLabel>
        <CategoryChip label="all categories" active={categories.length === 0} onClick={() => setCategories([])} />
        {CHAT_CATEGORIES.map(c => (
          <CategoryChip key={c} label={c} cat={c} active={categories.includes(c)} onClick={() => toggleCategory(c)} />
        ))}
      </div>

      <div className="k-chat-body" data-history={historyOpen}>
        {historyOpen && (
          <ChatHistoryPanel activeId={conversationId} busy={loading} onOpen={id => void openConversation(id)} onDeleteActive={() => newChat()} />
        )}
        <div className="k-chat-scroll" ref={scrollRef} onScroll={onScroll}>
          {messages.length === 0 ? (
            <div style={{
              height: '100%', minHeight: 320, display: 'flex', flexDirection: 'column',
              alignItems: 'center', justifyContent: 'center', gap: 'var(--k-space-md)', textAlign: 'center',
            }}>
              <ChatEmptyIcon />
              <div style={{
                fontSize: 'var(--k-text-lg)', color: 'var(--k-dim)',
                textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'],
              }}>
                Ask anything about your past activity
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 'var(--k-space-xs)', justifyContent: 'center', maxWidth: 460 }}>
                {SUGGESTED_PROMPTS.map(p => <PromptPill key={p} onClick={() => send(p)}>{p}</PromptPill>)}
              </div>
            </div>
          ) : (
            <div className="k-chat-msgs">
              {messages.map((m, i) => (
                <ChatMessage key={m.id} msg={m} waiting={waitingText(m.reading)}>
                  {m.role === 'assistant' && m.evidence && !m.streaming && <ChatSources evidence={m.evidence} />}
                  {m.role === 'assistant' && !m.streaming && (
                    <AnswerActions message={m} busy={loading} onRegenerate={i === messages.length - 1 ? regenerate : undefined} />
                  )}
                </ChatMessage>
              ))}
            </div>
          )}
        </div>
      </div>

      <ChatComposer value={input} onChange={setInput} onSubmit={() => send()} onStop={stop} loading={loading} />
    </div>
  )
}

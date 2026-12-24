import { useState } from 'react'
import type { CSSProperties } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { queryKeys } from '../api/queryKeys'
import { ChatSources } from '../components/shared/ChatSources'
import { useChatSession, CHAT_CATEGORIES, SUGGESTED_PROMPTS } from '../hooks/useChatSession'
import { formatConversationTime } from '../lib/chatHistory'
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

/** Saved conversations, newest first: click one to reopen it, × to delete (confirmed inline). */
function ChatHistoryPanel({ activeId, busy, onOpen }: {
  activeId: string; busy: boolean; onOpen: (id: string) => void
}) {
  const queryClient = useQueryClient()
  const { data, isLoading, isError } = useQuery({
    queryKey: queryKeys.chatConversations(),
    queryFn: api.listChatConversations,
    staleTime: 0,
  })
  const [confirming, setConfirming] = useState<string | null>(null)

  const remove = async (id: string) => {
    setConfirming(null)
    await api.deleteChatConversation(id)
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
                <button
                  type="button" className="k-chat-history-delete" aria-label={`delete “${c.title}”`}
                  onClick={() => setConfirming(c.id)}
                >
                  <Icon name="close" size={12} />
                </button>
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
    newChat, openConversation, historyOpen, setHistoryOpen, bottomRef,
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
          <ChatHistoryPanel activeId={conversationId} busy={loading} onOpen={id => void openConversation(id)} />
        )}
        <div className="k-chat-scroll">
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
              {messages.map(m => (
                <ChatMessage key={m.id} msg={m}>
                  {m.evidence && !m.streaming && <ChatSources evidence={m.evidence} />}
                </ChatMessage>
              ))}
              <div ref={bottomRef} />
            </div>
          )}
        </div>
      </div>

      <ChatComposer value={input} onChange={setInput} onSubmit={() => send()} loading={loading} />
    </div>
  )
}

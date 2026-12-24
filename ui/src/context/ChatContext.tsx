import { createContext, useCallback, useContext, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ChatStreamError } from '../api/client'
import { queryKeys } from '../api/queryKeys'
import type { ChatEvidence, ChatReading } from '../api/types'
import { useAppDate } from './DateContext'
import { toChatHistory } from '../lib/chatHistory'

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  streaming?: boolean
  /** A failed or cut-off reply — shown, but never sent back as conversation history. */
  error?: boolean
  /** What the model is reading, until its first words. */
  reading?: ChatReading
  /** What a finished answer was based on. */
  evidence?: ChatEvidence
}

/** Shown for a saved reply that was cut off before any text arrived. */
export const INTERRUPTED_REPLY = '_No reply: the request was interrupted._'

interface ChatSession {
  /** The open conversation. Its id is minted here, so the daemon saves it on the first question. */
  conversationId: string
  messages: ChatMessage[]
  input: string
  setInput: (v: string) => void
  loading: boolean
  categories: string[]
  setCategories: (c: string[]) => void
  toggleCategory: (c: string) => void
  send: (question?: string) => Promise<void>
  /** Stop the answer being written, keeping what there is of it. */
  stop: () => void
  /** Answer the latest question again, replacing its answer. */
  regenerate: () => void
  /** Start a fresh conversation, optionally asking its first question right away. */
  newChat: (question?: string) => void
  openConversation: (id: string) => Promise<void>
  /** Whether the history panel is open (kept while you visit other screens). */
  historyOpen: boolean
  setHistoryOpen: (open: boolean) => void
}

const ChatContext = createContext<ChatSession | null>(null)

/**
 * The chat session, held above the routes: leaving Chat neither aborts a reply that is
 * still streaming nor forgets the conversation (#373). The daemon saves every question
 * and reply under `conversationId`, so past conversations can be reopened from History.
 */
export function ChatSessionProvider({ children }: { children: ReactNode }) {
  const { selectedDate, chatDateOverridden } = useAppDate()
  const queryClient = useQueryClient()
  const [conversationId, setConversationId] = useState<string>(() => crypto.randomUUID())
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [categories, setCategories] = useState<string[]>([])
  const [historyOpen, setHistoryOpen] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  const streamAccRef = useRef('')
  const rafRef = useRef<number | null>(null)
  // Stale-closure guard: a stream that finishes after the user opened another
  // conversation must not write into it.
  const conversationRef = useRef(conversationId)
  conversationRef.current = conversationId

  // The effective date filter: empty string if user cleared it, otherwise the shared date
  const dateFilter = chatDateOverridden ? '' : selectedDate

  const toggleCategory = useCallback((c: string) =>
    setCategories(prev => (prev.includes(c) ? prev.filter(x => x !== c) : [...prev, c])), [])

  const openConversation = useCallback(async (id: string) => {
    if (loading) return
    const conv = await api.getChatConversation(id)
    setConversationId(conv.id)
    setMessages(conv.messages.map(m => ({
      id: `saved-${m.id}`,
      role: m.role,
      content: m.error && !m.content.trim() ? INTERRUPTED_REPLY : m.content,
      error: m.error,
      evidence: { sources: m.sources, period: m.period },
    })))
  }, [loading])

  // Ask `question` in conversation `sentIn`, whose turns so far are `prior`. With
  // `regenerate` it is the latest question already, and its answer is replaced.
  const ask = async (question: string, sentIn: string, prior: ChatMessage[], regenerate = false) => {
    if (!question.trim() || loading) return
    setLoading(true)
    const controller = new AbortController()
    abortRef.current = controller
    streamAccRef.current = ''
    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current)

    // The conversation so far (before this question), so follow-ups keep their context.
    const history = toChatHistory(prior)

    // Target updates by the assistant message's stable id, not by array index
    // (index-based updates can hit the wrong message and are fragile).
    const assistantId = crypto.randomUUID()
    setMessages([
      ...prior,
      { id: crypto.randomUUID(), role: 'user', content: question },
      { id: assistantId, role: 'assistant', content: '', streaming: true },
    ])
    const setAssistant = (patch: Partial<ChatMessage>) => {
      if (conversationRef.current !== sentIn) return
      setMessages(prev => prev.map(m => (m.id === assistantId ? { ...m, ...patch } : m)))
    }
    const stopRaf = () => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current)
        rafRef.current = null
      }
    }
    const scheduleFlush = () => {
      if (rafRef.current !== null) return
      rafRef.current = requestAnimationFrame(() => {
        rafRef.current = null
        setAssistant({ content: streamAccRef.current, streaming: true })
      })
    }

    try {
      for await (const chunk of api.chatStream(question, {
        date: dateFilter || undefined,
        categories: categories.length ? categories : undefined,
        history,
        conversationId: sentIn,
        regenerate,
        signal: controller.signal,
        onReading: reading => setAssistant({ reading }),
        onEvidence: evidence => setAssistant({ evidence }),
      })) {
        streamAccRef.current += chunk
        scheduleFlush()
      }
      stopRaf()
      setAssistant({ content: streamAccRef.current, streaming: false })
    } catch (e) {
      stopRaf()
      if (controller.signal.aborted) {
        setAssistant({ content: streamAccRef.current || INTERRUPTED_REPLY, streaming: false, error: true })
        return
      }
      setAssistant({
        content: e instanceof ChatStreamError ? e.message : 'Something went wrong. Please try again.',
        streaming: false,
        error: true,
      })
    } finally {
      setLoading(false)
      void queryClient.invalidateQueries({ queryKey: queryKeys.chatConversations() })
    }
  }

  const send = async (question: string = input) => {
    if (loading) return
    setInput('')
    await ask(question, conversationId, messages)
  }

  const stop = () => abortRef.current?.abort()

  const regenerate = () => {
    const last = messages.map(m => m.role).lastIndexOf('user')
    if (last >= 0) void ask(messages[last].content, conversationId, messages.slice(0, last), true)
  }

  const newChat = (question?: string) => {
    if (loading) return
    const id = crypto.randomUUID()
    conversationRef.current = id
    setConversationId(id)
    setMessages([])
    if (question) void ask(question, id, [])
  }

  return (
    <ChatContext.Provider value={{
      conversationId, messages, input, setInput, loading, categories, setCategories, toggleCategory,
      send, stop, regenerate, newChat, openConversation, historyOpen, setHistoryOpen,
    }}>
      {children}
    </ChatContext.Provider>
  )
}

export function useChatContext(): ChatSession {
  const ctx = useContext(ChatContext)
  if (!ctx) throw new Error('useChatSession must be used inside <ChatSessionProvider>')
  return ctx
}

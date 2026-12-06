import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useAppDate } from '../context/DateContext'
import { useChatContext } from '../context/ChatContext'

export type { ChatMessage } from '../context/ChatContext'

export const CHAT_CATEGORIES = ['work','research','play','learning','communication','creative','admin','other']

/** Empty-state example queries, shared so every skin offers the same prompts. */
export const SUGGESTED_PROMPTS = [
  'what did i work on this morning?',
  'how focused was i today?',
  'summarise my day so far',
]

/**
 * The Chat screen's view of the app-level chat session (ChatContext): the session
 * itself outlives the screen, so leaving Chat keeps the conversation and any reply
 * still streaming. This hook adds only what belongs to the visible screen: the
 * question handed over from Home's ask box, scroll-to-latest, and the date reset.
 */
export function useChatSession() {
  const session = useChatContext()
  const { newChat } = session
  const location = useLocation()
  const navigate = useNavigate()
  const { setChatDateOverridden } = useAppDate()
  const bottomRef = useRef<HTMLDivElement>(null)
  const handled = useRef(false)

  // A question asked from Home starts a fresh conversation. The router state is
  // cleared once consumed, so coming back to Chat later doesn't ask it again.
  const initialQuestion = (location.state as { initialQuestion?: string } | null)?.initialQuestion
  useEffect(() => {
    if (!initialQuestion || handled.current) return
    handled.current = true
    navigate(location.pathname, { replace: true, state: null })
    // Mid-answer, a new conversation can't start yet: leave the question in the box.
    if (session.loading) session.setInput(initialQuestion)
    else newChat(initialQuestion)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // When user leaves Chat, reset the override so other sections see the real date
  useEffect(() => {
    return () => { setChatDateOverridden(false) }
  }, [setChatDateOverridden])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [session.messages])

  return { ...session, bottomRef }
}

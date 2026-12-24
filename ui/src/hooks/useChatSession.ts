import { useEffect, useLayoutEffect, useRef } from 'react'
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
 * question handed over from Home's ask box, following the answer as it is written, and the date reset.
 */
export function useChatSession() {
  const session = useChatContext()
  const { newChat } = session
  const location = useLocation()
  const navigate = useNavigate()
  const { setChatDateOverridden } = useAppDate()
  const scrollRef = useRef<HTMLDivElement>(null)
  const following = useRef(true)
  const lastTop = useRef(0)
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

  const onScroll = () => {
    const el = scrollRef.current
    if (!el) return
    const up = el.scrollTop < lastTop.current
    lastTop.current = el.scrollTop
    // Only scrolling up lets go: opening a panel rewraps the text, which moves the bottom
    // away. Coming back down needs to be close, not exact, as the answer keeps growing.
    // 1px for up, not 0: a shrinking page also moves up, and scrollTop is fractional.
    if (el.scrollHeight - el.scrollTop - el.clientHeight < (up ? 1 : 50)) following.current = true
    else if (up) following.current = false
  }

  // A new question, or another conversation, always shows its latest message.
  const latestId = session.messages.at(-1)?.id
  useLayoutEffect(() => { following.current = true }, [latestId])

  useLayoutEffect(() => {
    const el = scrollRef.current
    if (!following.current || !el) return
    el.scrollTop = el.scrollHeight
    lastTop.current = el.scrollTop
  }, [session.messages])

  return { ...session, scrollRef, onScroll }
}

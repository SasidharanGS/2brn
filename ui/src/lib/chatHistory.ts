export interface ChatTurn {
  role: 'user' | 'assistant'
  content: string
}

interface HistorySource extends ChatTurn {
  streaming?: boolean
  error?: boolean
}

/** Mirror the daemon's caps (6 exchanges, 2000 chars/turn); it enforces them again. */
export const MAX_HISTORY_MESSAGES = 12
export const MAX_HISTORY_CHARS = 2000

/**
 * The prior conversation to send with a new chat question: finished, successful turns
 * only (no in-flight stream, no "something went wrong" placeholders, no blanks), newest
 * last, capped. Kept pure so it's unit-testable.
 */
export function toChatHistory(messages: readonly HistorySource[]): ChatTurn[] {
  return messages
    .filter(m => !m.streaming && !m.error && m.content.trim() !== '')
    .map(m => ({ role: m.role, content: m.content.slice(0, MAX_HISTORY_CHARS) }))
    .slice(-MAX_HISTORY_MESSAGES)
}

/**
 * When a saved conversation was last active, for the history list: the time today,
 * "yesterday", the weekday within the past week, else the date ("6 dec", plus the
 * year once it's a different one). Lowercase; skins that title-case do it in CSS.
 */
export function formatConversationTime(iso: string, now: Date = new Date()): string {
  const when = new Date(iso)
  if (Number.isNaN(when.getTime())) return ''
  const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  const days = Math.round((startOfDay(now) - startOfDay(when)) / 86_400_000)
  if (days <= 0) return when.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
  if (days === 1) return 'yesterday'
  if (days < 7) return when.toLocaleDateString(undefined, { weekday: 'long' }).toLowerCase()
  const sameYear = when.getFullYear() === now.getFullYear()
  return when
    .toLocaleDateString('en-GB', { day: 'numeric', month: 'short', ...(sameYear ? {} : { year: 'numeric' }) })
    .toLowerCase()
}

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

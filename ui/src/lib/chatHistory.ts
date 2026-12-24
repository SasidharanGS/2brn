import type { ChatReading } from '../api/types'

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
 * year once it's a different one). Lowercase; themes that title-case do it in CSS.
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

const day = (d: Date, now: Date) =>
  d.toLocaleDateString('en-GB', {
    day: 'numeric', month: 'short', ...(d.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
  })
const clock = (d: Date) => d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })

/**
 * The dates an answer was drawn from: "23 Dec", "14 Dec – 20 Dec", or with hours when it
 * covers part of a day ("23 Dec, 12:00 – 17:00").
 */
export function formatPeriod(period: { start: string; end: string }, now: Date = new Date()): string {
  const start = new Date(period.start)
  const end = new Date(period.end)
  const atMidnight = (d: Date) => d.getHours() === 0 && d.getMinutes() === 0
  const last = new Date(end.getTime() - 1) // `end` is exclusive: midnight belongs to the day before
  const sameDay = start.toDateString() === last.toDateString()
  if (atMidnight(start) && atMidnight(end)) {
    return sameDay ? day(start, now) : `${day(start, now)} – ${day(last, now)}`
  }
  return sameDay
    ? `${day(start, now)}, ${clock(start)} – ${clock(end)}`
    : `${day(start, now)} ${clock(start)} – ${day(end, now)} ${clock(end)}`
}

/** When a cited entry happened: "23 dec, 09:12 – 09:40", or one time for a single moment. */
export function formatSourceTime(source: { start: string | null; end: string | null }, now: Date = new Date()): string {
  if (!source.start) return ''
  if (source.end) return formatPeriod({ start: source.start, end: source.end }, now).toLowerCase()
  const start = new Date(source.start)
  return `${day(start, now)}, ${clock(start)}`.toLowerCase()
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** The line shown until an answer's first words: "Reading 24 entries from 23 Dec and 3 notes…". */
export function waitingText(reading?: ChatReading, now: Date = new Date()): string {
  if (!reading) return 'Searching…'
  const from = reading.period ? formatPeriod(reading.period, now) : 'all dates'
  const notes = reading.notes ? ` and ${count(reading.notes, 'note', 'notes')}` : ''
  return `Reading ${count(reading.entries, 'entry', 'entries')} from ${from}${notes}…`
}

/** An answer's text to copy elsewhere, without its [1] markers: their sources stay behind. */
export function withoutCitations(text: string, sourceCount: number): string {
  return text.replace(/ ?\[(\d{1,3})\]/g, (marker, n) => (Number(n) >= 1 && Number(n) <= sourceCount ? '' : marker))
}

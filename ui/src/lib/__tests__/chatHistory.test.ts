import { describe, expect, it } from 'vitest'
import { MAX_HISTORY_CHARS, MAX_HISTORY_MESSAGES, formatConversationTime, formatPeriod, toChatHistory, waitingText } from '../chatHistory'

describe('toChatHistory', () => {
  it('sends finished turns in order, without UI-only fields', () => {
    expect(toChatHistory([
      { role: 'user', content: 'what did I do?' },
      { role: 'assistant', content: 'You coded.' },
    ])).toEqual([
      { role: 'user', content: 'what did I do?' },
      { role: 'assistant', content: 'You coded.' },
    ])
  })

  it('skips in-flight streams, failed replies and blank messages', () => {
    expect(toChatHistory([
      { role: 'user', content: 'q1' },
      { role: 'assistant', content: 'Something went wrong. Please try again.', error: true },
      { role: 'user', content: 'q2' },
      { role: 'assistant', content: 'partial', streaming: true },
      { role: 'assistant', content: '   ' },
    ])).toEqual([
      { role: 'user', content: 'q1' },
      { role: 'user', content: 'q2' },
    ])
  })

  it('trims very long messages to the per-turn cap', () => {
    const out = toChatHistory([{ role: 'assistant', content: 'y'.repeat(MAX_HISTORY_CHARS + 10) }])
    expect(out[0].content).toHaveLength(MAX_HISTORY_CHARS)
  })

  it('keeps only the most recent messages', () => {
    const many = Array.from({ length: 30 }, (_, i) => ({ role: 'user' as const, content: `m${i}` }))
    const out = toChatHistory(many)
    expect(out).toHaveLength(MAX_HISTORY_MESSAGES)
    expect(out.at(-1)?.content).toBe('m29')
  })
})

describe('formatConversationTime', () => {
  const now = new Date(2026, 11, 6, 18, 0) // Sun 6 Dec 2026, local time

  it('shows the time for today, "yesterday", then the weekday within a week', () => {
    expect(formatConversationTime(new Date(2026, 11, 6, 9, 5).toISOString(), now)).toMatch(/09.05/)
    expect(formatConversationTime(new Date(2026, 11, 5, 23, 0).toISOString(), now)).toBe('yesterday')
    expect(formatConversationTime(new Date(2026, 11, 2, 12, 0).toISOString(), now)).toBe(
      new Date(2026, 11, 2).toLocaleDateString(undefined, { weekday: 'long' }).toLowerCase(),
    )
  })

  it('shows the date after a week, with the year only when it differs', () => {
    expect(formatConversationTime(new Date(2026, 10, 20, 12, 0).toISOString(), now)).toBe('20 nov')
    expect(formatConversationTime(new Date(2025, 10, 20, 12, 0).toISOString(), now)).toBe('20 nov 2025')
  })

  it('returns an empty string for an unreadable timestamp', () => {
    expect(formatConversationTime('not a date', now)).toBe('')
  })
})

describe('formatPeriod', () => {
  const now = new Date(2026, 11, 24)
  const fmt = (start: string, end: string) => formatPeriod({ start, end }, now)

  it('treats the end as exclusive', () => {
    expect(fmt('2026-12-23T00:00:00', '2026-12-24T00:00:00')).toBe('23 Dec')
    expect(fmt('2026-12-14T00:00:00', '2026-12-21T00:00:00')).toBe('14 Dec – 20 Dec')
    expect(fmt('2025-12-30T00:00:00', '2025-12-31T00:00:00')).toBe('30 Dec 2025')
  })

  it('adds hours for part of a day', () => {
    expect(fmt('2026-12-23T12:00:00', '2026-12-23T17:00:00')).toMatch(/^23 Dec, 12.00.* – 0?5.00|^23 Dec, 12:00 – 17:00/)
    expect(fmt('2026-12-23T18:00:00', '2026-12-24T05:00:00')).toMatch(/^23 Dec .* – 24 Dec .*/)
  })
})

describe('waitingText', () => {
  const now = new Date(2026, 11, 24)
  const period = { start: '2026-12-23T00:00:00', end: '2026-12-24T00:00:00', named: true }

  it('says what is being read, and from when', () => {
    expect(waitingText(undefined, now)).toBe('Searching…')
    expect(waitingText({ entries: 24, notes: 0, period }, now)).toBe('Reading 24 entries from 23 Dec…')
    expect(waitingText({ entries: 1, notes: 0, period: null }, now)).toBe('Reading 1 entry from all dates…')
  })

  it('counts notes apart, since they can be from other dates', () => {
    expect(waitingText({ entries: 0, notes: 3, period }, now)).toBe('Reading 0 entries from 23 Dec and 3 notes…')
  })
})

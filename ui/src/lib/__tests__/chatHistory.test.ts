import { describe, expect, it } from 'vitest'
import { MAX_HISTORY_CHARS, MAX_HISTORY_MESSAGES, toChatHistory } from '../chatHistory'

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

import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest'
import { render, screen, fireEvent, within, waitFor } from '@testing-library/react'
import { MemoryRouter, Routes, Route, Link } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { KitProvider } from '../../ui-kit'
import { DateProvider } from '../../context/DateContext'
import { ChatSessionProvider } from '../../context/ChatContext'
import type { Skin } from '../../theme/ThemeContext'
import Chat from '../Chat'

vi.mock('../../api/client', () => ({
  api: {
    chatStream: vi.fn(),
    listChatConversations: vi.fn(),
    getChatConversation: vi.fn(),
    deleteChatConversation: vi.fn(),
  },
  ChatStreamError: class extends Error {},
}))

import { api } from '../../api/client'

const SAVED = {
  id: '11111111-1111-4111-8111-111111111111',
  title: 'what did i work on yesterday?',
  created_at: '2026-12-05T09:00:00+00:00',
  updated_at: '2026-12-05T09:01:00+00:00',
  message_count: 2,
  preview: 'You worked on the release notes.',
}

/** Chat plus a second screen, inside the same providers the app uses. */
function renderApp(skin: Skin = 'minimal') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <KitProvider skin={skin}>
        <DateProvider>
          <MemoryRouter initialEntries={['/chat']}>
            <ChatSessionProvider>
              <Link to="/timeline">to timeline</Link>
              <Link to="/chat">to chat</Link>
              <Routes>
                <Route path="/chat" element={<Chat />} />
                <Route path="/timeline" element={<p>timeline screen</p>} />
              </Routes>
            </ChatSessionProvider>
          </MemoryRouter>
        </DateProvider>
      </KitProvider>
    </QueryClientProvider>,
  )
}

/** A chat stream that yields `chunks`, then waits for `release()` before finishing. */
function heldStream(chunks: string[]) {
  let release!: () => void
  const done = new Promise<void>(r => { release = r })
  ;(api.chatStream as Mock).mockImplementation(async function* () {
    for (const c of chunks) yield c
    await done
  })
  return { release }
}

describe('Chat (unified screen)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    Element.prototype.scrollIntoView = vi.fn() // not implemented by jsdom
    ;(api.listChatConversations as Mock).mockResolvedValue([SAVED])
  })

  it.each<Skin>(['modern', 'minimal'])('renders the filter bar, empty prompt and composer in %s skin', skin => {
    renderApp(skin)
    expect(screen.getByText(/Ask anything about your past activity/i)).toBeInTheDocument()
    expect(screen.getByText(/^Filter$/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /all categories/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^work$/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /history/i })).toBeInTheDocument()
    // Suggested prompts (from SUGGESTED_PROMPTS) + a send control.
    expect(screen.getByRole('button', { name: /summarise my day so far/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /send/i })).toBeInTheDocument()
    expect(screen.getByPlaceholderText(/Ask your second brain/i)).toBeInTheDocument()
  })

  it('keeps the conversation, and a reply still streaming, when you leave Chat and come back', async () => {
    const { release } = heldStream(['Mostly ', 'focused.'])
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: /how focused was i today/i }))
    expect(await screen.findByText('Mostly focused.')).toBeInTheDocument()

    fireEvent.click(screen.getByText('to timeline'))
    expect(screen.getByText('timeline screen')).toBeInTheDocument()
    release() // the answer finishes while Chat isn't on screen
    fireEvent.click(screen.getByText('to chat'))

    expect(await screen.findByText('Mostly focused.')).toBeInTheDocument()
    expect(screen.getByText('how focused was i today?')).toBeInTheDocument()
    // The stream was never aborted, and it carried the conversation id for saving.
    const [, , , signal, , conversationId] = (api.chatStream as Mock).mock.calls[0]
    expect(signal).toBeUndefined()
    expect(conversationId).toMatch(/^[0-9a-f-]{36}$/)
  })

  it('lists saved conversations and reopens one', async () => {
    ;(api.getChatConversation as Mock).mockResolvedValue({
      ...SAVED,
      messages: [
        { id: 1, role: 'user', content: 'what did i work on yesterday?', error: false, created_at: SAVED.created_at },
        { id: 2, role: 'assistant', content: 'You worked on the release notes.', error: false, created_at: SAVED.updated_at },
      ],
    })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: /history/i }))
    const panel = await screen.findByRole('complementary', { name: /previous conversations/i })
    expect(await within(panel).findByText(SAVED.title)).toBeInTheDocument()
    expect(within(panel).getByText(SAVED.preview)).toBeInTheDocument()

    fireEvent.click(within(panel).getByText(SAVED.title))
    // The preview stays in the panel; the reopened reply joins it in the messages.
    await waitFor(() => expect(screen.getAllByText('You worked on the release notes.')).toHaveLength(2))
    expect(api.getChatConversation).toHaveBeenCalledWith(SAVED.id)
  })

  it('follow-ups in a reopened conversation send its history and id', async () => {
    ;(api.getChatConversation as Mock).mockResolvedValue({
      ...SAVED,
      messages: [
        { id: 1, role: 'user', content: 'q1', error: false, created_at: SAVED.created_at },
        { id: 2, role: 'assistant', content: 'a1', error: false, created_at: SAVED.updated_at },
      ],
    })
    heldStream(['ok']).release()
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: /history/i }))
    fireEvent.click(await screen.findByText(SAVED.title))
    await screen.findByText('a1')

    fireEvent.change(screen.getByPlaceholderText(/Ask your second brain/i), { target: { value: 'and then?' } })
    fireEvent.click(screen.getByRole('button', { name: /send/i }))
    await screen.findByText('ok')
    const [question, , , , history, conversationId] = (api.chatStream as Mock).mock.calls[0]
    expect(question).toBe('and then?')
    expect(history).toEqual([{ role: 'user', content: 'q1' }, { role: 'assistant', content: 'a1' }])
    expect(conversationId).toBe(SAVED.id)
  })

  it('deletes a conversation only after confirming', async () => {
    ;(api.deleteChatConversation as Mock).mockResolvedValue({ ok: true })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: /history/i }))
    fireEvent.click(await screen.findByRole('button', { name: /delete “what did i work on yesterday\?”/i }))
    expect(api.deleteChatConversation).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: /^delete$/i }))
    expect(api.deleteChatConversation).toHaveBeenCalledWith(SAVED.id)
  })
})

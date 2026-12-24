import { describe, it, expect, vi, beforeEach, afterEach, type Mock } from 'vitest'
import { act, render, screen, fireEvent, within, waitFor } from '@testing-library/react'
import { MemoryRouter, Routes, Route, Link } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { KitProvider } from '../../ui-kit'
import { DateProvider } from '../../context/DateContext'
import { ChatSessionProvider } from '../../context/ChatContext'
import ReactMarkdown from 'react-markdown'
import type { Skin } from '../../theme/ThemeContext'
import Chat from '../Chat'

vi.mock('../../api/client', () => ({
  api: {
    chatStream: vi.fn(),
    listChatConversations: vi.fn(),
    getChatConversation: vi.fn(),
    deleteChatConversation: vi.fn(),
    renameChatConversation: vi.fn(),
    getCaptureImage: vi.fn(),
  },
  ApiError: class extends Error { constructor(public status: number) { super() } },
  ChatStreamError: class extends Error {},
}))

// The real renderer, counted.
vi.mock('react-markdown', async original => ({
  default: vi.fn((await original<typeof import('react-markdown')>()).default),
}))

import { api, ApiError } from '../../api/client'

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
    // It carried the conversation id for saving.
    const [, { conversationId }] = (api.chatStream as Mock).mock.calls[0]
    expect(conversationId).toMatch(/^[0-9a-f-]{36}$/)
  })

  it('lists saved conversations and reopens one', async () => {
    ;(api.getChatConversation as Mock).mockResolvedValue({
      ...SAVED,
      messages: [
        { id: 1, role: 'user', content: 'what did i work on yesterday?', error: false, created_at: SAVED.created_at, sources: [], period: null },
        { id: 2, role: 'assistant', content: 'You worked on the release notes.', error: false, created_at: SAVED.updated_at, sources: [], period: null },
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
        { id: 1, role: 'user', content: 'q1', error: false, created_at: SAVED.created_at, sources: [], period: null },
        { id: 2, role: 'assistant', content: 'a1', error: false, created_at: SAVED.updated_at, sources: [], period: null },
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
    const [question, { history, conversationId }] = (api.chatStream as Mock).mock.calls[0]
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

  describe('sources', () => {
    const activity = {
      kind: 'activity', title: 'Code', text: 'Wrote the parser', detail: 'work, focused',
      start: '2026-12-05T09:12:00', end: '2026-12-05T09:40:00', capture_id: 7,
    }
    const note = { kind: 'note', title: 'Plan', text: 'Ship it', detail: '', start: null, end: null, capture_id: null }
    const period = { start: '2026-12-05T00:00:00', end: '2026-12-06T00:00:00', named: true }

    async function openAnswer(sources: unknown[]) {
      ;(api.getChatConversation as Mock).mockResolvedValue({
        ...SAVED,
        messages: [{ id: 2, role: 'assistant', content: 'You coded [1].', error: false, created_at: SAVED.updated_at, sources, period }],
      })
      renderApp()
      fireEvent.click(screen.getByRole('button', { name: 'history' }))
      fireEvent.click(await screen.findByText(SAVED.title))
      await screen.findByText('You coded [1].')
    }

    beforeEach(() => {
      URL.createObjectURL = vi.fn(() => 'blob:shot')
      URL.revokeObjectURL = vi.fn()
      ;(api.getCaptureImage as Mock).mockResolvedValue(new Blob(['jpg']))
    })

    it('stay collapsed, and load no screenshot, until opened', async () => {
      await openAnswer([activity, note])
      const toggle = screen.getByRole('button', { name: /2 sources · searched 5 dec/i })
      expect(toggle).toHaveAttribute('aria-expanded', 'false')
      expect(api.getCaptureImage).not.toHaveBeenCalled()

      fireEvent.click(toggle)
      expect(screen.getByText('[1] Code')).toBeInTheDocument()
      expect(screen.getByText('[2] Plan')).toBeInTheDocument()
      expect(await screen.findByRole('button', { name: /enlarge screenshot: Code/i })).toBeInTheDocument()
      expect((api.getCaptureImage as Mock).mock.calls).toEqual([[7]]) // the note has none
    })

    it('open a screenshot full size, and close it with Escape', async () => {
      await openAnswer([activity])
      fireEvent.click(screen.getByRole('button', { name: /1 source/i }))
      fireEvent.click(await screen.findByRole('button', { name: /enlarge screenshot/i }))
      expect(screen.getByRole('dialog', { name: /screenshot: Code/i })).toBeInTheDocument()
      fireEvent.keyDown(window, { key: 'Escape' })
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })

    it('keep their text when the screenshot was purged', async () => {
      ;(api.getCaptureImage as Mock).mockRejectedValue(new ApiError(404, ''))
      await openAnswer([activity])
      fireEvent.click(screen.getByRole('button', { name: /1 source/i }))
      expect(await screen.findByText('Screenshot no longer saved')).toBeInTheDocument()
      expect(screen.getByText('Wrote the parser')).toBeInTheDocument()
    })

    it('say only which dates were searched when nothing was cited', async () => {
      await openAnswer([])
      expect(screen.getByText('searched 5 dec')).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /source/i })).not.toBeInTheDocument()
    })

    it('appear when a streamed answer ends', async () => {
      ;(api.chatStream as Mock).mockImplementation(async function* (_q: string, opts: { onEvidence: (e: unknown) => void }) {
        yield 'You coded [1].'
        opts.onEvidence({ sources: [activity], period })
      })
      renderApp()
      fireEvent.click(screen.getByRole('button', { name: /how focused was i today/i }))
      expect(await screen.findByRole('button', { name: /1 source · searched 5 dec/i })).toBeInTheDocument()
    })
  })

  describe('while answering', () => {
    afterEach(() => vi.restoreAllMocks())

    const period = { start: '2026-12-05T00:00:00', end: '2026-12-06T00:00:00', named: true }

    /** A stream driven from the test, one step at a time. */
    function steppedStream() {
      let step!: (next: string | null) => void
      let opts!: { onReading: (r: unknown) => void }
      ;(api.chatStream as Mock).mockImplementation(async function* (_q: string, o: typeof opts) {
        opts = o
        for (;;) {
          const next = await new Promise<string | null>(r => { step = r })
          if (next === null) return
          yield next
        }
      })
      return { write: (text: string | null) => act(async () => step(text)), reading: (r: unknown) => act(() => opts.onReading(r)) }
    }

    it.each<Skin>(['modern', 'minimal'])('says what it is reading until the first words in %s skin', async skin => {
      const stream = steppedStream()
      renderApp(skin)
      fireEvent.click(screen.getByRole('button', { name: /how focused was i today/i }))
      expect(screen.getByRole('status')).toHaveTextContent('Searching…')
      stream.reading({ entries: 24, notes: 0, period })
      expect(screen.getByRole('status')).toHaveTextContent('Reading 24 entries from 5 Dec…')

      await stream.write('Mostly focused.')
      expect(await screen.findByText('Mostly focused.')).toBeInTheDocument()
      expect(screen.queryByRole('status')).not.toBeInTheDocument()
      await stream.write(null)
    })

    it('follows the answer until you scroll up, and a new question jumps back there', async () => {
      let height = 1000
      vi.spyOn(Element.prototype, 'scrollHeight', 'get').mockImplementation(() => height)
      vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(400)
      const stream = steppedStream()
      const { container } = renderApp()
      const view = container.querySelector('.k-chat-scroll')!
      const scrollTo = (top: number) => { view.scrollTop = top; fireEvent.scroll(view) }

      fireEvent.click(screen.getByRole('button', { name: /how focused was i today/i }))
      height = 1200
      await stream.write('One')
      await screen.findByText('One')
      expect(view.scrollTop).toBe(1200)

      scrollTo(790) // 10px up from the bottom
      height = 1400
      await stream.write(' two')
      await screen.findByText('One two')
      expect(view.scrollTop).toBe(790)

      scrollTo(960) // back near the bottom
      height = 1600
      await stream.write(' three')
      await screen.findByText('One two three')
      expect(view.scrollTop).toBe(1600)

      height = 2600 // a panel opens: the text rewraps, and the browser keeps its place
      scrollTo(1700)
      await stream.write(' four')
      await screen.findByText('One two three four')
      expect(view.scrollTop).toBe(2600)

      scrollTo(0)
      await stream.write(null)
      fireEvent.click(await screen.findByRole('button', { name: 'regenerate' }))
      expect(view.scrollTop).toBe(2600)
      await stream.write(null)
    })

    it('typing does not parse earlier answers again', async () => {
      heldStream(['An answer.']).release()
      renderApp()
      fireEvent.click(screen.getByRole('button', { name: /how focused was i today/i }))
      await screen.findByRole('button', { name: 'regenerate' })
      ;(ReactMarkdown as unknown as Mock).mockClear()
      fireEvent.change(screen.getByPlaceholderText(/Ask your second brain/i), { target: { value: 'next' } })
      expect(screen.getByDisplayValue('next')).toBeInTheDocument()
      expect(ReactMarkdown).not.toHaveBeenCalled()
    })
  })

  describe('controls', () => {
    const box = () => screen.getByPlaceholderText(/Ask your second brain/i)

    /** A stream that yields `text`, then runs until it is aborted. */
    function endlessStream(text: string) {
      ;(api.chatStream as Mock).mockImplementation(async function* (_q: string, { signal }: { signal: AbortSignal }) {
        yield text
        await new Promise((_, reject) => signal.addEventListener('abort', () => reject(new DOMException('', 'AbortError'))))
      })
    }

    it('stop keeps the partial answer, and the next question can be typed meanwhile', async () => {
      endlessStream('Half an ans')
      renderApp()
      fireEvent.click(screen.getByRole('button', { name: /how focused was i today/i }))
      await screen.findByText('Half an ans')
      fireEvent.change(box(), { target: { value: 'next' } })
      fireEvent.keyDown(box(), { key: 'Enter' })
      expect(api.chatStream).toHaveBeenCalledTimes(1) // not while answering

      fireEvent.click(screen.getByRole('button', { name: 'stop' }))
      expect(await screen.findByRole('button', { name: 'send' })).toBeEnabled()
      expect(screen.getByText('Half an ans')).toBeInTheDocument()
      expect(box()).toHaveValue('next')
    })

    it('regenerate replaces the latest answer and leaves it out of the history', async () => {
      const answers = ['first', 'second', 'better']
      ;(api.chatStream as Mock).mockImplementation(async function* () { yield answers.shift() })
      renderApp()
      fireEvent.click(screen.getByRole('button', { name: /how focused was i today/i }))
      await screen.findByText('first')
      fireEvent.change(box(), { target: { value: 'and then?' } })
      fireEvent.keyDown(box(), { key: 'Enter' })
      await screen.findByText('second')

      expect(screen.getAllByRole('button', { name: 'regenerate' })).toHaveLength(1)
      fireEvent.click(screen.getByRole('button', { name: 'regenerate' }))
      await screen.findByText('better')
      expect(screen.queryByText('second')).not.toBeInTheDocument()
      expect(screen.getAllByText('and then?')).toHaveLength(1)
      const [question, opts] = (api.chatStream as Mock).mock.calls[2]
      expect(question).toBe('and then?')
      expect(opts.regenerate).toBe(true)
      expect(opts.history).toEqual([
        { role: 'user', content: 'how focused was i today?' }, { role: 'assistant', content: 'first' },
      ])
    })

    it('Enter sends, but not with Shift or while composing', async () => {
      heldStream(['ok']).release()
      renderApp()
      fireEvent.change(box(), { target: { value: 'hello' } })
      fireEvent.keyDown(box(), { key: 'Enter', shiftKey: true })
      fireEvent.keyDown(box(), { key: 'Enter', isComposing: true })
      expect(api.chatStream).not.toHaveBeenCalled()
      fireEvent.keyDown(box(), { key: 'Enter' })
      await screen.findByText('ok')
      expect(box()).toHaveValue('')
    })

    it('copies an answer without its source markers', async () => {
      const writeText = vi.fn().mockResolvedValue(undefined)
      Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
      ;(api.chatStream as Mock).mockImplementation(async function* (_q: string, opts: { onEvidence: (e: unknown) => void }) {
        yield 'You coded [1], see list[7].'
        opts.onEvidence({ sources: [{ kind: 'note', title: 'x', text: '', detail: '', start: null, end: null, capture_id: null }], period: null })
      })
      renderApp()
      fireEvent.click(screen.getByRole('button', { name: /how focused was i today/i }))
      fireEvent.click(await screen.findByRole('button', { name: 'copy' }))
      expect(await screen.findByRole('button', { name: 'copied' })).toBeInTheDocument()
      expect(writeText).toHaveBeenCalledWith('You coded, see list[7].')
    })

    it('deleting the open conversation starts a new one', async () => {
      ;(api.deleteChatConversation as Mock).mockResolvedValue({ ok: true })
      ;(api.getChatConversation as Mock).mockResolvedValue({
        ...SAVED,
        messages: [{ id: 1, role: 'user', content: 'q1', error: false, created_at: SAVED.created_at, sources: [], period: null }],
      })
      renderApp()
      fireEvent.click(screen.getByRole('button', { name: 'history' }))
      fireEvent.click(await screen.findByText(SAVED.title))
      await screen.findByText('q1')
      fireEvent.click(screen.getByRole('button', { name: /^delete “/ }))
      fireEvent.click(screen.getByRole('button', { name: 'delete' }))
      expect(await screen.findByText(/Ask anything about your past activity/i)).toBeInTheDocument()
    })
  })

  describe('rename', () => {
    async function startRenaming() {
      ;(api.renameChatConversation as Mock).mockResolvedValue({ ok: true })
      renderApp()
      fireEvent.click(screen.getByRole('button', { name: 'history' }))
      fireEvent.click(await screen.findByRole('button', { name: /^rename “/ }))
      return screen.getByRole('textbox', { name: 'conversation title' })
    }

    it('saves on Enter, once', async () => {
      const input = await startRenaming()
      expect(input).toHaveValue(SAVED.title)
      fireEvent.change(input, { target: { value: ' Release notes ' } })
      fireEvent.keyDown(input, { key: 'Enter' })
      fireEvent.blur(input)
      expect((api.renameChatConversation as Mock).mock.calls).toEqual([[SAVED.id, 'Release notes']])
    })

    it('keeps the old title on Escape, and when left blank', async () => {
      const input = await startRenaming()
      fireEvent.change(input, { target: { value: 'nope' } })
      fireEvent.keyDown(input, { key: 'Escape' })
      fireEvent.click(await screen.findByRole('button', { name: /^rename “/ }))
      const again = screen.getByRole('textbox', { name: 'conversation title' })
      fireEvent.change(again, { target: { value: '  ' } })
      fireEvent.blur(again)
      expect(api.renameChatConversation).not.toHaveBeenCalled()
      expect(screen.getByText(SAVED.title)).toBeInTheDocument()
    })
  })
})

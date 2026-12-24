import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { KitProvider } from '../../../ui-kit'
import type { Skin } from '../../../theme/ThemeContext'
import DebugPanel from '../DebugPanel'

const LINES = [
  { ts: '10:00:01', level: 'INFO', msg: 'capture saved' },
  { ts: '10:00:02', level: 'WARNING', msg: 'slow OCR' },
  { ts: '10:00:03', level: 'ERROR', msg: 'provider rejected' },
]
const NEXT = { ts: '10:00:04', level: 'INFO', msg: 'embedded' }
let lines = LINES

vi.mock('../../../hooks/useDebugData', () => ({
  useDebugLogs: () => ({ lines }),
  useDebugStatus: () => ({
    daemon: { status: 'capturing', capture_count_today: 42, last_captured_at: '2026-12-06T10:00:03', paused: false },
    gateway: { url: 'http://gw', reachable: true, model: 'm' },
    search_index: { activity_memories: 7, note_memories: 1 },
    last_error: null,
  }),
}))

function renderPanel(skin: Skin, onClose = () => {}) {
  const qc = new QueryClient()
  const panel = () => (
    <QueryClientProvider client={qc}>
      <KitProvider skin={skin}><DebugPanel onClose={onClose} /></KitProvider>
    </QueryClientProvider>
  )
  const { container, rerender } = render(panel())
  return {
    log: () => container.querySelector<HTMLElement>('.k-debug-body')!,
    /** The next poll of the daemon's log returns `next`. */
    poll: (next: typeof LINES) => { lines = next; rerender(panel()) },
  }
}

// One debug panel for both skins (#365): every behaviour is checked under each.
describe.each<Skin>(['modern', 'minimal'])('Debug panel (%s)', skin => {
  beforeEach(() => { vi.clearAllMocks(); lines = LINES })

  it('shows log lines and filters them by level', () => {
    renderPanel(skin)
    expect(screen.getByText('provider rejected')).toBeInTheDocument()
    const err = screen.getByRole('button', { name: 'err' })
    expect(err).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(err)
    expect(err).toHaveAttribute('aria-pressed', 'false')
    expect(screen.queryByText('provider rejected')).toBeNull()
    expect(screen.getByText('capture saved')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'inf' }))
    expect(screen.queryByText('capture saved')).toBeNull()
    fireEvent.click(err)
    expect(screen.getByText('provider rejected')).toBeInTheDocument()
  })

  it('switches to the status tab', () => {
    renderPanel(skin)
    fireEvent.click(screen.getByRole('tab', { name: 'status' }))
    expect(screen.getByRole('tab', { name: 'status' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText('captures today')).toBeInTheDocument()
    expect(screen.getByText('42')).toBeInTheDocument()
  })

  it('still shows the log after switching to status and back', () => {
    renderPanel(skin)
    fireEvent.click(screen.getByRole('tab', { name: 'status' }))
    fireEvent.click(screen.getByRole('tab', { name: 'logs' }))
    expect(screen.getByText('capture saved')).toBeInTheDocument()
  })

  it('keeps cleared lines hidden and shows only newer ones', () => {
    const { log, poll } = renderPanel(skin)
    fireEvent.click(screen.getByRole('button', { name: 'clear' }))
    expect(log()).toBeEmptyDOMElement()
    poll([...LINES, NEXT])
    expect(log()).toHaveTextContent(/^10:00:04INFembedded$/)
    fireEvent.click(screen.getByRole('tab', { name: 'status' }))
    fireEvent.click(screen.getByRole('tab', { name: 'logs' }))
    expect(log()).toHaveTextContent(/^10:00:04INFembedded$/)
  })

  it('keeps the rows it has when the log moves on, identical lines included', () => {
    lines = [LINES[0], LINES[1], LINES[1]]
    const { log, poll } = renderPanel(skin)
    const row = screen.getAllByText('slow OCR')[0]
    poll([LINES[1], LINES[1], NEXT])
    expect(log().children).toHaveLength(3)
    expect(screen.getAllByText('slow OCR')[0]).toBe(row)
  })

  it('stays at the newest line unless the user has scrolled up', () => {
    const { log, poll } = renderPanel(skin)
    // jsdom has no layout: 100px of the log's 500px show.
    Object.defineProperties(log(), { scrollHeight: { value: 500 }, clientHeight: { value: 100 } })
    poll([...LINES, NEXT])
    expect(log().scrollTop).toBe(500)
    log().scrollTop = 50
    fireEvent.scroll(log())
    poll([...LINES, NEXT, { ...NEXT, ts: '10:00:05' }])
    expect(log().scrollTop).toBe(50)
  })

  it('can be resized and closed', () => {
    const onClose = vi.fn()
    renderPanel(skin, onClose)
    const panel = screen.getByRole('complementary', { name: 'Debug' })
    expect(panel).toHaveStyle({ width: '320px' })
    fireEvent.mouseDown(screen.getByTitle('Drag to resize'), { clientX: 500 })
    fireEvent.mouseMove(document, { clientX: 400 })
    fireEvent.mouseUp(document)
    expect(panel).toHaveStyle({ width: '420px' })
    fireEvent.click(screen.getByRole('button', { name: 'close' }))
    expect(onClose).toHaveBeenCalledOnce()
  })
})

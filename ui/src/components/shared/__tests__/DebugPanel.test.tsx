import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { KitProvider } from '../../../ui-kit'
import type { Skin } from '../../../theme/ThemeContext'
import DebugPanel from '../DebugPanel'

vi.mock('../../../hooks/useDebugData', () => ({
  useDebugLogs: () => ({
    lines: [
      { ts: '10:00:01', level: 'INFO', msg: 'capture saved' },
      { ts: '10:00:02', level: 'WARNING', msg: 'slow OCR' },
      { ts: '10:00:03', level: 'ERROR', msg: 'provider rejected' },
    ],
  }),
  useDebugStatus: () => ({
    daemon: { status: 'capturing', capture_count_today: 42, last_captured_at: '2026-12-06T10:00:03', paused: false },
    gateway: { url: 'http://gw', reachable: true, model: 'm' },
    search_index: { activity_memories: 7, note_memories: 1 },
    last_error: null,
  }),
}))

function renderPanel(skin: Skin, onClose = () => {}) {
  const qc = new QueryClient()
  return render(
    <QueryClientProvider client={qc}>
      <KitProvider skin={skin}><DebugPanel onClose={onClose} /></KitProvider>
    </QueryClientProvider>,
  )
}

// One debug panel for both skins (#365): every behaviour is checked under each.
describe.each<Skin>(['modern', 'minimal'])('Debug panel (%s)', skin => {
  beforeEach(() => vi.clearAllMocks())

  it('shows log lines and filters them by level', async () => {
    renderPanel(skin)
    await screen.findByText('provider rejected')
    const err = screen.getByRole('button', { name: 'err' })
    expect(err).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(err)
    expect(err).toHaveAttribute('aria-pressed', 'false')
    await waitFor(() => expect(screen.queryByText('provider rejected')).toBeNull())
    expect(screen.getByText('capture saved')).toBeInTheDocument()
  })

  it('switches to the status tab', () => {
    renderPanel(skin)
    fireEvent.click(screen.getByRole('tab', { name: 'status' }))
    expect(screen.getByRole('tab', { name: 'status' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText('captures today')).toBeInTheDocument()
    expect(screen.getByText('42')).toBeInTheDocument()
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

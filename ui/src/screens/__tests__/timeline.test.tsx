import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { KitProvider } from '../../ui-kit'
import { DateProvider } from '../../context/DateContext'
import type { Skin } from '../../theme/ThemeContext'
import Timeline from '../Timeline'

vi.mock('../../api/client', () => ({
  api: {
    getActivities: vi.fn(),
    getCaptures: vi.fn(),
    getSessions: vi.fn(),
  },
}))

import { api } from '../../api/client'

function renderTimeline(skin: Skin) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <KitProvider skin={skin}>
        <DateProvider>
          <Timeline />
        </DateProvider>
      </KitProvider>
    </QueryClientProvider>,
  )
}

const emptySessions = { blocks: [], totals: { observed_seconds: 0, by_category: {} } }

describe('Timeline (unified screen)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    ;(api.getCaptures as Mock).mockResolvedValue([])
    ;(api.getSessions as Mock).mockResolvedValue(emptySessions)
  })

  it.each<Skin>(['modern', 'minimal'])('shows the no-activity empty state (%s)', async skin => {
    ;(api.getActivities as Mock).mockResolvedValue([])
    renderTimeline(skin)
    expect(await screen.findByText(/No activity recorded for/i)).toBeInTheDocument()
  })

  it.each<Skin>(['modern', 'minimal'])('renders an activity row + hour rail (%s)', async skin => {
    ;(api.getActivities as Mock).mockResolvedValue([
      { id: 1, started_at: '2026-06-14T09:30:00', summary: 'Wrote the report', task_category: 'work', productivity_state: 'focused' },
    ])
    renderTimeline(skin)
    expect(await screen.findByText('Wrote the report')).toBeInTheDocument()
    // Hour rail tick exposes the hour as its title (09:00 am).
    expect(screen.getAllByTitle(/09:00 am/i).length).toBeGreaterThanOrEqual(1)
  })

  it.each<Skin>(['modern', 'minimal'])('labels an empty-summary row with app and window (%s)', async skin => {
    ;(api.getActivities as Mock).mockResolvedValue([
      { id: 1, started_at: '2026-06-14T09:30:00', summary: '', app_name: 'VSCodium', window_title: 'main.py', task_category: 'other', productivity_state: 'idle' },
    ])
    renderTimeline(skin)
    expect(await screen.findByText('VSCodium · main.py')).toBeInTheDocument()
  })

  it.each<Skin>(['modern', 'minimal'])('keeps the Category and State chips on one scrollable line (%s)', async skin => {
    ;(api.getActivities as Mock).mockResolvedValue([
      { id: 1, started_at: '2026-06-14T09:30:00', summary: 'Wrote the report', task_category: 'work', productivity_state: 'focused' },
    ])
    renderTimeline(skin)
    await screen.findByText('Wrote the report')
    for (const name of ['Category filters', 'State filters']) {
      const row = screen.getByRole('group', { name })
      expect(row).toHaveStyle({ flexWrap: 'nowrap', overflowX: 'auto' })
      expect(row.querySelectorAll('button').length).toBeGreaterThan(0)
    }
  })

  it.each<Skin>(['modern', 'minimal'])('shows an arrow at each end of a chip row that has more chips (%s)', async skin => {
    ;(api.getActivities as Mock).mockResolvedValue([
      { id: 1, started_at: '2026-06-14T09:30:00', summary: 'Wrote the report', task_category: 'work', productivity_state: 'focused' },
    ])
    // jsdom has no layout: make every chip row 100px wide with 300px of chips.
    const widths = { clientWidth: 100, scrollWidth: 300 }
    // Shadow Element's getters on HTMLElement; deleting the shadows restores them.
    for (const [prop, value] of Object.entries(widths)) {
      Object.defineProperty(HTMLElement.prototype, prop, { configurable: true, get: () => value })
    }
    const scrollBy = vi.fn()
    Object.defineProperty(HTMLElement.prototype, 'scrollBy', { configurable: true, writable: true, value: scrollBy })
    const restore = ['clientWidth', 'scrollWidth', 'scrollBy'].map(prop => () => {
      delete (HTMLElement.prototype as unknown as Record<string, unknown>)[prop]
    })
    try {
      renderTimeline(skin)
      await screen.findByText('Wrote the report')
      const row = screen.getByRole('group', { name: 'Category filters' })
      // At the start: more to the right only.
      const right = await screen.findByRole('button', { name: 'Scroll category filters right' })
      expect(screen.queryByRole('button', { name: 'Scroll category filters left' })).toBeNull()
      fireEvent.click(right)
      expect(scrollBy).toHaveBeenCalledWith({ left: 70, behavior: 'smooth' })
      // Scrolled to the end: more to the left only.
      row.scrollLeft = 200
      fireEvent.scroll(row)
      await waitFor(() => expect(screen.getByRole('button', { name: 'Scroll category filters left' })).toBeInTheDocument())
      expect(screen.queryByRole('button', { name: 'Scroll category filters right' })).toBeNull()
    } finally {
      restore.forEach(r => r())
    }
  })

  it('shows no arrows when the chips fit', async () => {
    ;(api.getActivities as Mock).mockResolvedValue([
      { id: 1, started_at: '2026-06-14T09:30:00', summary: 'Wrote the report', task_category: 'work', productivity_state: 'focused' },
    ])
    renderTimeline('modern')
    await screen.findByText('Wrote the report')
    expect(screen.queryByRole('button', { name: /^Scroll .* filters (left|right)$/ })).toBeNull()
  })
})

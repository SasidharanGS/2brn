import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { KitProvider } from '../../ui-kit'
import { DateProvider } from '../../context/DateContext'
import type { Skin } from '../../theme/ThemeContext'
import Timeline from '../Timeline'

vi.mock('../../api/client', () => ({
  api: {
    getActivities: vi.fn(),
    getSessions: vi.fn(),
  },
}))

// Every row draws its title once per render, so this counts row renders.
vi.mock('../../utils/timeline', async importActual => {
  const actual = await importActual<typeof import('../../utils/timeline')>()
  return { ...actual, activityTitle: vi.fn(actual.activityTitle) }
})

import { api } from '../../api/client'
import { activityTitle } from '../../utils/timeline'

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

const emptySessions = { capture_count: 0, waiting_count: 0, blocks: [], totals: { observed_seconds: 0, by_category: {} } }

describe('Timeline (unified screen)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    ;(api.getSessions as Mock).mockResolvedValue(emptySessions)
  })

  it.each<Skin>(['modern', 'minimal'])('shows the no-activity empty state (%s)', async skin => {
    ;(api.getActivities as Mock).mockResolvedValue([])
    renderTimeline(skin)
    expect(await screen.findByText(/No activity recorded for/i)).toBeInTheDocument()
  })

  it.each<Skin>(['modern', 'minimal'])('says how many captures wait for the model (%s)', async skin => {
    ;(api.getActivities as Mock).mockResolvedValue([])
    let answer = (_: unknown) => {}
    ;(api.getSessions as Mock).mockReturnValue(new Promise(resolve => { answer = resolve }))
    renderTimeline(skin)
    await waitFor(() => expect(api.getSessions).toHaveBeenCalled())
    await new Promise(r => setTimeout(r, 50))
    expect(screen.queryByText(/No activity recorded/i)).not.toBeInTheDocument() // not known yet
    answer({ ...emptySessions, waiting_count: 2 })
    expect(await screen.findByText('2 captures from this day are waiting for your AI model')).toBeInTheDocument()
    expect(screen.queryByText(/No activity recorded/i)).not.toBeInTheDocument()
  })

  it('does not call a day empty when it could not be loaded', async () => {
    ;(api.getActivities as Mock).mockRejectedValue(new Error('refused'))
    renderTimeline('modern')
    await waitFor(() => expect(api.getActivities).toHaveBeenCalled())
    await new Promise(r => setTimeout(r, 50))
    expect(screen.getByText('Loading…')).toBeInTheDocument()
    expect(screen.queryByText(/No activity recorded|0 activities/)).not.toBeInTheDocument()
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

// Themes change only the look (#367): every behaviour below must hold, with the
// same assertions, under both skins.
describe('Timeline behaves the same in both themes', () => {
  const report = { id: 1, started_at: '2026-06-14T09:30:00', summary: 'Wrote the report', app_name: 'Pages', window_title: 'Q3.pages', task_category: 'work', productivity_state: 'focused' }
  const block = (monitor_index: number, start: string, end: string, app_name: string) => ({
    start, end, duration_seconds: (Date.parse(end) - Date.parse(start)) / 1000, monitor_index,
    app_name, task_category: 'work', productivity_state: 'focused', summary: null,
  })

  beforeEach(() => {
    vi.clearAllMocks()
    ;(api.getActivities as Mock).mockResolvedValue([report])
  })

  it.each<Skin>(['modern', 'minimal'])('draws one session lane per monitor, labelled (%s)', async skin => {
    ;(api.getSessions as Mock).mockResolvedValue({
      capture_count: 2,
      blocks: [
        block(1, '2026-06-14T09:00:00', '2026-06-14T09:30:00', 'Pages'),
        block(2, '2026-06-14T09:10:00', '2026-06-14T09:40:00', 'Safari'),
      ],
      totals: { observed_seconds: 3600, by_category: { work: 3600 } },
    })
    renderTimeline(skin)
    const lanes = await screen.findByRole('region', { name: 'Sessions' })
    expect(lanes).toHaveTextContent('1h on screen')
    for (const m of [1, 2]) {
      const lane = screen.getByRole('group', { name: `Monitor ${m}` })
      expect(lane).toHaveTextContent(`Monitor ${m}`)
      expect(lane.querySelectorAll('[title]').length).toBe(1)
    }
    expect(screen.getByTitle(/^Safari · work · 30m/)).toBeInTheDocument()
  })

  it.each<Skin>(['modern', 'minimal'])('labels lanes with the monitor name, else "Monitor N" (%s)', async skin => {
    ;(api.getSessions as Mock).mockResolvedValue({
      capture_count: 2,
      blocks: [
        { ...block(1, '2026-06-14T09:00:00', '2026-06-14T09:30:00', 'Pages'), monitor_name: 'Built-in Retina Display' },
        // An older capture on the same monitor has no name; the most common name wins.
        { ...block(1, '2026-06-14T09:30:00', '2026-06-14T09:40:00', 'Pages'), monitor_name: null },
        { ...block(2, '2026-06-14T09:10:00', '2026-06-14T09:40:00', 'Safari'), monitor_name: null },
      ],
      totals: { observed_seconds: 3600, by_category: { work: 3600 } },
    })
    renderTimeline(skin)
    expect(await screen.findByRole('group', { name: 'Built-in Retina Display' })).toHaveTextContent('Built-in Retina Display')
    expect(screen.getByRole('group', { name: 'Monitor 2' })).toHaveTextContent('Monitor 2')
  })

  it.each<Skin>(['modern', 'minimal'])('omits the lane label with a single monitor (%s)', async skin => {
    ;(api.getSessions as Mock).mockResolvedValue({
      capture_count: 2,
      blocks: [block(1, '2026-06-14T09:00:00', '2026-06-14T09:30:00', 'Pages')],
      totals: { observed_seconds: 1800, by_category: { work: 1800 } },
    })
    renderTimeline(skin)
    await screen.findByRole('group', { name: 'Monitor 1' })
    expect(screen.queryByText('Monitor 1')).toBeNull()
  })

  it.each<Skin>(['modern', 'minimal'])('expands a row to show the app and window (%s)', async skin => {
    ;(api.getSessions as Mock).mockResolvedValue(emptySessions)
    renderTimeline(skin)
    const row = await screen.findByRole('button', { name: /Wrote the report/ })
    expect(row).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('Pages · Q3.pages')).toBeNull()
    fireEvent.click(row)
    expect(row).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Pages · Q3.pages')).toBeInTheDocument()
    fireEvent.click(row)
    expect(screen.queryByText('Pages · Q3.pages')).toBeNull()
  })

  it.each<Skin>(['modern', 'minimal'])("shades an hour tick by that hour's most productive state (%s)", async skin => {
    ;(api.getSessions as Mock).mockResolvedValue(emptySessions)
    ;(api.getActivities as Mock).mockResolvedValue([
      report,
      // The active hour is accent-lit (first or last, depending on scroll), so
      // check a middle hour: 11:00 shows its own shade.
      { ...report, id: 2, started_at: '2026-06-14T11:15:00', summary: 'Scrolled', productivity_state: 'distracted' },
      { ...report, id: 3, started_at: '2026-06-14T11:45:00', summary: 'Fixed the bug', productivity_state: 'productive' },
      { ...report, id: 4, started_at: '2026-06-14T13:15:00', summary: 'Lunch', productivity_state: 'idle' },
    ])
    renderTimeline(skin)
    await screen.findByText('Scrolled')
    const tick = screen.getAllByTitle(/11:00 am/i).find(el => el.tagName === 'BUTTON')!
    expect(tick.querySelector('span')!.style.background).toBe('var(--k-state-productive)')
  })

  it.each<Skin>(['modern', 'minimal'])('takes the capture count from the sessions (%s)', async skin => {
    ;(api.getSessions as Mock).mockResolvedValue({ ...emptySessions, capture_count: 1234 })
    renderTimeline(skin)
    expect(await screen.findByText('1234 captures · 1 activities')).toBeInTheDocument()
    fireEvent.change(screen.getByRole('textbox', { name: 'Search activities' }), { target: { value: 'report' } })
    expect(screen.getByText('1 of 1 activities · 1234 captures')).toBeInTheDocument()
  })

  it.each<Skin>(['modern', 'minimal'])('lists the activities without a capture count when sessions fail (%s)', async skin => {
    ;(api.getSessions as Mock).mockRejectedValue(new Error('down'))
    renderTimeline(skin)
    expect(await screen.findByText('Wrote the report')).toBeInTheDocument()
    expect(screen.getByText('1 activities')).toBeInTheDocument()
  })

  it.each<Skin>(['modern', 'minimal'])('redraws no row on a rail hover and one row on expand (%s)', async skin => {
    ;(api.getSessions as Mock).mockResolvedValue(emptySessions)
    ;(api.getActivities as Mock).mockResolvedValue([report, { ...report, id: 2, summary: 'Watched a video' }])
    renderTimeline(skin)
    const row = await screen.findByRole('button', { name: /Wrote the report/ })
    await screen.findByText('0 captures · 2 activities')
    const tick = screen.getAllByTitle(/09:00 am/i).find(el => el.tagName === 'BUTTON')!
    ;(activityTitle as Mock).mockClear()
    fireEvent.mouseEnter(tick)
    expect(tick.querySelector('span')).toHaveStyle({ width: '44px' })
    fireEvent.mouseLeave(tick)
    expect(tick.querySelector('span')).toHaveStyle({ width: '28px' })
    expect(activityTitle).not.toHaveBeenCalled()
    fireEvent.click(row)
    expect(row).toHaveAttribute('aria-expanded', 'true')
    expect((activityTitle as Mock).mock.calls.map(([a]) => a.id)).toEqual([1])
  })

  it.each<Skin>(['modern', 'minimal'])('toggles a filter chip and filters the list (%s)', async skin => {
    ;(api.getSessions as Mock).mockResolvedValue(emptySessions)
    ;(api.getActivities as Mock).mockResolvedValue([
      report,
      { ...report, id: 2, summary: 'Watched a video', task_category: 'play', productivity_state: 'chilling' },
    ])
    renderTimeline(skin)
    await screen.findByText('Watched a video')
    const play = within(screen.getByRole('group', { name: 'Category filters' })).getByRole('button', { name: 'play' })
    expect(play).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(play)
    expect(play).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByText('Wrote the report')).toBeNull()
    expect(screen.getByText('Watched a video')).toBeInTheDocument()
    // Categories with no activity today can't be picked.
    expect(within(screen.getByRole('group', { name: 'Category filters' })).getByRole('button', { name: 'admin' })).toBeDisabled()
  })
})

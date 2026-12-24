import { describe, it, expect, beforeEach, afterEach, vi, type Mock } from 'vitest'
import { act, render, screen, fireEvent, within } from '@testing-library/react'
import { Link, MemoryRouter, Routes, Route, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { DateProvider, useAppDate } from '../../context/DateContext'
import { queryKeys } from '../../api/queryKeys'
import Home from '../Home'

vi.mock('../../api/client', () => ({
  api: {
    getStatus: vi.fn(), getInsightsSummary: vi.fn(), getSessions: vi.fn(), getSettings: vi.fn(),
    getJournal: vi.fn(), getActivityDates: vi.fn(), setPaused: vi.fn(),
  },
}))

import { api } from '../../api/client'

const TODAY = '2026-12-24'
const NOW = new Date(`${TODAY}T14:30:00`)
const mock = (fn: unknown) => fn as Mock

/** Where a link or the ask box led: the screen, its day, and the question. */
function Elsewhere() {
  const { pathname, state } = useLocation()
  const { selectedDate } = useAppDate()
  const question = (state as { initialQuestion?: string } | null)?.initialQuestion
  return <><p>{[pathname, selectedDate, question].filter(Boolean).join(' ')}</p><Link to="/">home</Link></>
}

let qc: QueryClient
async function renderHome() {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <DateProvider>
        <MemoryRouter>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="*" element={<Elsewhere />} />
          </Routes>
        </MemoryRouter>
      </DateProvider>
    </QueryClientProvider>,
  )
  for (let i = 0; i < 5; i++) await act(() => vi.advanceTimersByTimeAsync(1))
}

/** The daemon has news: every query, or one, asks again. */
const refetch = (queryKey: readonly string[] = []) => act(async () => {
  void qc.refetchQueries({ queryKey })
  await vi.advanceTimersByTimeAsync(10)
})

const block = (start: string, end: string, more = {}) => ({
  start: new Date(`${TODAY}T${start}:00`).toISOString(), end: new Date(`${TODAY}T${end}:00`).toISOString(),
  duration_seconds: (Date.parse(`${TODAY}T${end}:00`) - Date.parse(`${TODAY}T${start}:00`)) / 1000,
  monitor_index: 1, monitor_name: null, app_name: 'Editor', task_category: 'work', dominant_state: 'focused',
  sample_count: 3, summary: 'Writing the report', ...more,
})

interface Day { observed?: number; described?: number; focused?: number; usual?: number; usualDescribed?: number; waiting?: number; blocks?: ReturnType<typeof block>[] }

function theDay({ observed = 18000, described = 90, focused = 56.2, usual = 48.4, usualDescribed = 90, waiting = 0, blocks = [block('09:30', '14:30')] }: Day = {}) {
  const categories = described > 0
    ? [{ task_category: 'work', seconds: 10800, pct: 60 }, { task_category: 'research', seconds: 3600, pct: 20 }]
    : [{ task_category: 'unclassified', seconds: observed, pct: 100 }]
  mock(api.getInsightsSummary).mockResolvedValue({
    observed_seconds: blocks.length ? observed : 0, categories: blocks.length ? categories : [],
    top_apps: [{ app_name: 'Editor', seconds: 9000, pct: 50 }, { app_name: 'Browser', seconds: 4500, pct: 25 }],
    comparison: {
      baseline_label: '7-day average', active: { current_pct: described, baseline_pct: usualDescribed },
      productive: { current_pct: focused, baseline_pct: usual }, distracted: { current_pct: 0, baseline_pct: 0 },
    },
  })
  mock(api.getSessions).mockResolvedValue({
    date: TODAY, capture_count: 300, waiting_count: waiting, gap_split_seconds: 180, blocks, totals: { observed_seconds: observed, by_category: {}, by_app: {} },
  })
}

const status = (more = {}) => mock(api.getStatus).mockResolvedValue({ status: 'capturing', unavailable_reason: null, capture_count_today: 300, unclassified_count: 0, last_captured_at: null, daemon_version: '0', ...more })
const model = (name: string) => mock(api.getSettings).mockResolvedValue({ chat_provider: { model: name } })
const journals = (byDate: Record<string, string>) => mock(api.getJournal).mockImplementation(async (date: string) =>
  (byDate[date] ? { date, content: byDate[date], generated_at: null, edited_by_user: false } : null))
const tile = (name: string) => screen.getByRole('region', { name })

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(NOW)
  vi.clearAllMocks()
  status(); model('example'); theDay(); journals({})
  mock(api.getActivityDates).mockResolvedValue([])
  mock(api.setPaused).mockResolvedValue({ ok: true })
})
afterEach(() => vi.useRealTimers())

describe('a day with data', () => {
  it('shows the focused share beside the usual one, the screen time and the top category', async () => {
    await renderHome()
    const focus = within(tile('Focus today'))
    expect(focus.getByText('56%')).toBeInTheDocument()
    expect(focus.getByText("of screen time focused or productive")).toBeInTheDocument()
    expect(focus.getByText('Higher than your 7-day average of 48%.')).toBeInTheDocument()
    expect(focus.getByText('5h')).toBeInTheDocument()
    expect(focus.getByText('work')).toBeInTheDocument()
  })

  it('says when the share is lower or the same', async () => {
    theDay({ focused: 30 })
    await renderHome()
    expect(screen.getByText('Lower than your 7-day average of 48%.')).toBeInTheDocument()
    theDay({ focused: 48 })
    await refetch()
    expect(screen.getByText('The same as your 7-day average of 48%.')).toBeInTheDocument()
  })

  it('does not compare with days the model has hardly described', async () => {
    theDay({ usualDescribed: 12, usual: 5 })
    await renderHome()
    expect(screen.getByText('56%')).toBeInTheDocument()
    expect(screen.queryByText(/average/)).not.toBeInTheDocument()
  })

  it('says what is on screen now, or what was last', async () => {
    await renderHome()
    expect(tile('Your day')).toHaveTextContent('NowEditor5hWriting the report')
    theDay({ blocks: [block('09:30', '12:00')] })
    await refetch()
    expect(tile('Your day')).toHaveTextContent(/Last at 12:00.*Editor/)
    expect(tile('Your day')).not.toHaveTextContent('Now')
  })

  it('lists the top apps and names the colours of the strip', async () => {
    await renderHome()
    expect(within(tile('Top apps')).getAllByRole('listitem').map(li => li.textContent)).toEqual(['Editor2h 30m', 'Browser1h 15m'])
    expect(within(tile('Your day')).getAllByRole('listitem').map(li => li.textContent)).toEqual(['work 3h', 'research 1h'])
  })

  it('opens each screen on the day it shows', async () => {
    journals({ '2026-12-23': '# Wednesday\n\nA calm day.' })
    mock(api.getActivityDates).mockResolvedValue(['2026-12-23', TODAY])
    await renderHome()
    expect(screen.getAllByRole('link').map(a => a.getAttribute('href'))).toEqual(['/insights', '/timeline', '/insights', '/journal'])
    fireEvent.click(within(tile("Yesterday's journal")).getByRole('link'))
    expect(screen.getByText('/journal 2026-12-23')).toBeInTheDocument()
  })

  it('reads the sessions again when the top bar refreshed the insights', async () => {
    await renderHome()
    expect(api.getSessions).toHaveBeenCalledTimes(1)
    await act(() => vi.advanceTimersByTimeAsync(30_000))
    expect(api.getSessions).toHaveBeenCalledTimes(1) // no timer of its own
    await refetch(queryKeys.insightsSummary(TODAY, 'day'))
    expect(api.getSessions).toHaveBeenCalledTimes(2)
  })
})

describe('a day that is not known yet', () => {
  const noShare = () => expect(document.body).not.toHaveTextContent(/%/)

  it('counts the captures that wait for the model instead of showing 0%', async () => {
    theDay({ described: 0, focused: 0, waiting: 1772 })
    await renderHome()
    noShare()
    expect(tile('Focus today')).toHaveTextContent('Not known yet1,772 captures from today are waiting for your AI model.')
    expect(tile('Focus today')).toHaveTextContent('5hon screen') // screen time needs no model
    expect(tile('Focus today')).not.toHaveTextContent('top category')
  })

  it('shows no share while less than half of the time is described', async () => {
    theDay({ described: 30, focused: 12, waiting: 400 })
    await renderHome()
    noShare()
    expect(tile('Focus today')).not.toHaveTextContent('top category') // of a part of the day only
  })

  it('says the share may still rise while some captures wait, and compares nothing', async () => {
    theDay({ described: 80, focused: 40, waiting: 214 })
    await renderHome()
    expect(screen.getByText('40%')).toBeInTheDocument()
    expect(screen.getByText('It may still rise: 214 captures from today are waiting for your AI model.')).toBeInTheDocument()
    expect(screen.queryByText(/average/)).not.toBeInTheDocument()
  })

  it('takes a few waiting captures as normal', async () => {
    theDay({ waiting: 3 })
    await renderHome()
    expect(screen.getByText(/Higher than/)).toBeInTheDocument()
  })

  it('says it is too early in the first half hour', async () => {
    theDay({ observed: 720, focused: 100 })
    await renderHome()
    noShare()
    expect(screen.getByText('Too early to tell')).toBeInTheDocument()
    expect(screen.getByText('12m')).toBeInTheDocument()
  })

  it('says when there was nothing to read', async () => {
    theDay({ described: 0, focused: 0 })
    await renderHome()
    noShare()
    expect(screen.getByText('Nothing on screen so far could be described.')).toBeInTheDocument()
  })
})

describe('when something is wrong', () => {
  it('offers to resume when paused', async () => {
    status({ status: 'paused' })
    await renderHome()
    expect(screen.getByRole('status')).toHaveTextContent('Recording is paused.')
    expect(tile('Your day')).toHaveTextContent('Last at')
    status()
    fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
    await act(() => vi.advanceTimersByTimeAsync(10))
    expect(api.setPaused).toHaveBeenCalledWith(false)
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it.each([
    [{ status: 'locked' }, 'Recording has stopped: 2brn needs your screenshot password.', '/settings'],
    [{ status: 'unavailable', unavailable_reason: 'no_window_list' }, "Recording has stopped: can't see open windows to skip excluded apps.", '/setup'],
  ])('says why recording stopped: %o', async (more, text, to) => {
    status(more)
    await renderHome()
    expect(screen.getByRole('status')).toHaveTextContent(text)
    expect(within(screen.getByRole('status')).getByRole('link')).toHaveAttribute('href', to)
  })

  it('offers to resume when screen sharing ended, which asks to share again', async () => {
    status({ status: 'unavailable', unavailable_reason: 'screencast_stopped' })
    await renderHome()
    expect(screen.getByRole('status')).toHaveTextContent('Recording has stopped: screen sharing ended.')
    fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
    await act(() => vi.advanceTimersByTimeAsync(10))
    expect(api.setPaused).toHaveBeenCalledWith(false)
  })

  it('says when no AI model is set up', async () => {
    model('')
    theDay({ described: 0, focused: 0, waiting: 300 })
    await renderHome()
    expect(screen.getByRole('status')).toHaveTextContent('No AI model is set up')
    expect(screen.getByRole('link', { name: 'Set one up' })).toHaveAttribute('href', '/setup')
    expect(screen.getByText(/300 captures from today are waiting/)).toBeInTheDocument()
  })

  it('leaves a stopped daemon to the banner above, and says nothing is live', async () => {
    await renderHome()
    mock(api.getStatus).mockRejectedValue(new Error('refused'))
    await refetch(queryKeys.status())
    expect(screen.getByText('56%')).toBeInTheDocument()
    expect(tile('Your day')).toHaveTextContent('Last at')
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it('shows only the ask box when the daemon never answered', async () => {
    for (const fn of [api.getStatus, api.getInsightsSummary, api.getSessions, api.getSettings, api.getJournal]) mock(fn).mockRejectedValue(new Error('refused'))
    await renderHome()
    expect(screen.getByRole('textbox')).toBeInTheDocument()
    expect(screen.queryByText(/Loading|Couldn't|Nothing/)).not.toBeInTheDocument()
  })

  it('says when the day could not be loaded', async () => {
    mock(api.getInsightsSummary).mockRejectedValue(new Error('500'))
    await renderHome()
    expect(screen.getByText("Couldn't load today")).toBeInTheDocument()
  })

  it('loads the sessions with the next insights when they failed at first', async () => {
    mock(api.getSessions).mockRejectedValue(new Error('500'))
    await renderHome()
    expect(screen.getByText("Couldn't load today")).toBeInTheDocument()
    theDay()
    await refetch(queryKeys.insightsSummary(TODAY, 'day'))
    expect(screen.getByText('56%')).toBeInTheDocument()
  })
})

describe('before anything is recorded', () => {
  it('says the page fills in, but not while paused', async () => {
    theDay({ blocks: [] })
    await renderHome()
    expect(screen.getByText('Nothing recorded yet today')).toBeInTheDocument()
    expect(screen.getByText('This page fills in as you work.')).toBeInTheDocument()
    expect(screen.queryByRole('region')).not.toBeInTheDocument()
    status({ status: 'paused' })
    await refetch(queryKeys.status())
    expect(screen.queryByText('This page fills in as you work.')).not.toBeInTheDocument()
  })
})

describe('the latest journal', () => {
  it("is today's once it is written", async () => {
    journals({ [TODAY]: 'Written early.', '2026-12-23': 'A calm day.' })
    await renderHome()
    expect(tile("Today's journal")).toHaveTextContent('Written early.')
    expect(api.getActivityDates).not.toHaveBeenCalled()
  })

  it('is otherwise that of the last day with captures', async () => {
    journals({ '2026-12-18': '# Friday\n\nShipped **it**.' })
    mock(api.getActivityDates).mockResolvedValue(['2026-12-17', '2026-12-18', TODAY])
    await renderHome()
    expect(tile('Journal of Friday 18 Dec')).toHaveTextContent('Shipped it.')
  })
})

it('finds the latest journal in the month before on the 1st', async () => {
  vi.setSystemTime(new Date('2027-01-01T09:00:00'))
  journals({ '2026-12-31': 'The last day.' })
  mock(api.getActivityDates).mockImplementation(async (month: string) => (month === '2026-12' ? ['2026-12-31'] : ['2027-01-01']))
  await renderHome()
  expect(tile("Yesterday's journal")).toHaveTextContent('The last day.')
})

describe('the ask box', () => {
  it('takes the question to Chat', async () => {
    await renderHome()
    const box = screen.getByRole('textbox', { name: /ask anything/i })
    expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
    fireEvent.change(box, { target: { value: 'what did I do?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
    expect(screen.getByText(`/chat ${TODAY} what did I do?`)).toBeInTheDocument()
  })

  it('asks about today, even after opening an older journal', async () => {
    journals({ '2026-12-23': 'A calm day.' })
    mock(api.getActivityDates).mockResolvedValue(['2026-12-23'])
    await renderHome()
    fireEvent.click(within(tile("Yesterday's journal")).getByRole('link'))
    fireEvent.click(screen.getByRole('link', { name: 'home' }))
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'hours?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
    expect(screen.getByText(`/chat ${TODAY} hours?`)).toBeInTheDocument()
  })
})

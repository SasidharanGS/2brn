import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { KitProvider } from '../../ui-kit'
import { DateProvider } from '../../context/DateContext'
import type { Skin } from '../../theme/ThemeContext'
import Insights from '../Insights'

vi.mock('../../api/client', () => ({ api: { getInsightsSummary: vi.fn() } }))

import { api } from '../../api/client'

function renderInsights(skin: Skin) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <KitProvider skin={skin}>
        <DateProvider>
          <Insights />
        </DateProvider>
      </KitProvider>
    </QueryClientProvider>,
  )
}

const metric = { current_pct: 50, baseline_pct: 40 }
const fullSummary = {
  observed_seconds: 3600,
  range: { span_days: 1 },
  categories: [{ task_category: 'work', pct: 50 }],
  productivity_states: [{ productivity_state: 'focused', pct: 60 }],
  top_apps: [{ app_name: 'Code', seconds: 1800, pct: 50 }],
  hourly_heatmap: Array.from({ length: 24 }, (_, h) => ({ hour: h, pct: h === 9 ? 50 : 0, dominant_state: h === 9 ? 'focused' : null })),
  comparison: { baseline_label: 'last week', active: metric, productive: metric, distracted: metric },
  recurring_activities: [],
}

describe('Insights (unified screen)', () => {
  beforeEach(() => vi.clearAllMocks())

  it.each<Skin>(['modern', 'minimal'])('shows the empty state when no data (%s)', async skin => {
    ;(api.getInsightsSummary as Mock).mockResolvedValue({ categories: [], range: { span_days: 1 }, observed_seconds: 0 })
    renderInsights(skin)
    expect(await screen.findByText(/No data for/i)).toBeInTheDocument()
    // The period toggle is shared chrome, present regardless of data.
    expect(screen.getByRole('button', { name: /^week$/i })).toBeInTheDocument()
  })

  // Themes change only the look (#367): the same charts and interactions in both.
  it.each<Skin>(['modern', 'minimal'])('renders every chart section (%s)', async skin => {
    ;(api.getInsightsSummary as Mock).mockResolvedValue(fullSummary)
    renderInsights(skin)
    for (const name of ['Time by category', 'Productivity split', 'Top apps', 'Hour-of-day activity', 'vs last week', 'Recurring activities']) {
      expect(await screen.findByRole('region', { name })).toBeInTheDocument()
    }
    expect(screen.getByText('No recurring patterns detected.')).toBeInTheDocument()
  })

  it.each<Skin>(['modern', 'minimal'])('labels every chart mark for hover, focus and screen readers (%s)', async skin => {
    ;(api.getInsightsSummary as Mock).mockResolvedValue(fullSummary)
    renderInsights(skin)
    const bar = await screen.findByRole('img', { name: 'work: 50.0% of captures' })
    expect(bar).toHaveAttribute('data-tip', 'work · 50.0%')
    expect(bar).toHaveAttribute('tabindex', '0')
    expect(screen.getByRole('img', { name: '09:00 · 50.0% · focused' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: '10:00 · no activity' })).toBeInTheDocument()
  })

  it.each<Skin>(['modern', 'minimal'])('names the hovered or focused donut segment in its centre (%s)', async skin => {
    ;(api.getInsightsSummary as Mock).mockResolvedValue({
      ...fullSummary,
      productivity_states: [{ productivity_state: 'focused', pct: 60 }, { productivity_state: 'chilling', pct: 40 }],
    })
    renderInsights(skin)
    const donut = await screen.findByRole('region', { name: 'Productivity split' })
    const centre = () => donut.querySelector('.k-ins-donut-center')!
    // The biggest state shows by default.
    expect(centre()).toHaveTextContent('60.0%focused')
    fireEvent.mouseEnter(within(donut).getByRole('img', { name: 'chilling: 40.0%' }))
    expect(centre()).toHaveTextContent('40.0%chilling')
    fireEvent.mouseLeave(donut.querySelector('svg')!)
    expect(centre()).toHaveTextContent('60.0%focused')
    fireEvent.focus(within(donut).getByRole('img', { name: 'chilling: 40.0%' }))
    expect(centre()).toHaveTextContent('40.0%chilling')
  })

  it.each<Skin>(['modern', 'minimal'])('marks a better and a worse change against the baseline (%s)', async skin => {
    ;(api.getInsightsSummary as Mock).mockResolvedValue(fullSummary)
    renderInsights(skin)
    const cmp = await screen.findByRole('region', { name: 'vs last week' })
    // 50% vs 40%: up 25%. Good for Active, bad for Distracted.
    const deltas = cmp.querySelectorAll('.k-ins-delta')
    expect(deltas[0]).toHaveTextContent('▲ 25%')
    expect(deltas[0]).toHaveAttribute('data-tone', 'good')
    expect(deltas[2]).toHaveAttribute('data-tone', 'bad')
  })
})

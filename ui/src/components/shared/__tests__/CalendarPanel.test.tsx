import type { ReactElement } from 'react'
import { describe, it, expect, beforeEach, afterEach, vi, type Mock } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { DateProvider } from '../../../context/DateContext'
import ModernCalendar from '../CalendarPanel'
import MinimalCalendar from '../../../screens/minimal/chrome/CalendarPanel'

vi.mock('../../../api/client', () => ({ api: { getActivityDates: vi.fn() } }))

import { api } from '../../../api/client'

const panels = [
  ['modern', () => <ModernCalendar />, 'No recordings'],
  ['minimal', () => <MinimalCalendar onClose={() => {}} />, 'no recordings'],
] as const

function renderPanel(panel: () => ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/timeline']}>
        <DateProvider>{panel()}</DateProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const day = (d: number) => screen.getByRole('button', { name: String(d) })

describe('Calendar days without recordings', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2026, 11, 6, 12, 0))
    vi.clearAllMocks()
  })
  afterEach(() => vi.useRealTimers())

  it.each(panels)('greys out past days without recordings (%s)', async (_, panel, title) => {
    ;(api.getActivityDates as Mock).mockResolvedValue(['2026-12-01', '2026-12-03'])
    renderPanel(panel)
    await waitFor(() => expect(day(2)).toHaveAttribute('title', title))
    expect(day(4)).toHaveAttribute('title', title)
    expect(day(1)).not.toHaveAttribute('title')
    expect(day(3)).not.toHaveAttribute('title')
    expect(day(6)).not.toHaveAttribute('title') // today
    expect(day(7)).not.toHaveAttribute('title') // future: disabled instead
    expect(day(7)).toBeDisabled()
    expect(day(2)).toBeEnabled()
  })

  it.each(panels)('greys out nothing until the dates arrive (%s)', (_, panel) => {
    ;(api.getActivityDates as Mock).mockReturnValue(new Promise(() => {}))
    renderPanel(panel)
    for (const d of [1, 2, 3, 4, 5]) expect(day(d)).not.toHaveAttribute('title')
  })
})

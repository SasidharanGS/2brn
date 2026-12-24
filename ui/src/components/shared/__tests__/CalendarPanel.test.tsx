import { describe, it, expect, beforeEach, afterEach, vi, type Mock } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { DateProvider } from '../../../context/DateContext'
import CalendarPanel from '../CalendarPanel'

vi.mock('../../../api/client', () => ({ api: { getActivityDates: vi.fn() } }))

import { api } from '../../../api/client'

function renderPanel(route = '/timeline', onClose = () => {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>
        <DateProvider><CalendarPanel onClose={onClose} /></DateProvider>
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

  it('greys out past days without recordings', async () => {
    const title = 'No recordings'
    ;(api.getActivityDates as Mock).mockResolvedValue(['2026-12-01', '2026-12-03'])
    renderPanel()
    await waitFor(() => expect(day(2)).toHaveAttribute('title', title))
    expect(day(4)).toHaveAttribute('title', title)
    expect(day(1)).not.toHaveAttribute('title')
    expect(day(3)).not.toHaveAttribute('title')
    expect(day(6)).not.toHaveAttribute('title') // today
    expect(day(7)).not.toHaveAttribute('title') // future: disabled instead
    expect(day(7)).toBeDisabled()
    expect(day(2)).toBeEnabled()
  })

  it('greys out nothing until the dates arrive', () => {
    ;(api.getActivityDates as Mock).mockReturnValue(new Promise(() => {}))
    renderPanel()
    for (const d of [1, 2, 3, 4, 5]) expect(day(d)).not.toHaveAttribute('title')
  })

  it('closes from its own button', async () => {
    ;(api.getActivityDates as Mock).mockResolvedValue([])
    const onClose = vi.fn()
    renderPanel('/timeline', onClose)
    fireEvent.click(screen.getByRole('button', { name: 'Close calendar' }))
    expect(onClose).toHaveBeenCalledOnce()
  })

  it('marks the selected day and today', async () => {
    ;(api.getActivityDates as Mock).mockResolvedValue([])
    renderPanel()
    expect(day(6)).toHaveAttribute('aria-pressed', 'true')
    expect(day(6)).toHaveAttribute('data-today', 'true')
    expect(day(5)).toHaveAttribute('aria-pressed', 'false')
  })

  it('explains itself outside a dated section', async () => {
    ;(api.getActivityDates as Mock).mockResolvedValue([])
    renderPanel('/plugins')
    expect(screen.getByText('Navigate to a section to use the calendar')).toBeInTheDocument()
    expect(day(5)).toBeDisabled()
  })
})

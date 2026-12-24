import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { KitProvider } from '../../ui-kit'
import { DateProvider, useAppDate } from '../../context/DateContext'
import type { Skin } from '../../theme/ThemeContext'
import Journal from '../Journal'

// Minimal api stub — the prose screens read these through useJournalEntry.
vi.mock('../../api/client', () => ({
  api: {
    getSettings: vi.fn().mockResolvedValue({}),
    getJournal: vi.fn(),
    generateJournal: vi.fn(),
    updateJournal: vi.fn(),
  },
}))

import { api } from '../../api/client'

function DayButtons() {
  const { setSelectedDate, clearDate } = useAppDate()
  return <>
    <button onClick={() => setSelectedDate('2026-01-02')}>another day</button>
    <button onClick={clearDate}>today</button>
  </>
}

function renderJournal(skin: Skin) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <KitProvider skin={skin}>
        <DateProvider>
          <MemoryRouter>
            <Journal />
            <DayButtons />
          </MemoryRouter>
        </DateProvider>
      </KitProvider>
    </QueryClientProvider>,
  )
}

describe('Journal (unified screen)', () => {
  beforeEach(() => vi.clearAllMocks())

  it.each<Skin>(['modern', 'minimal'])('shows the empty state + generate action when no entry exists (%s)', async skin => {
    ;(api.getJournal as Mock).mockResolvedValue(null)
    renderJournal(skin)
    expect(await screen.findByText(/No journal entry for/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /generate entry/i })).toBeInTheDocument()
  })

  it('says so when there is nothing to write about', async () => {
    ;(api.getJournal as Mock).mockResolvedValue(null)
    ;(api.generateJournal as Mock).mockResolvedValue({ ok: true, generated: false })
    renderJournal('modern')
    fireEvent.click(await screen.findByRole('button', { name: /generate entry/i }))
    expect(await screen.findByText(/no activities for this day yet/i)).toBeInTheDocument()
    fireEvent.click(screen.getByText('another day'))
    expect(screen.queryByText(/no activities for this day yet/i)).not.toBeInTheDocument()
  })

  it('shows the new entry after a look at another day while it was being written', async () => {
    let finish = (_: unknown) => {}
    ;(api.getJournal as Mock).mockResolvedValue(null)
    ;(api.generateJournal as Mock).mockReturnValue(new Promise(resolve => { finish = resolve }))
    renderJournal('modern')
    fireEvent.click(await screen.findByRole('button', { name: /generate entry/i }))
    await screen.findByText(/generating/i)
    fireEvent.click(screen.getByText('another day'))
    expect(await screen.findByRole('button', { name: /generate entry/i })).toBeEnabled()
    fireEvent.click(screen.getByText('today'))
    expect(await screen.findByText(/generating/i)).toBeInTheDocument()

    ;(api.getJournal as Mock).mockResolvedValue({ content: 'the new entry', edited_by_user: false })
    finish({ ok: true, generated: true })
    expect(await screen.findByText('the new entry')).toBeInTheDocument()
  })

  it('renders the entry markdown + edited badge, and hides Regenerate when user-edited', async () => {
    ;(api.getJournal as Mock).mockResolvedValue({ content: '# Hello world', edited_by_user: true })
    renderJournal('modern')
    expect(await screen.findByText('Hello world')).toBeInTheDocument()
    expect(screen.getByText('edited')).toBeInTheDocument()
    // Two "Edit" actions are expected: the schedule editor and the doc footer.
    expect(screen.getAllByRole('button', { name: /^edit$/i }).length).toBeGreaterThanOrEqual(1)
    expect(screen.queryByRole('button', { name: /regenerate/i })).not.toBeInTheDocument()
  })

  it('shows Regenerate when the entry is not user-edited', async () => {
    ;(api.getJournal as Mock).mockResolvedValue({ content: 'auto entry', edited_by_user: false })
    renderJournal('minimal')
    expect(await screen.findByText('auto entry')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /regenerate/i })).toBeInTheDocument()
  })
})

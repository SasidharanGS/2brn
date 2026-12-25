import { beforeEach, expect, it, vi, type Mock } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ThemeProvider } from '../../theme/ThemeContext'
import Shell from '../Shell'

vi.mock('../../api/client', () => ({ api: { getStatus: vi.fn(), getInsightsSummary: vi.fn(), getSettings: vi.fn() } }))

import { api } from '../../api/client'

const renderShell = (path: string) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter initialEntries={[path]}><ThemeProvider><Shell calendarApplies={false}>content</Shell></ThemeProvider></MemoryRouter>
  </QueryClientProvider>,
)

const summary = (described: number, focused: number) => (api.getInsightsSummary as Mock).mockResolvedValue({
  observed_seconds: 3600, categories: [{ task_category: 'work' }], productivity_states: [],
  comparison: { active: { current_pct: described }, productive: { current_pct: focused } },
})

beforeEach(() => {
  ;(api.getStatus as Mock).mockResolvedValue({ status: 'capturing', capture_count_today: 1 })
  ;(api.getSettings as Mock).mockResolvedValue({ chat_provider: { model: 'm' } })
  window.electronAPI = { onThemeChanged: () => () => {}, getTheme: async () => 'light', setWindowColor: () => {} } as unknown as Window['electronAPI']
})

it('shows no focused share in the top bar before the model has described anything', async () => {
  summary(0, 0)
  renderShell('/settings')
  await screen.findByText('1h')
  expect(screen.getByText('focused')).toHaveTextContent('focused —')
})

it('leaves the figures to Home, which shows them larger', async () => {
  summary(90, 56)
  const { unmount } = renderShell('/settings')
  expect(await screen.findByText('56%')).toBeInTheDocument()
  unmount()
  renderShell('/')
  await screen.findByText(/capturing/)
  expect(screen.queryByText('56%')).not.toBeInTheDocument()
})

it('keeps plugins, devices and settings in a group that starts closed', () => {
  summary(0, 0)
  const { unmount } = renderShell('/')
  const more = screen.getByRole('button', { name: 'more' })
  expect(more).toHaveAttribute('aria-expanded', 'false')
  expect(screen.queryByRole('link', { name: 'settings' })).not.toBeInTheDocument()
  fireEvent.click(more)
  fireEvent.click(screen.getByRole('link', { name: 'settings' }))
  expect(screen.getByRole('link', { name: 'settings' })).toHaveClass('active')
  fireEvent.click(more)
  expect(screen.queryByRole('link', { name: 'settings' })).not.toBeInTheDocument()
  unmount()
  renderShell('/devices')
  expect(screen.getByRole('link', { name: 'devices' })).toBeInTheDocument()
})

it.each([['m', 'catching up, 40 left'], ['', '40 waiting for an AI model']])('says what the captures wait for (model "%s")', async (model, text) => {
  summary(0, 0)
  ;(api.getStatus as Mock).mockResolvedValue({ status: 'capturing', capture_count_today: 50, unclassified_count: 40 })
  ;(api.getSettings as Mock).mockResolvedValue({ chat_provider: { model } })
  renderShell('/')
  expect(await screen.findByText(text)).toBeInTheDocument()
})

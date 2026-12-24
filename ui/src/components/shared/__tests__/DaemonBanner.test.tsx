import type { ReactElement } from 'react'
import { describe, it, expect, beforeEach, afterEach, vi, type Mock } from 'vitest'
import { act, render, screen, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { KitProvider } from '../../../ui-kit'
import MinimalSidebar from '../../../screens/minimal/chrome/Sidebar'
import type { Skin } from '../../../theme/ThemeContext'
import DaemonBanner from '../DaemonBanner'
import DaemonStatus from '../DaemonStatus'

vi.mock('../../../api/client', () => ({ api: { getStatus: vi.fn() } }))

import { api } from '../../../api/client'

const status = { status: 'capturing', capture_count_today: 772, unclassified_count: 0, last_captured_at: null }
const restartDaemon = vi.fn()
const isDaemonOwned = vi.fn()
const loadScreen = vi.fn()

function Screen() {
  const { data } = useQuery({ queryKey: ['screen'], queryFn: loadScreen, staleTime: Infinity })
  return <p>{String(data)}</p>
}

const footers: Record<Skin, () => ReactElement> = {
  modern: () => <DaemonStatus />,
  minimal: () => (
    <MinimalSidebar calendarApplies={false} calendarOpen={false} onToggleCalendar={() => {}} debugOpen={false} onToggleDebug={() => {}} />
  ),
}

function renderApp(skin: Skin) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <KitProvider skin={skin}><DaemonBanner /><Screen />{footers[skin]()}</KitProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
const down = () => (api.getStatus as Mock).mockRejectedValue(new Error('refused'))
const up = (more = {}) => (api.getStatus as Mock).mockResolvedValue({ ...status, ...more })

beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  isDaemonOwned.mockResolvedValue(true)
  restartDaemon.mockResolvedValue({ ok: true })
  loadScreen.mockResolvedValue('loaded')
  window.electronAPI = { isDaemonOwned, restartDaemon } as unknown as Window['electronAPI']
})
afterEach(() => vi.useRealTimers())

describe.each<Skin>(['modern', 'minimal'])('when the daemon does not answer (%s)', skin => {
  it('says it is starting at launch, then refreshes the screens once it answers', async () => {
    down()
    loadScreen.mockRejectedValue(new Error('refused'))
    renderApp(skin)
    await wait(100)
    expect(screen.getByRole('status')).toHaveTextContent('Starting')
    expect(screen.queryByRole('button', { name: 'Restart' })).not.toBeInTheDocument()

    up()
    loadScreen.mockResolvedValue('loaded')
    await wait(2100)
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
    expect(screen.getByText('loaded')).toBeInTheDocument()
  })

  it('stops saying it captures when it dies, and offers a restart', async () => {
    up()
    renderApp(skin)
    await wait(21_000)
    expect(screen.getByText('capturing · 772')).toBeInTheDocument()
    expect(screen.getByRole('status')).toBeEmptyDOMElement()

    down()
    await wait(5000)
    expect(screen.getByText('offline')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent("isn't running")

    fireEvent.click(screen.getByRole('button', { name: 'Restart' }))
    await wait(100)
    expect(restartDaemon).toHaveBeenCalledOnce()
    expect(screen.getByRole('status')).toHaveTextContent('Starting')
    up()
    await wait(2000)
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it('offers no restart for a daemon the app does not run', async () => {
    isDaemonOwned.mockResolvedValue(false)
    down()
    renderApp(skin)
    await wait(21_000)
    expect(screen.getByRole('status')).toHaveTextContent("isn't running")
    expect(screen.queryByRole('button', { name: 'Restart' })).not.toBeInTheDocument()
  })

  it('shows the backlog beside the capture status, not the few captures always on their way', async () => {
    up({ unclassified_count: 1243 })
    renderApp(skin)
    await wait(100)
    expect(screen.getByText('catching up, 1,243 left')).toBeInTheDocument()
    up({ unclassified_count: 3 })
    await wait(5000)
    expect(screen.queryByText(/catching up/)).not.toBeInTheDocument()
  })
})

it('has a status dot that keeps still', async () => {
  up()
  renderApp('modern')
  await wait(100)
  expect(document.querySelector('.pulse')).toBeNull()
})

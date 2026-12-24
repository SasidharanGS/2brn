import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import LaunchAtLogin from '../LaunchAtLogin'

function mockBridge(initial: boolean | null) {
  const setLaunchAtLogin = vi.fn((enabled: boolean) => Promise.resolve(enabled))
  ;(globalThis as unknown as { window: Window }).window.electronAPI = {
    getLaunchAtLogin: () => Promise.resolve(initial),
    setLaunchAtLogin,
  } as unknown as Window['electronAPI']
  return setLaunchAtLogin
}

function renderRow() {
  return render(<LaunchAtLogin />)
}

describe('LaunchAtLogin', () => {
  it('renders nothing where launch at login is unavailable (dev builds)', async () => {
    mockBridge(null)
    const { container } = renderRow()
    await waitFor(() => expect(container).toBeEmptyDOMElement())
  })

  it('shows the current OS setting', async () => {
    mockBridge(true)
    renderRow()
    expect(await screen.findByText('Launch 2brn at login')).toBeInTheDocument()
    expect(screen.getByRole('switch')).toHaveAttribute('aria-checked', 'true')
  })

  it('toggles the OS setting', async () => {
    const setLaunchAtLogin = mockBridge(false)
    renderRow()
    fireEvent.click(await screen.findByRole('switch'))
    await waitFor(() => expect(setLaunchAtLogin).toHaveBeenCalledWith(true))
    await waitFor(() => expect(screen.getByRole('switch')).toHaveAttribute('aria-checked', 'true'))
  })
})

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import AboutSupport from '../AboutSupport'

const bridge = {
  getAppVersion: vi.fn(),
  copyDiagnostics: vi.fn(),
  reportBug: vi.fn(),
}

beforeEach(() => {
  vi.clearAllMocks()
  bridge.getAppVersion.mockResolvedValue('0.1.0')
  bridge.copyDiagnostics.mockResolvedValue(undefined)
  bridge.reportBug.mockResolvedValue(undefined)
  ;(globalThis as unknown as { window: Window }).window.electronAPI = bridge as unknown as Window['electronAPI']
})

function renderIt() {
  return render(<AboutSupport />)
}

describe('About & support', () => {
  it('shows the app version', async () => {
    renderIt()
    expect(screen.getByText('About & support')).toBeInTheDocument()
    expect(await screen.findByText('0.1.0')).toBeInTheDocument()
  })

  it('copies diagnostics via the main process and confirms', async () => {
    renderIt()
    fireEvent.click(screen.getByRole('button', { name: 'Copy diagnostics' }))
    expect(bridge.copyDiagnostics).toHaveBeenCalledTimes(1)
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument()
  })

  it('says so when copying fails', async () => {
    bridge.copyDiagnostics.mockRejectedValue(new Error('no clipboard'))
    renderIt()
    fireEvent.click(screen.getByRole('button', { name: 'Copy diagnostics' }))
    await waitFor(() => expect(screen.getByText(/Couldn’t copy diagnostics/)).toBeInTheDocument())
  })

  it('opens the bug-report form and sends nothing itself', () => {
    renderIt()
    fireEvent.click(screen.getByRole('button', { name: 'Report a bug' }))
    expect(bridge.reportBug).toHaveBeenCalledTimes(1)
    expect(bridge.copyDiagnostics).not.toHaveBeenCalled()
  })
})

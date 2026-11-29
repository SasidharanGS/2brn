import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { KitProvider } from '../../../ui-kit'
import type { Skin } from '../../../theme/ThemeContext'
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

function renderIt(skin: Skin) {
  return render(<KitProvider skin={skin}><AboutSupport /></KitProvider>)
}

describe('About & support', () => {
  it.each<Skin>(['modern', 'minimal'])('shows the app version in %s skin', async skin => {
    renderIt(skin)
    expect(screen.getByText('About & support')).toBeInTheDocument()
    expect(await screen.findByText('0.1.0')).toBeInTheDocument()
  })

  it('copies diagnostics via the main process and confirms', async () => {
    renderIt('modern')
    fireEvent.click(screen.getByRole('button', { name: 'Copy diagnostics' }))
    expect(bridge.copyDiagnostics).toHaveBeenCalledTimes(1)
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument()
  })

  it('says so when copying fails', async () => {
    bridge.copyDiagnostics.mockRejectedValue(new Error('no clipboard'))
    renderIt('minimal')
    fireEvent.click(screen.getByRole('button', { name: 'Copy diagnostics' }))
    await waitFor(() => expect(screen.getByText(/Couldn’t copy diagnostics/)).toBeInTheDocument())
  })

  it('opens the bug-report form and sends nothing itself', () => {
    renderIt('modern')
    fireEvent.click(screen.getByRole('button', { name: 'Report a bug' }))
    expect(bridge.reportBug).toHaveBeenCalledTimes(1)
    expect(bridge.copyDiagnostics).not.toHaveBeenCalled()
  })
})

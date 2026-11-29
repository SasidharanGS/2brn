import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { KitProvider } from '../../../ui-kit'
import type { Skin } from '../../../theme/ThemeContext'
import UpdateCheck, { AUTO_CHECK_KEY } from '../UpdateCheck'

type Result = Awaited<ReturnType<Window['electronAPI']['checkForUpdates']>>

function mockBridge(result: Result) {
  const checkForUpdates = vi.fn(() => Promise.resolve(result))
  const openRelease = vi.fn(() => Promise.resolve())
  ;(globalThis as unknown as { window: Window }).window.electronAPI = {
    checkForUpdates, openRelease,
  } as unknown as Window['electronAPI']
  return { checkForUpdates, openRelease }
}

function renderIt(skin: Skin = 'modern') {
  return render(<KitProvider skin={skin}><UpdateCheck /></KitProvider>)
}

beforeEach(() => {
  localStorage.clear()
  delete (window as unknown as { __2brnCheckedUpdates?: boolean }).__2brnCheckedUpdates
})

describe('UpdateCheck', () => {
  it.each<Skin>(['modern', 'minimal'])('makes no request until asked (%s skin)', async skin => {
    const { checkForUpdates } = mockBridge({ status: 'up-to-date', current: '0.1.0' })
    renderIt(skin)
    expect(screen.getByRole('button', { name: 'Check for updates' })).toBeInTheDocument()
    expect(screen.getByRole('switch')).toHaveAttribute('aria-checked', 'false')
    await new Promise(r => setTimeout(r, 0))
    expect(checkForUpdates).not.toHaveBeenCalled()
  })

  it('checks on click and offers the download when a newer version exists', async () => {
    const url = 'https://github.com/SasidharanGS/2brn/releases/tag/v0.2.0'
    const { checkForUpdates, openRelease } = mockBridge({ status: 'available', current: '0.1.0', latest: '0.2.0', url })
    renderIt()
    fireEvent.click(screen.getByRole('button', { name: 'Check for updates' }))
    const download = await screen.findByRole('button', { name: 'Download 0.2.0' })
    expect(checkForUpdates).toHaveBeenCalledTimes(1)
    fireEvent.click(download)
    expect(openRelease).toHaveBeenCalledWith(url)
  })

  it('says when it is up to date', async () => {
    mockBridge({ status: 'up-to-date', current: '0.1.0' })
    renderIt()
    fireEvent.click(screen.getByRole('button', { name: 'Check for updates' }))
    expect(await screen.findByText('You have the latest version (0.1.0).')).toBeInTheDocument()
  })

  it('checks once at launch only when the user turned that on', async () => {
    localStorage.setItem(AUTO_CHECK_KEY, 'true')
    const { checkForUpdates } = mockBridge({ status: 'up-to-date', current: '0.1.0' })
    const first = renderIt()
    await waitFor(() => expect(checkForUpdates).toHaveBeenCalledTimes(1))
    first.unmount()
    renderIt() // Settings opened again in the same session
    await new Promise(r => setTimeout(r, 0))
    expect(checkForUpdates).toHaveBeenCalledTimes(1)
  })

  it('remembers the automatic-check choice', () => {
    mockBridge({ status: 'up-to-date', current: '0.1.0' })
    renderIt()
    fireEvent.click(screen.getByRole('switch'))
    expect(localStorage.getItem(AUTO_CHECK_KEY)).toBe('true')
  })
})

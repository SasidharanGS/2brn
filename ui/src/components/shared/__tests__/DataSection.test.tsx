import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { KitProvider } from '../../../ui-kit'
import type { Skin } from '../../../theme/ThemeContext'
import DataSection from '../DataSection'

vi.mock('../../../api/client', () => ({
  api: {
    deleteAllData: vi.fn(),
    getStatus: vi.fn(),
  },
}))

import { api } from '../../../api/client'

const exportData = vi.fn()

beforeEach(() => {
  vi.clearAllMocks()
  ;(globalThis as unknown as { window: Window }).window.electronAPI = {
    exportData,
  } as unknown as Window['electronAPI']
})

function renderSection(skin: Skin = 'modern') {
  return render(
    <KitProvider skin={skin}>
      <DataSection />
    </KitProvider>,
  )
}

describe('DataSection (Settings → Data)', () => {
  it.each<Skin>(['modern', 'minimal'])('renders export + delete in %s skin', skin => {
    renderSection(skin)
    expect(screen.getByText('Data')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /export/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /delete all my data/i })).toBeInTheDocument()
  })

  it('exports without screenshots by default and shows where the zip was saved', async () => {
    exportData.mockResolvedValue({ ok: true, path: '/Users/me/Downloads/2brn-export.zip' })
    renderSection()
    fireEvent.click(screen.getByRole('button', { name: /export/i }))
    expect(await screen.findByText(/Saved to \/Users\/me\/Downloads\/2brn-export.zip/)).toBeInTheDocument()
    expect(exportData).toHaveBeenCalledWith(false)
  })

  it('includes screenshots when the switch is on', async () => {
    exportData.mockResolvedValue({ ok: false, canceled: true })
    renderSection()
    fireEvent.click(screen.getByRole('switch', { name: /include screenshots/i }))
    fireEvent.click(screen.getByRole('button', { name: /export/i }))
    await vi.waitFor(() => expect(exportData).toHaveBeenCalledWith(true))
    expect(screen.queryByText(/Saved to/)).not.toBeInTheDocument()
  })

  it('keeps delete disabled until DELETE is typed exactly', () => {
    renderSection()
    const btn = screen.getByRole('button', { name: /delete all my data/i }) as HTMLButtonElement
    const input = screen.getByLabelText(/type DELETE to confirm/i)
    expect(btn.disabled).toBe(true)
    fireEvent.change(input, { target: { value: 'delete' } })
    expect(btn.disabled).toBe(true)
    fireEvent.change(input, { target: { value: 'DELETE' } })
    expect(btn.disabled).toBe(false)
  })

  it('sends the typed confirmation and then waits for the restart', async () => {
    ;(api.deleteAllData as Mock).mockResolvedValue({ ok: true })
    renderSection()
    fireEvent.change(screen.getByLabelText(/type DELETE to confirm/i), { target: { value: 'DELETE' } })
    fireEvent.click(screen.getByRole('button', { name: /delete all my data/i }))
    expect(await screen.findByText(/2brn is restarting/i)).toBeInTheDocument()
    expect(api.deleteAllData).toHaveBeenCalledWith('DELETE')
  })

  it('shows an error and keeps the form when delete fails', async () => {
    ;(api.deleteAllData as Mock).mockRejectedValue(new Error('500'))
    renderSection()
    fireEvent.change(screen.getByLabelText(/type DELETE to confirm/i), { target: { value: 'DELETE' } })
    fireEvent.click(screen.getByRole('button', { name: /delete all my data/i }))
    expect(await screen.findByText(/Couldn’t delete your data/)).toBeInTheDocument()
    expect(screen.getByLabelText(/type DELETE to confirm/i)).toBeInTheDocument()
  })
})

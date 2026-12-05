import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { KitProvider } from '../../ui-kit'
import { ThemeProvider } from '../../theme/ThemeContext'
import type { Skin } from '../../theme/ThemeContext'
import Settings from '../Settings'

vi.mock('../../api/client', () => ({
  api: {
    getSettings: vi.fn(),
    getExclusions: vi.fn().mockResolvedValue([]),
    getSeenApps: vi.fn(),
    addExclusion: vi.fn(),
    setScreenshotPassword: vi.fn(),
    updateSettings: vi.fn(),
    getConnectionInfo: vi.fn(),
  },
}))

import { api } from '../../api/client'

const baseSettings = {
  paused: false, purge_months: 3, has_chat_key: false, has_embed_key: false,
  screenshot_encryption_enabled: false,
  chat_provider: { type: 'openai', base_url: '', model: '' },
  embed_provider: { type: 'openai', base_url: '', model: '' },
  capture_interval_seconds: 30, change_cooldown_seconds: 2, max_idle_tick_seconds: 60, similarity_threshold: 0.9,
  joplin_enabled: false, joplin_db_path: '', lan_access: false,
}

const loopbackInfo = { hostname: 'h', port: 7842, lan_access: false, lan_configured: false, lan_urls: [] }

beforeEach(() => {
  vi.clearAllMocks()
  ;(api.getSettings as Mock).mockResolvedValue(baseSettings)
  ;(api.getConnectionInfo as Mock).mockResolvedValue(loopbackInfo)
  ;(api.getExclusions as Mock).mockResolvedValue([])
  ;(api.getSeenApps as Mock).mockResolvedValue(['Safari', 'VSCodium'])
  ;(api.addExclusion as Mock).mockResolvedValue({ ok: true })
  // ThemeProvider reads the OS theme via the Electron bridge.
  ;(globalThis as unknown as { window: Window }).window.electronAPI = {
    getTheme: () => Promise.resolve('dark'),
    onThemeChanged: () => () => {},
    isDaemonOwned: () => Promise.resolve(true),
    getAppVersion: () => Promise.resolve('0.1.0'),
    getLaunchAtLogin: () => Promise.resolve(null),
  } as unknown as Window['electronAPI']
})

function renderSettings(skin: Skin) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ThemeProvider>
          <KitProvider skin={skin}>
            <Settings />
          </KitProvider>
        </ThemeProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Settings (unified screen)', () => {
  it.each<Skin>(['modern', 'minimal'])('renders the core sections in %s skin', async skin => {
    renderSettings(skin)
    expect(await screen.findByText('Appearance')).toBeInTheDocument()
    expect(screen.getByText('Chat Provider')).toBeInTheDocument()
    expect(screen.getByText('Screenshot Encryption')).toBeInTheDocument()
  })

  it('validates the encryption password (mismatch) before calling the API', async () => {
    renderSettings('modern')
    await screen.findByText('Screenshot Encryption')
    const choose = screen.getByPlaceholderText(/choose a password/i)
    const confirm = screen.getByPlaceholderText(/re-enter password/i)
    fireEvent.change(choose, { target: { value: 'longenough' } })
    fireEvent.change(confirm, { target: { value: 'different!!' } })
    const btn = screen.getByRole('button', { name: /enable encryption/i }) as HTMLButtonElement
    expect(btn.disabled).toBe(false)
    fireEvent.click(btn)
    await waitFor(() => expect(screen.getByText(/Passwords do not match/i)).toBeInTheDocument())
    expect(api.setScreenshotPassword).not.toHaveBeenCalled()
  })

  it('turns on phone (LAN) access from the Network section', async () => {
    ;(api.updateSettings as Mock).mockResolvedValue({})
    renderSettings('modern')
    const sw = await screen.findByRole('switch', { name: /phone access over wi-fi/i })
    expect(sw).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(sw)
    await waitFor(() => expect(api.updateSettings).toHaveBeenCalledWith({ lan_access: true }))
  })

  it('tells the user to restart when LAN access is saved but not yet active', async () => {
    ;(api.getSettings as Mock).mockResolvedValue({ ...baseSettings, lan_access: true })
    ;(api.getConnectionInfo as Mock).mockResolvedValue({ ...loopbackInfo, lan_configured: true })
    renderSettings('modern')
    expect(await screen.findByText(/Restart the daemon \(below\) to apply/i)).toBeInTheDocument()
  })

  describe('Excluded Apps (#296)', () => {
    it('suggests apps 2brn has already captured', async () => {
      renderSettings('modern')
      const input = await screen.findByRole('combobox', { name: 'App name' })
      const list = document.getElementById(input.getAttribute('list')!)!
      await waitFor(() => expect(list.querySelector('option[value="VSCodium"]')).not.toBeNull())
    })

    it('does not suggest an app that is already excluded', async () => {
      ;(api.getExclusions as Mock).mockResolvedValue([{ app_name: 'vscodium', added_at: '' }])
      renderSettings('modern')
      const input = await screen.findByRole('combobox', { name: 'App name' })
      const list = document.getElementById(input.getAttribute('list')!)!
      await waitFor(() => expect(list.querySelector('option[value="Safari"]')).not.toBeNull())
      expect(list.querySelector('option[value="VSCodium"]')).toBeNull()
    })

    it('hints at a name no seen app contains, but still saves it', async () => {
      renderSettings('modern')
      const input = await screen.findByRole('combobox', { name: 'App name' })
      fireEvent.change(input, { target: { value: 'VSCode' } })
      expect(await screen.findByText(/hasn't seen an app with this name yet/i)).toBeInTheDocument()
      fireEvent.click(screen.getByRole('button', { name: 'Add' }))
      await waitFor(() => expect(api.addExclusion).toHaveBeenCalledWith('VSCode'))
    })

    it.each(['vscodium', 'VSC', 'codi'])('shows no hint while %j is part of a seen name', async typed => {
      renderSettings('modern')
      const input = await screen.findByRole('combobox', { name: 'App name' })
      const list = document.getElementById(input.getAttribute('list')!)!
      await waitFor(() => expect(list.querySelector('option[value="VSCodium"]')).not.toBeNull())
      fireEvent.change(input, { target: { value: typed } })
      await screen.findByDisplayValue(typed)
      expect(screen.queryByText(/hasn't seen an app with this name yet/i)).toBeNull()
    })
  })
})

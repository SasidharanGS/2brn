import { describe, it, expect, beforeEach, afterEach, vi, type Mock } from 'vitest'
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { ThemeProvider } from '../../theme/ThemeContext'
import Settings from '../Settings'

vi.mock('../../api/client', () => ({
  api: {
    getSettings: vi.fn(),
    getExclusions: vi.fn().mockResolvedValue([]),
    getSeenApps: vi.fn(),
    addExclusion: vi.fn(),
    setScreenshotPassword: vi.fn(),
    updateSettings: vi.fn(),
    getStorage: vi.fn(),
    setPaused: vi.fn(),
    getStatus: vi.fn(),
    getConnectionInfo: vi.fn(),
  },
}))

import { api } from '../../api/client'

const baseSettings = {
  paused: false, purge_months: 6, screenshot_months: 6, has_chat_key: false, secret_store_available: true,
  screenshot_encryption_enabled: false,
  chat_provider: { type: 'openai', base_url: '', model: '' },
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
  ;(api.getStorage as Mock).mockResolvedValue({ screenshots: 8_148_808_313, database: 240_000_000, other: 1_100 })
  ;(api.updateSettings as Mock).mockResolvedValue({ ok: true })
  ;(globalThis as unknown as { window: Window }).window.electronAPI = {
    setWindowColor: vi.fn(),
    isDaemonOwned: () => Promise.resolve(true),
    getAppVersion: () => Promise.resolve('0.1.0'),
    getLaunchAtLogin: () => Promise.resolve(null),
  } as unknown as Window['electronAPI']
})

function renderSettings() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ThemeProvider>
          <Settings />
        </ThemeProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Settings (unified screen)', () => {
  it('renders the core sections', async () => {
    renderSettings()
    expect(await screen.findByText('Appearance')).toBeInTheDocument()
    expect(screen.getByText('AI model')).toBeInTheDocument()
    expect(screen.getByText('Screenshot Encryption')).toBeInTheDocument()
  })

  it('shows the space used, and asks before keeping screenshots for a shorter time', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    renderSettings()
    expect(await screen.findByText('Screenshots 8.1 GB · Database 240 MB · Backups and logs 1.1 KB')).toBeInTheDocument()
    const period = screen.getByLabelText('Keep screenshots for')
    fireEvent.change(period, { target: { value: '3' } })
    expect(api.updateSettings).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    fireEvent.change(period, { target: { value: '3' } })
    await waitFor(() => expect((api.updateSettings as Mock).mock.calls[0][0]).toEqual({ screenshot_months: 3 }))
    confirm.mockClear()
    fireEvent.change(screen.getByLabelText('Keep activity for'), { target: { value: '12' } })
    expect(confirm).not.toHaveBeenCalled()
    confirm.mockRestore()
  })

  it('applies a theme at once and remembers it', async () => {
    renderSettings()
    fireEvent.change(await screen.findByLabelText('Theme'), { target: { value: 'minimal' } })
    expect(document.documentElement).toHaveAttribute('data-theme', 'minimal')
    expect(localStorage.getItem('2brn-skin')).toBe('minimal')
    localStorage.clear()
  })

  it('validates the encryption password (mismatch) before calling the API', async () => {
    renderSettings()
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

  it('disables the API key and password fields when there is no secret store', async () => {
    ;(api.getSettings as Mock).mockResolvedValue({ ...baseSettings, secret_store_available: false })
    renderSettings()
    await screen.findByText('Screenshot Encryption')
    // Once above the provider fields, once in the encryption section.
    expect(screen.getAllByText(/No secret store is running/)).toHaveLength(2)
    for (const input of screen.getAllByPlaceholderText('Enter new key to update…')) expect(input).toBeDisabled()
    expect(screen.getByPlaceholderText(/choose a password/i)).toBeDisabled()
    expect(screen.getByRole('button', { name: /enable encryption/i })).toBeDisabled()
  })

  it('leaves the API key fields usable with a secret store', async () => {
    renderSettings()
    await screen.findByText('Screenshot Encryption')
    expect(screen.queryByText(/No secret store is running/)).not.toBeInTheDocument()
    for (const input of screen.getAllByPlaceholderText('Enter new key to update…')) expect(input).toBeEnabled()
  })

  it('turns on phone (LAN) access from the Network section', async () => {
    ;(api.updateSettings as Mock).mockResolvedValue({})
    renderSettings()
    const sw = await screen.findByRole('switch', { name: /phone access over wi-fi/i })
    expect(sw).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(sw)
    await waitFor(() => expect(api.updateSettings).toHaveBeenCalledWith({ lan_access: true }))
  })

  it('tells the user to restart when LAN access is saved but not yet active', async () => {
    ;(api.getSettings as Mock).mockResolvedValue({ ...baseSettings, lan_access: true })
    ;(api.getConnectionInfo as Mock).mockResolvedValue({ ...loopbackInfo, lan_configured: true })
    renderSettings()
    expect(await screen.findByText(/Restart the daemon \(below\) to apply/i)).toBeInTheDocument()
  })

  describe('unsaved edits (#408)', () => {
    /** The daemon: keeps what is saved, so a refetch returns it. */
    function savingDaemon() {
      let saved = { ...baseSettings, joplin_enabled: true }
      ;(api.getSettings as Mock).mockImplementation(() => Promise.resolve(saved))
      ;(api.setPaused as Mock).mockImplementation((paused: boolean) => {
        saved = { ...saved, paused }
        return Promise.resolve({ ok: true, paused })
      })
      ;(api.updateSettings as Mock).mockImplementation((change: Partial<typeof baseSettings>) => {
        saved = { ...saved, ...change }
        return Promise.resolve({ ok: true })
      })
    }
    const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })

    it('keeps the edits of every form when something else refreshes the settings', async () => {
      savingDaemon()
      renderSettings()
      await screen.findByText('Capture active')
      type('Model', 'my-model')
      type('Heartbeat interval', '45')
      type('Joplin database path', '/notes.sqlite')
      fireEvent.click(screen.getByRole('switch', { name: 'Capture' }))
      await screen.findByText('Capture paused')
      expect(screen.getByLabelText('Model')).toHaveValue('my-model')
      expect(screen.getByLabelText('Heartbeat interval')).toHaveValue(45)
      expect(screen.getByLabelText('Joplin database path')).toHaveValue('/notes.sqlite')
    })

    it('shows the saved values after its own save, and leaves the other forms alone', async () => {
      savingDaemon()
      renderSettings()
      await screen.findByText('Capture active')
      type('Heartbeat interval', '45.7')
      type('Model', 'my-model')
      fireEvent.click(screen.getByRole('button', { name: 'Save capture settings' }))
      await waitFor(() => expect(screen.getByLabelText('Heartbeat interval')).toHaveValue(45))
      expect(screen.getByLabelText('Model')).toHaveValue('my-model')
    })

    it('keeps what is typed while a save is running', async () => {
      savingDaemon()
      let finish = (_: unknown) => {}
      ;(api.updateSettings as Mock).mockReturnValue(new Promise(resolve => { finish = resolve }))
      renderSettings()
      await screen.findByText('Capture active')
      type('Model', 'my-model')
      fireEvent.click(screen.getByRole('button', { name: 'Save provider settings' }))
      await waitFor(() => expect(api.updateSettings).toHaveBeenCalled())
      type('Model', 'my-model-2')
      finish({ ok: true })
      await screen.findByRole('button', { name: 'Save provider settings' })
      expect(screen.getByLabelText('Model')).toHaveValue('my-model-2')
    })

    it('saves the Joplin switch at once, and the path from its own section', async () => {
      savingDaemon()
      renderSettings()
      const sw = await screen.findByRole('switch', { name: 'Joplin sync' })
      type('Joplin database path', ' /notes.sqlite ')
      fireEvent.click(screen.getByRole('button', { name: 'Save database path' }))
      await waitFor(() => expect(api.updateSettings).toHaveBeenLastCalledWith({ joplin_db_path: '/notes.sqlite' }))
      await screen.findByRole('button', { name: 'Save database path' })
      expect(screen.getByLabelText('Joplin database path')).toHaveValue('/notes.sqlite')
      fireEvent.click(sw)
      await waitFor(() => expect(sw).toHaveAttribute('aria-checked', 'false'))
      expect(api.updateSettings).toHaveBeenLastCalledWith({ joplin_enabled: false })
    })

    it('keeps the Joplin switch enabled while it saves, or it would lose the keyboard focus', async () => {
      savingDaemon()
      ;(api.updateSettings as Mock).mockReturnValue(new Promise(() => {}))
      renderSettings()
      const sw = await screen.findByRole('switch', { name: 'Joplin sync' })
      fireEvent.click(sw)
      await screen.findByRole('button', { name: 'Saving…' })
      expect(sw).toBeEnabled()
    })
  })

  describe('Restart daemon (#408)', () => {
    afterEach(() => { vi.useRealTimers() })

    async function clickRestart(restartDaemon: () => Promise<{ ok: boolean }>) {
      window.electronAPI.restartDaemon = restartDaemon
      ;(api.getStatus as Mock).mockResolvedValue({})
      renderSettings()
      const button = await screen.findByRole('button', { name: 'Restart daemon' })
      await waitFor(() => expect(button).toBeEnabled())
      vi.useFakeTimers()
      fireEvent.click(button)
    }

    it('says it worked only after the old daemon has gone', async () => {
      let stopped = (_: { ok: boolean }) => {}
      await clickRestart(() => new Promise(resolve => { stopped = resolve }))
      await act(() => vi.advanceTimersByTimeAsync(9_000))
      expect(api.getStatus).not.toHaveBeenCalled()
      expect(screen.getByRole('button', { name: 'Restarting…' })).toBeDisabled()
      stopped({ ok: true })
      await act(() => vi.advanceTimersByTimeAsync(1_000))
      expect(screen.getByText('Daemon restarted successfully')).toBeInTheDocument()
    })

    it('does not say it worked when the app could not restart it', async () => {
      await clickRestart(() => Promise.resolve({ ok: false }))
      await act(() => vi.advanceTimersByTimeAsync(0))
      expect(screen.getByText('Daemon did not come back up')).toBeInTheDocument()
    })
  })

  it.each([
    ['openai_compatible', /localhost:1234\/v1/],
    ['azure', /\.openai\.azure\.com\/openai\/v1$/],
    ['anthropic', /api\.anthropic\.com\/v1$/],
  ])('gives an example address for %s', async (type, example) => {
    renderSettings()
    fireEvent.change(await screen.findByLabelText('Provider'), { target: { value: type } })
    expect(screen.getByLabelText<HTMLInputElement>('Base URL').placeholder).toMatch(example)
  })

  it.each([
    ['with everything off', {}],
    ['with Joplin and encryption on', { joplin_enabled: true, screenshot_encryption_enabled: true, screenshot_encryption_locked: true }],
  ])('gives every control a name, %s', async (_state, change) => {
    ;(api.getSettings as Mock).mockResolvedValue({ ...baseSettings, ...change })
    window.electronAPI.getLaunchAtLogin = () => Promise.resolve(false)
    const { container } = renderSettings()
    await screen.findByText('Launch 2brn at login')
    const check = () => {
      for (const control of container.querySelectorAll('button, input, select, textarea')) {
        // An example inside the box is not a name.
        control.removeAttribute('placeholder')
        expect(control).toHaveAccessibleName()
      }
    }
    check()
    for (const name of ['Change password', 'Disable encryption']) {
      const button = screen.queryByRole('button', { name })
      if (!button) continue
      fireEvent.click(button)
      check()
      fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    }
  })

  describe('Excluded Apps (#296)', () => {
    it('suggests apps 2brn has already captured', async () => {
      renderSettings()
      const input = await screen.findByRole('combobox', { name: 'App name' })
      const list = document.getElementById(input.getAttribute('list')!)!
      await waitFor(() => expect(list.querySelector('option[value="VSCodium"]')).not.toBeNull())
    })

    it('does not suggest an app that is already excluded', async () => {
      ;(api.getExclusions as Mock).mockResolvedValue([{ app_name: 'vscodium', added_at: '' }])
      renderSettings()
      const input = await screen.findByRole('combobox', { name: 'App name' })
      const list = document.getElementById(input.getAttribute('list')!)!
      await waitFor(() => expect(list.querySelector('option[value="Safari"]')).not.toBeNull())
      expect(list.querySelector('option[value="VSCodium"]')).toBeNull()
    })

    it('hints at a name no seen app contains, but still saves it', async () => {
      renderSettings()
      const input = await screen.findByRole('combobox', { name: 'App name' })
      fireEvent.change(input, { target: { value: 'VSCode' } })
      expect(await screen.findByText(/hasn't seen an app with this name yet/i)).toBeInTheDocument()
      fireEvent.click(screen.getByRole('button', { name: 'Add' }))
      await waitFor(() => expect(api.addExclusion).toHaveBeenCalledWith('VSCode'))
    })

    it.each(['vscodium', 'VSC', 'codi'])('shows no hint while %j is part of a seen name', async typed => {
      renderSettings()
      const input = await screen.findByRole('combobox', { name: 'App name' })
      const list = document.getElementById(input.getAttribute('list')!)!
      await waitFor(() => expect(list.querySelector('option[value="VSCodium"]')).not.toBeNull())
      fireEvent.change(input, { target: { value: typed } })
      await screen.findByDisplayValue(typed)
      expect(screen.queryByText(/hasn't seen an app with this name yet/i)).toBeNull()
    })
  })
})

describe('Settings: restarting the daemon', () => {
  it('says when it is back', async () => {
    let restarted = (_: { ok: boolean }) => {}
    window.electronAPI.restartDaemon = vi.fn(() => new Promise<{ ok: boolean }>(resolve => { restarted = resolve }))
    ;(api.getStatus as Mock).mockResolvedValue({ status: 'capturing' })
    renderSettings()
    fireEvent.click(await screen.findByRole('button', { name: 'Restart daemon' }))
    expect(await screen.findByRole('button', { name: 'Restarting…' })).toBeDisabled()
    expect(api.getStatus).not.toHaveBeenCalled() // the old one could still answer
    restarted({ ok: true })
    expect(await screen.findByText('Daemon restarted successfully')).toBeInTheDocument()
  })
})

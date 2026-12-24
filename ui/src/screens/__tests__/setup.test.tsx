import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest'
import { act, render, renderHook, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { KitProvider } from '../../ui-kit'
import type { Skin } from '../../theme/ThemeContext'
import Setup from '../Setup'
import { useFirstRun } from '../../hooks/useFirstRun'

vi.mock('../../api/client', () => ({
  api: {
    getSettings: vi.fn(),
    getExclusions: vi.fn().mockResolvedValue([]),
    getConnectionInfo: vi.fn(),
    updateSettings: vi.fn(),
    testProvider: vi.fn(),
    setScreenshotPassword: vi.fn(),
  },
}))

import { api } from '../../api/client'

const unconfigured = {
  paused: false, purge_months: 3, has_chat_key: false, secret_store_available: true,
  screenshot_encryption_enabled: false,
  chat_provider: { type: 'openai_compatible', base_url: '', model: '' },
  capture_interval_seconds: 60, change_cooldown_seconds: 5, max_idle_tick_seconds: 16, similarity_threshold: 0.95,
  joplin_enabled: false, joplin_db_path: '', lan_access: false,
}

type Bridge = {
  platform: string
  screen: string | null
  detected: { ollama: string[] | null; lmstudio: string[] | null }
  gnomeExtension?: 'active' | 'installed' | 'missing' | null
  wayland?: boolean
}

function mockBridge({ platform, screen: screenAccess, detected, gnomeExtension = null, wayland = false }: Bridge) {
  const bridge = {
    getPlatform: vi.fn(() => Promise.resolve(platform)),
    getScreenAccess: vi.fn(() => Promise.resolve(screenAccess)),
    getGnomeExtension: vi.fn(() => Promise.resolve(gnomeExtension)),
    getWayland: vi.fn(() => Promise.resolve(wayland)),
    installGnomeExtension: vi.fn(() => Promise.resolve({ ok: true } as { ok: true } | { ok: false; error: string })),
    openScreenSettings: vi.fn(() => Promise.resolve()),
    relaunchApp: vi.fn(() => Promise.resolve()),
    detectLocalAI: vi.fn(() => Promise.resolve(detected)),
    ollamaPull: vi.fn(() => Promise.resolve({ ok: true })),
    onOllamaPullProgress: vi.fn(() => () => {}),
    getLaunchAtLogin: vi.fn(() => Promise.resolve(false)),
    setLaunchAtLogin: vi.fn((v: boolean) => Promise.resolve(v)),
    isDaemonOwned: vi.fn(() => Promise.resolve(true)),
  }
  ;(globalThis as unknown as { window: Window }).window.electronAPI = bridge as unknown as Window['electronAPI']
  return bridge
}

function wrapper(skin: Skin = 'modern') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}><KitProvider skin={skin}>{children}</KitProvider></QueryClientProvider>
  )
}

function renderSetup(skin: Skin = 'modern') {
  const onDone = vi.fn()
  render(<Setup onDone={onDone} />, { wrapper: wrapper(skin) })
  return onDone
}

/** Click through to the password step (macOS: welcome → screen → password). */
async function goToPasswordStep() {
  fireEvent.click(await screen.findByRole('button', { name: 'Get started' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Next' }))
  await screen.findByText('Protect your screenshots with a password')
}

/** Click through to the AI step, skipping the password (macOS: welcome → screen → password → ai). */
async function goToAiStep() {
  await goToPasswordStep()
  fireEvent.click(screen.getByRole('button', { name: 'Not now' }))
  await screen.findByText('Choose the AI 2brn uses')
}

const mac: Bridge = { platform: 'darwin', screen: 'denied', detected: { ollama: null, lmstudio: null } }

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  ;(api.getSettings as Mock).mockResolvedValue(unconfigured)
  ;(api.getConnectionInfo as Mock).mockResolvedValue({ hostname: 'h', port: 7842, lan_access: false, lan_configured: false, lan_urls: [] })
  ;(api.updateSettings as Mock).mockResolvedValue({ ok: true })
})

describe('Setup wizard', () => {
  it.each<Skin>(['modern', 'minimal'])('opens on the welcome step with the responsible-use note in %s skin', async skin => {
    mockBridge(mac)
    renderSetup(skin)
    expect(await screen.findByText('Welcome to 2brn')).toBeInTheDocument()
    expect(screen.getByText(/check your employer’s policy/)).toBeInTheDocument()
    expect(await screen.findByText(/step 1 of 6/)).toBeInTheDocument()
  })

  it('walks forward and back through the steps', async () => {
    mockBridge(mac)
    renderSetup()
    fireEvent.click(await screen.findByRole('button', { name: 'Get started' }))
    expect(await screen.findByText('Let 2brn see your screen')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Protect your screenshots with a password')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Not now' }))
    expect(await screen.findByText('Choose the AI 2brn uses')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(await screen.findByText('Protect your screenshots with a password')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(await screen.findByText('Let 2brn see your screen')).toBeInTheDocument()
  })

  it('shows the live Screen Recording state and opens System Settings', async () => {
    const bridge = mockBridge({ ...mac, screen: 'granted' })
    renderSetup()
    fireEvent.click(await screen.findByRole('button', { name: 'Get started' }))
    expect(await screen.findByText('Allowed')).toBeInTheDocument()

    bridge.getScreenAccess.mockResolvedValue('denied')
    expect(await screen.findByText('Not allowed yet', {}, { timeout: 4000 })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Open System Settings' }))
    expect(bridge.openScreenSettings).toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Relaunch 2brn' }))
    expect(bridge.relaunchApp).toHaveBeenCalled()
  })

  it('skips the Screen Recording step off macOS', async () => {
    mockBridge({ ...mac, platform: 'linux' })
    renderSetup()
    expect(await screen.findByText(/step 1 of 5/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Get started' }))
    expect(await screen.findByText('Protect your screenshots with a password')).toBeInTheDocument()
  })

  it('on GNOME Wayland, installs the window-list extension and says a new login turns it on', async () => {
    const bridge = mockBridge({ ...mac, platform: 'linux', gnomeExtension: 'missing' })
    renderSetup()
    expect(await screen.findByText(/step 1 of 6/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Get started' }))
    expect(await screen.findByText('Let 2brn see which windows are open')).toBeInTheDocument()
    expect(screen.getByText('Not installed')).toBeInTheDocument()
    expect(screen.getByText(/log out and\s+back in/)).toBeInTheDocument()

    bridge.getGnomeExtension.mockResolvedValue('installed')
    fireEvent.click(screen.getByRole('button', { name: 'Install the extension' }))
    expect(await screen.findByText('Installed, on after you log in again')).toBeInTheDocument()
    expect(bridge.installGnomeExtension).toHaveBeenCalledTimes(1)
  })

  it('on GNOME Wayland, says why the extension could not be installed', async () => {
    const bridge = mockBridge({ ...mac, platform: 'linux', gnomeExtension: 'missing' })
    bridge.installGnomeExtension.mockResolvedValue({ ok: false, error: 'gsettings: not found' })
    renderSetup()
    fireEvent.click(await screen.findByRole('button', { name: 'Get started' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Install the extension' }))
    expect(await screen.findByText(/Couldn’t install the extension: gsettings: not found/)).toBeInTheDocument()
  })

  it('on GNOME Wayland, the extension step also says 2brn asks once to share the screen', async () => {
    mockBridge({ ...mac, platform: 'linux', gnomeExtension: 'active', wayland: true })
    renderSetup()
    expect(await screen.findByText(/step 1 of 6/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Get started' }))
    expect(await screen.findByText('Let 2brn see which windows are open')).toBeInTheDocument()
    expect(screen.getByText(/keep “Remember” \(or “Allow restore”\) ticked/)).toBeInTheDocument()
    expect(screen.queryByText('Share your screen with 2brn once')).not.toBeInTheDocument()
  })

  it('on other Wayland desktops, has a screen-sharing step', async () => {
    mockBridge({ ...mac, platform: 'linux', wayland: true })
    renderSetup()
    expect(await screen.findByText(/step 1 of 6/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Get started' }))
    expect(await screen.findByText('Share your screen with 2brn once')).toBeInTheDocument()
    expect(screen.getByText(/keep “Remember” \(or “Allow restore”\) ticked/)).toBeInTheDocument()
    expect(screen.getByText(/XDPW_PERSIST_MODE=permanent/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Protect your screenshots with a password')).toBeInTheDocument()
  })

  it('on GNOME Wayland, shows the extension as on once it answers', async () => {
    mockBridge({ ...mac, platform: 'linux', gnomeExtension: 'active' })
    renderSetup()
    fireEvent.click(await screen.findByRole('button', { name: 'Get started' }))
    expect(await screen.findByText('On')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Install/ })).not.toBeInTheDocument()
  })

  it('can be skipped from any step', async () => {
    mockBridge(mac)
    const onDone = renderSetup()
    fireEvent.click(await screen.findByRole('button', { name: 'Skip setup' }))
    expect(onDone).toHaveBeenCalledTimes(1)
  })

  it('the AI step can be left for later', async () => {
    mockBridge(mac)
    renderSetup()
    await goToAiStep()
    fireEvent.click(screen.getByRole('button', { name: 'Set this up later' }))
    expect(await screen.findByText('Start 2brn when you log in')).toBeInTheDocument()
    expect(api.updateSettings).not.toHaveBeenCalled()
  })

  it('Easiest: shows the data-flow notice before saving an OpenAI key', async () => {
    mockBridge(mac)
    renderSetup()
    await goToAiStep()
    fireEvent.click(screen.getByRole('button', { name: /Easiest/ }))
    fireEvent.change(screen.getByPlaceholderText('sk-…'), { target: { value: ' sk-test ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))

    expect(await screen.findByText(/what goes to OpenAI/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /privacy notice/ })).toHaveAttribute(
      'href', 'https://github.com/SasidharanGS/2brn/blob/main/PRIVACY.md')
    expect(api.updateSettings).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'I understand — save' }))
    await waitFor(() => expect(api.updateSettings).toHaveBeenCalledTimes(1))
    const body = (api.updateSettings as Mock).mock.calls[0][0]
    expect(body).toEqual({
      chat_provider: { type: 'openai', base_url: 'https://api.openai.com/v1', model: 'gpt-6-luna', api_key: 'sk-test' },
    })
    // Saving moves on to the next step.
    expect(await screen.findByText('Start 2brn when you log in')).toBeInTheDocument()
  })

  it('Easiest: going back from the notice saves nothing', async () => {
    mockBridge(mac)
    renderSetup()
    await goToAiStep()
    fireEvent.click(screen.getByRole('button', { name: /Easiest/ }))
    fireEvent.change(screen.getByPlaceholderText('sk-…'), { target: { value: 'sk-test' } })
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Go back' }))
    expect(screen.queryByText(/what goes to OpenAI/)).not.toBeInTheDocument()
    expect(api.updateSettings).not.toHaveBeenCalled()
  })

  it('Easiest: says what to install, and takes no key, when there is no secret store', async () => {
    ;(api.getSettings as Mock).mockResolvedValue({ ...unconfigured, secret_store_available: false })
    mockBridge({ ...mac, platform: 'linux' })
    renderSetup()
    fireEvent.click(await screen.findByRole('button', { name: 'Get started' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Not now' }))
    fireEvent.click(await screen.findByRole('button', { name: /Easiest/ }))
    expect(await screen.findByText(/No secret store is running/)).toBeInTheDocument()
    expect(screen.getByText('gnome-keyring')).toBeInTheDocument()
    expect(screen.getByPlaceholderText('sk-…')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled()
  })

  it('Private & free: guides installing Ollama when nothing is running', async () => {
    const bridge = mockBridge(mac)
    renderSetup()
    await goToAiStep()
    fireEvent.click(screen.getByRole('button', { name: /Private & free/ }))
    expect(await screen.findByRole('link', { name: 'ollama.com' })).toHaveAttribute('href', 'https://ollama.com/download')
    expect(screen.getByText(/reasonably powerful/, { selector: '.k-notice' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Check again' }))
    await waitFor(() => expect(bridge.detectLocalAI).toHaveBeenCalledTimes(2))
  })

  it('Private & free: downloads a model when Ollama has none, then saves it without a cloud notice', async () => {
    const bridge = mockBridge({ ...mac, detected: { ollama: ['nomic-embed-text:latest'], lmstudio: null } })
    renderSetup()
    await goToAiStep()
    fireEvent.click(screen.getByRole('button', { name: /Private & free/ }))
    expect(await screen.findByText('Ollama is running')).toBeInTheDocument()
    // A search model can't write, so it doesn't count.
    expect(screen.queryByRole('button', { name: 'Use Ollama' })).not.toBeInTheDocument()

    bridge.detectLocalAI.mockResolvedValue({ ollama: ['llama3.2:latest', 'nomic-embed-text:latest'], lmstudio: null })
    fireEvent.click(screen.getByRole('button', { name: /Download llama3.2/ }))
    await waitFor(() => expect(bridge.ollamaPull).toHaveBeenCalledWith('llama3.2'))
    fireEvent.click(await screen.findByRole('button', { name: 'Use Ollama' }))
    await waitFor(() => expect(api.updateSettings).toHaveBeenCalledWith({
      chat_provider: { type: 'openai_compatible', base_url: 'http://localhost:11434/v1', model: 'llama3.2:latest' },
    }))
    expect(screen.queryByText(/what goes to/)).not.toBeInTheDocument()
  })

  it('Private & free: uses whichever installed Ollama model is picked', async () => {
    mockBridge({ ...mac, detected: { ollama: ['llama3.2:latest', 'qwen3:14b', 'nomic-embed-text:latest'], lmstudio: null } })
    renderSetup()
    await goToAiStep()
    fireEvent.click(screen.getByRole('button', { name: /Private & free/ }))
    const select = await screen.findByRole('combobox')
    expect(within(select).getAllByRole('option').map(o => o.textContent)).toEqual(['llama3.2:latest', 'qwen3:14b'])
    fireEvent.change(select, { target: { value: 'qwen3:14b' } })
    fireEvent.click(screen.getByRole('button', { name: 'Use Ollama' }))
    await waitFor(() => expect(api.updateSettings).toHaveBeenCalledWith({
      chat_provider: { type: 'openai_compatible', base_url: 'http://localhost:11434/v1', model: 'qwen3:14b' },
    }))
  })

  it('Private & free: offers the models a running LM Studio serves', async () => {
    mockBridge({ ...mac, detected: { ollama: null, lmstudio: ['qwen-chat', 'text-embedding-nomic'] } })
    renderSetup()
    await goToAiStep()
    fireEvent.click(screen.getByRole('button', { name: /Private & free/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Use LM Studio' }))
    await waitFor(() => expect(api.updateSettings).toHaveBeenCalledWith({
      chat_provider: { type: 'openai_compatible', base_url: 'http://localhost:1234/v1', model: 'qwen-chat' },
    }))
  })

  it('Advanced: a cloud address needs the notice; a local one saves directly', async () => {
    mockBridge(mac)
    renderSetup()
    await goToAiStep()
    fireEvent.click(screen.getByRole('button', { name: /Advanced/ }))
    await screen.findByText('AI model')
    const chatUrl = document.getElementById('chat-url') as HTMLInputElement
    fireEvent.change(chatUrl, { target: { value: 'https://api.groq.com/openai/v1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByText(/what goes to api\.groq\.com/)).toBeInTheDocument()
    expect(api.updateSettings).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Go back' }))
    fireEvent.change(chatUrl, { target: { value: 'http://127.0.0.1:8080/v1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.updateSettings).toHaveBeenCalledTimes(1))
    expect((api.updateSettings as Mock).mock.calls[0][0].chat_provider.base_url).toBe('http://127.0.0.1:8080/v1')
  })

  it('tests the connection on the last step and finishes', async () => {
    mockBridge({ ...mac, platform: 'linux' })
    ;(api.testProvider as Mock).mockResolvedValue({
      ok: false, error: 'The API key was rejected. Check that it is correct and still active.',
    })
    const onDone = renderSetup()
    fireEvent.click(await screen.findByRole('button', { name: 'Get started' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Not now' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Set this up later' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Next' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Test connection' }))
    expect(await screen.findByText(/API key was rejected/)).toBeInTheDocument()
    ;(api.testProvider as Mock).mockResolvedValue({ ok: true, error: null })
    fireEvent.click(screen.getByRole('button', { name: 'Test again' }))
    expect(await screen.findByText('Working')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Skip setup' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Finish' }))
    expect(onDone).toHaveBeenCalledTimes(1)
  })
})

describe('Setup wizard: screenshot password', () => {
  it.each<Skin>(['modern', 'minimal'])('says plainly what it protects and that a lost password is lost, in %s skin', async skin => {
    mockBridge(mac)
    renderSetup(skin)
    await goToPasswordStep()
    expect(screen.getByText(/This is optional/)).toBeInTheDocument()
    expect(screen.getByText(/can’t be recovered/)).toBeInTheDocument()
    expect(screen.getByText(/password manager/)).toBeInTheDocument()
    expect(screen.getByText(/Only the screenshots are encrypted/)).toBeInTheDocument()
    expect(screen.getByText(/text 2brn reads from your screen and the summaries/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Turn on password' })).toBeDisabled()
  })

  it('turns it on with the same route as Settings, encrypting what was already captured, then moves on', async () => {
    mockBridge(mac)
    ;(api.setScreenshotPassword as Mock).mockResolvedValue({ ok: true, message: 'Screenshot encryption enabled' })
    renderSetup()
    await goToPasswordStep()
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'correct horse' } })
    fireEvent.change(screen.getByLabelText('Type it again'), { target: { value: 'correct horse' } })
    fireEvent.click(screen.getByRole('button', { name: 'Turn on password' }))

    await waitFor(() => expect(api.setScreenshotPassword).toHaveBeenCalledWith('correct horse', true))
    expect(await screen.findByText('Choose the AI 2brn uses')).toBeInTheDocument()
    // Coming back shows it's on, with no form to submit again.
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(await screen.findByText('Protect your screenshots with a password')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Next' })).toBeInTheDocument()
  })

  it('can be skipped, and the wizard still finishes', async () => {
    mockBridge({ ...mac, platform: 'linux' })
    const onDone = renderSetup()
    fireEvent.click(await screen.findByRole('button', { name: 'Get started' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Not now' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Set this up later' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Next' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Finish' }))
    expect(onDone).toHaveBeenCalledTimes(1)
    expect(api.setScreenshotPassword).not.toHaveBeenCalled()
  })

  it('shows a mismatch clearly and won’t turn it on', async () => {
    mockBridge(mac)
    renderSetup()
    await goToPasswordStep()
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'correct horse' } })
    fireEvent.change(screen.getByLabelText('Type it again'), { target: { value: 'correct hose' } })
    expect(screen.getByRole('alert')).toHaveTextContent('The passwords don’t match.')
    expect(screen.getByLabelText('Type it again')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('button', { name: 'Turn on password' })).toBeDisabled()

    fireEvent.change(screen.getByLabelText('Type it again'), { target: { value: 'correct horse' } })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Turn on password' })).toBeEnabled()
  })

  it('needs at least 8 characters', async () => {
    mockBridge(mac)
    renderSetup()
    await goToPasswordStep()
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'short' } })
    fireEvent.change(screen.getByLabelText('Type it again'), { target: { value: 'short' } })
    expect(screen.getByText('Use at least 8 characters.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Turn on password' })).toBeDisabled()
  })

  it('says why it can’t be turned on when there is no secret store, and lets you skip', async () => {
    ;(api.getSettings as Mock).mockResolvedValue({ ...unconfigured, secret_store_available: false })
    mockBridge({ ...mac, platform: 'linux' })
    renderSetup()
    fireEvent.click(await screen.findByRole('button', { name: 'Get started' }))
    expect(await screen.findByText(/No secret store is running/)).toBeInTheDocument()
    expect(screen.getByLabelText('Password')).toBeDisabled()
    expect(screen.getByLabelText('Type it again')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Turn on password' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Not now' }))
    expect(await screen.findByText('Choose the AI 2brn uses')).toBeInTheDocument()
    expect(api.setScreenshotPassword).not.toHaveBeenCalled()
  })

  it('says when it couldn’t be turned on, and stays on the step', async () => {
    mockBridge(mac)
    ;(api.setScreenshotPassword as Mock).mockRejectedValue(new Error('POST failed: 500'))
    renderSetup()
    await goToPasswordStep()
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'correct horse' } })
    fireEvent.change(screen.getByLabelText('Type it again'), { target: { value: 'correct horse' } })
    fireEvent.click(screen.getByRole('button', { name: 'Turn on password' }))
    expect(await screen.findByText(/Couldn’t turn it on/)).toBeInTheDocument()
    expect(screen.getByText('Protect your screenshots with a password')).toBeInTheDocument()
  })

  it('says it’s already on when setup is run again', async () => {
    ;(api.getSettings as Mock).mockResolvedValue({ ...unconfigured, screenshot_encryption_enabled: true })
    mockBridge(mac)
    renderSetup()
    await goToPasswordStep()
    expect(await screen.findByText(/already protected with a password/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
  })
})

describe('useFirstRun', () => {
  it('is needed on a fresh install: no chat provider and setup not done', async () => {
    const { result } = renderHook(() => useFirstRun(), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.needed).toBe(true))
  })

  it('is not needed once a chat provider is configured', async () => {
    ;(api.getSettings as Mock).mockResolvedValue({ ...unconfigured, chat_provider: { type: 'ollama', base_url: '', model: 'llama3.2' } })
    const { result } = renderHook(() => useFirstRun(), { wrapper: wrapper() })
    await waitFor(() => expect(api.getSettings).toHaveBeenCalled())
    await waitFor(() => expect(result.current.needed).toBe(false))
  })

  it('stays away after finishing or skipping, until localStorage is cleared', async () => {
    const { result, unmount } = renderHook(() => useFirstRun(), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.needed).toBe(true))
    act(() => result.current.finish())
    await waitFor(() => expect(result.current.needed).toBe(false))
    unmount()

    const again = renderHook(() => useFirstRun(), { wrapper: wrapper() })
    expect(again.result.current.needed).toBe(false)
    again.unmount()

    localStorage.clear() // what "Delete all my data" does
    const fresh = renderHook(() => useFirstRun(), { wrapper: wrapper() })
    await waitFor(() => expect(fresh.result.current.needed).toBe(true))
  })
})

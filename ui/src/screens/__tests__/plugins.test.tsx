import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { KitProvider } from '../../ui-kit'
import type { Skin } from '../../theme/ThemeContext'
import Plugins from '../Plugins'

vi.mock('../../api/client', () => ({
  api: {
    listPlugins: vi.fn(),
    listPluginRules: vi.fn().mockResolvedValue([]),
    listPluginTools: vi.fn().mockResolvedValue([]),
    getSettings: vi.fn().mockResolvedValue({ secret_store_available: true }),
  },
}))

import { api } from '../../api/client'

function renderPlugins(skin: Skin) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <KitProvider skin={skin}>
        <Plugins />
      </KitProvider>
    </QueryClientProvider>,
  )
}

describe('Plugins (unified screen)', () => {
  beforeEach(() => vi.clearAllMocks())

  it('does not claim there are none when the list could not be loaded', async () => {
    ;(api.listPlugins as Mock).mockRejectedValue(new Error('refused'))
    renderPlugins('modern')
    await waitFor(() => expect(api.listPlugins).toHaveBeenCalled())
    await new Promise(r => setTimeout(r, 50))
    expect(screen.getByText('Loading…')).toBeInTheDocument()
    expect(screen.queryByText(/No plugins/)).not.toBeInTheDocument()
  })

  it.each<Skin>(['modern', 'minimal'])('shows the empty state + add action (%s)', async skin => {
    ;(api.listPlugins as Mock).mockResolvedValue([])
    renderPlugins(skin)
    expect(await screen.findByText(/Plugins extend 2brn with MCP servers/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^add$/i })).toBeInTheDocument()
  })

  it('auto-selects the first plugin and shows its detail + Rules', async () => {
    ;(api.listPlugins as Mock).mockResolvedValue([
      { id: 1, name: 'joplin', command: 'node', args: ['x.js'], env_keys: [], enabled: true, last_health_ok: true, last_health_error: null },
    ])
    renderPlugins('modern')
    // Name appears in the list and the detail header.
    expect((await screen.findAllByText('joplin')).length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText('healthy')).toBeInTheDocument()
    expect(screen.getByText('Rules')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /new rule/i })).toBeInTheDocument()
  })

  it.each([
    [true, false],
    [false, true],
  ])('new plugin form with secret store %s: env field disabled %s', async (available, disabled) => {
    ;(api.listPlugins as Mock).mockResolvedValue([])
    ;(api.getSettings as Mock).mockResolvedValue({ secret_store_available: available })
    renderPlugins('modern')
    fireEvent.click(await screen.findByRole('button', { name: /^add$/i }))
    const env = await screen.findByRole('textbox', { name: /environment variables/i })
    if (disabled) {
      expect(await screen.findByText(/no secret store is running/i)).toBeInTheDocument()
      expect(env).toBeDisabled()
    } else {
      expect(env).toBeEnabled()
      expect(screen.queryByText(/no secret store is running/i)).not.toBeInTheDocument()
    }
  })
})

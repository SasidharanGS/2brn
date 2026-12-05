import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const electron = vi.hoisted(() => ({
  handlers: new Map<string, (...args: unknown[]) => unknown>(),
  openExternal: vi.fn(() => Promise.resolve()),
}))

vi.mock('electron', () => ({
  app: { relaunch: vi.fn(), exit: vi.fn() },
  ipcMain: { handle: (channel: string, fn: (...args: unknown[]) => unknown) => electron.handlers.set(channel, fn) },
  shell: { openExternal: electron.openExternal },
  systemPreferences: { getMediaAccessStatus: () => 'denied' },
}))

import { installSetup } from './setup'

const realPlatform = process.platform
const setPlatform = (value: string) => Object.defineProperty(process, 'platform', { value })

describe('open-screen-settings', () => {
  beforeEach(() => {
    electron.handlers.clear()
    electron.openExternal.mockClear()
    installSetup(() => Promise.resolve())
  })
  afterEach(() => setPlatform(realPlatform))

  it('opens the Screen Recording pane on macOS', async () => {
    setPlatform('darwin')
    await electron.handlers.get('open-screen-settings')!()
    expect(electron.openExternal).toHaveBeenCalledWith(expect.stringMatching(/^x-apple\.systempreferences:/))
  })

  it.each(['win32', 'linux'])('opens nothing on %s', async platform => {
    setPlatform(platform)
    await electron.handlers.get('open-screen-settings')!()
    expect(electron.openExternal).not.toHaveBeenCalled()
  })
})

describe('get-screen-access', () => {
  beforeEach(() => {
    electron.handlers.clear()
    installSetup(() => Promise.resolve())
  })
  afterEach(() => setPlatform(realPlatform))

  it('has no permission to report off macOS', () => {
    setPlatform('linux')
    expect(electron.handlers.get('get-screen-access')!()).toBeNull()
  })
})

describe('get-wayland', () => {
  beforeEach(() => {
    electron.handlers.clear()
    installSetup(() => Promise.resolve())
  })
  afterEach(() => vi.unstubAllEnvs())

  it.each([
    [{ XDG_SESSION_TYPE: 'wayland', WAYLAND_DISPLAY: '' }, true],
    [{ XDG_SESSION_TYPE: 'x11', WAYLAND_DISPLAY: 'wayland-0' }, true],
    [{ XDG_SESSION_TYPE: 'x11', WAYLAND_DISPLAY: '' }, false],
  ])('says whether this is a Wayland session (%o)', (env, expected) => {
    for (const [name, value] of Object.entries(env)) vi.stubEnv(name, value)
    expect(electron.handlers.get('get-wayland')!()).toBe(expected)
  })
})

describe('get-gnome-extension', () => {
  beforeEach(() => {
    electron.handlers.clear()
    installSetup(() => Promise.resolve())
  })
  afterEach(() => vi.unstubAllEnvs())

  it('is null off GNOME Wayland, where no extension is needed', () => {
    vi.stubEnv('XDG_SESSION_TYPE', 'x11')
    vi.stubEnv('XDG_CURRENT_DESKTOP', 'ubuntu:GNOME')
    expect(electron.handlers.get('get-gnome-extension')!()).toBeNull()
  })
})

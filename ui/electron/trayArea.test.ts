import { beforeEach, describe, expect, it, vi } from 'vitest'

type Callback = (error: Error | null, stdout: string) => void
const execFile = vi.hoisted(() => vi.fn())
vi.mock('child_process', () => ({ execFile }))

import { hasTrayArea } from './trayArea'

/** Answer the gdbus call with `stdout`, or fail it with `error`. */
function gdbusAnswers(stdout: string, error: Error | null = null) {
  execFile.mockImplementation((_cmd: string, _args: string[], _opts: object, cb: Callback) => cb(error, stdout))
}

beforeEach(() => { execFile.mockReset() })

describe('hasTrayArea', () => {
  it.each(['darwin', 'win32'] as const)('is always true on %s, without asking D-Bus', async platform => {
    expect(await hasTrayArea(platform)).toBe(true)
    expect(execFile).not.toHaveBeenCalled()
  })

  it('asks the session bus whether a StatusNotifierWatcher is running', async () => {
    gdbusAnswers('(true,)\n')
    expect(await hasTrayArea('linux')).toBe(true)
    const [cmd, args] = execFile.mock.calls[0]
    expect(cmd).toBe('gdbus')
    expect(args).toContain('--session')
    expect(args.at(-1)).toBe('org.kde.StatusNotifierWatcher')
  })

  it('is false when no tray host owns the watcher name (e.g. plain GNOME)', async () => {
    gdbusAnswers('(false,)\n')
    expect(await hasTrayArea('linux')).toBe(false)
  })

  it('is false when it cannot tell (no gdbus, no session bus, timeout)', async () => {
    gdbusAnswers('', Object.assign(new Error('spawn gdbus ENOENT'), { code: 'ENOENT' }))
    expect(await hasTrayArea('linux')).toBe(false)
  })
})

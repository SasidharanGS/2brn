import { EventEmitter } from 'events'
import * as fs from 'fs'
import * as path from 'path'
import { spawn } from 'child_process'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Daemon, withToolFolders } from './daemon'

vi.mock('child_process', () => ({ spawn: vi.fn() }))

function fakeChild() {
  const child = Object.assign(new EventEmitter(), {
    pid: 1 as number | undefined, // undefined when it couldn't be started
    exitCode: null as number | null,
    signalCode: null as NodeJS.Signals | null,
    stdout: new EventEmitter(),
    stderr: new EventEmitter(),
    kill: vi.fn(() => true),
    exit(code: number) {
      child.exitCode = code
      child.emit('exit', code, null)
    },
  })
  return child
}

let children: ReturnType<typeof fakeChild>[]
const showError = vi.fn()
const requestShutdown = vi.fn(async () => true)
let daemon: Daemon

const last = () => children[children.length - 1]

beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  children = []
  vi.mocked(spawn).mockImplementation((() => {
    children.push(fakeChild())
    return last()
  }) as unknown as typeof spawn)
  daemon = new Daemon({
    command: () => ({ cmd: 'python', args: [], cwd: '/', env: {} }),
    requestShutdown, showError, log: vi.fn(), logFile: '/home/me/.2brn/daemon.log',
  })
})

afterEach(() => { vi.useRealTimers() })

/** Let the daemon die, restart and die again until the restarts run out. */
async function useUpRestarts(die: () => void) {
  daemon.start()
  for (let i = 0; i < 5; i++) {
    die()
    await vi.advanceTimersByTimeAsync(5 * 60_000)
  }
  expect(children).toHaveLength(6)
  expect(showError).not.toHaveBeenCalled()
  die()
}

describe('Daemon', () => {
  it('is restarted after a delay when it dies', async () => {
    daemon.start()
    last().exit(1)
    await vi.advanceTimersByTimeAsync(9_999)
    expect(children).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(children).toHaveLength(2)
  })

  it('is started once when it is restarted by hand while a retry is pending', async () => {
    daemon.start()
    last().exit(1)
    expect(daemon.owned).toBe(true) // so Settings still offers Restart
    await daemon.restart()
    expect(children).toHaveLength(2)
    await vi.advanceTimersByTimeAsync(10 * 60_000)
    expect(children).toHaveLength(2)
  })

  it('is not started again while it runs', () => {
    daemon.start()
    daemon.start()
    expect(children).toHaveLength(1)
  })

  it('is restarted only once the old process has gone, and only once if asked twice', async () => {
    daemon.start()
    const restarted = Promise.all([daemon.restart(), daemon.restart()])
    await vi.advanceTimersByTimeAsync(5_000)
    expect(requestShutdown).toHaveBeenCalledTimes(1)
    expect(children).toHaveLength(1)
    last().exit(0)
    await restarted
    expect(children).toHaveLength(2)
    last().exit(1) // the new one is looked after like the first
    await vi.advanceTimersByTimeAsync(10_000)
    expect(children).toHaveLength(3)
  })

  it('stays stopped when stopped', async () => {
    daemon.start()
    const stopped = daemon.stop()
    last().exit(0)
    await stopped
    expect(daemon.running).toBe(false)
    await vi.advanceTimersByTimeAsync(10 * 60_000)
    expect(children).toHaveLength(1)
  })

  it('stays stopped when stopped while a retry is pending', async () => {
    daemon.start()
    last().exit(1)
    await daemon.stop()
    await vi.advanceTimersByTimeAsync(10 * 60_000)
    expect(children).toHaveLength(1)
  })

  it('says so once when the restarts run out, with the exit code, the log and what it printed', async () => {
    await useUpRestarts(() => {
      last().stderr.emit('data', Buffer.from("ModuleNotFoundError: No module named 'x'\n"))
      last().exit(1)
    })
    await vi.advanceTimersByTimeAsync(60 * 60_000)
    expect(showError).toHaveBeenCalledTimes(1)
    const message = showError.mock.calls[0][1]
    expect(message).toContain('exit code 1')
    expect(message).toContain('/home/me/.2brn/daemon.log')
    expect(message).toContain("No module named 'x'")

    await daemon.restart() // still works
    expect(children).toHaveLength(7)
  })

  it('gets the full number of restarts again once it has answered', async () => {
    daemon.start()
    for (let i = 0; i < 10; i++) {
      daemon.healthy()
      last().exit(1)
      await vi.advanceTimersByTimeAsync(10_000)
    }
    expect(children).toHaveLength(11)
    expect(showError).not.toHaveBeenCalled()
  })

  it('is retried, then reported, when the process cannot be started', async () => {
    vi.mocked(spawn).mockImplementation((() => {
      const child = fakeChild()
      child.pid = undefined
      children.push(child)
      return child
    }) as unknown as typeof spawn)
    await useUpRestarts(() => last().emit('error', new Error('spawn python ENOENT')))
    expect(showError.mock.calls[0][1]).toContain('spawn python ENOENT')
    await daemon.stop() // nothing to wait for
  })

  it('survives an error from a running process', () => {
    daemon.start()
    last().emit('error', new Error('kill EPERM'))
    expect(daemon.running).toBe(true)
  })

  it('is not retried when the database is from a newer 2brn', async () => {
    daemon.start()
    last().exit(78)
    await vi.advanceTimersByTimeAsync(10 * 60_000)
    expect(children).toHaveLength(1)
    expect(showError).toHaveBeenCalledWith('2brn is out of date', expect.any(String))
  })
})

describe('withToolFolders', () => {
  it('adds the same folders as the LaunchAgent, after the ones already there', () => {
    const plist = fs.readFileSync(path.join(__dirname, '../../daemon/com.2brn.daemon.plist'), 'utf-8')
    expect(plist).toContain(`<string>${withToolFolders({}, 'darwin').PATH}</string>`)
    expect(withToolFolders({ PATH: '/me/bin:/usr/bin', HOME: '/me' }, 'linux')).toEqual({
      PATH: '/me/bin:/usr/bin:/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/bin:/usr/sbin:/sbin',
      HOME: '/me',
    })
  })

  it('leaves Windows alone', () => {
    expect(withToolFolders({ Path: 'C:\\Windows' }, 'win32')).toEqual({ Path: 'C:\\Windows' })
  })
})

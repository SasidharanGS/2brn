import { EventEmitter } from 'events'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { stopGracefully } from './stopProcess'

/** A child process that exits when told to, or when killed. */
function fakeChild() {
  const child = Object.assign(new EventEmitter(), {
    exitCode: null as number | null,
    signalCode: null as NodeJS.Signals | null,
    kill: vi.fn((signal: NodeJS.Signals) => { child.exit(null, signal); return true }),
    exit(code: number | null, signal: NodeJS.Signals | null = null) {
      child.exitCode = code
      child.signalCode = signal
      child.emit('exit', code, signal)
    },
  })
  return child
}

afterEach(() => { vi.useRealTimers() })

describe('stopGracefully', () => {
  it('asks the child to stop and waits for it to exit, without killing it', async () => {
    const child = fakeChild()
    const onKill = vi.fn()
    const stopped = stopGracefully(child, async () => { setTimeout(() => child.exit(0), 10); return true }, 10_000, onKill)
    await stopped
    expect(child.exitCode).toBe(0)
    expect(child.kill).not.toHaveBeenCalled()
    expect(onKill).not.toHaveBeenCalled()
  })

  it('kills the child if it refuses to stop', async () => {
    const child = fakeChild()
    const onKill = vi.fn()
    await stopGracefully(child, async () => false, 10_000, onKill)
    expect(child.kill).toHaveBeenCalledWith('SIGKILL')
    expect(onKill).toHaveBeenCalledWith('it refused to stop')
  })

  it('kills the child if it has not exited in time', async () => {
    vi.useFakeTimers()
    const child = fakeChild()
    const onKill = vi.fn()
    const stopped = stopGracefully(child, async () => true, 10_000, onKill)
    await vi.advanceTimersByTimeAsync(9_999)
    expect(child.kill).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    await stopped
    expect(child.kill).toHaveBeenCalledWith('SIGKILL')
    expect(onKill).toHaveBeenCalledWith('still running after 10s')
  })

  it('does nothing for a child that has already exited', async () => {
    const child = fakeChild()
    child.exit(1)
    const askToStop = vi.fn(async () => true)
    await stopGracefully(child, askToStop, 10_000, vi.fn())
    expect(askToStop).not.toHaveBeenCalled()
    expect(child.kill).not.toHaveBeenCalled()
  })
})

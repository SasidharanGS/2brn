// Stopping a child process so that its own shutdown code runs, on every OS. Plain
// logic over a ChildProcess (no Electron imports), so it's unit-testable.

/** The parts of a ChildProcess this uses. */
interface Child {
  exitCode: number | null
  signalCode: NodeJS.Signals | null
  kill(signal: NodeJS.Signals): boolean
  once(event: 'exit', listener: () => void): unknown
}

const hasExited = (child: Child) => child.exitCode !== null || child.signalCode !== null

/** Ask `child` to stop with `askToStop` (which resolves to whether it agreed) and wait
 *  for it to exit. A signal won't do: on Windows, child.kill() ends a process at once,
 *  without running its shutdown code. The child is killed only if it refuses, or hasn't
 *  exited within `timeoutMs`; `onKill` is told why. */
export function stopGracefully(
  child: Child,
  askToStop: () => Promise<boolean>,
  timeoutMs: number,
  onKill: (why: string) => void,
): Promise<void> {
  if (hasExited(child)) return Promise.resolve()
  return new Promise((resolve) => {
    const kill = (why: string) => {
      clearTimeout(timer)
      onKill(why)
      child.kill('SIGKILL')
    }
    const timer = setTimeout(() => kill(`still running after ${timeoutMs / 1000}s`), timeoutMs)
    child.once('exit', () => { clearTimeout(timer); resolve() })
    void askToStop().then((agreed) => {
      if (!agreed && !hasExited(child)) kill('it refused to stop')
    })
  })
}

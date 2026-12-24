// The daemon process this app starts: running it, restarting it when it dies, and
// stopping it. No Electron imports, so it's unit-testable; main.ts supplies the rest.
import { spawn, type ChildProcess } from 'child_process'
import { stopGracefully } from './stopProcess'

const MAX_RESTARTS = 5
// Must match NEWER_DATABASE_EXIT_CODE in daemon/src/brn_daemon/shutdown.py.
const NEWER_DATABASE_EXIT_CODE = 78
// How long a stopping daemon gets to run its shutdown code before it's killed.
const STOP_TIMEOUT_MS = 10_000
const STDERR_TAIL_LENGTH = 800

const TOOL_FOLDERS = ['/opt/homebrew/bin', '/opt/homebrew/sbin', '/usr/local/bin', '/usr/bin', '/bin', '/usr/sbin', '/sbin']

/** `env` with the folders where node, npx and uvx are usually installed added to PATH, so
 *  plugins that need them start: an app opened from Finder or a Linux menu gets a short
 *  PATH. Same folders as daemon/com.2brn.daemon.plist. Windows apps get the full PATH. */
export function withToolFolders(env: NodeJS.ProcessEnv, platform: NodeJS.Platform): NodeJS.ProcessEnv {
  if (platform === 'win32') return env
  const folders = (env.PATH ?? '').split(':').filter(Boolean)
  return { ...env, PATH: [...new Set([...folders, ...TOOL_FOLDERS])].join(':') }
}

interface DaemonDeps {
  /** What to run, or null if it's missing (the user has then been told). */
  command: () => { cmd: string; args: string[]; cwd: string; env: NodeJS.ProcessEnv } | null
  /** Ask the running daemon to stop; resolves to whether it agreed. */
  requestShutdown: () => Promise<boolean>
  showError: (title: string, message: string) => void
  log: (level: 'info' | 'warn' | 'error', message: string) => void
  /** Where the daemon writes its log, for the user to look at. */
  logFile: string
}

export class Daemon {
  /** Whether this app runs the daemon, also while it's down: false if it was started outside. */
  owned = false
  private child: ChildProcess | null = null
  private stopping: Promise<void> | null = null
  private restarts = 0
  private restartTimer: ReturnType<typeof setTimeout> | undefined
  // The end of what the daemon printed: why it failed before its log file was open.
  private stderrTail = ''

  constructor(private readonly deps: DaemonDeps) {}

  get running(): boolean {
    return this.child !== null
  }

  /** Start the daemon, unless it's already running. */
  start(): void {
    clearTimeout(this.restartTimer)
    if (this.child) return
    const command = this.deps.command()
    if (!command) return
    const { cmd, args, cwd, env } = command
    this.deps.log('info', `spawning: ${cmd} ${args.join(' ')} (cwd: ${cwd})`)
    const child = spawn(cmd, args, { cwd, env, stdio: ['ignore', 'pipe', 'pipe'] })
    this.child = child
    this.owned = true
    this.stopping = null

    child.stdout?.on('data', (data: Buffer) => this.deps.log('info', data.toString().trim()))
    child.stderr?.on('data', (data: Buffer) => {
      this.stderrTail = (this.stderrTail + data.toString()).slice(-STDERR_TAIL_LENGTH)
      this.deps.log('error', data.toString().trim())
    })
    child.on('exit', (code, signal) => this.ended(child, code, code === null ? `signal ${signal}` : `exit code ${code}`))
    child.on('error', (err) => {
      this.deps.log('error', `daemon process: ${err.message}`)
      // No pid: it never started, so there's no 'exit' to wait for.
      if (child.pid === undefined) this.ended(child, null, err.message)
    })
  }

  private ended(child: ChildProcess, code: number | null, reason: string): void {
    if (this.child !== child) return
    this.child = null
    this.deps.log('info', `daemon ended: ${reason}`)
    if (this.stopping) return
    if (code === NEWER_DATABASE_EXIT_CODE) {
      this.deps.showError(
        '2brn is out of date',
        'Your 2brn data was last used by a newer version of 2brn, so this one can’t open it. ' +
        'Nothing was changed. Download the latest 2brn from ' +
        'https://github.com/SasidharanGS/2brn/releases and install it over this one.',
      )
      return
    }
    if (this.restarts < MAX_RESTARTS) {
      // Back off (10s, 20s, 40s, … capped at 5 min) so a transient failure (e.g. the
      // port still held by a daemon that's shutting down) gets retried for several
      // minutes instead of burning the budget in under a minute.
      const delay = Math.min(10_000 * 2 ** this.restarts, 5 * 60_000)
      this.restarts++
      this.deps.log('info', `restarting in ${delay / 1000}s (attempt ${this.restarts}/${MAX_RESTARTS})`)
      this.restartTimer = setTimeout(() => this.start(), delay)
      return
    }
    this.deps.showError(
      '2brn has stopped recording',
      `Its background service keeps stopping (${reason}), and restarting it ${MAX_RESTARTS} times didn’t help. ` +
      'To try again, use Settings → Restart daemon.\n\n' +
      `Its log: ${this.deps.logFile}` +
      (this.stderrTail.trim() && `\n\n${this.stderrTail.trim()}`),
    )
  }

  /** The daemon answers: if it dies later, it gets the full number of restarts again. */
  healthy(): void {
    this.restarts = 0
    this.stderrTail = ''
  }

  /** Stop the daemon this app started (no-op if it runs outside the app) and wait until
   *  it has gone. It's asked over POST /shutdown, so its shutdown code runs on every OS,
   *  and killed only if it refuses or takes longer than STOP_TIMEOUT_MS. */
  async stop(): Promise<void> {
    clearTimeout(this.restartTimer)
    if (!this.child) return
    // Asked once: a daemon that's already stopping no longer answers, which would look
    // like a refusal and get it killed.
    this.stopping ??= stopGracefully(this.child, this.deps.requestShutdown, STOP_TIMEOUT_MS,
      why => this.deps.log('warn', `killing the daemon: ${why}`))
    await this.stopping
  }

  async restart(): Promise<void> {
    await this.stop()
    this.restarts = 0
    this.start()
  }

  kill(): void {
    this.child?.kill()
  }
}

import { app, BrowserWindow, dialog, ipcMain, nativeTheme, session, shell } from 'electron'
import { spawn, ChildProcess } from 'child_process'
import * as fs from 'fs'
import * as path from 'path'
import * as http from 'http'
import * as os from 'os'

const DAEMON_PORT = 7842
const DAEMON_HOST = '127.0.0.1'

function log(level: 'info' | 'warn' | 'error', msg: string): void {
  const ts = new Date().toISOString().substring(11, 23)
  const prefix = `[${ts}] [2brn]`
  if (level === 'error') console.error(prefix, msg)
  else if (level === 'warn') console.warn(prefix, msg)
  else console.log(prefix, msg)
}
let daemon: ChildProcess | null = null
let mainWindow: BrowserWindow | null = null
let daemonRestartAttempts = 0
const MAX_DAEMON_RESTARTS = 5
let healthPollTimer: ReturnType<typeof setInterval> | null = null

function isDev(): boolean {
  return !app.isPackaged
}

/** The daemon's data directory: $BRN_HOME, or ~/.2brn. */
function brnHome(): string {
  return process.env.BRN_HOME || path.join(os.homedir(), '.2brn')
}

function readApiToken(): string {
  // The daemon writes a 0600 token file in ~/.2brn (or $BRN_HOME). The renderer
  // can't read files, so the main process reads it and exposes it over IPC.
  try {
    return fs.readFileSync(path.join(brnHome(), 'api_token'), 'utf-8').trim()
  } catch {
    return ''
  }
}

function resolveReal(p: string): string | null {
  // Electron on macOS cannot spawn symlinks — must use the fully resolved real path
  try {
    if (fs.existsSync(p)) return fs.realpathSync(p)
  } catch {}
  return null
}

function getDaemonCwd(): string {
  if (isDev()) {
    // In dev: main.ts is at ui/electron/main.ts
    // __dirname after build = ui/dist/electron/
    // repo root is 3 levels up from dist/electron/
    // daemon dir = <repo_root>/daemon
    const repoRoot = path.resolve(__dirname, '..', '..', '..')
    const candidate = path.join(repoRoot, 'daemon')
    if (fs.existsSync(candidate)) return candidate
    // Fallback: try 2 levels up (in case dist layout differs)
    const candidate2 = path.resolve(__dirname, '..', '..', 'daemon')
    if (fs.existsSync(candidate2)) return candidate2
    // Last fallback: relative to app path
    return path.join(app.getAppPath(), '..', 'daemon')
  }
  return path.join(process.resourcesPath, 'daemon')
}

function buildPythonPath(daemonCwd: string): string {
  // brn_daemon uses src-layout installed via .pth file — we must include both
  // the src/ directory (where brn_daemon package lives) and the venv site-packages
  // (where all dependencies live). The .pth file only activates with a proper venv
  // activation, so we set PYTHONPATH manually instead.
  const sitePackages = path.join(daemonCwd, '.venv', 'lib')
  // Find the versioned python dir (e.g. python3.14) inside lib/
  let versionedLib = ''
  try {
    const entries = fs.readdirSync(sitePackages)
    const pyDir = entries.find(e => e.startsWith('python'))
    if (pyDir) versionedLib = path.join(sitePackages, pyDir, 'site-packages')
  } catch {}
  const src = path.join(daemonCwd, 'src')
  return [src, versionedLib].filter(Boolean).join(path.delimiter)
}

// Run the daemon through its own entry point (the same one the launchd agent uses) rather
// than `uvicorn … --host 127.0.0.1`, so the daemon decides its bind address from config:
// loopback by default, 0.0.0.0 when the user has enabled LAN access for a paired phone.
// The port (7842) is fixed in brn_daemon.main and matches DAEMON_PORT above.
const DAEMON_ENTRY_ARGS = ['-m', 'brn_daemon.main']

function resolvePython(daemonCwd: string): { cmd: string; args: string[]; extraEnv: Record<string, string> } | null {
  log('info', `daemonCwd = ${daemonCwd}`)

  // Prefer .venv Python — resolve symlinks since Electron cannot spawn symlinks on macOS
  const venvPython = resolveReal(path.join(daemonCwd, '.venv', 'bin', 'python3'))
    ?? resolveReal(path.join(daemonCwd, '.venv', 'bin', 'python'))
  if (venvPython) {
    const pythonPath = buildPythonPath(daemonCwd)
    log('info', `using venv python: ${venvPython}`)
    log('info', `PYTHONPATH: ${pythonPath}`)
    return { cmd: venvPython, args: DAEMON_ENTRY_ARGS, extraEnv: { PYTHONPATH: pythonPath } }
  }

  log('info', `.venv not found at ${daemonCwd}/.venv, trying uv fallback`)

  // Fallback: uv (also needs symlink resolution). GUI apps get a minimal PATH, so check
  // the usual install locations first, then whatever PATH we do have.
  const uvCandidates = [
    `${process.env.HOME}/.local/bin/uv`,  // official installer default
    '/opt/homebrew/bin/uv',
    '/usr/local/bin/uv',
    `${process.env.HOME}/.cargo/bin/uv`,
    ...(process.env.PATH ?? '').split(path.delimiter).filter(Boolean).map(dir => path.join(dir, 'uv')),
  ]
  for (const uvPath of uvCandidates) {
    const real = resolveReal(uvPath)
    if (real) {
      log('info', `using uv: ${real}`)
      if (!isDev()) {
        // Packaged app: the bundle ships daemon/src + pyproject.toml + uv.lock but no venv
        // (a venv's absolute symlinks break code signing and tie the app to the build
        // machine). Build the environment under ~/.2brn instead — never inside the
        // signed, possibly read-only app bundle:
        //  --frozen          use the bundled uv.lock as-is (never rewrite it)
        //  --no-dev          runtime dependencies only
        //  --no-editable     install brn_daemon itself as a regular package in that venv
        //                    (the wheel is built in a temp dir; nothing is written to the bundle)
        //  --managed-python  uv's own CPython, so a Homebrew upgrade can't break it
        // The first launch downloads the dependencies, so it can take a few minutes.
        const venvDir = path.join(brnHome(), 'daemon-venv')
        log('info', `packaged daemon environment: ${venvDir}`)
        return {
          cmd: real,
          // --reinstall-package: the bundled source changes between app versions while the
          // package version may not, so rebuild brn-daemon each launch (a few seconds)
          // instead of trusting uv's version-based cache and running stale code.
          args: [
            'run', '--frozen', '--no-dev', '--no-editable', '--reinstall-package', 'brn-daemon',
            '--managed-python', '--python', '3.12', 'python', ...DAEMON_ENTRY_ARGS,
          ],
          extraEnv: { UV_PROJECT_ENVIRONMENT: venvDir },
        }
      }
      return { cmd: real, args: ['run', 'python', ...DAEMON_ENTRY_ARGS], extraEnv: {} }
    }
  }

  log('error', 'could not find python or uv — spawn will fail')
  if (!isDev()) return null  // a bare python3 has none of the daemon's dependencies
  return { cmd: 'python3', args: DAEMON_ENTRY_ARGS, extraEnv: {} }
}

function probeDaemon(): Promise<boolean> {
  return new Promise((resolve) => {
    const req = http.get(
      { hostname: DAEMON_HOST, port: DAEMON_PORT, path: '/status', timeout: 2000 },
      (res) => { resolve(res.statusCode === 200); res.resume() }
    )
    req.on('error', () => resolve(false))
    req.on('timeout', () => { req.destroy(); resolve(false) })
    req.end()
  })
}

function startDaemon(): void {
  const daemonCwd = getDaemonCwd()
  const resolved = resolvePython(daemonCwd)
  if (!resolved) {
    // Packaged app with no uv: spawning anything would just crash-loop. Say what to do.
    dialog.showErrorBox(
      '2brn can’t start its background service',
      'The 2brn app needs uv (https://docs.astral.sh/uv/) to set up its background service. ' +
      'Install uv, or start the daemon yourself (see the README), then reopen 2brn.',
    )
    return
  }
  const { cmd, args: daemonArgs, extraEnv } = resolved
  log('info', `spawning: ${cmd} ${daemonArgs.join(' ')} (cwd: ${daemonCwd})`)

  daemon = spawn(cmd, daemonArgs, {
    cwd: daemonCwd,
    env: { ...process.env, ...extraEnv },
    stdio: ['ignore', 'pipe', 'pipe'],
  })

  daemon.stdout?.on('data', (data: Buffer) => {
    log('info', data.toString().trim())
  })

  daemon.stderr?.on('data', (data: Buffer) => {
    log('error', data.toString().trim())
  })

  daemon.on('exit', (code) => {
    log('info', `exited with code ${code}`)
    if (daemonRestartAttempts < MAX_DAEMON_RESTARTS) {
      // Back off (10s, 20s, 40s, … capped at 5 min) so a transient failure — e.g. the
      // packaged first launch failing to download dependencies while offline — gets
      // retried for several minutes instead of burning the budget in under a minute.
      const delay = Math.min(10_000 * 2 ** daemonRestartAttempts, 5 * 60_000)
      daemonRestartAttempts++
      log('info', `restarting in ${delay / 1000}s (attempt ${daemonRestartAttempts}/${MAX_DAEMON_RESTARTS})`)
      setTimeout(startDaemon, delay)
    } else {
      log('error', 'daemon exited and exceeded the restart budget — leaving it down')
    }
  })
}

function pollDaemonHealth(): void {
  // The renderer shows daemon status from its own /status poll (react-query); the
  // only thing the main process needs from health is to refresh the auto-restart
  // budget so a daemon that's been healthy for a while gets a fresh 3 attempts if
  // it later crashes (see daemon.on('exit')).
  healthPollTimer = setInterval(() => {
    if (!mainWindow || mainWindow.isDestroyed()) return
    const req = http.get(
      { hostname: DAEMON_HOST, port: DAEMON_PORT, path: '/status', timeout: 3000 },
      (res) => {
        if (res.statusCode === 200) daemonRestartAttempts = 0
        res.resume() // consume response to free the socket
      }
    )
    req.on('error', () => { /* the exit handler owns restarts; nothing to do here */ })
    req.end()
  }, 5000)
}

function applyContentSecurityPolicy(): void {
  // Lock down what the renderer may load/connect to. Prod is strict — only
  // same-origin assets, and network connections only to the local daemon (no
  // external script/font/connect at all, so a malicious string rendered by
  // react-markdown can't exfiltrate or pull remote code). Dev relaxes script +
  // connect for Vite's HMR (inline/eval + the dev-server websocket).
  const daemon = `http://${DAEMON_HOST}:${DAEMON_PORT}`
  const policy = (isDev()
    ? [
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline' 'unsafe-eval'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        `connect-src 'self' ${daemon} http://localhost:5173 ws://localhost:5173`,
      ]
    : [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        `connect-src 'self' ${daemon}`,
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'none'",
      ]
  ).join('; ')

  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    callback({
      responseHeaders: { ...details.responseHeaders, 'Content-Security-Policy': [policy] },
    })
  })
}

function createWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1200,
    height: 800,
    minWidth: 900,
    minHeight: 600,
    titleBarStyle: process.platform === 'darwin' ? 'hiddenInset' : 'default',
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#0e0e12' : '#f8f7f4',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })

  mainWindow.on('closed', () => {
    mainWindow = null
  })

  // LLM/note text is rendered via react-markdown, so never let a link navigate
  // the app frame or open an in-app popup. External links go to the system browser.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) void shell.openExternal(url)
    return { action: 'deny' }
  })
  mainWindow.webContents.on('will-navigate', (event, url) => {
    const devUrl = process.env.VITE_DEV_SERVER_URL ?? 'http://localhost:5173'
    if (url.startsWith('file://') || (isDev() && url.startsWith(devUrl))) return
    event.preventDefault()
    if (/^https?:\/\//i.test(url)) void shell.openExternal(url)
  })

  if (isDev()) {
    mainWindow.loadURL(process.env.VITE_DEV_SERVER_URL ?? 'http://localhost:5173')
    mainWindow.webContents.openDevTools()
  } else {
    mainWindow.loadFile(path.join(__dirname, '../index.html'))
  }
}

ipcMain.handle('get-daemon-port', () => DAEMON_PORT)
ipcMain.handle('get-api-token', () => readApiToken())
ipcMain.handle('get-platform', () => process.platform)
ipcMain.handle('get-theme', () => nativeTheme.shouldUseDarkColors ? 'dark' : 'light')

ipcMain.handle('daemon-owned', () => daemon !== null)

ipcMain.handle('restart-daemon', () => {
  if (!daemon) return { ok: false, reason: 'not-owned' }
  daemon.removeAllListeners('exit')
  daemon.once('exit', () => {
    daemonRestartAttempts = 0
    startDaemon()
  })
  daemon.kill('SIGTERM')
  daemon = null
  return { ok: true }
})

nativeTheme.on('updated', () => {
  mainWindow?.webContents.send('theme-changed', nativeTheme.shouldUseDarkColors ? 'dark' : 'light')
})

app.whenReady().then(async () => {
  applyContentSecurityPolicy()
  const alreadyRunning = await probeDaemon()
  if (alreadyRunning) {
    log('info', 'already running on port 7842 (launchd) — skipping spawn')
  } else {
    startDaemon()
  }
  createWindow()
  pollDaemonHealth()

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
  })
})

app.on('window-all-closed', () => {
  if (healthPollTimer) clearInterval(healthPollTimer)
  if (process.platform !== 'darwin') app.quit()
})

app.on('quit', () => {
  if (healthPollTimer) clearInterval(healthPollTimer)
  daemon?.kill()
})

// Kill the spawned daemon on external termination (kill, OS shutdown), not just
// on a clean Electron quit, so it isn't orphaned on port 7842.
for (const sig of ['SIGTERM', 'SIGINT'] as const) {
  process.on(sig, () => {
    daemon?.kill()
    app.quit()
  })
}

import { app, BrowserWindow, dialog, ipcMain, nativeTheme, session, shell } from 'electron'
import { spawn, ChildProcess } from 'child_process'
import * as fs from 'fs'
import * as path from 'path'
import * as http from 'http'
import * as os from 'os'
import { installSupport } from './support'
import { installTray } from './tray'
import { installSetup } from './setup'
import { stopGracefully } from './stopProcess'
import { isAutostartEnabled, setAutostart } from './autostart'
import { pipeline } from 'stream/promises'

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
  // Packaged: the daemon is installed in the bundled Python and needs no source
  // directory; any existing directory outside the read-only bundle will do.
  return os.homedir()
}

/** The packaged app's self-contained Python (see scripts/bundle-daemon.mjs). */
function bundledPython(): string | null {
  const python = process.platform === 'win32'
    ? path.join(process.resourcesPath, 'python', 'python.exe')
    : path.join(process.resourcesPath, 'python', 'bin', 'python3.12')
  return resolveReal(python)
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

  if (!isDev()) {
    const python = bundledPython()
    if (!python) return null
    log('info', `using bundled python: ${python}`)
    return {
      cmd: python,
      args: DAEMON_ENTRY_ARGS,
      // Never write .pyc files into the signed bundle (they're precompiled at build
      // time), and never pick up packages from the user's own Python setup.
      extraEnv: { PYTHONDONTWRITEBYTECODE: '1', PYTHONNOUSERSITE: '1' },
    }
  }

  // Dev: prefer .venv Python — resolve symlinks since Electron cannot spawn symlinks on macOS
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
      return { cmd: real, args: ['run', 'python', ...DAEMON_ENTRY_ARGS], extraEnv: {} }
    }
  }

  log('error', 'could not find python or uv — spawn will fail')
  return { cmd: 'python3', args: DAEMON_ENTRY_ARGS, extraEnv: {} }
}

interface RunningDaemon { daemon_version?: string; managed_by_app?: boolean }

/** The daemon answering on the port, or null if none is. */
function probeDaemon(): Promise<RunningDaemon | null> {
  return new Promise((resolve) => {
    const req = http.get(
      { hostname: DAEMON_HOST, port: DAEMON_PORT, path: '/status', timeout: 2000 },
      (res) => {
        let body = ''
        res.setEncoding('utf-8')
        res.on('data', (chunk: string) => { body += chunk })
        res.on('end', () => {
          if (res.statusCode !== 200) return resolve(null)
          try { resolve(JSON.parse(body) as RunningDaemon) } catch { resolve({}) }
        })
      }
    )
    req.on('error', () => resolve(null))
    req.on('timeout', () => { req.destroy(); resolve(null) })
    req.end()
  })
}

/** Ask the daemon on the port to stop (POST /shutdown). It then shuts down cleanly,
 *  running its shutdown code, on every OS. Resolves to whether it agreed. */
function requestDaemonShutdown(): Promise<boolean> {
  return new Promise((resolve) => {
    const req = http.request(
      { hostname: DAEMON_HOST, port: DAEMON_PORT, path: '/shutdown', method: 'POST', timeout: 3000,
        headers: { Authorization: `Bearer ${readApiToken()}` } },
      (res) => { res.resume(); res.on('end', () => resolve(res.statusCode === 200)) },
    )
    req.on('error', () => resolve(false))
    req.on('timeout', () => { req.destroy(); resolve(false) })
    req.end()
  })
}

/** Ask the daemon on the port to stop, and wait (up to 15 s) until it has. */
async function shutdownRunningDaemon(): Promise<void> {
  await requestDaemonShutdown()
  for (let i = 0; i < 30 && await probeDaemon(); i++) await new Promise(r => setTimeout(r, 500))
}

/** Start a daemon unless one is running, replacing one that an earlier launch of the
 *  app started and left behind (after a crash or force-quit). That way this launch
 *  always owns the daemon, so quitting stops capture, and a newer app never uses an
 *  older daemon. A daemon started outside the app (e.g. the developer launchd setup)
 *  is used as it is. */
async function ensureDaemon(): Promise<void> {
  const running = await probeDaemon()
  if (!running) return startDaemon()
  if (running.managed_by_app) {
    log('info', `replacing daemon ${running.daemon_version} left running by an earlier launch`)
    await shutdownRunningDaemon()
    return startDaemon()
  }
  log('info', `using the daemon already running on port ${DAEMON_PORT} (started outside the app, e.g. launchd)`)
  if (running.daemon_version !== app.getVersion()) {
    log('warn', `that daemon is version ${running.daemon_version}; this app is ${app.getVersion()}`)
  }
}

function startDaemon(): void {
  const daemonCwd = getDaemonCwd()
  const resolved = resolvePython(daemonCwd)
  if (!resolved) {
    // Packaged app missing its bundled Python: spawning anything would just crash-loop.
    dialog.showErrorBox(
      '2brn can’t start its background service',
      'Part of the 2brn app is missing. Download 2brn again from ' +
      'https://github.com/SasidharanGS/2brn/releases and replace the app in Applications.',
    )
    return
  }
  const { cmd, args: daemonArgs, extraEnv } = resolved
  log('info', `spawning: ${cmd} ${daemonArgs.join(' ')} (cwd: ${daemonCwd})`)

  daemon = spawn(cmd, daemonArgs, {
    cwd: daemonCwd,
    // BRN_MANAGED_BY_APP marks it as this app's (see ensureDaemon).
    env: { ...process.env, ...extraEnv, BRN_MANAGED_BY_APP: '1' },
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
      // Back off (10s, 20s, 40s, … capped at 5 min) so a transient failure (e.g. the
      // port still held by a daemon that's shutting down) gets retried for several
      // minutes instead of burning the budget in under a minute.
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
  // Runs whether or not the window is open: the app keeps capturing in the background.
  healthPollTimer = setInterval(() => {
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

// Launch at login, stored by the OS, not in 2brn's config: a login item on macOS and
// Windows, an autostart entry on Linux (autostart.ts). Only offered in the packaged
// app: in dev it would register the bare Electron binary.
const linux = process.platform === 'linux'
const configDir = app.getPath('appData') // ~/.config on Linux
// An AppImage runs from a temporary mount; $APPIMAGE is the file the user launched.
const appCommand = process.env.APPIMAGE || process.execPath

function launchAtLogin(): boolean {
  return linux ? isAutostartEnabled(configDir) : app.getLoginItemSettings().openAtLogin
}

ipcMain.handle('get-launch-at-login', () => app.isPackaged ? launchAtLogin() : null)
ipcMain.handle('set-launch-at-login', (_event, enabled: boolean) => {
  if (!app.isPackaged) return null
  if (linux) setAutostart(configDir, enabled, appCommand)
  else app.setLoginItemSettings({ openAtLogin: enabled })
  return launchAtLogin()
})

// An AppImage is often moved after the first run (e.g. out of Downloads): keep the
// autostart entry pointing at the copy that's running.
if (app.isPackaged && linux && isAutostartEnabled(configDir)) setAutostart(configDir, true, appCommand)

// How long a stopping daemon gets to run its shutdown code before it's killed.
const DAEMON_STOP_TIMEOUT_MS = 10_000

/** Stop the daemon this app spawned (no-op if it runs externally) and wait for it to
 *  exit. It's asked over POST /shutdown, so its shutdown code runs on every OS, and
 *  killed only if it refuses or hasn't exited within DAEMON_STOP_TIMEOUT_MS. */
function stopDaemon(): Promise<void> {
  const owned = daemon
  if (!owned) return Promise.resolve()
  daemon = null
  owned.removeAllListeners('exit')
  return stopGracefully(owned, requestDaemonShutdown, DAEMON_STOP_TIMEOUT_MS,
    why => log('warn', `killing the daemon: ${why}`))
}

ipcMain.handle('restart-daemon', async () => {
  if (!daemon) return { ok: false, reason: 'not-owned' }
  await stopDaemon()
  daemonRestartAttempts = 0
  startDaemon()
  return { ok: true }
})

// "Export my data": the user picks where to save, then the main process streams
// the daemon's zip straight to that file — the daemon never sees the path, and
// the (possibly large) zip never passes through the renderer.
ipcMain.handle('export-data', async (_event, includeScreenshots: boolean) => {
  const date = new Date().toISOString().slice(0, 10)
  const options = {
    title: 'Export my data',
    defaultPath: path.join(app.getPath('downloads'), `2brn-export-${date}.zip`),
    filters: [{ name: 'Zip archive', extensions: ['zip'] }],
  }
  const choice = mainWindow ? await dialog.showSaveDialog(mainWindow, options) : await dialog.showSaveDialog(options)
  if (choice.canceled || !choice.filePath) return { ok: false, canceled: true }
  const filePath = choice.filePath

  return new Promise<{ ok: boolean; path?: string; error?: string }>((resolve) => {
    const req = http.get({
      hostname: DAEMON_HOST,
      port: DAEMON_PORT,
      path: `/data/export?screenshots=${includeScreenshots ? 'true' : 'false'}`,
      headers: { Authorization: `Bearer ${readApiToken()}` },
    }, (res) => {
      if (res.statusCode !== 200) {
        res.resume()
        resolve({ ok: false, error: `Export failed (HTTP ${res.statusCode})` })
        return
      }
      pipeline(res, fs.createWriteStream(filePath))
        .then(() => resolve({ ok: true, path: filePath }))
        .catch((err: Error) => {
          fs.rm(filePath, { force: true }, () => resolve({ ok: false, error: err.message }))
        })
    })
    req.on('error', (err) => resolve({ ok: false, error: err.message }))
  })
})

nativeTheme.on('updated', () => {
  mainWindow?.webContents.send('theme-changed', nativeTheme.shouldUseDarkColors ? 'dark' : 'light')
})

// One copy of 2brn at a time: a second launch brings the running window forward
// and quits, instead of starting another app that competes for the daemon port.
const isFirstInstance = app.requestSingleInstanceLock()
if (!isFirstInstance) {
  app.quit()
} else {
  app.on('second-instance', () => showWindow())
}

app.whenReady().then(async () => {
  if (!isFirstInstance) return
  applyContentSecurityPolicy()
  installSupport({ host: DAEMON_HOST, port: DAEMON_PORT, readApiToken })
  installSetup(stopDaemon)
  createWindow()
  installTray({ host: DAEMON_HOST, port: DAEMON_PORT, readApiToken, openWindow: showWindow })
  pollDaemonHealth()
  // The window and tray show "offline" until the daemon answers, so they needn't wait
  // (replacing a daemon left by an earlier launch can take a few seconds).
  await ensureDaemon()

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
  })
})

/** Bring the window forward, or reopen it if it was closed. */
function showWindow(): void {
  if (!mainWindow || mainWindow.isDestroyed()) {
    createWindow()
    return
  }
  if (mainWindow.isMinimized()) mainWindow.restore()
  mainWindow.show()
  mainWindow.focus()
}

// Closing the window doesn't quit: 2brn keeps capturing in the background, and the
// menu-bar icon shows that and has Quit. (On every OS, not just macOS.) Handling the
// event at all is what stops Electron's default quit on Windows/Linux.
app.on('window-all-closed', () => { /* keep running */ })

// Quit (from the tray, the menu or a signal) stops the daemon cleanly first: hold the
// quit until it has exited, then quit for real (the daemon is gone by then).
app.on('before-quit', (event) => {
  if (!daemon) return
  event.preventDefault()
  void stopDaemon().finally(() => app.quit())
})

app.on('quit', () => {
  if (healthPollTimer) clearInterval(healthPollTimer)
  daemon?.kill()
})

// Stop the spawned daemon on external termination (kill, OS shutdown), not just on a
// Quit from the app, so it isn't orphaned on port 7842.
for (const sig of ['SIGTERM', 'SIGINT'] as const) {
  process.on(sig, () => app.quit())
}

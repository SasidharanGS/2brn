// Smoke-test a packaged 2brn app: run OCR and the search model with its bundled Python
// (smoke-test-models.py), launch it, check it starts its bundled daemon,
// force-quit it and launch it again (the new launch must take over the daemon the
// crashed one left behind; on Windows the daemon stops with the app), quit it, and
// check nothing was left running (or, on macOS, written into the signed bundle). On
// Windows, also check the daemon stops cleanly when asked, running its shutdown code.
// Catches packaging bugs unit tests can't (a daemon that won't start, a missing
// dependency, a broken signature, Quit not stopping capture, a daemon killed before
// its shutdown code runs).
//
// Usage: node scripts/smoke-test.mjs <unpacked app>
//   macOS:   release/mac-arm64/2brn.app
//   Windows: release/win-unpacked
//   Linux:   release/linux-unpacked   (needs a display: run under xvfb-run on CI)
//
// Needs port 7842 to be free: otherwise the app would reuse whatever daemon is
// already there, and the test would prove nothing.
import { execFileSync, spawn } from 'node:child_process'
import fs from 'node:fs'
import http from 'node:http'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const STATUS_URL = 'http://127.0.0.1:7842/status'
const SHUTDOWN_URL = 'http://127.0.0.1:7842/shutdown'
// What uvicorn logs once the daemon's shutdown code (its lifespan shutdown) has run.
const SHUTDOWN_DONE = 'Application shutdown complete'
const START_TIMEOUT_MS = 120_000
const platform = process.platform

const appPath = path.resolve(process.argv[2] ?? '')
const { executable, bundledPython, args } = {
  darwin: {
    executable: path.join(appPath, 'Contents', 'MacOS', '2brn'),
    bundledPython: path.join(appPath, 'Contents', 'Resources', 'python', 'bin', 'python3.12'),
    args: [],
  },
  win32: {
    executable: path.join(appPath, '2brn.exe'),
    bundledPython: path.join(appPath, 'resources', 'python', 'python.exe'),
    args: [],
  },
  // CI runners don't allow Chromium's sandbox (unprivileged user namespaces are
  // restricted), so the test app runs without it.
  linux: {
    executable: path.join(appPath, '2brn'),
    bundledPython: path.join(appPath, 'resources', 'python', 'bin', 'python3.12'),
    args: ['--no-sandbox'],
  },
}[platform]
if (!executable || !fs.existsSync(executable)) fail(`no app at ${appPath}`)

// Linux: the GNOME extension the app installs on GNOME Wayland (electron/gnomeExtension.ts)
// must ship in the package.
if (platform === 'linux') {
  const extension = path.join(appPath, 'resources', 'gnome-extension', '2brn@sasidharangs.github.io')
  for (const file of ['metadata.json', 'extension.js', 'windows.js']) {
    if (!fs.existsSync(path.join(extension, file))) fail(`the GNOME extension's ${file} is not in the package`)
  }
}

// The daemon loads its models on first use, so it starts even if the package broke them.
// -I: only the packaged libraries. -B: don't write into the app.
try {
  execFileSync(bundledPython, ['-I', '-B', fileURLToPath(new URL('smoke-test-models.py', import.meta.url))], { stdio: 'inherit' })
} catch {
  fail('OCR or the search model does not work in the packaged Python')
}

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))

function fail(message) {
  console.error(`✗ ${message}`)
  process.exit(1)
}

function status() {
  return new Promise(resolve => {
    const req = http.get(STATUS_URL, { timeout: 2000 }, res => {
      let body = ''
      res.on('data', chunk => { body += chunk })
      res.on('end', () => resolve(res.statusCode === 200 ? body : null))
    })
    req.on('error', () => resolve(null))
    req.on('timeout', () => { req.destroy(); resolve(null) })
  })
}

/** Command lines of running processes that mention `needle`. */
function processesMatching(needle) {
  const out = platform === 'win32'
    ? execFileSync('powershell', ['-NoProfile', '-Command',
        'Get-CimInstance Win32_Process | ForEach-Object { $_.ExecutablePath }'], { encoding: 'utf-8' })
    : execFileSync('ps', ['-Ao', 'pid=,command='], { encoding: 'utf-8' })
  const want = platform === 'win32' ? needle.toLowerCase() : needle
  return out.split(/\r?\n/).filter(line => (platform === 'win32' ? line.toLowerCase() : line).includes(want))
}

/** POST /shutdown, as the app's Quit does, with the token the daemon wrote. */
function shutdownDaemon() {
  return new Promise(resolve => {
    const token = fs.readFileSync(path.join(home, 'api_token'), 'utf-8').trim()
    const req = http.request(SHUTDOWN_URL, {
      method: 'POST', timeout: 3000, headers: { Authorization: `Bearer ${token}` },
    }, res => { res.resume(); res.on('end', () => resolve(res.statusCode === 200)) })
    req.on('error', () => resolve(false))
    req.on('timeout', () => { req.destroy(); resolve(false) })
    req.end()
  })
}

/** Quit the app. macOS/Linux: SIGTERM, as at OS shutdown; the app asks its daemon to
 *  stop (POST /shutdown) and waits for it to exit. Windows has no SIGTERM and nothing
 *  outside the app can make it Quit, so ask the daemon to stop the same way Quit does,
 *  check it ran its shutdown code (where a signal would have ended it at once), then end
 *  the app's process tree (before the app restarts the daemon, 10 s later). */
async function quit(child) {
  if (platform === 'win32') {
    if (!await shutdownDaemon()) fail('the daemon refused POST /shutdown')
    if (!await waitUntil(() => daemonLog().includes(SHUTDOWN_DONE), 20_000)) {
      fail(`the daemon didn't run its shutdown code after POST /shutdown (no "${SHUTDOWN_DONE}")`)
    }
    console.log('✓ the daemon stopped cleanly, running its shutdown code')
    try { execFileSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' }) } catch { /* already gone */ }
  } else {
    child.kill('SIGTERM')
  }
}

if (await status()) fail('something is already answering on port 7842; stop it first')

// A throwaway data directory, so the test never touches real data. The app passes
// its environment on to the daemon it spawns.
const home = fs.mkdtempSync(path.join(os.tmpdir(), '2brn-smoke-'))

const daemonLog = () => {
  const file = path.join(home, 'daemon.log')
  return fs.existsSync(file) ? fs.readFileSync(file, 'utf-8') : ''
}

/** Start the app, echoing its output (which has its daemon's until that opens its log). */
function launch() {
  const child = spawn(executable, args, {
    env: { ...process.env, BRN_HOME: home },
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  child.exited = false
  child.on('exit', () => { child.exited = true })
  for (const [from, to] of [[child.stdout, process.stdout], [child.stderr, process.stderr]]) {
    from.on('data', chunk => { to.write(chunk) })
  }
  return child
}

/** Kill only the app, not its daemon, as a crash or force-quit would. */
function forceQuit(child) {
  if (platform === 'win32') execFileSync('taskkill', ['/PID', String(child.pid), '/F'], { stdio: 'ignore' })
  else child.kill('SIGKILL')
}

async function waitUntil(condition, timeoutMs) {
  const started = Date.now()
  while (Date.now() - started < timeoutMs) {
    if (await condition()) return true
    await sleep(500)
  }
  return false
}

async function waitForDaemon(child) {
  const started = Date.now()
  let body = null
  while (!body && Date.now() - started < START_TIMEOUT_MS) {
    if (child.exited) fail('the app exited during start-up')
    await sleep(2000)
    body = await status()
  }
  if (!body) fail(`${daemonLog()}\nthe daemon didn't answer ${STATUS_URL} within ${START_TIMEOUT_MS / 1000}s`)
  console.log(`✓ daemon answered after ${Math.round((Date.now() - started) / 1000)}s: ${body}`)
  return JSON.parse(body)
}

let app = launch()
try {
  // 1. A normal start.
  const first = await waitForDaemon(app)
  if (processesMatching(bundledPython).length === 0) fail('the daemon running is not the bundled Python')
  console.log('✓ daemon is the bundled Python')
  if (!fs.existsSync(path.join(home, 'api_token'))) fail('the daemon did not use the BRN_HOME data directory')
  console.log('✓ daemon wrote its data to BRN_HOME')
  if (!daemonLog()) fail('the daemon wrote no daemon.log')
  console.log('✓ daemon wrote its log')
  if (!first.managed_by_app) fail("the daemon doesn't report that the app started it")

  // 2. A crash: the app goes. On macOS and Linux its daemon stays behind, still
  // capturing. On Windows, Node starts child processes in a job object that ends
  // them when the app dies, so the daemon must stop with it.
  forceQuit(app)
  if (!await waitUntil(() => app.exited, 15_000)) fail("the force-quit app didn't exit")
  if (platform === 'win32') {
    if (!await waitUntil(async () => !await status(), 15_000)) fail('the daemon outlived the force-quit app')
    console.log('✓ after a force-quit, its daemon stopped too')
    app = launch()
    await waitForDaemon(app)
  } else {
    if (!await status()) fail("the daemon didn't outlive the force-quit app, so there's nothing to test")
    console.log('✓ after a force-quit, its daemon is still running')

    // 3. The next launch must replace that daemon with its own (so that Quit stops it).
    app = launch()
    if (!await waitUntil(async () => !await status(), 60_000)) {
      fail("the relaunched app didn't replace the daemon left behind by the crashed launch")
    }
    await waitForDaemon(app)
    console.log('✓ the relaunched app replaced it with its own daemon')
  }
} finally {
  if (!app.exited) await quit(app)
}

// 4. Quit stops capture: the app and its daemon are gone.
for (let i = 0; i < 15 && (!app.exited || await status()); i++) await sleep(1000)
if (!app.exited) fail("the app didn't quit")
if (await status()) fail('the daemon kept running after the app quit')
if (processesMatching(bundledPython).length > 0) fail('a bundled Python process was left running')
console.log('✓ app and daemon both stopped')

if (platform === 'darwin') {
  try {
    execFileSync('codesign', ['--verify', '--deep', '--strict', appPath], { stdio: 'inherit' })
  } catch {
    fail('the app bundle no longer matches its signature (something wrote into it)')
  }
  console.log('✓ signature still valid')
}
fs.rmSync(home, { recursive: true, force: true })

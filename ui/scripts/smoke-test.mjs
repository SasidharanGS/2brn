// Smoke-test a packaged 2brn app: launch it, check it starts its bundled daemon,
// force-quit it and launch it again (the new launch must take over the daemon the
// crashed one left behind; on Windows the daemon stops with the app), quit it, and check nothing was left running (or, on
// macOS, written into the signed bundle). Catches packaging bugs unit tests can't
// (a daemon that won't start, a missing dependency, a broken signature, Quit not
// stopping capture).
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

const STATUS_URL = 'http://127.0.0.1:7842/status'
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

/** Quit the app. macOS/Linux: SIGTERM, as at OS shutdown; the app stops its daemon.
 *  Windows has no SIGTERM, so end the app's whole process tree. */
function quit(child) {
  if (platform === 'win32') {
    try { execFileSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' }) } catch { /* already gone */ }
  } else {
    child.kill('SIGTERM')
  }
}

if (await status()) fail('something is already answering on port 7842; stop it first')

// A throwaway data directory, so the test never touches real data. The app passes
// its environment on to the daemon it spawns.
const home = fs.mkdtempSync(path.join(os.tmpdir(), '2brn-smoke-'))

function launch() {
  const child = spawn(executable, args, {
    env: { ...process.env, BRN_HOME: home },
    stdio: ['ignore', 'inherit', 'inherit'],
  })
  child.exited = false
  child.on('exit', () => { child.exited = true })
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
  if (!body) fail(`the daemon didn't answer ${STATUS_URL} within ${START_TIMEOUT_MS / 1000}s`)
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
  if (!app.exited) quit(app)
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

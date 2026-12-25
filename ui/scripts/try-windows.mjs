// Uses the installed app on a Windows desktop: opens Notepad, checks that 2brn records and
// reads it, and takes a picture of the desktop and of every screen. See docs/windows.md.
import { execFileSync, spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { chromium } from 'playwright-core'

const APP = path.join(process.env.LOCALAPPDATA, 'Programs', '2brn-ui')
const PYTHON = path.join(APP, 'resources', 'python', 'python.exe')
const HOME = process.env.BRN_HOME
const WORDS = 'Quarterly pelican budget meeting'
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
const powershell = script => execFileSync('powershell', ['-NoProfile', '-Command', script], { encoding: 'utf-8' }).trim()
fs.mkdirSync('pictures', { recursive: true })

const desktop = name => powershell(`
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
  $i = New-Object System.Drawing.Bitmap $b.Width, $b.Height
  [System.Drawing.Graphics]::FromImage($i).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
  $i.Save("$PWD\\pictures\\${name}.png"); "$($b.Width)x$($b.Height)"`)

async function until(what, check, seconds = 120) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(1000)) {
    const result = await check().catch(() => null)
    if (result) return result
  }
  throw new Error(`gave up waiting for ${what}`)
}

const status = async () => (await fetch('http://127.0.0.1:7842/status')).json()
const rows = () => JSON.parse(execFileSync(PYTHON, ['-I', '-c', `
import json, sqlite3, sys
c = sqlite3.connect(sys.argv[1])
print(json.dumps(c.execute("select app_name, window_title, ocr_text, file_path from captures").fetchall()))
`, path.join(HOME, '2brn.db')], { encoding: 'utf-8', env: { ...process.env, PYTHONIOENCODING: 'utf-8' } }))

console.log('desktop', desktop('1-before'))
spawn(path.join(APP, '2brn.exe'), ['--remote-debugging-port=9333'], { stdio: 'inherit', detached: true }).unref()
console.log('status', await until('the daemon', status))
const browser = await until('the window', () => chromium.connectOverCDP('http://127.0.0.1:9333'))
const page = await until('the page', async () => browser.contexts()[0].pages()[0])
await sleep(4000)
desktop('2-first-start')

fs.writeFileSync('note.txt', `${WORDS}\r\n`.repeat(12))
spawn('notepad.exe', ['note.txt'], { detached: true, stdio: 'ignore' }).unref()
try {
  const seen = await until('Notepad to be recorded', async () => rows().find(r => r[2]?.includes('pelican')), 90)
  console.log('recorded', { app: seen[0], title: seen[1], text: seen[2].slice(0, 80), file: seen[3] })
} finally {
  desktop('3-notepad')
  console.log('all captures', rows().map(r => [r[0], r[1], r[2]?.length]))
  console.log('status', await status())
}

await page.evaluate(() => localStorage.setItem('2brn-setup-done', '1'))
const base = page.url().split('#')[0]
for (const screen of ['', 'chat', 'journal', 'timeline', 'insights', 'instructions', 'plugins', 'devices', 'settings']) {
  await page.goto(`${base}#/${screen}`)
  await page.reload()
  await sleep(1500)
  await page.screenshot({ path: `pictures/screen-${screen || 'home'}.png` })
}
console.log(fs.readFileSync(path.join(HOME, 'daemon.log'), 'utf-8').split('\n').slice(-25).join('\n'))
process.exit(0)

// Menu-bar icon: always shows whether 2brn is recording, and pauses or resumes it in
// one click, so a screen recorder is never running out of sight.
import { app, Menu, nativeImage, Tray, type MenuItemConstructorOptions } from 'electron'
import * as http from 'http'
import { drawGlyph } from './trayIcon'
import { isRecording, trayItems, trayTooltip, type CaptureState, type TrayAction } from './trayMenu'

interface TrayDeps {
  host: string
  port: number
  readApiToken: () => string
  openWindow: () => void
  /** Each time the daemon answers: this is the app's only poll of it. */
  onAnswer: () => void
}

const POLL_MS = 5000
const ONE_HOUR_MS = 60 * 60_000

let tray: Tray | null = null
let state: CaptureState = null
let drawn = '' // the state the icon and menu show now
let resumeTimer: ReturnType<typeof setTimeout> | null = null
let resumeAt: Date | null = null

function call(d: TrayDeps, method: 'GET' | 'POST', urlPath: string): Promise<string | null> {
  return new Promise(resolve => {
    const token = d.readApiToken()
    const req = http.request(
      { hostname: d.host, port: d.port, path: urlPath, method, timeout: 3000,
        headers: token ? { Authorization: `Bearer ${token}` } : {} },
      res => {
        let body = ''
        res.setEncoding('utf-8')
        res.on('data', (chunk: string) => { body += chunk })
        res.on('end', () => resolve(res.statusCode === 200 ? body : null))
      },
    )
    req.on('error', () => resolve(null))
    req.on('timeout', () => { req.destroy(); resolve(null) })
    req.end()
  })
}

function icon(state: CaptureState) {
  const glyph = isRecording(state) ? 'recording' : 'paused'
  // macOS recolours a black template image for light and dark menu bars. Other
  // taskbars don't, so there it's white with a dark outline (see trayIcon.ts).
  const mac = process.platform === 'darwin'
  const image = nativeImage.createEmpty()
  for (const scaleFactor of [1, 2]) {
    const size = (mac ? 18 : 16) * scaleFactor
    image.addRepresentation({
      scaleFactor, width: size, height: size,
      buffer: drawGlyph(glyph, size, mac ? 'template' : 'outlined'),
    })
  }
  if (mac) image.setTemplateImage(true)
  return image
}

function clearResumeTimer(): void {
  if (resumeTimer) clearTimeout(resumeTimer)
  resumeTimer = null
  resumeAt = null
}

async function refresh(d: TrayDeps): Promise<void> {
  const body = await call(d, 'GET', '/status')
  if (body !== null) d.onAnswer()
  let status: string | null = null
  let unavailable: string | null = null
  try {
    const parsed = body ? (JSON.parse(body) as { status?: string; unavailable_reason?: string | null }) : null
    status = parsed?.status ?? null
    unavailable = parsed?.unavailable_reason ?? null
  } catch { /* unreachable */ }
  const paused = status === 'paused'
  // Resumed elsewhere (e.g. Settings): a pending "resume in an hour" no longer applies.
  if (status !== null && !paused) clearResumeTimer()
  state = status === null ? null : { paused, resumeAt, locked: status === 'locked', unavailable }
  render(d)
}

async function setPaused(d: TrayDeps, paused: boolean): Promise<void> {
  await call(d, 'POST', `/settings/paused?paused=${paused}`)
  await refresh(d)
}

async function run(d: TrayDeps, action: TrayAction): Promise<void> {
  switch (action) {
    case 'pause':
      clearResumeTimer()
      return setPaused(d, true)
    case 'pause-hour':
      clearResumeTimer()
      resumeAt = new Date(Date.now() + ONE_HOUR_MS)
      resumeTimer = setTimeout(() => { clearResumeTimer(); void setPaused(d, false) }, ONE_HOUR_MS)
      return setPaused(d, true)
    case 'resume':
      clearResumeTimer()
      return setPaused(d, false)
    case 'open':
      return d.openWindow()
    case 'quit':
      return app.quit()
  }
}

function render(d: TrayDeps): void {
  if (!tray || drawn === JSON.stringify(state)) return
  drawn = JSON.stringify(state)
  tray.setImage(icon(state))
  tray.setToolTip(trayTooltip(state))
  const template: MenuItemConstructorOptions[] = trayItems(state).map(item =>
    item.kind === 'separator' ? { type: 'separator' }
      : item.kind === 'label' ? { label: item.label, enabled: false }
        : { label: item.label, click: () => { void run(d, item.action) } })
  tray.setContextMenu(Menu.buildFromTemplate(template))
}

/** Create the menu-bar icon and keep it in step with the daemon. Call once, when ready. */
export function installTray(d: TrayDeps): void {
  tray = new Tray(icon(state))
  // Windows shows the menu on a right click only; a left click opens the app there.
  if (process.platform === 'win32') tray.on('click', d.openWindow)
  render(d)
  void refresh(d)
  setInterval(() => { void refresh(d) }, POLL_MS)
}

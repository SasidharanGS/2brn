// "Copy diagnostics" and "Report a bug": the Help menu items and the IPC the
// Settings screen uses. Nothing here sends anything anywhere — diagnostics only
// go to the clipboard, and "Report a bug" just opens the form in the browser.
import { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, net, shell, type MenuItemConstructorOptions } from 'electron'
import * as http from 'http'
import { BUG_REPORT_URL, formatDiagnostics } from './diagnostics'
import { LATEST_RELEASE_API, interpretLatestRelease, type UpdateResult } from './updates'

interface DaemonEndpoint {
  host: string
  port: number
  readApiToken: () => string
}

/** GET the daemon's redacted report (only ever from the local daemon). */
function fetchDaemonReport(d: DaemonEndpoint): Promise<{ report: string } | { error: string }> {
  return new Promise((resolve) => {
    const token = d.readApiToken()
    const req = http.get(
      {
        hostname: d.host, port: d.port, path: '/debug/diagnostics', timeout: 10_000,
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      },
      (res) => {
        let body = ''
        res.setEncoding('utf-8')
        res.on('data', (chunk: string) => { body += chunk })
        res.on('end', () => resolve(res.statusCode === 200 ? { report: body } : { error: `HTTP ${res.statusCode}` }))
      },
    )
    req.on('error', (err: NodeJS.ErrnoException) => resolve({ error: err.code ?? 'request failed' }))
    req.on('timeout', () => { req.destroy(); resolve({ error: 'timed out' }) })
  })
}

async function copyDiagnostics(d: DaemonEndpoint): Promise<void> {
  const text = formatDiagnostics(
    {
      version: app.getVersion(),
      electron: process.versions.electron,
      platform: process.platform,
      osVersion: process.getSystemVersion(),
      arch: process.arch,
    },
    await fetchDaemonReport(d),
  )
  clipboard.writeText(text)
}

function reportBug(): Promise<void> {
  return shell.openExternal(BUG_REPORT_URL)
}

/** Ask GitHub for the latest published release. Only ever runs when the user asks
 *  (or at launch if they enabled that); sends nothing beyond a plain web request. */
async function checkForUpdates(): Promise<UpdateResult> {
  const current = app.getVersion()
  try {
    const res = await net.fetch(LATEST_RELEASE_API, {
      headers: { Accept: 'application/vnd.github+json', 'User-Agent': '2brn' },
    })
    const body = res.ok ? await res.json() as { tag_name?: string; html_url?: string } : null
    return interpretLatestRelease(current, res.status, body)
  } catch {
    return { status: 'error', current, message: 'No connection to GitHub' }
  }
}

/** Help menu "Check for updates…": check, then say what was found. */
async function checkForUpdatesFromMenu(): Promise<void> {
  const result = await checkForUpdates()
  const options = result.status === 'available'
    ? { type: 'info' as const, message: `2brn ${result.latest} is available`,
        detail: `You have ${result.current}. Download the new version and replace the app in Applications; your data is kept.`,
        buttons: ['Download…', 'Later'], defaultId: 0 }
    : result.status === 'up-to-date'
      ? { type: 'info' as const, message: '2brn is up to date', detail: `You have ${result.current}.`, buttons: ['OK'] }
      : { type: 'warning' as const, message: 'Couldn’t check for updates', detail: result.message, buttons: ['OK'] }
  const win = BrowserWindow.getFocusedWindow()
  const { response } = win ? await dialog.showMessageBox(win, options) : await dialog.showMessageBox(options)
  if (result.status === 'available' && response === 0) await shell.openExternal(result.url)
}

/** Help menu "Copy diagnostics": copy, then confirm with a native dialog. */
async function copyDiagnosticsFromMenu(d: DaemonEndpoint): Promise<void> {
  await copyDiagnostics(d)
  const options = {
    type: 'info' as const,
    message: 'Diagnostics copied to the clipboard',
    detail: 'Nothing has been sent. It contains no screen content, window titles, keys or tokens — '
      + 'paste it into your bug report.',
    buttons: ['OK', 'Report a bug…'],
    defaultId: 0,
  }
  const win = BrowserWindow.getFocusedWindow()
  const { response } = win ? await dialog.showMessageBox(win, options) : await dialog.showMessageBox(options)
  if (response === 1) await reportBug()
}

/** Install the application menu (Electron's default menus plus support items
 *  under Help) and the matching IPC handlers. Call once, when the app is ready. */
export function installSupport(d: DaemonEndpoint): void {
  const template: MenuItemConstructorOptions[] = [
    ...(process.platform === 'darwin' ? [{ role: 'appMenu' as const }] : []),
    { role: 'fileMenu' },
    { role: 'editMenu' },
    { role: 'viewMenu' },
    { role: 'windowMenu' },
    {
      role: 'help',
      submenu: [
        { label: 'Copy diagnostics', click: () => { void copyDiagnosticsFromMenu(d) } },
        { label: 'Report a bug…', click: () => { void reportBug() } },
        { type: 'separator' },
        { label: 'Check for updates…', click: () => { void checkForUpdatesFromMenu() } },
      ],
    },
  ]
  Menu.setApplicationMenu(Menu.buildFromTemplate(template))

  ipcMain.handle('get-app-version', () => app.getVersion())
  ipcMain.handle('copy-diagnostics', () => copyDiagnostics(d))
  ipcMain.handle('report-bug', () => reportBug())
  ipcMain.handle('check-for-updates', () => checkForUpdates())
  // Only ever opens a GitHub release page, whatever the renderer passes.
  ipcMain.handle('open-release', (_event, url: string) =>
    url.startsWith('https://github.com/SasidharanGS/2brn/releases') ? shell.openExternal(url) : undefined)
}

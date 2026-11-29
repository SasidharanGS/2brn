// "Copy diagnostics" and "Report a bug": the Help menu items and the IPC the
// Settings screen uses. Nothing here sends anything anywhere — diagnostics only
// go to the clipboard, and "Report a bug" just opens the form in the browser.
import { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, shell, type MenuItemConstructorOptions } from 'electron'
import * as http from 'http'
import { BUG_REPORT_URL, formatDiagnostics } from './diagnostics'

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
      ],
    },
  ]
  Menu.setApplicationMenu(Menu.buildFromTemplate(template))

  ipcMain.handle('get-app-version', () => app.getVersion())
  ipcMain.handle('copy-diagnostics', () => copyDiagnostics(d))
  ipcMain.handle('report-bug', () => reportBug())
}

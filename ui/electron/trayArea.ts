// Whether the desktop can show 2brn's tray icon. The icon is the only way back into a
// closed window, so where there's none, closing the window quits 2brn (main.ts)
// instead of leaving a recorder running out of sight.
import { execFile } from 'child_process'

/** macOS and Windows always have a tray area. On Linux, Electron's tray icon is a
 *  StatusNotifierItem, which only shows when a tray host owns
 *  `org.kde.StatusNotifierWatcher` on the session bus (KDE, most other desktops;
 *  GNOME only with an AppIndicator extension). If that can't be checked — no
 *  `gdbus`, no session bus, no answer in time — assume there's no tray. */
export function hasTrayArea(platform: NodeJS.Platform = process.platform): Promise<boolean> {
  if (platform !== 'linux') return Promise.resolve(true)
  return new Promise(resolve => {
    execFile('gdbus', [
      'call', '--session',
      '--dest', 'org.freedesktop.DBus',
      '--object-path', '/org/freedesktop/DBus',
      '--method', 'org.freedesktop.DBus.NameHasOwner',
      'org.kde.StatusNotifierWatcher',
    ], { timeout: 2000 }, (error, stdout) => {
      // gdbus prints the reply as a tuple: "(true,)" or "(false,)".
      resolve(!error && String(stdout).trim() === '(true,)')
    })
  })
}

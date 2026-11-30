// Launch at login on Linux. macOS and Windows keep login items themselves
// (app.setLoginItemSettings); Linux desktops instead start every app that has an entry
// in ~/.config/autostart, as the freedesktop.org autostart spec describes. So on Linux
// 2brn writes (or removes) its own entry there.
import * as fs from 'fs'
import * as path from 'path'

const entryFile = (configDir: string) => path.join(configDir, 'autostart', '2brn.desktop')

/** `command` as the value of a desktop entry's Exec key: quoted, so a path with spaces
 *  still works, with the spec's escapes for quotes, `$`, backticks, backslashes and `%`. */
export function execValue(command: string): string {
  const quoted = `"${command.replace(/["`$\\]/g, c => `\\${c}`)}"`
  // A desktop entry's string escapes apply on top of the quoting: `\` → `\\`.
  return quoted.replace(/\\/g, '\\\\').replace(/%/g, '%%')
}

export function desktopEntry(command: string): string {
  return [
    '[Desktop Entry]',
    'Type=Application',
    'Name=2brn',
    `Exec=${execValue(command)}`,
    'X-GNOME-Autostart-enabled=true',
    '',
  ].join('\n')
}

/** `configDir` is the XDG config folder (Electron's `app.getPath('appData')`). */
export function isAutostartEnabled(configDir: string): boolean {
  return fs.existsSync(entryFile(configDir))
}

/** Start `command` at login, or stop doing so. */
export function setAutostart(configDir: string, enabled: boolean, command: string): void {
  const file = entryFile(configDir)
  if (enabled) {
    fs.mkdirSync(path.dirname(file), { recursive: true })
    fs.writeFileSync(file, desktopEntry(command))
  } else {
    fs.rmSync(file, { force: true })
  }
}

// GNOME on Wayland gives apps no way to see which windows are open, so 2brn ships a
// small GNOME Shell extension (ui/gnome-extension) that lists them for the daemon. The
// daemon captures nothing while it doesn't answer. This installs and enables it for
// the setup wizard. GNOME on Wayland loads a new extension only at the next login.
import { execFile } from 'child_process'
import * as fs from 'fs'
import * as path from 'path'

export const UUID = '2brn@sasidharangs.github.io'

/** active: the extension answers. installed: its files are in place, but GNOME hasn't
 *  loaded it (the user hasn't logged in again since installing it). */
export type GnomeExtensionState = 'active' | 'installed' | 'missing'

/** Runs a command and resolves with what it printed; rejects if it fails. */
export type Run = (command: string, args: string[]) => Promise<string>

export const run: Run = (command, args) => new Promise((resolve, reject) => {
  execFile(command, args, { timeout: 5000 }, (err, stdout) => err ? reject(err) : resolve(stdout))
})

type Env = Record<string, string | undefined>

/** A Wayland session, where 2brn records the screen through the desktop's screen-sharing
 *  prompt (the ScreenCast portal). The daemon decides the same way (capture.py). */
export function isWayland(env: Env): boolean {
  return env.XDG_SESSION_TYPE === 'wayland' || Boolean(env.WAYLAND_DISPLAY)
}

/** A GNOME session on Wayland: the one place the extension is needed. */
export function isGnomeWayland(env: Env): boolean {
  return isWayland(env) && (env.XDG_CURRENT_DESKTOP ?? '').split(':').some(d => d.toLowerCase() === 'gnome')
}

/** Where GNOME Shell looks for the user's extensions. */
export function installedDir(env: Env, home: string): string {
  const dataHome = env.XDG_DATA_HOME || path.join(home, '.local', 'share')
  return path.join(dataHome, 'gnome-shell', 'extensions', UUID)
}

/** The strings in a GSettings string list, as `gsettings get` prints it (`['a', 'b']`,
 *  or `@as []` when empty). */
export function parseStringList(text: string): string[] {
  return [...text.matchAll(/'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"/g)]
    .map(m => (m[1] ?? m[2]).replace(/\\(.)/g, '$1'))
}

/** A string list in the form `gsettings set` takes. */
export function formatStringList(items: string[]): string {
  return `[${items.map(item => `'${item.replace(/[\\']/g, c => `\\${c}`)}'`).join(', ')}]`
}

const OBJECT_PATH = '/io/github/sasidharangs/TwoBrn'
const LIST_METHOD = 'io.github.sasidharangs.TwoBrn.Windows.List'

export async function gnomeExtensionState(installed: string, exec: Run = run): Promise<GnomeExtensionState> {
  try {
    await exec('gdbus', [
      'call', '--session', '--timeout', '2', '--dest', 'org.gnome.Shell',
      '--object-path', OBJECT_PATH, '--method', LIST_METHOD,
    ])
    return 'active'
  } catch {
    return fs.existsSync(path.join(installed, 'metadata.json')) ? 'installed' : 'missing'
  }
}

/** Copy the extension from `source` into `installed` and turn it on for the next login. */
export async function installGnomeExtension(
  source: string, installed: string, exec: Run = run,
): Promise<{ ok: true } | { ok: false; error: string }> {
  try {
    fs.rmSync(installed, { recursive: true, force: true })
    fs.cpSync(source, installed, { recursive: true })
    await enable(exec)
    return { ok: true }
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : String(err) }
  }
}

/** Add the extension to GNOME Shell's enabled-extensions setting (and take it off
 *  disabled-extensions, which wins over it).
 *
 *  Not `gnome-extensions enable`: while GNOME Shell runs, that asks the shell to enable
 *  the extension, and the shell refuses one it didn't load at login, which a newly
 *  copied extension never is on Wayland. Only when the shell can't be reached does
 *  `gnome-extensions` change these settings itself, which is what this does. */
async function enable(exec: Run): Promise<void> {
  const read = async (key: string) => parseStringList(await exec('gsettings', ['get', 'org.gnome.shell', key]))
  const write = (key: string, items: string[]) => exec('gsettings', ['set', 'org.gnome.shell', key, formatStringList(items)])

  const enabled = await read('enabled-extensions')
  if (!enabled.includes(UUID)) await write('enabled-extensions', [...enabled, UUID])
  const disabled = await read('disabled-extensions')
  if (disabled.includes(UUID)) await write('disabled-extensions', disabled.filter(uuid => uuid !== UUID))
}

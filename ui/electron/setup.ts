// First-run setup: the IPC the setup wizard needs from the main process. The
// renderer's CSP only allows the local daemon, so probing a local AI server
// (Ollama / LM Studio) and asking Ollama to download a model happen here.
import { app, ipcMain, shell, systemPreferences } from 'electron'
import * as os from 'os'
import * as path from 'path'
import { PullLineSplitter, progressOf, type PullLine } from './ollamaPull'
import { UUID, gnomeExtensionState, installGnomeExtension, installedDir, isGnomeWayland, isWayland } from './gnomeExtension'

/** Ollama reported an error partway through a pull. */
class PullFailed extends Error {}

const SCREEN_RECORDING_PANE = 'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture'

// 127.0.0.1 rather than localhost: Node may resolve localhost to ::1 first,
// and Ollama only listens on IPv4 loopback by default.
const OLLAMA = 'http://127.0.0.1:11434'
const LM_STUDIO = 'http://127.0.0.1:1234'

/** Model ids served by a local OpenAI-compatible server, or null when it isn't running. */
async function listModels(origin: string): Promise<string[] | null> {
  try {
    const res = await fetch(`${origin}/v1/models`, { signal: AbortSignal.timeout(1500) })
    if (!res.ok) return null
    const body = await res.json() as { data?: { id: string }[] }
    return (body.data ?? []).map(m => m.id)
  } catch {
    return null
  }
}

/** Install the setup wizard's IPC handlers. `stopDaemon` stops the daemon this
 *  app spawned (if any) so a relaunch starts a fresh one under the new grant. */
export function installSetup(stopDaemon: () => Promise<void>): void {
  // null off macOS, where there is no Screen Recording permission to ask for.
  ipcMain.handle('get-screen-access', () =>
    process.platform === 'darwin' ? systemPreferences.getMediaAccessStatus('screen') : null)

  // The pane address only means something on macOS; elsewhere there's nothing to open
  // (the wizard skips this step there, so this is just a guard).
  ipcMain.handle('open-screen-settings', async () => {
    if (process.platform === 'darwin') await shell.openExternal(SCREEN_RECORDING_PANE)
  })

  // macOS applies a new Screen Recording grant only to processes started after it.
  ipcMain.handle('relaunch-app', async () => {
    await stopDaemon()
    app.relaunch()
    app.exit(0)
  })

  // Wayland: the wizard says 2brn will ask once to share the screen.
  ipcMain.handle('get-wayland', () => isWayland(process.env))

  // GNOME on Wayland: 2brn's extension, without which nothing is captured there. null
  // everywhere else. The packaged app ships it in its resources (electron-builder.yml).
  const extensionInstalled = () => installedDir(process.env, os.homedir())
  ipcMain.handle('get-gnome-extension', () =>
    isGnomeWayland(process.env) ? gnomeExtensionState(extensionInstalled()) : null)
  ipcMain.handle('install-gnome-extension', () => installGnomeExtension(
    path.join(app.isPackaged ? process.resourcesPath : app.getAppPath(), 'gnome-extension', UUID),
    extensionInstalled(),
  ))

  ipcMain.handle('detect-local-ai', async () => {
    const [ollama, lmstudio] = await Promise.all([listModels(OLLAMA), listModels(LM_STUDIO)])
    return { ollama, lmstudio }
  })

  // Downloads can take many minutes, so the reply is streamed: Ollama sends progress
  // lines as it goes. (With stream: false it sends nothing until the end, and fetch
  // gives up waiting for the reply's headers after its default 300 s.) Each line is
  // forwarded to the window as 'ollama-pull-progress' for the wizard's progress bar.
  ipcMain.handle('ollama-pull', async (event, model: string) => {
    try {
      const res = await fetch(`${OLLAMA}/api/pull`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model, stream: true }),
      })
      if (!res.ok || !res.body) {
        const body = await res.json().catch(() => ({})) as PullLine
        return { ok: false, error: body.error ?? `Ollama answered HTTP ${res.status}` }
      }
      const splitter = new PullLineSplitter()
      const decoder = new TextDecoder()
      const reader = res.body.getReader()
      let last: PullLine = {}
      const handle = (lines: PullLine[]) => {
        for (const line of lines) {
          if (line.error) throw new PullFailed(line.error)
          last = line
          if (!event.sender.isDestroyed()) event.sender.send('ollama-pull-progress', { model, ...progressOf(line) })
        }
      }
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        handle(splitter.push(decoder.decode(value, { stream: true })))
      }
      handle(splitter.flush())
      return last.status === 'success'
        ? { ok: true }
        : { ok: false, error: 'The download stopped before it finished. Try again.' }
    } catch (err) {
      if (err instanceof PullFailed) return { ok: false, error: err.message }
      return { ok: false, error: 'Couldn’t reach Ollama — is it still running?' }
    }
  })
}

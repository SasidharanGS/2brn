// First-run setup: the IPC the setup wizard needs from the main process. The
// renderer's CSP only allows the local daemon, so probing a local AI server
// (Ollama / LM Studio) and asking Ollama to download a model happen here.
import { app, ipcMain, shell, systemPreferences } from 'electron'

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

  ipcMain.handle('detect-local-ai', async () => {
    const [ollama, lmstudio] = await Promise.all([listModels(OLLAMA), listModels(LM_STUDIO)])
    return { ollama, lmstudio }
  })

  // Downloads can take many minutes, so there's deliberately no timeout.
  ipcMain.handle('ollama-pull', async (_event, model: string) => {
    try {
      const res = await fetch(`${OLLAMA}/api/pull`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model, stream: false }),
      })
      const body = await res.json().catch(() => ({})) as { status?: string; error?: string }
      if (res.ok && body.status === 'success') return { ok: true }
      return { ok: false, error: body.error ?? `Ollama answered HTTP ${res.status}` }
    } catch {
      return { ok: false, error: 'Couldn’t reach Ollama — is it still running?' }
    }
  })
}

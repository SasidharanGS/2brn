// First-run setup wizard: the "done" flag and the providers it offers.

/** Set once the user finishes or skips setup. "Delete all my data" clears
 *  localStorage, which brings the wizard back on a fresh start. */
const SETUP_DONE_KEY = '2brn-setup-done'

export function isSetupDone(): boolean {
  try { return localStorage.getItem(SETUP_DONE_KEY) === '1' } catch { return false }
}

export function markSetupDone(): void {
  try { localStorage.setItem(SETUP_DONE_KEY, '1') } catch {}
}

export const PRIVACY_URL = 'https://github.com/SasidharanGS/2brn/blob/main/PRIVACY.md'
export const OLLAMA_DOWNLOAD_URL = 'https://ollama.com/download'
export const OPENAI_KEYS_URL = 'https://platform.openai.com/api-keys'

// Local apps serve an OpenAI-compatible API, so both providers use the same
// shapes the Settings screen saves for them.
export const OLLAMA_URL = 'http://localhost:11434/v1'
export const LM_STUDIO_URL = 'http://localhost:1234/v1'

/** The model the wizard offers to download into Ollama (size from ollama.com/library):
 *  small enough for most computers. */
export const OLLAMA_STARTER_MODEL = { name: 'llama3.2', size: '2.0 GB' } as const

export const OPENAI_URL = 'https://api.openai.com/v1'
export const OPENAI_CHAT_MODEL = 'gpt-6-luna'

/** The installed models that can write (search models can only search). */
export function chatModels(installed: string[]): string[] {
  return installed.filter(m => !m.includes('embed'))
}

/** True for a loopback URL — a provider on this computer. */
export function isLocalUrl(url: string): boolean {
  try {
    return ['localhost', '127.0.0.1', '[::1]'].includes(new URL(url).hostname)
  } catch {
    return false
  }
}

/** Hostname of a URL, or '' when it isn't one. */
export function hostOf(url: string): string {
  try { return new URL(url).hostname } catch { return '' }
}

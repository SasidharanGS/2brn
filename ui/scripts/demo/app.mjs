// The real UI in a browser, with the invented day in data.mjs in place of the daemon.
// Shared by the film (record.mjs) and the screenshots (../capture-screenshots.mjs).
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { createServer } from 'vite'
import { answer } from './data.mjs'

export const UI = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')

export const THEMES = [...(await readFile(path.join(UI, 'src/themes/index.ts'), 'utf8')).matchAll(/id: '([\w-]+)'/g)].map(m => m[1])

/** Serves the UI without Electron, on any free port. */
export async function serveUi() {
  const server = await createServer({
    configFile: false, root: UI, plugins: [react()], logLevel: 'error',
    server: { hmr: false, watch: null }, // an edit mustn't reload the page half-way
  })
  await server.listen()
  return { url: server.resolvedUrls.local[0].replace(/\/$/, ''), close: () => server.close() }
}

/** Every page of `context` gets a theme, a stand-in for Electron, and the daemon's answers.
 *  `images` holds the screenshots, by capture id. */
export async function fakeDaemon(context, { theme, mode, images = {} }) {
  await context.addInitScript(([theme, mode]) => {
    localStorage.setItem('2brn-skin', theme)
    localStorage.setItem('2brn-theme-mode', mode)
    localStorage.setItem('2brn-setup-done', '1')
    const bridge = {
      getDaemonPort: async () => 7842,
      getApiToken: async () => 'demo',
      getPlatform: async () => 'darwin',
      isDaemonOwned: async () => true,
      getAppVersion: async () => '0.2.0',
    }
    // The grain texture (index.css) is too faint to see here, but makes the files several times bigger
    document.addEventListener('DOMContentLoaded', () =>
      document.head.insertAdjacentHTML('beforeend', '<style>body::after { display: none !important }</style>'))
    window.electronAPI = new Proxy(bridge, { get: (known, name) => known[name] ?? (async () => null) })
  }, [theme, mode])

  await context.route('http://127.0.0.1:7842/**', route => {
    const { pathname } = new URL(route.request().url())
    const image = images[pathname.match(/^\/captures\/(\d+)\/image$/)?.[1]]
    return image ? route.fulfill({ contentType: 'image/jpeg', body: image }) : route.fulfill({ json: answer(pathname) })
  })
}

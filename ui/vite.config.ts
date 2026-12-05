import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import electron from 'vite-plugin-electron'
import { contentSecurityPolicy } from './electron/contentPolicy'

/** Writes the window's content policy into index.html (the dev one for the dev server). */
function contentPolicyMeta(): Plugin {
  let dev = false
  return {
    name: 'content-policy-meta',
    configResolved(config) {
      dev = config.command === 'serve'
    },
    transformIndexHtml: () => [{
      tag: 'meta',
      attrs: { 'http-equiv': 'Content-Security-Policy', content: contentSecurityPolicy(dev) },
      injectTo: 'head-prepend',
    }],
  }
}

export default defineConfig({
  plugins: [
    contentPolicyMeta(),
    react(),
    electron([
      {
        entry: 'electron/main.ts',
        onstart(options) {
          options.startup()
        },
        vite: {
          build: { outDir: 'dist/electron' },
        },
      },
      {
        entry: 'electron/preload.ts',
        onstart(options) {
          options.reload()
        },
        vite: {
          build: { outDir: 'dist/electron' },
        },
      },
    ]),
  ],
  server: {
    port: 5173,
  },
})

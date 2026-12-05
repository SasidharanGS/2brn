import { defineConfig } from 'vitest/config'

// Pure-function unit tests run in a plain Node env (fast, no DOM). Component and
// hook tests are written as `*.test.tsx` and get a jsdom DOM via their own project,
// so the two never pay for each other's setup. (Vitest 4 removed the old
// `environmentMatchGlobs` option; `projects` is its replacement.)
export default defineConfig({
  test: {
    setupFiles: ['./src/test/setup.ts'],
    projects: [
      {
        extends: true,
        test: { name: 'node', environment: 'node', include: ['src/**/*.{test,spec}.ts', 'electron/**/*.{test,spec}.ts', 'gnome-extension/**/*.{test,spec}.ts'] },
      },
      {
        extends: true,
        test: { name: 'jsdom', environment: 'jsdom', include: ['src/**/*.{test,spec}.tsx'] },
      },
    ],
  },
})

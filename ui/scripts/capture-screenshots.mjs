import { chromium } from 'playwright'
import { mkdir, readFile, writeFile } from 'fs/promises'
import path from 'path'
import { fileURLToPath } from 'url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const OUT_DIR = process.env.OUT_DIR ?? path.resolve(__dirname, '../../docs/screenshots')
const BASE_URL = process.env.VITE_URL ?? 'http://localhost:5173'

const TODAY = new Date().toISOString().slice(0, 10)
const NOW = Date.parse(`${TODAY}T14:30:00`) // the page's clock, so a picture doesn't depend on when it's taken
const ago = minutes => new Date(NOW - minutes * 60_000).toISOString()

const SECTIONS = [
  { route: '/',             name: 'home',         hasCalendar: false },
  { route: '/chat',         name: 'chat',         hasCalendar: true  },
  { route: '/journal',      name: 'journal',      hasCalendar: true  },
  { route: '/blog',         name: 'blog',         hasCalendar: true  },
  { route: '/timeline',     name: 'timeline',     hasCalendar: true  },
  { route: '/insights',     name: 'insights',     hasCalendar: true  },
  { route: '/instructions', name: 'instructions', hasCalendar: false },
  { route: '/plugins',      name: 'plugins',      hasCalendar: false },
  { route: '/devices',      name: 'devices',      hasCalendar: false },
  { route: '/settings',     name: 'settings',     hasCalendar: false },
]

const MODES = ['dark', 'light']
const THEMES = [...(await readFile(path.resolve(__dirname, '../src/themes/index.ts'), 'utf8')).matchAll(/id: '([\w-]+)'/g)].map(m => m[1])

const STUB_STATUS = {
  status: 'capturing',
  unavailable_reason: null,
  capture_count_today: 42,
  unclassified_count: 0,
  last_captured_at: ago(0),
  daemon_version: '0.2.0',
}

const STUB_ACTIVITIES = [
  { id: 1, capture_id: 1, started_at: ago(60), summary: 'Working on the 2brn UI', tags: 'coding,react', task_category: 'work', task_category_confidence: 0.95, productivity_state: 'focused', productivity_confidence: 0.9, category_overridden_by_user: false },
  { id: 2, capture_id: 2, started_at: ago(120), summary: 'Reading documentation', tags: 'research', task_category: 'research', task_category_confidence: 0.85, productivity_state: 'productive', productivity_confidence: 0.8, category_overridden_by_user: false },
  { id: 3, capture_id: 3, started_at: ago(180), summary: 'Writing tests for daemon module', tags: 'testing,python', task_category: 'work', task_category_confidence: 0.92, productivity_state: 'focused', productivity_confidence: 0.88, category_overridden_by_user: false },
]

const STUB_JOURNAL = {
  date: TODAY,
  content: `# Journal — ${TODAY}\n\nToday was a productive day focused on the 2brn project. Spent most of the morning implementing the screenshot export feature using Playwright. The work required understanding the Electron + Vite dev server setup and how to mock API responses for headless capture.\n\n## Highlights\n- Implemented Playwright-based screenshot script\n- Mocked all daemon API endpoints\n- Captured every screen in light and dark\n\n## Tomorrow\n- Review generated screenshots\n- Share with design team for feedback`,
  generated_at: new Date().toISOString(),
  edited_by_user: false,
}

const STUB_BLOG = {
  date: TODAY,
  content: `# Building a Local-First Second Brain\n\nI've been working on 2brn, a desktop app that continuously captures your screen, runs OCR, and uses AI to build a rich activity history — all stored locally.\n\n## Why Local-First?\n\nPrivacy matters. Your screen captures contain sensitive information: code, emails, documents. By keeping everything on-device with AES-256-GCM encryption, you own your data completely.\n\n## The Architecture\n\nThe system has two main components: a FastAPI daemon that handles capture and inference, and an Electron/React UI for exploration. They communicate over a loopback HTTP API on port 7842.\n\n## What's Next\n\nI'm working on a plugin system that lets MCP servers react to your activity in real time. Stay tuned!`,
  generated_at: new Date().toISOString(),
  edited_by_user: false,
}

const STUB_INSIGHTS_SUMMARY = {
  period: 'day',
  date: TODAY,
  range: { start: TODAY, end: TODAY, span_days: 1 },
  observed_seconds: 23400,
  categories: [
    { task_category: 'work', seconds: 15600, pct: 66.7 },
    { task_category: 'research', seconds: 4440, pct: 19.0 },
    { task_category: 'communication', seconds: 2220, pct: 9.5 },
    { task_category: 'other', seconds: 1140, pct: 4.9 },
  ],
  productivity_states: [
    { productivity_state: 'focused', count: 22, pct: 52.4 },
    { productivity_state: 'productive', count: 14, pct: 33.3 },
    { productivity_state: 'distracted', count: 4, pct: 9.5 },
    { productivity_state: 'idle', count: 2, pct: 4.8 },
  ],
  top_apps: [
    { app_name: 'Visual Studio Code', count: 24, seconds: 13380, pct: 57.1 },
    { app_name: 'Terminal', count: 10, seconds: 5580, pct: 23.8 },
    { app_name: 'Safari', count: 6, seconds: 3360, pct: 14.3 },
    { app_name: 'Slack', count: 2, seconds: 1080, pct: 4.8 },
  ],
  // Deterministic so re-captures stay pixel-comparable
  hourly_heatmap: [0, 0, 0, 0, 0, 0, 0, 8, 22, 64, 58, 41, 17, 33, 52, 71, 47, 24, 9, 0, 4, 2, 0, 0]
    .map((pct, hour) => ({
      hour,
      pct,
      dominant_state: pct > 0 ? 'focused' : null,
      by_state_pct: { focused: 0.6, productive: 0.3, distracted: 0.1 },
    })),
  comparison: {
    baseline_label: '7-day average',
    active: { current_pct: 85.7, baseline_pct: 78.2 },
    productive: { current_pct: 85.7, baseline_pct: 72.1 },
    distracted: { current_pct: 9.5, baseline_pct: 18.3 },
  },
  recurring_activities: [
    { canonical_summary: 'Writing TypeScript code in VS Code', pct: 45.2, occurrences: 19, variant_count: 3, approx_seconds: 1500 },
    { canonical_summary: 'Running terminal commands', pct: 23.8, occurrences: 10, variant_count: 2, approx_seconds: 600 },
    { canonical_summary: 'Browsing documentation', pct: 14.3, occurrences: 6, variant_count: 4, approx_seconds: 900 },
  ],
}

const STUB_SETTINGS = {
  chat_provider: { type: 'openai', base_url: 'https://api.openai.com/v1', model: 'gpt-4o' },
  has_chat_key: true,
  secret_store_available: true,
  capture_interval_seconds: 60,
  change_cooldown_seconds: 10,
  max_idle_tick_seconds: 300,
  similarity_threshold: 0.92,
  purge_months: 3,
  paused: false,
  blog_mirror_enabled: false,
  screenshot_encryption_enabled: false,
  screenshot_encryption_locked: false,
  lan_access: false,
  journal_schedule: { hour: 22, minute: 0 },
  blog_schedule: { frequency: 'daily', hour: 23, minute: 0, day: 1, days_of_week: [] },
  joplin_enabled: false,
  joplin_db_path: '',
}

const STUB_DEBUG_STATUS = {
  daemon: { status: 'capturing', capture_count_today: 42, last_captured_at: new Date().toISOString(), paused: false },
  gateway: { url: 'https://api.openai.com/v1', reachable: true, model: 'gpt-4o' },
  search_index: { activity_memories: 420, note_memories: 15 },
  last_error: null,
}

const STUB_SESSIONS = {
  capture_count: 42,
  waiting_count: 0,
  gap_split_seconds: 180,
  // The same day as STUB_INSIGHTS_SUMMARY: start and length in minutes
  blocks: [
    ['07:53', 18, 'Slack', 'communication', 'Catching up with the team'],
    ['08:11', 80, 'Visual Studio Code', 'work', 'Writing tests for daemon module'],
    ['09:31', 37, 'Safari', 'research', 'Reading documentation'],
    ['10:08', 70, 'Visual Studio Code', 'work', 'Building the timeline'],
    ['11:18', 37, 'Terminal', 'work', 'Running the test suite'],
    ['11:55', 19, 'Safari', 'communication', 'Answering mail'],
    ['12:21', 19, 'Terminal', 'other', 'Tidying old files'],
    ['12:40', 37, 'Terminal', 'research', 'Trying out a query'],
    ['13:17', 73, 'Visual Studio Code', 'work', 'Working on the 2brn UI'],
  ].map(([start, minutes, app_name, task_category, summary]) => ({
    start: new Date(`${TODAY}T${start}:00`).toISOString(),
    end: new Date(Date.parse(`${TODAY}T${start}:00`) + minutes * 60_000).toISOString(),
    duration_seconds: minutes * 60, monitor_index: 0, app_name, task_category, summary,
  })),
  totals: { observed_seconds: 23400, by_category: { work: 15600, research: 4440, communication: 2220, other: 1140 } },
}

const STUB_LOGS = {
  lines: [
    { ts: '09:53:04', level: 'INFO', msg: 'capture #42 saved' },
    { ts: '09:53:05', level: 'INFO', msg: 'ocr ok — 1240 chars' },
    { ts: '09:53:07', level: 'INFO', msg: 'inference → focused / work' },
    { ts: '09:53:08', level: 'INFO', msg: 'search index: up to date' },
  ],
}

function stubResponse(url) {
  const p = new URL(url).pathname
  if (p === '/status') return STUB_STATUS
  if (p === '/activities/dates') return [TODAY]
  if (p === '/activities') return STUB_ACTIVITIES
  if (p === '/chat/conversations') return []
  if (p === '/devices') return []
  if (p === '/connection-info') return { hostname: 'my-mac', port: 7842, lan_access: false, lan_configured: false, lan_urls: [] }
  if (p.match(/^\/journal\//)) return STUB_JOURNAL
  if (p.match(/^\/blog\//)) return STUB_BLOG
  if (p.startsWith('/insights/summary')) return STUB_INSIGHTS_SUMMARY
  if (p === '/settings') return STUB_SETTINGS
  if (p === '/settings/exclusions' || p === '/settings/seen-apps') return []
  if (p.startsWith('/settings')) return STUB_SETTINGS
  if (p.startsWith('/instructions')) return []
  if (p.startsWith('/plugins')) return []
  if (p.startsWith('/plugin-rules')) return []
  if (p.startsWith('/sessions')) return STUB_SESSIONS
  if (p.startsWith('/logs')) return STUB_LOGS
  if (p.startsWith('/debug/status')) return STUB_DEBUG_STATUS
  return {}
}

async function setupMocks(page, theme, mode) {
  await page.clock.setFixedTime(NOW)

  // Stand in for the Electron bridge and choose the theme, before the page loads
  await page.addInitScript(([theme, mode]) => {
    localStorage.setItem('2brn-skin', theme)
    localStorage.setItem('2brn-theme-mode', mode)
    const bridge = {
      getDaemonPort: async () => 7842,
      getApiToken: async () => 'mock-token',
      getPlatform: async () => 'darwin',
      isDaemonOwned: async () => true,
      getAppVersion: async () => '0.2.0',
    }
    window.electronAPI = new Proxy(bridge, { get: (known, name) => known[name] ?? (async () => null) })
  }, [theme, mode])

  // Intercept all daemon API calls (127.0.0.1:7842)
  await page.route('http://127.0.0.1:7842/**', async (route) => {
    const url = route.request().url()
    const method = route.request().method()
    if (method === 'GET' || method === 'POST' || method === 'PUT' || method === 'PATCH' || method === 'DELETE') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(stubResponse(url)),
      })
    } else {
      await route.continue()
    }
  })
}

async function capture(page, filePath) {
  await page.mouse.move(0, 0) // no hover on the button just clicked
  await page.waitForTimeout(700)
  await page.screenshot({ path: filePath, fullPage: false })
  console.log('  saved:', path.relative(process.cwd(), filePath))
}

async function run() {
  await mkdir(OUT_DIR, { recursive: true })

  const browser = await chromium.launch({ headless: true })
  const gallery = []

  let errors = 0
  for (const theme of THEMES) {
    for (const mode of MODES) {
      console.log(`\n=== ${theme} / ${mode} ===`)
      const context = await browser.newContext({ viewport: { width: 1280, height: 800 } })
      const page = await context.newPage()
      page.on('pageerror', err => {
        errors++
        console.error(`  [pageerror ${theme}/${mode} ${page.url()}]`, String(err).slice(0, 200))
      })
      await setupMocks(page, theme, mode)

      const shoot = async (section, variant) => {
        const file = `${section}--${variant}--${theme}-${mode}.png`
        await capture(page, path.join(OUT_DIR, file))
        if (await page.getByText('Something went wrong').count()) { // a crash the app caught
          errors++
          console.error('  the screen crashed')
        }
        gallery.push({ file, section, variant, theme, mode })
      }
      const toggle = name => page.getByRole('button', { name, exact: true }).click()

      for (const { route, name, hasCalendar } of SECTIONS) {
        await page.goto(`${BASE_URL}/#${route}`, { waitUntil: 'networkidle' })
        await page.reload({ waitUntil: 'networkidle' }) // a new hash alone keeps the panels as they were
        if (hasCalendar) { // it starts open
          await shoot(name, 'calendar-open')
          await toggle('calendar')
        }
        await shoot(name, 'default')
        if (name === 'home') {
          await toggle('debug')
          await shoot(name, 'debug-panel')
        }
      }
      await context.close()
    }
  }

  await browser.close()
  await generateGallery(gallery)
  console.log('\nDone!')
  console.log('Gallery:', path.join(OUT_DIR, 'index.html'))
  console.log('Images:', gallery.length)
  if (errors) throw new Error(`${errors} error(s), see above`)
}

async function generateGallery(items) {
  const sections = [...new Set(items.map(i => i.section))]

  const sectionBlocks = sections.map(s => {
    const sectionItems = items.filter(i => i.section === s)
    const thumbs = sectionItems.map(i => `
      <figure style="margin:0">
        <a href="${i.file}" target="_blank">
          <img src="${i.file}" alt="${i.file}" loading="lazy" style="width:100%;border-radius:8px;border:1px solid #2a2a3a;display:block;transition:opacity .2s" onmouseover="this.style.opacity='.8'" onmouseout="this.style.opacity='1'">
        </a>
        <figcaption style="font-size:11px;color:#666;margin-top:6px;font-family:monospace">${i.variant} · ${i.theme} · ${i.mode}</figcaption>
      </figure>`).join('\n')

    return `
    <section style="margin-bottom:48px">
      <h2 style="text-transform:capitalize;font-size:18px;border-bottom:1px solid #222;padding-bottom:10px;margin-bottom:20px;color:#c0c0d0">${s}</h2>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(380px,1fr));gap:20px">
        ${thumbs}
      </div>
    </section>`
  }).join('\n')

  const html = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>2brn — Screenshot Gallery</title>
  <style>
    * { box-sizing: border-box; }
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0a0a0f; color: #e0e0e0; padding: 40px 32px; max-width: 1440px; margin: 0 auto; }
    h1 { font-size: 28px; font-weight: 600; letter-spacing: -0.5px; margin-bottom: 8px; }
    .meta { color: #555; font-size: 13px; margin-bottom: 40px; font-family: monospace; }
    img { cursor: pointer; }
  </style>
</head>
<body>
  <h1>2<span style="color:#818cf8">brn</span> — Screenshot Gallery</h1>
  <p class="meta">Generated ${new Date().toISOString()} · ${items.length} images</p>
  ${sectionBlocks}
</body>
</html>`

  await writeFile(path.join(OUT_DIR, 'index.html'), html)
}

run().catch(err => { console.error(err); process.exit(1) })

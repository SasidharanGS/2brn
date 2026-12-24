// Takes docs/screenshots/: every page in every theme, light and dark, with made-up data.
import { chromium } from 'playwright'
import { mkdir, writeFile } from 'fs/promises'
import path from 'path'
import { fakeDaemon, serveUi, THEMES, UI } from './demo/app.mjs'
import { NOW } from './demo/data.mjs'

const OUT_DIR = process.env.OUT_DIR ?? path.resolve(UI, '../docs/screenshots')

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

async function capture(page, filePath) {
  await page.mouse.move(0, 0) // no hover on the button just clicked
  await page.waitForTimeout(700)
  await page.screenshot({ path: filePath, fullPage: false })
  console.log('  saved:', path.relative(process.cwd(), filePath))
}

async function run() {
  await mkdir(OUT_DIR, { recursive: true })

  const { url, close } = await serveUi()
  const browser = await chromium.launch({ headless: true })
  let errors = 0

  const takeAll = async (theme, mode) => {
    const taken = []
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, timezoneId: 'UTC', locale: 'en-GB' })
    await fakeDaemon(context, { theme, mode })
    const page = await context.newPage()
    page.on('pageerror', err => {
      errors++
      console.error(`  [pageerror ${theme}/${mode} ${page.url()}]`, String(err).slice(0, 200))
    })
    await page.clock.setFixedTime(new Date(NOW)) // so a picture doesn't depend on when it's taken

    const shoot = async (section, variant) => {
      const file = `${section}--${variant}--${theme}-${mode}.png`
      await capture(page, path.join(OUT_DIR, file))
      if (await page.getByText('Something went wrong').count()) { // a crash the app caught
        errors++
        console.error(`  the screen crashed: ${file}`)
      }
      taken.push({ file, section, variant, theme, mode })
    }
    const toggle = name => page.getByRole('button', { name, exact: true }).click()

    for (const { route, name, hasCalendar } of SECTIONS) {
      await page.goto(`${url}/#${route}`, { waitUntil: 'networkidle' })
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
    return taken
  }
  // All looks at once: most of the time goes on waiting for pages to settle
  const gallery = (await Promise.all(THEMES.flatMap(theme => MODES.map(mode => takeAll(theme, mode))))).flat()

  await browser.close()
  await close()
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

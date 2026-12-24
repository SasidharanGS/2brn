// Records the README demo: docs/demo/2brn-demo.gif (short) and 2brn-demo.mp4 (longer).
//   pnpm demo            both
//   pnpm demo gif|mp4    one of them
//   pnpm demo stills     one PNG per scene into docs/demo/stills, to check a change quickly
// Needs ffmpeg on the PATH (or FFMPEG=/path/to/ffmpeg).
//
// It films the real UI with the invented day in data.mjs. The page's clock is stopped and
// moved on one frame at a time, so a slow computer doesn't make a jerky film.
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdir } from 'node:fs/promises'
import path from 'node:path'
import { chromium } from 'playwright'
import { fakeDaemon, serveUi, THEMES, UI } from './app.mjs'
import { ANSWER_EVENTS, NOW, QUESTION } from './data.mjs'

const OUT = process.env.OUT_DIR ?? path.resolve(UI, '../docs/demo')
const FFMPEG = process.env.FFMPEG ?? 'ffmpeg'
const only = process.argv[2]

const ENCODE = {
  mp4: { fps: 30, args: ['-c:v', 'libx264', '-crf', '20', '-preset', 'slow', '-pix_fmt', 'yuv420p', '-movflags', '+faststart'] },
  // 12.5 frames a second is a whole number of GIF time units (8/100 s)
  gif: { fps: 12.5, png: true, args: ['-filter_complex', 'scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle', '-loop', '0'] },
}

// ── The film ──────────────────────────────────────────────────────────────────

const FULL = { zoom: 1620 / 1240, x: 0, y: 0 }
const PAGE = { zoom: 1.55, x: 196, y: 64 } // without the sidebar

/** `short` is the GIF: fewer scenes, shorter pauses, straight to the point. */
async function film(d, short) {
  const pause = ms => d.play(short ? ms * 0.6 : ms)

  if (!short) {
    d.set({ big: '<h1>What did you do last Tuesday?</h1>', bigIn: 0 })
    await d.play(400, { bigIn: 1 })
    await d.play(1700)
    d.set({ frame: 0 })
    await d.play(350, { bigIn: 0 })
  }

  // What 2brn does while you work
  d.set({ desk: 1, app: 0 })
  const shots = short ? ['article'] : ['article', 'plan', 'prices']
  for (const [i, screen] of shots.entries()) {
    d.set({ screen, read: 0, note: 0 })
    if (i === 0) {
      await d.caption('2brn takes screenshots while you work,')
      await d.play(short ? 0 : 550, { frame: 1 })
    }
    await pause(i === 0 ? 700 : 350)
    d.set({ flash: 0.85 })
    await d.play(320, { flash: 0 })
    if (i === 0) await d.caption(short ? 'and writes down what you did.' : 'reads the text on them,')
    await d.play(i === 0 ? 900 : 550, { read: 1 })
    if (i === 0 && !short) await d.caption('and writes down what you did.')
    await d.play(300, { note: 1 })
    await d.still(`capture-${screen}`)
    await d.play(i === 0 ? 1500 : 1000)
  }

  // Home
  d.set({ cursor: 0, cx: 640, cy: 420, ...FULL })
  await d.play(350, { desk: 0, app: 1 })
  await d.caption('Your day at a glance')
  await d.still('home')
  await pause(short ? 1500 : 2200)

  // Timeline
  await d.play(250, { cursor: 1 })
  await d.click('a[aria-label="timeline"]')
  await d.caption('and hour by hour')
  await pause(300)
  await d.play(900, { ...PAGE, cursor: 0 })
  await pause(500)
  await d.scroll('.k-tl-list', 330, short ? 1100 : 2000)
  await d.still('timeline')
  await pause(700)

  // Insights
  if (!short) {
    await d.play(700, { ...FULL, cursor: 1 })
    await d.click('a[aria-label="insights"]')
    await d.caption('See where the time went')
    await pause(600)
    await d.play(900, { ...PAGE, cursor: 0 })
    await d.still('insights')
    await pause(1700)
    await d.scroll('.k-ins-grid', 260, 1200)
    await pause(900)
  }

  // Journal
  await d.play(short ? 500 : 700, { ...FULL, cursor: 1 })
  await d.click('a[aria-label="journal"]')
  await d.caption('A journal that writes itself')
  await pause(300)
  await d.play(800, { zoom: 1.75, x: 258, y: 90, cursor: 0 })
  await d.still('journal')
  await pause(1200)
  await pause(1000)

  // Chat
  await d.play(short ? 500 : 700, { ...FULL, cursor: 1 })
  await d.click('a[aria-label="chat"]')
  await d.caption('Ask about anything you’ve seen')
  await d.play(700, { ...PAGE, y: 103, cursor: 0 }) // down to the question box
  await d.type('textarea', QUESTION, short ? 28 : 45)
  await pause(250)
  await d.press('textarea', 'Enter')
  await d.play(700, PAGE)
  await d.until('.k-sources-toggle')
  await d.still('chat-answer')
  await pause(1300)
  await d.play(400, { cursor: 1 })
  await d.click('.k-sources-toggle')
  await d.play(500, { cursor: 0 })
  await d.scroll('.k-chat-msgs', 400, 500)
  await d.still('chat-sources')
  await d.play(short ? 1900 : 2600)

  // Themes
  if (!short) {
    await d.play(600, FULL)
    await d.caption('Pick the look you like')
    await d.play(500)
    for (const theme of THEMES.slice(1)) {
      await d.theme(theme)
      await d.play(200)
      await d.still(`theme-${theme}`)
      await d.play(1400)
    }
  }

  // Close
  if (!short) {
    d.set({ big: '<p><strong>Your screenshots stay on your computer.</strong><br>Use a local AI model and the text on them does too.</p>' })
    await d.play(400, { bigIn: 1 })
    await d.still('privacy')
    await d.play(2600)
  }
  d.set({ big: '<h1>2<b>brn</b></h1><p><strong>Free and open source</strong><br>Mac, with Windows and Linux in preview<br>github.com/SasidharanGS/2brn</p>' })
  await d.play(300, { bigIn: 1 })
  await d.still('end')
  await d.play(short ? 1900 : 3200)
}

// ── The director: turns the film into frames ──────────────────────────────────

const ease = t => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2)

class Director {
  state = {
    caption: '', captionIn: 0, big: '', bigIn: 0, frame: 1,
    desk: 0, screen: null, read: 0, flash: 0, note: 0,
    app: 0, ...FULL, cursor: 0, cx: 0, cy: 0, click: 0,
  }

  constructor(page, { fps, write, still }) {
    Object.assign(this, { page, ms: 1000 / fps, write, still })
    this.owed = 0
  }

  set(values) { Object.assign(this.state, values) }

  /** Moves to `to` over `ms`, or just lets time pass. */
  async play(ms, to = {}) {
    const from = { ...this.state }
    this.owed += ms / this.ms // part frames carry over, so lengths add up
    const frames = Math.floor(this.owed)
    this.owed -= frames
    for (let i = 1; i <= frames; i++) {
      for (const key in to) this.state[key] = from[key] + (to[key] - from[key]) * ease(i / frames)
      await this.frame()
    }
    this.set(to)
  }

  async frame() {
    await this.page.clock.runFor(this.ms)
    await this.page.evaluate(async ([state, ms]) => {
      await new Promise(done => { const c = new MessageChannel(); c.port1.onmessage = done; c.port2.postMessage(0) }) // let React draw
      stage.animate(ms)
      stage.render(state)
    }, [this.state, this.ms])
    await this.write(this.page)
  }

  async caption(text) {
    if (this.state.captionIn) await this.play(130, { captionIn: 0 })
    this.set({ caption: text })
    await this.play(260, { captionIn: 1 })
  }

  goTo(route) {
    return this.page.evaluate(r => { stage.app().defaultView.location.hash = `#/${r}` }, route)
  }

  theme(name) {
    return this.page.evaluate(t => { stage.app().documentElement.dataset.theme = t }, name)
  }

  async click(selector) {
    const to = await this.page.evaluate(s => {
      const r = stage.app().querySelector(s).getBoundingClientRect()
      return { cx: r.x + Math.min(r.width / 2, 70), cy: r.y + r.height / 2 }
    }, selector)
    await this.play(600, to)
    await this.page.evaluate(s => stage.app().querySelector(s).click(), selector)
    await this.play(280, { click: 1 })
    this.set({ click: 0 })
  }

  async type(selector, text, msPerKey) {
    const box = this.page.frameLocator('iframe').locator(selector)
    await box.evaluate(el => el.focus())
    for (const key of text) {
      await this.page.keyboard.insertText(key)
      await this.play(msPerKey)
    }
  }

  press(selector, key) {
    return this.page.frameLocator('iframe').locator(selector).evaluate((el, key) =>
      el.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })), key)
  }

  /** Lets time pass until something appears. */
  async until(selector) {
    for (let waited = 0; waited < 15000; waited += 200) {
      if (await this.page.evaluate(s => !!stage.app().querySelector(s), selector)) return
      await this.play(200)
    }
    throw new Error(`${selector} never appeared`)
  }

  /** Scrolls whatever scrolls around `selector` down by up to `by` pixels. */
  async scroll(selector, by, ms) {
    const move = this.page.evaluateHandle(([s, by]) => {
      let el = stage.app().querySelector(s)
      const scrolls = e => e.scrollHeight > e.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(e).overflowY)
      while (el && !scrolls(el)) el = el.parentElement
      if (!el) return () => {}
      const from = el.scrollTop
      return t => { el.scrollTop = from + by * t }
    }, [selector, by])
    const frames = Math.round(ms / this.ms)
    for (let i = 1; i <= frames; i++) {
      await (await move).evaluate((go, t) => go(t), ease(i / frames))
      await this.frame()
    }
  }
}

// ── Setting up ────────────────────────────────────────────────────────────────

async function openStage(browser, url, images) {
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, timezoneId: 'UTC', locale: 'en-GB', colorScheme: 'dark' })
  const page = await context.newPage()
  page.on('pageerror', e => { throw e })
  await page.clock.install({ time: new Date(NOW) })

  await fakeDaemon(context, { theme: THEMES[0], mode: 'dark', images })
  await context.addInitScript(events => {
    // The chat answer arrives in pieces, on the film's clock
    const real = window.fetch.bind(window)
    window.fetch = (input, init) => {
      if (!String(input).endsWith(':7842/chat')) return real(input, init)
      const text = new TextEncoder()
      return Promise.resolve(new Response(new ReadableStream({
        async start(stream) {
          for (const [wait, event] of events) {
            await new Promise(done => setTimeout(done, wait))
            stream.enqueue(text.encode(`data: ${JSON.stringify(event)}\n\n`))
          }
          stream.close()
        },
      })))
    }
  }, ANSWER_EVENTS)

  await page.goto(`${url}/scripts/demo/stage.html`)
  await page.evaluate(() => stage.load('/#/'))
  return page
}

/** Visits each page once, so nothing in the film shows "Loading…". */
async function warmUp(page, director) {
  for (const route of ['timeline', 'insights', 'journal', 'chat', '']) {
    await director.goTo(route)
    for (let i = 0; i < 15; i++) {
      await page.clock.runFor(100)
      await page.waitForTimeout(20)
    }
    // The film needs the width: close the calendar, on the first page that has one
    await page.evaluate(() => stage.app().querySelector('button[aria-label="calendar"][aria-pressed="true"]')?.click())
  }
}

function encoder(file, { fps, args }) {
  const ffmpeg = spawn(FFMPEG, ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', String(fps), '-i', '-', ...args, file], { stdio: ['pipe', 'inherit', 'inherit'] })
  const closed = new Promise((done, fail) => {
    ffmpeg.on('error', () => fail(new Error(`Can't run "${FFMPEG}". Install ffmpeg, or set FFMPEG to its path.`)))
    ffmpeg.on('close', code => (code ? fail(new Error(`ffmpeg stopped with code ${code}`)) : done()))
  })
  return {
    write: async png => { if (!ffmpeg.stdin.write(png)) await Promise.race([once(ffmpeg.stdin, 'drain'), closed]) },
    end: () => { ffmpeg.stdin.end(); return closed },
  }
}

const { url, close } = await serveUi()
const browser = await chromium.launch()
try {
  await mkdir(OUT, { recursive: true })
  // The screenshots behind the chat's sources are the mock desktop itself
  const images = {}
  const setup = await openStage(browser, url, images)
  for (const [id, screen] of [[1, 'article'], [2, 'plan']]) {
    await new Director(setup, { fps: 30, write: async () => {} }).frame()
    await setup.evaluate(state => stage.render(state), { ...new Director(setup, { fps: 30 }).state, desk: 1, screen })
    images[id] = await setup.locator('#frame').screenshot({ type: 'jpeg', quality: 85 })
  }
  await setup.close()

  for (const kind of only ? [only] : ['gif', 'mp4']) {
    const stills = kind === 'stills'
    const { fps, png } = ENCODE[kind] ?? { fps: 10 }
    const out = stills ? null : encoder(path.join(OUT, `2brn-demo.${kind}`), ENCODE[kind])
    const page = await openStage(browser, url, images)
    const cdp = await page.context().newCDPSession(page)
    const shoot = async () => Buffer.from((await cdp.send('Page.captureScreenshot', png ? { format: 'png', optimizeForSpeed: true } : { format: 'jpeg', quality: 95 })).data, 'base64')
    let frames = 0
    if (stills) await mkdir(path.join(OUT, 'stills'), { recursive: true })
    const director = new Director(page, {
      fps,
      write: async () => { frames++; if (out) await out.write(await shoot()) },
      still: async name => { if (stills) await page.screenshot({ path: path.join(OUT, 'stills', `${name}.png`) }) },
    })
    await warmUp(page, director)
    await film(director, kind === 'gif')
    await out?.end()
    await page.context().close()
    console.log(`${kind}: ${frames} frames, ${frames / fps} s`)
  }
} finally {
  await browser.close()
  await close()
}

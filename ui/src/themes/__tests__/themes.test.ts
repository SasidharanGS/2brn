import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { THEMES } from '..'

// What docs/theming.md promises: a theme is one file that sets every colour the app needs,
// and nothing else in the app knows its name.

const SRC = join(__dirname, '../..')
const read = (file: string) => readFileSync(join(SRC, file), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
const shared = (readdirSync(SRC, { recursive: true }) as string[])
  .map(file => file.replaceAll('\\', '/'))
  .filter(file => /\.(tsx?|css)$/.test(file) && !/^themes\/|__tests__/.test(file))

const tokens = (css: string) => new Map([...css.matchAll(/(--k-[\w-]+):\s*([^;]+);/g)].map(m => [m[1], m[2]]))
const usedIn = (css: string) => [...css.matchAll(/var\((--k-[\w-]+)[,)]/g)].map(m => m[1])
const base = tokens(read('theme/tokens.css'))
/** The tokens the app uses and tokens.css leaves to the themes. --k-c-text is set where it's used. */
const palette = [...new Set(shared.flatMap(file => usedIn(read(file))))].filter(t => !base.has(t) && t !== '--k-c-text')

type Rgba = number[]

function color(value: string, own: Map<string, string>, mode: 0 | 1): Rgba {
  const pair = /^light-dark\((#\w+|\w+\([^)]*\)|\w+),\s*(.+)\)$/.exec(value)
  if (pair) return color(pair[mode + 1], own, mode)
  const token = /^var\((--k-[\w-]+)\)$/.exec(value)
  if (token) return color(own.get(token[1]) ?? base.get(token[1]) ?? '', own, mode)
  if (value === 'transparent') return [0, 0, 0, 0]
  const rgba = /^rgba?\((.+)\)$/.exec(value)
  if (rgba) return [...rgba[1].split(',').map(Number), 1].slice(0, 4)
  const hex = /^#(..)(..)(..)$/.exec(value)
  if (hex) return [...hex.slice(1).map(h => parseInt(h, 16)), 1]
  throw new Error(`write "${value}" as #rrggbb, rgba(), transparent, var() or light-dark()`)
}

const over = (top: Rgba, under: Rgba): Rgba => [...top.slice(0, 3).map((c, i) => c * top[3] + under[i] * (1 - top[3])), 1]
const luminance = (c: Rgba) => c.slice(0, 3)
  .map(v => v / 255).map(v => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
  .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0)
/** WCAG contrast: 4.5 is the least for text this size. */
function contrast(text: Rgba, page: Rgba) {
  const [dark, light] = [luminance(over(text, page)), luminance(page)].sort((a, b) => a - b)
  return (light + 0.05) / (dark + 0.05)
}

it('has one CSS file for each theme in the list', () => {
  const files = readdirSync(join(SRC, 'themes')).filter(file => file.endsWith('.css'))
  expect(files.sort()).toEqual(THEMES.map(t => `${t.id}.css`).sort())
})

describe.each(THEMES.map(t => t.id))('%s', id => {
  const css = read(`themes/${id}.css`)
  const own = tokens(css)

  it('sets every colour, and only tokens that exist', () => {
    expect(css).toContain(`:root[data-theme='${id}']`)
    expect(palette.filter(t => !own.has(t))).toEqual([])
    expect([...own.keys(), ...usedIn(css)].filter(t => !base.has(t) && !palette.includes(t))).toEqual([])
  })

  it('leaves text sizes, spacing and position to the shared layout', () => {
    const layout = tokens(read('theme/tokens.css').split('--k-text-hero')[1])
    expect([...own.keys()].filter(t => t === '--k-text-hero' || layout.has(t))).toEqual([])
    // an icon may be scaled to match the others
    const rules = css.replace(/[^{};]*icon[^{};]*\{[^}]*\}/g, '')
    const moves = /(?<![\w-])(font-size|letter-spacing|line-height|(min-|max-)?(width|height)|padding|margin|gap|display|position|flex|grid|align|justify)[\w-]*\s*:[^;}]*/g
    expect(rules.match(moves) ?? []).toEqual([])
  })

  it.each([['light', 0], ['dark', 1]] as const)('has readable text in %s mode', (_, mode) => {
    const get = (name: string) => color(`var(--k-${name})`, own, mode)
    const card = over(get('surface'), get('bg'))
    const pages = { bg: get('bg'), surface: card, 'surface-2': over(get('surface-2'), card), 'input-bg': over(get('input-bg'), card) }
    const pairs: [string, Rgba, string, Rgba][] = Object.entries(pages).flatMap(([on, page]) =>
      ['fg', 'muted', 'dim', 'accent', 'ok', 'warn', 'danger'].map(t => [t, get(t), on, page] as [string, Rgba, string, Rgba]))
    for (const fill of ['accent', 'accent-hover']) pairs.push(['on-accent', get('on-accent'), fill, get(fill)])
    const faint = pairs.filter(([, text, , page]) => contrast(text, page) < 4.5).map(([t, text, on, page]) => `${t} on ${on}: ${contrast(text, page)}`)
    expect(faint).toEqual([])
  })
})

it('names no theme outside themes/', () => {
  const name = new RegExp(`\\[data-theme|['"\`](${THEMES.map(t => t.id).join('|')})['"\`]`)
  expect(shared.filter(file => name.test(read(file)))).toEqual([])
})

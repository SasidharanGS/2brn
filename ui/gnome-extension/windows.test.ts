import { describe, expect, it } from 'vitest'
// @ts-expect-error: plain JS shipped as-is in the GNOME extension, no type declarations
import { visibleWindows } from './2brn@sasidharangs.github.io/windows.js'

const ACTIVE = { name: 'workspace 1' }
const OTHER = { name: 'workspace 2' }

/** A stand-in for Meta.Window. */
function window(opts: {
  wmClass?: string | null
  title?: string | null
  rect?: [number, number, number, number]
  monitor?: number
  showing?: boolean
  workspace?: object | 'all'
}) {
  const [x, y, width, height] = opts.rect ?? [0, 0, 800, 600]
  return {
    get_wm_class: () => opts.wmClass === undefined ? 'firefox' : opts.wmClass,
    get_title: () => opts.title === undefined ? 'Example' : opts.title,
    get_frame_rect: () => ({ x, y, width, height }),
    get_monitor: () => opts.monitor ?? 0,
    showing_on_its_workspace: () => opts.showing ?? true,
    located_on_workspace: (ws: object) => (opts.workspace ?? ACTIVE) === 'all' || (opts.workspace ?? ACTIVE) === ws,
  }
}

const names: Record<string, string> = { firefox: 'Firefox', 'org.keepassxc.KeePassXC': 'KeePassXC' }
const appName = (w: ReturnType<typeof window>) => names[w.get_wm_class() ?? ''] ?? ''

describe('visibleWindows', () => {
  it('reports each showing window front to back, with its app, title, frame and monitor', () => {
    const back = window({ title: 'Docs', rect: [0, 0, 1920, 1080] })
    const front = window({ wmClass: 'org.keepassxc.KeePassXC', title: 'Passwords', rect: [1920, 40, 600, 400], monitor: 1 })
    expect(visibleWindows([back, front], ACTIVE, front, appName)).toEqual([
      { app: 'KeePassXC', wm_class: 'org.keepassxc.KeePassXC', title: 'Passwords', x: 1920, y: 40, width: 600, height: 400, monitor: 1, focused: true },
      { app: 'Firefox', wm_class: 'firefox', title: 'Docs', x: 0, y: 0, width: 1920, height: 1080, monitor: 0, focused: false },
    ])
  })

  it('leaves out minimised windows and windows on other workspaces', () => {
    const minimised = window({ title: 'minimised', showing: false })
    const elsewhere = window({ title: 'elsewhere', workspace: OTHER })
    const everywhere = window({ title: 'on every workspace', workspace: 'all' })
    expect(visibleWindows([minimised, elsewhere, everywhere], ACTIVE, null, appName).map((w: { title: string }) => w.title))
      .toEqual(['on every workspace'])
  })

  it('reports a missing class or title as empty text', () => {
    const bare = window({ wmClass: null, title: null })
    expect(visibleWindows([bare], ACTIVE, null, appName)[0]).toMatchObject({ app: '', wm_class: '', title: '' })
  })
})

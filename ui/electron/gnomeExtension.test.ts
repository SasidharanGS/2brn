import * as fs from 'fs'
import * as os from 'os'
import * as path from 'path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import {
  UUID, formatStringList, gnomeExtensionState, installGnomeExtension, installedDir, isGnomeWayland,
  parseStringList, type Run,
} from './gnomeExtension'

describe('isGnomeWayland', () => {
  it.each([
    [{ XDG_SESSION_TYPE: 'wayland', XDG_CURRENT_DESKTOP: 'GNOME' }, true],
    [{ XDG_SESSION_TYPE: 'wayland', XDG_CURRENT_DESKTOP: 'ubuntu:GNOME' }, true],
    [{ WAYLAND_DISPLAY: 'wayland-0', XDG_CURRENT_DESKTOP: 'GNOME-Classic:GNOME' }, true],
    [{ XDG_SESSION_TYPE: 'x11', XDG_CURRENT_DESKTOP: 'ubuntu:GNOME' }, false],
    [{ XDG_SESSION_TYPE: 'wayland', XDG_CURRENT_DESKTOP: 'KDE' }, false],
    [{}, false],
  ])('%o → %s', (env, expected) => {
    expect(isGnomeWayland(env)).toBe(expected)
  })
})

describe('installedDir', () => {
  it('is under ~/.local/share, or $XDG_DATA_HOME when set', () => {
    expect(installedDir({}, '/home/u')).toBe(path.join('/home/u', '.local', 'share', 'gnome-shell', 'extensions', UUID))
    expect(installedDir({ XDG_DATA_HOME: '/data' }, '/home/u')).toBe(path.join('/data', 'gnome-shell', 'extensions', UUID))
  })
})

describe('GSettings string lists', () => {
  it.each([
    ['@as []', []],
    ["['a@b.org']", ['a@b.org']],
    ["['a@b.org', 'c@d.org']", ['a@b.org', 'c@d.org']],
    [`['it\\'s@x', "dq'@y"]`, ["it's@x", "dq'@y"]],
  ])('parses %s', (text, items) => {
    expect(parseStringList(text)).toEqual(items)
  })

  it('formats a list gsettings reads back the same', () => {
    const items = ['a@b.org', "it's@x", 'back\\slash@y']
    expect(formatStringList(items)).toBe("['a@b.org', 'it\\'s@x', 'back\\\\slash@y']")
    expect(parseStringList(formatStringList(items))).toEqual(items)
    expect(formatStringList([])).toBe('[]')
  })
})

/** A fake `run` over GNOME Shell's two extension settings. */
function fakeGnome(settings: Record<string, string>, { shellAnswers = false } = {}) {
  const calls: string[][] = []
  const exec: Run = async (command, args) => {
    calls.push([command, ...args])
    if (command === 'gdbus') {
      if (shellAnswers) return "('[]',)\n"
      throw new Error('No such object path')
    }
    const [verb, , key, value] = args
    if (verb === 'get') return `${settings[key]}\n`
    settings[key] = value
    return ''
  }
  return { exec, calls, settings }
}

describe('installing the extension', () => {
  let tmp: string
  let source: string
  let installed: string

  beforeEach(() => {
    tmp = fs.mkdtempSync(path.join(os.tmpdir(), '2brn-gnome-'))
    source = path.join(tmp, 'resources', UUID)
    fs.mkdirSync(source, { recursive: true })
    fs.writeFileSync(path.join(source, 'metadata.json'), '{}')
    fs.writeFileSync(path.join(source, 'extension.js'), '// new')
    installed = installedDir({ XDG_DATA_HOME: path.join(tmp, 'share') }, tmp)
  })

  afterEach(() => fs.rmSync(tmp, { recursive: true, force: true }))

  it('copies the files and adds the extension to the enabled list, keeping the others', async () => {
    const gnome = fakeGnome({ 'enabled-extensions': "['other@x.org']", 'disabled-extensions': '@as []' })
    expect(await installGnomeExtension(source, installed, gnome.exec)).toEqual({ ok: true })
    expect(fs.readFileSync(path.join(installed, 'extension.js'), 'utf-8')).toBe('// new')
    expect(parseStringList(gnome.settings['enabled-extensions'])).toEqual(['other@x.org', UUID])
    expect(gnome.calls.filter(c => c[1] === 'set')).toHaveLength(1)
  })

  it('replaces an older copy and turns the extension back on if the user turned it off', async () => {
    fs.mkdirSync(installed, { recursive: true })
    fs.writeFileSync(path.join(installed, 'stale.js'), '// old')
    const gnome = fakeGnome({ 'enabled-extensions': `['${UUID}']`, 'disabled-extensions': `['${UUID}', 'b@y.org']` })
    expect(await installGnomeExtension(source, installed, gnome.exec)).toEqual({ ok: true })
    expect(fs.existsSync(path.join(installed, 'stale.js'))).toBe(false)
    expect(parseStringList(gnome.settings['enabled-extensions'])).toEqual([UUID])
    expect(parseStringList(gnome.settings['disabled-extensions'])).toEqual(['b@y.org'])
  })

  it('says what went wrong when GNOME settings can’t be changed', async () => {
    const exec: Run = async () => { throw new Error('gsettings: not found') }
    expect(await installGnomeExtension(source, installed, exec)).toEqual({ ok: false, error: 'gsettings: not found' })
  })

  it('reports missing, then installed, then active once GNOME Shell answers', async () => {
    const gnome = fakeGnome({ 'enabled-extensions': '@as []', 'disabled-extensions': '@as []' })
    expect(await gnomeExtensionState(installed, gnome.exec)).toBe('missing')
    await installGnomeExtension(source, installed, gnome.exec)
    expect(await gnomeExtensionState(installed, gnome.exec)).toBe('installed')
    expect(await gnomeExtensionState(installed, fakeGnome({}, { shellAnswers: true }).exec)).toBe('active')
  })
})

import * as fs from 'fs'
import * as os from 'os'
import * as path from 'path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { desktopEntry, execValue, isAutostartEnabled, setAutostart } from './autostart'

describe('execValue', () => {
  it('quotes the command, so a path with spaces works', () => {
    expect(execValue('/home/sam/My Apps/2brn.AppImage')).toBe('"/home/sam/My Apps/2brn.AppImage"')
  })

  it('escapes the characters the desktop entry spec reserves', () => {
    expect(execValue('/a/"b"')).toBe('"/a/\\\\"b\\\\""')
    expect(execValue('/a/$b`c')).toBe('"/a/\\\\$b\\\\`c"')
    expect(execValue('/a\\b')).toBe('"/a\\\\\\\\b"') // a literal backslash takes four
    expect(execValue('/a/100%')).toBe('"/a/100%%"')
  })
})

describe('desktopEntry', () => {
  it('is an application entry that runs 2brn', () => {
    expect(desktopEntry('/opt/2brn/2brn').split('\n')).toEqual([
      '[Desktop Entry]',
      'Type=Application',
      'Name=2brn',
      'Exec="/opt/2brn/2brn"',
      'X-GNOME-Autostart-enabled=true',
      '',
    ])
  })
})

describe('setAutostart', () => {
  let configDir: string
  beforeEach(() => { configDir = fs.mkdtempSync(path.join(os.tmpdir(), '2brn-autostart-')) })
  afterEach(() => { fs.rmSync(configDir, { recursive: true, force: true }) })

  const entry = () => path.join(configDir, 'autostart', '2brn.desktop')

  it('starts disabled', () => {
    expect(isAutostartEnabled(configDir)).toBe(false)
  })

  it('writes an entry in the autostart folder, creating it if needed', () => {
    setAutostart(configDir, true, '/apps/2brn.AppImage')
    expect(isAutostartEnabled(configDir)).toBe(true)
    expect(fs.readFileSync(entry(), 'utf-8')).toBe(desktopEntry('/apps/2brn.AppImage'))
  })

  it('points the entry at the latest copy when enabled again', () => {
    setAutostart(configDir, true, '/old/2brn.AppImage')
    setAutostart(configDir, true, '/new/2brn.AppImage')
    expect(fs.readFileSync(entry(), 'utf-8')).toContain('Exec="/new/2brn.AppImage"')
  })

  it('removes the entry when disabled, and disabling twice is fine', () => {
    setAutostart(configDir, true, '/apps/2brn.AppImage')
    setAutostart(configDir, false, '/apps/2brn.AppImage')
    setAutostart(configDir, false, '/apps/2brn.AppImage')
    expect(isAutostartEnabled(configDir)).toBe(false)
  })
})

import { describe, it, expect } from 'vitest'
import { trayItems, trayTooltip } from './trayMenu'

const labels = (items: ReturnType<typeof trayItems>) =>
  items.map(i => (i.kind === 'separator' ? '—' : i.label))

describe('trayItems', () => {
  it('offers pausing while recording', () => {
    expect(labels(trayItems({ paused: false, resumeAt: null })))
      .toEqual(['Recording', '—', 'Pause', 'Pause for 1 hour', '—', 'Open 2brn', 'Quit 2brn'])
  })

  it('offers resuming while paused', () => {
    expect(labels(trayItems({ paused: true, resumeAt: null })))
      .toEqual(['Paused', '—', 'Resume', '—', 'Open 2brn', 'Quit 2brn'])
  })

  it('says when a timed pause ends', () => {
    const resumeAt = new Date(2026, 0, 1, 14, 5)
    const shown = resumeAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) // "14:05" or "02:05 PM"
    expect(trayItems({ paused: true, resumeAt })[0]).toEqual({ kind: 'label', label: `Paused until ${shown}` })
  })

  it('says capture is stopped, with no controls, while the screenshot password is needed', () => {
    expect(labels(trayItems({ paused: false, resumeAt: null, locked: true })))
      .toEqual(['Stopped: enter your screenshot password in Settings', '—', 'Open 2brn', 'Quit 2brn'])
  })

  it('offers no capture controls when the background service is down', () => {
    expect(labels(trayItems(null))).toEqual(['Background service not running', '—', 'Open 2brn', 'Quit 2brn'])
  })

  it('maps every action item to an action', () => {
    const actions = trayItems({ paused: false, resumeAt: null }).flatMap(i => (i.kind === 'action' ? [i.action] : []))
    expect(actions).toEqual(['pause', 'pause-hour', 'open', 'quit'])
  })
})

describe('trayTooltip', () => {
  it.each([
    [{ paused: false, resumeAt: null }, '2brn: recording your screen'],
    [{ paused: true, resumeAt: null }, '2brn: paused'],
    [{ paused: false, resumeAt: null, locked: true }, '2brn: stopped, screenshot password needed'],
    [null, '2brn: background service not running'],
  ])('%o → %s', (state, expected) => {
    expect(trayTooltip(state)).toBe(expected)
  })
})

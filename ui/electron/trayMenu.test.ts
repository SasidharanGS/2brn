import { describe, it, expect } from 'vitest'
import { isRecording, trayItems, trayTooltip } from './trayMenu'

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

  it('says capture is stopped, with no controls, on Wayland', () => {
    expect(labels(trayItems({ paused: false, resumeAt: null, unavailable: 'wayland' })))
      .toEqual(["Stopped: can't see open windows on this Wayland desktop", '—', 'Open 2brn', 'Quit 2brn'])
  })

  it('says capture is stopped, with no controls, when open windows cannot be read', () => {
    expect(trayItems({ paused: false, resumeAt: null, unavailable: 'no_window_list' })[0])
      .toEqual({ kind: 'label', label: "Stopped: can't see open windows to skip excluded apps" })
  })

  it('on GNOME Wayland, says how to turn on the extension', () => {
    expect(trayItems({ paused: false, resumeAt: null, unavailable: 'gnome_extension' })[0]).toEqual({
      kind: 'label',
      label: "Stopped: 2brn's GNOME extension is off: install it in Settings → Run setup again, then log out and back in",
    })
  })

  it('on Wayland, says capture waits for the screen-sharing prompt, with no controls', () => {
    expect(labels(trayItems({ paused: false, resumeAt: null, unavailable: 'screencast_pending' })))
      .toEqual(['Stopped: waiting for you to allow screen sharing', '—', 'Open 2brn', 'Quit 2brn'])
  })

  it.each([
    ['screencast_cancelled', "Stopped: screen sharing wasn't allowed"],
    ['screencast_stopped', 'Stopped: screen sharing ended'],
    ['screencast_unavailable', "Stopped: this desktop doesn't offer screen sharing to apps"],
  ])('on Wayland, %s offers Resume to ask for screen sharing again', (reason, label) => {
    const items = trayItems({ paused: false, resumeAt: null, unavailable: reason })
    expect(labels(items)).toEqual([label, '—', 'Resume', '—', 'Open 2brn', 'Quit 2brn'])
    expect(items[2]).toEqual({ kind: 'action', label: 'Resume', action: 'resume' })
  })

  it('still offers resuming when paused on a system where capture is unavailable', () => {
    expect(labels(trayItems({ paused: true, resumeAt: null, unavailable: 'wayland' }))[0]).toBe('Paused')
  })

  it('offers no capture controls when the background service is down', () => {
    expect(labels(trayItems(null))).toEqual(['Background service not running', '—', 'Open 2brn', 'Quit 2brn'])
  })

  it('maps every action item to an action', () => {
    const actions = trayItems({ paused: false, resumeAt: null }).flatMap(i => (i.kind === 'action' ? [i.action] : []))
    expect(actions).toEqual(['pause', 'pause-hour', 'open', 'quit'])
  })
})

// Which glyph the icon shows.
describe('isRecording', () => {
  it.each([
    [{ paused: false, resumeAt: null, locked: false, unavailable: null }, true],
    [{ paused: true, resumeAt: null }, false],
    [{ paused: false, resumeAt: null, locked: true }, false],
    [{ paused: false, resumeAt: null, unavailable: 'wayland' }, false],
    [null, false], // the background service isn't answering, or hasn't yet
  ])('%o → %s', (state, expected) => {
    expect(isRecording(state)).toBe(expected)
  })
})

describe('trayTooltip', () => {
  it.each([
    [{ paused: false, resumeAt: null }, '2brn: recording your screen'],
    [{ paused: true, resumeAt: null }, '2brn: paused'],
    [{ paused: false, resumeAt: null, locked: true }, '2brn: stopped, screenshot password needed'],
    [{ paused: false, resumeAt: null, unavailable: 'wayland' }, "2brn: stopped, can't see open windows on this Wayland desktop"],
    [{ paused: false, resumeAt: null, unavailable: 'screen_unreadable' }, "2brn: stopped, can't read the screen while it's locked or off"],
    [{ paused: false, resumeAt: null, unavailable: 'no_window_list' }, "2brn: stopped, can't see open windows to skip excluded apps"],
    [null, '2brn: background service not running'],
  ])('%o → %s', (state, expected) => {
    expect(trayTooltip(state)).toBe(expected)
  })
})

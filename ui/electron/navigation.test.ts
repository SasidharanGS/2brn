import { describe, it, expect } from 'vitest'
import * as path from 'path'
import { pathToFileURL } from 'url'
import { navigationAction } from './navigation'

describe('navigationAction (packaged app)', () => {
  const appUrl = pathToFileURL(path.resolve('/Applications/2brn.app/Contents/Resources/app.asar/dist/index.html')).href

  it('allows the app page, with or without a route', () => {
    expect(navigationAction(appUrl, appUrl)).toBe('allow')
    expect(navigationAction(`${appUrl}#/settings`, appUrl)).toBe('allow')
  })

  it('compares normalised URLs', () => {
    const roundabout = appUrl.replace('/dist/index.html', '/dist/../dist/./index.html')
    expect(navigationAction(roundabout, appUrl)).toBe('allow')
  })

  it('handles Windows file URLs', () => {
    const winApp = 'file:///C:/Program%20Files/2brn/resources/app.asar/dist/index.html'
    expect(navigationAction('file:///C:/Program Files/2brn/resources/app.asar/dist/index.html#/chat', winApp)).toBe('allow')
    expect(navigationAction('file:///C:/Program%20Files/2brn/resources/app.asar/dist/other.html', winApp)).toBe('block')
  })

  it('blocks other files, even next to the app page', () => {
    expect(navigationAction(appUrl.replace('index.html', 'other.html'), appUrl)).toBe('block')
    expect(navigationAction(`${appUrl}?page=2`, appUrl)).toBe('block')
    expect(navigationAction('file:///Users/me/notes.txt', appUrl)).toBe('block')
    expect(navigationAction('file:///', appUrl)).toBe('block')
  })

  it('sends web links to the browser', () => {
    expect(navigationAction('https://example.com/page', appUrl)).toBe('open-external')
    expect(navigationAction('http://localhost:5173/', appUrl)).toBe('open-external')
  })

  it('blocks other schemes and unparseable URLs', () => {
    expect(navigationAction('mailto:someone@example.com', appUrl)).toBe('block')
    expect(navigationAction('data:text/html,hello', appUrl)).toBe('block')
    expect(navigationAction('not a url', appUrl)).toBe('block')
  })
})

describe('navigationAction (dev server)', () => {
  const appUrl = 'http://localhost:5173/'

  it('allows the dev server', () => {
    expect(navigationAction('http://localhost:5173/', appUrl)).toBe('allow')
    expect(navigationAction('http://localhost:5173/#/journal', appUrl)).toBe('allow')
  })

  it('treats files and other origins as outside the app', () => {
    expect(navigationAction('file:///Users/me/notes.txt', appUrl)).toBe('block')
    expect(navigationAction('http://localhost:8080/', appUrl)).toBe('open-external')
  })
})

import * as http from 'http'
import type { AddressInfo } from 'net'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

const tray = { setImage: vi.fn(), setToolTip: vi.fn(), setContextMenu: vi.fn(), on: vi.fn() }
vi.mock('electron', () => ({
  app: { quit: vi.fn() },
  Menu: { buildFromTemplate: (template: unknown) => template },
  nativeImage: { createEmpty: () => ({ addRepresentation: vi.fn(), setTemplateImage: vi.fn() }) },
  Tray: vi.fn(function () { return tray }),
}))

import { installTray } from './tray'

let server: http.Server
let status: string
let asked: number

beforeEach(async () => {
  vi.useFakeTimers({ toFake: ['setInterval'] })
  status = 'capturing'
  asked = 0
  server = http.createServer((_req, res) => { asked++; res.end(JSON.stringify({ status })) })
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve))
})
afterEach(() => {
  vi.useRealTimers()
  server.closeAllConnections()
  server.close()
})

it('redraws only when the daemon reports something new, and says each time it answers', async () => {
  const onAnswer = vi.fn()
  const poll = async (n: number) => {
    vi.advanceTimersByTime(5000)
    await vi.waitFor(() => expect(onAnswer).toHaveBeenCalledTimes(n))
  }
  installTray({
    host: '127.0.0.1', port: (server.address() as AddressInfo).port,
    readApiToken: () => '', openWindow: vi.fn(), onAnswer,
  })
  await vi.waitFor(() => expect(tray.setToolTip).toHaveBeenLastCalledWith('2brn: recording your screen'))
  tray.setImage.mockClear()
  tray.setContextMenu.mockClear()

  await poll(2)
  await poll(3)
  expect(asked).toBe(3)
  expect(tray.setImage).not.toHaveBeenCalled()
  expect(tray.setContextMenu).not.toHaveBeenCalled()

  status = 'paused'
  await poll(4)
  await vi.waitFor(() => expect(tray.setToolTip).toHaveBeenLastCalledWith('2brn: paused'))
  expect(tray.setImage).toHaveBeenCalledTimes(1)
})

it.each([['win32', true], ['darwin', false]])('opens the app on a click only where that is expected (%s)', async (platform, opens) => {
  const real = process.platform
  Object.defineProperty(process, 'platform', { value: platform })
  tray.on.mockClear()
  const openWindow = vi.fn()
  installTray({ host: '127.0.0.1', port: (server.address() as AddressInfo).port, readApiToken: () => '', openWindow, onAnswer: vi.fn() })
  expect(tray.on.mock.calls).toEqual(opens ? [['click', openWindow]] : [])
  Object.defineProperty(process, 'platform', { value: real })
})

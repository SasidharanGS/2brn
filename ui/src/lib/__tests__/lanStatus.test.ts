import { describe, expect, it } from 'vitest'
import type { ConnectionInfo } from '../../api/types'
import { isRestartPending, lanStatus } from '../lanStatus'

const info = (over: Partial<ConnectionInfo>): ConnectionInfo => ({
  hostname: 'mac',
  port: 7842,
  lan_access: false,
  lan_configured: false,
  lan_urls: ['http://192.168.1.5:7842'],
  ...over,
})

describe('lanStatus', () => {
  it('is unknown until loaded, or when the request failed (never claims "off")', () => {
    expect(lanStatus(undefined)).toBe('unknown')
    expect(lanStatus(info({ lan_access: true, lan_configured: true }), 'error')).toBe('unknown')
  })

  it('is off when LAN access is disabled', () => {
    expect(lanStatus(info({}))).toBe('off')
  })

  it('flags a pending restart only for the two mismatched states', () => {
    expect(isRestartPending('restart-on')).toBe(true)
    expect(isRestartPending('restart-off')).toBe(true)
    for (const s of ['unknown', 'off', 'no-address', 'ready'] as const) expect(isRestartPending(s)).toBe(false)
  })

  it('asks for a restart after enabling until the daemon rebinds', () => {
    expect(lanStatus(info({ lan_configured: true, lan_access: false }))).toBe('restart-on')
  })

  it('asks for a restart after disabling while still bound to the LAN', () => {
    expect(lanStatus(info({ lan_configured: false, lan_access: true }))).toBe('restart-off')
  })

  it('is ready when bound and a LAN URL exists, no-address otherwise', () => {
    expect(lanStatus(info({ lan_configured: true, lan_access: true }))).toBe('ready')
    expect(lanStatus(info({ lan_configured: true, lan_access: true, lan_urls: [] }))).toBe('no-address')
  })

  it('falls back to the bind state when an older daemon omits lan_configured', () => {
    expect(lanStatus(info({ lan_configured: undefined, lan_access: true }))).toBe('ready')
    expect(lanStatus(info({ lan_configured: undefined, lan_access: false }))).toBe('off')
  })
})

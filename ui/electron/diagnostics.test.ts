import { describe, it, expect } from 'vitest'
import { BUG_REPORT_URL, formatDiagnostics, osLabel } from './diagnostics'

const info = { version: '0.1.0', electron: '45.3.2', platform: 'darwin', osVersion: '15.5', arch: 'arm64' }

describe('diagnostics text', () => {
  it('names the OS', () => {
    expect(osLabel(info)).toBe('macOS 15.5 (arm64)')
    expect(osLabel({ platform: 'freebsd', osVersion: '14', arch: 'x64' })).toBe('freebsd 14 (x64)')
  })

  it('puts the app header above the daemon report', () => {
    const text = formatDiagnostics(info, { report: 'Daemon\n  version: 0.1.0\n' })
    expect(text).toBe(
      '2brn diagnostics — copied by you; nothing is sent automatically.\n\n' +
      'App: 2brn 0.1.0 (Electron 45.3.2)\nOS: macOS 15.5 (arm64)\n\n' +
      'Daemon\n  version: 0.1.0\n',
    )
  })

  it('says when the daemon could not be reached', () => {
    expect(formatDiagnostics(info, { error: 'HTTP 404' })).toContain('Daemon: not reachable (HTTP 404)')
  })

  it('links to the bug-report form', () => {
    expect(BUG_REPORT_URL).toBe('https://github.com/SasidharanGS/2brn/issues/new?template=bug_report.yml')
  })
})

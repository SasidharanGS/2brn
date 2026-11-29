// Pure helpers for "Copy diagnostics" / "Report a bug" (no Electron imports, so
// they can be unit-tested in plain Node). The redaction itself happens in the
// daemon (daemon/src/brn_daemon/diagnostics.py); the app only adds its own
// version and the OS, which contain nothing personal.

export const BUG_REPORT_URL = 'https://github.com/SasidharanGS/2brn/issues/new?template=bug_report.yml'

export interface AppInfo {
  version: string
  electron: string
  platform: string
  osVersion: string
  arch: string
}

const OS_NAMES: Record<string, string> = { darwin: 'macOS', win32: 'Windows', linux: 'Linux' }

export function osLabel(info: Pick<AppInfo, 'platform' | 'osVersion' | 'arch'>): string {
  return `${OS_NAMES[info.platform] ?? info.platform} ${info.osVersion} (${info.arch})`
}

/** The full text copied to the clipboard: the app header, then the daemon's
 *  redacted report — or why it couldn't be fetched. */
export function formatDiagnostics(info: AppInfo, daemon: { report: string } | { error: string }): string {
  return [
    '2brn diagnostics — copied by you; nothing is sent automatically.',
    '',
    `App: 2brn ${info.version} (Electron ${info.electron})`,
    `OS: ${osLabel(info)}`,
    '',
    'report' in daemon ? daemon.report.trimEnd() : `Daemon: not reachable (${daemon.error})`,
    '',
  ].join('\n')
}

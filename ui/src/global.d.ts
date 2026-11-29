export {}

declare global {
  interface Window {
    electronAPI: {
      getDaemonPort: () => Promise<number>
      getApiToken: () => Promise<string>
      getPlatform: () => Promise<string>
      getTheme: () => Promise<'dark' | 'light'>
      onThemeChanged: (callback: (theme: 'dark' | 'light') => void) => () => void
      isDaemonOwned: () => Promise<boolean>
      restartDaemon: () => Promise<{ ok: boolean; reason?: string }>
      getAppVersion: () => Promise<string>
      /** Copies redacted diagnostics to the clipboard; nothing is sent. */
      copyDiagnostics: () => Promise<void>
      /** Opens the GitHub bug-report form in the browser. */
      reportBug: () => Promise<void>
      /** Asks GitHub for the latest published release (only when called). */
      checkForUpdates: () => Promise<
        | { status: 'up-to-date'; current: string }
        | { status: 'available'; current: string; latest: string; url: string }
        | { status: 'error'; current: string; message: string }
      >
      /** Opens a 2brn GitHub release page in the browser. */
      openRelease: (url: string) => Promise<void>
      /** null when not available (dev builds). */
      getLaunchAtLogin: () => Promise<boolean | null>
      setLaunchAtLogin: (enabled: boolean) => Promise<boolean | null>
      exportData: (includeScreenshots: boolean) => Promise<{ ok: boolean; canceled?: boolean; path?: string; error?: string }>
    }
  }
}

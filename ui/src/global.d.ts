export {}

declare global {
  interface Window {
    electronAPI: {
      getDaemonPort: () => Promise<number>
      getApiToken: () => Promise<string>
      getPlatform: () => Promise<string>
      /** The colour of the window behind the page, kept for the next launch. */
      setWindowColor: (color: string) => Promise<void>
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
      /** macOS Screen Recording status ('granted', 'denied', …); null off macOS. */
      getScreenAccess: () => Promise<string | null>
      openScreenSettings: () => Promise<void>
      /** Stops the daemon this app started, then relaunches 2brn. */
      relaunchApp: () => Promise<void>
      /** A Wayland session, where 2brn records through the desktop's screen-sharing prompt. */
      getWayland: () => Promise<boolean>
      /** GNOME on Wayland: whether 2brn's GNOME extension answers ('active'), is installed
       *  but not loaded until the next login ('installed'), or isn't installed. null elsewhere. */
      getGnomeExtension: () => Promise<'active' | 'installed' | 'missing' | null>
      /** Copies 2brn's GNOME extension into place and enables it for the next login. */
      installGnomeExtension: () => Promise<{ ok: true } | { ok: false; error: string }>
      /** Models served by a running Ollama / LM Studio; null when not running. */
      detectLocalAI: () => Promise<{ ollama: string[] | null; lmstudio: string[] | null }>
      /** Asks the local Ollama to download a model; resolves when done. */
      ollamaPull: (model: string) => Promise<{ ok: boolean; error?: string }>
      /** Progress of ollamaPull as it downloads (percent is null between layers). Returns an unsubscribe. */
      onOllamaPullProgress: (callback: (progress: { model: string; status: string; percent: number | null }) => void) => () => void
    }
  }
}

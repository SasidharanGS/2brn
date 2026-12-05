import { contextBridge, ipcRenderer } from 'electron'

contextBridge.exposeInMainWorld('electronAPI', {
  getDaemonPort: () => ipcRenderer.invoke('get-daemon-port'),
  getApiToken: () => ipcRenderer.invoke('get-api-token'),
  getPlatform: () => ipcRenderer.invoke('get-platform'),
  getTheme: () => ipcRenderer.invoke('get-theme'),
  onThemeChanged: (callback: (theme: 'dark' | 'light') => void) => {
    const handler = (_event: Electron.IpcRendererEvent, theme: 'dark' | 'light') => callback(theme)
    ipcRenderer.on('theme-changed', handler)
    return () => ipcRenderer.removeListener('theme-changed', handler)
  },
  isDaemonOwned: () => ipcRenderer.invoke('daemon-owned'),
  restartDaemon: () => ipcRenderer.invoke('restart-daemon'),
  getAppVersion: () => ipcRenderer.invoke('get-app-version'),
  copyDiagnostics: () => ipcRenderer.invoke('copy-diagnostics'),
  reportBug: () => ipcRenderer.invoke('report-bug'),
  checkForUpdates: () => ipcRenderer.invoke('check-for-updates'),
  openRelease: (url: string) => ipcRenderer.invoke('open-release', url),
  getLaunchAtLogin: () => ipcRenderer.invoke('get-launch-at-login'),
  setLaunchAtLogin: (enabled: boolean) => ipcRenderer.invoke('set-launch-at-login', enabled),
  exportData: (includeScreenshots: boolean) => ipcRenderer.invoke('export-data', includeScreenshots),
  getScreenAccess: () => ipcRenderer.invoke('get-screen-access'),
  openScreenSettings: () => ipcRenderer.invoke('open-screen-settings'),
  relaunchApp: () => ipcRenderer.invoke('relaunch-app'),
  getWayland: () => ipcRenderer.invoke('get-wayland'),
  getGnomeExtension: () => ipcRenderer.invoke('get-gnome-extension'),
  installGnomeExtension: () => ipcRenderer.invoke('install-gnome-extension'),
  detectLocalAI: () => ipcRenderer.invoke('detect-local-ai'),
  ollamaPull: (model: string) => ipcRenderer.invoke('ollama-pull', model),
  onOllamaPullProgress: (callback: (progress: { model: string; status: string; percent: number | null }) => void) => {
    const handler = (_event: Electron.IpcRendererEvent, progress: { model: string; status: string; percent: number | null }) => callback(progress)
    ipcRenderer.on('ollama-pull-progress', handler)
    return () => ipcRenderer.removeListener('ollama-pull-progress', handler)
  },
})

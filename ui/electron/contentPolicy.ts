// The window's content policy. main.ts sends it as a response header and
// vite.config.ts writes it into index.html, so it also applies when the packaged
// app loads its page from a file (response headers aren't used there).

export const DAEMON_HOST = '127.0.0.1'
export const DAEMON_PORT = 7842

/** The page loads only its own files and talks only to the local daemon. Dev also
 *  allows Vite's inline/eval scripts and its dev server + HMR websocket. */
export function contentSecurityPolicy(dev: boolean): string {
  const daemon = `http://${DAEMON_HOST}:${DAEMON_PORT}`
  return (dev
    ? [
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline' 'unsafe-eval'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        `connect-src 'self' ${daemon} http://localhost:5173 ws://localhost:5173`,
      ]
    : [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        `connect-src 'self' ${daemon}`,
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'none'",
      ]
  ).join('; ')
}

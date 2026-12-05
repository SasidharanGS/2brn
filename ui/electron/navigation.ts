export type NavigationAction = 'allow' | 'open-external' | 'block'

/** What the window does with a navigation to `url`, given `appUrl`, the URL it
 *  loaded. Only the app's own page stays in the window (any route: routes live in
 *  the hash); web links open in the default browser; everything else is blocked.
 *  In dev the page comes from the Vite server, so its whole origin is the app. */
export function navigationAction(url: string, appUrl: string): NavigationAction {
  let target: URL
  try {
    target = new URL(url)
  } catch {
    return 'block'
  }
  const app = new URL(appUrl)
  const isApp = app.protocol === 'file:'
    ? target.protocol === 'file:' && withoutHash(target) === withoutHash(app)
    : target.origin === app.origin
  if (isApp) return 'allow'
  return target.protocol === 'http:' || target.protocol === 'https:' ? 'open-external' : 'block'
}

function withoutHash(url: URL): string {
  const copy = new URL(url.href)
  copy.hash = ''
  return copy.href
}

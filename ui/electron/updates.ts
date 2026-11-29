// "Check for updates": compares the running version with the latest published GitHub
// Release. It runs only when the user asks (or at launch if they turned that on):
// 2brn makes no network calls of its own otherwise. Pure helpers, no Electron imports,
// so they're unit-testable; the request itself is made by the main process.

export const LATEST_RELEASE_API = 'https://api.github.com/repos/SasidharanGS/2brn/releases/latest'
export const RELEASES_PAGE = 'https://github.com/SasidharanGS/2brn/releases'

export type UpdateResult =
  | { status: 'up-to-date'; current: string }
  | { status: 'available'; current: string; latest: string; url: string }
  | { status: 'error'; current: string; message: string }

/** "v1.2.3" / "1.2.3" → [1, 2, 3]; null if it isn't a plain release version. */
function parse(version: string): number[] | null {
  const match = /^v?(\d+)\.(\d+)\.(\d+)$/.exec(version.trim())
  return match ? match.slice(1).map(Number) : null
}

/** True when `latest` is a newer release than `current`. */
export function isNewer(latest: string, current: string): boolean {
  const a = parse(latest)
  const b = parse(current)
  if (!a || !b) return false
  for (let i = 0; i < 3; i++) {
    if (a[i] !== b[i]) return a[i] > b[i]
  }
  return false
}

/** Turn GitHub's /releases/latest response into a result. GitHub's "latest" never
 *  includes drafts or pre-releases; 404 means nothing has been published yet. */
export function interpretLatestRelease(
  current: string,
  httpStatus: number,
  body: { tag_name?: string; html_url?: string } | null,
): UpdateResult {
  if (httpStatus === 404) return { status: 'up-to-date', current }
  if (httpStatus !== 200 || !body?.tag_name) {
    return { status: 'error', current, message: `GitHub answered ${httpStatus}` }
  }
  const latest = body.tag_name.replace(/^v/, '')
  if (!isNewer(latest, current)) return { status: 'up-to-date', current }
  return { status: 'available', current, latest, url: body.html_url ?? RELEASES_PAGE }
}

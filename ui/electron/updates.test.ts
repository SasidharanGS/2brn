import { describe, it, expect } from 'vitest'
import { isNewer, interpretLatestRelease, RELEASES_PAGE } from './updates'

describe('isNewer', () => {
  it.each([
    ['0.1.1', '0.1.0', true],
    ['0.2.0', '0.1.9', true],
    ['1.0.0', '0.9.9', true],
    ['v0.10.0', '0.9.0', true], // numeric, not string, comparison
    ['0.1.0', '0.1.0', false],
    ['0.1.0', '0.2.0', false],
    ['0.2.0-rc.1', '0.1.0', false], // pre-releases are never offered
    ['nonsense', '0.1.0', false],
  ])('%s newer than %s → %s', (latest, current, expected) => {
    expect(isNewer(latest, current)).toBe(expected)
  })
})

describe('interpretLatestRelease', () => {
  it('reports an available update with its page', () => {
    expect(interpretLatestRelease('0.1.0', 200, { tag_name: 'v0.2.0', html_url: 'https://x/releases/tag/v0.2.0' }))
      .toEqual({ status: 'available', current: '0.1.0', latest: '0.2.0', url: 'https://x/releases/tag/v0.2.0' })
  })

  it('falls back to the releases page when there is no link', () => {
    const result = interpretLatestRelease('0.1.0', 200, { tag_name: 'v0.2.0' })
    expect(result).toMatchObject({ status: 'available', url: RELEASES_PAGE })
  })

  it('is up to date on the same version', () => {
    expect(interpretLatestRelease('0.2.0', 200, { tag_name: 'v0.2.0' })).toEqual({ status: 'up-to-date', current: '0.2.0' })
  })

  it('treats "nothing published yet" (404) as up to date', () => {
    expect(interpretLatestRelease('0.1.0', 404, null)).toEqual({ status: 'up-to-date', current: '0.1.0' })
  })

  it('reports other failures', () => {
    expect(interpretLatestRelease('0.1.0', 403, null)).toMatchObject({ status: 'error', message: 'GitHub answered 403' })
  })
})

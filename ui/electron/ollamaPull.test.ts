import { describe, expect, it } from 'vitest'
import { PullLineSplitter, progressOf } from './ollamaPull'

describe('PullLineSplitter', () => {
  it('reads one JSON object per line, across chunk boundaries', () => {
    const s = new PullLineSplitter()
    expect(s.push('{"status":"pulling manifest"}\n{"status":"pull')).toEqual([{ status: 'pulling manifest' }])
    expect(s.push('ing abc","total":200,"completed":50}\n')).toEqual([{ status: 'pulling abc', total: 200, completed: 50 }])
    expect(s.push('{"status":"success"}')).toEqual([])
    expect(s.flush()).toEqual([{ status: 'success' }])
  })

  it('passes errors through and skips lines that are not JSON', () => {
    const s = new PullLineSplitter()
    expect(s.push('garbage\n\n{"error":"pull model manifest: file does not exist"}\n'))
      .toEqual([{ error: 'pull model manifest: file does not exist' }])
  })
})

describe('progressOf', () => {
  it('gives a percentage while a layer downloads', () => {
    expect(progressOf({ status: 'pulling abc', total: 2_000, completed: 999 })).toEqual({ status: 'pulling abc', percent: 49 })
  })

  it('has no percentage for steps without sizes', () => {
    expect(progressOf({ status: 'verifying sha256 digest' })).toEqual({ status: 'verifying sha256 digest', percent: null })
    expect(progressOf({ status: 'pulling abc', total: 0, completed: 0 })).toEqual({ status: 'pulling abc', percent: null })
  })
})

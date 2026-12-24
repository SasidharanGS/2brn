import { describe, expect, it } from 'vitest'
import { firstParagraph } from '../markdown'

describe('firstParagraph', () => {
  it('skips headings and drops the markup', () => {
    expect(firstParagraph('# Thursday\n\nWrote the **export** in `date_utils`,\nwith [Sam](https://example.com) and _care_.\n\nMore.'))
      .toBe('Wrote the export in date_utils, with Sam and care.')
  })
  it('reads text right under a heading, and lists', () => {
    expect(firstParagraph('# Thursday\nStarted early.')).toBe('Started early.')
    expect(firstParagraph('---\n\n- Mail\n- Report')).toBe('Mail Report')
  })
  it('is empty when there is no text', () => {
    expect(firstParagraph('# Thursday\n\n')).toBe('')
  })
})

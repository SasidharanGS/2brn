import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { KitProvider, Markdown } from '..'

function hrefOf(text: string, content: string): string | null {
  render(<KitProvider skin="modern"><Markdown content={content} variant="chat" /></KitProvider>)
  return screen.getByText(text).getAttribute('href')
}

describe('Markdown links', () => {
  it.each([
    ['https://example.com/page'],
    ['http://example.com'],
    ['mailto:someone@example.com'],
  ])('keeps %s', url => {
    expect(hrefOf('link', `[link](${url})`)).toBe(url)
  })

  it.each([
    ['/settings'],
    ['#top'],
    ['file:///tmp/notes.txt'],
    ['relative/page.html'],
  ])('drops %s', url => {
    expect(hrefOf('link', `[link](${url})`) ?? '').toBe('')
  })
})

import { describe, it, expect } from 'vitest'
import { drawGlyph } from './trayIcon'

/** [grey, alpha] of the pixel at (x, y). */
function pixel(pixels: Buffer, size: number, x: number, y: number): [number, number] {
  const i = (y * size + x) * 4
  return [pixels[i], pixels[i + 3]]
}

describe('drawGlyph', () => {
  it('is size × size pixels of 4 bytes', () => {
    expect(drawGlyph('recording', 16, 'template')).toHaveLength(16 * 16 * 4)
    expect(drawGlyph('paused', 32, 'outlined')).toHaveLength(32 * 32 * 4)
  })

  it('draws a dot while recording', () => {
    const dot = drawGlyph('recording', 32, 'template')
    expect(pixel(dot, 32, 16, 16)).toEqual([0, 255]) // centre: solid black
    expect(pixel(dot, 32, 0, 0)).toEqual([0, 0]) // corner: transparent
  })

  it('draws two bars, with a gap between them, while paused', () => {
    const bars = drawGlyph('paused', 32, 'template')
    expect(pixel(bars, 32, 11, 16)).toEqual([0, 255]) // left bar
    expect(pixel(bars, 32, 20, 16)).toEqual([0, 255]) // right bar
    expect(pixel(bars, 32, 16, 16)).toEqual([0, 0]) // the gap
  })

  it('outlines the white glyph in black', () => {
    const dot = drawGlyph('recording', 32, 'outlined')
    expect(pixel(dot, 32, 16, 16)).toEqual([255, 255]) // inside: white
    expect(pixel(dot, 32, 25, 15)).toEqual([0, 255]) // just outside: the outline
    expect(pixel(dot, 32, 0, 0)).toEqual([0, 0]) // beyond it: transparent
  })

  it('only ever draws greys with valid premultiplied alpha', () => {
    for (const style of ['template', 'outlined'] as const) {
      const pixels = drawGlyph('paused', 32, style)
      for (let i = 0; i < pixels.length; i += 4) {
        expect(pixels[i + 1]).toBe(pixels[i])
        expect(pixels[i + 2]).toBe(pixels[i])
        expect(pixels[i]).toBeLessThanOrEqual(pixels[i + 3])
      }
    }
  })
})

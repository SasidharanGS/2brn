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

  it('draws a brain while recording', () => {
    const brain = drawGlyph('recording', 32, 'template')
    expect(pixel(brain, 32, 16, 10)).toEqual([0, 255]) // inside: solid black
    expect(pixel(brain, 32, 6, 17)[1]).toBeLessThan(128) // a fold: cut out
    expect(pixel(brain, 32, 0, 0)).toEqual([0, 0]) // corner: transparent
  })

  it('crosses the brain out while paused', () => {
    const paused = drawGlyph('paused', 32, 'template')
    expect(pixel(paused, 32, 15, 15)).toEqual([0, 255]) // the slash
    expect(pixel(paused, 32, 18, 14)[1]).toBeLessThan(128) // the gap beside it
    expect(pixel(paused, 32, 28, 15)).toEqual([0, 255]) // the brain
  })

  it('outlines the white glyph in black', () => {
    const brain = drawGlyph('recording', 32, 'outlined')
    expect(pixel(brain, 32, 16, 10)).toEqual([255, 255]) // inside: white
    expect(pixel(brain, 32, 16, 3)).toEqual([0, 255]) // just outside: the outline
    expect(pixel(brain, 32, 0, 0)).toEqual([0, 0]) // beyond it: transparent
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

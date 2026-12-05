// Tray icon glyphs, drawn in code so there are no image files to lose (#237): a dot
// while recording, two bars while paused.
//
// Pixels are 4 bytes each, alpha last, with premultiplied alpha: the layout Electron's
// nativeImage bitmaps use. Every pixel is a shade of grey (R = G = B), so whether the
// platform orders the colour bytes RGBA or BGRA makes no difference.

export type Glyph = 'recording' | 'paused'

/** `template`: black, for macOS to recolour for light and dark menu bars.
 *  `outlined`: white with a dark outline, visible on light and dark taskbars alike
 *  (Windows, Linux), without having to guess the taskbar's theme. */
export type GlyphStyle = 'template' | 'outlined'

// Shapes are laid out on a 16 × 16 grid and scaled to the requested size.
const GRID = 16
const OUTLINE = 1
const SAMPLES = 4 // per axis, per pixel, for smooth (anti-aliased) edges

function rectDistance(x: number, y: number, x0: number, x1: number): number {
  return Math.hypot(Math.max(x0 - x, 0, x - x1), Math.max(3.5 - y, 0, y - 12.5))
}

/** How far a grid point is from the glyph's shape: 0 inside it. */
function distance(glyph: Glyph, x: number, y: number): number {
  if (glyph === 'recording') return Math.max(Math.hypot(x - 8, y - 8) - 4.5, 0)
  return Math.min(rectDistance(x, y, 4.5, 7), rectDistance(x, y, 9, 11.5))
}

/** The glyph's pixels, `size` pixels square. */
export function drawGlyph(glyph: Glyph, size: number, style: GlyphStyle): Buffer {
  const pixels = Buffer.alloc(size * size * 4)
  const unit = GRID / size
  for (let py = 0; py < size; py++) {
    for (let px = 0; px < size; px++) {
      let fill = 0
      let outline = 0
      for (let sy = 0; sy < SAMPLES; sy++) {
        for (let sx = 0; sx < SAMPLES; sx++) {
          const d = distance(glyph, (px + (sx + 0.5) / SAMPLES) * unit, (py + (sy + 0.5) / SAMPLES) * unit)
          if (d === 0) fill++
          if (d <= OUTLINE) outline++
        }
      }
      fill /= SAMPLES * SAMPLES
      outline /= SAMPLES * SAMPLES
      // Template: black where the shape is. Outlined: white shape over a black
      // outline; premultiplied, the grey level is the white's coverage.
      const grey = style === 'template' ? 0 : fill
      const alpha = style === 'template' ? fill : outline
      const i = (py * size + px) * 4
      pixels.fill(Math.round(255 * grey), i, i + 3)
      pixels[i + 3] = Math.round(255 * alpha)
    }
  }
  return pixels
}

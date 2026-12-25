// Tray icon glyphs, drawn in code so there are no image files to lose (#237): 2brn's brain
// while recording, the same brain crossed out while paused.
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

type Point = readonly [number, number]

// The outline of the app icon's brain (build/brain-noto.svg), with a few of its folds: all
// of them would be a blur at this size.
const BRAIN: Point[] = [
  [15.2, 7.6], [15.5, 8.9], [15.4, 10.3], [14.7, 11.5], [13.7, 12.4], [12.9, 13.4], [11.6, 13.9], [10.2, 13.6],
  [9, 13.1], [8, 12.3], [6.3, 12.3], [4.3, 12.1], [2.6, 10.7], [1.3, 10], [0.6, 8.9], [0.5, 7.6], [0.9, 6.4],
  [1.2, 5.1], [2, 4.2], [3, 3.4], [4, 2.9], [5, 2.5], [6.1, 2.3], [7.1, 2.3], [8, 2.4], [9, 2.1], [10, 2.2],
  [10.9, 2.5], [11.9, 2.9], [12.8, 3.6], [13.7, 4.3], [14.4, 5.3], [14.8, 6.4],
]
const FOLDS: Point[][] = [ // each comes in from the edge: loose ones look like a face
  [[5.8, 2], [6.2, 4.2], [4.6, 6.2]],
  [[10.2, 1.8], [9.6, 4.2], [11, 5.8], [12.6, 5.6]],
  [[0.4, 8.6], [3.4, 9], [6.4, 8.8], [8.6, 7.4]],
  [[15.8, 9], [13, 9.4], [10.6, 10.4], [8.6, 10.2]],
]
const SLASH: Point[] = [[2.5, 1.5], [13.5, 14.5]]
const FOLD_WIDTH = 0.45 // half of it, like the next two
const SLASH_WIDTH = 0.7
const SLASH_GAP = 1.6

/** How far (x, y) is from the line through `points`. */
function lineDistance(points: Point[], x: number, y: number): number {
  let nearest = Infinity
  for (let i = 1; i < points.length; i++) {
    const [ax, ay] = points[i - 1]
    const [dx, dy] = [points[i][0] - ax, points[i][1] - ay]
    const along = Math.min(Math.max(((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy), 0), 1)
    nearest = Math.min(nearest, Math.hypot(x - ax - along * dx, y - ay - along * dy))
  }
  return nearest
}

/** Whether (x, y) is in the polygon: a ray from it crosses the edge an odd number of times. */
function inside(polygon: Point[], x: number, y: number): boolean {
  return polygon.filter(([ax, ay], i) => {
    const [bx, by] = polygon[(i + 1) % polygon.length]
    return ay > y !== by > y && x < ax + ((y - ay) / (by - ay)) * (bx - ax)
  }).length % 2 === 1
}

/** How far a grid point is from the glyph's shape: 0 inside it. */
function distance(glyph: Glyph, x: number, y: number): number {
  const outside = inside(BRAIN, x, y) ? 0 : lineDistance([...BRAIN, BRAIN[0]], x, y)
  const brain = Math.max(outside, ...FOLDS.map(fold => FOLD_WIDTH - lineDistance(fold, x, y)))
  if (glyph === 'recording') return brain
  const slash = lineDistance(SLASH, x, y)
  return Math.max(Math.min(Math.max(brain, SLASH_GAP - slash), slash - SLASH_WIDTH), 0)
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

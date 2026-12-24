import './modern.css'
import './minimal.css'
import './sepia.css'

/** Every theme: one CSS file here, its import above, and its line in this list. The first
 *  is the default. See docs/theming.md. */
export const THEMES = [
  { id: 'modern', label: 'Modern: the original look' },
  { id: 'minimal', label: 'Minimal: monochrome, text first' },
  { id: 'sepia', label: 'Sepia: warm paper' },
] as const

export type Theme = (typeof THEMES)[number]['id']

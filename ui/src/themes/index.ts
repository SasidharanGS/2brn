import './modern.css'
import './minimal.css'

/** Every theme: one CSS file here, its import above, and its line in this list. The first
 *  is the default. See docs/theming.md. */
export const THEMES = [
  { id: 'modern', label: 'Modern: the original look' },
  { id: 'minimal', label: 'Minimal: monochrome, text first' },
] as const

export type Theme = (typeof THEMES)[number]['id']

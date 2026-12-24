import type { CSSProperties } from 'react'

// Category and productivity-state colours: the --k-cat-* / --k-state-* token for a value,
// so each theme picks hue or intensity. Unknown values fall back to other / idle.
const CAT_TOKENS = new Set(['work', 'research', 'play', 'learning', 'communication', 'creative', 'admin', 'other', 'unclassified'])
const STATE_TOKENS = new Set(['focused', 'productive', 'in-meeting', 'chilling', 'distracted', 'procrastinating', 'idle'])

/** `--c`, the colour a dot, tag or block is drawn in. */
export const tint = (c: string) => ({ '--c': c }) as CSSProperties

export function catVar(cat: string | null | undefined): string {
  return `var(--k-cat-${cat && CAT_TOKENS.has(cat) ? cat : 'other'})`
}

export function stateVar(state: string | null | undefined): string {
  return `var(--k-state-${state && STATE_TOKENS.has(state) ? state : 'idle'})`
}

/** How focused a state is, 0 to 4: which of an hour's states wins its tick on the timeline. */
const STATE_INK: Record<string, number> = {
  focused: 4, productive: 3, 'in-meeting': 2, chilling: 1, distracted: 1, procrastinating: 1, idle: 0,
}

export function stateInk(state: string | null | undefined): number {
  return STATE_INK[state ?? ''] ?? 0
}

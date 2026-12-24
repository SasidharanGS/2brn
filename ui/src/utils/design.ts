// Category and productivity-state colours: the --k-cat-* / --k-state-* token for a value,
// so each skin picks hue or intensity. Unknown values fall back to other / idle.
const CAT_TOKENS = new Set(['work', 'research', 'play', 'learning', 'communication', 'creative', 'admin', 'other', 'unclassified'])
const STATE_TOKENS = new Set(['focused', 'productive', 'in-meeting', 'chilling', 'distracted', 'procrastinating', 'idle'])

export function catVar(cat: string | null | undefined): string {
  return `var(--k-cat-${cat && CAT_TOKENS.has(cat) ? cat : 'other'})`
}

export function stateVar(state: string | null | undefined): string {
  return `var(--k-state-${state && STATE_TOKENS.has(state) ? state : 'idle'})`
}

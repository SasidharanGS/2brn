/** A document's opening paragraph as plain text, for a preview: no headings, no markup. */
export function firstParagraph(markdown: string): string {
  const paragraph = markdown.replace(/^#.*$/gm, '').split(/\n\s*\n/).map(p => p.trim()).find(p => /\w/.test(p)) ?? ''
  return paragraph
    .replace(/^\s*([-*+>]|\d+\.)\s+/gm, '')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/[*`]/g, '')
    .replace(/(^|\W)_([^_]+)_(?=\W|$)/g, '$1$2')
    .replace(/\s+/g, ' ')
}

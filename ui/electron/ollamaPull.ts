// Reading Ollama's streamed /api/pull reply: one JSON object per line, such as
// {"status":"pulling 6a0746a1ec1a","digest":"…","total":2019377376,"completed":241970},
// ending with {"status":"success"}, or {"error":"…"} if the pull fails. Pure, so it's
// unit-testable; setup.ts does the fetch.

export interface PullLine { status?: string; total?: number; completed?: number; error?: string }

/** What the setup wizard shows: a status and, while a layer downloads, its percentage. */
export interface PullProgress { status: string; percent: number | null }

/** Splits streamed text into lines, keeping a partial last line for the next chunk. */
export class PullLineSplitter {
  private rest = ''

  push(chunk: string): PullLine[] {
    const parts = (this.rest + chunk).split('\n')
    this.rest = parts.pop() ?? ''
    return parts.flatMap(parse)
  }

  flush(): PullLine[] {
    const last = parse(this.rest)
    this.rest = ''
    return last
  }
}

function parse(line: string): PullLine[] {
  if (!line.trim()) return []
  try {
    return [JSON.parse(line) as PullLine]
  } catch {
    return [] // not a progress line; ignore it rather than fail the download
  }
}

export function progressOf(line: PullLine): PullProgress {
  const { status = '', total, completed } = line
  const percent = total && completed !== undefined ? Math.min(100, Math.floor((completed / total) * 100)) : null
  return { status, percent }
}

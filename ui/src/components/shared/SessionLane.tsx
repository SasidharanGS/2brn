import type { SessionBlock } from '../../api/types'
import { catVar, tint } from '../../utils/design'
import { fmtClock, fmtDur } from '../../utils/time'

/** One monitor's sessions, drawn at their times between `from` and `to` (ms). */
export default function SessionLane({ blocks, from, to }: { blocks: SessionBlock[]; from: number; to: number }) {
  const span = Math.max(to - from, 1)
  return (
    <div className="k-tl-lane">
      {blocks.map((b, i) => {
        const left = ((Date.parse(b.start) - from) / span) * 100
        const width = Math.max(((Date.parse(b.end) - Date.parse(b.start)) / span) * 100, 0.35)
        const tip = [`${b.app_name ?? 'unknown'} · ${b.task_category ?? 'other'} · ${fmtDur(b.duration_seconds)}`, `${fmtClock(b.start)}–${fmtClock(b.end)}`, b.summary ?? ''].filter(Boolean).join('\n')
        return <div key={i} title={tip} className="k-tl-block" style={{ ...tint(catVar(b.task_category)), left: `${left}%`, width: `${width}%` }} />
      })}
    </div>
  )
}

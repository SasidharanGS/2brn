import { useEffect } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { queryKeys } from '../api/queryKeys'
import type { InsightsSummary, SessionBlock, SessionsResponse } from '../api/types'
import { toDateStr } from '../context/DateContext'
import { firstParagraph } from '../utils/markdown'
import { BACKLOG_FROM, useDaemonStatus } from './useDaemonStatus'

/** Less screen time than this says nothing about the day yet, in seconds. */
const EARLY = 30 * 60
/** How much of the screen time the model must have described before a share of it means
 *  something, in percent. */
const DESCRIBED_ENOUGH = 50

export type Focus =
  /** `mayRise`: some captures still wait, and their time counts as not focused until then.
   *  `usual`: null when there is nothing fair to compare with. */
  | { known: true; pct: number; mayRise: boolean; usual: number | null }
  | { known: false; why: 'early' | 'waiting' | 'unreadable' }

/** Today's focused share as Insights has it, or why it can't be told yet. */
export function focusOf({ observed_seconds, comparison: { active, productive } }: InsightsSummary, waiting: number): Focus {
  const backlog = waiting >= BACKLOG_FROM
  if (observed_seconds < EARLY) return { known: false, why: 'early' }
  if (active.current_pct === 0) return { known: false, why: waiting > 0 ? 'waiting' : 'unreadable' }
  if (backlog && active.current_pct < DESCRIBED_ENOUGH) return { known: false, why: 'waiting' }
  const fair = active.baseline_pct >= DESCRIBED_ENOUGH
  return { known: true, pct: productive.current_pct, mayRise: backlog, usual: fair ? productive.baseline_pct : null }
}

/** The session seen last: on several monitors, the one that changed last. */
function latestOf({ blocks }: SessionsResponse): SessionBlock | undefined {
  return [...blocks].sort((a, b) => b.end.localeCompare(a.end) || b.start.localeCompare(a.start))[0]
}

/** Everything Home shows about today. */
export function useToday() {
  const qc = useQueryClient()
  const today = toDateStr(new Date())
  const { status, down } = useDaemonStatus()

  // The top bar keeps this one fresh, every 30 s.
  const insights = useQuery({
    queryKey: queryKeys.insightsSummary(today, 'day'),
    queryFn: () => api.getInsightsSummary(today, 'day'),
  })
  const sessions = useQuery({ queryKey: queryKeys.sessions(today), queryFn: () => api.getSessions(today) })
  const { data: settings } = useQuery({ queryKey: queryKeys.settings(), queryFn: api.getSettings })

  // Follow it with the sessions, so that both tell of the same moment. This also asks again
  // for sessions that failed to load.
  const { refetch, dataUpdatedAt: sessionsAt } = sessions
  const { dataUpdatedAt: insightsAt } = insights
  useEffect(() => {
    if (insightsAt - sessionsAt > 10_000) void refetch({ cancelRefetch: false })
  }, [insightsAt, sessionsAt, refetch])

  // The latest journal is today's, or that of the last day before it with captures. Yesterday's
  // month, because on the 1st that day is in the month before.
  const { data: todaysJournal } = useQuery({
    queryKey: queryKeys.journal(today), queryFn: () => api.getJournal(today), retry: false,
  })
  const yesterday = new Date()
  yesterday.setDate(yesterday.getDate() - 1)
  const month = toDateStr(yesterday).slice(0, 7)
  const { data: dates } = useQuery({
    queryKey: queryKeys.activityDates(month), queryFn: () => api.getActivityDates(month), enabled: todaysJournal === null,
  })
  const before = dates?.filter(d => d < today).sort().at(-1)
  const { data: lastJournal } = useQuery({
    queryKey: queryKeys.journal(before ?? ''), queryFn: () => api.getJournal(before!), retry: false, enabled: !!before,
  })
  const journal = todaysJournal ?? lastJournal
  const journalText = firstParagraph(journal?.content ?? '')

  const resume = useMutation({
    mutationFn: () => api.setPaused(false),
    onSuccess: () => Promise.all([
      qc.invalidateQueries({ queryKey: queryKeys.status() }), qc.invalidateQueries({ queryKey: queryKeys.settings() }),
    ]),
  })

  const day = insights.data && sessions.data && {
    insights: insights.data,
    sessions: sessions.data,
    waiting: sessions.data.waiting_count,
    focus: focusOf(insights.data, sessions.data.waiting_count),
    latest: latestOf(sessions.data),
  }
  const recording = status?.status === 'capturing'
  const live = recording && !!day?.latest
    && Date.now() - Date.parse(day.latest.end) < day.sessions.gap_split_seconds * 1000

  return {
    today, status, down, day, recording, live, resume,
    failed: !down && (insights.isError || sessions.isError),
    noModel: !!settings && !settings.chat_provider.model,
    journal: journal && journalText ? { date: journal.date, text: journalText } : null,
  }
}

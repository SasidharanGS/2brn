import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { RESUMABLE, unavailableWhy } from '../../electron/trayMenu'
import SessionLane from '../components/shared/SessionLane'
import { useAppDate } from '../context/DateContext'
import { useAskNavigation } from '../hooks/useAskNavigation'
import { useToday } from '../hooks/useToday'
import { catVar, tint } from '../utils/design'
import { fmtClock, fmtDur } from '../utils/time'
import { Page, Heading, Caption, SectionLabel, AskBox, Button, EmptyState, Icon, Notice } from '../ui-kit'

type Today = ReturnType<typeof useToday>
type Day = NonNullable<Today['day']>

function journalTitle(date: string, today: string): string {
  if (date === today) return "Today's journal"
  const [then, now] = [date, today].map(d => new Date(`${d}T12:00:00`))
  return Math.round((now.getTime() - then.getTime()) / 86_400_000) === 1 ? "Yesterday's journal"
    : `Journal of ${then.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'short' })}`
}

export default function Home() {
  const home = useToday()
  const { today, day, journal } = home
  const recorded = day && day.sessions.blocks.length > 0

  return (
    <Page>
      <Heading>Your Second Brain</Heading>
      <Caption style={{ marginTop: 'var(--k-space-2xs)' }}>
        {new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}
      </Caption>

      <Ask />
      <Problems home={home} />

      <div className="k-home">
        {recorded ? (
          <>
            <Numbers day={day} today={today} />
            <Sessions day={day} today={today} live={home.live} />
            <Apps day={day} today={today} wide={!journal} />
          </>
        ) : day ? (
          <div style={{ gridColumn: '1 / -1' }}>
            <EmptyState dashed icon="timeline" title="Nothing recorded yet today">
              {home.recording && 'This page fills in as you work.'}
            </EmptyState>
          </div>
        ) : home.failed ? (
          <div style={{ gridColumn: '1 / -1' }}><EmptyState icon="warn" title="Couldn't load today" /></div>
        ) : !home.down && (
          <Caption>Loading…</Caption>
        )}
        {journal && (
          <Tile title={journalTitle(journal.date, today)} to="journal" date={journal.date} wide={!recorded}>
            <p className="k-home-journal">{journal.text}</p>
          </Tile>
        )}
      </div>
    </Page>
  )
}

/** Holds what is typed, so that a key press doesn't draw the whole day again. */
function Ask() {
  const [question, setQuestion] = useState('')
  const ask = useAskNavigation()
  return (
    <div style={{ marginTop: 'var(--k-space-md)' }}>
      <AskBox value={question} onChange={setQuestion} onSubmit={() => ask(question)} placeholder="Ask anything about your past activity…" />
    </div>
  )
}

/** One part of the page. All of it opens the screen that has the details, on `date`. */
function Tile({ title, to, date, wide, children }: { title: string; to: string; date: string; wide?: boolean; children: ReactNode }) {
  const { setSelectedDate } = useAppDate()
  return (
    <section className="k-home-tile" aria-label={title} data-wide={wide || undefined}>
      <div className="k-home-head">
        <SectionLabel>{title}</SectionLabel>
        <Link className="k-home-link" to={`/${to}`} onClick={() => setSelectedDate(date)}>{to}<Icon name="chevronR" size={13} /></Link>
      </div>
      {children}
    </section>
  )
}

/** What stops 2brn from recording or describing the day, each with its way out. */
function Problems({ home: { status, down, noModel, resume } }: { home: Today }) {
  const stopped = down ? null
    : status?.status === 'paused' ? 'Recording is paused.'
    : status?.status === 'locked' ? 'Recording has stopped: 2brn needs your screenshot password.'
    : status?.status === 'unavailable' ? `Recording has stopped: ${unavailableWhy(status.unavailable_reason ?? '')}.`
    : null
  // As in the menu-bar menu: Resume also asks to share the screen again.
  const resumable = status?.status === 'paused' || RESUMABLE.has(status?.unavailable_reason ?? '')
  return (
    <div role="status" className="k-home-problems">
      {stopped && (
        <Notice>
          {stopped}
          {resumable ? <Button onClick={() => resume.mutate()} disabled={resume.isPending}>Resume</Button>
            : status?.status === 'locked' ? <Link className="k-link" to="/settings">Open Settings</Link>
            : <Link className="k-link" to="/setup">Run setup again</Link>}
        </Notice>
      )}
      {noModel && (
        <Notice>
          No AI model is set up, so 2brn can't describe what it records.
          <Link className="k-link" to="/setup">Set one up</Link>
        </Notice>
      )}
    </div>
  )
}

/** The headline: today's focused share, or why there isn't one yet. */
function headline({ focus, waiting, insights }: Day): { figure: string; text?: string; note?: string } {
  const queue = `${waiting.toLocaleString()} ${waiting === 1 ? 'capture' : 'captures'} from today ${waiting === 1 ? 'is' : 'are'} waiting for your AI model.`
  if (!focus.known) {
    return focus.why === 'early' ? { figure: 'Too early to tell', note: 'Less than half an hour on screen so far.' }
      : focus.why === 'waiting' ? { figure: 'Not known yet', note: queue }
      : { figure: 'Not known', note: 'Nothing on screen so far could be described.' }
  }
  const pct = Math.round(focus.pct)
  const usual = focus.usual === null ? null : Math.round(focus.usual)
  return {
    figure: `${pct}%`,
    text: 'of screen time focused or productive',
    note: focus.mayRise ? `It may still rise: ${queue}`
      : usual === null ? undefined
      : `${pct > usual ? 'Higher than' : pct < usual ? 'Lower than' : 'The same as'} your ${insights.comparison.baseline_label} of ${usual}%.`,
  }
}

function Numbers({ day, today }: { day: Day; today: string }) {
  const { figure, text, note } = headline(day)
  const top = day.focus.known && day.insights.categories.find(c => c.task_category !== 'unclassified')
  return (
    <Tile title="Focus today" to="insights" date={today} wide>
      <div className="k-home-stats">
        <div className="k-home-headline">
          <div className="k-home-figure" data-main={day.focus.known || undefined}>{figure}</div>
          <div>
            {text && <div>{text}</div>}
            {note && <div className="k-home-note">{note}</div>}
          </div>
        </div>
        <div>
          <div className="k-home-figure">{fmtDur(day.insights.observed_seconds)}</div>
          <div className="k-home-note">on screen</div>
        </div>
        {top && (
          <div>
            <div className="k-home-figure">{top.task_category}</div>
            <div className="k-home-note">top category</div>
          </div>
        )}
      </div>
    </Tile>
  )
}

/** The day so far as strips of colour, one for each monitor, and what is on screen now. */
function Sessions({ day: { sessions, latest, insights }, today, live }: { day: Day; today: string; live: boolean }) {
  const { blocks } = sessions
  const from = Date.parse(blocks[0].start)
  const to = Math.max(Date.now(), ...blocks.map(b => Date.parse(b.end)))
  const monitors = [...new Set(blocks.map(b => b.monitor_index))].sort((a, b) => a - b)
  return (
    <Tile title="Your day" to="timeline" date={today} wide>
      {latest && (
        <div className="k-home-now">
          <span className="k-home-note">{live ? 'Now' : `Last at ${fmtClock(latest.end)}`}</span>
          <span className="k-home-now-app">{latest.app_name ?? 'Unknown app'}</span>
          <span className="k-home-note">{fmtDur(latest.duration_seconds)}</span>
          {latest.summary && <span className="k-home-note k-home-now-what">{latest.summary}</span>}
        </div>
      )}
      <div className="k-home-strip">
        <span className="k-ins-num">{fmtClock(from)}</span>
        <div aria-hidden="true">
          {monitors.map(m => <SessionLane key={m} blocks={blocks.filter(b => b.monitor_index === m)} from={from} to={to} />)}
        </div>
        <span className="k-ins-num">{fmtClock(to)}</span>
      </div>
      <ul className="k-home-legend">
        {insights.categories.map(c => (
          <li key={c.task_category} style={tint(catVar(c.task_category))}>
            <span aria-hidden="true" className="k-dot" />{c.task_category} {fmtDur(c.seconds)}
          </li>
        ))}
      </ul>
    </Tile>
  )
}

function Apps({ day: { insights }, today, wide }: { day: Day; today: string; wide: boolean }) {
  const apps = insights.top_apps.slice(0, 4)
  return (
    <Tile title="Top apps" to="insights" date={today} wide={wide}>
      <ul style={{ display: 'flex', flexDirection: 'column', gap: 'var(--k-space-sm)' }}>
        {apps.map(app => (
          <li key={app.app_name} className="k-home-app">
            <span className="k-ins-app-name">{app.app_name}</span>
            <div className="k-ins-app-track"><div className="k-ins-app-bar" style={{ width: `${(app.seconds / apps[0].seconds) * 100}%` }} /></div>
            <span className="k-ins-num">{fmtDur(app.seconds)}</span>
          </li>
        ))}
      </ul>
    </Tile>
  )
}

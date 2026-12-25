// One invented day of someone who runs a small café, and the daemon's answers built from it.
// Nothing here is anyone's real activity. Everything the app shows is worked out from BLOCKS
// and MOMENTS, so the pages agree with each other.

export const NOW = '2026-10-08T17:40:00Z' // a Thursday; the recorder's clock starts here, in UTC
const TODAY = NOW.slice(0, 10)
const TUESDAY = '2026-10-06'

// start, end, app, category, state, summary
const BLOCKS = [
  ['08:40', '09:20', 'Mail', 'communication', 'productive', 'Asked the oat milk supplier for autumn prices'],
  ['09:20', '10:50', 'Pages', 'work', 'focused', 'Drafted the launch plan for the autumn menu'],
  ['10:50', '11:15', 'Safari', 'research', 'productive', 'Compared paper cup prices from three suppliers'],
  ['11:15', '12:10', 'Numbers', 'work', 'focused', 'Worked out costs and prices for five new drinks'],
  ['12:10', '12:35', 'Safari', 'play', 'chilling', 'Watched a short film about a lighthouse keeper'],
  ['13:20', '14:05', 'Zoom', 'communication', 'in-meeting', 'Weekly call with the bakery about deliveries'],
  ['14:05', '15:30', 'Figma', 'creative', 'focused', 'Designed the autumn menu board'],
  ['15:30', '15:50', 'Messages', 'communication', 'distracted', 'Chatted about plans for the weekend'],
  ['15:50', '16:45', 'Safari', 'learning', 'focused', 'Learned how to dial in espresso for milk drinks'],
  ['16:45', '17:39', 'Pages', 'work', 'focused', 'Finished the launch plan and sent it for review'],
]

// More of what happened inside those blocks: time, block, summary
const MOMENTS = [
  ['08:41', 0, 'Read three new emails about deliveries'],
  ['08:58', 0, 'Asked the oat milk supplier for autumn prices'],
  ['09:22', 1, 'Opened last year’s autumn plan to compare'],
  ['09:41', 1, 'Drafted the launch plan for the autumn menu'],
  ['10:27', 1, 'Added a tasting evening to the launch plan'],
  ['10:54', 2, 'Compared paper cup prices from three suppliers'],
  ['11:32', 3, 'Worked out costs and prices for five new drinks'],
  ['11:58', 3, 'Raised the maple latte price to cover oat milk'],
  ['12:12', 4, 'Watched a short film about a lighthouse keeper'],
  ['13:21', 5, 'Weekly call with the bakery about deliveries'],
  ['13:52', 5, 'Agreed on an earlier pastry delivery'],
  ['14:10', 6, 'Sketched three layouts for the menu board'],
  ['14:48', 6, 'Designed the autumn menu board'],
  ['15:33', 7, 'Chatted about plans for the weekend'],
  ['15:54', 8, 'Learned how to dial in espresso for milk drinks'],
  ['16:20', 8, 'Took notes on grind size and milk texture'],
  ['16:49', 9, 'Checked the launch plan against the budget'],
  ['17:28', 9, 'Finished the launch plan and sent it for review'],
]

const at = (time, day = TODAY) => `${day}T${time}:00Z`
const seconds = ([start, end]) => (Date.parse(at(end)) - Date.parse(at(start))) / 1000

const blocks = BLOCKS.map(b => ({
  start: at(b[0]), end: at(b[1]), duration_seconds: seconds(b), monitor_index: 0, monitor_name: null,
  app_name: b[2], task_category: b[3], dominant_state: b[4], sample_count: seconds(b) / 60, summary: b[5],
}))
const observed = blocks.reduce((sum, b) => sum + b.duration_seconds, 0)

/** Seconds per value of `key`, longest first, as the daemon sends them. */
function buckets(key, name) {
  const totals = new Map()
  for (const b of blocks) totals.set(b[key], (totals.get(b[key]) ?? 0) + b.duration_seconds)
  return [...totals].sort((a, b) => b[1] - a[1]).map(([value, secs]) => ({ [name]: value, seconds: secs, pct: (secs / observed) * 100 }))
}

const hours = Array.from({ length: 24 }, (_, hour) => {
  const from = Date.parse(at(`${String(hour).padStart(2, '0')}:00`))
  const byState = {}
  for (const b of blocks) {
    const inside = (Math.min(Date.parse(b.end), from + 3600e3) - Math.max(Date.parse(b.start), from)) / 1000
    if (inside > 0) byState[b.dominant_state] = (byState[b.dominant_state] ?? 0) + inside
  }
  const states = Object.entries(byState).sort((a, b) => b[1] - a[1])
  const total = states.reduce((sum, [, s]) => sum + s, 0)
  return {
    hour, pct: (total / observed) * 100, dominant_state: states[0]?.[0] ?? null,
    by_state_pct: Object.fromEntries(states.map(([state, s]) => [state, (s / observed) * 100])),
  }
})

const states = buckets('dominant_state', 'productivity_state')
const share = (...names) => states.filter(s => names.includes(s.productivity_state)).reduce((sum, s) => sum + s.pct, 0)

const INSIGHTS = {
  period: 'day', date: TODAY, range: { start: TODAY, end: TODAY, span_days: 1 },
  observed_seconds: observed,
  categories: buckets('task_category', 'task_category'),
  productivity_states: states,
  top_apps: buckets('app_name', 'app_name'),
  hourly_heatmap: hours,
  comparison: {
    baseline_label: '7-day average',
    active: { current_pct: 100, baseline_pct: 96 },
    productive: { current_pct: share('focused', 'productive'), baseline_pct: 71 },
    distracted: { current_pct: share('distracted', 'procrastinating'), baseline_pct: 7 },
  },
  recurring_activities: [
    { canonical_summary: 'Writing the autumn launch plan', occurrences: 140, approx_seconds: 8400, variant_count: 4 },
    { canonical_summary: 'Designing the menu board', occurrences: 85, approx_seconds: 5100, variant_count: 2 },
  ],
}

const JOURNAL = `# A launch plan, start to finish

The autumn menu took most of the day, and by the evening the plan was out for review.

## Morning
You asked the oat milk supplier for autumn prices, then settled into the **launch plan** for an hour and a half. After comparing paper cup prices you worked out what five new drinks cost to make. The maple latte went up a little to cover the oat milk.

## Afternoon
The weekly call with the bakery ended with an earlier pastry delivery. Then came the longest quiet stretch of the day: **the menu board**, from three rough layouts to one finished design.

## Worth remembering
- The bakery now delivers earlier
- The launch plan includes a tasting evening
- You took notes on grind size and milk texture
`

const BLOG = `# Pricing a menu without guessing

Five new drinks, one spreadsheet, and a maple latte that turned out to cost more than it looked.

## Start with the milk
Oat milk was the biggest surprise. Asking the supplier first meant the prices were real before the menu was.

## Then design the board
With the numbers settled, the menu board only had one job: make five drinks easy to choose between.
`

export const QUESTION = 'what was that cold brew article I read on tuesday?'
const ANSWER = 'It was **“Cold brew, minus the wait”**, which you read on Tuesday at 14:12 [1]. '
  + 'Its main idea: a coarse grind and two hours of gentle shaking can stand in for a night in the fridge.\n\n'
  + 'You used it this morning. The launch plan lists a cold brew at one part coffee to eight parts water [2].'

const EVIDENCE = {
  period: null,
  sources: [
    { kind: 'activity', title: 'Safari', text: 'Read “Cold brew, minus the wait”, about making cold brew in two hours', detail: 'learning · focused', start: `${TUESDAY}T14:12:00`, end: null, capture_id: 1 },
    { kind: 'activity', title: 'Pages', text: 'Drafted the launch plan for the autumn menu', detail: 'work · focused', start: `${TODAY}T09:41:00`, end: null, capture_id: 2 },
  ],
}

/** What POST /chat streams: [milliseconds to wait, event]. */
export const ANSWER_EVENTS = [
  [350, { reading: { entries: 24, notes: 0, period: null } }],
  ...ANSWER.split(/(?<= )/).map((chunk, i) => [i === 0 ? 700 : 38, { chunk }]),
  [150, { evidence: EVIDENCE }],
]

const conversation = (id, title, updated_at, preview) => ({ id, title, preview, updated_at, created_at: updated_at, message_count: 2 })

const SETTINGS = {
  chat_provider: { type: 'ollama', base_url: 'http://localhost:11434', model: 'qwen3:14b' },
  has_chat_key: false, secret_store_available: true,
  capture_interval_seconds: 60, change_cooldown_seconds: 5, max_idle_tick_seconds: 16, similarity_threshold: 0.95,
  purge_months: 12, screenshot_months: 3, paused: false, blog_mirror_enabled: false,
  screenshot_encryption_enabled: true, screenshot_encryption_locked: false,
  journal_schedule: { hour: 21, minute: 0 },
  blog_schedule: { frequency: 'weekly', hour: 18, minute: 0, day: 1, days_of_week: ['fri'] },
  joplin_enabled: false, joplin_db_path: '', lan_access: false,
}

const CAPTURES = observed / 60

const GET = {
  '/status': { status: 'capturing', unavailable_reason: null, capture_count_today: CAPTURES, unclassified_count: 0, last_captured_at: NOW, daemon_version: '0.2.0' },
  '/activities/dates': [1, 2, 3, 5, 6, 7, 8].map(d => `2026-10-0${d}`),
  '/activities': MOMENTS.map(([time, block, summary], i) => ({
    id: i + 1, capture_id: i + 1, started_at: at(time), summary, tags: null,
    task_category: BLOCKS[block][3], task_category_confidence: 0.9,
    productivity_state: BLOCKS[block][4], productivity_confidence: 0.9,
    category_overridden_by_user: false, app_name: BLOCKS[block][2], window_title: null,
  })),
  '/sessions': {
    date: TODAY, capture_count: CAPTURES, capture_interval_seconds: 60, gap_split_seconds: 300, waiting_count: 0, blocks,
    totals: {
      observed_seconds: observed,
      by_category: Object.fromEntries(buckets('task_category', 'k').map(b => [b.k, b.seconds])),
      by_app: Object.fromEntries(buckets('app_name', 'k').map(b => [b.k, b.seconds])),
    },
  },
  '/insights/summary': INSIGHTS,
  '/settings': SETTINGS,
  '/chat/conversations': [
    conversation('a', 'How long did the menu board take?', at('16:50'), 'About 1h 25m, all of it in Figma this afternoon.'),
    conversation('b', 'Which cup supplier was cheapest?', at('18:05', '2026-10-07'), 'The second one, once delivery is counted.'),
  ],
  '/instructions': [
    { id: 1, title: 'Tone', body: 'Write the journal in short, plain sentences.', enabled: true, created_at: NOW },
    { id: 2, title: 'Skip small things', body: 'Leave out anything that took less than five minutes.', enabled: true, created_at: NOW },
  ],
  '/connection-info': { hostname: 'my-computer', port: 7842, lan_access: false, lan_configured: false, lan_urls: [] },
  '/debug/status': {
    daemon: { status: 'capturing', capture_count_today: CAPTURES, last_captured_at: NOW, paused: false },
    gateway: { url: 'http://localhost:11434', reachable: true, model: 'qwen3:14b' },
    search_index: { activity_memories: 3120, note_memories: 0 }, last_error: null,
  },
  '/logs': { lines: [] },
  '/data/storage': { screenshots: 2_430_000_000, database: 61_000_000, other: 5_200_000 },
}

/** The daemon's JSON answer to a GET. A list nothing above fills in is empty. */
export function answer(pathname) {
  if (pathname in GET) return GET[pathname]
  const page = { date: TODAY, generated_at: at('17:36'), edited_by_user: false }
  if (pathname.startsWith('/journal/')) return { ...page, content: JOURNAL }
  if (pathname.startsWith('/blog/')) return { ...page, content: BLOG }
  return []
}

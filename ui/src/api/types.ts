export interface DaemonStatus {
  /** locked: screenshot encryption is on but its password isn't loaded, so nothing is captured.
   *  unavailable: excluded apps can't be checked on this system, or on Wayland screen
   *  sharing isn't running, so nothing is captured. */
  status: 'capturing' | 'paused' | 'locked' | 'unavailable' | 'error'
  /** Why, while status is unavailable: a Wayland desktop whose windows 2brn can't see
   *  (not GNOME, KDE Plasma, Sway or Hyprland), GNOME on Wayland without 2brn's extension
   *  answering, or the window list can't be read. Or, on Wayland, screen sharing (the
   *  ScreenCast portal) is starting or waiting for the prompt, was declined, ended, or
   *  isn't offered by the desktop. */
  unavailable_reason:
    | 'wayland' | 'gnome_extension' | 'no_window_list'
    | 'screen_unreadable' | 'screencast_pending' | 'screencast_cancelled' | 'screencast_stopped' | 'screencast_unavailable'
    | null
  capture_count_today: number
  /** Captures the model hasn't described yet. Older daemons don't send it. */
  unclassified_count?: number
  last_captured_at: string | null
  daemon_version: string
}

export interface ActivityRecord {
  id: number
  capture_id: number | null
  started_at: string
  summary: string | null
  tags: string | null
  task_category: string | null
  task_category_confidence: number | null
  productivity_state: string | null
  productivity_confidence: number | null
  category_overridden_by_user: boolean
  /** From the activity's capture; labels the row when the summary is empty. */
  app_name: string | null
  window_title: string | null
}

export interface JournalEntry {
  date: string
  content: string | null
  generated_at: string | null
  edited_by_user: boolean
}

export interface BlogPost {
  date: string
  content: string | null
  generated_at: string | null
  edited_by_user: boolean
}

export interface SessionBlock {
  start: string
  end: string
  duration_seconds: number
  monitor_index: number
  monitor_name: string | null
  app_name: string | null
  task_category: string | null
  dominant_state: string | null
  sample_count: number
  summary: string | null
}

export interface SessionsResponse {
  date: string
  capture_count: number
  capture_interval_seconds: number
  gap_split_seconds: number
  /** Captures of this day the model hasn't described yet. */
  waiting_count: number
  blocks: SessionBlock[]
  totals: {
    observed_seconds: number
    by_category: Record<string, number>
    by_app: Record<string, number>
  }
}

// ── Insights summary (Day / Week / Month) ─────────────────────────────────────
// All pct values are shares of observed block-time (interval union).

export type InsightsPeriod = 'day' | 'week' | 'month'

export interface InsightsCategoryBucket {
  task_category: string
  seconds: number
  pct: number
}

export interface InsightsStateBucket {
  productivity_state: string
  seconds: number
  pct: number
}

export interface InsightsAppBucket {
  app_name: string
  seconds: number
  pct: number
}

export interface HeatmapCell {
  hour: number  // 0–23
  pct: number
  dominant_state: string | null
  by_state_pct: Record<string, number>
}

export interface ComparisonMetric {
  current_pct: number
  baseline_pct: number
}

export interface InsightsComparison {
  baseline_label: string  // "7-day average" | "4-week average" | "3-month average"
  active: ComparisonMetric
  productive: ComparisonMetric
  distracted: ComparisonMetric
}

export interface RecurringActivity {
  canonical_summary: string
  occurrences: number
  approx_seconds: number  // occurrences × capture interval
  variant_count: number
}

export interface InsightsSummary {
  period: InsightsPeriod
  date: string
  range: { start: string; end: string; span_days: number }
  observed_seconds: number
  categories: InsightsCategoryBucket[]
  productivity_states: InsightsStateBucket[]
  top_apps: InsightsAppBucket[]
  hourly_heatmap: HeatmapCell[]
  comparison: InsightsComparison
  recurring_activities: RecurringActivity[]
}

export interface ProviderConfig {
  type: string
  base_url: string
  model: string
  extra_headers?: Record<string, string>
}

export interface ScheduleConfig {
  hour: number
  minute: number
}

export interface BlogScheduleConfig {
  frequency: 'daily' | 'monthly' | 'weekly'
  hour: number
  minute: number
  day: number
  days_of_week: string[]
}

export interface AppSettings {
  chat_provider: ProviderConfig
  has_chat_key: boolean
  secret_store_available: boolean
  capture_interval_seconds: number
  change_cooldown_seconds: number
  max_idle_tick_seconds: number
  similarity_threshold: number
  purge_months: number
  screenshot_months: number
  paused: boolean
  blog_mirror_enabled: boolean
  screenshot_encryption_enabled: boolean
  screenshot_encryption_locked: boolean
  journal_schedule: ScheduleConfig
  blog_schedule: BlogScheduleConfig
  joplin_enabled: boolean
  joplin_db_path: string
  lan_access: boolean
}

export interface ProviderConfigUpdate {
  type?: string
  base_url?: string
  model?: string
  extra_headers?: Record<string, string>
  api_key?: string
}

export interface SettingsUpdateRequest {
  chat_provider?: ProviderConfigUpdate
  capture_interval_seconds?: number
  change_cooldown_seconds?: number
  max_idle_tick_seconds?: number
  similarity_threshold?: number
  purge_months?: number
  screenshot_months?: number
  blog_mirror_enabled?: boolean
  journal_schedule?: ScheduleConfig
  blog_schedule?: BlogScheduleConfig
  joplin_enabled?: boolean
  joplin_db_path?: string
  lan_access?: boolean
}

/** One provider's result from "Test connection"; `error` is a plain sentence. */
export interface ProviderCheck {
  ok: boolean
  error: string | null
}

export interface BackfillResponse {
  ok: boolean
  queued: number
  remaining: number
  // Present only when include_sparse was requested
  sparse_cloned?: number
  sparse_queued?: number
  sparse_deferred?: number
}

export interface AppExclusion {
  app_name: string
  added_at: string
}

export interface UserInstruction {
  id: number
  title: string
  body: string
  enabled: boolean
  created_at: string
}

export interface LogLine {
  ts: string  // "HH:MM:SS"
  level: 'INFO' | 'WARNING' | 'ERROR' | 'DEBUG'
  msg: string
}

export interface DebugStatus {
  daemon: {
    status: string
    capture_count_today: number
    last_captured_at: string | null
    paused: boolean
  }
  gateway: {
    url: string
    reachable: boolean
    model: string
  }
  search_index: {
    activity_memories: number
    note_memories: number
  }
  last_error: { ts: string; msg: string } | null
}

// ── Plugins ───────────────────────────────────────────────────────────────────

export interface Plugin {
  id: number
  name: string
  command: string
  args: string[]
  env_keys: string[]
  enabled: boolean
  created_at: string
  last_health_at: string | null
  last_health_ok: boolean | null
  last_health_error: string | null
}

export interface PluginRule {
  id: number
  plugin_id: number
  title: string
  rule_text: string
  enabled: boolean
  trigger: string
  tool_name: string | null
  args_template: Record<string, unknown> | null
  parse_status: 'pending' | 'ok' | 'error'
  parse_error: string | null
  parsed_at: string | null
  created_at: string
}

export interface PluginTool {
  name: string
  description: string
  input_schema: Record<string, unknown>
}

export interface RuleExecution {
  id: number
  rule_id: number
  started_at: string
  ended_at: string | null
  status: 'ok' | 'error' | 'timeout' | 'running'
  error: string | null
  payload: Record<string, unknown> | null
  result: Record<string, unknown> | null
}

export interface PluginCreate {
  name: string
  command: string
  args?: string[]
  env?: Record<string, string>  // values are stashed in keychain; only key names persist
}

export interface PluginUpdate {
  command?: string
  args?: string[]
  env?: Record<string, string>
  enabled?: boolean
}

export interface RuleCreate {
  plugin_id: number
  title: string
  rule_text: string
  enabled?: boolean
}

export interface RuleUpdate {
  title?: string
  rule_text?: string
  enabled?: boolean
}

// ── Devices (mobile pairing / per-device LAN tokens) ──────────────────────────

export interface DeviceRecord {
  id: number
  name: string
  created_at: string
  last_seen_at: string | null
}

/** Returned only at creation — carries the plaintext token for the QR. */
export interface CreatedDevice {
  id: number
  name: string
  token: string
}

export interface ConnectionInfo {
  hostname: string
  port: number
  /** Whether the daemon is actually listening on the LAN right now. */
  lan_access: boolean
  /** The saved setting; differs from `lan_access` until the daemon restarts (absent on older daemons). */
  lan_configured?: boolean
  lan_urls: string[]
}

/** A saved chat conversation in the history list (#373). */
export interface ChatConversationSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
  message_count: number
  /** The latest successful reply (or the last question), flattened and shortened. */
  preview: string
}

/** The dates an answer was drawn from, in local time (no offset); `end` is exclusive. */
export interface ChatPeriod {
  start: string
  end: string
  /** Chosen by a question rather than the calendar. */
  named: boolean
}

/** An entry an answer cited (#383); its place in the list is its number in the text. */
export interface ChatSource {
  kind: 'activity' | 'note'
  /** The app, or the note's title. */
  title: string
  text: string
  /** Category and state, or the note's notebook. */
  detail: string
  /** Local time, no offset; null for undated notes. */
  start: string | null
  end: string | null
  capture_id: number | null
}

export interface ChatEvidence {
  sources: ChatSource[]
  /** null when every date was searched. */
  period: ChatPeriod | null
}

/** What the model is reading before it answers. Notes come from any date. */
export interface ChatReading {
  entries: number
  notes: number
  period: ChatPeriod | null
}

export interface ChatStoredMessage extends ChatEvidence {
  id: number
  role: 'user' | 'assistant'
  content: string
  /** A failed or cut-off reply. */
  error: boolean
  created_at: string
}

export interface ChatConversation {
  id: string
  title: string
  created_at: string
  updated_at: string
  messages: ChatStoredMessage[]
}

/** Bytes in the data folder. */
export interface StorageUse {
  screenshots: number
  database: number
  other: number
}

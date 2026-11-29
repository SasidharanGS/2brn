# Handoff: 2brn — Second Brain (full app UI)

> A complete, self‑contained design reference for the **2brn** desktop app — nine
> screens plus a persistent sidebar, top status bar, two slide‑in right panels, and a
> boot splash. Rendered in a strict two‑color + one‑accent "typography‑is‑the‑interface"
> design language with light/dark theming.

---

## 0. TL;DR for the implementing agent

- The files under **`prototype/`** are a **design reference written in HTML/React‑via‑Babel**. They are NOT meant to be shipped as‑is. **Recreate** these screens in the target codebase using its existing framework, component library, and conventions. If there is no codebase yet, the real app is **Electron + React + TypeScript + Tailwind** (see §11) — match that.
- **Fidelity: HIGH.** Colors, type, spacing, and interactions here are final and intentional. Reproduce them faithfully.
- To **see it running**, open **`2brn-standalone-RUNME.html`** (one self‑contained file, works offline, no server). Or run the source: open `prototype/index.html` (it loads `../design-system/styles.css`).
- The entire visual system is driven by **CSS variables / design tokens** in `design-system/`. Port those tokens first (§7); everything else references them.
- The whole thing is **two colors** (`--bg`, `--fg`) + a muted **muted‑text** tint + a single functional **brick‑red accent**. Productivity *state* is encoded by **monochrome intensity** (a 5‑step ramp), never by hue. Do not introduce new colors.

---

## 1. Overview

2brn ("second brain") is a local‑first desktop app that continuously captures the
user's screen, runs OCR + AI inference, and builds a searchable activity history. This
package is the **UI layer**: a faithful re‑skin of every screen into a minimal,
monochrome, typography‑led design language.

Information architecture:

- A **fixed left sidebar** (wordmark, 9 nav items, calendar/debug toggles, a live "capturing" footer).
- A **persistent top bar** (status strip `now · top · focused%` on the left, a theme switcher on the right).
- A **routed content area** showing one of nine screens.
- Two **right‑side panels** (calendar, debug) that slide in on certain screens.
- A **boot splash** (animated canvas) shown on first load.

---

## 2. About the design files

Everything in `prototype/` is a **design prototype**. It happens to be built with React
loaded in‑browser through Babel (no build step) purely so it runs by double‑clicking an
HTML file. **Do not copy this architecture.** Your job is to **recreate the look and
behavior** in the target app's real environment using its established patterns
(components, routing, state, styling system).

What to treat as authoritative:

1. **Design tokens** (`design-system/`) — the exact colors, type scale, spacing scale, intensity ramp. Port these first.
2. **Per‑screen specs** in this README (§5) — layout, components, exact copy.
3. **The running prototype** — for anything ambiguous, open `2brn-standalone-RUNME.html` and inspect.

---

## 3. Fidelity

**High‑fidelity.** Final colors (exact hex), final typography (Inter, weights 300/400
only), final spacing (rem scale), final interactions. Recreate pixel‑faithfully using
the codebase's own primitives. The only deliberately "fake" parts are the **data**
(a single sample day) and the **chat replies** (canned keyword matches) — wire those to
real data/LLM in production.

---

## 4. Global layout & chrome

### 4.1 App shell (CSS, see `prototype/index.html`)

```
┌────────────────────────────────────────────────────────────┐
│ sidebar │  top bar (status • theme)                         │
│ (fixed) ├───────────────────────────────────────┬──────────┤
│         │                                        │  right   │
│         │           routed content               │  panel   │
│         │                                        │ (optional)│
│         │                                        │          │
│         │  live "capturing" footer (in sidebar)  │          │
└─────────┴────────────────────────────────────────┴──────────┘
```

Layout variables (defined on `:root` in `index.html`, app‑scoped — keep them at the app shell level, not in the global token file):

| Variable | Value | Meaning |
|---|---|---|
| `--sidebar-w` | `clamp(168px, 13vw, 208px)` | sidebar width (collapses to `60px` ≤640px) |
| `--topbar-h` | `56px` | top bar height |
| `--panel-w` | `clamp(264px, 22vw, 320px)` | right panel width |
| `--content-pad` | `clamp(1.5rem, 3.4vw, 3.5rem)` | content + top‑bar horizontal padding (kept equal so the status strip aligns to content) |
| `--text-hero` | `clamp(2rem, 2.6vw, 2.9rem)` | home headline |
| `--font-mono` | `ui-monospace, "SF Mono", Menlo, Consolas, monospace` | monospace stack, used ONLY for technical readouts (capturing footer, debug logs, timeline timestamps) |

Key shell rules:
- The content column scrolls (`overflow-y:auto`) **except** for "fill" routes — **chat, plugins, timeline** — which are `height:100%` flex columns that manage their own internal scroll (`data-fill="true"`).
- Root font scales fluidly: `html { font-size: clamp(15.5px, 0.42vw + 11.9px, 19px); }`. Because the whole type scale is in `rem`, this scales the entire UI proportionally with viewport — **preserve this behavior** (or its framework equivalent).
- Custom scrollbars: 6–8px thumb in `--rule`, transparent track (`.brn-scroll`, `.brn-content`).
- Focus ring: `*:focus-visible { outline: 1px solid var(--accent); outline-offset: 2px; }`.

### 4.2 Responsive behavior

| Breakpoint | Behavior |
|---|---|
| ≤1024px | Right‑side panels (calendar/debug) hidden (`.brn-panel { display:none }`) — content keeps full measure |
| ≤820px | Two‑up card grids (`.brn-grid2`) collapse to a single column |
| ≤640px | Sidebar collapses to a **60px icon rail**: nav labels, rail‑button labels, the "brn" half of the wordmark, and the capturing label all hide; nav items center their icons |
| ≤560px | Content padding tightens to `--space-sm`; the secondary top‑bar status items (`top`, `focused`) hide (`.brn-status-extra`) |

This is a desktop‑first app; navigation must remain usable at every width (hence the icon rail rather than hiding the sidebar).

### 4.3 Sidebar (`prototype/brn-sidebar.js`)

- Fixed, full height, 1px right rule. Vertical flex: **wordmark → nav → (margin‑auto) footer**.
- **Wordmark**: `2` in `--fg` + `brn` in `--accent`, `--text-xl`, weight 400, `padding: --space-xs 0 --space-lg`.
- **Nav** (9 items, `gap: 5px`): icon + lowercase label. Each item is a button, `padding: 7px 0 7px 12px`, `--text-sm`, `letter-spacing: --tracking-wide`.
  - Rest: `--muted`, weight 300. Hover: `--fg`. **Active: `--fg`‑less — text is `--accent` (red), weight 400, plus a 2px‑wide × 15px‑tall red bar absolutely positioned on the left edge** (animates height 0→15px).
- **Footer** (`gap: --space-sm`): a "calendar" rail button (only on calendar‑capable routes), a "debug" rail button, then a top‑ruled **live capturing row**: a 6px red dot + `capturing · 42` in mono `--text-2xs` `--muted`.
- Rail buttons (`RailButton`): bordered (`1px --rule`), centered icon+label, `--text-2xs`. Hover → border/text `--muted`→`--fg`. Active → border/text `--muted`/`--fg`.
- Nav order & icons: `home, chat, journal, blog, timeline, insights, instructions, plugins, settings` (icon names match labels except `journal→journal`, see §8).

### 4.4 Top bar (`prototype/top-bar.js`)

- Height `--topbar-h`, 1px bottom rule, horizontal padding `--content-pad`, space‑between.
- **Left — status strip** (`StatusItem` = small `--muted` label + value in `--fg` weight 400):
  - `now` — value `deep_work`, preceded by a **6px red live dot**.
  - `top` — value `coding`. (hidden ≤560px)
  - `focused` — value `33%`. (hidden ≤560px)
  - 1px × 14px `--rule` separators between items.
- **Right — theme switcher** (`ThemeControl`): a bordered segmented control of 3 icon buttons — **sun (light) / monitor (system) / moon (dark)**. Active button: `--accent` background, `--bg` icon. Sets `data-theme="light|dark"` on `<html>` (or removes it for "system" → follows `prefers-color-scheme`).

### 4.5 Right panels (`prototype/panels.js`)

Toggled from the sidebar rail; only available on routes in `CALENDAR_ROUTES = [chat, journal, blog, timeline, insights]` for the calendar; debug is available everywhere.

- **CalendarPanel**: month header with prev/next chevrons (`jun 2026`), a 7‑col day grid (sun‑first). Days with captured data show a tiny **red dot**; the selected day is a solid `--fg` block with `--bg` text; future days are `--rule` (disabled); a "viewing" summary row at the bottom with a close button.
- **DebugPanel**: header (red dot + "debug" + close), a `logs`/`status` tab toggle, and a mono‑font readout. `logs` shows timestamped capture/ocr/inference/embed lines; `status` shows daemon/capture/chroma/provider lines.

### 4.6 Splash (`prototype/splash.js` + `morph.js`)

- Full‑screen overlay on first load. An animated `<canvas>` flickers the three‑line statement **"everything you SAW, / everything you DID, / remembered for YOU."** with cells freezing to full opacity near the cursor (see `morph.js`, a vanilla rAF animation).
- Caption: `2brn · second brain — click to enter`. Cursor `crosshair`.
- Auto‑dismisses after `2600ms` or on click; fades out over `0.4s`. (In production this is optional polish — gate behind a setting; the prototype exposes a "splash on load" + "replay splash" Tweak.)

---

## 5. Screens / views

All screens render inside the content column. Page header pattern (`prototype/screen.js`,
`PageHeader`): a left block with an `h1` (`--text-display`, weight 400,
`letter-spacing: --tracking-tight`) + optional `--muted` subtitle, and an optional right
action slot. `margin-bottom: --space-lg`.

### 5.1 home  (`prototype/home.js`)
- **Purpose**: landing; ask box + quick navigation.
- **Layout**: single column, `max-width: 760px`.
- **Components**:
  - `h1` "your second brain" (`--text-hero`, weight 400) + subtitle `tuesday, 9 june 2026` (`--muted`).
  - **Ask form** (`margin-top: --space-lg`): a 1px‑ruled row — text input (`ask anything about your past activity…`) + a solid **`--accent` "ask" button** (`--bg` text). The whole row's border turns `--accent` on focus‑within; the button darkens to `--accent-strong` on hover. Submitting (with text) routes to **chat**.
  - **navigate**: a `--space-xl` top margin, a "navigate" label, then a 2‑up grid (`.brn-grid2`) of 4 **NavCards**: `journal / today's narrative`, `timeline / activity stream`, `insights / productivity data`, `settings / configure 2brn`. NavCard = bordered button, icon + title (`--text-md` 400) + sub (`--muted` 300); **border turns `--accent` on hover**. Clicking routes.

### 5.2 chat  (`prototype/chat.js`)  — *fill route*
- **Purpose**: ask natural‑language questions about past activity.
- **Layout**: full‑height flex column — filter bar (top) / message stream (scrolls) / composer (bottom).
- **Components**:
  - **Category filter — multi‑select pills** (`CatPill`). A "filter" label, then an **"all categories"** chip followed by one chip per category (§6 list). **Multiple can be selected at once.** Selected chip = **`--accent` fill, `--bg` text, weight 400, with a trailing `×`**; unselected = transparent, `--rule` border, `--muted` text (hover → `--fg`/`--muted` border). Clicking "all categories" clears the selection; "all categories" is shown selected only when nothing else is. *(Note: pill background is intentionally NOT transitioned — only `color`/`border-color` animate — so selection snaps instantly and never sticks mid‑transition.)*
  - **Message stream**: empty state = centered chat icon + "ask anything about your past activity" + a row of **suggested‑prompt pills** (clicking sends them). Messages render as `role` label (`you` / `2brn`) + paragraph (`--text-lg`, `line-height: --leading-loose`), `max-width: --measure`, centered. A "…" thinking placeholder shows for 650ms before the reply.
  - **Composer**: 1px‑ruled row — input (`ask your second brain…`) + a send‑icon button (hover fills `--fg`).
  - **Behavior**: `send()` pushes the user message, shows "…", then after 650ms appends a **canned reply** chosen by keyword match (`B.cannedReplies`, regex on morning/focus/summary; else `B.fallbackReply`). **In production, replace this with a real streaming LLM call.** The category pills are a filter UI; wire them to actually scope the query/results in production.

### 5.3 journal  (`prototype/journal.js`, `GeneratedDoc` + `Journal`)
- **Purpose**: the nightly AI‑generated journal entry.
- **Layout**: `PageHeader` "journal" with a right slot — `daily at 22:00` (schedule, the time in `--fg`) + an "edit" ghost button. Below, a **bordered reading card** (`1px --rule`, `padding: --space-lg`, `max-width: 760px`).
- **Components**: a small `journal — 2026-06-09` eyebrow; one or more body paragraphs (`--text-lg`, `--leading-loose`, weight 300); a "highlights" label + dash‑prefixed list; a "tomorrow" label + dash‑prefixed list; a top‑ruled footer with **edit / regenerate** ghost buttons.

### 5.4 blog  (`prototype/journal.js`, `Blog`)
- **Purpose**: the daily AI‑generated blog post.
- Same `GeneratedDoc` shell; schedule `daily at 23:00`. Content: an `h2` title (`--text-xl`, weight 400) then sections, each an optional label heading + a body paragraph.

### 5.5 timeline  (`prototype/timeline.js`)  — *fill route*
- **Purpose**: browse the day's captured activities, with fast jump‑to‑hour navigation.
- **Layout**: full‑height flex column — header + search + filters (fixed) / then a 2‑column body: **[hour rail | scrollable feed]**.
- **Components**:
  - `PageHeader` "timeline", subtitle `{N} activities · 9 jun 2026`.
  - **Search** input (1px‑ruled, magnifier icon) — filters activities by title/category substring.
  - **Filter pills** (`FilterPill`), single‑select toggles, in two rows: **category** and **state**. State pills carry a small intensity swatch (`--ink-{level}`). Active pill = `--fg` fill, `--bg` text. Selecting filters the feed (and the rail) live.
  - **Hour rail (LEFT)** — the signature interaction, modeled on the Claude desktop "cowork" milestone rail:
    - One row per hour spanning the day's active range (e.g. 07:00→17:00). Each row is a clickable button holding a short **horizontal line**.
    - Line length/intensity encodes activity: hours **with** activity draw a longer line colored by that hour's peak `--ink-{level}`; **empty** hours draw a faint short `--rule` line.
    - **Hover** a tick → the line extends + turns `--accent`, and the **time label appears** (e.g. `09:00 am`, mono font). The native `title` also shows the time.
    - **Click** a tick → the feed **smooth‑scrolls** so that hour's group sits at the top (`scrollTo({top, behavior:'smooth'})`; clicking an empty hour jumps to the next hour that has activity). **Never use `scrollIntoView`** (it disturbs the app layout) — scroll the container by `offsetTop`.
    - A **scroll‑spy** highlights the tick (and that group's heading) for the hour currently at the top of the feed as the user scrolls.
  - **Feed (RIGHT)**, scrollable: activities grouped by hour. Each group has a **sticky hour heading** (mono time + a 1px rule that turns `--accent` when that hour is the active one). Each `ActivityRow` is a 4‑col grid: mono time+am/pm · an 8px intensity dot (`--ink-{level}`) · the title (`--text-md`, weight 400) · a right cluster of a neutral category `Pill` + a state label with its intensity swatch.
  - **Empty state** if filters match nothing.

### 5.6 insights  (`prototype/insights.js`)
- **Purpose**: monochrome productivity analytics for the selected scope.
- **Layout**: `PageHeader` "insights" + a right **day / week / month** segmented control. Then a 2‑up grid, two full‑width cards, then another 2‑up grid.
- **Cards**:
  - **time by category** — vertical bars with a left % axis (top bar `--ink-4`, rest `--ink-2`).
  - **productivity split** — a **monochrome donut** (`Donut`, conic‑gradient of `--ink-{level}` segments with a `--bg` hole) + a legend of state swatches.
  - **top apps** — horizontal proportion bars (top app `--ink-4`, rest `--ink-3`) with % suffixes.
  - **hour‑of‑day activity** — a 24‑column micro‑chart. Its rendering mode follows the **"Hour‑of‑day" Tweak**: `bars` (height by level), `blocks` (contribution‑graph cells), or `dots` (sized dots). Axis labels every 3h.
  - **vs 7‑day average** — rows of `label · today · delta`. **Negative deltas render in `--accent` (red)**; the rest is `--muted`.
  - **recurring activities** — title · `×count` rows.

### 5.7 instructions  (`prototype/instructions.js`)
- **Purpose**: natural‑language rules that customize behavior. Empty by default.
- `PageHeader` "instructions" / "no instructions yet" + a right **"+ new instruction"** accent ghost button. Body: a centered dashed `EmptyState` with an example, e.g. `"when microsoft edge tab is 'opencode', classify app as opencode"`.

### 5.8 plugins  (`prototype/plugins.js`)  — *fill route*
- **Purpose**: MCP servers that extend 2brn. Empty by default.
- **Layout**: two‑pane, full height (negative margin to bleed to content edges). Left pane (240px, 1px right rule): "plugins" / "no plugins" header + "+ add" accent ghost button + empty copy. Right pane: centered `EmptyState` explaining MCP servers + natural‑language rules.

### 5.9 settings  (`prototype/settings.js`)
- **Purpose**: configure providers, capture, storage, integrations.
- **Layout**: a single column, **`max-width: --measure` (560px), centered** (`margin: 0 auto`). A stack of bordered `Card`s with `--space-sm` between them.
- **Cards & fields**:
  - **chat provider** — description + `provider` select (`ollama (local)`, `openai`, `lm studio (local)`, `groq`, `anthropic`, `custom gateway`), `base url`, `model`, `api key` (password; hint: stored in OS keychain, never on disk).
  - **embed provider** — `format` select (`openai_compatible` / `custom`), `model`.
  - **capture** — `capture interval` (sec), `purge after` (months), plus two **SettingRows** (label+hint+`Switch`): "encrypt screenshots at rest" (on), "pause capture" (off).
  - **integrations** — a SettingRow "joplin sync" (on).
- Form atoms are **borderless, bottom‑ruled, lowercase** (`Field`, `TextField`, `SelectField`, `Switch` — §6).

---

## 6. Shared components (`prototype/primitives.js`, `screen.js`)

| Component | What it is |
|---|---|
| `Label` | Tiny uppercase‑feel section label: `--text-2xs`, `--tracking-label`, `--muted`, weight 300. |
| `StateLabel` | Inline state chip: a 7px `--ink-{level}` square + text. |
| `Pill` | Neutral category tag: `--pill-bg` background, `--radius-pill` (3px), `--text-2xs`. |
| `Stat` | Big number (`2.4rem`) + label. |
| `Spark` | Density encoder — same level array rendered as `bars`/`dots`/`blocks` per Tweak. |
| `Bar` | Horizontal proportion bar (label · track · suffix); fill = **`--accent`**. |
| `HeatCell` | Square contribution cell (`--ink-{level}`). |
| `Card` | Bordered section (`1px --rule`, `--space-md` padding) with optional label + right action. |
| `Donut` | Monochrome conic‑gradient donut + legend. |
| `Segmented` | Segmented control (used for insights scope + theme). Active segment = **`--accent`** fill, `--bg` text. |
| `EmptyState` | Centered icon + title + body; optional dashed border. |
| `GhostButton` | Quiet bordered button (edit/regenerate/add). Hover → `--fg` (or `--accent` if `accent` prop) border+text. |
| `Field` / `TextField` / `SelectField` | Borderless, **bottom‑ruled** form atoms, lowercase. |
| `Switch` | Toggle. **On = `--accent` track + `--accent` border**, off = `--bg` + `--rule`; 12px knob slides. |
| `FilterPill` (Timeline) | Single‑select toggle pill; active = `--fg` fill. |
| `CatPill` (Chat) | **Multi‑select** chip; active = `--accent` fill + `×`. |
| `PageHeader`, `Block` (`screen.js`) | Page title/subtitle/action header; ruled content block. |

`Icon` (`prototype/icon.js`) — a thin‑line SVG set (stroke 1.5, `currentColor`, no fills, no emoji), `viewBox 0 0 24 24`. Names: home, chat, journal, blog, timeline, insights, instructions, plugins, settings, calendar, search, send, sun, monitor, moon, close, chevronL, chevronR, plus, edit, refresh, dot, warn. Reproduce these (or map to the codebase's icon library keeping the thin‑line, no‑fill aesthetic).

---

## 7. Design tokens (port these first — `design-system/`)

Linked entry: `design-system/styles.css` → `@import` colors, typography, intensity,
spacing, base. **Theme via `data-theme="light|dark"` on `<html>`** (absent = follow OS).

### 7.1 Colors (`tokens/colors.css`)

Two colors + a muted tint + one accent. **No shadows, no gradients, no rgba overlays, no other hues.**

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#f5f5f0` | `#181818` | page / surface (warm off‑white, not pure white) |
| `--fg` | `#181818` | `#f5f5f0` | headings, body, active (near‑black, not pure black) |
| `--muted` | `#aaaaaa` | `#666666` | labels, secondary text, links at rest |
| `--rule` | `#dddddd` | `#2e2e2e` | 1px dividers & borders |
| `--accent` | `#a23c2e` | `#d2705f` | **the one functional hue** — muted brick red |
| `--accent-strong` | `#88301f` | `#e08573` | accent hover/pressed |
| `--pill-bg` | `var(--rule)` | `var(--rule)` | neutral tag pill bg |

Semantic aliases also defined: `--surface, --text-primary, --text-secondary, --text-link, --text-link-hover, --text-accent, --border`.

**Accent usage rule (important):** the red is reserved for **live / important cues** — the capturing dot, the "now" status dot, days‑with‑data in the calendar, below‑average deltas in insights — and, in this UI, for **primary/active/selected affordances** (the home "ask" button, selected chat chips, active nav item, active segmented/theme segments, switch‑on). Never decorative; never used for the state/intensity encoding.

### 7.2 Intensity ramp (`tokens/intensity.css`) — how state is encoded WITHOUT color

A 5‑step monochrome ramp: `--fg` mixed over `--bg` via `color-mix(in oklab, …)`, so it
**flips automatically in dark mode**. `--ramp-strength` (default `1`) scales contrast.

| Token | Mix | Meaning |
|---|---|---|
| `--ink-0` | `var(--rule)` | empty / idle |
| `--ink-1` | `--fg 18%` | low — chilling / distracted |
| `--ink-2` | `--fg 38%` | mid — communication / meeting |
| `--ink-3` | `--fg 62%` | high — productive |
| `--ink-4` | `--fg 88%` | peak — focused / deep work |

Productivity **state → level** mapping (`prototype/data.js`, `STATE`): `deep_work`/`focused`=4, `productive`=3, `meeting`/`in-meeting`/`communication`=2, `chilling`/`distracted`/`procrastinating`=1, `idle`=0. **Category is never colored** — neutral pill + label only.

### 7.3 Typography (`tokens/typography.css`)

- **Inter** only (variable font at `design-system/assets/fonts/Inter-Variable.ttf`), **weights 300 and 400 ONLY** — never bold. Hierarchy comes from spacing + letter‑spacing, not weight/size jumps. Stack: `"Inter", "Helvetica Neue", Helvetica, Arial, sans-serif`.
- Scale (rem; small on purpose): `--text-2xs .65 / --text-xs .7 / --text-sm .75 / --text-base .8 / --text-md .85 / --text-lg .95 / --text-xl 1.05 / --text-2xl 1.4 / --text-display clamp(1.4rem,3vw,2.2rem)`.
- Letter‑spacing: `--tracking-tight -.02em / --tracking-name .02em / --tracking-snug .05em / --tracking-wide .1em / --tracking-wider .15em / --tracking-nav .2em / --tracking-label .25em`.
- Line‑height: `--leading-tight 1.2 / --leading-snug 1.5 / --leading-normal 1.6 / --leading-relaxed 1.7 / --leading-loose 1.75`.
- Reading measure: `--measure 560px`.

> Note: the app uses a **monospace** stack (`--font-mono`, defined in `index.html`, NOT in the token file) for technical readouts only — capturing footer, debug logs, timeline timestamps.

### 7.4 Spacing & layout (`tokens/spacing.css`)

`--space-xs .5rem(8) / --space-sm 1rem(16) / --space-md 2rem(32) / --space-lg 4rem(64) / --space-xl 8rem(128)`. Generous whitespace is the signature — don't compress on desktop. `--radius-pill 3px` is the **only** radius in the system. `--border-width 1px`.

### 7.5 Base (`tokens/base.css`)

`box-sizing:border-box` everywhere; body = Inter 300, `--bg`/`--fg`, `line-height:--leading-relaxed`, antialiased. Links: `--muted` at rest → `--fg` on hover, only color animates. `::selection` inverts to `--fg`/`--bg`. The one universal transition is `color 0.2s ease`.

---

## 8. Interactions & behavior summary

- **Routing**: sidebar nav switches the content screen (client‑side; the prototype keeps `route` in React state — `home` default). Navigating away from a calendar route closes the calendar panel.
- **Theme**: theme switcher sets `data-theme` on `<html>`; "system" follows `prefers-color-scheme`.
- **Hover/focus**: borders/text shift `--muted`↔`--fg` (or `--accent` for primary affordances); `color 0.2s ease`. Focus‑visible = 1px `--accent` outline.
- **Home ask** → routes to chat when input has text.
- **Chat**: multi‑select category chips; send → optimistic user msg → 650ms "…" → canned reply. **Replace with real LLM streaming.**
- **Timeline**: search + single‑select category/state filters; **clickable hour rail** with hover‑reveal time, smooth scroll‑to‑hour, and scroll‑spy active highlighting.
- **Insights**: day/week/month scope toggle; hour‑of‑day chart mode follows a Tweak.
- **Calendar**: select a day (future disabled); data days dotted red.
- **Splash**: auto/click dismiss with fade.
- **Animation inventory**: splash canvas morph (`morph.js`, rAF); `color/border 0.2s ease` hovers; nav active‑bar height `0.2s`; timeline tick width/color `0.18s` + smooth scroll; splash fade `0.4s`. Respect `prefers-reduced-motion` in production.

### State to manage (per screen)
- App: `route`, `entered` (splash done), `calendarOpen`, `debugOpen`, theme mode, plus the Tweak values (§9).
- Chat: `msgs[]`, `draft`, `cats[]` (selected categories), `thinking`.
- Timeline: `cat`, `st` (filters), `q` (search), `activeHour` (scroll‑spy), `hoverHour`; refs for the scroll container + per‑hour group elements.
- Insights: `range` (day/week/month). Calendar: `sel`. Debug: `tab`. Settings: per‑control local state.

---

## 9. Tweaks (prototype‑only knobs — `prototype/brn-app.js`)

The prototype exposes a "Tweaks" panel (`tweaks-panel.js`) so reviewers can explore
variants. **These are not app features** — they document the intended design options:
- **Ramp contrast**: soft / normal / strong → sets `--ramp-strength` (0.78 / 1 / 1.3).
- **Hour‑of‑day**: bars / blocks / dots → the insights micro‑chart mode.
- **Accent**: muted red / off → "off" maps `--accent` to `--muted` (proves the design still reads with zero hue).
- **Numbers**: light / regular weight.
- **Splash on load** + **Replay splash**.

You can ignore `tweaks-panel.js` entirely when building production — it's scaffolding.

---

## 10. Sample data & content (`prototype/data.js`, `window.BRN`)

All copy/data is a single sample day — **tuesday, 9 june 2026**. Replace with real data.

- `status` `{ now:"deep_work", top:"coding", focused:33, capturing:42 }`.
- `CATEGORIES` `[coding, research, communication, creative, learning, admin, play, other]`; `STATES` `[productive, focused, chilling, procrastinating, distracted, meeting, idle]`.
- `activities` — 13 entries 07:12→17:10, each `{ h(24h hour), time, ampm, title, category, state }` (drives the timeline + its hour rail).
- `insights` — `byCategory`, `split` (donut), `topApps`, `hours[24]` (0–4), `vsAverage`, `recurring`.
- `journal` / `blog` — generated‑doc content + schedules. `suggestedPrompts`, `cannedReplies` (regex→text), `fallbackReply` — chat stubs. `calendar` — june 2026 grid, selected/today=9, data days 7/8/9.

All copy is **lowercase, first‑person, direct** — keep that voice. No emoji anywhere.

---

## 11. Source app / framework

The real 2brn is open‑source: **https://github.com/SasidharanGS/2brn** — `ui/` is
**Electron + React + TypeScript + Tailwind**; the daemon is FastAPI on a loopback port
(`:7842`) doing capture + OCR + inference + a Chroma vector store. If you're building
into that stack: map these tokens to Tailwind theme variables (the color/spacing/type
scales above), build the components as React+TS, and keep the two‑color + intensity‑ramp
discipline. The chat/journal/blog "generation" should call the configured LLM provider
(settings screen); capture/OCR/embedding is the daemon's job.

If there is **no** codebase yet, pick the project's natural stack and reproduce the
tokens (§7) as its theming primitives before building screens.

---

## 12. Files in this package

```
design_handoff_2brn/
├── README.md                      ← you are here
├── 2brn-standalone-RUNME.html     ← the whole prototype as ONE offline file (open this to see it run)
├── design-system/                 ← the design tokens — PORT THESE FIRST
│   ├── styles.css                 ← entry (@imports the four token files + base)
│   ├── tokens/
│   │   ├── colors.css             ← §7.1  two colors + accent, light/dark
│   │   ├── typography.css         ← §7.3  Inter 300/400, type scale
│   │   ├── intensity.css          ← §7.2  the monochrome state ramp
│   │   ├── spacing.css            ← §7.4  spacing scale, 3px pill radius
│   │   └── base.css               ← §7.5  element resets
│   └── assets/fonts/Inter-Variable.ttf
└── prototype/                     ← the design reference (React via in-browser Babel; do NOT ship as-is)
    │   (lowercase .js files that contain JSX — Babel transpiles via type="text/babel"; names are
    │    lowercase only to avoid colliding with the live design-system component scanner)
    ├── index.html                 ← app shell + app-scoped layout vars + responsive CSS + script load order
    ├── brn-app.js                 ← routing, panels, splash, tweak wiring
    ├── brn-sidebar.js  top-bar.js  panels.js  splash.js  screen.js
    ├── home.js  chat.js  journal.js  timeline.js  insights.js
    ├── instructions.js  plugins.js  settings.js
    ├── primitives.js             ← shared UI atoms (§6)
    ├── icon.js                   ← thin-line SVG icon set
    ├── data.js                   ← sample data on window.BRN (§10)
    ├── morph.js                   ← splash canvas animation (vanilla)
    ├── tweaks-panel.js           ← prototype-only review scaffold (ignore for prod)
    └── README.md                  ← the prototype's own notes
```

**To view it running:** open `2brn-standalone-RUNME.html` (no server needed), or
`prototype/index.html` (loads `../design-system/styles.css`).

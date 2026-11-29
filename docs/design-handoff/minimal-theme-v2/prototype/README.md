# 2brn — second brain (full UI, re-skinned)

A faithful re-skin of the entire [2brn](https://github.com/SasidharanGS/2brn) desktop
app — every screen from `docs/screenshots` — swapped into the sasidharan gs minimal
design language. Same information architecture, same controls, same data; new skin.

> Typography is the interface. Two colors, one typeface, generous whitespace.
> Productivity **state** is encoded by intensity (a monochrome ramp, `--ink-0…4`);
> **category** stays neutral (label only). The one accent — a muted red — is reserved
> for live / important cues (the capturing dot, the "now" status, calendar data days,
> below-average deltas in insights).

This replaces the earlier reimagining: it now mirrors the real app rather than
inventing a subset.

## Run it
Open `index.html`. The canvas splash flickers the statement *"everything you SAW…"* —
click (or wait) to enter.

## The full screen set (9)
All reachable from the fixed left sidebar; a persistent top bar shows `now · top ·
focused%` + the theme control (sun / monitor / moon).
- **home** — "your second brain", the ask box, and four navigate cards.
- **chat** — category filter, empty state, composer. Interactive: ask and get a
  grounded reply (canned, keyword-matched; a real build streams from your LLM).
- **journal** — the nightly generated entry in a reading card; daily-at-22:00,
  edit / regenerate.
- **blog** — the daily generated blog post; daily-at-23:00.
- **timeline** — search + category/state filter pills + the activity feed (state
  shown by the intensity dot + label).
- **insights** — day/week/month, time-by-category bars, a **monochrome donut**
  productivity split, top apps, hour-of-day heatmap, vs-7-day-average, recurring.
- **instructions** — natural-language rules; empty state.
- **plugins** — two-pane MCP-server view; empty state.
- **settings** — chat provider, embed provider, capture cadence, encryption, joplin.

Right-side panels (toggled from the rail): **calendar** (date scope, on date views)
and **debug** (logs / status). Bottom of the rail: the live **capturing · 42** footer.

## Encoding state without color (the design problem)
The real app color-codes 8 categories × 7 states. This system is two-color, so:
- **state** → magnitude on the intensity ramp (`tokens/intensity.css`, `--ink-0…4`),
  a `color-mix` tint of `--fg` over `--bg` that flips automatically in dark mode.
- **category** → neutral pill + label (no hue).
- **accent (muted red)** → live capturing, the "now" status dot, days-with-data in
  the calendar, and below-average deltas in insights. Nothing decorative.

**Tweaks** expose: ramp contrast (soft/normal/strong), hour-of-day style
(bars/blocks/dots), accent on/off, number weight, splash-on-load + replay.

## Files
- `index.html` — shell: links `../../styles.css`, app-scoped layout vars, loads
  React + Babel, then the kit scripts in order.
- `data.jsx` — the day's data mirrored from the screens (status, activities,
  insights, journal, blog, calendar). Plain JS on `window.BRN`.
- `morph.js` — the splash canvas animation (vanilla; lines configurable).
- `Icon.jsx` — thin-line icon set (no emoji, no fills) matching the brand's SVG style.
- `primitives.jsx` — atoms: `Label`, `StateLabel`, `Pill`, `Card`, `Donut`,
  `Segmented`, `EmptyState`, `GhostButton`, form fields, `Switch`, the `BrnCtx`.
- `Screen.jsx` — `PageHeader`, `Block`.
- `TopBar.jsx`, `BrnSidebar.jsx`, `Panels.jsx` (calendar + debug), `Splash.jsx`.
- `Home.jsx`, `Chat.jsx`, `Journal.jsx` (Journal + Blog), `Timeline.jsx`,
  `Insights.jsx`, `Instructions.jsx`, `Plugins.jsx`, `Settings.jsx`.
- `BrnApp.jsx` — routing, panels, splash, Tweaks, `--ramp-strength` / `--accent` wiring.

## Notes
- All copy is lowercase, first person, direct — per the design voice.
- A monospace stack (`--font-mono`, scoped to this kit) is used only for the
  technical readouts (capturing footer, debug logs) — the "terminal" texture the
  original leans on. Everything else is Inter 300/400.
- No hue beyond the single accent; no shadows, no gradients. The only radius is the
  3px pill. Motion: the splash + `color 0.2s ease` hovers.
- Source of truth: <https://github.com/SasidharanGS/2brn> (`ui/` — Electron + React +
  TS + Tailwind). Screens cross-referenced against `docs/screenshots`.

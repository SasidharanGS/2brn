# Theming

A theme changes only how 2brn looks, never what it can do. You pick one in
**Settings → Appearance**. Light, dark and system mode is a separate choice, in the
status strip, and works in every theme.

## A theme is one file

To add a theme called `paper`:

1. Copy `ui/src/themes/modern.css` to `ui/src/themes/paper.css`. Change the selector to
   `:root[data-theme='paper']`, set the 15 colours, and delete the rest.
2. In `ui/src/themes/index.ts`, add `import './paper.css'` and a line in `THEMES`:
   `{ id: 'paper', label: 'Paper: a short description' }`.

That is all. It shows up in Settings and in the screenshots, and the tests check it.

Write each colour once for both modes: `light-dark(#fffaf0, #1f1a14)` is the first in light
mode and the second in dark mode. The 15 colours and what they are for are listed at the top
of `ui/src/theme/tokens.css`.

### Going further

- **Other tokens.** Everything else in `tokens.css` has a value that follows from the 15
  colours (tints, badges, glows) or a style (corners, casing, weight, fonts). Set one in your
  theme only where you want it to differ.
- **Rules.** When tokens aren't enough, restyle the `.k-*` classes inside your theme's block.
  `minimal.css` does this to fill buttons with ink instead of the accent.
- **Not the layout.** Text sizes, spacing, widths and alignment are the same in every theme,
  so nothing moves when you switch.
- **Icons.** Navigation and empty screens carry a line icon and an emoji. You get the line
  icon; `modern.css` shows how to get the emoji.

## How it works

`theme/ThemeContext.tsx` puts `data-theme` and `data-mode` on `<html>` before the first
render. CSS does the rest: `system` follows the OS through `color-scheme`, without
JavaScript. The window opens in the page colour of the last run (`electron/main.ts`).

| File in `ui/src/` | What it holds |
|---|---|
| `themes/` | one CSS file per theme, and the list |
| `theme/tokens.css` | every token, with the defaults |
| `ui-kit/kit.css`, `ui-kit/shell.css` | the classes: controls and screens, the window around them |
| `ui-kit/primitives.tsx` | the shared components |
| `index.css` | the page reset |

## Rules for components

- Use `--k-*` tokens for colour, corners, spacing and casing. Never write a colour in a
  component.
- Never check the theme in TypeScript, and never name one outside `themes/`. If themes need
  to differ in a new way, add a token, or a class that a theme can restyle.
- Write text in normal case. A theme that wants lowercase sets `--k-text-transform`.
- Text needs a contrast of at least 4.5:1. Use `--k-dim` for the faintest text, and opacity
  only for things that are disabled or decorative.

`themes/__tests__/themes.test.ts` fails when a theme misses a colour, sets a token that
doesn't exist, changes the layout, or has text below 4.5:1, and when anything outside
`themes/` names a theme.

## Checking a change by eye

With `pnpm dev` running, `pnpm screenshots` captures every screen in every theme and mode
with a stand-in for the daemon, and fails if a page throws an error. Set `OUT_DIR` to keep a
set from before your change, then compare the two. When you add a screen, add it to `SECTIONS`
in `ui/scripts/capture-screenshots.mjs`, and its API calls to `stubResponse`.

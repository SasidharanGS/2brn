# 2brn — Second Brain

2brn quietly keeps track of what you work on, so you don't have to. It takes
screenshots as you work, reads the text on them, and uses an AI of your choice to
write you a **daily journal**, show **where your time went**, and answer questions
like *"what was that article I read on Tuesday?"* Everything stays on your Mac.
[What it stores, and what it sends](PRIVACY.md).

![2brn home](docs/screenshots/home--default--modern-dark.png)

**[⬇ Download 2brn for Mac](https://github.com/SasidharanGS/2brn/releases/latest)**:
Apple Silicon (M1 or newer). Windows and Linux are next (#186).

## Download & install

1. Download `2brn-<version>-arm64.dmg` from the
   [latest release](https://github.com/SasidharanGS/2brn/releases/latest).
2. Open it and drag **2brn** into **Applications**.
3. Open 2brn. The first time, macOS says it can't verify the developer, because 2brn
   isn't notarized by Apple yet. Go to **System Settings → Privacy & Security**,
   scroll down, click **Open Anyway** next to the 2brn message, and confirm.
4. A short setup guides you through the rest: allowing **Screen Recording**, and
   picking an AI. Either a free one that runs on your Mac
   ([Ollama](https://ollama.com/download)) or an API key (OpenAI and others).

That's it. Nothing else to install, and no terminal. 2brn lives in your menu bar,
where you can see that it's recording and pause it at any time.

- **Updating:** Settings → About & support → **Check for updates** (2brn never checks
  on its own unless you turn that on). Download the new DMG and replace the app in
  Applications; your data is kept.
- **Something wrong?** Help → **Copy diagnostics**, then **Report a bug**. Nothing is
  sent automatically.
- **Leaving?** Settings → Data → **Delete all my data**, then see [Uninstall](#uninstall).
- **Using 2brn at work?** Check your employer's policy first. Your screen can include
  other people's information.

> **New here?** Open [`docs/guide/index.html`](docs/guide/index.html) in a browser for a
> visual, layered tour of how 2brn works: capture pipeline, screens, AI features,
> architecture, data, security and the developer guide.

## Features

- ⏺️ **Always visible**: a menu-bar icon shows whether 2brn is recording and pauses it
  (or for an hour) in one click; closing the window keeps 2brn running there.
  On a Linux desktop with no tray area, closing the window quits 2brn instead
- 📸 **Screen capture** — multi-monitor screenshots, on a heartbeat *and* on
  visual change (perceptual-hash dedup, change captures rate-limited per
  monitor so videos don't capture at tick rate), with active-app detection
  and per-app exclusions; sampling backs off automatically (1s → 16s) while
  the screen is still, without delaying heartbeats
- 🔍 **OCR + AI inference** — RapidOCR (a local OCR model, nothing to install) extracts text; your AI provider infers an
  activity summary, a task category (`work` / `research` / `play` / `learning` /
  `communication` / `creative` / `admin` / `other`) and a productivity state;
  heartbeat captures of an unchanged screen reuse the previous screenshot, OCR
  text and classification instead of paying for disk, OCR and LLM again; screens with no
  readable text (videos, images, games) are classified from the app name and
  window title instead of being left unclassified
  (`productive` / `focused` / `chilling` / `procrastinating` / `distracted` /
  `in-meeting` / `idle`)
- 💬 **Chat (RAG)** — ask questions about your day; answers are grounded in your
  activities (and embedded notes) via semantic search, streamed token-by-token.
  Chat remembers the conversation, so follow-up questions work, and it follows
  your Instructions
- 🧠 **Semantic search** — embeddings of every activity and note
- 📔 **Auto journal** — a daily journal written for you each evening
- ✍️ **Auto blog** — a longer-form post on a schedule you choose (daily / weekly /
  monthly)
- 📊 **Insights** — day, week and month productivity breakdowns and a
  category/state heatmap; with several monitors, time on screen at the same moment
  is shared between them, so percentages never exceed 100%
- 📋 **Instructions** — free-text guidance that steers how the AI writes your
  journal, blog, and chat replies
- 🔌 **Plugins (MCP)** — wire up outbound integrations (Joplin, Slack, Notion, …)
  as local MCP servers driven by plain-English rules — no code, no hardcoding
- 📱 **Mobile companion** *(coming soon: no public download yet)* — opt-in LAN bridge: what you capture on a paired phone
  flows into your second brain (retried if the desktop was asleep, never
  duplicated), and the phone can read your journal & insights on the go
- 📓 **Joplin note embedding** *(optional)* — embeds your Joplin notes into the
  same semantic index as your screen activity, so chat can draw on both
- 🔐 **Screenshot encryption** — optional AES-256-GCM at-rest encryption for
  screenshots, keyed by a password held in the OS keychain
- 🎨 **Themes** — two switchable skins (Settings → Appearance): **modern**
  (the original indigo look) and **minimal** (a monochrome, text-first design
  where state is encoded by intensity instead of color), each in light, dark,
  and system mode — see [`docs/theming.md`](docs/theming.md); the minimal skin's
  design handoff (tokens + prototype) is in
  [`docs/design-handoff/minimal-theme-v2/`](docs/design-handoff/minimal-theme-v2/)
- 🖥️ **macOS (Apple Silicon)** today; the app is Electron + Python, and Windows and
  Linux builds are the next focus (#186)

## Screenshots

| | |
|---|---|
| **Chat** ![chat](docs/screenshots/chat--default--modern-dark.png) | **Timeline** ![timeline](docs/screenshots/timeline--default--modern-dark.png) |
| **Insights (minimal)** ![insights](docs/screenshots/insights--default--minimal-light.png) | **Journal (minimal)** ![journal](docs/screenshots/journal--default--minimal-dark.png) |

> The full set (every page, both skins, light & dark) lives in
> [`docs/screenshots/`](docs/screenshots/) — open `index.html` for the gallery.
> Regenerate it with `pnpm screenshots` from `ui/`.

## Building from source

Only needed to develop 2brn. To just use it, [download the app](#download--install).

### Prerequisites

- **Python 3.12+** with [uv](https://docs.astral.sh/uv/) installed
- **Node.js 22+** with [pnpm](https://pnpm.io/) installed
- **An AI model**, local or cloud. One is enough: search has its own, built in. For example:
  - [OpenAI](https://platform.openai.com/) — `base_url: https://api.openai.com/v1`
  - [Ollama](https://ollama.com/) (local, no API key needed) — provider **Ollama**, `base_url: http://localhost:11434`
  - [LM Studio](https://lmstudio.ai/) (local) — `base_url: http://localhost:1234/v1`
  - [Groq](https://groq.com/), [Together AI](https://www.together.ai/), [Anthropic](https://anthropic.com/), [Cohere](https://cohere.com/) — `base_url` can stay empty
  - Azure OpenAI — `base_url: https://YOUR-RESOURCE.openai.azure.com/openai/v1`, and the deployment name as the model
  - Any OpenAI-compatible proxy or corporate gateway

### 1. Start the daemon

```bash
cd daemon
uv sync
uv run python -m brn_daemon.main
```

The API comes up on `http://127.0.0.1:7842`. On first run it generates a
per-machine bearer token at `~/.2brn/api_token`; every endpoint except the
`/status` liveness probe requires it.

### 2. Start the UI

```bash
cd ui
pnpm install
pnpm electron:dev
```

### 3. Configure your AI provider

Open the app → **Settings** → fill in **AI model**. Your API key is stored in the OS keychain (never written to
disk). Until a provider is configured, capture and OCR still run — inference,
chat, journal and blog wait for a reachable provider and heal once one is set.

### 4. Build the app (macOS)

To run 2brn as a normal app instead of `pnpm electron:dev`:

```bash
cd ui
pnpm electron:build                         # → ui/release/2brn-<version>-arm64.dmg
```

Open the DMG and drag **2brn** to **Applications**. Or skip the DMG with
`pnpm build && pnpm bundle:daemon && pnpm exec electron-builder --mac dir` and copy
`ui/release/mac-arm64/2brn.app` to `/Applications`.

- **Signing:** there's no Apple Developer ID, so the build gives the app an
  **ad-hoc** signature (`ui/scripts/adhoc-sign.cjs`). A locally built app opens
  normally. A copy downloaded from elsewhere is unnotarized, so macOS asks you to
  allow it once (System Settings → Privacy & Security). Without that signature,
  macOS reported the stock Electron binary as malware (#152).
- **The daemon:** the app first looks for a daemon already running (for example
  the launchd agent below). If there isn't one, it starts its own. The packaged app
  ships a self-contained Python 3.12 with the daemon and its locked dependencies
  installed (`ui/scripts/bundle-daemon.mjs`, which needs `uv` on the build machine),
  so it needs nothing installed and no internet on first launch.
- **Apple Silicon only:** onnxruntime and cryptography publish no Intel macOS builds,
  so there's no Intel version (#212).

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│  Electron UI  (React 19 · React Router · TanStack Query · Recharts)    │
│  Home · Chat · Journal · Blog · Timeline · Insights · Instructions ·   │
│  Plugins · Devices · Settings                                          │
│  one ui-kit + token contract → two skins (modern · minimal)           │
└───────────────────────────────┬────────────────────────────────────────┘
                                │  HTTP :7842  (token gated)
┌───────────────────────────────▼────────────────────────────────────────┐
│  Python Daemon  (FastAPI + APScheduler)                                │
│                                                                        │
│  capture loop ─► OCR ─► InferenceQueue ─► embed ─► SQLite              │
│  APScheduler  ─► journal / blog / purge jobs ─► EventBus               │
│  EventBus     ─► PluginOrchestrator ─► MCP servers over stdio          │
│  ChatService  ─► RAG over activities + notes ─► LLM (SSE stream)       │
│                                                                        │
│  LOCAL STORAGE              AI Provider (your choice)                  │
│  ~/.2brn/  (SQLite,    ←──► /v1/chat/completions                       │
│  screenshots)                                                          │
└──────────────────────┬─────────────────────────────────────────────────┘
                       │  opt-in LAN bridge (bind 0.0.0.0; per-device tokens)
┌──────────────────────▼─────────────────────────────────────────────────┐
│  Mobile companion (Android) — save-to-2brn share target + read journal │
└──────────────────────────────────────────────────────────────────────┘
```

The Electron UI ships **two skins** (modern and minimal): every screen is a
single component rendered through a shared **ui-kit** whose look is driven by a
`--k-*` CSS token contract, so the skins stay in lockstep — see
[`docs/theming.md`](docs/theming.md). See
[`docs/integrations.md`](docs/integrations.md) for the plugin/event design and
[`docs/mobile-bridge.md`](docs/mobile-bridge.md) for the phone-pairing contract.

## Configuration

All config lives in `~/.2brn/config.json`; the easiest way to edit it is through
the **Settings** UI. API keys and the screenshot password never go in this file —
they live in the OS keychain.

| Setting | Key | Description |
|---|---|---|
| Chat provider | `chat_provider` | LLM for inference, journal, blog, and chat (`type`, `base_url`, `model`, optional `extra_headers`) |
| Capture interval | `capture_interval_seconds` | Heartbeat seconds between forced captures (default: `60`) |
| Change cooldown | `change_cooldown_seconds` | Min seconds between change-triggered captures per monitor (default: `5`) |
| Max idle tick | `max_idle_tick_seconds` | Ceiling for the idle sampling backoff (default: `16`; must stay below the capture interval) |
| Similarity threshold | `similarity_threshold` | Perceptual-hash similarity above which a frame counts as unchanged (default: `0.95`) |
| Purge after | `purge_months` | Auto-delete screenshots older than N months (default: `12`) |
| Paused | `paused` | Pause/resume capture |
| Journal schedule | `journal_schedule` | `{hour, minute}` the daily journal is written (default: `21:00`). One missed in the last 30 days is written later |
| Blog schedule | `blog_schedule` | `{frequency, hour, minute, day, days_of_week}` — `daily` / `weekly` / `monthly` |
| LAN access | `lan_access` | Bind `0.0.0.0` for the mobile companion — the **Settings → Network** toggle (default: `false`; takes effect when the daemon restarts) |
| Joplin embedding | `joplin_enabled`, `joplin_db_path` | Optional note embedding (default: off) |

**Excluded apps** aren't a `config.json` setting: manage them in **Settings →
Excluded Apps**, which stores them in the database. (An `excluded_apps` key in
`config.json` is ignored.)

## Plugins (outbound integrations)

Outbound integrations are not hardcoded — they're **plugins**: local MCP servers
2brn launches over stdio, driven by **natural-language rules** that fire on
internal events (`journal_generated`, `blog_generated`, `capture_inferred`, or a
schedule). A rule like *"When my journal is generated, save it as a Joplin note
titled with today's date"* is classified once by the LLM at save time, then
dispatched directly at runtime. Plugin secrets live in the OS keychain, never in
SQLite. See [`docs/integrations.md`](docs/integrations.md) for the full reference.

## Mobile companion

> **Coming soon.** The Android companion app isn't published yet; this section
> describes how pairing works once it is.

The daemon binds loopback by default. Turning on **Settings → Network** (it saves
`lan_access: true`) makes it listen on `0.0.0.0:7842` once the daemon restarts, so a
phone on the same Wi-Fi can reach it. Until that restart happens, the Network section
says the change is still waiting for it. The master token (`~/.2brn/api_token`) stays
**loopback-only** — phones authenticate with their **own per-device token**,
which you mint and can revoke independently.

Pair from the **Devices** screen ("Connect a device") in the app: it mints a
fresh device token and shows a scannable QR (plus a copyable URL + token for
manual entry), and lists paired devices so you can revoke any of them. The same
flow is available from the terminal:

```bash
cd daemon
uv run python -m brn_daemon.pair   # optional: uv pip install qrcode for the QR
```

A paired phone then sends each capture into your second brain (`POST
/ingest/note`, embedded alongside notes for chat RAG) and can read your journal &
insights. If the desktop was asleep or off the network, the phone retries later;
each capture carries a `client_id`, so a retry never creates a duplicate note. Revoking a device makes its token stop authenticating immediately, and
the phone self-heals back to its pairing screen. Full contract:
[`docs/mobile-bridge.md`](docs/mobile-bridge.md).

## Joplin integration *(optional)*

If you use [Joplin](https://joplinapp.org/), 2brn can embed your notes into the
same semantic index as your screen activity (read-only; it never writes to
Joplin). Enable it in **Settings → Integrations**, then restart the daemon. Mirroring journals
*back* to Joplin is now done as a plugin rule rather than core code — see
[`docs/integrations.md`](docs/integrations.md).

## Data & privacy

Read **[PRIVACY.md](PRIVACY.md)** for a plain-language account of what 2brn stores, where,
and exactly what it sends to your AI provider. The short version:

- All user data lives under `~/.2brn/` — a SQLite database and
  screenshots. Nothing leaves your machine except calls to the AI provider you
  configure (which can be fully local, e.g. Ollama / LM Studio).
- API keys, the screenshot password, and plugin secrets live in the **OS
  keychain** — only key *names* are stored in the database.
- The daemon is loopback-only unless you opt into `lan_access`, and every
  endpoint but `/status` requires a token: the per-machine master token on
  loopback (used by the desktop UI), or an individually revocable per-device
  token for paired phones on the LAN. Device management (`/devices`) and
  export / delete-all (`/data`) are loopback + master only, so a phone can't
  enumerate or revoke devices, export your data, or wipe it.
- Screenshot images can be encrypted at rest with **AES-256-GCM**, under a key
  protected by a keychain-held password (the OCR text and summaries are not
  encrypted). Without the password, capture stops rather than writing plaintext.
- Private browser windows are never captured: Safari and Firefox private
  windows, Edge InPrivate windows, and the new-tab pages of Chrome Incognito
  and Brave Private windows (macOS gives Chrome and Brave windows only the page
  title, so pages you open there can't be told apart; exclude those apps if you
  need full coverage).
- On a fresh install, common password managers (1Password, Bitwarden,
  KeePassXC, Keeper, Proton Pass, plus Passwords and Keychain Access on macOS,
  and GNOME Passwords and Keys and KDE Wallet Manager on Linux) start out in
  **Settings → Excluded Apps**, under the names each OS reports for them.
  Remove any you want captured; existing installs keep their current list.
- A frame is dropped if any window of an excluded app is on that monitor, not
  only the window in front. Where 2brn can't read the list of open windows, it
  doesn't capture, and the tray says why. On GNOME with Wayland the list comes
  from 2brn's own GNOME extension (`ui/gnome-extension`), which the setup wizard
  installs; capture runs only while it answers. On KDE Plasma it comes from a
  short KWin script 2brn loads over D-Bus, and on Sway and Hyprland from their IPC
  sockets. Other Wayland desktops aren't supported.
- On Wayland the screen is read through the desktop's screen-sharing prompt
  (the [ScreenCast portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html)),
  since `mss` gets black frames there. 2brn asks for every monitor once and keeps
  the restore token in `~/.2brn/screencast_restore_token` (mode 0600), so later
  starts don't ask again as long as "Remember" / "Allow restore" stays ticked.
  Frames come from PipeWire through a small helper process. While 2brn records,
  the desktop shows that the screen is shared (on GNOME, an icon in the top bar).
  If you decline the prompt or stop sharing, capture stops, the tray says why,
  and **Resume** asks again; nothing is saved meanwhile. On Sway, the portal
  (xdg-desktop-portal-wlr) remembers the choice only when it runs with
  `XDPW_PERSIST_MODE=permanent`, and it shares one monitor per session. On
  Hyprland, tick the share picker's restore-token option.
- **Settings → Data → Export my data** saves a zip you can read without 2brn:
  journals and blog posts as Markdown, activities as JSON, and (optionally)
  screenshots as plain JPEGs.
- **Settings → Data → Delete all my data** (type `DELETE` to confirm) stops
  capture, deletes everything under `~/.2brn/` and removes 2brn's keychain
  entries. 2brn then restarts as a fresh install.
- **Upgrades** copy the database to `~/.2brn/2brn.db.bak` before changing it, and
  delete the copy after a week. To go back to it, quit 2brn, delete `2brn.db`,
  `2brn.db-wal` and `2brn.db-shm`, rename `2brn.db.bak` to `2brn.db`, and install the
  2brn version you had before: an older 2brn can't use a database that a newer one
  has upgraded.

## Auto-start

In the app, turn on **Settings → Capture → Launch 2brn at login**, so capture starts
when you log in. It's a normal login item on macOS (also listed in System Settings →
General → Login Items) and on Windows (Task Manager → Startup apps). On Linux it's an
autostart entry, `~/.config/autostart/2brn.desktop`.

### Developers: run the daemon from a clone with launchd (macOS)

For running the daemon from a source checkout without the app:

```bash
cp daemon/com.2brn.daemon.plist ~/Library/LaunchAgents/
# edit the copied plist: replace every /path/to/2brn with your clone, or launchd can't start the job
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.2brn.daemon.plist
```

Create the daemon's venv with uv's own Python (`cd daemon && uv sync --python 3.12
--managed-python`). A venv built on Homebrew's Python breaks, and the daemon silently
stops, when `brew upgrade` replaces that Python. After changing the plist or the venv,
restart the agent with `launchctl kickstart -k gui/$(id -u)/com.2brn.daemon`.

Windows and Linux auto-start are not yet wired up — start the daemon manually for
now. See [`docs/platform-daemon-autostart.md`](docs/platform-daemon-autostart.md)
for the options under consideration.

### Logs

The daemon writes its log to `~/.2brn/daemon.log`, however it was started. The file and
its three older copies (`daemon.log.1` to `.3`) take 20 MB at most. An error before that
file is open goes to stderr: the terminal, the dialog the app shows when it gives up
restarting the daemon, or, with launchd, `~/Library/Logs/2brn-daemon-start.log`, which
holds only the last start.

If you copied the plist before this was so, copy and edit it again: the old one also
sent the output to `daemon.log`. Delete the old, large `~/.2brn/daemon.log` while the
agent is stopped (`launchctl bootout gui/$(id -u)/com.2brn.daemon`).

## Uninstall

The easiest way to remove your data is **Settings → Data → Delete all my data**
before step 1 (export first if you want a copy). It covers steps 3 and 4. To
remove 2brn completely (macOS):

1. **Quit 2brn** (2brn → Quit, or ⌘Q).
2. **Delete the app**: drag `2brn` from Applications to the Bin.
3. **Delete your data**: `rm -rf ~/.2brn` (or your `BRN_HOME` folder if you set one).
   Also remove the app's window settings: `rm -rf ~/Library/Application\ Support/2brn`.
4. **Remove the keychain entries**: open Keychain Access, search for `2brn`, and
   delete every item for the `2brn` and `2brn-plugins` services (API keys,
   screenshot password, plugin secrets).
5. **Remove auto-start** if you set it up:
   `launchctl bootout gui/$(id -u)/com.2brn.daemon && rm -f ~/Library/LaunchAgents/com.2brn.daemon.plist ~/Library/Logs/2brn-daemon-start.log`.
   If you added 2brn to System Settings → General → Login Items, remove it there.

## Tech Stack

| Component | Technology |
|---|---|
| UI | Electron 45, React 19, TypeScript, Tailwind CSS, React Router, TanStack Query, Recharts |
| Daemon | Python 3.12, FastAPI, APScheduler, uvicorn |
| Capture | mss (multi-monitor), imagehash (perceptual-hash dedup) |
| OCR | RapidOCR (PP-OCR models on ONNX Runtime) |
| LLM chat | openai SDK (any OpenAI-compatible API), Ollama's own API via httpx |
| Search model | [snowflake-arctic-embed-xs](daemon/src/brn_daemon/models/search/README.md), built in, on ONNX Runtime |
| Vector search | Exact, with NumPy, over vectors in SQLite |
| Database | SQLite via aiosqlite |
| Plugins | Local MCP servers over stdio (stdlib JSON-RPC), APScheduler triggers |
| Encryption | AES-256-GCM via cryptography |
| Secrets | OS keychain via keyring |

## Development

```bash
# Daemon (from daemon/)
uv sync --extra dev
uv run ruff check src/                 # lint
uv run ruff format src/                # format
uv run pyright src/brn_daemon          # type-check
uv run --extra dev pytest tests/ -v    # tests (CI enforces 60% coverage)

# UI (from ui/)
pnpm exec tsc --noEmit                 # type-check
pnpm lint                              # eslint src
pnpm test                              # vitest run (unit tests for hooks/helpers)
pnpm build                             # tsc + vite build
pnpm screenshots                       # regenerate docs/screenshots/
```

CI (`.github/workflows/ci.yml`) runs the daemon lint/type-check/tests (coverage
floor 60%) and the UI lint/type-check/test/build. Optionally install the
pre-commit hooks: `cd daemon && uv run pre-commit install`. Pull requests that change
the packaging or the dependencies also build the packaged app and smoke-test it on
macOS, Windows and Linux (`.github/workflows/package.yml`).

Releases are built by `.github/workflows/release.yml` when a `v*` tag is pushed. See
[`docs/releasing.md`](docs/releasing.md) for how to cut one.

## Contributing

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, the
development workflow, and the project's design principles, and please review our
[Code of Conduct](CODE_OF_CONDUCT.md). To report a security issue, follow
[SECURITY.md](SECURITY.md) — don't open a public issue.

## License

[MIT](LICENSE) © 2026 SasidharanGS

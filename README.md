# 2brn

2brn looks at your screen and understands what you're doing. In turn, you get a timeline of
your day, a journal you didn't have to write, and a second brain system that can answer
questions like *"What was that article I read on Tuesday?"* All of this and more, entirely
locally.

[![2brn demo: from screenshots to a timeline, a journal and an answer in chat](docs/demo/2brn-demo.gif)](docs/demo/2brn-demo.mp4)

[Watch the full one-minute demo](docs/demo/2brn-demo.mp4)

## Download

Grab it from the [latest release](https://github.com/SasidharanGS/2brn/releases/latest):

| | File | First launch |
|---|---|---|
| **Mac** (M1 or newer) | `.dmg` | System Settings → Privacy & Security → **Open Anyway** |
| **Windows** (preview) | `.exe` | **More info → Run anyway** |
| **Linux** (preview) | `.AppImage` | Make it executable and run it |

On a Mac you can also use Homebrew: `brew install --cask sasidharangs/tap/2brn`

The extra click is there because the builds aren't signed yet. After that, pick an AI:
[Ollama](https://ollama.com/download) is free and runs on your machine, or bring an API key
for OpenAI, Anthropic and others.

Stuck? See the [install guide](docs/install.md).

## What you get

- **Timeline:** your day, hour by hour
- **Insights:** where the time went, and how much of it was focused
- **Journal and blog:** drafted for you every day, in the style you ask for
- **Chat:** ask about anything you've seen, and get the screenshots to back it up
- **Plugins:** rules like *"when my journal is ready, save it to Joplin"*, over
  [MCP](https://modelcontextprotocol.io/)
- **Themes:** Modern, Minimal and Sepia, in light and dark

2brn lives in your menu bar or tray, where you can see if it's recording and pause it. An
Android app is in the works.

## Screenshots

| Home | Timeline |
|---|---|
| ![Home](docs/screenshots/home--default--modern-dark.png) | ![Timeline](docs/screenshots/timeline--default--modern-dark.png) |
| **Insights** | **Journal (Minimal theme)** |
| ![Insights](docs/screenshots/insights--default--modern-dark.png) | ![Journal](docs/screenshots/journal--default--minimal-dark.png) |

## Privacy

- Your data stays local. No account, no telemetry.
- The AI you pick sees the text from your screen, never the screenshots. Use a local model
  and nothing leaves your machine.
- Pause it whenever you like, and exclude any app. Common password managers are excluded
  by default.
- You can encrypt the screenshots. The text read from them isn't encrypted.
- Export everything, or wipe it, from Settings.

More detail in [PRIVACY.md](PRIVACY.md). If you use it at work, check that your employer is OK
with it first.

## Build from source

You'll need Python 3.12+ with [uv](https://docs.astral.sh/uv/), and Node.js 22+ with
[pnpm](https://pnpm.io/).

```bash
# The daemon
cd daemon
uv sync
uv run python -m brn_daemon.main

# The app, in another terminal
cd ui
pnpm install
pnpm electron:dev
```

Running the tests or packaging the app? See [CONTRIBUTING.md](CONTRIBUTING.md). Every setting
is in [Configuration](docs/configuration.md).

## How it works

```
┌─────────────────────────────────────────────────────────────┐
│  Electron app (React)                                       │
│  Home · Chat · Journal · Blog · Timeline · Insights · …     │
└──────────────────────────────┬──────────────────────────────┘
                               │  HTTP on 127.0.0.1:7842, token required
┌──────────────────────────────▼──────────────────────────────┐
│  Python daemon (FastAPI)                                    │
│                                                             │
│  screenshot ─► read the text ─► AI summary ─► search index  │
│  on a schedule ─► journal, blog, clean-up                   │
│  events ─► plugin rules ─► local MCP servers                │
│  question ─► search ─► AI answer with sources               │
└───────────────┬──────────────────────────────┬──────────────┘
                │                              │
            ~/.2brn                    the AI you picked
     (SQLite + screenshots)          (local or cloud)
```

| Part | Built with |
|---|---|
| App | Electron, React 19, TypeScript, TanStack Query |
| Daemon | Python 3.12, FastAPI, APScheduler, SQLite |
| Screen capture | mss (PipeWire on Wayland), with imagehash to skip near-duplicates |
| OCR | RapidOCR on ONNX Runtime |
| Search | snowflake-arctic-embed-xs embeddings in SQLite, searched with NumPy |
| AI | Ollama or any OpenAI-compatible API |
| Encryption | AES-256-GCM for screenshots, keys in the system keychain |

There's also an illustrated guide: clone the repo and open `docs/guide/index.html`.

## More

- [Install, update, uninstall](docs/install.md) · [Configuration](docs/configuration.md) ·
  [Plugins](docs/integrations.md) · [Themes](docs/theming.md) ·
  [Phone pairing](docs/mobile-bridge.md)
- [Contributing](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md) ·
  [Report a security issue](SECURITY.md)

## License

[MIT](LICENSE) © 2026 SasidharanGS

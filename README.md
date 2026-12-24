# 2brn

**Remember what you worked on, without writing it down.**

2brn takes screenshots while you work, reads the text on them, and uses an AI of your
choice to keep a daily journal, show where your time went, and answer questions like
*"what was that article I read on Tuesday?"* Everything it saves stays on your computer.

[![2brn in half a minute: it notes what is on your screen, writes a timeline and a journal, and answers a question about an article](docs/demo/2brn-demo.gif)](docs/demo/2brn-demo.mp4)

*Made-up data. [Watch the one-minute version](docs/demo/2brn-demo.mp4).*

## Download

| | Get it from the [latest release](https://github.com/SasidharanGS/2brn/releases/latest) | The first time you open it |
|---|---|---|
| **Mac** (M1 or newer) | the `.dmg` file | System Settings → Privacy & Security → **Open Anyway** |
| **Windows** (preview) | the `.exe` file | **More info → Run anyway** |
| **Linux** (preview) | the `.AppImage` file | Make it executable, then run it |

Your system asks because the builds aren't signed by Apple or Microsoft yet. A short setup
then helps you pick an AI: a free one that runs on your computer
([Ollama](https://ollama.com/download)), or an API key from OpenAI and others. There is
nothing else to install.

[Installing, updating and uninstalling](docs/install.md) has the details for each system.

## What it does

- **Timeline:** what you did, hour by hour, with the app, a one-line summary and a category
- **Insights:** where the day, week or month went, and how focused you were
- **Journal and blog:** written for you on a schedule, steered by your own instructions
- **Chat:** ask about anything you've seen. Answers cite their sources, with the screenshots
- **Plugins:** rules in plain English, such as *"when my journal is ready, save it to
  Joplin"*, run through local [MCP](https://modelcontextprotocol.io/) servers
- **Always in view:** a menu-bar or tray icon shows when 2brn is recording, and pauses it
- **Themes:** each one in light and dark

An Android companion app is on its way.
[How pairing works](docs/mobile-bridge.md).

## Screenshots

| Home | Timeline |
|---|---|
| ![Home](docs/screenshots/home--default--modern-dark.png) | ![Timeline](docs/screenshots/timeline--default--modern-dark.png) |
| **Insights** | **Journal, in the minimal theme** |
| ![Insights](docs/screenshots/insights--default--modern-dark.png) | ![Journal](docs/screenshots/journal--default--minimal-dark.png) |

## Privacy

- **Your data stays in a folder on your computer.** 2brn has no account, no telemetry and
  no crash reports.
- **Only your AI provider gets anything:** the text read from your screen, the app name and
  the window title, never the image. With a local model, that stays on your computer too.
- **You decide what is recorded.** Pause at any time and exclude any app. Common password
  managers are excluded from the start.
- **Screenshots can be encrypted.** The text read from them is not encrypted.
- **You can export or delete all of it** in Settings → Data.

[PRIVACY.md](PRIVACY.md) lists exactly what is stored and sent, and what 2brn can't detect.
At work, check your employer's policy first: your screen can show other people's
information.

## Build from source

You need Python 3.12+ with [uv](https://docs.astral.sh/uv/), and Node.js 22+ with
[pnpm](https://pnpm.io/).

```bash
# Terminal 1: the daemon, on http://127.0.0.1:7842
cd daemon
uv sync
uv run python -m brn_daemon.main

# Terminal 2: the app
cd ui
pnpm install
pnpm electron:dev
```

[CONTRIBUTING.md](CONTRIBUTING.md) covers tests, checks and packaging.
[Configuration](docs/configuration.md) covers AI providers, settings and logs.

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
     ~/.2brn on your computer        the AI provider you choose
     (SQLite + screenshots)          (local or cloud)
```

| Part | Built with |
|---|---|
| App | Electron, React 19, TypeScript, TanStack Query |
| Daemon | Python 3.12, FastAPI, APScheduler, SQLite |
| Screen capture | mss, or PipeWire on Wayland; near-identical frames are skipped with imagehash |
| Reading text | RapidOCR on ONNX Runtime, on your computer |
| Search | snowflake-arctic-embed-xs, built in; exact search with NumPy over vectors in SQLite |
| AI | Ollama, or any OpenAI-compatible API |
| Security | AES-256-GCM for screenshots; keys and passwords in the system keychain |

For a visual tour, clone the repository and open `docs/guide/index.html` in a browser.

## More

- [Install, update, uninstall](docs/install.md) · [Configuration](docs/configuration.md) ·
  [Plugins](docs/integrations.md) · [Themes](docs/theming.md) ·
  [Phone pairing](docs/mobile-bridge.md)
- [Contributing](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md) ·
  [Report a security issue](SECURITY.md)

## License

[MIT](LICENSE) © 2026 SasidharanGS

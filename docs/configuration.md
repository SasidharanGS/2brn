# Configuration

Everything here can be changed in **Settings**. The app keeps it in `~/.2brn/config.json`,
except API keys and the screenshot password, which live in the system keychain.

## AI providers

One chat model is enough, because search has its own built-in model. Until you set one up,
2brn still takes screenshots and reads their text. Summaries, chat, the journal and the blog
start once a provider answers.

| Provider | Base URL |
|---|---|
| [Ollama](https://ollama.com/) (local) | `http://localhost:11434` |
| [LM Studio](https://lmstudio.ai/) (local) | `http://localhost:1234/v1` |
| [OpenAI](https://platform.openai.com/) | `https://api.openai.com/v1` |
| [Anthropic](https://anthropic.com/), [Groq](https://groq.com/), [Together AI](https://www.together.ai/), [Cohere](https://cohere.com/) | can stay empty |
| Azure OpenAI | `https://YOUR-RESOURCE.openai.azure.com/openai/v1`, with the deployment name as the model |
| Anything else that is OpenAI-compatible | its address |

## Settings

| Setting | Key | What it does |
|---|---|---|
| Chat provider | `chat_provider` | The AI for summaries, journal, blog and chat (`type`, `base_url`, `model`, optional `extra_headers`) |
| Capture interval | `capture_interval_seconds` | Seconds between regular captures (default `60`) |
| Change cooldown | `change_cooldown_seconds` | Shortest time between two captures caused by a change on the same monitor (default `5`) |
| Max idle tick | `max_idle_tick_seconds` | Longest wait between looks at a still screen (default `16`; must stay below the capture interval) |
| Similarity threshold | `similarity_threshold` | How alike two frames must be to count as unchanged (default `0.95`) |
| Keep activity for | `purge_months` | Deletes captures older than this many months (default `12`) |
| Keep screenshots for | `screenshot_months` | Deletes only the screenshots, sooner than the rest of a capture (`3` on a new install; the same as `purge_months` where it isn't set) |
| Paused | `paused` | Pauses capture |
| Journal schedule | `journal_schedule` | `{hour, minute}` (default 21:00). A journal missed in the last 30 days is written later |
| Blog schedule | `blog_schedule` | `{frequency, hour, minute, day, days_of_week}`, where `frequency` is `daily`, `weekly` or `monthly` |
| LAN access | `lan_access` | Lets a paired phone connect: **Settings → Network** (default `false`; applies when the daemon restarts) |
| Joplin | `joplin_enabled`, `joplin_db_path` | Lets chat read your Joplin notes (default off; applies when the daemon restarts) |

## Excluded apps

These are stored in the database, not in this file. Manage them in **Settings → Excluded
Apps**. If any window of an excluded app is on a monitor, 2brn drops that monitor's frame, even
when the window isn't in front.

A fresh install starts with common password managers on the list: 1Password, Bitwarden,
KeePassXC, Keeper and Proton Pass, plus Passwords and Keychain Access on a Mac, and GNOME
Passwords and Keys and KDE Wallet Manager on Linux. Remove any you want captured.

Private browser windows are left out where the browser marks them:
[PRIVACY.md](../PRIVACY.md#things-you-control) says which.

## API access

The daemon listens on `http://127.0.0.1:7842`. Every request except `/status` needs the token
in `~/.2brn/api_token`, which is created on the first run. Paired phones get their own tokens:
see [phone pairing](mobile-bridge.md).

## Logs

The daemon writes to `~/.2brn/daemon.log`. That file and its three older copies take 20 MB at
most. An error before the file is open goes to the terminal, to the message the app shows when
it can't restart the daemon, or, with launchd, to `~/Library/Logs/2brn-daemon-start.log`.

## Run the daemon at login from a clone (macOS)

This is for running the daemon from source, without the app. With the app, use
[Launch 2brn at login](install.md#start-at-login).

```bash
cd daemon && uv sync --python 3.12 --managed-python && cd ..
cp daemon/com.2brn.daemon.plist ~/Library/LaunchAgents/
# In the copy, replace every /path/to/2brn with the path of your clone
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.2brn.daemon.plist
```

- Use uv's own Python, as above. An environment built on Homebrew's Python breaks when
  `brew upgrade` replaces that Python, and the daemon then stops without a message.
- After changing the plist or the environment, restart the agent:
  `launchctl kickstart -k gui/$(id -u)/com.2brn.daemon`.
- If your copy of the plist also sends output to `daemon.log`, it is an old one. Copy and edit
  it again. Then stop the agent (`launchctl bootout gui/$(id -u)/com.2brn.daemon`), delete the
  old `~/.2brn/daemon.log`, and start it again.

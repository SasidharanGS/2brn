# Privacy

2brn records your screen to build a private memory of what you did. That only works
if you can trust it, so this page says exactly what it stores, where, and what (if
anything) leaves your computer.

**In short:** everything stays on your Mac. The only thing that ever leaves it is
what 2brn sends to the AI provider *you* choose. If that provider runs on your Mac
(Ollama, LM Studio), nothing leaves at all. 2brn's authors receive nothing: no
telemetry, no analytics, no crash reports.

## What 2brn stores, and where

Everything lives on your computer:

| What | Where |
|---|---|
| Screenshots (JPEG; optionally encrypted, see below) | `~/.2brn/screenshots/` |
| For each screenshot: the app name, window title and the text read from the screen (OCR) | `~/.2brn/2brn.db` (SQLite) |
| What the AI made of it: activity summaries, categories, journals, blog posts | `~/.2brn/2brn.db` |
| Your chats: your questions, the replies, and the entries each reply cites | `~/.2brn/2brn.db` |
| A search index of your activities and notes | `~/.2brn/2brn.db` |
| Settings, excluded apps, your instructions, plugins, paired phones | `~/.2brn/config.json`, `~/.2brn/2brn.db` |
| A log of what 2brn did and what went wrong: no screen text, window titles or AI replies; 20 MB at most | `~/.2brn/daemon.log` and up to three older copies |
| The app's own preferences (theme) | `~/Library/Application Support/2brn/` |
| **Secrets**: AI provider API keys, the screenshot password, plugin secrets | the **macOS Keychain**, never in a file |

Only your user account can open `~/.2brn/`. On macOS and Linux 2brn sets the folder to
`0700` (owner only) every time it starts, which also fixes a folder made with looser
permissions. Windows has no such setting: the folder sits in your user profile
(`C:\Users\<you>\.2brn`), which Windows already limits to you, the system and
administrators. If you point `BRN_HOME` somewhere else on Windows, that folder keeps
whatever access its location gives it.

Old captures are deleted automatically. You choose how long to keep them in Settings →
Storage: 12 months unless you change it, and 3 months for their screenshots. If you
installed 2brn before 0.4.0, screenshots stay as long as their captures until you change
that. Chats, journals and blog posts are not deleted: they are kept until you use **Delete all my data** (Settings →
Data). You can also delete a single chat: open **Chat → history** and click the × next
to it.

When a new version of 2brn has to upgrade the database, it first copies it to
`~/.2brn/2brn.db.bak`, so a bad upgrade can be undone. That copy can still hold
captures and other entries deleted since. 2brn keeps only the latest copy and deletes
it in the daily clean-up once it is a week old. The separate search index that older
versions kept in `~/.2brn/chroma/` is deleted with it.

## What leaves your computer

**Only calls to the AI provider you configure in Settings.** 2brn sends it:

- **To understand a screenshot**: the app name, window title and the text read from the
  screen (not the image itself)
- **For journals, blog posts and chat**: your activity summaries, your instructions,
  your chat messages (including earlier messages in the same conversation), and
  relevant notes

Search is never part of this: its model is built into 2brn and runs on your computer.

With a **local provider** (Ollama, LM Studio on your Mac), these never leave your
computer. With a **cloud provider** (OpenAI and others), they go to that company and
are covered by its privacy policy and terms, so pick one you trust. Screens with no
readable text (videos, images) are described from the app name and window title only.

**Nothing else.** 2brn doesn't contact its authors or any other service:

- no telemetry, usage analytics or crash reporting
- the app checks for updates only when you click **Check for updates** (Settings →
  About & support, or the Help menu), or at launch if you turn that on (off by default).
  That asks GitHub for the latest release, which shares your IP address with GitHub,
  and sends nothing else

## Things you control

- **See and pause** capture at any time: the menu-bar icon shows whether 2brn is
  recording, and pauses it (or for an hour) in one click. Also in Settings → Capture.
- **Excluded apps** are never captured. Common password managers are excluded from
  the start; add any app in Settings → Excluded Apps. Where 2brn can't see which
  windows are open, it doesn't capture at all. On GNOME with Wayland, 2brn sees them
  through its own small GNOME extension, which the setup wizard installs; it reports
  each open window's app, title and position to 2brn and nothing else. On KDE Plasma,
  Sway and Hyprland, 2brn asks the desktop itself. Other Wayland desktops aren't
  supported.
- **Wayland screen sharing**: on Wayland, apps can only read the screen through the
  desktop's screen-sharing prompt (the ScreenCast portal). The first time 2brn starts, the
  desktop asks which screens to share; keep "Remember" (or "Allow restore") ticked and it
  won't ask again. 2brn keeps the desktop's restore token in `~/.2brn`, readable only by
  you. While 2brn records, the desktop shows that the screen is shared (GNOME puts an icon
  in the top bar, which also stops it). If you say no or stop sharing, 2brn records nothing
  and doesn't ask again until you choose **Resume** or restart it.
- **Private browser windows** are skipped when the browser marks them in the window
  title. Firefox and Edge do this for every private window; Chrome, Brave and Safari
  only for a new, empty private tab. To be sure, add the browser to Excluded Apps.
- **Screenshot encryption**: encrypt the screenshot images at rest with a password kept
  in the Keychain (Settings → Screenshot Encryption). It covers the images only: the text
  read from your screen, the AI's summaries and the search index are not encrypted. If
  encryption is on but 2brn can't load the password, it captures nothing until you enter
  it; it never falls back to unencrypted screenshots.
- **Export my data**: a zip of your journals, blog posts, chats and activities (Settings → Data).
- **Delete all my data**: removes your captures, screenshots, everything the AI wrote,
  any database backup, your settings and 2brn's Keychain entries (Settings → Data). To remove the app too, see [Uninstall](docs/install.md#uninstall).

## Optional features that change what's shared

These are all off until you turn them on.

- **Phone access (Settings → Network)**: 2brn listens on your local network so a
  paired phone can send notes to your desktop, see your timeline and captures, read and
  edit your journal, blog and instructions, ask chat questions, and pause capture.
  Nothing else: a phone can't change settings or plugins, see logs or screenshots,
  manage devices, or export or delete your data. Each phone gets its own token, which
  you can revoke on the Devices screen. Without phone access, 2brn
  only accepts connections from your own computer, and even then every request needs a
  secret token kept in your 2brn folder.
- **Plugins**: local programs you add, which can send your journals or other content to
  services *you* connect them to (e.g. Notion, Slack), following the rules you write.
- **Joplin**: reads your local Joplin notes (read-only) so chat can use them.

## Bug reports

2brn never sends a bug report for you. **Help → Copy diagnostics** puts a report on
your clipboard for you to read and paste into a GitHub issue if you choose. It contains
app and system versions, status counts, and log lines with their details removed. No
screen text, window titles, journal or chat content, keys or tokens.

## Using 2brn responsibly

Your screen can show other people's information: messages, calls, documents. If you
use a work computer, check your employer's policy before installing 2brn.

## Questions

Open an issue on [GitHub](https://github.com/SasidharanGS/2brn/issues). To report a
security problem privately, see [SECURITY.md](SECURITY.md).

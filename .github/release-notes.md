## Install (macOS)

1. Download `2brn-<version>-arm64.dmg` below. 2brn needs a Mac with **Apple Silicon**
   (M1 or newer); Intel Macs aren't supported.
2. Open the DMG and drag **2brn** into **Applications**.
3. Open 2brn. macOS will say it can't verify the developer, because 2brn isn't
   notarized by Apple yet. Allow it once:
   **System Settings → Privacy & Security →** scroll down → **Open Anyway** next to
   the 2brn message, then confirm.
4. A short setup guides you through the rest: allowing **Screen Recording**, and
   choosing an AI. Either a free one that runs on your Mac (Ollama) or an API key
   (OpenAI and others).

Nothing else to install. 2brn lives in your menu bar, where you can see it's
recording and pause it. What it stores and sends: [PRIVACY.md](https://github.com/SasidharanGS/2brn/blob/main/PRIVACY.md).

## Install (Windows, preview)

1. Download `2brn-<version>-x64-setup.exe` below and run it.
2. Windows SmartScreen may say it protected your PC, because the installer isn't
   code-signed yet. Click **More info → Run anyway**.
3. 2brn installs for your user only (no admin needed) and opens the same setup.

## Install (Linux, preview)

1. Download `2brn-<version>-x86_64.AppImage` below.
2. Make it executable and run it: `chmod +x 2brn-*.AppImage && ./2brn-*.AppImage`
3. X11 and Wayland both work. On Wayland, that's GNOME, KDE Plasma, Sway and Hyprland;
   the desktop asks you to share your screens once.

Windows and Linux builds pass automated checks but haven't been tested on many real
machines yet. Problems there are especially welcome as bug reports.

**Updating:** Settings → About & support → Check for updates, then download the new
installer (on macOS, replace the app in Applications). Your data in `~/.2brn` is kept, and the
database is backed up before it is upgraded.

**Problems?** Help → Copy diagnostics, then Help → Report a bug. Nothing is sent
automatically.

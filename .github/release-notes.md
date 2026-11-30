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

**Updating:** Settings → About & support → Check for updates, then download the new
DMG and replace the app in Applications. Your data in `~/.2brn` is kept.

**Problems?** Help → Copy diagnostics, then Help → Report a bug. Nothing is sent
automatically.

## Install (macOS)

1. Download the DMG for your Mac:
   - **Apple Silicon** (M1 or newer): `2brn-<version>-arm64.dmg`
   - **Intel**: `2brn-<version>-x64.dmg`
2. Open the DMG and drag **2brn** into **Applications**.
3. Open 2brn. macOS will say it can't verify the developer, because 2brn isn't
   notarized by Apple yet. Allow it once:
   **System Settings → Privacy & Security →** scroll down → **Open Anyway** next to
   the 2brn message, then confirm.
4. When asked, allow **Screen Recording** for 2brn (System Settings → Privacy &
   Security → Screen Recording), then reopen the app.
5. In **Settings**, set up your AI provider (OpenAI, Ollama, LM Studio, or any
   OpenAI-compatible endpoint).

### Requirements for this build

This build still needs two tools installed from the terminal:
[uv](https://docs.astral.sh/uv/getting-started/installation/) and Tesseract
(`brew install tesseract`). On first launch 2brn sets up its background service
with uv, which takes a few minutes and needs internet.

To update, download the new DMG and replace the app in Applications. Your data in
`~/.2brn` is kept.

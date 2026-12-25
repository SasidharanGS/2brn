# Install, update and uninstall

Downloads are on the [latest release](https://github.com/SasidharanGS/2brn/releases/latest)
page. Your data lives in `~/.2brn` on every system, so replacing the app keeps it.

## Mac

2brn needs Apple Silicon (M1 or newer). There is no Intel version, because two libraries it
uses publish no Intel builds (#212).

1. Open `2brn-<version>-arm64.dmg` and drag **2brn** into **Applications**, or run
   `brew install --cask sasidharangs/tap/2brn`.
2. Open 2brn. macOS says it can't verify the developer, because Apple hasn't notarized 2brn.
   Go to **System Settings → Privacy & Security**, scroll down, click **Open Anyway** next to
   the 2brn message, and confirm.
3. The setup asks for the **Screen Recording** permission and helps you pick an AI.

## Windows (preview)

1. Run `2brn-<version>-x64-setup.exe`. It installs for your user only, so it needs no admin
   rights.
2. SmartScreen may say it protected your PC, because the installer isn't signed. Click
   **More info → Run anyway**.

## Linux (preview)

```bash
chmod +x 2brn-*.AppImage && ./2brn-*.AppImage
```

- On a desktop without a tray area, closing the window quits 2brn, so it never records out of
  sight.
- API keys and passwords need a secret store, such as GNOME Keyring or KWallet.

### Wayland

2brn records on Wayland, on **GNOME**, **KDE Plasma**, **Sway** and **Hyprland**, from
v0.3.0. Other Wayland desktops aren't supported.

**Screen sharing.** 2brn reads the screen through the desktop's own screen-sharing prompt
(the [ScreenCast portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html)).
It asks for every monitor once. Keep "Remember" or "Allow restore" ticked, and it won't ask
again. While 2brn records, the desktop shows that the screen is shared. If you decline or stop
sharing, 2brn stops recording, the tray says why, and **Resume** asks again.

- **Sway:** the portal (xdg-desktop-portal-wlr) shares one monitor per session, and remembers
  the choice only when it runs with `XDPW_PERSIST_MODE=permanent`.
- **Hyprland:** tick the restore-token option in the share picker.

**Open windows.** 2brn needs the list of open windows to leave out excluded apps. Without the
list, it doesn't record.

- **GNOME:** the list comes from 2brn's own extension, which the setup installs.
- **KDE Plasma:** from a short KWin script that 2brn loads over D-Bus.
- **Sway and Hyprland:** from their IPC sockets.

## Start at login

Turn on **Settings → Capture → Launch 2brn at login**. You can also see it in your system's
own list: Login Items on a Mac, Startup apps in the Windows Task Manager, and
`~/.config/autostart/2brn.desktop` on Linux.

## Update

Go to **Settings → About & support → Check for updates**, then download and install the new
version. 2brn never checks on its own unless you turn that on.

If you installed it with Homebrew: `brew upgrade --cask 2brn`.

### Go back to an older version

Don't just install the old version over the new one. It may open and look fine, but parts of it
will fail, because the database has been upgraded. Each upgrade first copies the database to
`~/.2brn/2brn.db.bak`, and 2brn deletes the copy after a week. To go back:

1. Quit 2brn and copy the whole `~/.2brn` folder somewhere safe. Going back drops everything
   recorded since the upgrade, screenshots included.
2. In `~/.2brn`, delete `2brn.db`, `2brn.db-wal` and `2brn.db-shm`.
3. Rename `2brn.db.bak` to `2brn.db`.
4. Install the version you had before.
5. For 0.2.0 or older, enter your embedding provider again in Settings.

## Get help

**Help → Copy diagnostics**, then **Help → Report a bug**. Nothing is sent automatically.

## Uninstall

First use **Settings → Data → Delete all my data**. It removes your data folder and 2brn's
keychain entries. Export first if you want a copy. Then quit 2brn and remove the app:

- **Mac:** drag 2brn from Applications to the Bin, or `brew uninstall --cask 2brn`.
- **Windows:** uninstall 2brn in Settings → Apps.
- **Linux:** delete the AppImage.

### By hand, on a Mac

If you can't open 2brn any more:

1. Delete your data: `rm -rf ~/.2brn` (or your `BRN_HOME` folder, if you set one).
2. Delete the app's window settings: `rm -rf ~/Library/Application\ Support/2brn`.
3. In Keychain Access, search for `2brn` and delete every item of the `2brn` and
   `2brn-plugins` services.
4. If you set up [the launchd agent](configuration.md#run-the-daemon-at-login-from-a-clone-macos):
   ```bash
   launchctl bootout gui/$(id -u)/com.2brn.daemon
   rm -f ~/Library/LaunchAgents/com.2brn.daemon.plist ~/Library/Logs/2brn-daemon-start.log
   ```

import { Heading, Notice } from '../../ui-kit'

// Wayland only: apps can read the screen only through the desktop's screen-sharing prompt
// (the ScreenCast portal). 2brn asks once and keeps the desktop's "remember" token, so
// later starts don't ask again, as long as the user keeps that box ticked.
export function ScreenSharingNotice() {
  return (
    <Notice>
      When 2brn starts recording, your desktop asks which screens to share. Choose all of them
      and keep “Remember” (or “Allow restore”) ticked, so it doesn’t ask again. While 2brn
      records, your desktop shows that the screen is being shared (GNOME puts an icon in the
      top bar). If you say no, or stop sharing, 2brn records nothing until you choose Resume.
    </Notice>
  )
}

// Wayland desktops other than GNOME (GNOME shows the notice in its extension step).
export default function ScreenSharingStep() {
  return (
    <>
      <Heading>Share your screen with 2brn once</Heading>
      <p className="k-field-hint" style={{ marginTop: 0, fontSize: 'var(--k-text-body)' }}>
        On Wayland, apps can only see the screen through your desktop’s screen-sharing prompt,
        so that’s how 2brn records it.
      </p>
      <ScreenSharingNotice />
      <p className="k-field-hint" style={{ marginTop: 0 }}>
        Sway’s screen-sharing portal remembers the choice only when it runs with
        XDPW_PERSIST_MODE=permanent, and it shares one screen at a time. On Hyprland, tick the
        share picker’s restore-token option. Otherwise you’re asked each time 2brn starts.
      </p>
    </>
  )
}

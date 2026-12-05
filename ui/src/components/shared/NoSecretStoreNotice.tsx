import { Notice } from '../../ui-kit'

// Shown when the daemon reports no secret store (a Linux desktop without GNOME
// Keyring or KWallet). 2brn never keeps secrets in a file, so the fields that would
// save one are disabled until a store is installed.
export default function NoSecretStoreNotice() {
  return (
    <Notice>
      No secret store is running on this computer, so 2brn can’t save passwords or API keys.
      Install one (for example <code>gnome-keyring</code>), sign out and back in, then reopen 2brn.
    </Notice>
  )
}

// electron-builder afterPack hook: give the packed macOS app its own ad-hoc signature.
//
// Without a Developer ID, electron-builder leaves the app unsigned, so its main binary
// is byte-identical to the stock Electron binary, whose signature Apple has revoked,
// and macOS moves the app to the Trash as "malware" (#152). An ad-hoc signature gives
// the bundle its own identity (com.2brn.app). It is not notarized, so Gatekeeper still
// treats a *downloaded* copy as from an unidentified developer, but a locally built
// app opens normally.
//
// The build fails if the bundle can't be sealed, e.g. because something inside it is a
// symlink pointing outside the bundle (what a bundled virtualenv used to cause).
const { execFileSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')

/** Symlinks inside `root` whose targets resolve outside it (they break sealing). */
function externalSymlinks(bundle) {
  // Compare real paths so a build under a symlinked dir (e.g. /tmp -> /private/tmp)
  // neither hides nor invents an escape. A dangling link counts as external.
  const root = fs.realpathSync(bundle)
  const inside = target => target === root || target.startsWith(root + path.sep)
  const bad = []
  const walk = dir => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const p = path.join(dir, entry.name)
      if (entry.isSymbolicLink()) {
        let target
        try {
          target = fs.realpathSync(p)
        } catch {
          target = path.resolve(path.dirname(p), fs.readlinkSync(p))  // dangling
        }
        if (!inside(target)) bad.push(`${p} -> ${target}`)
      } else if (entry.isDirectory()) {
        walk(p)
      }
    }
  }
  walk(root)
  return bad
}

exports.default = async function adhocSign(context) {
  if (context.electronPlatformName !== 'darwin') return
  const appPath = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`)

  const bad = externalSymlinks(appPath)
  if (bad.length) {
    throw new Error(`Refusing to sign: symlinks point outside the app bundle:\n  ${bad.join('\n  ')}`)
  }

  console.log(`  • ad-hoc signing  ${appPath}`)
  execFileSync('codesign', ['--force', '--deep', '--sign', '-', appPath], { stdio: 'inherit' })
  execFileSync('codesign', ['--verify', '--deep', '--strict', appPath], { stdio: 'inherit' })
}

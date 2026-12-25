# Releasing 2brn (desktop)

A release is a version of the app that people can download from the repo's
[Releases page](https://github.com/SasidharanGS/2brn/releases). Pushing a **version
tag** starts the [`Release` workflow](../.github/workflows/release.yml). It builds the
installers for macOS, Windows and Linux, each on its own OS, and creates one **draft**
release with all of them. Nothing is public until you publish the draft.

## Versions

2brn uses [semantic versioning](https://semver.org/): `MAJOR.MINOR.PATCH`.

| Change | Bump | Example |
|---|---|---|
| Bug fixes only | PATCH | `0.1.0` → `0.1.1` |
| New features | MINOR | `0.1.1` → `0.2.0` |
| Breaking changes (after 1.0) | MAJOR | `1.4.2` → `2.0.0` |

While the version starts with `0.`, the app is still early and anything may change.

The version is written in **two files**, and both must match the tag:

- `ui/package.json`: `"version"`
- `daemon/pyproject.toml`: `version`

The workflow stops with an error if they don't match.

## Cutting a release

1. **Bump the version** in both files on a branch, open a PR (e.g.
   `chore(release): v0.2.0`), and merge it once CI is green.
2. **Upgrade check.** Make sure an existing install keeps its data when it upgrades
   (see [Upgrade check](#upgrade-check) below). Don't tag until it passes.
3. **Tag the merged commit on `main`** and push the tag:

   ```bash
   git switch main && git pull
   git tag v0.2.0
   git push origin v0.2.0
   ```

4. **Watch the build** under the repo's **Actions** tab → *Release* (or run
   `gh run watch`). It takes several minutes. Before drafting anything, the workflow
   runs OCR and the search model with each built app's own Python, then launches the app
   on a clean runner of its OS and checks that it starts its bundled daemon and quits
   cleanly, leaving nothing running. On macOS it also checks the signature is still
   valid (`ui/scripts/smoke-test.mjs`). If any platform's build fails, no release is
   drafted. Pull requests that change the packaging or the dependencies already run the
   same build and test ([`package.yml`](../.github/workflows/package.yml)).
5. **Review the draft** under **Releases**. It contains:
   - `2brn-<version>-arm64.dmg`: macOS, Apple Silicon only (no Intel build, see #212)
   - `2brn-<version>-x64-setup.exe`: Windows installer
   - `2brn-<version>-x86_64.AppImage`: Linux
   - install instructions from [`.github/release-notes.md`](../.github/release-notes.md)
   - an auto-generated list of the PRs merged since the last release

   Download the installer for a machine you have, and check that it installs and opens.
   Edit the notes if needed.
6. **Publish** the draft. It's now public and marked *Latest*.
7. **Update Homebrew**: `gh workflow run update.yml -R SasidharanGS/homebrew-tap` points
   [the tap](https://github.com/SasidharanGS/homebrew-tap) at the new release.

## Testing a build first (pre-releases)

To try the pipeline or a build without making a real release, add a suffix to the tag.
The suffix is ignored for the version check, and the draft is marked as a pre-release:

```bash
git tag v0.2.0-rc.1 && git push origin v0.2.0-rc.1
```

When you're done with it, delete the draft and the tag:

```bash
gh release delete v0.2.0-rc.1 --yes --cleanup-tag
```

## Upgrade check

People upgrade over months of history, so a broken database migration means lost data.
Before tagging a release, check that an install of the **previous** release survives
the upgrade:

1. **Set your own data aside**: quit 2brn, stop the daemon, and move `~/.2brn` out of
   the way (e.g. `mv ~/.2brn ~/.2brn.bak`).
2. **Install the previous release** from the Releases page and open it.
3. **Create some data**: let it capture for a few minutes, generate a journal, add an
   app exclusion and an instruction, and (if you have the phone app) share a note.
   Write down a few things to look for: today's activities, the journal text.
4. **Upgrade**: quit the app, stop the daemon, and install the new build over it
   (a pre-release build from [Testing a build first](#testing-a-build-first-pre-releases)).
5. **Verify**: open it and check that everything from step 3 is still there and that
   new captures keep arriving. The database should be stamped with the new schema
   version (the length of `MIGRATIONS` in `daemon/src/brn_daemon/db.py`):

   ```bash
   sqlite3 ~/.2brn/2brn.db 'PRAGMA user_version'
   ```

6. **Restore your data**: quit, stop the daemon, then
   `rm -rf ~/.2brn && mv ~/.2brn.bak ~/.2brn`.

If anything is missing, fix the migration with a PR before tagging.

## If something goes wrong

- **Version mismatch error**: fix the version files with a PR, then delete and recreate
  the tag on the new commit (`git push origin :refs/tags/v0.2.0`, then tag again).
- **Build failed**: fix it with a PR. Then delete the tag and any draft
  (`gh release delete v0.2.0 --yes --cleanup-tag`) and tag again.
- **Never re-use a version that was published.** People may already have that installer.
  Release a new PATCH version instead.

## Signing

The app is **ad-hoc signed** but not notarized by Apple (no Apple Developer ID yet; see
#187). The first time someone opens a downloaded copy, macOS asks them to approve it
(System Settings → Privacy & Security → **Open Anyway**). The release notes explain
this step.

The Windows installer isn't code-signed either, so SmartScreen warns on first run
(**More info → Run anyway**). Linux AppImages aren't signed; none of the common
desktops ask for it.

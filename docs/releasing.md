# Releasing 2brn (desktop)

A release is a version of the app that people can download from the repo's
[Releases page](https://github.com/SasidharanGS/2brn/releases). Pushing a **version
tag** starts the [`Release` workflow](../.github/workflows/release.yml). It builds the
macOS DMGs and creates a **draft** release. Nothing is public until you publish the draft.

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
2. **Tag the merged commit on `main`** and push the tag:

   ```bash
   git switch main && git pull
   git tag v0.2.0
   git push origin v0.2.0
   ```

3. **Watch the build** under the repo's **Actions** tab → *Release* (or run
   `gh run watch`). It takes several minutes.
4. **Review the draft** under **Releases**. It contains:
   - `2brn-<version>-arm64.dmg` (Apple Silicon) and `2brn-<version>-x64.dmg` (Intel)
   - install instructions from [`.github/release-notes.md`](../.github/release-notes.md)
   - an auto-generated list of the PRs merged since the last release

   Download a DMG and check that it installs and opens. Edit the notes if needed.
5. **Publish** the draft. It's now public and marked *Latest*.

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

## If something goes wrong

- **Version mismatch error**: fix the version files with a PR, then delete and recreate
  the tag on the new commit (`git push origin :refs/tags/v0.2.0`, then tag again).
- **Build failed**: fix it with a PR. Then delete the tag and any draft
  (`gh release delete v0.2.0 --yes --cleanup-tag`) and tag again.
- **Never re-use a version that was published.** People may already have that DMG.
  Release a new PATCH version instead.

## Signing

The app is **ad-hoc signed** but not notarized by Apple (no Apple Developer ID yet; see
#187). The first time someone opens a downloaded copy, macOS asks them to approve it
(System Settings → Privacy & Security → **Open Anyway**). The release notes explain
this step.

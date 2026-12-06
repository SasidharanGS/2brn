// Build the self-contained daemon that the packaged app runs (ui/build-daemon/python).
//
// It's a standalone CPython (python-build-standalone, installed by uv) with the daemon
// and its exact locked dependencies installed into it. The app ships this as-is, so a
// user needs no Python, uv, or internet on first launch, and the daemon runs exactly
// the same code as in development (no freezing, no hidden-import lists).
//
// Needs uv on the build machine. Builds for the machine's own OS and architecture
// (macOS, Windows or Linux), so each platform's app is built on that platform.
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const PYTHON = '3.12'
const ui = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const daemon = path.resolve(ui, '..', 'daemon')
const out = path.join(ui, 'build-daemon')
const target = path.join(out, 'python')
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), '2brn-daemon-'))

function run(cmd, args) {
  console.log(`$ ${cmd} ${args.join(' ')}`)
  execFileSync(cmd, args, { stdio: 'inherit' })
}

try {
  fs.rmSync(out, { recursive: true, force: true })
  fs.mkdirSync(out, { recursive: true })

  // 1. A standalone CPython: no system Python or Homebrew, only OS libraries.
  run('uv', ['python', 'install', PYTHON, '--install-dir', tmp, '--no-bin'])
  // uv also adds a `cpython-3.12-…` link to the versioned directory; take the real one.
  const installed = fs.readdirSync(tmp).find(d => d.startsWith(`cpython-${PYTHON}.`))
  if (!installed) throw new Error(`uv didn't install Python ${PYTHON} into ${tmp}`)
  fs.cpSync(path.join(tmp, installed), target, { recursive: true, verbatimSymlinks: true })
  // python-build-standalone layout: python.exe and Lib\ at the top on Windows;
  // bin/python3.12 and lib/ elsewhere.
  const windows = process.platform === 'win32'
  const python = windows ? path.join(target, 'python.exe') : path.join(target, 'bin', `python${PYTHON}`)
  const lib = path.join(target, windows ? 'Lib' : 'lib')

  // 2. The daemon's locked runtime dependencies (hash-checked), then the daemon itself.
  // The export is the complete locked set, so install exactly it (--no-deps): pip
  // would otherwise re-resolve each package's own metadata and pull back what the lock
  // excludes on purpose (pyproject.toml [tool.uv] exclude-dependencies).
  const requirements = path.join(tmp, 'requirements.txt')
  run('uv', ['export', '--project', daemon, '--frozen', '--no-dev', '--no-emit-project', '--quiet', '-o', requirements])
  const pip = ['pip', 'install', '--python', python, '--break-system-packages']
  run('uv', [...pip, '--require-hashes', '--no-deps', '-r', requirements])
  run('uv', [...pip, '--no-deps', daemon])

  // Trim what the app never runs (#348), before precompiling so no .pyc is left behind:
  // pip (python-build-standalone ships it; packages go in with uv), LiteLLM's proxy
  // admin web UI, and the test suites that ship inside wheels.
  const sitePackages = windows
    ? path.join(lib, 'site-packages')
    : path.join(lib, `python${PYTHON}`, 'site-packages')
  const trimmed = [path.join(sitePackages, 'litellm', 'proxy', '_experimental', 'out')]
  for (const entry of fs.readdirSync(sitePackages, { withFileTypes: true })) {
    if (entry.name === 'pip' || /^pip-.*\.dist-info$/.test(entry.name)) trimmed.push(path.join(sitePackages, entry.name))
  }
  const findTests = dir => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      if (!entry.isDirectory() || entry.isSymbolicLink()) continue
      const full = path.join(dir, entry.name)
      if (entry.name === 'tests' || entry.name === 'test') trimmed.push(full)
      else findTests(full)
    }
  }
  findTests(sitePackages)
  for (const p of trimmed) fs.rmSync(p, { recursive: true, force: true })
  console.log(`Trimmed ${trimmed.length} paths (pip, LiteLLM admin UI, test suites)`)

  // 3. Precompile bytecode. The app runs Python with PYTHONDONTWRITEBYTECODE, because
  // writing into the signed bundle would break its signature, so without this every
  // launch would recompile everything (about 10x slower start-up). unchecked-hash keeps
  // the .pyc files valid whatever the file timestamps are after packaging. -f also
  // rewrites the standard library's own timestamp-checked .pyc files, which packaging
  // would otherwise make look stale (and which Python would then rewrite inside the
  // bundle if run without PYTHONDONTWRITEBYTECODE, breaking its signature).
  run(python, ['-m', 'compileall', '-f', '-q', '-j', '0', '--invalidation-mode', 'unchecked-hash', lib])
} finally {
  fs.rmSync(tmp, { recursive: true, force: true })
}

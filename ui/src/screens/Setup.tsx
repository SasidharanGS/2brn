import { useEffect, useState, type CSSProperties } from 'react'
import { Button, Caption, Heading, Notice, QuietButton } from '../ui-kit'
import LaunchAtLogin from '../components/shared/LaunchAtLogin'
import ScreenRecordingStep from '../components/setup/ScreenRecordingStep'
import ScreenshotPasswordStep from '../components/setup/ScreenshotPasswordStep'
import GnomeExtensionStep, { type GnomeExtensionState } from '../components/setup/GnomeExtensionStep'
import ScreenSharingStep from '../components/setup/ScreenSharingStep'
import AiProviderStep from '../components/setup/AiProviderStep'
import TestConnectionStep from '../components/setup/TestConnectionStep'

type Step = 'welcome' | 'screen' | 'windows' | 'share' | 'password' | 'ai' | 'login' | 'test'

// First-run setup wizard, full window (no app chrome). Shown on first launch
// (see useFirstRun) and from Settings → "Run setup again". Every step can be
// skipped; finishing or skipping calls onDone.
export default function Setup({ onDone }: { onDone: () => void }) {
  const [platform, setPlatform] = useState<string | null>(null)
  const [index, setIndex] = useState(0)
  const [aiSaved, setAiSaved] = useState(false)
  const [passwordOn, setPasswordOn] = useState(false)
  const [gnomeExtension, setGnomeExtension] = useState<GnomeExtensionState | null>(null)
  const [wayland, setWayland] = useState(false)

  useEffect(() => {
    window.electronAPI.getPlatform().then(setPlatform).catch(() => setPlatform(''))
    window.electronAPI.getGnomeExtension().then(setGnomeExtension).catch(() => {})
    window.electronAPI.getWayland().then(setWayland).catch(() => {})
  }, [])

  // Screen Recording is a macOS permission, and only GNOME on Wayland needs 2brn's
  // extension to see open windows (that step also covers screen sharing). Other Wayland
  // desktops get a screen-sharing step; elsewhere those steps are skipped.
  const steps: Step[] = [
    'welcome',
    ...(platform === 'darwin' ? ['screen' as const] : []),
    ...(gnomeExtension ? ['windows' as const] : wayland ? ['share' as const] : []),
    'password', 'ai', 'login', 'test',
  ]
  const step = steps[index]
  const last = index === steps.length - 1
  const next = () => setIndex(i => Math.min(i + 1, steps.length - 1))

  const primaryLabel = step === 'welcome' ? 'Get started'
    : step === 'password' && !passwordOn ? 'Not now'
    : step === 'ai' && !aiSaved ? 'Set this up later'
    : last ? 'Finish' : 'Next'

  return (
    <div style={{ height: '100vh', display: 'flex', flexDirection: 'column', background: 'var(--k-bg)', color: 'var(--k-fg)' }}>
      {/* Window drag region (the app chrome's top bar isn't shown here). */}
      <div style={{ height: 38, flexShrink: 0, WebkitAppRegion: 'drag' } as CSSProperties} />
      <div style={{ flex: 1, overflowY: 'auto' }}>
        <main style={{ maxWidth: 600, margin: '0 auto', padding: 'var(--k-space-md) var(--k-space-lg) var(--k-space-xl)', display: 'flex', flexDirection: 'column', gap: 'var(--k-space-md)' }}>
          <Caption>Set up 2brn · step {index + 1} of {steps.length}</Caption>

          {step === 'welcome' && <Welcome />}
          {step === 'screen' && <ScreenRecordingStep />}
          {step === 'windows' && gnomeExtension && <GnomeExtensionStep state={gnomeExtension} onChange={setGnomeExtension} />}
          {step === 'share' && <ScreenSharingStep />}
          {step === 'password' && <ScreenshotPasswordStep onSaved={() => { setPasswordOn(true); next() }} />}
          {step === 'ai' && <AiProviderStep onSaved={() => { setAiSaved(true); next() }} />}
          {step === 'login' && <LaunchStep />}
          {step === 'test' && <TestConnectionStep />}

          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--k-space-sm)', borderTop: '1px solid var(--k-rule)', paddingTop: 'var(--k-space-md)' }}>
            {index > 0 && <Button onClick={() => setIndex(i => i - 1)}>Back</Button>}
            <span style={{ flex: 1 }} />
            {!last && <QuietButton onClick={onDone}>Skip setup</QuietButton>}
            <Button variant="primary" onClick={last ? onDone : next}>{primaryLabel}</Button>
          </div>
        </main>
      </div>
    </div>
  )
}

function Welcome() {
  return (
    <>
      <Heading>Welcome to 2brn</Heading>
      <p style={{ margin: 0, fontSize: 'var(--k-text-body)', lineHeight: 1.6 }}>
        2brn quietly reads what’s on your screen and turns it into a private, searchable diary of
        your day — with a daily journal and answers to questions like “what was I working on on
        Tuesday?”. Everything it captures is kept on this computer, and 2brn’s authors receive nothing.
      </p>
      <p className="k-field-hint" style={{ marginTop: 0, fontSize: 'var(--k-text-body)' }}>
        The one exception is your choice: if you pick a cloud AI service in a later step, the text
        2brn reads is sent to it — you’ll see exactly what before anything is saved.
      </p>
      <Notice>
        Please use it responsibly: on a work computer, check your employer’s policy before
        installing 2brn. Your screen can also show other people’s information — their messages,
        emails and documents.
      </Notice>
    </>
  )
}

function LaunchStep() {
  return (
    <>
      <Heading>Start 2brn when you log in</Heading>
      <p className="k-field-hint" style={{ marginTop: 0, fontSize: 'var(--k-text-body)' }}>
        2brn only notices what happens while it’s running. Turn this on and it starts by itself
        each time you log in, so your diary has no gaps.
      </p>
      <LaunchAtLogin />
    </>
  )
}

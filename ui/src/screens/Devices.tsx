import type { CSSProperties } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import { useDevices } from '../hooks/useDevices'
import type { LanStatus } from '../lib/lanStatus'
import { Page, PageHeader, Card, Button, Notice, TokenField, SectionLabel, EmptyState, Icon } from '../ui-kit'

function fmtDate(iso: string | null): string {
  if (!iso) return 'never'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return (
    d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) + ' ' +
    d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
  )
}

const cardTitle: CSSProperties = {
  fontSize: 'var(--k-text-title)', color: 'var(--k-fg)',
  fontWeight: 'var(--k-emphasis-weight)' as CSSProperties['fontWeight'],
  textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'],
}

// How to restart depends on who runs the daemon: the app (Settings → Daemon has a button)
// or the launchd agent (no in-app button; the status here refreshes on its own afterwards).
const RESTART_HOW = 'Settings → Daemon, or `launchctl kickstart -k gui/$(id -u)/com.2brn.daemon` if it runs at login'

const LAN_NOTICE: Record<LanStatus, string> = {
  'unknown': '',
  'off': 'Phone access is off. Turn on "Phone access over Wi-Fi" in Settings → Network, then restart the daemon so your phone can connect.',
  'restart-on': `Phone access is turned on but not active yet. Restart the daemon (${RESTART_HOW}) so your phone can connect.`,
  'restart-off': `Phone access was turned off. Restart the daemon (${RESTART_HOW}) to stop listening on your network.`,
  'no-address': 'No LAN address found — connect this computer to Wi-Fi or Ethernet so your phone can reach it.',
  'ready': '',
}

// Shown in the pairing card when no scannable QR can be offered.
const QR_FALLBACK: Record<LanStatus, string> = {
  'unknown': 'Checking whether your phone can reach this computer…',
  'off': 'Turn on phone access (see above) to show a scannable QR. You can still pair manually with the URL and token below.',
  'restart-on': 'Restart the daemon (see above) to show a scannable QR. You can still pair manually with the URL and token below.',
  'restart-off': 'Phone access is off. Turn it back on in Settings → Network to show a scannable QR.',
  'no-address': 'Connect this computer to a network to show a scannable QR.',
  'ready': '',
}

// Unified Devices ("Connect a device") — one component for both skins.
export default function Devices() {
  const {
    devices, isLoading, lanUrl, lanStatus,
    name, setName, addDevice, created, pairingUrl, dismissCreated,
    revoke, createMut, revokeMut,
  } = useDevices()

  const subtitle = isLoading ? undefined : devices.length === 0
    ? 'No devices paired yet'
    : `${devices.length} paired ${devices.length === 1 ? 'device' : 'devices'}`

  return (
    <Page max={640}>
      <PageHeader title="Connect a device" subtitle={subtitle} />

      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--k-space-md)' }}>
        {LAN_NOTICE[lanStatus] && <Notice>{LAN_NOTICE[lanStatus]}</Notice>}

        <Card>
          {created ? (
            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 'var(--k-space-md)', textAlign: 'center' }}>
              <div style={cardTitle}>Scan this in the 2brn app</div>
              <div style={{ fontSize: 'var(--k-text-meta)', color: 'var(--k-dim)', textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'] }}>
                {created.name} · Connect a device → Scan QR. This code is shown once.
              </div>
              {pairingUrl ? (
                <div style={{ background: '#ffffff', padding: 14, borderRadius: 'var(--k-radius)' }}>
                  <QRCodeSVG value={pairingUrl} size={184} bgColor="#ffffff" fgColor="#000000" level="M" />
                </div>
              ) : (
                <div style={{ fontSize: 'var(--k-text-meta)', color: 'var(--k-muted)', maxWidth: 380 }}>
                  {QR_FALLBACK[lanStatus]}
                </div>
              )}
              <div style={{ width: '100%', maxWidth: 420, display: 'flex', flexDirection: 'column', gap: 'var(--k-space-sm)', textAlign: 'left' }}>
                <TokenField label="Desktop URL" value={lanUrl ?? '— no LAN address —'} />
                <TokenField label="Pairing token" value={created.token} mono />
              </div>
              <Button variant="soft" onClick={dismissCreated}>Done</Button>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--k-space-sm)' }}>
              <div style={cardTitle}>Pair a new phone</div>
              <div style={{ fontSize: 'var(--k-text-meta)', color: 'var(--k-dim)', textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'] }}>
                Each phone gets its own token, so you can revoke one without affecting the others.
              </div>
              <input
                className="k-input" value={name}
                onChange={e => setName(e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter') addDevice() }}
                placeholder="Device name (e.g. My phone)"
                style={{ width: '100%', fontSize: 'var(--k-text-sm)' }}
              />
              <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                <Button variant="soft" onClick={addDevice} disabled={createMut.isPending}>
                  <Icon name="plus" size={13} />{createMut.isPending ? 'Generating…' : 'Generate pairing code'}
                </Button>
              </div>
              {createMut.isError && (
                <div style={{ fontSize: 'var(--k-text-meta)', color: 'var(--k-danger)' }}>
                  Couldn't create a pairing code.
                </div>
              )}
            </div>
          )}
        </Card>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--k-space-sm)' }}>
          <SectionLabel>Paired devices</SectionLabel>
          {isLoading && <div style={{ fontSize: 'var(--k-text-body)', color: 'var(--k-muted)' }}>Loading…</div>}
          {!isLoading && devices.length === 0 && (
            <EmptyState dashed icon="devices">No phones paired yet.</EmptyState>
          )}
          {devices.map(d => (
            <Card key={d.id} style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 'var(--k-space-md)' }}>
              <div>
                <div style={{ fontSize: 'var(--k-text-title)', color: 'var(--k-fg)', fontWeight: 'var(--k-emphasis-weight)' as CSSProperties['fontWeight'] }}>{d.name}</div>
                <div style={{ fontSize: 'var(--k-text-meta)', color: 'var(--k-muted)', marginTop: 2, textTransform: 'var(--k-text-transform)' as CSSProperties['textTransform'] }}>
                  Added {fmtDate(d.created_at)} · last seen {fmtDate(d.last_seen_at)}
                </div>
              </div>
              <Button onClick={() => revoke(d.id)} disabled={revokeMut.isPending}>Revoke</Button>
            </Card>
          ))}
        </div>
      </div>
    </Page>
  )
}

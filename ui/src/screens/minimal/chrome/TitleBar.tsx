// Full-width 38px title bar, as in modern: the wordmark, and the window's drag
// region. On macOS the left 80px stay clear for the traffic-light buttons
// (minimal.css: .m-titlebar).

export default function TitleBar() {
  return (
    <div className="m-titlebar" style={{
      height: 38, flex: '0 0 auto', display: 'flex', alignItems: 'center',
      padding: '0 var(--space-md)', borderBottom: '1px solid var(--rule)', background: 'var(--bg)',
      position: 'relative', userSelect: 'none',
    }}>
      <span style={{ fontSize: 'var(--text-md)', fontWeight: 400, letterSpacing: 'var(--tracking-name)', color: 'var(--fg)' }}>
        2<span style={{ color: 'var(--accent)' }}>brn</span>
      </span>
    </div>
  )
}

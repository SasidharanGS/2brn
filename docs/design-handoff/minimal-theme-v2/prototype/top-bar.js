/* 2brn top bar — persistent status strip + theme control.
   left: now · top · focused%   right: theme (sun / monitor / moon).
   the live "now" dot uses the one accent (red) — a live, important cue. */
const { useState: useStateTop, useEffect: useEffectTop } = React;

const THEME_ICONS = [["light", "sun"], ["system", "monitor"], ["dark", "moon"]];

const ThemeControl = () => {
  const [mode, setMode] = useStateTop("light");
  useEffectTop(() => {
    const root = document.documentElement;
    if (mode === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", mode);
  }, [mode]);
  return (
    <div style={{ display: "inline-flex", border: "1px solid var(--rule)", padding: "2px" }}>
      {THEME_ICONS.map(([m, ic]) => {
        const active = mode === m;
        return (
          <button key={m} type="button" onClick={() => setMode(m)} title={m}
            style={{ background: active ? "var(--accent)" : "none", color: active ? "var(--bg)" : "var(--muted)", border: "none", padding: "5px 9px", cursor: "pointer", display: "flex", alignItems: "center", transition: "color 0.2s ease, background 0.2s ease" }}>
            <Icon name={ic} size={15} />
          </button>
        );
      })}
    </div>
  );
};

const StatusItem = ({ label, value, live }) => (
  <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
    <span style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", color: "var(--muted)", fontWeight: 300 }}>{label}</span>
    {live && <span style={{ width: "6px", height: "6px", borderRadius: "50%", background: "var(--accent)", flex: "0 0 auto" }} />}
    <span style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-snug)", color: "var(--fg)", fontWeight: 400 }}>{value}</span>
  </div>
);

const TopBar = () => {
  const s = window.BRN.status;
  const sep = <span style={{ width: "1px", height: "14px", background: "var(--rule)" }} />;
  return (
    <header style={{ height: "var(--topbar-h)", borderBottom: "1px solid var(--rule)", display: "flex", alignItems: "center", justifyContent: "space-between", padding: "0 var(--content-pad)", gap: "var(--space-md)", flex: "0 0 auto", overflow: "hidden" }}>
      <div className="brn-status" style={{ display: "flex", alignItems: "center", gap: "var(--space-md)", minWidth: 0, overflow: "hidden" }}>
        <StatusItem label="now" value={s.now} live />
        <span className="brn-status-extra" style={{ display: "inline-flex", alignItems: "center", gap: "var(--space-md)", minWidth: 0 }}>
          {sep}
          <StatusItem label="top" value={s.top} />
        </span>
        <span className="brn-status-extra" style={{ display: "inline-flex", alignItems: "center", gap: "var(--space-md)" }}>
          {sep}
          <StatusItem label="focused" value={`${s.focused}%`} />
        </span>
      </div>
      <ThemeControl />
    </header>
  );
};

window.TopBar = TopBar;

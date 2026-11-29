/* Home — "your second brain". hero ask box + navigate cards.
   matches the real home screen; minimal monochrome treatment. */
const { useState: useStateHome } = React;

const NavCard = ({ icon, title, sub, onClick }) => (
  <button type="button" onClick={onClick}
    onMouseEnter={(e) => (e.currentTarget.style.borderColor = "var(--accent)")}
    onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--rule)")}
    style={{ textAlign: "left", background: "none", border: "1px solid var(--rule)", padding: "var(--space-md)", cursor: "pointer", transition: "border-color 0.2s ease", display: "flex", flexDirection: "column", gap: "var(--space-sm)", fontFamily: "var(--font-sans)" }}>
    <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", color: "var(--fg)" }}>
      <Icon name={icon} size={16} />
      <span style={{ fontSize: "var(--text-md)", fontWeight: 400 }}>{title}</span>
    </div>
    <span style={{ fontSize: "var(--text-base)", color: "var(--muted)", fontWeight: 300 }}>{sub}</span>
  </button>
);

const Home = ({ onRoute }) => {
  const [q, setQ] = useStateHome("");
  const ask = () => { if (q.trim()) onRoute("chat"); };
  return (
    <div style={{ maxWidth: "760px" }}>
      <h1 style={{ margin: 0, fontSize: "var(--text-hero)", fontWeight: 400, letterSpacing: "var(--tracking-tight)", color: "var(--fg)", lineHeight: "var(--leading-tight)" }}>your second brain</h1>
      <div style={{ fontSize: "var(--text-base)", color: "var(--muted)", fontWeight: 300, letterSpacing: "var(--tracking-wide)", marginTop: "var(--space-xs)" }}>{window.BRN.today}</div>

      <form onSubmit={(e) => { e.preventDefault(); ask(); }}
        onFocusCapture={(e) => (e.currentTarget.style.borderColor = "var(--accent)")}
        onBlurCapture={(e) => (e.currentTarget.style.borderColor = "var(--rule)")}
        style={{ display: "flex", gap: 0, border: "1px solid var(--rule)", marginTop: "var(--space-lg)", transition: "border-color 0.2s ease" }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="ask anything about your past activity…"
          style={{ flex: 1, background: "none", border: "none", outline: "none", padding: "var(--space-sm) var(--space-md)", color: "var(--fg)", fontSize: "var(--text-base)", fontWeight: 300, fontFamily: "var(--font-sans)" }} />
        <button type="submit"
          onMouseEnter={(e) => (e.currentTarget.style.background = "var(--accent-strong)")}
          onMouseLeave={(e) => (e.currentTarget.style.background = "var(--accent)")}
          style={{ background: "var(--accent)", border: "none", padding: "0 var(--space-lg)", cursor: "pointer", color: "var(--bg)", transition: "background 0.2s ease", fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", fontWeight: 400, fontFamily: "var(--font-sans)" }}>ask</button>
      </form>

      <div style={{ marginTop: "var(--space-xl)" }}>
        <Label style={{ marginBottom: "var(--space-md)" }}>navigate</Label>
        <div className="brn-grid2" style={{ marginTop: "var(--space-sm)" }}>
          <NavCard icon="journal" title="journal" sub="today's narrative" onClick={() => onRoute("journal")} />
          <NavCard icon="timeline" title="timeline" sub="activity stream" onClick={() => onRoute("timeline")} />
          <NavCard icon="insights" title="insights" sub="productivity data" onClick={() => onRoute("insights")} />
          <NavCard icon="settings" title="settings" sub="configure 2brn" onClick={() => onRoute("settings")} />
        </div>
      </div>
    </div>
  );
};

window.Home = Home;

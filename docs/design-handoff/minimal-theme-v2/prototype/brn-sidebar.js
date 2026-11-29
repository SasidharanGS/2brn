/* 2brn sidebar — fixed left rail. wordmark, 9-item nav, calendar/debug,
   live capturing footer. all lowercase; active = --fg, rest = --muted. */
const { useState: useStateNav } = React;

const BRN_NAV = [
  ["home", "home"], ["chat", "chat"], ["journal", "journal"], ["blog", "blog"],
  ["timeline", "timeline"], ["insights", "insights"], ["instructions", "instructions"],
  ["plugins", "plugins"], ["settings", "settings"],
];

const NavItem = ({ id, icon, active, onClick }) => {
  const [h, setH] = useStateNav(false);
  const color = active ? "var(--accent)" : (h ? "var(--fg)" : "var(--muted)");
  return (
    <button type="button" onClick={onClick}
      onMouseEnter={() => setH(true)} onMouseLeave={() => setH(false)}
      className="brn-nav-item"
      style={{ position: "relative", display: "flex", alignItems: "center", gap: "var(--space-sm)", width: "100%", textAlign: "left", background: "none", border: "none", padding: "7px 0 7px 12px", cursor: "pointer", color, transition: "color 0.2s ease", fontSize: "var(--text-sm)", letterSpacing: "var(--tracking-wide)", fontWeight: active ? 400 : 300, fontFamily: "var(--font-sans)" }}>
      <span aria-hidden="true" style={{ position: "absolute", left: 0, top: "50%", transform: "translateY(-50%)", width: "2px", height: active ? "15px" : "0px", background: "var(--accent)", transition: "height 0.2s ease" }} />
      <Icon name={icon} size={15} strokeWidth={active ? 1.7 : 1.5} />
      <span className="brn-navlabel">{id}</span>
    </button>
  );
};

const RailButton = ({ icon, label, active, onClick }) => (
  <button type="button" onClick={onClick} className="brn-rail-btn"
    onMouseEnter={(e) => { e.currentTarget.style.color = "var(--fg)"; e.currentTarget.style.borderColor = "var(--muted)"; }}
    onMouseLeave={(e) => { e.currentTarget.style.color = active ? "var(--fg)" : "var(--muted)"; e.currentTarget.style.borderColor = active ? "var(--muted)" : "var(--rule)"; }}
    style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "7px", width: "100%", background: "none", border: "1px solid", borderColor: active ? "var(--muted)" : "var(--rule)", padding: "7px 0", cursor: "pointer", color: active ? "var(--fg)" : "var(--muted)", transition: "color 0.2s ease, border-color 0.2s ease", fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", fontWeight: 300, fontFamily: "var(--font-sans)" }}>
    <Icon name={icon} size={13} /><span className="brn-rail-label">{label}</span>
  </button>
);

const Sidebar = ({ route, onRoute, showCalendar, calendarOpen, onToggleCalendar, debugOpen, onToggleDebug }) => {
  const s = window.BRN.status;
  return (
    <aside className="brn-sidebar" style={{ position: "fixed", top: 0, left: 0, height: "100vh", width: "var(--sidebar-w)", padding: "var(--space-md) var(--space-md) var(--space-sm)", display: "flex", flexDirection: "column", boxSizing: "border-box", borderRight: "1px solid var(--rule)", overflowY: "auto" }}>
      <div className="brn-wordmark" style={{ fontSize: "var(--text-xl)", fontWeight: 400, letterSpacing: "var(--tracking-name)", color: "var(--fg)", padding: "var(--space-xs) 0 var(--space-lg)" }}>
        2<span className="brn-wm-accent" style={{ color: "var(--accent)" }}>brn</span>
      </div>

      <nav style={{ display: "flex", flexDirection: "column", gap: "5px" }}>
        {BRN_NAV.map(([id, icon]) => <NavItem key={id} id={id} icon={icon} active={route === id} onClick={() => onRoute(id)} />)}
      </nav>

      <div style={{ marginTop: "auto", display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
        {showCalendar && <RailButton icon="calendar" label="calendar" active={calendarOpen} onClick={onToggleCalendar} />}
        <RailButton icon="dot" label="debug" active={debugOpen} onClick={onToggleDebug} />
        <div style={{ display: "flex", alignItems: "center", gap: "8px", paddingTop: "var(--space-sm)", borderTop: "1px solid var(--rule)", marginTop: "var(--space-xs)" }}>
          <span style={{ width: "6px", height: "6px", borderRadius: "50%", background: "var(--accent)", flex: "0 0 auto" }} />
          <span className="brn-cap-label" style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", color: "var(--muted)", fontWeight: 300, fontFamily: "var(--font-mono, monospace)" }}>capturing · {s.capturing}</span>
        </div>
      </div>
    </aside>
  );
};

window.Sidebar = Sidebar;

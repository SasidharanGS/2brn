/* 2brn right-side panels: calendar (date scope) + debug (logs/status).
   monochrome: selected day = --fg block; future days faint; today ringed. */
const { useState: useStateCal } = React;

const CalendarPanel = ({ onClose }) => {
  const c = window.BRN.calendar;
  const [sel, setSel] = useStateCal(c.selected);
  return (
    <aside className="brn-panel" style={{ width: "var(--panel-w)", flex: "0 0 auto", borderLeft: "1px solid var(--rule)", padding: "var(--space-md)", display: "flex", flexDirection: "column", gap: "var(--space-md)", boxSizing: "border-box", overflowY: "auto" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <button type="button" style={navBtn}><Icon name="chevronL" size={15} /></button>
        <div style={{ fontSize: "var(--text-sm)", color: "var(--fg)", fontWeight: 400, letterSpacing: "var(--tracking-wide)" }}>{c.monthLabel}</div>
        <button type="button" style={navBtn}><Icon name="chevronR" size={15} /></button>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(7, 1fr)", gap: "2px" }}>
        {c.weekdays.map((w) => (
          <div key={w} style={{ fontSize: "0.58rem", letterSpacing: "var(--tracking-wide)", color: "var(--muted)", textAlign: "center", padding: "4px 0", fontWeight: 300 }}>{w}</div>
        ))}
        {c.cells.map((d, i) => {
          if (d == null) return <div key={i} />;
          const future = d > c.today;
          const selected = d === sel;
          const hasData = c.hasData[d];
          return (
            <button key={i} type="button" disabled={future} onClick={() => setSel(d)}
              style={{ aspectRatio: "1 / 1", display: "flex", alignItems: "center", justifyContent: "center", border: "none", cursor: future ? "default" : "pointer", fontSize: "var(--text-2xs)", fontFamily: "var(--font-sans)",
                background: selected ? "var(--fg)" : "none",
                color: selected ? "var(--bg)" : future ? "var(--rule)" : hasData ? "var(--fg)" : "var(--muted)",
                fontWeight: hasData && !selected ? 400 : 300,
                position: "relative" }}>
              {d}
              {hasData && !selected && <span style={{ position: "absolute", bottom: "3px", width: "3px", height: "3px", borderRadius: "50%", background: "var(--accent)" }} />}
            </button>
          );
        })}
      </div>

      <div style={{ border: "1px solid var(--rule)", padding: "var(--space-sm) var(--space-md)", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: "3px" }}>
          <Label>viewing</Label>
          <span style={{ fontSize: "var(--text-base)", color: "var(--fg)", fontWeight: 400 }}>{sel} jun 2026</span>
        </div>
        <button type="button" onClick={onClose} style={{ ...navBtn, color: "var(--muted)" }}><Icon name="close" size={14} /></button>
      </div>
    </aside>
  );
};

const navBtn = { background: "none", border: "none", padding: "4px", cursor: "pointer", color: "var(--muted)", display: "flex", alignItems: "center" };

const DebugPanel = ({ onClose }) => {
  const [tab, setTab] = useStateCal("logs");
  return (
    <aside className="brn-panel" style={{ width: "var(--panel-w)", flex: "0 0 auto", borderLeft: "1px solid var(--rule)", display: "flex", flexDirection: "column", boxSizing: "border-box" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "var(--space-sm) var(--space-md)", borderBottom: "1px solid var(--rule)" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "7px" }}>
          <span style={{ width: "6px", height: "6px", borderRadius: "50%", background: "var(--accent)" }} />
          <span style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", color: "var(--fg)", fontWeight: 400 }}>debug</span>
        </div>
        <button type="button" onClick={onClose} style={{ ...navBtn, fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)" }}>close</button>
      </div>
      <div style={{ display: "flex", gap: "var(--space-md)", padding: "var(--space-sm) var(--space-md)", borderBottom: "1px solid var(--rule)" }}>
        {["logs", "status"].map((t) => (
          <button key={t} type="button" onClick={() => setTab(t)}
            style={{ background: "none", border: "none", padding: 0, cursor: "pointer", color: tab === t ? "var(--fg)" : "var(--muted)", fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", fontWeight: 300, fontFamily: "var(--font-sans)" }}>{t}</button>
        ))}
      </div>
      <div className="brn-scroll" style={{ flex: 1, overflowY: "auto", padding: "var(--space-md)", fontFamily: "var(--font-mono, monospace)", fontSize: "0.66rem", color: "var(--muted)", lineHeight: "var(--leading-loose)" }}>
        {tab === "logs" ? (
          <>
            <div>[09:53:04] capture #42 saved</div>
            <div>[09:53:05] ocr ok · 1240 chars</div>
            <div>[09:53:07] inference → deep_work / coding</div>
            <div>[09:53:08] embedded · chroma upsert ok</div>
          </>
        ) : (
          <>
            <div>daemon · running · :7842</div>
            <div>capture · 60s · #42</div>
            <div>chroma · 38 vectors</div>
            <div>provider · ollama (local)</div>
          </>
        )}
      </div>
    </aside>
  );
};

Object.assign(window, { CalendarPanel, DebugPanel });

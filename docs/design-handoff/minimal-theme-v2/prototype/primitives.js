/* 2brn UI-kit primitives.
   Shared, self-contained building blocks for the 2brn surfaces. They lean on
   the design-system tokens (Inter 300/400, two-color palette, intensity ramp).
   State and category are encoded by INTENSITY, never by hue. */
const { useState: useStateP, useContext: useContextP, createContext: createContextP } = React;

/* ---- tweak context: density encoding + ramp contrast share globally ---- */
const BrnCtx = createContextP({ density: "blocks", numbers: "light" });
const useBrn = () => useContextP(BrnCtx);

/* ---- small typographic atoms ---- */
const Label = ({ children, as = "div", style }) => {
  const T = as;
  return <T style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-label)", color: "var(--muted)", fontWeight: 300, margin: 0, ...style }}>{children}</T>;
};

const StateLabel = ({ state, level }) => (
  <span style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", color: "var(--muted)", fontWeight: 300, whiteSpace: "nowrap" }}>
    <span style={{ width: "7px", height: "7px", background: "var(--ink-" + level + ")", flex: "0 0 auto" }} aria-hidden="true"></span>
    {state}
  </span>
);

const Pill = ({ children }) => (
  <span style={{ display: "inline-block", background: "var(--pill-bg)", color: "var(--muted)", borderRadius: "var(--radius-pill)", padding: "2px 7px", fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-snug)", fontWeight: 300, whiteSpace: "nowrap" }}>{children}</span>
);

const Stat = ({ value, label }) => {
  const { numbers } = useBrn();
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-xs)" }}>
      <div style={{ fontSize: "2.4rem", lineHeight: 1, fontWeight: numbers === "regular" ? 400 : 300, color: "var(--fg)", letterSpacing: "var(--tracking-tight)" }}>{value}</div>
      <Label>{label}</Label>
    </div>
  );
};

/* ---- the density encoder: one set of levels, three visual directions ---- */
const Spark = ({ levels, height = 46, gap = 4, labels }) => {
  const { density } = useBrn();
  const n = levels.length;
  return (
    <div style={{ width: "100%" }}>
      <div style={{ display: "grid", gridTemplateColumns: `repeat(${n}, 1fr)`, gap: `${gap}px`, alignItems: "end", height: `${height}px` }}>
        {levels.map((lv, i) => {
          if (density === "bars") {
            const h = lv === 0 ? 3 : 12 + (lv / 4) * (height - 12);
            return <div key={i} title={labels ? labels[i] : undefined} style={{ height: `${h}px`, background: lv === 0 ? "var(--ink-0)" : "var(--ink-4)", alignSelf: "end" }} />;
          }
          if (density === "dots") {
            const d = lv === 0 ? 4 : 6 + (lv / 4) * 16;
            return (
              <div key={i} title={labels ? labels[i] : undefined} style={{ height: `${height}px`, display: "flex", alignItems: "center", justifyContent: "center" }}>
                <span style={{ width: `${d}px`, height: `${d}px`, borderRadius: "50%", background: lv === 0 ? "var(--ink-0)" : "var(--ink-" + lv + ")" }} />
              </div>
            );
          }
          // blocks (default) — contribution-graph cells
          return <div key={i} title={labels ? labels[i] : undefined} style={{ height: `${height}px`, background: "var(--ink-" + lv + ")" }} />;
        })}
      </div>
      {labels && (
        <div style={{ display: "grid", gridTemplateColumns: `repeat(${n}, 1fr)`, gap: `${gap}px`, marginTop: "var(--space-xs)" }}>
          {labels.map((l, i) => (
            <div key={i} style={{ fontSize: "0.55rem", letterSpacing: "var(--tracking-wide)", color: "var(--muted)", textAlign: "center", fontWeight: 300 }}>{i % 2 === 0 ? l : ""}</div>
          ))}
        </div>
      )}
    </div>
  );
};

/* ---- horizontal proportion bar (analytics) ---- */
const Bar = ({ label, value, max, suffix }) => {
  const pct = Math.max(2, Math.round((value / max) * 100));
  return (
    <div style={{ display: "grid", gridTemplateColumns: "120px 1fr auto", gap: "var(--space-md)", alignItems: "center" }}>
      <div style={{ fontSize: "var(--text-base)", color: "var(--fg)", fontWeight: 300 }}>{label}</div>
      <div style={{ height: "10px", background: "var(--ink-0)" }}>
        <div style={{ width: `${pct}%`, height: "100%", background: "var(--accent)" }} />
      </div>
      <div style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", color: "var(--muted)", fontWeight: 300, whiteSpace: "nowrap" }}>{suffix}</div>
    </div>
  );
};

/* ---- heat grid cell (week view) ---- */
const HeatCell = ({ level }) => (
  <div title={`level ${level}`} style={{ aspectRatio: "1 / 1", background: "var(--ink-" + level + ")" }} />
);

/* ---- bordered card + outlined "panel" cards (insights, home nav) ---- */
const Card = ({ label, children, style, action }) => (
  <section style={{ border: "1px solid var(--rule)", padding: "var(--space-md)", display: "flex", flexDirection: "column", gap: "var(--space-md)", ...style }}>
    {(label || action) && (
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "var(--space-sm)" }}>
        {label && <Label>{label}</Label>}
        {action}
      </div>
    )}
    {children}
  </section>
);

/* ---- monochrome donut via conic-gradient + bg hole ---- */
const Donut = ({ segments, size = 160 }) => {
  let acc = 0;
  const stops = segments.map((s) => {
    const from = acc; acc += s.pct;
    return `var(--ink-${s.level}) ${from}% ${acc}%`;
  }).join(", ");
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: "var(--space-md)" }}>
      <div style={{ width: size, height: size, borderRadius: "50%", background: `conic-gradient(${stops})`, position: "relative" }}>
        <div style={{ position: "absolute", inset: "26%", borderRadius: "50%", background: "var(--bg)" }} />
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-sm) var(--space-md)", justifyContent: "center" }}>
        {segments.map((s) => <StateLabel key={s.name} state={`${s.name} ${s.pct}%`} level={s.level} />)}
      </div>
    </div>
  );
};

/* ---- segmented control (day/week/month, theme) ---- */
const Segmented = ({ value, options, onChange }) => (
  <div style={{ display: "inline-flex", border: "1px solid var(--rule)", padding: "2px" }}>
    {options.map((o) => {
      const active = o === value;
      return (
        <button key={o} type="button" onClick={() => onChange && onChange(o)}
          style={{ background: active ? "var(--accent)" : "none", color: active ? "var(--bg)" : "var(--muted)", border: "none", padding: "4px 12px", cursor: "pointer", fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", fontWeight: active ? 400 : 300, fontFamily: "var(--font-sans)", transition: "color 0.2s ease, background 0.2s ease" }}>
          {o}
        </button>
      );
    })}
  </div>
);

/* ---- empty state (instructions, plugins, chat) ---- */
const EmptyState = ({ icon, title, children, dashed }) => (
  <div style={{ border: dashed ? "1px dashed var(--rule)" : "none", padding: "var(--space-xl) var(--space-lg)", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: "var(--space-md)", textAlign: "center", minHeight: "320px" }}>
    {icon && <span style={{ color: "var(--muted)", opacity: 0.6 }}>{icon}</span>}
    {title && <div style={{ fontSize: "var(--text-lg)", color: "var(--fg)", fontWeight: 300 }}>{title}</div>}
    {children && <div style={{ fontSize: "var(--text-base)", color: "var(--muted)", fontWeight: 300, lineHeight: "var(--leading-normal)", maxWidth: "440px" }}>{children}</div>}
  </div>
);

/* ---- a quiet bordered button (edit, regenerate, +add) ---- */
const GhostButton = ({ children, onClick, accent }) => (
  <button type="button" onClick={onClick}
    onMouseEnter={(e) => { e.currentTarget.style.borderColor = accent ? "var(--accent)" : "var(--fg)"; e.currentTarget.style.color = accent ? "var(--accent)" : "var(--fg)"; }}
    onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--rule)"; e.currentTarget.style.color = "var(--muted)"; }}
    style={{ background: "none", border: "1px solid var(--rule)", padding: "6px 12px", cursor: "pointer", color: "var(--muted)", transition: "color 0.2s ease, border-color 0.2s ease", fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", fontWeight: 300, fontFamily: "var(--font-sans)", display: "inline-flex", alignItems: "center", gap: "6px" }}>
    {children}
  </button>
);

/* ---- form atoms (settings) — borderless, bottom-rule, lowercase ---- */
const Field = ({ label, hint, children }) => (
  <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-xs)" }}>
    <Label as="label">{label}</Label>
    {children}
    {hint && <div style={{ fontSize: "var(--text-2xs)", color: "var(--muted)", fontWeight: 300, letterSpacing: "var(--tracking-wide)", lineHeight: "var(--leading-snug)" }}>{hint}</div>}
  </div>
);

const lineInput = { background: "none", border: "none", borderBottom: "1px solid var(--rule)", padding: "6px 0", color: "var(--fg)", fontSize: "var(--text-base)", fontWeight: 300, fontFamily: "var(--font-sans)", outline: "none", width: "100%" };

const TextField = ({ value, onChange, type = "text", placeholder }) => {
  const [v, setV] = useStateP(value || "");
  return <input type={type} value={v} placeholder={placeholder} onChange={(e) => { setV(e.target.value); onChange && onChange(e.target.value); }} style={lineInput} />;
};

const SelectField = ({ value, options, onChange }) => {
  const [v, setV] = useStateP(value);
  return (
    <select value={v} onChange={(e) => { setV(e.target.value); onChange && onChange(e.target.value); }} style={{ ...lineInput, cursor: "pointer", appearance: "none", borderRadius: 0 }}>
      {options.map((o) => <option key={o} value={o}>{o}</option>)}
    </select>
  );
};

const Switch = ({ value, onToggle }) => {
  const [on, setOn] = useStateP(!!value);
  const toggle = () => { const n = !on; setOn(n); onToggle && onToggle(n); };
  return (
    <button type="button" onClick={toggle} aria-pressed={on}
      style={{ width: "34px", height: "18px", borderRadius: "9px", border: "1px solid", borderColor: on ? "var(--accent)" : "var(--rule)", background: on ? "var(--accent)" : "var(--bg)", position: "relative", cursor: "pointer", transition: "background 0.2s ease, border-color 0.2s ease", flex: "0 0 auto", padding: 0 }}>
      <span style={{ position: "absolute", top: "2px", left: on ? "17px" : "2px", width: "12px", height: "12px", borderRadius: "50%", background: on ? "var(--bg)" : "var(--fg)", transition: "left 0.2s ease" }} />
    </button>
  );
};

Object.assign(window, { BrnCtx, useBrn, Label, StateLabel, Pill, Stat, Spark, Bar, HeatCell, Card, Donut, Segmented, EmptyState, GhostButton, Field, TextField, SelectField, Switch });

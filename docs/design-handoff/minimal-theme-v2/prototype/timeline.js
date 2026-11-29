/* Timeline — searchable activity feed with a clickable hour rail.
   The rail (left) draws one line per hour; click scrolls the feed to that hour,
   hover reveals the time. state is encoded by intensity, category is neutral. */
const { useState: useStateTl, useRef: useRefTl, useEffect: useEffectTl } = React;

const fmtHour = (h) => {
  const ap = h < 12 ? "am" : "pm";
  let hh = h % 12; if (hh === 0) hh = 12;
  return `${String(hh).padStart(2, "0")}:00 ${ap}`;
};

const FilterPill = ({ label, active, dot, level, onClick }) => (
  <button type="button" onClick={onClick}
    onMouseEnter={(e) => { if (!active) { e.currentTarget.style.color = "var(--fg)"; e.currentTarget.style.borderColor = "var(--muted)"; } }}
    onMouseLeave={(e) => { if (!active) { e.currentTarget.style.color = "var(--muted)"; e.currentTarget.style.borderColor = "var(--rule)"; } }}
    style={{ display: "inline-flex", alignItems: "center", gap: "6px", background: active ? "var(--fg)" : "none", color: active ? "var(--bg)" : "var(--muted)", border: "1px solid", borderColor: active ? "var(--fg)" : "var(--rule)", borderRadius: "var(--radius-pill)", padding: "3px 10px", cursor: "pointer", fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-snug)", fontWeight: 300, fontFamily: "var(--font-sans)", transition: "color 0.2s ease, border-color 0.2s ease" }}>
    {dot && <span style={{ width: "6px", height: "6px", flex: "0 0 auto", background: active ? "var(--bg)" : `var(--ink-${level})` }} />}
    {label}
  </button>
);

/* one clickable hour line in the rail */
const HourTick = ({ hour, has, level, count, isActive, isHover, onClick, onEnter, onLeave }) => {
  const lit = isActive || isHover;
  const lineColor = lit ? "var(--accent)" : (has ? `var(--ink-${level})` : "var(--rule)");
  const lineW = isHover ? 44 : (has ? Math.min(16 + count * 6, 34) : 12);
  return (
    <button type="button" onClick={onClick} onMouseEnter={onEnter} onMouseLeave={onLeave}
      title={fmtHour(hour)}
      style={{ display: "flex", alignItems: "center", gap: "10px", height: "26px", width: "100%", background: "none", border: "none", padding: 0, cursor: "pointer" }}>
      <span aria-hidden="true" style={{ height: lit ? "2px" : (has ? "2px" : "1px"), width: `${lineW}px`, background: lineColor, flex: "0 0 auto", transition: "width 0.18s ease, background 0.18s ease, height 0.18s ease" }} />
      <span style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", color: isActive ? "var(--fg)" : "var(--muted)", opacity: lit ? 1 : 0, transition: "opacity 0.18s ease", whiteSpace: "nowrap", fontFamily: "var(--font-mono, monospace)", pointerEvents: "none" }}>{fmtHour(hour)}</span>
    </button>
  );
};

const ActivityRow = ({ a }) => {
  const lvl = window.BRN.stateLevel(a.state);
  return (
    <div style={{ display: "grid", gridTemplateColumns: "68px 12px 1fr auto", gap: "var(--space-md)", alignItems: "center", borderTop: "1px solid var(--rule)", padding: "var(--space-sm) 0" }}>
      <div style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-snug)", color: "var(--muted)", fontWeight: 300, whiteSpace: "nowrap", fontFamily: "var(--font-mono, monospace)" }}>{a.time} <span style={{ opacity: 0.7 }}>{a.ampm}</span></div>
      <span style={{ width: "8px", height: "8px", borderRadius: "50%", background: `var(--ink-${lvl})`, justifySelf: "center" }} />
      <div style={{ fontSize: "var(--text-md)", color: "var(--fg)", fontWeight: 400 }}>{a.title}</div>
      <div style={{ display: "flex", gap: "var(--space-xs)", alignItems: "center" }}>
        <Pill>{a.category}</Pill>
        <span style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-snug)", color: "var(--muted)", fontWeight: 300 }}>
          <span style={{ width: "6px", height: "6px", background: `var(--ink-${lvl})` }} />{a.state}
        </span>
      </div>
    </div>
  );
};

const Timeline = () => {
  const B = window.BRN;
  const [cat, setCat] = useStateTl(null);
  const [st, setSt] = useStateTl(null);
  const [q, setQ] = useStateTl("");
  const [activeHour, setActiveHour] = useStateTl(null);
  const [hoverHour, setHoverHour] = useStateTl(null);

  const scrollRef = useRefTl(null);
  const hourRefs = useRefTl({});

  const ql = q.trim().toLowerCase();
  const filtered = B.activities.filter((a) =>
    (!cat || a.category === cat) &&
    (!st || a.state === st) &&
    (!ql || a.title.toLowerCase().includes(ql) || a.category.toLowerCase().includes(ql))
  );

  // group by hour
  const byHour = {};
  filtered.forEach((a) => { (byHour[a.h] = byHour[a.h] || []).push(a); });
  const activeHours = Object.keys(byHour).map(Number).sort((x, y) => x - y);
  const railHours = [];
  if (activeHours.length) {
    for (let h = activeHours[0]; h <= activeHours[activeHours.length - 1]; h++) railHours.push(h);
  }
  const hourLevel = (h) => (byHour[h] ? Math.max(...byHour[h].map((a) => B.stateLevel(a.state))) : 0);

  const goToHour = (h) => {
    let target = h;
    if (!byHour[h]) {
      const after = activeHours.filter((x) => x >= h);
      target = after.length ? after[0] : activeHours[activeHours.length - 1];
    }
    const el = hourRefs.current[target];
    const sc = scrollRef.current;
    if (el && sc) sc.scrollTo({ top: el.offsetTop - 8, behavior: "smooth" });
    setActiveHour(target);
  };

  // scroll-spy: highlight the hour currently at the top of the feed
  useEffectTl(() => {
    const sc = scrollRef.current;
    if (!sc) return;
    const onScroll = () => {
      let cur = activeHours[0];
      for (const h of activeHours) {
        const el = hourRefs.current[h];
        if (el && el.offsetTop - 20 <= sc.scrollTop) cur = h;
      }
      setActiveHour(cur != null ? cur : null);
    };
    onScroll();
    sc.addEventListener("scroll", onScroll, { passive: true });
    return () => sc.removeEventListener("scroll", onScroll);
  }, [filtered.length, cat, st, ql]);

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <PageHeader title="timeline" subtitle={`${B.activities.length} activities · ${B.viewing.label}`} />

      <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-md)", marginBottom: "var(--space-lg)", flex: "0 0 auto" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", border: "1px solid var(--rule)", padding: "var(--space-sm) var(--space-md)" }}>
          <span style={{ color: "var(--muted)" }}><Icon name="search" size={15} /></span>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="search activities…"
            style={{ flex: 1, background: "none", border: "none", outline: "none", color: "var(--fg)", fontSize: "var(--text-base)", fontWeight: 300, fontFamily: "var(--font-sans)" }} />
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "var(--space-sm) var(--space-md)", alignItems: "center" }}>
          <Label>category</Label>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-xs)" }}>
            {B.CATEGORIES.map((c) => <FilterPill key={c} label={c} active={cat === c} onClick={() => setCat(cat === c ? null : c)} />)}
          </div>
          <Label>state</Label>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-xs)" }}>
            {B.STATES.map((s) => <FilterPill key={s} label={s} dot level={B.stateLevel(s)} active={st === s} onClick={() => setSt(st === s ? null : s)} />)}
          </div>
        </div>
      </div>

      {railHours.length === 0 ? (
        <div style={{ flex: 1, minHeight: 0 }}>
          <EmptyState icon={<Icon name="timeline" size={30} strokeWidth={1.2} />} title="no activities match these filters">
            clear the category, state, or search filters to see your full day.
          </EmptyState>
        </div>
      ) : (
        <div style={{ flex: 1, minHeight: 0, display: "flex", gap: "var(--space-lg)" }}>
          {/* clickable hour rail */}
          <div style={{ flex: "0 0 auto", paddingTop: "var(--space-sm)", display: "flex", flexDirection: "column", gap: "2px", borderRight: "1px solid var(--rule)", paddingRight: "var(--space-md)" }}>
            {railHours.map((h) => (
              <HourTick key={h} hour={h} has={!!byHour[h]} level={hourLevel(h)} count={byHour[h] ? byHour[h].length : 0}
                isActive={activeHour === h} isHover={hoverHour === h}
                onClick={() => goToHour(h)} onEnter={() => setHoverHour(h)} onLeave={() => setHoverHour(null)} />
            ))}
          </div>

          {/* scrollable feed grouped by hour */}
          <div ref={scrollRef} className="brn-scroll" style={{ flex: 1, minHeight: 0, overflowY: "auto", paddingRight: "var(--space-sm)" }}>
            {activeHours.map((h) => (
              <section key={h} ref={(el) => { hourRefs.current[h] = el; }} style={{ marginBottom: "var(--space-md)" }}>
                <div style={{ position: "sticky", top: 0, background: "var(--bg)", zIndex: 1, display: "flex", alignItems: "center", gap: "var(--space-sm)", padding: "var(--space-xs) 0" }}>
                  <span style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-label)", color: activeHour === h ? "var(--accent)" : "var(--muted)", fontWeight: 300, fontFamily: "var(--font-mono, monospace)", transition: "color 0.2s ease" }}>{fmtHour(h)}</span>
                  <span style={{ flex: 1, height: "1px", background: "var(--rule)" }} />
                </div>
                {byHour[h].map((a, i) => <ActivityRow key={i} a={a} />)}
              </section>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};

window.Timeline = Timeline;

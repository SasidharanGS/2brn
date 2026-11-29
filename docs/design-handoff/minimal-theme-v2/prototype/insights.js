/* Insights — monochrome analytics. day/week/month toggle, time-by-category bars,
   productivity-split donut, top apps, hour-of-day heatmap, vs-average, recurring. */
const { useState: useStateIns } = React;

const Insights = () => {
  const B = window.BRN;
  const I = B.insights;
  const { density } = useBrn();
  const [range, setRange] = useStateIns("day");
  const maxCat = Math.max(...I.byCategory.map((c) => c.pct));
  const maxApp = Math.max(...I.topApps.map((a) => a.pct));

  return (
    <div>
      <PageHeader title="insights" right={<Segmented value={range} options={["day", "week", "month"]} onChange={setRange} />} />

      <div className="brn-grid2">
        {/* time by category — vertical bars */}
        <Card label="time by category">
          <div style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "var(--space-md)", height: "200px" }}>
            <div style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", fontSize: "0.58rem", color: "var(--muted)", textAlign: "right", fontWeight: 300, paddingBottom: "18px" }}>
              <span>66.7%</span><span>40%</span><span>20%</span><span>0%</span>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: `repeat(${I.byCategory.length}, 1fr)`, gap: "var(--space-md)", alignItems: "end" }}>
              {I.byCategory.map((c, i) => (
                <div key={c.name} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: "6px", height: "100%", justifyContent: "flex-end" }}>
                  <div style={{ width: "22px", height: `${Math.max(4, (c.pct / 66.7) * 160)}px`, background: i === 0 ? "var(--ink-4)" : "var(--ink-2)" }} />
                  <span style={{ fontSize: "0.58rem", color: "var(--muted)", fontWeight: 300, letterSpacing: "var(--tracking-snug)" }}>{c.name}</span>
                </div>
              ))}
            </div>
          </div>
        </Card>

        {/* productivity split — donut */}
        <Card label="productivity split">
          <div style={{ display: "flex", justifyContent: "center", paddingTop: "var(--space-sm)" }}>
            <Donut segments={I.split} size={150} />
          </div>
        </Card>
      </div>

      <Card label="top apps" style={{ marginTop: "var(--space-sm)" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
          {I.topApps.map((a, i) => (
            <div key={a.name} style={{ display: "grid", gridTemplateColumns: "150px 1fr auto", gap: "var(--space-md)", alignItems: "center" }}>
              <span style={{ fontSize: "var(--text-base)", color: "var(--fg)", fontWeight: 300 }}>{a.name}</span>
              <div style={{ height: "8px", background: "var(--ink-0)" }}>
                <div style={{ width: `${(a.pct / maxApp) * 100}%`, height: "100%", background: i === 0 ? "var(--ink-4)" : "var(--ink-3)" }} />
              </div>
              <span style={{ fontSize: "var(--text-2xs)", color: "var(--muted)", fontWeight: 300, letterSpacing: "var(--tracking-snug)" }}>{a.pct}%</span>
            </div>
          ))}
        </div>
      </Card>

      <Card label="hour-of-day activity" style={{ marginTop: "var(--space-sm)" }}>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(24, 1fr)", gap: "3px", alignItems: density === "blocks" ? "stretch" : "end", height: "60px" }}>
          {I.hours.map((lv, i) => {
            if (density === "blocks") return <div key={i} title={`${i}:00`} style={{ background: lv === 0 ? "var(--ink-0)" : `var(--ink-${lv})` }} />;
            if (density === "dots") {
              const d = lv === 0 ? 4 : 5 + (lv / 4) * 13;
              return <div key={i} title={`${i}:00`} style={{ height: "60px", display: "flex", alignItems: "center", justifyContent: "center" }}><span style={{ width: `${d}px`, height: `${d}px`, borderRadius: "50%", background: lv === 0 ? "var(--ink-0)" : `var(--ink-${lv})` }} /></div>;
            }
            return <div key={i} title={`${i}:00`} style={{ height: lv === 0 ? "4px" : `${12 + (lv / 4) * 44}px`, background: lv === 0 ? "var(--ink-0)" : `var(--ink-${lv})` }} />;
          })}
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(8, 1fr)", marginTop: "var(--space-xs)" }}>
          {["00","03","06","09","12","15","18","21"].map((h) => <span key={h} style={{ fontSize: "0.55rem", color: "var(--muted)", fontWeight: 300, letterSpacing: "var(--tracking-snug)" }}>{h}</span>)}
        </div>
      </Card>

      <div className="brn-grid2" style={{ marginTop: "var(--space-sm)" }}>
        <Card label="vs 7-day average">
          <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
            {I.vsAverage.map((v) => (
              <div key={v.label} style={{ display: "grid", gridTemplateColumns: "1fr auto auto", gap: "var(--space-md)", alignItems: "baseline" }}>
                <span style={{ fontSize: "var(--text-base)", color: "var(--fg)", fontWeight: 300 }}>{v.label}</span>
                <span style={{ fontSize: "var(--text-base)", color: "var(--fg)", fontWeight: 400 }}>{v.today}</span>
                <span style={{ fontSize: "var(--text-2xs)", color: v.delta < 0 ? "var(--accent)" : "var(--muted)", fontWeight: 400, letterSpacing: "var(--tracking-snug)", whiteSpace: "nowrap" }}>{v.delta > 0 ? "+" : ""}{v.delta}% · avg {v.avg}</span>
              </div>
            ))}
          </div>
        </Card>

        <Card label="recurring activities">
          <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
            {I.recurring.map((r) => (
              <div key={r.title} style={{ display: "grid", gridTemplateColumns: "1fr auto", gap: "var(--space-md)", alignItems: "baseline" }}>
                <span style={{ fontSize: "var(--text-base)", color: "var(--fg)", fontWeight: 300 }}>{r.title}</span>
                <span style={{ fontSize: "var(--text-2xs)", color: "var(--muted)", fontWeight: 300, letterSpacing: "var(--tracking-snug)", whiteSpace: "nowrap" }}>×{r.count}</span>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </div>
  );
};

window.Insights = Insights;

/* 2brn screen scaffolding — page header (title + subtitle + right action)
   and the content max-width wrapper used across surfaces. */
const PageHeader = ({ title, subtitle, right }) => (
  <header style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: "var(--space-md)", flexWrap: "wrap", marginBottom: "var(--space-lg)" }}>
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-xs)" }}>
      <h1 style={{ margin: 0, fontSize: "var(--text-display)", fontWeight: 400, letterSpacing: "var(--tracking-tight)", color: "var(--fg)", lineHeight: "var(--leading-tight)" }}>{title}</h1>
      {subtitle && <div style={{ fontSize: "var(--text-base)", color: "var(--muted)", fontWeight: 300, letterSpacing: "var(--tracking-wide)" }}>{subtitle}</div>}
    </div>
    {right && <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>{right}</div>}
  </header>
);

const Block = ({ label, children, style }) => (
  <section style={{ borderTop: "1px solid var(--rule)", paddingTop: "var(--space-md)", display: "flex", flexDirection: "column", gap: "var(--space-md)", ...style }}>
    {label && <Label>{label}</Label>}
    {children}
  </section>
);

Object.assign(window, { PageHeader, Block });

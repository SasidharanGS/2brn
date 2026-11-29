/* Plugins — two-pane: left list (empty) + right empty state.
   MCP servers that extend 2brn with natural-language rules. */
const Plugins = () => (
  <div style={{ display: "grid", gridTemplateColumns: "240px 1fr", gap: 0, height: "100%", margin: "calc(-1 * var(--space-lg))" }}>
    <div style={{ borderRight: "1px solid var(--rule)", padding: "var(--space-lg) var(--space-md)" }}>
      <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: "var(--space-sm)" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-xs)" }}>
          <h1 style={{ margin: 0, fontSize: "var(--text-xl)", fontWeight: 400, letterSpacing: "var(--tracking-tight)", color: "var(--fg)" }}>plugins</h1>
          <span style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", color: "var(--muted)", fontWeight: 300 }}>no plugins</span>
        </div>
        <GhostButton accent><Icon name="plus" size={13} />add</GhostButton>
      </div>
      <p style={{ marginTop: "var(--space-xl)", fontSize: "var(--text-base)", color: "var(--muted)", fontWeight: 300, lineHeight: "var(--leading-normal)" }}>
        no plugins yet. add an mcp server to give 2brn new abilities.
      </p>
    </div>

    <div style={{ padding: "var(--space-lg)", display: "flex", alignItems: "center", justifyContent: "center" }}>
      <EmptyState icon={<Icon name="plugins" size={34} strokeWidth={1.2} />} title="plugins extend 2brn with mcp servers">
        add a model context protocol server (joplin, notion, slack, anything) and write natural-language rules that fire when events happen — like “when my journal is generated, save it to joplin”.
      </EmptyState>
    </div>
  </div>
);

window.Plugins = Plugins;

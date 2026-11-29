/* Instructions — natural-language rules that customise 2brn. empty by default. */
const Instructions = () => (
  <div>
    <PageHeader title="instructions" subtitle="no instructions yet"
      right={<GhostButton accent><Icon name="plus" size={13} />new instruction</GhostButton>} />
    <EmptyState dashed icon={<Icon name="instructions" size={30} strokeWidth={1.2} />}
      title={null}>
      <div style={{ color: "var(--fg)", marginBottom: "var(--space-md)" }}>no instructions yet. add one to customise how 2brn works.</div>
      <div style={{ fontFamily: "var(--font-mono, monospace)", fontSize: "0.7rem", color: "var(--muted)", lineHeight: "var(--leading-loose)" }}>
        examples: “when microsoft edge tab is 'opencode', classify app as opencode” or “write friday journal entries in yoda voice”
      </div>
    </EmptyState>
  </div>
);

window.Instructions = Instructions;

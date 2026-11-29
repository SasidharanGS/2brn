/* Journal + Blog — AI-generated documents. shared shell: title, "daily at HH:MM"
   + edit, a bordered reading card, and edit / regenerate actions. */
const GeneratedDoc = ({ title, schedule, children }) => (
  <div>
    <PageHeader title={title} right={
      <>
        <span style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wide)", color: "var(--muted)", fontWeight: 300 }}>daily at <span style={{ color: "var(--fg)", fontWeight: 400 }}>{schedule}</span></span>
        <GhostButton><Icon name="edit" size={13} />edit</GhostButton>
      </>
    } />
    <article style={{ border: "1px solid var(--rule)", padding: "var(--space-lg)", maxWidth: "760px" }}>
      {children}
      <div style={{ borderTop: "1px solid var(--rule)", marginTop: "var(--space-lg)", paddingTop: "var(--space-md)", display: "flex", gap: "var(--space-sm)" }}>
        <GhostButton><Icon name="edit" size={13} />edit</GhostButton>
        <GhostButton><Icon name="refresh" size={13} />regenerate</GhostButton>
      </div>
    </article>
  </div>
);

const Journal = () => {
  const j = window.BRN.journal;
  const list = (items) => items.map((t, i) => (
    <div key={i} style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "var(--space-sm)", marginBottom: "var(--space-sm)" }}>
      <span style={{ color: "var(--muted)" }}>—</span>
      <span style={{ fontSize: "var(--text-base)", color: "var(--fg)", fontWeight: 300, lineHeight: "var(--leading-normal)" }}>{t}</span>
    </div>
  ));
  return (
    <GeneratedDoc title="journal" schedule={j.schedule}>
      <div style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-wider)", color: "var(--muted)", fontWeight: 300, marginBottom: "var(--space-md)" }}>journal — {j.date}</div>
      {j.paragraphs.map((p, i) => (
        <p key={i} style={{ margin: "0 0 var(--space-lg)", fontSize: "var(--text-lg)", color: "var(--fg)", fontWeight: 300, lineHeight: "var(--leading-loose)" }}>{p}</p>
      ))}
      <Label style={{ marginBottom: "var(--space-sm)" }}>highlights</Label>
      <div style={{ marginBottom: "var(--space-lg)" }}>{list(j.highlights)}</div>
      <Label style={{ marginBottom: "var(--space-sm)" }}>tomorrow</Label>
      <div>{list(j.tomorrow)}</div>
    </GeneratedDoc>
  );
};

const Blog = () => {
  const b = window.BRN.blog;
  return (
    <GeneratedDoc title="blog" schedule={b.schedule}>
      <h2 style={{ margin: "0 0 var(--space-lg)", fontSize: "var(--text-xl)", color: "var(--fg)", fontWeight: 400, letterSpacing: "var(--tracking-tight)", lineHeight: "var(--leading-tight)" }}>{b.title}</h2>
      {b.sections.map((s, i) => (
        <div key={i} style={{ marginBottom: "var(--space-lg)" }}>
          {s.h && <Label style={{ marginBottom: "var(--space-sm)" }}>{s.h}</Label>}
          <p style={{ margin: 0, fontSize: "var(--text-lg)", color: "var(--fg)", fontWeight: 300, lineHeight: "var(--leading-loose)" }}>{s.p}</p>
        </div>
      ))}
    </GeneratedDoc>
  );
};

Object.assign(window, { Journal, Blog });

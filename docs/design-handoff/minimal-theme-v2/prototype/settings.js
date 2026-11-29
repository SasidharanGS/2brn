/* Settings — configure the AI provider, capture cadence, storage. local-first;
   the api key lives in the os keychain, never on disk. */
const Settings = () => (
  <div style={{ maxWidth: "var(--measure)", margin: "0 auto" }}>
    <PageHeader title="settings" subtitle="~/.2brn/config.json" />

    <Card label="chat provider" style={{ marginBottom: "var(--space-sm)" }}>
      <p style={{ margin: 0, fontSize: "var(--text-base)", color: "var(--muted)", lineHeight: "var(--leading-normal)" }}>
        the llm used for activity inference, journal generation, and chat. any openai-compatible endpoint works.
      </p>
      <Field label="provider"><SelectField value="ollama (local)" options={["ollama (local)", "openai", "lm studio (local)", "groq", "anthropic", "custom gateway"]} /></Field>
      <Field label="base url"><TextField value="http://localhost:11434/v1" /></Field>
      <Field label="model"><TextField value="llama3.1:8b" /></Field>
      <Field label="api key" hint="stored in the os keychain — never written to disk."><TextField type="password" value="not required for local" /></Field>
    </Card>

    <Card label="embed provider" style={{ marginBottom: "var(--space-sm)" }}>
      <Field label="format" hint="openai_compatible covers most providers; custom is for gateways with a non-standard response shape.">
        <SelectField value="openai_compatible" options={["openai_compatible", "custom"]} />
      </Field>
      <Field label="model"><TextField value="nomic-embed-text" /></Field>
    </Card>

    <Card label="capture" style={{ marginBottom: "var(--space-sm)" }}>
      <Field label="capture interval" hint="seconds between screenshots."><TextField type="number" value="60" /></Field>
      <Field label="purge after" hint="auto-delete screenshots older than this many months."><TextField type="number" value="12" /></Field>
      <SettingRow label="encrypt screenshots at rest" hint="aes-256-gcm. on by default." defaultOn={true} />
      <SettingRow label="pause capture" hint="stop taking screenshots without quitting." defaultOn={false} />
    </Card>

    <Card label="integrations">
      <SettingRow label="joplin sync" hint="embed your notes into the same semantic index as screen activity." defaultOn={true} />
    </Card>
  </div>
);

const SettingRow = ({ label, hint, defaultOn }) => (
  <div style={{ display: "grid", gridTemplateColumns: "1fr auto", gap: "var(--space-md)", alignItems: "start" }}>
    <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
      <div style={{ fontSize: "var(--text-base)", color: "var(--fg)", fontWeight: 300 }}>{label}</div>
      {hint && <div style={{ fontSize: "var(--text-2xs)", color: "var(--muted)", fontWeight: 300, letterSpacing: "var(--tracking-wide)", lineHeight: "var(--leading-snug)" }}>{hint}</div>}
    </div>
    <Switch value={defaultOn} />
  </div>
);

window.Settings = Settings;

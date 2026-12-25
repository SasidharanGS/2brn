import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { queryKeys } from '../../api/queryKeys'
import type { AppSettings } from '../../api/types'
import { Field, Section, Select } from '../../ui-kit'
import { fmtBytes } from '../../utils/bytes'

const PERIODS = [1, 2, 3, 6, 12, 24, 36]
const months = (n: number) => (n === 1 ? '1 month' : `${n} months`)

// Settings → Storage: what 2brn's data takes up, and how long it's kept.
export default function StorageSection({ settings }: { settings: AppSettings }) {
  const qc = useQueryClient()
  const { data: used } = useQuery({ queryKey: queryKeys.storage(), queryFn: api.getStorage })
  const save = useMutation({
    mutationFn: api.updateSettings,
    onSettled: () => qc.invalidateQueries({ queryKey: queryKeys.settings() }),
  })
  const { purge_months } = settings
  const screenshot_months = Math.min(settings.screenshot_months, purge_months)

  const options = (current: number, longest = Infinity) =>
    [...new Set([...PERIODS.filter(n => n <= longest), current])].sort((a, b) => a - b)
      .map(n => ({ value: String(n), label: months(n) }))

  function change(key: 'screenshot_months' | 'purge_months', what: string, current: number, value: number) {
    const shorter = value < current
    if (shorter && !window.confirm(`Delete ${what} older than ${months(value)}? They go in the next daily clean-up, and can't be brought back.`)) return
    save.mutate({ [key]: value })
  }

  return (
    <Section title="Storage">
      <p className="k-field-hint" style={{ marginTop: 0 }}>
        {used
          ? `Screenshots ${fmtBytes(used.screenshots)} · Database ${fmtBytes(used.database)} · Backups and logs ${fmtBytes(used.other)}`
          : 'Measuring…'}
      </p>
      <Field label="Keep screenshots for" hint="They take most of the space. Your timeline, search and chat keep working without them.">
        <Select aria-label="Keep screenshots for" value={String(screenshot_months)} options={options(screenshot_months, purge_months)} disabled={save.isPending}
          onChange={e => change('screenshot_months', 'screenshots', screenshot_months, Number(e.target.value))} />
      </Field>
      <Field label="Keep activity for" hint="Your timeline, insights and what chat can search. Journals, blog posts and chats are kept until you delete them.">
        <Select aria-label="Keep activity for" value={String(purge_months)} options={options(purge_months)} disabled={save.isPending}
          onChange={e => change('purge_months', 'activity and screenshots', purge_months, Number(e.target.value))} />
      </Field>
      {save.isError && <p className="k-field-hint" style={{ marginTop: 0, color: 'var(--k-danger)' }}>Couldn’t save that. Check that 2brn is running and try again.</p>}
    </Section>
  )
}

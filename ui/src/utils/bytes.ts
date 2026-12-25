/** 8148808313 → "8.1 GB". Decimal units, like Finder. */
export function fmtBytes(bytes: number): string {
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let value = bytes
  let i = 0
  while (value >= 999.5 && i < units.length - 1) { value /= 1000; i++ }
  return `${value < 10 && i > 0 ? value.toFixed(1) : Math.round(value)} ${units[i]}`
}

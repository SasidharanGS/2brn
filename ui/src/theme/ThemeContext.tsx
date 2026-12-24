import { createContext, useContext, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { THEMES, type Theme } from '../themes'

// Two separate choices, kept in localStorage and set as attributes on <html>. CSS does the
// rest: data-theme picks the file in themes/, and data-mode the light or dark side of its
// light-dark() colours, where "system" follows the OS (index.css).

export type ThemeMode = 'light' | 'system' | 'dark'

interface Look { theme: Theme; mode: ThemeMode }

const THEME_KEY = '2brn-skin'
const MODE_KEY = '2brn-theme-mode'
const MODES: readonly ThemeMode[] = ['light', 'system', 'dark']

function read<T extends string>(key: string, valid: readonly T[], fallback: T): T {
  try {
    return valid.find(v => v === localStorage.getItem(key)) ?? fallback
  } catch {
    return fallback
  }
}

function apply({ theme, mode }: Look) {
  document.documentElement.dataset.theme = theme
  document.documentElement.dataset.mode = mode
  // The window's own colour, behind the page: seen at launch and while resizing.
  void window.electronAPI.setWindowColor(getComputedStyle(document.body).backgroundColor)
}

interface ThemeContextValue extends Look {
  setTheme: (theme: Theme) => void
  setMode: (mode: ThemeMode) => void
}

const ThemeContext = createContext<ThemeContextValue | null>(null)

export function ThemeProvider({ children }: { children: ReactNode }) {
  // Applied here, not in an effect, so the first frame already has its theme.
  const [look, setLook] = useState<Look>(() => {
    const saved = { theme: read(THEME_KEY, THEMES.map(t => t.id), THEMES[0].id), mode: read(MODE_KEY, MODES, 'system') }
    apply(saved)
    return saved
  })
  const value = useMemo(() => {
    const change = (next: Look) => {
      try {
        localStorage.setItem(THEME_KEY, next.theme)
        localStorage.setItem(MODE_KEY, next.mode)
      } catch {}
      apply(next)
      setLook(next)
    }
    return { ...look, setTheme: (theme: Theme) => change({ ...look, theme }), setMode: (mode: ThemeMode) => change({ ...look, mode }) }
  }, [look])
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext)
  if (!ctx) throw new Error('useTheme must be used inside <ThemeProvider>')
  return ctx
}

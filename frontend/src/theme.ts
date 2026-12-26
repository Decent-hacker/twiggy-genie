export type Theme = 'system' | 'light' | 'dark'

const KEY = 'twiggy.theme'
const next: Record<Theme, Theme> = { system: 'light', light: 'dark', dark: 'system' }

export function savedTheme(): Theme {
  try {
    const saved = localStorage.getItem(KEY)
    return saved === 'light' || saved === 'dark' ? saved : 'system'
  } catch { return 'system' }
}

/** Without the attribute the page follows the system, so nothing flashes on load. */
export function applyTheme(theme: Theme) {
  const root = document.documentElement
  if (theme === 'system') delete root.dataset.theme
  else root.dataset.theme = theme
}

export function changeTheme(theme: Theme): Theme {
  const chosen = next[theme]
  try { localStorage.setItem(KEY, chosen) } catch { /* Storage may be blocked. */ }
  applyTheme(chosen)
  return chosen
}

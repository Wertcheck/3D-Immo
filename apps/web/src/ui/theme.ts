export type Theme = 'system' | 'light' | 'dark'
const KEY = 'immo.theme'
const system = matchMedia('(prefers-color-scheme: dark)')

export function getTheme(): Theme {
  try {
    const saved = localStorage.getItem(KEY)
    return saved === 'light' || saved === 'dark' ? saved : 'system'
  } catch {
    return 'system'
  }
}
/** Das Wurzelelement trägt immer die wirksame Darstellung; so stehen die Farben nur einmal im CSS. */
const show = (theme: Theme) => { document.documentElement.dataset.theme = theme === 'system' ? (system.matches ? 'dark' : 'light') : theme }

export function setTheme(theme: Theme) {
  try {
    localStorage.setItem(KEY, theme)
  } catch { /* ohne Speicher gilt die Wahl nur jetzt */ }
  show(theme)
}
export function startTheme() {
  show(getTheme())
  system.addEventListener('change', () => show(getTheme()))
}

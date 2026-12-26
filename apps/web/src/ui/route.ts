import { useSyncExternalStore } from 'react'

const subscribe = (f: () => void) => {
  addEventListener('hashchange', f)
  return () => removeEventListener('hashchange', f)
}
/** Adressen stehen im Fragment, damit Freigabe-Token nie in Serverprotokollen landen. */
export function useRoute(): string[] {
  const hash = useSyncExternalStore(subscribe, () => location.hash, () => '')
  return hash.replace(/^#\/?/, '').split('/').filter(Boolean)
}
/** Ändert die Adresse, ohne einen Schritt im Verlauf des Browsers anzulegen. */
export const rewrite = (path: string) => {
  history.replaceState(null, '', `#${path}`)
  // meldet der Browser selbst nicht; sonst gälte die nächste Anzeige als Seitenwechsel
  dispatchEvent(new Event('hashchange'))
}
export const go = (path: string) => void (location.hash = path)

import { auth } from '../auth/session'

/** Änderungen je Gebäude oder Variante nacheinander speichern; läuft über Seitenwechsel hinweg weiter. */
const lines = new Map<string, Promise<boolean>>()
let open = 0

/** Zählt eine speichernde Arbeit mit, damit Abmelden und Schliessen davor warnen. */
export function tracked<T>(work: Promise<T>): Promise<T> {
  open++
  return work.finally(() => open--)
}
/** Reiht eine speichernde Arbeit hinter alle früheren desselben Objekts ein. Scheitern heisst werfen oder `false` liefern. */
export function inLine<T>(key: string, job: () => Promise<T>): Promise<T> {
  const before = settled(key)
  const next = tracked(before.then(() => {
    // nach dem Abmelden darf nichts Wartendes mehr laufen
    auth.ended.throwIfAborted()
    return job()
  }))
  const quiet = next.then(async (done) => (await before) && done !== false, () => false)
  lines.set(key, quiet)
  void quiet.then(() => lines.get(key) === quiet && lines.delete(key))
  return next
}
/** Wartet, bis alles bisher Eingereihte gespeichert oder gescheitert ist; liefert, ob alles gelang. */
export const settled = (key: string): Promise<boolean> => lines.get(key) ?? Promise.resolve(true)
export const allSettled = async () => (await Promise.all(lines.values())).every(Boolean)
/** Bevor etwas den gespeicherten Stand weitergibt: Scheitert eine Änderung noch, entstünde es unbemerkt ohne sie. */
export async function allSaved(what: string) {
  if (!await allSettled()) throw new Error(`Die letzte Änderung wurde nicht gespeichert. ${what} Bitte prüfen Sie den Stand und versuchen Sie es noch einmal.`)
}
export const unsaved = () => open > 0 && !auth.ended.aborted

/** Der Browser fragt nach, bevor ein Fenster mit ungespeicherten Änderungen schliesst. */
export const guardClosing = () => addEventListener('beforeunload', (e) => { if (unsaved()) e.preventDefault() })

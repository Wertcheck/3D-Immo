import provider from '#login'
import type { Session } from './types'

let current: Session | null = null
let pending: Promise<Session | null> | null = null
let leaving = false
/** Zählt An- und Abmeldungen; eine ältere Erneuerung gilt danach nicht mehr. */
let turn = 0
/** Ein Seitenaufruf gehört höchstens einer Person. Wer danach kommt, bekommt einen neuen. */
let person: string | null = null
const ending = new AbortController()
const listeners = new Set<() => void>()

function set(session: Session | null) {
  current = session
  person ??= session?.person ?? null
  listeners.forEach((f) => f())
}
/** Bricht laufende Anfragen ab, sperrt weitere und lädt neu: Von der bisherigen Person bleibt nichts im Speicher. */
function end() {
  turn++
  ending.abort()
  set(null)
  location.reload()
}

export const auth = {
  kind: provider.kind,
  get: () => current,
  /** Abgebrochen, sobald dieser Seitenaufruf keine Anfragen mehr stellen darf. */
  ended: ending.signal,
  subscribe: (f: () => void) => {
    listeners.add(f)
    return () => void listeners.delete(f)
  },
  signIn: async (name: string) => {
    const session = await provider.signIn(name)
    turn++
    // vorher war hier schon jemand angemeldet, dessen Sitzung ablief
    if (person !== null) end()
    else set(session)
  },
  /** Scheitert ohne Verbindung und bleibt dann angemeldet: Der Server hätte die Sitzung sonst noch. */
  signOut: async () => {
    leaving = true
    try {
      // sonst könnte der Anbieter die Sitzung nach dem Abmelden noch einmal ausstellen
      await pending?.catch(() => null)
      await provider.signOut()
    } finally { leaving = false }
    history.replaceState(null, '', '#/')
    end()
  },
  /** Gleichzeitige Aufrufer teilen sich eine Erneuerung. */
  refresh: (): Promise<Session | null> => {
    if (leaving || ending.signal.aborted) return Promise.resolve(null)
    const mine = turn
    return (pending ??= provider.refresh().then((session) => {
      if (mine !== turn) return null
      // in einem anderen Tab hat sich jemand anderes angemeldet
      if (session && person !== null && session.person !== person) return (end(), null)
      set(session)
      return session
    }).finally(() => (pending = null)))
  },
  token: async () => {
    if (current && current.expiresAt - Date.now() < 30_000) await auth.refresh()
    ending.signal.throwIfAborted()
    return current?.token ?? null
  },
}

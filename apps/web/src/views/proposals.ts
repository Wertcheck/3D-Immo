import { useEffect, useState } from 'react'
import { api, type Asset } from '../api/client'
import { useFeedback } from '../ui/kit'
import { go } from '../ui/route'

let known: Promise<boolean> | undefined

/** Bietet der Server die Erkennung an? Bis zur Antwort und bei Fehlern: nein. */
export function useProposals(): boolean {
  const [on, setOn] = useState(false)
  useEffect(() => {
    let gone = false
    known ??= api.features().then((f) => f.floorplanProposals === true)
    known.then((v) => !gone && setOn(v), () => (known = undefined))
    return () => void (gone = true)
  }, [])
  return on
}

export const canDetect = (a: Asset) => a.kind === 'floorplan' && a.status === 'ready' && a.info !== null
export const detectPath = (a: Asset) => `/p/${a.projectId}/erkennen/${a.id}`

/** Startet die Erkennung und öffnet ihre Ansicht; null, wenn der Server sie nicht anbietet. */
export function useDetect(): ((a: Asset) => void) | null {
  const { fail } = useFeedback()
  return useProposals() ? (a) => void api.analyze(a.id).then(() => go(detectPath(a)), fail) : null
}

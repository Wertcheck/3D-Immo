import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, type Variant, type VariantState } from '../api/client'
import type { InteriorOp } from '../api/interior'
import { UserError } from '../model/draft'
import { errorText, useFeedback } from '../ui/kit'
import { inLine, settled } from '../ui/saving'
import { difference, posed } from './design'

/** Schritte, die erst entstehen, wenn alle früheren gespeichert sind: Schnelle Eingaben bauen so aufeinander auf. */
export type Plan = InteriorOp[] | ((now: VariantState) => InteriorOp[])

export interface Nudge { x: number; y: number; turn: number }

export interface Designing {
  state: VariantState
  busy: boolean
  /** Erste mögliche Alternative gewinnt; meldet Ablehnungen verständlich. */
  apply: (...alternatives: Plan[]) => Promise<boolean>
  accept: (ops: InteriorOp[]) => Promise<boolean>
  /** Kleine Schritte an einem Objekt; was noch wartet, geht als eine Änderung zum Server, Rückgängig nimmt trotzdem jeden einzeln zurück. */
  nudge: (id: string, by: Nudge, plan: (by: Nudge) => Plan) => void
  /** Holt einen früheren Stand aus dem Verlauf des Servers. */
  restore: (revision: number) => Promise<boolean>
  undo: () => void
  redo: () => void
  canUndo: boolean
  canRedo: boolean
}

export function useVariant(id: string, buildingRevision: string) {
  const { ask, fail } = useFeedback()
  const [state, setState] = useState<VariantState | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(0)
  const [steps, setSteps] = useState({ past: 0, future: 0 })
  const trail = useRef<{ past: Variant[]; future: Variant[] }>({ past: [], future: [] })
  /** Die letzte Änderung stammt nicht aus dieser Sitzung; nur der Server kann sie zurücknehmen. */
  const [older, setOlder] = useState(false)
  const now = useRef<VariantState | null>(null)
  const waiting = useRef<{ id: string; steps: Nudge[] } | null>(null)
  /** Selbst berechnete Zwischenstände: Der Server hat sie nie gesehen und kann sie ablehnen. */
  const between = useRef(new WeakSet<Variant>())
  const here = useRef(true)
  useEffect(() => ((here.current = true), () => void (here.current = false)), [])
  const put = (s: VariantState) => ((now.current = s), setState(s))
  const keep = (past: Variant[], future: Variant[]) => {
    trail.current = { past: past.slice(-50), future }
    setOlder(false)
    setSteps({ past: past.length, future: future.length })
  }

  const load = useCallback(async () => {
    try {
      const next = await api.variant(id)
      const known = now.current?.variant.revision ?? next.variant.revision
      if (next.variant.revision < known) return
      // Jemand anderes war dazwischen: Zurücknehmen würde auch dessen Änderungen treffen
      const fresh = !now.current || next.variant.revision > known
      if (fresh) (keep([], []), setOlder(next.variant.revision > 0))
      put(next)
      setError(null)
    } catch (e) { setError(e) }
  }, [id])
  useEffect(() => void settled(id).then(load), [id, load, buildingRevision])

  /** Führt eine Änderung aus, sobald sie an der Reihe ist; liefert den Stand davor oder null, wenn sie scheitert. */
  const step = useCallback((work: (current: VariantState) => Promise<VariantState>, then: (before: Variant) => void) => {
    waiting.current = null
    setBusy((n) => n + 1)
    return inLine(id, async () => {
      try {
        const before = now.current!
        const next = await work(before)
        put(next)
        if (next !== before) then(before.variant)
        return true
      } catch (e) {
        if (e instanceof ApiError && e.status === 403 && e.detail.includes('Kontingent') && now.current!.variant.revision > 500) fail(new UserError('Diese Variante hat zu viele frühere Stände und lässt sich nicht mehr ändern. Bitte kopieren Sie sie und machen Sie mit der Kopie weiter.'))
        else if (here.current) fail(e)
        else fail(new UserError(`Eine Änderung an der Variante „${now.current?.variant.name}“ wurde nicht gespeichert. ${errorText(e)}`), true)
        if (here.current && e instanceof ApiError && e.status !== 422) await load()
        return false
      } finally {
        setBusy((n) => n - 1)
      }
    })
  }, [id, fail, load])

  const run = (alternatives: Plan[], assistant = false, steps: () => Variant[] = () => []) => {
    let rebased = false
    return step(async (current) => {
      for (const [i, plan] of alternatives.entries()) {
        const ops = typeof plan === 'function' ? plan(current) : plan
        if (!ops.length) return current
        rebased = ops.some((o) => o.type === 'RebaseVariant')
        try {
          return await api.furnish(id, current.variant.revision, ops, assistant)
        } catch (e) {
          if (!(e instanceof ApiError && e.extra.code === 'no_space') || i === alternatives.length - 1) throw e
        }
      }
      return current
      // ein Wechsel des Grundrisses lässt sich nicht zurücknehmen
    }, (before) => (rebased ? keep([], []) : keep([...trail.current.past, before, ...steps()], [])))
  }
  const jump = (direction: 'past' | 'future') => step(async (current) => {
    for (;;) {
      const target = trail.current[direction].at(-1)
      if (!target) return current
      const ops = difference(current.variant, target)
      try {
        return ops.length ? await api.furnish(id, current.variant.revision, ops) : { ...current }
      } catch (e) {
        // ein unmöglicher Zwischenstand wird übersprungen
        if (!(e instanceof ApiError && e.status === 422 && between.current.has(target))) throw e
        trail.current[direction].pop()
      }
    }
  }, (before) => {
    const { past, future } = trail.current
    if (direction === 'past') keep(past.slice(0, -1), [...future, before])
    else keep([...past, before], future.slice(0, -1))
  })
  const undoOlder = async () => {
    if (await ask({
      title: 'Frühere Änderung zurücknehmen?', action: 'Zurücknehmen',
      text: 'Die letzte Änderung stammt aus einem früheren Besuch oder von jemand anderem. War sie selbst ein Rückgängig, kommt das Zurückgenommene wieder. Weiter zurück geht es unter „Frühere Stände“.',
    })) void step((current) => api.undoVariant(id, current.variant.revision), (before) => keep([], [before]))
  }
  const nudge: Designing['nudge'] = (object, by, plan) => {
    if (waiting.current?.id === object) return void waiting.current.steps.push(by)
    const mine = { id: object, steps: [by] }
    let passed: Variant[] = []
    void run([(current) => {
      if (waiting.current === mine) waiting.current = null
      const sums = mine.steps.map((_, i) => mine.steps.slice(0, i + 1).reduce((a, b) => ({ x: a.x + b.x, y: a.y + b.y, turn: a.turn + b.turn })))
      const at = sums.map((sum) => { const p = plan(sum); return typeof p === 'function' ? p(current) : p })
      passed = at.slice(0, -1).filter((ops) => ops.length).map((ops) => posed(current.variant, ops))
      passed.forEach((v) => between.current.add(v))
      return at.at(-1)!
    }], false, () => passed)
    waiting.current = mine
  }
  const data: Designing | null = state && {
    state, busy: busy > 0, apply: (...a) => run(a), accept: (ops) => run([ops], true), nudge,
    restore: (revision) => step((current) => api.restoreVariant(id, current.variant.revision, revision), (before) => keep([...trail.current.past, before], [])),
    undo: () => void (older ? undoOlder() : jump('past')), redo: () => void jump('future'), canUndo: steps.past > 0 || older, canRedo: steps.future > 0,
  }
  return { data, error, reload: () => void load() }
}

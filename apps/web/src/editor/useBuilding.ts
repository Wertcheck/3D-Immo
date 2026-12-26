import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, ApiError, type BuildingState } from '../api/client'
import { applyAll, Draft, UserError } from '../model/draft'
import { uncheckedText } from '../model/labels'
import type { Building, Level, ModelOp } from '../model/types'
import { errorText, useFeedback } from '../ui/kit'
import { inLine, settled } from '../ui/saving'

export interface Editing {
  state: BuildingState
  /** Angezeigter Stand: Serverstand plus noch laufende Änderungen. */
  model: Building
  saving: boolean
  /** Sofort sichtbar, wird nacheinander gespeichert. */
  edit: (ops: ModelOp[]) => Promise<boolean>
  /** Baut die Operationen auf der Etage zusammen und führt sie aus. */
  change: (levelId: string, work: (draft: Draft) => void) => Promise<boolean>
  undo: () => void
  redo: () => void
  canUndo: boolean
  canRedo: boolean
}

const REASONS: [RegExp, string][] = [
  [/hängt Bestätigtes/, 'Daran hängt etwas, das Sie bestätigt oder selbst eingetragen haben. Löschen Sie das zuerst im Grundriss.'],
  [/über der Teilungsstelle/, 'Hier sitzt schon eine Öffnung. Bitte die Wand daneben anschließen.'],
  [/Teilungsstelle/, 'An dieser Stelle lässt sich die Wand nicht teilen.'],
  [/über die Wandlänge/, 'Eine Tür oder ein Fenster passt dann nicht mehr in die Wand.'],
  [/über die Wandhöhe/, 'Die Öffnung wäre höher als die Wand.'],
  [/Öffnung überlappt/, 'Zwei Öffnungen würden sich überschneiden.'],
  [/Raum überlappt|nicht einfach|Umlauf|nicht auf der Wandachse|geschlossen|Loch/, 'Dabei würden sich Räume überschneiden oder nicht mehr schließen.'],
  [/Wand ohne Länge/, 'Die Wand hätte keine Länge mehr.'],
  [/Geometrie erfüllt|Referenzmass/, 'Das Maß weicht mehr als 1 cm von der Zeichnung ab.'],
  [/Bezüge nicht auflösbar/, 'Zwischen diesen beiden Stellen lässt sich kein Maß eintragen.'],
  [/Ohne Massstab/, 'Legen Sie zuerst den Maßstab der Etage fest.'],
  [/veraltet|nicht offen/, 'Der Vorschlag passt nicht mehr zum aktuellen Stand.'],
  [/Etagen der Treppe/, 'Eine Treppe führt noch zu dieser Etage. Löschen Sie zuerst die Treppe.'],
  [/Treppen anderer Etagen/, 'Eine Treppe aus einer anderen Etage führt hierher. Bitte zuerst die Treppe löschen.'],
  [/Umriss/, 'Die Fläche ist keine einfache Form.'],
]
function modelError(error: unknown): unknown {
  if (!(error instanceof ApiError) || error.status !== 422) return error
  const text = `${error.detail} ${(error.extra.violations ?? []).join(' ')}`
  const found = REASONS.find(([pattern]) => pattern.test(text))
  return new UserError(found ? `${found[1]} Die Änderung wurde nicht übernommen.` : 'Diese Änderung ist nicht möglich und wurde nicht übernommen.')
}
const breaksMeasure = (error: unknown) =>
  error instanceof ApiError && error.status === 422 &&
  /Bestätigtes Mass|invariant=7/.test(`${error.detail} ${(error.extra.violations ?? []).join(' ')}`)

export function useBuilding(id: string) {
  const { ask, fail } = useFeedback()
  const [state, setState] = useState<BuildingState | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [pending, setPending] = useState<ModelOp[][]>([])
  const [steps, setSteps] = useState({ undo: 0, redo: 0 })
  const server = useRef<BuildingState | null>(null)
  const waiting = useRef<ModelOp[][]>([])
  /** Revisionen, deren Inhalt vor bzw. nach dem aktuellen liegt; `at` ist die, deren Inhalt gerade gilt.
   *  `older`: `past[0]` nimmt eine Änderung zurück, die nicht in diesem Fenster entstand. */
  const trail = useRef<{ past: string[]; at: string; future: string[]; older: boolean }>({ past: [], at: '', future: [], older: false })
  const here = useRef(true)
  useEffect(() => ((here.current = true), () => void (here.current = false)), [])

  const accept = useCallback((next: BuildingState) => {
    server.current = next
    setState(next)
    setSteps({ undo: trail.current.past.length, redo: trail.current.future.length })
  }, [])
  const load = useCallback(async () => {
    try {
      const next = await api.building(id)
      trail.current = { past: [], at: next.revision, future: [], older: false }
      accept(next)
      setError(null)
      const { parentId } = await api.revision(id, next.revision).catch(() => ({ parentId: null }))
      if (parentId && trail.current.at === next.revision && !trail.current.past.length) {
        trail.current = { ...trail.current, past: [parentId], older: true }
        setSteps({ undo: 1, redo: 0 })
      }
    } catch (e) {
      setError(e)
    }
  }, [id, accept])
  // Änderungen aus einem früheren Besuch dieser Seite können noch unterwegs sein
  useEffect(() => void settled(id).then(load), [id, load])

  const settle = (batches: ModelOp[][]) => (waiting.current = batches, setPending(batches))
  const broken = useCallback(async (e: unknown) => {
    const more = waiting.current.length - 1
    settle([])
    const text = errorText(modelError(e)) + (more > 0 ? ` ${more === 1 ? 'Eine weitere Änderung' : `${more} weitere Änderungen`} danach wurde${more === 1 ? '' : 'n'} ebenfalls verworfen.` : '')
    if (!here.current) return fail(new UserError(`Eine Änderung an „${server.current?.name}“ wurde nicht gespeichert. ${text}`), true)
    fail(new UserError(text))
    if (e instanceof ApiError && e.status !== 422) await load()
  }, [fail, load])

  const edit = useCallback((ops: ModelOp[]): Promise<boolean> => {
    if (!ops.length) return Promise.resolve(true)
    if (ops.length > 100) {
      fail(new UserError('Das sind zu viele Änderungen auf einmal. Bitte in kleineren Schritten vorgehen.'))
      return Promise.resolve(false)
    }
    settle([...waiting.current, ops])
    return inLine(id, async () => {
      // eine vorher gescheiterte Änderung verwirft alle, die darauf aufbauen
      if (!waiting.current.includes(ops)) return false
      const run = (list: ModelOp[]) => api.operate(id, server.current!.revision, list)
      try {
        let next: Awaited<ReturnType<typeof run>>
        try {
          next = await run(ops)
        } catch (e) {
          if (!breaksMeasure(e)) throw e
          const go = await ask({
            title: 'Bestätigtes Maß ändern?', stays: true, action: 'Trotzdem ändern',
            text: 'Die Änderung widerspricht einem bestätigten Maß. Es gilt danach als überholt.',
          })
          if (!go) return (settle([]), false)
          next = await run(ops.map((o) => ({ ...o, confirmSupersede: true })))
        }
        const t = trail.current
        trail.current = { ...t, past: [...t.past, t.at], at: next.revision, future: [] }
        accept(next)
        settle(waiting.current.filter((o) => o !== ops))
        // nach dem Kalibrieren; leer heisst nicht, dass alles geprüft wäre, und wird deshalb nicht erwähnt
        if (next.uncheckedDeletions?.length) fail(new UserError(`Bitte „${next.name}“ durchsehen: Es ließ sich nicht sicher prüfen, ${uncheckedText(next.uncheckedDeletions)}. Die Hinweise dazu finden Sie oben über das Warnzeichen.`), true)
        return true
      } catch (e) {
        await broken(e)
        return false
      }
    })
  }, [id, ask, fail, accept, broken])

  const jump = useCallback((direction: 'undo' | 'redo') => void inLine(id, async () => {
    const t = trail.current
    const target = direction === 'undo' ? t.past.at(-1) : t.future.at(-1)
    if (!target) return
    if (direction === 'undo' && t.older && t.past.length === 1 && !await ask({
      title: 'Frühere Änderung zurücknehmen?', action: 'Zurücknehmen',
      text: 'Die letzte Änderung stammt nicht aus diesem Fenster. Vielleicht hat sie jemand anderes gemacht oder Sie selbst bei einem früheren Besuch.',
    })) return
    try {
      const next = await api.restore(id, server.current!.revision, target)
      trail.current = direction === 'undo'
        ? { ...t, past: t.past.slice(0, -1), at: target, future: [...t.future, t.at] }
        : { ...t, past: [...t.past, t.at], at: target, future: t.future.slice(0, -1) }
      if (!trail.current.past.length) {
        // weiter zurück als diese Sitzung: Vorgänger beim Server erfragen
        const { parentId } = await api.revision(id, target).catch(() => ({ parentId: null }))
        if (parentId) trail.current = { ...trail.current, past: [parentId], older: true }
      }
      accept(next)
    } catch (e) {
      await broken(e)
      return false
    }
  }), [id, ask, accept, broken])

  const model = useMemo(() => state && pending.reduce(applyAll, state.model), [state, pending])
  const latest = useRef(model)
  latest.current = model
  const change = useCallback((levelId: string, build: (draft: Draft) => void) => {
    // mehrere Schritte im selben Moment bauen aufeinander auf
    const base = server.current && waiting.current.reduce(applyAll, server.current.model)
    const level = (base ?? latest.current)?.levels.find((l: Level) => l.id === levelId)
    if (!level) return Promise.resolve(false)
    const draft = new Draft(level)
    try {
      build(draft)
    } catch (e) {
      fail(e)
      return Promise.resolve(false)
    }
    return edit(draft.ops)
  }, [edit, fail])

  const editing: Editing | null = state && model && {
    state, model, saving: pending.length > 0, edit, change,
    undo: () => jump('undo'), redo: () => jump('redo'), canUndo: steps.undo > 0, canRedo: steps.redo > 0,
  }
  return { data: editing, error, reload: () => void load() }
}

import { useState, type ReactNode } from 'react'
import { removal } from '../model/dependents'
import { bounds } from '../model/geometry'
import { centimetres, FIELD, FIXED, itemName, METHOD, namesOf, OPENING, typeName, WALL } from '../model/labels'
import { standing } from '../model/provenance'
import type { Conflict, Item, Level, Sourced } from '../model/types'
import { Button, Dialog, Empty, Notice } from '../ui/kit'
import { LevelPlan } from './LevelPlan'
import type { Editing } from './useBuilding'

const WORDS: Record<string, string> = { ...WALL, ...OPENING, ...FIXED, center: 'mittig', left: 'links', right: 'rechts' }
const LENGTHS = ['thickness', 'height', 'width', 'offset', 'sill_height', 'base_height', 'value', 'elevation', 'default_height']

const camel = (field: string) => field.replace(/_(\w)/g, (_, c: string) => c.toUpperCase())
function show(field: string | null, s: Sourced<unknown> | null): string {
  if (!s) return 'keine Angabe'
  const v = s.value
  if (typeof v === 'number') return field && LENGTHS.includes(field.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`)) ? centimetres(v) : String(v)
  if (typeof v === 'string') return WORDS[v] ?? v
  if (v && typeof v === 'object' && 'x' in v) return 'andere Lage'
  return 'andere Form'
}
const quality = (s: Sourced<unknown> | null) => s && `${METHOD[s.provenance.method]}, ${standing(s)}`

/** Widersprüche zwischen Bestand und automatischen Vorschlägen; entscheiden kann nur ein Mensch. */
export function Conflicts({ editing, conflicts, hints, close }: { editing: Editing; conflicts: Conflict[]; hints?: ReactNode; close: () => void }) {
  const [busy, setBusy] = useState<string | null>(null)
  const nameOf = (c: Conflict) => {
    const found = editing.model.levels.flatMap((l): (Item | Level)[] => [l, ...l.walls, ...l.openings, ...l.spaces, ...l.fixedElements]).find((i) => i.id === c.elementId) ?? c.proposedElement ?? c.existingElement
    return found ? itemName(found) : typeName(c.elementType)
  }
  const resolve = async (c: Conflict, choice: 'keep_existing' | 'take_proposed') => {
    setBusy(c.id)
    await editing.edit([{ op: 'ResolveConflict', conflictId: c.id, choice }])
    setBusy(null)
  }
  return (
    <Dialog title={hints ? 'Widersprüche und Hinweise' : 'Widersprüche klären'} onClose={close} wide>
      {!conflicts.length ? !hints && <Empty icon="check" title="Alles geklärt" /> : (
        <>
          <Notice>Eine automatische Erkennung ist zu einem anderen Ergebnis gekommen. Nichts wird ohne Ihre Entscheidung geändert.</Notice>
          <ul className="conflicts">
            {conflicts.map((c) => {
              if (c.kind === 'existence' && c.existingElement && !c.proposedElement && c.deletionId) return <Returned key={c.id} c={c} name={nameOf(c)} level={editing.model.levels.find((l) => l.id === c.levelId)} busy={busy === c.id} resolve={(choice) => resolve(c, choice)} />
              const creating = c.kind === 'existence' && c.proposedElement
              return (
                <li key={c.id}>
                  <h3>{nameOf(c)}{c.field && `: ${FIELD[c.field] ?? FIELD[camel(c.field)] ?? c.field}`}</h3>
                  {c.kind === 'value' ? (
                    <dl className="versus">
                      <div><dt>Bisher</dt><dd>{show(c.field, c.existing)}</dd><small>{quality(c.existing)}</small></div>
                      <div><dt>Vorschlag</dt><dd>{show(c.field, c.proposed)}</dd><small>{quality(c.proposed)}</small></div>
                    </dl>
                  ) : <p>{creating
                    ? c.deletionId ? 'Wurde wieder erkannt, obwohl Sie es gelöscht haben.' : 'Soll neu hinzukommen, passt aber nicht zum Bestand.'
                    : 'Wurde nicht mehr erkannt und soll entfernt werden.'}</p>}
                  <div className="row">
                    <Button busy={busy === c.id} onClick={() => resolve(c, 'keep_existing')}>{c.kind === 'value' ? 'Bisherigen Wert behalten' : creating ? 'Nicht hinzufügen' : 'Behalten'}</Button>
                    <Button busy={busy === c.id} onClick={() => resolve(c, 'take_proposed')}>{c.kind === 'value' ? 'Vorschlag übernehmen' : creating ? 'Hinzufügen' : 'Entfernen'}</Button>
                  </div>
                </li>
              )
            })}
          </ul>
        </>
      )}
      {hints}
    </Dialog>
  )
}

/** Nach dem Kalibrieren als früher Gelöschtes erkannt: "take_proposed" heisst hier "bleibt gelöscht". */
function Returned({ c, name, level, busy, resolve }: { c: Conflict; name: string; level: Level | undefined; busy: boolean; resolve: (choice: 'keep_existing' | 'take_proposed') => void }) {
  const there = level && [...level.nodes, ...level.walls, ...level.openings, ...level.spaces, ...level.slabs, ...level.stairs, ...level.fixedElements, ...level.materials].some((i) => i.id === c.elementId)
  if (!there) return (
    <li><h3>{name}</h3><p>Das ist inzwischen nicht mehr im Grundriss. Soll es gelöscht bleiben, auch wenn eine Erkennung es wieder findet?</p>
      <div className="row"><Button busy={busy} onClick={() => resolve('take_proposed')}>Gelöscht lassen</Button><Button busy={busy} onClick={() => resolve('keep_existing')}>Nicht festlegen</Button></div></li>
  )
  const { gone, blocking, measures } = removal(level, c.elementId)
  const b = bounds(level)!
  const edge = Math.max(b.x1 - b.x0, b.y1 - b.y0) * 0.06 + 200
  return (
    <li>
      <h3>{name}</h3>
      <svg className="where" role="img" aria-label={`Lage im Grundriss: ${name}`} viewBox={`${b.x0 - edge} ${-b.y1 - edge} ${b.x1 - b.x0 + 2 * edge} ${b.y1 - b.y0 + 2 * edge}`}><g transform="scale(1 -1)"><LevelPlan level={level} selected={c.elementId} /></g></svg>
      <p>{c.certainty === 'certain' ? 'Das wurde früher gelöscht und ist wieder da.' : 'Das sieht aus wie etwas, das früher gelöscht wurde.'} Soll es gelöscht bleiben?</p>
      {blocking.length > 0 ? <Notice tone="warn">Entfernen geht noch nicht, denn daran hängt Bestätigtes oder selbst Eingetragenes: <strong>{namesOf(blocking)}</strong>. Löschen Sie das zuerst im Grundriss oder behalten Sie beides.</Notice>
        : gone.length > 0 && <p>Damit verschwindet auch: <strong>{namesOf(gone)}</strong>.</p>}
      {!blocking.length && measures.length > 0 && <p>{measures.length === 1 ? 'Ein bestätigtes Maß gilt' : `${measures.length} bestätigte Maße gelten`} danach nicht mehr.</p>}
      <div className="row">
        <Button busy={busy} disabled={blocking.length > 0} onClick={() => resolve('take_proposed')}>Gelöscht lassen</Button>
        <Button busy={busy} onClick={() => resolve('keep_existing')}>Behalten</Button>
      </div>
    </li>
  )
}

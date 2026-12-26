import { useState } from 'react'
import { api, ApiError, type Hint } from '../api/client'
import { itemName, levelName, amounts } from '../model/labels'
import type { Item, Level } from '../model/types'
import { Button, useFeedback } from '../ui/kit'
import { useRemove } from './remove'
import type { Editing } from './useBuilding'

const itemsOf = (l: Level): Item[] => [...l.nodes, ...l.walls, ...l.openings, ...l.spaces, ...l.slabs, ...l.stairs, ...l.fixedElements]

/** Früher Gelöschtes, das auf einer neuen Etage wieder dabei sein könnte. Bleibt stehen, bis jemand es abhakt. */
export function Hints({ editing, hints, show, reload }: { editing: Editing; hints: Hint[]; show: (levelId: string, id: string | null) => void; reload: () => void }) {
  return (
    <section>
      <h3>Früher Gelöschtes: bitte nachsehen</h3>
      <p className="muted">Vielleicht ist etwas wieder da, das schon einmal gelöscht wurde, auch als anderes Bauteil. Es kann mehr Stellen geben als genannt. „Erledigt“ hakt einen Hinweis ab; nach erneutem Festlegen des Maßstabs kann er wiederkommen.</p>
      <ul className="conflicts">
        {together(hints).map((group) => {
          const level = editing.model.levels.find((l) => l.id === group[0]!.levelId)
          return level && <Row key={group[0]!.id} group={group} level={level} editing={editing} show={show} reload={reload} />
        })}
      </ul>
    </section>
  )
}

/** Was dieselben Stellen betrifft, ist für den Nutzer eine Frage. */
export const together = (hints: Hint[]) => [...Map.groupBy(hints, (h) => [h.levelId, h.deletedLevelId, ...[...h.candidates].sort()].join(' ')).values()]

function Row({ group, level, editing, show, reload }: { group: Hint[]; level: Level; editing: Editing; show: (levelId: string, id: string | null) => void; reload: () => void }) {
  const { fail } = useFeedback()
  const h = group[0]!
  const remove = useRemove(editing)
  const [busy, setBusy] = useState(false)
  const run = async (work: () => Promise<unknown>) => (setBusy(true), await work(), setBusy(false))
  const from = editing.model.levels.find((l) => l.id === h.deletedLevelId)
  const places = h.candidates.flatMap((id) => itemsOf(level).filter((i) => i.id === id))
  const what = amounts(group)
  const done = () => run(async () => {
    try {
      for (const { id } of group) await api.dismissHint(editing.state.id, id).catch((e) => {
        // jemand anderes war schneller
        if (!(e instanceof ApiError && e.status === 404)) throw e
      })
    } catch (e) { fail(e) }
    reload()
  })
  return (
    <li>
      <h4>{what}, gelöscht {from ? `auf der Etage „${levelName(from)}“` : 'auf einer Etage, die es nicht mehr gibt'}</h4>
      <p>Vielleicht wieder da auf der Etage „{levelName(level)}“.</p>
      {places.length > 0 ? (
        <ul className="rows places" aria-label="Mögliche Fundstellen">
          {places.map((i, n) => (
            <li key={i.id}><span className="grow">{`Fundstelle ${n + 1}: ${itemName(i)}`}</span>
              <Button aria-label={`Fundstelle ${n + 1} im Plan zeigen`} onClick={() => show(level.id, i.id)}>Im Plan zeigen</Button>
              {i.type !== 'node' && <Button icon="trash" busy={busy} aria-label={`Fundstelle ${n + 1} löschen`} onClick={() => run(() => remove(level, i))}>Löschen</Button>}
            </li>
          ))}
        </ul>
      ) : <p>Es ist keine Stelle (mehr) genannt. Bitte sehen Sie die ganze Etage durch.</p>}
      <div className="row">
        {!places.length && <Button onClick={() => show(level.id, null)}>Etage ansehen</Button>}
        <Button icon="check" busy={busy} aria-label={`Erledigt: ${what}`} onClick={() => void done()}>Erledigt</Button>
      </div>
    </li>
  )
}

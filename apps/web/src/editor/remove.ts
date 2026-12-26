import { useCallback } from 'react'
import { UserError } from '../model/draft'
import { itemName } from '../model/labels'
import type { Item, Level } from '../model/types'
import { useFeedback } from '../ui/kit'
import type { Editing } from './useBuilding'

/** Löscht ein Element samt dem, was ohne es nicht bestehen kann; liefert, ob es geschah. */
export function useRemove(editing: Editing) {
  const { ask, fail, say } = useFeedback()
  return useCallback(async (level: Level, item: Item): Promise<boolean> => {
    if (item.type === 'node') return fail(new UserError('Ecken verschwinden mit ihren Wänden. Bitte die Wand löschen.')), false
    const uses = level.spaces.filter((s) => s.boundary.value.flat().some((x) => x.wallId === item.id)).length
    if (item.type === 'wall' && uses === 1 && !await ask({ title: 'Wand löschen?', action: 'Löschen', danger: true, text: 'Der angrenzende Raum ist dann offen und entfällt. Mit Rückgängig holen Sie ihn zurück.' })) return false
    const done = await editing.change(level.id, (d) => (item.type === 'wall' ? d.removeWall(item.id) : item.type === 'space' ? d.dropSpace(item.id) : d.remove(item.id)))
    if (done) say(`${itemName(item)} gelöscht`)
    return done
  }, [editing, ask, fail, say])
}

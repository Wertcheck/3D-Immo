import { attributesOf } from './provenance'
import type { Item, Level, Measurement } from './types'

const items = (l: Level): Item[] => [...l.nodes, ...l.walls, ...l.openings, ...l.spaces, ...l.slabs, ...l.stairs, ...l.fixedElements, ...l.measurements, ...l.materials]

/** Was ohne das Element nicht bestehen kann; gleiche Regel wie `immo_model.dependents`. */
export function dependents(level: Level, elementId: string): Item[] {
  const needs = (i: Item): (string | null)[] => {
    switch (i.type) {
      case 'wall': return [i.startNode, i.endNode]
      case 'opening': return [i.hostWall]
      case 'space': return i.boundary.value.flat().flatMap((s) => [s.wallId, s.fromNode, s.toNode])
      case 'material': return [i.slabId, i.wallId, i.spaceId]
      default: return []
    }
  }
  const gone = new Set([elementId])
  for (const id of gone) for (const i of items(level)) if (needs(i).includes(id)) gone.add(i.id)
  gone.delete(elementId)
  return items(level).filter((i) => gone.has(i.id))
}

const decided = (i: Item) => attributesOf(i).some(({ meta }) => meta.verification !== 'unverified' || ['manual', 'user_measurement'].includes(meta.provenance.method))

/** Folgen von "bleibt gelöscht": was mit verschwindet, was es verhindert und welche bestätigten Masse danach nicht mehr gelten. */
export function removal(level: Level, elementId: string): { gone: Item[]; blocking: Item[]; measures: Measurement[] } {
  const gone = dependents(level, elementId)
  const ids = [elementId, ...gone.map((i) => i.id)]
  const touches = (m: Measurement) => [m.first, m.second].some((r) => ids.includes('nodeId' in r ? r.nodeId : 'wallId' in r ? r.wallId : 'openingId' in r ? r.openingId : ''))
  return {
    gone, blocking: gone.filter(decided),
    measures: level.measurements.filter((m) => !ids.includes(m.id) && m.status === 'active' && m.value.verification !== 'unverified' && touches(m)),
  }
}

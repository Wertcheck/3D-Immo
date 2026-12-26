import { expect, it } from 'vitest'
import { dependents, removal } from '../src/model/dependents'
import { namesOf, openText, uncheckedText } from '../src/model/labels'
import type { Item, Level, Meta } from '../src/model/types'
import { together } from '../src/editor/Hints'
import { rectangle } from './plan'

const auto: Meta = { provenance: { method: 'floorplan_extraction', createdAt: '2027-01-01T00:00:00Z' }, confidence: 0.7, verification: 'unverified' }
/** Alles so, als käme es aus der Erkennung. */
const found = <T,>(x: T): T => (Array.isArray(x) ? x.map(found) : x && typeof x === 'object'
  ? { ...Object.fromEntries(Object.entries(x).map(([k, v]) => [k, found(v)])), ...('verification' in x ? auto : {}) } : x) as T
const base: Level = found(rectangle().level)
const wall = base.walls[0]!
const material: Item = { type: 'material', id: 'mat', existence: auto, slabId: null, wallId: wall.id, side: 'left', spaceId: null, materialRef: { value: 'x', ...auto } }
const measure = (id: string, verification: Meta['verification'], nodeId: string) => ({
  type: 'measurement', id, existence: auto, kind: 'distance', first: { ref: 'wall_side', wallId: wall.id, side: 'left' }, second: { ref: 'node', nodeId }, value: { value: 1, ...auto, verification }, status: 'active',
}) as const
const level: Level = { ...base, materials: [material], measurements: [measure('ja', 'measured', 'x'), measure('nein', 'unverified', 'x')] }

it('zählt Räume und Material mit, bei Ecken auch die Wände', () => {
  expect(dependents(level, wall.id).map((i) => i.type).sort()).toEqual(['material', 'space'])
  expect(dependents(level, wall.startNode).filter((i) => i.type === 'wall')).toHaveLength(2)
  expect(dependents(level, 'fehlt')).toEqual([])
})
it('Bestätigtes und selbst Eingetragenes verhindert das Entfernen, nur bestätigte Maße werden genannt', () => {
  expect(removal(level, wall.id)).toMatchObject({ blocking: [], measures: [{ id: 'ja' }] })
  const change = (meta: Partial<Meta>) => removal({ ...level, spaces: level.spaces.map((s) => ({ ...s, name: { ...s.name, ...meta } })) }, wall.id).blocking.map((i) => i.type)
  expect(change({ verification: 'user_confirmed' })).toEqual(['space'])
  expect(change({ provenance: { ...auto.provenance, method: 'manual' } })).toEqual(['space'])
})
it('nennt Mengen lesbar', () => {
  expect([openText(0, 0), openText(1, 0), openText(0, 1), openText(2, 3)]).toEqual(['', '1 Widerspruch', '1 Hinweis', '2 Widersprüche und 3 Hinweise'])
  expect(namesOf([wall, wall, material])).toMatch(/^2 × .+ und Material$/)
  expect(uncheckedText([{ elementType: 'wall' }])).toBe('ob 1 Wand, die früher gelöscht wurde, hier wieder dabei ist, vielleicht als anderes Bauteil')
  expect(uncheckedText([{ elementType: 'wall' }, { elementType: 'wall' }, { elementType: 'space' }])).toBe('ob 2 Wände und 1 Raum, die früher gelöscht wurden, hier wieder dabei sind, vielleicht als anderes Bauteil')
})

it('fasst Hinweise mit denselben Fundstellen zusammen, andere nicht', () => {
  const hint = (id: string, candidates: string[], levelId = 'l') => ({ id, levelId, deletionId: id, elementType: 'wall', deletedLevelId: 'a', candidates, createdAt: '' })
  const groups = together([hint('1', ['x', 'y']), hint('2', ['y', 'x']), hint('3', ['x']), hint('4', ['x', 'y'], 'm'), hint('5', []), hint('6', [])])
  expect(groups.map((g) => g.map((h) => h.id))).toEqual([['1', '2'], ['3'], ['4'], ['5', '6']])
})

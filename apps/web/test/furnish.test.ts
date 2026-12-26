import { describe, expect, it, vi } from 'vitest'
import type { FurnitureInstance, InteriorOp, Variant, VariantState } from '../src/api/interior'
import { corners, difference, keepInside, poseOps, thingAt } from '../src/furnish/design'
import { basisOffset, setSpan, span } from '../src/model/measure'
import { spaceArea } from '../src/model/geometry'
import { spaceAt } from '../src/model/rooms'
import { barriers } from '../src/model/mesh'
import { apartment, p, rectangle } from './plan'

vi.stubGlobal('matchMedia', () => ({ matches: false }))
const { collide } = await import('../src/scene/controls')

describe('Maße eintragen', () => {
  it('misst lichte Weite und Achsmaß', () => {
    const d = rectangle(5000, 4000)
    const [bottom, right, top] = d.level.walls as [never, never, never]
    expect(span(d.index, bottom, top)).toMatchObject({ kind: 'faces', length: 3700 })
    expect(() => span(d.index, bottom, right)).toThrow(/parallel/)
    const [a, b] = d.level.nodes
    expect(span(d.index, a!, b!)).toMatchObject({ kind: 'corners', length: 5000 })
    expect([basisOffset(d.index, a!.id, b!.id, 'inner'), basisOffset(d.index, a!.id, b!.id, 'axis'), basisOffset(d.index, a!.id, b!.id, 'outer')]).toEqual([-300, 0, 300])
  })
  it('zieht die Zeichnung auf das eingetragene Maß', () => {
    const d = rectangle(5000, 4000)
    const [bottom, , top] = d.level.walls
    setSpan(d, span(d.index, bottom!, top!), 4000)
    expect(span(d.index, d.level.walls[0]!, d.level.walls[2]!).length).toBe(4000)
    expect(d.level.measurements).toHaveLength(1)
  })
})

const sofa = (id: string, x = 0, extra: Partial<FurnitureInstance> = {}): FurnitureInstance =>
  ({ id, itemId: 'sofa', pose: { x, y: 0, z: 0, rotationDeg: 0 }, params: {}, locked: false, ...extra }) as FurnitureInstance
const variant = (furniture: FurnitureInstance[], budget: Variant['budget'] = null) =>
  ({ id: 'v', name: 'V', revision: 1, budget, rooms: { r: { furniture, lights: [], surfaces: [] } } }) as unknown as Variant

describe('Rückgängig beim Einrichten', () => {
  it('erzeugt nur die nötigen Schritte', () => {
    const kinds = (a: Variant, b: Variant) => difference(a, b).map((o: InteriorOp) => o.type)
    expect(kinds(variant([sofa('a')]), variant([sofa('a')]))).toEqual([])
    expect(kinds(variant([sofa('a')]), variant([sofa('a', 500)]))).toEqual(['MoveFurniture'])
    expect(kinds(variant([sofa('a')]), variant([]))).toEqual(['RemoveFurniture'])
    expect(kinds(variant([]), variant([sofa('a', 0, { locked: true })]))).toEqual(['AddFurniture', 'LockFurniture'])
    expect(kinds(variant([], { limit: 5, currency: 'EUR' } as Variant['budget']), variant([]))).toEqual(['SetBudget'])
  })
})

describe('Schrittweises Verschieben', () => {
  const state = (furniture: FurnitureInstance[]) => ({ variant: variant(furniture) }) as unknown as VariantState
  const stay = (_: VariantState, t: { spaceId: string }, pose: { x: number; y: number }) => ({ at: { x: pose.x, y: pose.y }, spaceId: t.spaceId })
  it('rechnet vom Stand beim Speichern aus', () => {
    expect(poseOps(state([sofa('a', 700)]), 'a', (q) => ({ x: q.x + 100 }), stay)).toMatchObject([{ type: 'MoveFurniture', pose: { x: 800, y: 0 } }])
    expect(poseOps(state([sofa('a')]), 'a', (q) => ({ rotationDeg: q.rotationDeg - 15 }), stay)).toMatchObject([{ pose: { rotationDeg: 345 } }])
  })
  it('ändert nichts ohne Bewegung oder wenn das Möbel fehlt', () => {
    expect(poseOps(state([sofa('a')]), 'a', () => ({}), stay)).toEqual([])
    expect(poseOps(state([]), 'a', () => ({ x: 5 }), stay)).toEqual([])
  })
})

describe('Möbel im Raum', () => {
  const d = apartment()
  const room = spaceAt(d.index, p(3300, 2600))!
  it('rückt bündig an die Wand, gedreht wie ungedreht', () => {
    const size = { width: 2000, depth: 900 }
    expect(keepInside(d.level, room.id, { ...size, rotation: 0 }, p(3000, 700)).y).toBe(601)
    expect(keepInside(d.level, room.id, { ...size, rotation: 90 }, p(700, 2500)).x).toBe(601)
    expect(keepInside(d.level, room.id, { ...size, rotation: 0 }, p(3000, 2500))).toEqual(p(3000, 2500))
    // mit Pfeiltasten kommt man in kleinen Schritten von der Wand weg, aber nicht hinein
    expect(keepInside(d.level, room.id, { ...size, rotation: 0 }, p(3000, 700), 0).y).toBe(700)
    expect(keepInside(d.level, room.id, { ...size, rotation: 0 }, p(3000, 500), 0).y).toBe(601)
  })
  it('trifft das kleinere Objekt vor dem Teppich', () => {
    const thing = (id: string, shape: string, width: number) => ({ object: { x: 0, y: 0, width, depth: width, rotation_deg: 45, shape }, instance: { id } }) as never
    expect(thingAt([thing('teppich', 'rug', 500), thing('tisch', 'table', 800)], p(0, 0))!.instance.id).toBe('tisch')
    expect(corners({ x: 0, y: 0, width: 200, depth: 100, rotation_deg: 90 })[0]).toMatchObject({ y: -100 })
  })
  it('lässt im Rundgang nicht durch Wände', () => {
    const walls = barriers(d.level)
    const at = collide(p(3000, 100), walls)
    expect(at.y).toBeGreaterThanOrEqual(345)
    expect(collide(p(3000, 2500), walls)).toEqual(p(3000, 2500))
  })
})

it('rechnet Raumflächen wie der Export des Servers', () => {
  // Werte aus plan.svg von immo_geometry für dieselbe Wohnung
  const { index, level } = apartment()
  const areas = level.spaces.map((s) => +(spaceArea(index, s) / 1e6).toFixed(2)).sort((a, b) => a - b)
  expect(areas).toEqual([12.49, 12.89, 13.61, 22.9, 31.89])
})

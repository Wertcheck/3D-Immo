/** Gleiche Ergebnisse wie packages/geometry; reference.json erzeugt tools/reference.py aus Python. */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import type { CatalogItem } from '../src/api/interior'
import { applyLocal, Draft, newLevel } from '../src/model/draft'
import { dependents } from '../src/model/dependents'
import { footprints, Index, spaceArea, spaceRegion, vagueSpaces } from '../src/model/geometry'
import { furnitureMesh, KNOWN_SHAPES } from '../src/model/furniture'
import type { Alignment, Level, Meta, Side } from '../src/model/types'

type Pair = [number, number]
interface Case {
  name: string; nodes: Pair[]; walls: [a: number, b: number, thickness: number, alignment: Alignment][]
  openings: [wall: number, offset: number, width: number][]; spaces: [wall: number, side: Side, from: number, to: number][][][]
  expected: { regions: Record<string, Pair[][]>; areas: Record<string, number>; outlines: Record<string, Pair[]>; cuts: Record<string, Pair>; clipped: string[]; dependents: Record<string, string[]> }
  splits: { wall: number; other: string; near: Pair; at: Pair; after: { openings: Record<string, [string, number]>; spaces: Record<string, string[][][]>; measurement: [string, string]; materials: Record<string, string> } | null }[]
}
const { cases, catalog } = JSON.parse(readFileSync(new URL('reference.json', import.meta.url), 'utf8')) as { cases: Case[]; catalog: CatalogItem[] }

const meta: Meta = { provenance: { method: 'manual', createdAt: '2027-01-01T00:00:00Z' }, confidence: 1, verification: 'user_confirmed' }
const v = <T,>(value: T) => ({ value, ...meta })
const level = (c: Case): Level => ({
  ...newLevel(0, 0, 2500, true),
  nodes: c.nodes.map(([x, y], k) => ({ type: 'node', id: `n${k}`, existence: meta, position: v({ x, y }) })),
  walls: c.walls.map(([a, b, t, side], k) => ({ type: 'wall', id: `w${k}`, existence: meta, startNode: `n${a}`, endNode: `n${b}`, thickness: v(t), height: v(2500), alignment: v(side), kind: v('unknown') })),
  openings: c.openings.map(([w, offset, width], k) => ({ type: 'opening', id: `o${k}`, existence: meta, hostWall: `w${w}`, kind: v('door'), offset: v(offset), width: v(width), height: v(2000), sillHeight: v(0), hinge: null })),
  spaces: c.spaces.map((rings, k) => ({ type: 'space', id: `s${k}`, existence: meta, name: v(`Raum ${k}`), usage: v('living'), boundary: v(rings.map((ring) => ring.map(([w, side, a, b]) => ({ wallId: `w${w}`, side, fromNode: `n${a}`, toNode: `n${b}` })))) })),
})
const close = (one: Pair, two: Pair) => Math.abs(one[0] - two[0]) < 0.02 && Math.abs(one[1] - two[1]) < 0.02

describe.each(cases)('$name', (c) => {
  const l = level(c)
  const index = new Index(l)
  it('Innenflächen, auch nicht bestimmbare', () => {
    expect(Object.fromEntries(l.spaces.map((s) => [s.id, spaceRegion(index, s).map((ring) => ring.map((p) => [p.x, p.y]))]))).toEqual(c.expected.regions)
    expect(Object.fromEntries(l.spaces.map((s) => [s.id, spaceArea(index, s)]))).toEqual(c.expected.areas)
    expect(vagueSpaces(l).map((s) => s.id)).toEqual(Object.keys(c.expected.areas).filter((id) => !c.expected.areas[id]))
  })
  it('Wände teilen', () => {
    for (const { wall, other, near, at, after } of c.splits) {
      const side = (wallId: string) => ({ ref: 'wall_side' as const, wallId, side: 'left' as const })
      const before: Level = {
        ...l,
        measurements: [{ type: 'measurement', id: 'd', existence: meta, kind: 'distance', first: side(`w${wall}`), second: side(other), value: v(1000), status: 'active' }],
        materials: [null, ...l.spaces.map((s) => s.id)].map((spaceId, i) => ({ type: 'material', id: `m${i}`, existence: meta, slabId: null, wallId: `w${wall}`, side: 'left', spaceId, materialRef: v('x') })),
      }
      const position = { x: near[0], y: near[1] }
      const split = () => new Draft(before).split(l.walls[wall]!, 'neu', position)
      if (!after) { expect(split).toThrow('Öffnung'); continue }
      expect(split).not.toThrow()
      const now = applyLocal(before, { op: 'SplitWall', wallId: `w${wall}`, nodeId: 'neu', position, newWallIds: ['a', 'b'] })
      expect(now.nodes.at(-1)!.position.value).toEqual({ x: at[0], y: at[1] })
      expect(Object.fromEntries(now.openings.map((o) => [o.id, [o.hostWall, o.offset.value]]))).toEqual(after.openings)
      expect(Object.fromEntries(now.spaces.map((s) => [s.id, s.boundary.value.map((ring) => ring.map((x) => [x.wallId, x.side, x.fromNode, x.toNode]))]))).toEqual(after.spaces)
      expect([now.measurements[0]!.first, now.measurements[0]!.second].map((r) => r.ref === 'wall_side' && r.wallId)).toEqual(after.measurement)
      expect(Object.fromEntries(now.materials.map((m) => [m.id, m.wallId]))).toEqual(after.materials)
    }
  })
  it('Was mit einem Element verschwindet', () => {
    const found = [...l.nodes, ...l.walls, ...l.openings, ...l.spaces].map((i) => [i.id, dependents(l, i.id).map((d) => d.id).sort()] as const)
    expect(Object.fromEntries(found.filter(([, ids]) => ids.length))).toEqual(c.expected.dependents)
  })
  it('Wandumrisse und gekürzte Öffnungen', () => {
    const found = footprints(index)
    for (const [id, outline] of Object.entries(c.expected.outlines)) {
      const mine = found.get(id)!.outline.map((p): Pair => [p.x, p.y])
      expect(mine.length === outline.length && outline.every((p) => mine.some((q) => close(p, q))), `${id}: ${JSON.stringify([mine, outline])}`).toBe(true)
    }
    const cuts = [...found.values()].flatMap((f) => f.cuts)
    expect(cuts.map((x) => x.opening.id).sort()).toEqual(Object.keys(c.expected.cuts).sort())
    for (const x of cuts) expect(close([x.u0, x.u1], c.expected.cuts[x.opening.id]!)).toBe(true)
    expect([...found.values()].flatMap((f) => f.clipped.map((o) => o.id)).sort()).toEqual(c.expected.clipped)
  })
})

describe('Katalog', () => {
  it('kennt jede Form', () => expect(catalog.filter((i) => !KNOWN_SHAPES.includes(i.shape)).map((i) => i.id)).toEqual([]))
  // Griffe, Bilderrahmen und Armaturen dürfen etwas vorstehen
  it('zeichnet jedes Stück in der Größe des Katalogs', () => {
    for (const i of catalog) {
      const { positions } = furnitureMesh(i.shape, i.width.default, i.depth.default, i.height.default, '#c49a6c', i).solid
      const reach = [0, 1, 2].map((k) => Math.max(...positions.filter((_, n) => n % 3 === k).map(Math.abs)) * 1000)
      const limit = [i.width.default / 2 + 30, i.height.default + 160, i.depth.default / 2 + 40]
      expect(reach.every((r, k) => r <= limit[k]!), `${i.id}: ${reach.map(Math.round)} statt ${limit}`).toBe(true)
    }
  })
  it('lässt unter Tischen den Platz frei, mit dem die Prüfung rechnet', () => {
    for (const i of catalog.filter((x) => x.underside)) {
      const [w, d, h, { plate, leg }] = [i.width.default, i.depth.default, i.height.default, i.underside!]
      const { positions: p } = furnitureMesh(i.shape, w, d, h, '#c49a6c', i).solid
      for (let n = 0; n < p.length; n += 3) {
        const [x, z, y] = [Math.abs(p[n]! * 1000), p[n + 1]! * 1000, Math.abs(p[n + 2]! * 1000)]
        if (z < h - plate - 1) expect(x >= w / 2 - leg - 1 && y >= d / 2 - leg - 1, i.id).toBe(true)
      }
    }
  })
})

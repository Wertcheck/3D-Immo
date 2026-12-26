import { cross, dot, Index, inside, insideRings, labelPoint, ON_WALL_MM, dist, signedArea, sub } from './geometry'
import type { Level, Point, Rings, Segment, Space } from './types'

export interface Face { rings: Rings; points: Point[][] }

interface Half { from: string; to: string; wallId: string; angle: number; twin: Half; side: 'left' | 'right'; dead?: boolean; loop?: number }

const direct = (from: Point, to: Point) => Math.atan2(to.y - from.y, to.x - from.x)

function halves(index: Index): Half[] {
  const out: Half[] = []
  for (const wall of index.level.walls) {
    const [a, b] = index.axis(wall)
    const d = sub(b, a)
    const length = Math.hypot(d.x, d.y)
    if (!length) continue
    // Knoten auf der Achse teilen die Kante, nicht die Wand
    const between = index.level.nodes
      .filter((n) => n.id !== wall.startNode && n.id !== wall.endNode)
      .map((n) => ({ id: n.id, p: sub(n.position.value, a) }))
      .filter(({ p }) => Math.abs(cross(d, p)) / length <= ON_WALL_MM && dot(d, p) > 0 && dot(d, p) < length * length)
      .sort((p, q) => dot(d, p.p) - dot(d, q.p))
    const chain = [wall.startNode, ...between.map((n) => n.id), wall.endNode]
    for (let i = 1; i < chain.length; i++) {
      const [from, to] = [chain[i - 1]!, chain[i]!]
      const [p, q] = [index.at(from), index.at(to)]
      const one = { from, to, wallId: wall.id, angle: direct(p, q), side: 'left' } as Half
      const two = { from: to, to: from, wallId: wall.id, angle: direct(q, p), side: 'right' } as Half
      one.twin = two
      two.twin = one
      out.push(one, two)
    }
  }
  return out
}

function trace(all: Half[]): Half[][] {
  const around = new Map<string, Half[]>()
  for (const h of all) around.set(h.from, [...(around.get(h.from) ?? []), h])
  for (const list of around.values()) list.sort((a, b) => a.angle - b.angle)
  for (const h of all) h.loop = undefined
  const loops: Half[][] = []
  for (const start of all) {
    if (start.loop !== undefined) continue
    const loop: Half[] = []
    for (let h = start; h.loop === undefined; ) {
      h.loop = loops.length
      loop.push(h)
      const list = around.get(h.to)!
      // im Uhrzeigersinn nächste Kante nach dem Rückweg: das Innere bleibt links
      h = list[(list.indexOf(h.twin) - 1 + list.length) % list.length]!
    }
    loops.push(loop)
  }
  return loops
}

/** Alle geschlossenen Flächen des Wandnetzes; freie Wandenden und Stege zählen nicht. */
export function faces(level: Level): Face[] {
  const index = new Index(level)
  let edges = halves(index)
  let loops = trace(edges)
  for (let guard = 0; guard < 50; guard++) {
    const rest = edges.filter((h) => h.loop !== h.twin.loop)
    if (rest.length === edges.length) break
    edges = rest
    loops = trace(edges)
  }
  const rings = loops
    .map((loop) => ({
      ring: loop.map((h): Segment => ({ wallId: h.wallId, side: h.side, fromNode: h.from, toNode: h.to })),
      points: loop.map((h) => index.at(h.from)),
    }))
    .map((r) => ({ ...r, area: signedArea(r.points) }))
  const outer = rings.filter((r) => r.area > 0).sort((a, b) => a.area - b.area)
  const result = outer.map((r) => ({ rings: [r.ring], points: [r.points] }))
  for (const hole of rings.filter((r) => r.area < 0)) {
    // kleinste umschliessende Fläche
    const i = outer.findIndex(
      (r) => r.area > -hole.area && !hole.points.some((p) => r.points.some((q) => p === q)) && inside(hole.points[0]!, r.points),
    )
    if (i >= 0) {
      result[i]!.rings.push(hole.ring)
      result[i]!.points.push(hole.points)
    }
  }
  return result
}

const corners = (index: Index, rings: Rings) =>
  // Knoten auf gerader Strecke ändern den Raum nicht
  rings.map((ring) => ring.map((s, i) => {
    const before = ring[(i - 1 + ring.length) % ring.length]!
    const [p, a, b] = [index.at(before.fromNode), index.at(s.fromNode), index.at(s.toNode)]
    return Math.abs(cross(sub(a, p), sub(b, a))) <= ON_WALL_MM * dist(p, b) ? '' : s.fromNode
  }).filter(Boolean).sort().join()).join('|')

/** Hat der Raum genau diese Fläche (unabhängig von Zwischenknoten)? */
export const sameFace = (index: Index, space: Space, face: Face) => corners(index, space.boundary.value) === corners(index, face.rings)

/** Fläche unter dem Punkt. */
export const faceAt = (list: Face[], p: Point) => list.find((f) => insideRings(p, f.points))

export const spaceAt = (index: Index, p: Point) => index.level.spaces.find((s) => insideRings(p, index.rings(s)))

/** Liegt die Fläche in diesem Raum? */
export const covers = (index: Index, space: Space, face: Face) => insideRings(labelPoint(face.points), index.rings(space))
export const middle = (face: Face) => labelPoint(face.points)

import { add, cross, dist, dot, Index, insets, lerp, sub, unit } from './geometry'
import type { Draft } from './draft'
import { UserError } from './draft'
import type { Item, Point, Ref, Side, Wall } from './types'

export interface Span { first: Ref; second: Ref; a: Point; b: Point; length: number; kind: 'corners' | 'faces' }

/** Strecke zwischen zwei Ecken oder lichte Weite zwischen zwei parallelen Wänden. */
export function span(index: Index, one: Item, two: Item): Span {
  if (one.id === two.id) throw new UserError('Bitte zwei verschiedene Stellen wählen.')
  if (one.type === 'node' && two.type === 'node') {
    const [a, b] = [one.position.value, two.position.value]
    return { first: { ref: 'node', nodeId: one.id }, second: { ref: 'node', nodeId: two.id }, a, b, length: Math.round(dist(a, b)), kind: 'corners' }
  }
  if (one.type !== 'wall' || two.type !== 'wall') throw new UserError('Bitte zwei Ecken oder zwei gegenüberliegende Wände wählen.')
  const [p, q] = index.axis(one)
  const [r, s] = index.axis(two)
  const d = unit(sub(q, p))
  if (Math.abs(cross(d, unit(sub(s, r)))) > 0.008) throw new UserError('Die beiden Wände verlaufen nicht parallel.')
  const middle = lerp(r, s, 0.5)
  const offset = cross(d, sub(middle, p))
  const facing = (wall: Wall, from: Point, to: Point): [Side, number] => {
    const side: Side = cross(sub(index.axis(wall)[1], index.axis(wall)[0]), sub(to, from)) > 0 ? 'left' : 'right'
    return [side, insets(wall)[side === 'left' ? 0 : 1]]
  }
  const foot = add(p, d, dot(sub(middle, p), d))
  const [side1, inset1] = facing(one, foot, middle)
  const [side2, inset2] = facing(two, middle, foot)
  const n = unit(sub(middle, foot))
  const length = Math.round(Math.abs(offset) - inset1 - inset2)
  if (length <= 0) throw new UserError('Zwischen diesen Wänden ist kein Abstand.')
  return {
    first: { ref: 'wall_side', wallId: one.id, side: side1 }, second: { ref: 'wall_side', wallId: two.id, side: side2 },
    a: add(foot, n, inset1), b: add(middle, n, -inset2), length, kind: 'faces',
  }
}

/** Trägt ein Mass ein und zieht die Zeichnung nach, wenn sie abweicht. */
export function setSpan(draft: Draft, s: Span, value: number) {
  if (Math.abs(value - s.length) > 1) {
    const delta = { x: (sub(s.b, s.a).x / dist(s.a, s.b)) * (value - s.length), y: (sub(s.b, s.a).y / dist(s.a, s.b)) * (value - s.length) }
    const wall = s.second.ref === 'wall_side' ? draft.index.walls.get(s.second.wallId)! : null
    const start = wall ? [wall.startNode, wall.endNode] : s.second.ref === 'node' ? [s.second.nodeId] : []
    const nodes = draft.side(start, delta)
    const fixed = s.first.ref === 'node' ? [s.first.nodeId] : s.first.ref === 'wall_side' ? (({ startNode, endNode }) => [startNode, endNode])(draft.index.walls.get(s.first.wallId)!) : []
    draft.shift(fixed.some((id) => nodes.includes(id)) ? start : nodes, delta)
  }
  draft.measure(s.first, s.second, value)
}

export type Basis = 'inner' | 'axis' | 'outer'
/** Wie viel ein Innen- oder Aussenmass zwischen zwei Ecken vom Achsmass abweicht. */
export function basisOffset(index: Index, one: string, two: string, basis: Basis): number {
  if (basis === 'axis') return 0
  const d = unit(sub(index.at(two), index.at(one)))
  const reach = (node: string, towards: Point) => Math.max(0, ...index.level.walls
    .filter((w) => w.startNode === node || w.endNode === node)
    .map((w) => {
      const [a, b] = index.axis(w)
      const turn = cross(unit(sub(b, a)), towards)
      return Math.abs(turn) < 0.5 ? 0 : insets(w)[turn > 0 ? 0 : 1]
    }))
  const back = { x: -d.x, y: -d.y }
  return basis === 'inner' ? -(reach(one, d) + reach(two, back)) : reach(one, back) + reach(two, d)
}

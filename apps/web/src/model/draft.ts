import { add, cross, crossing, dist, dot, Index, insideRings, ON_WALL_MM, project, round, signedArea, spaceArea, sub, unit } from './geometry'
import { onAxis, pieceOf, splitWall } from './split'
import { covers, faces, middle, sameFace, type Face } from './rooms'
import {
  COLLECTION, type Building, type FixedKind, type Hinge, type Item, type Level, type Meta, type ModelOp, type Node,
  type Opening, type OpeningKind, type Point, type Ref, type Space, type Wall, type WallKind,
} from './types'

/** Fehler mit fertigem Text für die Oberfläche. */
export class UserError extends Error {}

export const newId = (prefix: string) =>
  `${prefix}_${[...crypto.getRandomValues(new Uint8Array(9))].map((b) => b.toString(16).padStart(2, '0')).join('')}`

const meta = (): Meta => ({
  provenance: { method: 'manual', createdAt: new Date().toISOString() }, confidence: 1, verification: 'user_confirmed',
})
const val = <T>(value: T) => ({ value, ...meta() })

export interface WallStyle { thickness: number; height: number; kind: WallKind }
export const OPENING_DEFAULTS: Record<OpeningKind, { width: number; height: number; sillHeight: number }> = {
  door: { width: 900, height: 2100, sillHeight: 0 },
  window: { width: 1200, height: 1300, sillHeight: 900 },
  passage: { width: 1000, height: 2100, sillHeight: 0 },
}

export function newLevel(index: number, elevation: number, height: number, calibrated: boolean): Level {
  return {
    type: 'level', id: newId('l'), existence: meta(), index: val(index), elevation: val(elevation), defaultHeight: val(height),
    scaleStatus: val(calibrated ? 'calibrated' : 'uncalibrated'), completeness: val('partial'), scaleStamp: '',
    nodes: [], walls: [], openings: [], spaces: [], slabs: [], stairs: [], fixedElements: [], measurements: [], materials: [],
  }
}

/** Wendet eine Operation ohne Regelprüfung lokal an; massgeblich bleibt die Antwort des Servers. */
export function applyLocal(level: Level, op: ModelOp): Level {
  const map = (id: string, change: (item: Item) => Item): Level => {
    const next = { ...level } as unknown as Record<string, Item[]>
    for (const name of Object.values(COLLECTION)) {
      const list = next[name]!
      if (list.some((i) => i.id === id)) next[name] = list.map((i) => (i.id === id ? change(i) : i))
    }
    return next as unknown as Level
  }
  switch (op.op) {
    case 'AddElement': {
      if (op.levelId !== level.id || op.element.type === 'level') return level
      const name = COLLECTION[op.element.type]
      return { ...level, [name]: [...level[name], op.element] }
    }
    case 'DeleteElement': {
      const next = { ...level } as unknown as Record<string, Item[]>
      for (const name of Object.values(COLLECTION)) next[name] = next[name]!.filter((i) => i.id !== op.elementId)
      return next as unknown as Level
    }
    case 'SetAttribute':
      if (op.elementId === level.id) return { ...level, [op.field]: val(op.value) }
      return map(op.elementId, (i) => ({ ...i, [op.field]: val(op.value) }) as Item)
    case 'MoveNode':
      return map(op.nodeId, (i) => ({ ...i, position: val(op.position) }) as Item)
    case 'SplitWall': {
      const wall = level.walls.find((w) => w.id === op.wallId)
      if (!wall) return level
      const nodes = op.position
        ? [...level.nodes, { type: 'node', id: op.nodeId, existence: meta(), position: val(onAxis(op.position, new Index(level).axis(wall))) } satisfies Node] : level.nodes
      return nodes.some((n) => n.id === op.nodeId) ? splitWall({ ...level, nodes }, wall, op.nodeId, op.newWallIds) : level
    }
    default:
      return level
  }
}
export const applyAll = (building: Building, ops: ModelOp[]): Building => ({
  ...building,
  levels: [
    ...building.levels.filter((l) => !ops.some((o) => o.op === 'DeleteLevel' && o.levelId === l.id)).map((l) => ops.reduce(applyLocal, l)),
    ...ops.flatMap((o) => (o.op === 'AddElement' && o.element.type === 'level' ? [o.element] : [])),
  ],
})

/** Sammelt Operationen für eine Nutzeraktion; jede einzelne muss für sich gültig sein. */
export class Draft {
  ops: ModelOp[] = []
  index: Index
  constructor(public level: Level) {
    this.index = new Index(level)
  }

  push(...ops: ModelOp[]) {
    for (const op of ops) {
      this.ops.push(op)
      this.level = applyLocal(this.level, op)
    }
    this.index = new Index(this.level)
  }
  add(element: Item) {
    this.push({ op: 'AddElement', levelId: this.level.id, element })
    return element.id
  }
  remove(elementId: string) {
    this.push({ op: 'DeleteElement', elementId })
  }
  set(elementId: string, field: string, value: unknown) {
    this.push({ op: 'SetAttribute', elementId, field, value })
  }

  /** Vorhandene Ecke an der Stelle oder eine neue; liegt sie auf einer Wand, wird die Wand dort geteilt. */
  node(p: Point): string {
    const near = this.level.nodes.find((n) => dist(n.position.value, p) <= ON_WALL_MM)
    const id = near?.id ?? newId('n')
    let known = !!near
    for (const wall of [...this.level.walls]) {
      if (wall.startNode === id || wall.endNode === id) continue
      const at = known ? this.index.at(id) : round(p)
      const hit = project(at, ...this.index.axis(wall))
      if (hit.distance > ON_WALL_MM || hit.t <= 0 || hit.t >= 1) continue
      this.split(wall, id, known ? null : at)
      known = true
    }
    if (!known) this.add({ type: 'node', id, existence: meta(), position: val(round(p)) } satisfies Node)
    return id
  }

  wallBetween(a: string, b: string) {
    return this.level.walls.find((w) => (w.startNode === a && w.endNode === b) || (w.startNode === b && w.endNode === a))
  }

  private rawWall(a: string, b: string, style: WallStyle) {
    return this.add({
      type: 'wall', id: newId('w'), existence: meta(), startNode: a, endNode: b, thickness: val(style.thickness),
      height: val(style.height), alignment: val('center'), kind: val(style.kind),
    } satisfies Wall)
  }

  /** Teilt eine Wand an einer Ecke, damit später jede Ecke frei verschiebbar bleibt. `position`: Die Ecke entsteht dabei. */
  split(wall: Wall, nodeId: string, position: Point | null) {
    const axis = this.index.axis(wall)
    const at = position ? onAxis(position, axis) : this.index.at(nodeId)
    if (this.level.openings.some((o) => o.hostWall === wall.id && !pieceOf(axis, at, o.offset.value, o.width.value)))
      throw new UserError('Hier sitzt schon eine Öffnung. Bitte die Wand daneben anschließen.')
    this.push({ op: 'SplitWall', wallId: wall.id, nodeId, position, newWallIds: [newId('w'), newId('w')] })
  }

  /** Wandzug von p nach q; kreuzt er Wände oder Ecken, entstehen dort Anschlüsse. Liefert neue Wände. */
  wall(p: Point, q: Point, style: WallStyle): string[] {
    if (dist(p, q) < 2 * ON_WALL_MM) throw new UserError('Die Wand ist zu kurz.')
    const stops = [round(p), round(q)]
    for (const n of this.level.nodes) if (project(n.position.value, p, q).distance <= ON_WALL_MM) stops.push(n.position.value)
    for (const w of this.level.walls) {
      const hit = crossing(p, q, ...this.index.axis(w))
      if (hit && !stops.some((s) => dist(s, hit) <= ON_WALL_MM)) stops.push(round(hit))
    }
    const d = sub(q, p)
    stops.sort((a, b) => dot(sub(a, p), d) - dot(sub(b, p), d))
    const ids: string[] = []
    for (const s of stops) {
      const id = this.node(s)
      if (ids.at(-1) !== id) ids.push(id)
    }
    const made: string[] = []
    for (let i = 1; i < ids.length; i++)
      if (!this.wallBetween(ids[i - 1]!, ids[i]!)) made.push(this.rawWall(ids[i - 1]!, ids[i]!, style))
    return made
  }

  private freeName() {
    for (let i = 1; ; i++) if (!this.level.spaces.some((s) => s.name.value === `Raum ${i}`)) return `Raum ${i}`
  }

  room(face: Face, name = this.freeName(), usage = 'other') {
    return this.add({
      type: 'space', id: newId('r'), existence: meta(), name: val(name), usage: val(usage), boundary: val(face.rings),
    } satisfies Space)
  }

  /**
   * Bringt Räume mit dem Wandnetz in Einklang: Geteilte behalten ihre grösste Teilfläche; für neue Flächen, die
   * `wanted` erfüllen, entsteht ein Raum.
   */
  rooms(wanted: (face: Face) => boolean) {
    const list = faces(this.level)
    const size = (f: Face) => Math.abs(signedArea(f.points[0]!))
    const free = new Set(list)
    const open: Space[] = []
    for (const space of this.level.spaces) {
      const match = list.find((f) => sameFace(this.index, space, f))
      if (match) free.delete(match)
      else open.push(space)
    }
    for (const space of open) {
      const [biggest] = [...free].filter((f) => covers(this.index, space, f)).sort((a, b) => size(b) - size(a))
      if (!biggest) continue
      free.delete(biggest)
      this.set(space.id, 'boundary', biggest.rings)
    }
    const added: string[] = []
    for (const face of free)
      if (wanted(face) && !this.level.spaces.some((s) => covers(this.index, s, face))) added.push(this.room(face))
    return added
  }

  /** Löscht eine Wand samt Öffnungen; getrennte Räume werden vereint, offene entfallen. */
  removeWall(wallId: string) {
    const wall = this.index.walls.get(wallId)
    if (!wall) return
    const affected = this.level.spaces
      .filter((s) => s.boundary.value.flat().some((x) => x.wallId === wallId))
      .sort((a, b) => spaceArea(this.index, b) - spaceArea(this.index, a))
    const rest = faces({ ...this.level, walls: this.level.walls.filter((w) => w.id !== wallId) })
    const claimed = new Map<string, Face>()
    for (const space of affected) {
      const now = { rings: space.boundary.value, points: this.index.rings(space) }
      const face = rest.find((f) => ![...claimed.values()].includes(f) && insideRings(middle(now), f.points))
      if (face) claimed.set(space.id, face)
    }
    for (const s of affected) if (!claimed.has(s.id)) this.dropSpace(s.id)
    for (const [id, face] of claimed) this.set(id, 'boundary', face.rings)
    for (const o of this.level.openings.filter((x) => x.hostWall === wallId)) this.remove(o.id)
    for (const m of this.level.materials.filter((x) => x.wallId === wallId)) this.remove(m.id)
    this.remove(wallId)
    for (const id of [wall.startNode, wall.endNode])
      if (!this.level.walls.some((w) => w.startNode === id || w.endNode === id)) this.remove(id)
  }

  dropSpace(id: string) {
    for (const m of this.level.materials.filter((x) => x.spaceId === id)) this.remove(m.id)
    this.remove(id)
  }

  /** Verschiebt Ecken; Öffnungen behalten ihre Lage im Raum, soweit die Wand reicht. */
  move(moves: Map<string, Point>) {
    const target = (id: string) => moves.get(id) ?? this.index.at(id)
    const early: ModelOp[] = []
    const late: ModelOp[] = []
    for (const wall of this.level.walls) {
      if (!moves.has(wall.startNode) && !moves.has(wall.endNode)) continue
      const [a, b] = this.index.axis(wall)
      const [c, d] = [target(wall.startNode), target(wall.endNode)]
      const [before, after] = [dist(a, b), dist(c, d)]
      if (after < 2 * ON_WALL_MM) throw new UserError('Die Wand hätte keine Länge mehr.')
      const hosted = this.level.openings.filter((o) => o.hostWall === wall.id)
      const moved = hosted.map((o) => {
        const w = o.width.value
        if (w > after) throw new UserError('Die Wand wird zu kurz für ihre Tür oder ihr Fenster.')
        const parallel = Math.abs(cross(unit(sub(b, a)), unit(sub(d, c)))) < 0.02
        const start = dot(sub(add(a, unit(sub(b, a)), o.offset.value), c), unit(sub(d, c)))
        const wish = parallel && dist(sub(c, a), sub(d, b)) > 1 ? start : o.offset.value
        return { o, to: Math.round(Math.max(0, Math.min(wish, Math.floor(after) - w))) }
      }).filter(({ o, to }) => Math.abs(to - o.offset.value) > 1)
      // hintere zuerst beim Schieben nach hinten, sonst überlappen sie sich zwischendurch
      moved.sort((x, y) => (x.to > x.o.offset.value ? -1 : 1) * (x.o.offset.value - y.o.offset.value))
      for (const { o, to } of moved)
        (to + o.width.value <= before ? early : late).push({ op: 'SetAttribute', elementId: o.id, field: 'offset', value: to })
    }
    this.push(...early)
    for (const [nodeId, position] of moves) this.push({ op: 'MoveNode', nodeId, position: round(position) })
    this.push(...late)
  }

  /** Alle Ecken, die mitgehen müssen, damit quer zur Verschiebung verlaufende Wände gerade bleiben. */
  side(start: string[], delta: Point): string[] {
    const found = new Set(start)
    const dir = unit(delta)
    for (let grown = true; grown; ) {
      grown = false
      for (const w of this.level.walls) {
        const [s, e] = [found.has(w.startNode), found.has(w.endNode)]
        if (s === e || Math.abs(dot(unit(sub(...this.index.axis(w))), dir)) > 0.02) continue
        found.add(s ? w.endNode : w.startNode)
        grown = true
      }
    }
    return [...found]
  }

  shift(nodes: string[], delta: Point) {
    this.move(new Map(nodes.map((id) => [id, round(add(this.index.at(id), delta))])))
  }

  /** Setzt die Achslänge einer Wand; das zweite Ende wandert mitsamt seiner Seite. */
  setLength(from: string, to: string, length: number) {
    const [a, b] = [this.index.at(from), this.index.at(to)]
    const delta = sub(round(add(a, unit(sub(b, a)), length)), b)
    if (!delta.x && !delta.y) return
    const nodes = this.side([to], delta)
    this.shift(nodes.includes(from) ? [to] : nodes, delta)
  }

  opening(wallId: string, kind: OpeningKind, center: number, hinge: Hinge | null = null): string {
    const wall = this.index.walls.get(wallId)!
    const size = OPENING_DEFAULTS[kind]
    const length = Math.floor(this.index.length(wall))
    const taken = this.level.openings.filter((o) => o.hostWall === wallId)
      .map((o) => [o.offset.value, o.offset.value + o.width.value] as const).sort((a, b) => a[0] - b[0])
    // freie Abschnitte; der nächste zur gewünschten Mitte gewinnt
    const gaps: [number, number][] = []
    let start = 0
    for (const [a, b] of taken) (gaps.push([start, a]), (start = b))
    gaps.push([start, length])
    const spot = (width: number) => gaps.filter(([a, b]) => b - a >= width)
      .map(([a, b]) => Math.max(a, Math.min(Math.round(center - width / 2), b - width)))
      .sort((x, y) => Math.abs(x + width / 2 - center) - Math.abs(y + width / 2 - center))[0]
    const width = [size.width, Math.round(size.width * 0.7)].find((w) => spot(w) !== undefined)
    if (width === undefined) throw new UserError('An dieser Wand ist kein Platz mehr.')
    const sill = Math.min(size.sillHeight, Math.max(0, wall.height.value - 400))
    return this.add({
      type: 'opening', id: newId('o'), existence: meta(), hostWall: wallId, kind: val(kind), offset: val(spot(width)!),
      width: val(width), height: val(Math.min(size.height, wall.height.value - sill)), sillHeight: val(sill),
      hinge: hinge ? val(hinge) : null,
    } satisfies Opening)
  }

  box(kind: FixedKind | { stairTo: string }, a: Point, b: Point, height: number): string {
    const [x0, x1] = [Math.min(a.x, b.x), Math.max(a.x, b.x)].map(Math.round) as [number, number]
    const [y0, y1] = [Math.min(a.y, b.y), Math.max(a.y, b.y)].map(Math.round) as [number, number]
    if (x1 - x0 < 50 || y1 - y0 < 50) throw new UserError('Die Fläche ist zu klein. Bitte zwei gegenüberliegende Ecken wählen.')
    const outline = val([{ x: x0, y: y0 }, { x: x1, y: y0 }, { x: x1, y: y1 }, { x: x0, y: y1 }])
    if (typeof kind === 'object')
      return this.add({ type: 'stair', id: newId('t'), existence: meta(), fromLevel: this.level.id, toLevel: kind.stairTo, outline })
    return this.add({
      type: 'fixed_element', id: newId('f'), existence: meta(), kind: val(kind), outline, height: val(height), baseHeight: val(0),
    })
  }

  measure(first: Ref, second: Ref, value: number, kind: 'distance' | 'height' = 'distance') {
    return this.add({
      type: 'measurement', id: newId('d'), existence: meta(), kind, first, second, value: val(value), status: 'active',
    })
  }
}

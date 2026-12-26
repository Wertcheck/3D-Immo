import type { Level, Node, Opening, Point, Space, Wall } from './types'

/** Fang der Raumbegrenzung an T-Stössen, wie `NODE_SNAP_MM` in immo_model. */
export const ON_WALL_MM = 5

export const sub = (a: Point, b: Point): Point => ({ x: a.x - b.x, y: a.y - b.y })
export const add = (a: Point, b: Point, k = 1): Point => ({ x: a.x + b.x * k, y: a.y + b.y * k })
export const dot = (a: Point, b: Point) => a.x * b.x + a.y * b.y
export const cross = (a: Point, b: Point) => a.x * b.y - a.y * b.x
export const dist = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y)
export const lerp = (a: Point, b: Point, t: number): Point => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t })
export const round = (p: Point): Point => ({ x: Math.round(p.x) + 0, y: Math.round(p.y) + 0 })
export const same = (a: Point, b: Point) => a.x === b.x && a.y === b.y
export const unit = (a: Point): Point => {
  const n = Math.hypot(a.x, a.y) || 1
  return { x: a.x / n, y: a.y / n }
}

export const signedArea = (ring: Point[]) =>
  ring.reduce((sum, p, i) => sum + cross(p, ring[(i + 1) % ring.length]!), 0) / 2

/** Lot auf die Strecke a-b: Anteil 0..1 und Abstand. */
export function project(p: Point, a: Point, b: Point) {
  const d = sub(b, a)
  const t = Math.max(0, Math.min(1, dot(sub(p, a), d) / (dot(d, d) || 1)))
  const at = lerp(a, b, t)
  return { t, at, distance: dist(p, at) }
}

export function inside(p: Point, ring: Point[]): boolean {
  let hit = false
  ring.forEach((a, i) => {
    const b = ring[(i + 1) % ring.length]!
    if (a.y > p.y !== b.y > p.y && p.x < a.x + ((p.y - a.y) * (b.x - a.x)) / (b.y - a.y)) hit = !hit
  })
  return hit
}
export const insideRings = (p: Point, rings: Point[][]) =>
  rings.length > 0 && inside(p, rings[0]!) && !rings.slice(1).some((hole) => inside(p, hole))

/** Schnitt zweier Strecken im Inneren beider; sonst null. */
export function crossing(a: Point, b: Point, c: Point, d: Point): Point | null {
  const [r, s] = [sub(b, a), sub(d, c)]
  const k = cross(r, s)
  if (Math.abs(k) < 1e-9) return null
  const t = cross(sub(c, a), s) / k
  const u = cross(sub(c, a), r) / k
  return t > 0 && t < 1 && u > 0 && u < 1 ? lerp(a, b, t) : null
}

/** Punkt für eine Beschriftung: möglichst weit weg von den Wänden. */
export function labelPoint(rings: Point[][]): Point {
  const outer = rings[0]!
  const xs = outer.map((p) => p.x)
  const ys = outer.map((p) => p.y)
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
  let best = { p: { x: (x0 + x1) / 2, y: (y0 + y1) / 2 }, d: -1 }
  const steps = 12
  for (let i = 1; i < steps; i++)
    for (let j = 1; j < steps; j++) {
      const p = { x: x0 + ((x1 - x0) * i) / steps, y: y0 + ((y1 - y0) * j) / steps }
      if (!insideRings(p, rings)) continue
      let d = Infinity
      for (const ring of rings) ring.forEach((a, k) => (d = Math.min(d, project(p, a, ring[(k + 1) % ring.length]!).distance)))
      // leichte Vorliebe für die Mitte hält die Beschriftung ruhig
      d -= 0.05 * dist(p, { x: (x0 + x1) / 2, y: (y0 + y1) / 2 })
      if (d > best.d) best = { p, d }
    }
  return best.p
}

export class Index {
  nodes: Map<string, Node>
  walls: Map<string, Wall>
  constructor(readonly level: Level) {
    this.nodes = new Map(level.nodes.map((n) => [n.id, n]))
    this.walls = new Map(level.walls.map((w) => [w.id, w]))
  }
  at(nodeId: string): Point {
    return this.nodes.get(nodeId)?.position.value ?? { x: 0, y: 0 }
  }
  axis(wall: Wall): [Point, Point] {
    return [this.at(wall.startNode), this.at(wall.endNode)]
  }
  length(wall: Wall): number {
    return dist(...this.axis(wall))
  }
  ends(opening: Opening): [Point, Point] | null {
    const wall = this.walls.get(opening.hostWall)
    if (!wall) return null
    const [a, b] = this.axis(wall)
    const d = unit(sub(b, a))
    return [add(a, d, opening.offset.value), add(a, d, opening.offset.value + opening.width.value)]
  }
  /** Achspolygon des Raums. */
  rings(space: Space): Point[][] {
    return space.boundary.value.map((ring) => ring.map((s) => this.at(s.fromNode)))
  }
}

/** Wandfläche links und rechts der Achse, jeweils nach aussen positiv. */
export function insets(wall: Wall): [left: number, right: number] {
  const t = wall.thickness.value
  return wall.alignment.value === 'center' ? [t / 2, t / 2] : wall.alignment.value === 'left' ? [t, 0] : [0, t]
}

// --- Wandanschlüsse: gleiche Regeln und Namen wie common.py, walls.py und spaces.py in immo_geometry ---

/** Wandflucht: ein Punkt darauf und die Richtung vom Knoten weg. */
interface Line { p: Point; d: Point }
/** Sinus, unter dem zwei Wände als fluchtend gelten (rund 3 Grad), und unter dem Spitzen keinen brauchbaren Schnitt haben. */
const [STRAIGHT, PARALLEL] = [0.05, 0.01]
/** Aussenspitze höchstens so viele Wanddicken lang. */
const SPIKE = 2
const MARGIN_MM = 1
const SLIVER = 2
const STEP_PULL_MM = 5

const foot = (node: Point, { p, d }: Line) => add(p, d, dot(sub(node, p), d))

/** Schnitt zweier Wandfluchten und sein Abstand vom Knoten entlang beider Wände; null: fluchtend. */
function meet(node: Point, a: Line, b: Line, limit = STRAIGHT): [at: Point, alongA: number, alongB: number] | null {
  const k = cross(a.d, b.d)
  if (Math.abs(k) < limit) return null
  const from = foot(node, a)
  const v = sub(foot(node, b), from)
  const along = cross(v, b.d) / k
  return [add(from, a.d, along), along, cross(v, a.d) / k]
}
/** Kleiner Knick, dessen Fluchten sich erst weit neben dem Knoten treffen (verschiedene Dicke oder Lage): Es bleibt ein Absatz. */
function isStep(node: Point, a: Line, b: Line): boolean {
  if (dot(a.d, b.d) >= 0) return false
  const found = meet(node, a, b)
  if (!found) return true
  const reach = Math.max(dist(foot(node, a), node), dist(foot(node, b), node))
  return Math.max(Math.abs(found[1]), Math.abs(found[2])) > reach + MARGIN_MM
}
/** Enden beider Fluchten auf der Winkelhalbierenden durch den Knoten. */
function step(node: Point, a: Line, b: Line): [Point, Point] {
  const w = { x: b.d.y - a.d.y, y: a.d.x - b.d.x }
  const end = ({ p, d }: Line) => add(node, w, cross(sub(p, node), d) / cross(w, d))
  const [p, q] = [end(a), end(b)]
  return dist(p, q) < MARGIN_MM ? [p, p] : [p, q]
}
const spikeTip = (node: Point, a: Line, b: Line, reach: number) => add(node, unit(add(a.d, b.d)), -reach)

/** Ausschnitt einer Öffnung längs der Wandachse. */
export interface Cut { opening: Opening; u0: number; u1: number }
/** Wandkörper im Grundriss. `ends` sind die Punktfolgen um beide Wandenden: am Anfang von links nach rechts, am Ende umgekehrt. */
export interface Footprint {
  outline: Point[]
  ends: [start: Point[], end: Point[]]
  cuts: Cut[]
  /** Öffnungen, die in den Eckbereich reichen und deshalb kürzer oder gar nicht ausgeschnitten sind. */
  clipped: Opening[]
}
interface Arm { id: string; out: boolean; d: Point; left: number; right: number; length: number }
interface End { right: Point[]; left: Point[]; center: Point }

const flank = (node: Point, a: Arm, side: number): Line => ({ p: add(node, { x: -a.d.y, y: a.d.x }, side), d: a.d })

/** Anschluss der linken Seite von a an die rechte Seite des nächsten Arms b, je von der Wand zum Knoten. */
function gap(node: Point, a: Arm, b: Arm, stepped: boolean): [Point[], Point[]] {
  const [one, two] = [flank(node, a, a.left), flank(node, b, b.right)]
  if (stepped || isStep(node, one, two)) {
    const [p, q] = step(node, one, two)
    if (stepped || p === q) return [[p], [q]]
    // die weiter aussen liegende Wand schliesst den Absatz
    return Math.abs(a.left) > Math.abs(b.right) ? [[p, q], [q]] : [[p], [q, p]]
  }
  const found = meet(node, one, two)
  // übereinander oder zu kurz: jede Wand für sich
  if (!found || found[1] > a.length / 2 || found[2] > b.length / 2) return [[one.p], [two.p]]
  const reach = Math.max(a.left - a.right, b.left - b.right)
  if (Math.min(found[1], found[2]) < -SPIKE * reach) {
    const tip = spikeTip(node, one, two, reach)
    return [[one.p, tip], [two.p, tip]]
  }
  return [[found[0]], [found[0]]]
}

const average = (points: Point[]) => points.reduce((sum, p) => add(sum, p, 1 / points.length), { x: 0, y: 0 })

function wallEnds(index: Index): Map<string, End> {
  const arms = new Map<string, Arm[]>()
  const push = (node: string, arm: Arm) => arms.set(node, [...(arms.get(node) ?? []), arm])
  for (const wall of index.level.walls) {
    const length = index.length(wall)
    if (!length) continue
    const [a, b] = index.axis(wall)
    const [l, r] = insets(wall)
    push(wall.startNode, { id: wall.id, out: true, d: unit(sub(b, a)), left: l, right: -r, length })
    push(wall.endNode, { id: wall.id, out: false, d: unit(sub(a, b)), left: r, right: -l, length })
  }
  const result = new Map<string, End>()
  for (const [id, around] of arms) {
    const node = index.at(id)
    around.sort((a, b) => Math.atan2(a.d.y, a.d.x) - Math.atan2(b.d.y, b.d.x) || (a.id < b.id ? -1 : 1))
    const ends = around.map((): End => ({ right: [], left: [], center: node }))
    if (around.length === 1) {
      const a = around[0]!
      ends[0] = { right: [flank(node, a, a.right).p], left: [flank(node, a, a.left).p], center: node }
    } else {
      // zu zweit entscheidet eine Seite für beide, damit der Schnitt gerade bleibt
      const stepped = around.length === 2 && [[0, 1], [1, 0]].some(([i, k]) =>
        isStep(node, flank(node, around[i!]!, around[i!]!.left), flank(node, around[k!]!, around[k!]!.right)))
      around.forEach((a, k) => {
        const next = (k + 1) % around.length
        ;[ends[k]!.left, ends[next]!.right] = gap(node, a, around[next]!, stepped)
      })
    }
    const shared = new Map(ends.flatMap((e) => [e.right.at(-1)!, e.left.at(-1)!]).map((p) => [`${p.x}|${p.y}`, p]))
    // wer einen Absatz schliesst, braucht den gemeinsamen Punkt auf seiner Seite davon
    const pull = around.reduce((sum, a, k) => (ends[k]!.left.length + ends[k]!.right.length > 2 ? add(sum, a.d, STEP_PULL_MM) : sum), { x: 0, y: 0 })
    around.forEach((a, k) => {
      const end = ends[k]!
      end.center = add(average(around.length < 3 ? [end.right.at(-1)!, end.left.at(-1)!] : [...shared.values()]), pull)
      result.set(`${a.id}|${a.out}`, end)
    })
  }
  return result
}

/** Alle Dreiecke vom Mittelpunkt aus sind positiv. */
const fans = (center: Point, ring: Point[]) =>
  ring.every((p, i) => !i || cross(sub(ring[i - 1]!, center), sub(p, center)) > SLIVER)

/** Wandkörper mit angeschlossenen Ecken und den Ausschnitten ihrer Öffnungen. */
export function footprints(index: Index): Map<string, Footprint> {
  const ends = wallEnds(index)
  const result = new Map<string, Footprint>()
  for (const wall of index.level.walls) {
    const [a, b] = index.axis(wall)
    const length = index.length(wall)
    const [one, two] = [ends.get(`${wall.id}|true`), ends.get(`${wall.id}|false`)]
    if (!one || !two) {
      result.set(wall.id, { outline: [], ends: [[], []], cuts: [], clipped: [] })
      continue
    }
    const d = unit(sub(b, a))
    const [left, right] = [insets(wall)[0], -insets(wall)[1]]
    const at = (u: number, v: number) => ({ x: a.x + d.x * u - d.y * v, y: a.y + d.y * u + d.x * v })
    const local = (p: Point) => ({ x: dot(sub(p, a), d), y: cross(d, sub(p, a)) })
    // am Ende ist die Blickrichtung umgekehrt: links vom Knoten aus ist rechts in Wandrichtung
    let start = [...one.left, one.center, ...[...one.right].reverse()]
    let end = [...two.left, two.center, ...[...two.right].reverse()]
    let low = Math.max(...start.map((p) => local(p).x))
    let high = Math.min(...end.map((p) => local(p).x))
    const middle = (low + high) / 2
    if (high - low < 4 * MARGIN_MM
      || !fans(one.center, [...[...one.right].reverse(), at(middle, right), at(middle, left), ...one.left])
      || !fans(two.center, [...[...two.right].reverse(), at(middle, left), at(middle, right), ...two.left])) {
      ;[low, high] = [0, length]
      start = [left, (left + right) / 2, right].map((v) => at(0, v))
      end = [right, (left + right) / 2, left].map((v) => at(length, v))
    }
    const [cuts, clipped]: [Cut[], Opening[]] = [[], []]
    for (const o of index.level.openings.filter((x) => x.hostWall === wall.id).sort((x, y) => x.offset.value - y.offset.value)) {
      const [u0, u1] = [Math.max(o.offset.value, low + MARGIN_MM), Math.min(o.offset.value + o.width.value, high - MARGIN_MM)]
      if (u1 - u0 >= MARGIN_MM) cuts.push({ opening: o, u0, u1 })
      if (u1 - u0 < o.width.value - 2 * MARGIN_MM) clipped.push(o)
    }
    result.set(wall.id, { outline: [...start, ...end], ends: [start, end], cuts, clipped })
  }
  return result
}

/** Öffnungen, die wegen einer Wandecke schmaler dargestellt werden oder fehlen: gezeichnete Breite in mm. */
export function clippedOpenings(index: Index): Map<string, number> {
  return new Map([...footprints(index).values()].flatMap((f) =>
    f.clipped.map((o) => {
      const cut = f.cuts.find((c) => c.opening === o)
      return [o.id, cut ? Math.round(cut.u1 - cut.u0) : 0] as const
    })))
}

/** Raumseitige Wandfläche in Umlaufrichtung, der Raum liegt links. */
interface Inner { p: Point; d: Point; back: number; joint: Point; alone: boolean }
const innerLine = (s: Inner, sign: 1 | -1, offset = 0): Line =>
  ({ p: add(s.p, { x: s.d.y, y: -s.d.x }, offset), d: { x: s.d.x * sign, y: s.d.y * sign } })

/** Übergang von a zu b wie im Wandkörper: Schnittpunkt, Absatz am Knoten oder gekappte Spitze. */
function corner(a: Inner, b: Inner): Point[] | null {
  const [one, two, n] = [innerLine(a, -1), innerLine(b, 1), b.joint]
  if (isStep(n, one, two) || (b.alone && isStep(n, innerLine(a, -1, a.back), innerLine(b, 1, b.back)))) return step(n, one, two)
  const found = meet(n, one, two, PARALLEL)
  const reach = Math.max(a.back, b.back)
  if (cross(a.d, b.d) < 0 && (!found || Math.min(found[1], found[2]) < -SPIKE * reach)) return [foot(n, one), spikeTip(n, one, two, reach), foot(n, two)]
  return found && [found[0]]
}
/** Rundet halbe mm zur geraden Zahl wie Python. */
const even = ({ x, y }: Point): Point => ({ x: halfEven(x), y: halfEven(y) })
const halfEven = (v: number) => (Math.abs(v % 1) === 0.5 ? 2 * Math.round(v / 2) : Math.round(v)) + 0
/** Schneidet die Wandfluchten; Abschnitte, die zwischen dicken Wänden verschwinden, entfallen. */
function inset(sides: Inner[]): Point[] {
  while (sides.length >= 3) {
    const corners = sides.map((s, k) => corner(sides.at(k - 1)!, s))
    if (!corners.every((c) => c !== null)) return []
    const rest = sides.map((s, k) => dot(sub(corners[(k + 1) % corners.length]![0]!, corners[k]!.at(-1)!), s.d))
    const worst = rest.indexOf(Math.min(...rest))
    if (rest[worst]! >= 0) return corners.flat().map(even).filter((p, k, all) => !same(p, all.at(k - 1)!))
    sides.splice(worst, 1)
  }
  return []
}

// --- Prüfungen auf ganzen mm wie in immo_model.geometry ---

const turn = (o: Point, a: Point, b: Point) => cross(sub(a, o), sub(b, o))
const between = (p: Point, a: Point, b: Point) => turn(a, b, p) === 0
  && Math.min(a.x, b.x) <= p.x && p.x <= Math.max(a.x, b.x) && Math.min(a.y, b.y) <= p.y && p.y <= Math.max(a.y, b.y)
/** Wahr auch bei Berührung. */
const meets = (a: Point, b: Point, c: Point, d: Point) =>
  (turn(c, d, a) * turn(c, d, b) < 0 && turn(a, b, c) * turn(a, b, d) < 0) || between(a, c, d) || between(b, c, d) || between(c, a, b) || between(d, a, b)
const edges = (ring: Point[]) => ring.map((p, i) => [p, ring[(i + 1) % ring.length]!] as const)

function isSimple(ring: Point[]): boolean {
  if (ring.length < 3 || new Set(ring.map((p) => `${p.x}|${p.y}`)).size < ring.length || !signedArea(ring)) return false
  const all = edges(ring)
  // Nachbarkanten teilen einen Punkt, dürfen aber nicht aufeinander zurücklaufen
  return all.every(([a, b], i) => all.slice(i + 1).every(([c, d], k) =>
    k === 0 ? !between(d, a, b) && !between(a, c, d)
      : i === 0 && k === all.length - 2 ? !between(c, a, b) && !between(b, c, d)
        : !meets(a, b, c, d)))
}
const touch = (one: Point[], two: Point[]) => edges(one).some(([a, b]) => edges(two).some(([c, d]) => meets(a, b, c, d)))
const within = (p: Point, ring: Point[]) => !edges(ring).some(([a, b]) => between(p, a, b)) && inside(p, ring)

/** Innenfläche zwischen den Wandflächen wie `inner_region` in immo_geometry, ohne Mauernischen: aussen, dann Löcher.
 *  Leer, wenn sie sich nicht bilden lässt; dann fehlen Fläche und Boden auch im Export. */
export function spaceRegion(index: Index, space: Space): Point[][] {
  const joined = new Map<string, number>()
  for (const w of index.level.walls) for (const n of [w.startNode, w.endNode]) joined.set(n, (joined.get(n) ?? 0) + 1)
  const region: Point[][] = []
  for (const [number, ring] of space.boundary.value.entries()) {
    const sides: Inner[] = []
    let last = ''
    for (const [k, s] of ring.entries()) {
      const [wall, before] = [index.walls.get(s.wallId), index.walls.get(ring.at(k - 1)!.wallId)]
      if (!wall || !before) return []
      const key = `${s.wallId}|${s.side}`
      if (key === last) continue
      last = key
      const [a, b] = index.axis(wall)
      const [axis, sign] = [unit(sub(b, a)), s.side === 'left' ? 1 : -1]
      const d = { x: axis.x * sign, y: axis.y * sign }
      const [l, r] = insets(wall)
      sides.push({
        p: add(a, { x: -d.y, y: d.x }, s.side === 'left' ? l : r), d, back: l + r, joint: index.at(s.fromNode),
        alone: joined.get(s.fromNode) === 2 && before !== wall && [before, wall].every((w) => w.startNode === s.fromNode || w.endNode === s.fromNode),
      })
    }
    if (ring.length > 1 && `${ring[0]!.wallId}|${ring[0]!.side}` === last) sides.shift()
    const points = inset(sides)
    if (!isSimple(points) || signedArea(points) > 0 !== (number === 0)) return []
    region.push(points)
  }
  const [outer, ...holes] = region
  const apart = (h: Point[], k: number) => !touch(outer!, h) && within(h[0]!, outer!)
    && holes.slice(0, k).every((o) => !touch(h, o) && !within(h[0]!, o) && !within(o[0]!, h))
  return holes.every(apart) ? region : []
}
/** Fläche in mm²; 0: nicht bestimmbar. */
export const spaceArea = (index: Index, space: Space) => Math.floor(spaceRegion(index, space).reduce((sum, ring) => sum + signedArea(ring), 0))
/** Räume, deren Fläche sich nicht berechnen lässt. */
export const vagueSpaces = (level: Level) => {
  const index = new Index(level)
  return level.spaces.filter((s) => !spaceRegion(index, s).length)
}

/** Aussenmasse einschliesslich der Wände. */
export function extent(level: Level): { w: number; h: number } | null {
  const points = [...footprints(new Index(level)).values()].flatMap((f) => f.outline)
  if (!points.length) return null
  const [xs, ys] = [points.map((p) => p.x), points.map((p) => p.y)]
  return { w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) }
}

export function bounds(level: Level): { x0: number; y0: number; x1: number; y1: number } | null {
  const points = [
    ...level.nodes.map((n) => n.position.value),
    ...level.fixedElements.flatMap((f) => f.outline.value), ...level.stairs.flatMap((s) => s.outline.value),
  ]
  if (!points.length) return null
  const xs = points.map((p) => p.x)
  const ys = points.map((p) => p.y)
  return { x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys) }
}

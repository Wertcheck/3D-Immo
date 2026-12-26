/** Dreiecke aus dem Building Model. Eingabe mm mit z oben, Ausgabe Meter mit y oben (wie glTF). */
import { ShapeUtils, Vector2 } from 'three'
import { add, dot, footprints, Index, insets, insideRings, signedArea, sub, unit } from './geometry'
import type { Building, Level, Point, Wall } from './types'

export type Rgb = readonly [number, number, number]
export interface MeshData { positions: Float32Array; normals: Float32Array; colors: Float32Array }
type V = readonly [number, number, number]

/** sRGB-Hex nach linear, wie three es in Eckpunktfarben erwartet. */
export function rgb(hex: string): Rgb {
  const v = parseInt(hex.slice(1), 16)
  const f = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
  return [f((v >> 16) / 255), f(((v >> 8) & 255) / 255), f((v & 255) / 255)]
}
export const shade = (c: Rgb, k: number): Rgb => [Math.min(1, c[0] * k), Math.min(1, c[1] * k), Math.min(1, c[2] * k)]

export class Builder {
  private p: number[] = []
  private n: number[] = []
  private c: number[] = []

  tri(a: V, b: V, c: V, color: Rgb) {
    const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]] as const
    const v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]] as const
    const n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]] as const
    const length = Math.hypot(...n)
    if (length < 1e-6) return
    for (const [x, y, z] of [a, b, c]) {
      this.p.push(x / 1000, z / 1000, -y / 1000)
      this.n.push(n[0] / length, n[2] / length, -n[1] / length)
      this.c.push(...color)
    }
  }
  quad(a: V, b: V, c: V, d: V, color: Rgb) {
    this.tri(a, b, c, color)
    this.tri(a, c, d, color)
  }
  /** Senkrechtes Rechteck; sichtbar von rechts in Laufrichtung a -> b. */
  upright(a: Point, b: Point, z0: number, z1: number, color: Rgb) {
    if (z1 > z0) this.quad([a.x, a.y, z0], [b.x, b.y, z0], [b.x, b.y, z1], [a.x, a.y, z1], color)
  }
  /** Waagrechte Fläche mit Löchern. */
  flat(rings: Point[][], z: number, up: boolean, color: Rgb) {
    const [outer, ...holes] = rings.map((r, i) => {
      const list = r.map((p) => new Vector2(p.x, p.y))
      return signedArea(r) > 0 === (i === 0) ? list : list.reverse()
    })
    if (!outer || outer.length < 3) return
    const all = [outer, ...holes].flat()
    for (const [i, j, k] of ShapeUtils.triangulateShape(outer, holes) as [number, number, number][]) {
      const [a, b, c] = [all[i]!, all[j]!, all[k]!].map((p) => [p.x, p.y, z] as V) as [V, V, V]
      const ccw = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) > 0
      if (ccw === up) this.tri(a, b, c, color)
      else this.tri(a, c, b, color)
    }
  }
  /** Körper über einem Umriss. */
  prism(outline: Point[], z0: number, z1: number, color: Rgb, top: Rgb = color) {
    const ring = signedArea(outline) > 0 ? outline : [...outline].reverse()
    ring.forEach((a, i) => this.upright(a, ring[(i + 1) % ring.length]!, z0, z1, color))
    this.flat([ring], z1, true, top)
    this.flat([ring], z0, false, color)
  }
  box(x0: number, y0: number, z0: number, x1: number, y1: number, z1: number, color: Rgb) {
    this.prism([{ x: x0, y: y0 }, { x: x1, y: y0 }, { x: x1, y: y1 }, { x: x0, y: y1 }], z0, z1, color)
  }
  /** Quader längs einer Richtung: von u0 bis u1 auf der Achse, v0 bis v1 quer (links positiv). */
  beam(o: Point, d: Point, u0: number, u1: number, v0: number, v1: number, z0: number, z1: number, color: Rgb) {
    const at = (u: number, v: number) => ({ x: o.x + d.x * u - d.y * v, y: o.y + d.y * u + d.x * v })
    this.prism([at(u0, v0), at(u1, v0), at(u1, v1), at(u0, v1)], z0, z1, color)
  }
  /** Stehender Zylinder oder Kegelstumpf. */
  round(x: number, y: number, z0: number, z1: number, rx: number, color: Rgb, top = rx, ry = rx, sides = 14) {
    const at = (i: number, k: number): Point => {
      const a = (i / sides) * Math.PI * 2
      return { x: x + Math.cos(a) * rx * k, y: y + Math.sin(a) * ry * k }
    }
    const k = top / rx
    for (let i = 0; i < sides; i++) {
      const [a, b, c, d] = [at(i, 1), at(i + 1, 1), at(i + 1, k), at(i, k)]
      this.quad([a.x, a.y, z0], [b.x, b.y, z0], [c.x, c.y, z1], [d.x, d.y, z1], color)
    }
    const ring = (f: number) => Array.from({ length: sides }, (_, i) => at(i, f))
    this.flat([ring(1)], z0, false, color)
    if (k > 0.02) this.flat([ring(k)], z1, true, color)
  }
  data(): MeshData {
    return { positions: new Float32Array(this.p), normals: new Float32Array(this.n), colors: new Float32Array(this.c) }
  }
  get empty() {
    return this.p.length === 0
  }
}

const C = {
  wall: rgb('#f2efe9'), outside: rgb('#e4dfd5'), cut: rgb('#5b6462'), floor: rgb('#cfb48f'), bath: rgb('#c9ced0'),
  ceiling: rgb('#fafaf8'), frame: rgb('#fbfbfa'), leaf: rgb('#e9e4da'), glass: rgb('#a9cfe0'), stair: rgb('#b89a75'),
  fixed: rgb('#b9b4aa'), kitchen: rgb('#dcdad5'), worktop: rgb('#5d5650'), sanitary: rgb('#fbfbfb'),
}

export interface MeshOptions {
  /** Wände in dieser Höhe abschneiden. */
  cut?: number
  /** Schlüssel `wall:<id>:<left|right>`, `floor:<raum>`, `ceiling:<raum>`. */
  surfaces?: ReadonlyMap<string, Rgb>
}
export interface LevelMesh { solid: MeshData; ceiling: MeshData; glass: MeshData }

function wallMesh(out: Builder, glass: Builder, index: Index, wall: Wall, foot: ReturnType<typeof footprints>, o: MeshOptions) {
  const f = foot.get(wall.id)!
  const [a, b] = index.axis(wall)
  const d = unit(sub(b, a))
  const height = Math.min(wall.height.value, o.cut ?? Infinity)
  const [left, right] = insets(wall)
  const sides = new Set(index.level.spaces.flatMap((s) => s.boundary.value.flat().filter((x) => x.wallId === wall.id).map((x) => x.side)))
  const color = (side: 'left' | 'right') =>
    o.surfaces?.get(`wall:${wall.id}:${side}`) ?? (sides.size && !sides.has(side) ? C.outside : C.wall)
  const holes = f.cuts.map(({ opening: x, u0, u1 }) => ({
    x, u0, u1, z0: Math.min(x.sillHeight.value, height), z1: Math.min(x.sillHeight.value + x.height.value, height),
  }))

  const face = (p: Point, q: Point, back: boolean, tone: Rgb) => {
    // Lage auf der Achse; `back`: Fläche läuft gegen die Achsrichtung
    const [u0, u1] = [dot(sub(p, a), d), dot(sub(q, a), d)]
    const at = (u: number) => add(p, d, u - u0)
    const cuts = [u0, u1, ...holes.flatMap((h) => [h.u0, h.u1])]
      .filter((u) => u >= Math.min(u0, u1) && u <= Math.max(u0, u1)).sort((x, y) => (back ? y - x : x - y))
    for (let i = 1; i < cuts.length; i++) {
      const [s, e] = [cuts[i - 1]!, cuts[i]!]
      const hole = holes.find((h) => (s + e) / 2 > h.u0 && (s + e) / 2 < h.u1)
      if (!hole) out.upright(at(s), at(e), 0, height, tone)
      else {
        out.upright(at(s), at(e), 0, hole.z0, tone)
        out.upright(at(s), at(e), hole.z1, height, tone)
      }
    }
  }
  const [start, end] = f.ends
  face(start.at(-1)!, end[0]!, false, color('right'))
  face(end.at(-1)!, start[0]!, true, color('left'))
  for (const chain of f.ends) for (let i = 1; i < chain.length; i++) out.upright(chain[i - 1]!, chain[i]!, 0, height, C.wall)
  out.flat([f.outline], height, true, o.cut !== undefined && o.cut < wall.height.value ? C.cut : C.wall)

  const at = (u: number, v: number): Point => ({ x: a.x + d.x * u - d.y * v, y: a.y + d.y * u + d.x * v })
  const level = (h: (typeof holes)[number], z: number, up: boolean) => {
    const [p, q, r, s] = [at(h.u0, -right), at(h.u1, -right), at(h.u1, left), at(h.u0, left)].map((k): V => [k.x, k.y, z]) as [V, V, V, V]
    if (up) out.quad(p, q, r, s, C.frame)
    else out.quad(s, r, q, p, C.wall)
  }
  for (const h of holes) {
    if (h.z1 <= h.z0) continue
    out.upright(at(h.u0, -right), at(h.u0, left), h.z0, h.z1, C.wall)
    out.upright(at(h.u1, left), at(h.u1, -right), h.z0, h.z1, C.wall)
    level(h, h.z0 + 1, true)
    if (h.z1 < height) level(h, h.z1, false)
    const kind = h.x.kind.value
    if (kind === 'passage') continue
    const open = h.z1 < h.x.sillHeight.value + h.x.height.value
    const mid = (left - right) / 2
    const w = kind === 'window' ? 55 : 45
    const [v0, v1] = kind === 'window' ? [mid - 35, mid + 35] : [-right - 12, left + 12]
    out.beam(a, d, h.u0, h.u0 + w, v0, v1, h.z0, h.z1, C.frame)
    out.beam(a, d, h.u1 - w, h.u1, v0, v1, h.z0, h.z1, C.frame)
    if (!open) out.beam(a, d, h.u0 + w, h.u1 - w, v0, v1, h.z1 - w, h.z1, C.frame)
    if (kind === 'window') {
      out.beam(a, d, h.u0 + w, h.u1 - w, v0, v1, h.z0 + 2, h.z0 + w, C.frame)
      if (h.u1 - h.u0 > 1000) out.beam(a, d, (h.u0 + h.u1) / 2 - 30, (h.u0 + h.u1) / 2 + 30, v0, v1, h.z0 + w, h.z1 - w, C.frame)
      glass.upright(at(h.u0 + w, mid), at(h.u1 - w, mid), h.z0 + w, h.z1, C.glass)
    } else if (h.x.hinge) {
      // Türblatt offen stehend, damit Durchgänge begehbar wirken
      const [end, side] = h.x.hinge.value.split('_') as ['start' | 'end', 'left' | 'right']
      const swing = side === 'left' ? 1 : -1
      const pivot = at(end === 'start' ? h.u0 + w : h.u1 - w, side === 'left' ? left : -right)
      out.beam(pivot, { x: -d.y * swing, y: d.x * swing }, 0, h.u1 - h.u0 - 2 * w, -20, 20, 10, h.z1 - w, C.leaf)
    }
  }
}

function stairs(out: Builder, outline: Point[], rise: number, cut: number) {
  // Stufen längs der längeren Seite des Umrisses
  const [a, b, c] = outline as [Point, Point, Point]
  if (!a || !b || !c) return
  const [p, q] = [Math.hypot(b.x - a.x, b.y - a.y), Math.hypot(c.x - b.x, c.y - b.y)]
  const [from, dir, length, width] = p >= q ? [a, unit(sub(b, a)), p, q] : [b, unit(sub(c, b)), q, p]
  const steps = Math.max(3, Math.min(30, Math.round(rise / 180)))
  for (let i = 0; i < steps; i++) {
    const z = (rise * (i + 1)) / steps
    if (z > cut) break
    out.beam(from, dir, (length * i) / steps, (length * (i + 1)) / steps, 0, width, Math.max(0, z - rise / steps - 60), z, C.stair)
  }
}

export function levelMesh(building: Building, level: Level, options: MeshOptions = {}): LevelMesh {
  const index = new Index(level)
  const [solid, ceiling, glass] = [new Builder(), new Builder(), new Builder()]
  const foot = footprints(index)
  for (const wall of level.walls) if (index.length(wall) > 0) wallMesh(solid, glass, index, wall, foot, options)
  const wells = building.levels.flatMap((l) => l.stairs).filter((s) => s.toLevel === level.id).map((s) => s.outline.value)
  for (const s of level.spaces) {
    const rings = index.rings(s)
    const open = wells.filter((w) => w.every((p) => insideRings(p, rings)))
    solid.flat([...rings, ...open], 0, true,
      options.surfaces?.get(`floor:${s.id}`) ?? (['bath', 'kitchen'].includes(s.usage.value) ? C.bath : C.floor))
    ceiling.flat(rings, level.defaultHeight.value, false, options.surfaces?.get(`ceiling:${s.id}`) ?? C.ceiling)
  }
  const cut = options.cut ?? Infinity
  for (const f of level.fixedElements) {
    const [z0, z1] = [f.baseHeight.value, f.baseHeight.value + f.height.value]
    const kind = f.kind.value
    const tone = kind === 'kitchen' ? C.kitchen : kind === 'sanitary' || kind === 'radiator' ? C.sanitary : C.fixed
    if (z0 < cut) solid.prism(f.outline.value, z0, Math.min(z1, cut), tone, z1 > cut ? C.cut : kind === 'kitchen' ? C.worktop : tone)
  }
  for (const s of level.stairs) {
    const to = building.levels.find((l) => l.id === s.toLevel)
    const rise = Math.abs((to?.elevation.value ?? 0) - level.elevation.value) || level.defaultHeight.value + 250
    stairs(solid, s.outline.value, rise, cut)
  }
  return { solid: solid.data(), ceiling: ceiling.data(), glass: glass.data() }
}

/** Kollision beim Begehen: Wände ohne Türen und Durchgänge, feste Einbauten. Strecken mit halber Dicke in mm. */
export interface Barrier { a: Point; b: Point; half: number }
export function barriers(level: Level): Barrier[] {
  const index = new Index(level)
  const foot = footprints(index)
  const out: Barrier[] = []
  for (const wall of level.walls) {
    const [a, b] = index.axis(wall)
    const d = unit(sub(b, a))
    const [l, r] = insets(wall)
    const shift = (l - r) / 2
    const at = (u: number) => add(add(a, d, u), { x: -d.y, y: d.x }, shift)
    let start = 0
    const doors = foot.get(wall.id)!.cuts.filter(({ opening: o }) => o.kind.value !== 'window' && o.sillHeight.value < 300)
    for (const { u0, u1 } of doors) {
      if (u0 > start) out.push({ a: at(start), b: at(u0), half: (l + r) / 2 })
      start = u1
    }
    const end = index.length(wall)
    if (end > start) out.push({ a: at(start), b: at(end), half: (l + r) / 2 })
  }
  for (const f of level.fixedElements)
    if (f.baseHeight.value < 1500)
      f.outline.value.forEach((p, i, all) => out.push({ a: p, b: all[(i + 1) % all.length]!, half: 0 }))
  return out
}

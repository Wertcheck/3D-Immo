/** Rechnen mit Varianten ohne React. */
import type { Catalog, CatalogItem, FurnitureInstance, InteriorOp, LightFixture, ObjectBox, Pose, Resolved, SurfaceTarget, Variant, VariantState } from '../api/interior'
import { add, cross, dist, dot, Index, insets, inside, sub, unit } from '../model/geometry'
import type { Level, Point } from '../model/types'
import type { Form } from '../model/furniture'
import type { Placed } from '../scene/parts'

export type Thing = { spaceId: string; light: false; it: FurnitureInstance } | { spaceId: string; light: true; it: LightFixture }

export const things = (v: Variant): Thing[] => Object.entries(v.rooms).flatMap(([spaceId, room]) => [
  ...room.furniture.map((it) => ({ spaceId, light: false as const, it })), ...room.lights.map((it) => ({ spaceId, light: true as const, it })),
])

const surfaceKey = (t: SurfaceTarget) => [t.surface, t.wallId ?? '', t.side ?? '', t.slabId ?? ''].join('|')
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

export const placeAgain = (t: Thing): InteriorOp[] => (t.light
  ? [{ type: 'AddLight', id: t.it.id, spaceId: t.spaceId, itemId: t.it.itemId, pose: t.it.pose, lumens: t.it.lumens, kelvin: t.it.kelvin }]
  : [{ type: 'AddFurniture', id: t.it.id, spaceId: t.spaceId, itemId: t.it.itemId, pose: t.it.pose, params: t.it.params }, ...(t.it.locked ? [{ type: 'LockFurniture' as const, id: t.it.id, locked: true }] : [])])
export const takeAway = (t: Thing): InteriorOp => ({ type: t.light ? 'RemoveLight' : 'RemoveFurniture', id: t.it.id })

/** Operationen, die aus der einen Variante wieder die andere machen (Rückgängig). */
export function difference(from: Variant, to: Variant): InteriorOp[] {
  const [now, goal] = [new Map(things(from).map((t) => [t.it.id, t])), new Map(things(to).map((t) => [t.it.id, t]))]
  const out: InteriorOp[] = []
  const later: InteriorOp[] = []
  for (const [id, t] of now) {
    const g = goal.get(id)
    if (!g) out.push(takeAway(t))
    else if (t.light || g.light) {
      if (same(t, g)) continue
      out.push(takeAway(t))
      later.push(...placeAgain(g))
    } else {
      if (!same(t.it.params, g.it.params)) out.push({ type: 'SetFurnitureParams', id, params: g.it.params })
      if (!same(t.it.pose, g.it.pose) || t.spaceId !== g.spaceId) out.push({ type: 'MoveFurniture', id, pose: g.it.pose, ...(t.spaceId !== g.spaceId ? { spaceId: g.spaceId } : {}) })
      if (t.it.locked !== g.it.locked) out.push({ type: 'LockFurniture', id, locked: g.it.locked })
    }
  }
  for (const [id, g] of goal) if (!now.has(id)) later.push(...placeAgain(g))
  out.push(...later)
  for (const spaceId of new Set([...Object.keys(from.rooms), ...Object.keys(to.rooms)])) {
    const [a, b] = [from, to].map((v) => new Map((v.rooms[spaceId]?.surfaces ?? []).map((s) => [surfaceKey(s.target), s]))) as [Map<string, { target: SurfaceTarget; materialId: string }>, Map<string, { target: SurfaceTarget; materialId: string }>]
    for (const [key, s] of a) if (!b.has(key)) out.push({ type: 'ClearSurface', spaceId, target: s.target })
    for (const [key, s] of b) if (a.get(key)?.materialId !== s.materialId) out.push({ type: 'SetSurface', spaceId, ...s })
  }
  if (!same(from.budget, to.budget)) out.push({ type: 'SetBudget', budget: to.budget })
  return out
}

/** Verschiebt oder dreht ein Objekt von der Lage aus, die beim Speichern gilt. `place` rückt die Mitte zurecht. */
export function poseOps(state: VariantState, id: string, change: (pose: Required<Pose>) => Partial<Pose>, place: (state: VariantState, t: Thing, pose: Required<Pose>) => { at: Point; spaceId: string }): InteriorOp[] {
  const t = things(state.variant).find((x) => x.it.id === id)
  if (!t) return []
  const wish = { ...t.it.pose, ...change(t.it.pose) }
  wish.rotationDeg = ((wish.rotationDeg % 360) + 360) % 360
  const { at, spaceId } = place(state, t, wish)
  const pose = { ...wish, ...at }
  if (same(pose, t.it.pose)) return []
  // Leuchten kennen kein Verschieben: herausnehmen und neu setzen
  return t.light ? [takeAway(t), ...placeAgain({ ...t, spaceId, it: { ...t.it, pose } })]
    : [{ type: 'MoveFurniture', id, pose, ...(spaceId !== t.spaceId ? { spaceId } : {}) }]
}

/** Die Variante mit der Lage, die `poseOps` einem Objekt gibt. */
export function posed(v: Variant, ops: InteriorOp[]): Variant {
  const op = ops.find((o) => 'pose' in o && o.pose) as { id: string; pose: Required<Pose>; spaceId?: string } | undefined
  const t = op && things(v).find((x) => x.it.id === op.id)
  if (!t) return v
  const to = op.spaceId ?? t.spaceId
  const rooms = { ...v.rooms }
  const put = (spaceId: string, on: boolean) => {
    const room = rooms[spaceId] ?? { furniture: [], lights: [], surfaces: [] }
    const list = (t.light ? room.lights : room.furniture).filter((x) => x.id !== op.id)
    rooms[spaceId] = { ...room, [t.light ? 'lights' : 'furniture']: on ? [...list, { ...t.it, pose: op.pose }] : list }
  }
  put(t.spaceId, false)
  put(to, true)
  return { ...v, rooms }
}

/** Ecken der Grundfläche. */
export function corners(o: Pick<ObjectBox, 'x' | 'y' | 'width' | 'depth' | 'rotation_deg'>): Point[] {
  const a = (o.rotation_deg * Math.PI) / 180
  const [c, s] = [Math.cos(a), Math.sin(a)]
  return ([[-1, -1], [1, -1], [1, 1], [-1, 1]] as const).map(([i, j]) => {
    const [u, v] = [(i * o.width) / 2, (j * o.depth) / 2]
    return { x: o.x + c * u - s * v, y: o.y + s * u + c * v }
  })
}
/** Oberstes Objekt an der Stelle; Teppiche zuletzt. */
export const thingAt = (placed: Placed[], p: Point) =>
  placed.filter((o) => inside(p, corners(o.object))).sort((a, b) => Number(a.object.shape === 'rug') - Number(b.object.shape === 'rug') || a.object.width * a.object.depth - b.object.width * b.object.depth)[0]

const SNAP_MM = 180
/** Rückt ein Möbel bündig an nahe Wände und schiebt es aus ihnen heraus; mit `snap` 0 nur Letzteres. Nur Bedienhilfe; prüfen muss der Server. */
export function keepInside(level: Level, spaceId: string | undefined, size: { width: number; depth: number; rotation: number }, wish: Point, snap = SNAP_MM): Point {
  const index = new Index(level)
  const space = level.spaces.find((s) => s.id === spaceId)
  if (!space) return { x: Math.round(wish.x), y: Math.round(wish.y) }
  const a = (size.rotation * Math.PI) / 180
  const [ux, uy] = [{ x: Math.cos(a), y: Math.sin(a) }, { x: -Math.sin(a), y: Math.cos(a) }]
  let p = wish
  for (let turn = 0; turn < 2; turn++) {
    for (const s of space.boundary.value.flat()) {
      const wall = index.walls.get(s.wallId)
      if (!wall) continue
      const [q, r] = [index.at(s.fromNode), index.at(s.toNode)]
      const d = unit(sub(r, q))
      const n = { x: -d.y, y: d.x }
      const reach = (v: Point) => (Math.abs(dot(ux, v)) * size.width + Math.abs(dot(uy, v)) * size.depth) / 2
      const along = dot(sub(p, q), d)
      if (along < -reach(d) + 60 || along > dist(q, r) + reach(d) - 60) continue
      const gap = cross(d, sub(p, q)) - insets(wall)[s.side === 'left' ? 0 : 1] - reach(n)
      // weit draussen: gehört zu einem anderen Raum
      if (gap < Math.max(1, snap) && gap > -reach(n) * 2 - 400) p = add(p, n, 1 - gap)
    }
  }
  return { x: Math.round(p.x), y: Math.round(p.y) }
}

export interface Lookup { item: Map<string, CatalogItem>; color: Map<string, string>; material: Map<string, string> }
export const lookup = (c: Catalog): Lookup => ({
  item: new Map([...c.items, ...c.lights].map((i) => [i.id, i])),
  color: new Map(c.materials.map((m) => [m.id, m.color])), material: new Map(c.materials.map((m) => [m.id, m.name])),
})

/** Tisch- und Sitzmaße in der gewählten Größe; die Sitzhöhe wächst wie im Katalogmodell mit. */
function formOf(item: CatalogItem | undefined, height: number): Form | undefined {
  if (!item?.underside && !item?.seat) return undefined
  return { underside: item.underside, seat: item.seat && { ...item.seat, height: Math.ceil((item.seat.height * height) / item.height.default) } }
}

/** Neue Objekte eines Vorschlags für die Vorschau. */
export function ghosts(ops: InteriorOp[], look: Lookup, level: Level): Placed[] {
  return ops.flatMap((op) => {
    if ((op.type !== 'AddFurniture' && op.type !== 'AddLight') || !('pose' in op) || !op.pose) return []
    const item = look.item.get(op.itemId)
    if (!item) return []
    const params = op.type === 'AddFurniture' ? op.params : undefined
    const materialId = params?.materialId ?? item.styles.modern ?? ''
    const v = parseInt((look.color.get(materialId) ?? '#cccccc').slice(1), 16)
    const height = params?.height ?? item.height.default
    return [{
      form: formOf(item, height),
      object: {
        x: op.pose.x, y: op.pose.y, z: level.elevation.value + (op.pose.z ?? 0), width: params?.width ?? item.width.default, depth: params?.depth ?? item.depth.default,
        height, rotation_deg: op.pose.rotationDeg ?? 0, color: [v >> 16, (v >> 8) & 255, v & 255] as [number, number, number], shape: item.shape,
      },
      instance: { id: op.id, spaceId: op.spaceId, levelId: level.id, itemId: op.itemId, materialId, valid: true },
    }]
  })
}
export const pairs = (r: Resolved | null | undefined, look?: Lookup): Placed[] => (r?.objects ?? []).map((object, i) => {
  const instance = r!.instances[i]!
  return { object, instance, form: formOf(look?.item.get(instance.itemId), object.height) }
})

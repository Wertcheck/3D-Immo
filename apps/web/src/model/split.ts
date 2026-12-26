/** Eine Wand an einer Ecke teilen; rechnet wie `splitting.py` der Modellbibliothek. */
import { dist, dot, Index, project, sub } from './geometry'
import type { Level, Measurement, Point, Ref, Segment, Wall } from './types'

/** Nächster ganzzahliger Punkt auf der Achse; dorthin rundet der Server eine neue Ecke. */
export const onAxis = (p: Point, [a, b]: readonly [Point, Point]): Point => {
  const { t } = project(p, a, b)
  return { x: a.x + Math.round((b.x - a.x) * t), y: a.y + Math.round((b.y - a.y) * t) }
}

/** Teil (0 oder 1) und neuer Abstand eines Wandabschnitts; null, wenn er über der Teilungsstelle liegt. */
export function pieceOf([a, b]: readonly [Point, Point], at: Point, offset: number, width: number): { half: 0 | 1; offset: number } | null {
  const [first, second] = [dist(a, at), dist(at, b)]
  for (const [half, start, room] of [[0, offset, Math.floor(first)], [1, offset - Math.round(first), Math.floor(second)]] as const) {
    const fitting = Math.max(0, Math.min(start, room - width))
    if (width <= room && Math.abs(fitting - start) <= 1) return { half, offset: fitting }
  }
  return null
}

/** Stand nach dem Teilen; die Ecke muss es schon geben. Was auf die Wand verweist, wandert auf den passenden Teil. */
export function splitWall(level: Level, wall: Wall, nodeId: string, ids: readonly [string, string]): Level {
  const index = new Index(level)
  const axis = index.axis(wall)
  const along = (p: Point) => dot(sub(p, axis[0]), sub(axis[1], axis[0]))
  const at = index.at(nodeId)
  const middle = along(at)
  const half = (points: Point[]) => ids[points.reduce((sum, p) => sum + along(p), 0) / points.length > middle ? 1 : 0]

  const segment = (s: Segment): Segment[] => {
    if (s.wallId !== wall.id) return [s]
    const [from, to] = [index.at(s.fromNode), index.at(s.toNode)]
    if (s.fromNode === nodeId || s.toNode === nodeId || (along(from) - middle) * (along(to) - middle) >= 0) return [{ ...s, wallId: half([from, to]) }]
    const [one, two] = along(from) < along(to) ? ids : [ids[1], ids[0]]
    return [{ ...s, wallId: one, toNode: nodeId }, { ...s, wallId: two, fromNode: nodeId }]
  }
  const spaces = level.spaces.map((s) => (s.boundary.value.flat().some((x) => x.wallId === wall.id)
    ? { ...s, boundary: { ...s.boundary, value: s.boundary.value.map((ring) => ring.flatMap(segment)) } } : s))

  /** Wo der andere Bezug eines Masses liegt; leer, wenn er selbst an dieser Wand hängt. */
  const place = (r: Ref): Point[] => {
    if (r.ref === 'node') return [index.at(r.nodeId)]
    const host = r.ref === 'wall_side' ? r.wallId : r.ref === 'opening_edge' ? level.openings.find((o) => o.id === r.openingId)?.hostWall : undefined
    const other = host === undefined || host === wall.id ? undefined : index.walls.get(host)
    return other ? [...index.axis(other)] : []
  }
  const measurement = (m: Measurement): Measurement => {
    const own = (r: Ref) => r.ref === 'wall_side' && r.wallId === wall.id
    if (!own(m.first) && !own(m.second)) return m
    const points = [m.first, m.second].flatMap(place)
    const wallId = points.length ? half(points) : ids[0]
    const moved = (r: Ref): Ref => (own(r) ? { ...r, wallId } as Ref : r)
    return { ...m, first: moved(m.first), second: moved(m.second) }
  }
  return {
    ...level, spaces,
    walls: [...level.walls.filter((w) => w.id !== wall.id), { ...wall, id: ids[0], endNode: nodeId }, { ...wall, id: ids[1], startNode: nodeId }],
    openings: level.openings.map((o) => {
      const to = o.hostWall === wall.id && pieceOf(axis, at, o.offset.value, o.width.value)
      return to ? { ...o, hostWall: ids[to.half], offset: { ...o.offset, value: to.offset } } : o
    }),
    measurements: level.measurements.map(measurement),
    // auf beiden Teilen; gehört das Material zu einem Raum, nur auf denen, die er berührt
    materials: level.materials.flatMap((m) => {
      if (m.wallId !== wall.id) return [m]
      const touched = spaces.find((s) => s.id === m.spaceId)?.boundary.value.flat().map((s) => s.wallId) ?? []
      const on = ids.some((id) => touched.includes(id)) ? ids.filter((id) => touched.includes(id)) : ids
      return on.map((wallId, i) => ({ ...m, wallId, id: i ? `${wallId}:${m.id}` : m.id }))
    }),
  }
}

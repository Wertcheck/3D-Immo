import { dist, Index, project, round, sub, add, dot } from './geometry'
import type { Point } from './types'

export interface Snap {
  point: Point
  kind: 'node' | 'wall' | 'axis' | 'grid' | 'free'
  nodeId?: string
  wallId?: string
  /** Hilfslinien vom Fangpunkt zu Bezugspunkten. */
  guides: Point[]
}

export interface SnapOptions {
  /** Fangradius in mm (hängt vom Zoom ab). */
  radius: number
  grid: number
  /** Startpunkt der begonnenen Wand. */
  from?: Point | null
  /** Beim Verschieben: dieser Knoten zählt nicht. */
  skip?: string
}

/** Reihenfolge: Ecke, Wandachse, waagrecht/senkrecht zu Start oder Ecken, Raster. */
export function snap(index: Index, p: Point, { radius, grid, from, skip }: SnapOptions): Snap {
  const nodes = index.level.nodes.filter((n) => n.id !== skip)
  let near: { id: string; d: number } | null = null
  for (const n of nodes) {
    const d = dist(n.position.value, p)
    if (d <= radius && (!near || d < near.d)) near = { id: n.id, d }
  }
  if (near) return { point: index.at(near.id), kind: 'node', nodeId: near.id, guides: [] }

  // Ausrichtung je Achse an der nächsten Ecke oder am Startpunkt
  const anchors = [...(from ? [from] : []), ...nodes.map((n) => n.position.value)]
  const align = (axis: 'x' | 'y') => {
    let best: Point | null = null
    for (const a of anchors) {
      const d = Math.abs(a[axis] - p[axis])
      if (d <= radius * 0.7 && (!best || d < Math.abs(best[axis] - p[axis]))) best = a
    }
    // der Startpunkt geht vor: gerade Wände sind der Normalfall
    return from && Math.abs(from[axis] - p[axis]) <= radius ? from : best
  }
  const [ax, ay] = [align('x'), align('y')]

  let onWall: { id: string; at: Point; d: number } | null = null
  for (const wall of index.level.walls) {
    if (skip && (wall.startNode === skip || wall.endNode === skip)) continue
    const [a, b] = index.axis(wall)
    const { at, distance } = project(p, a, b)
    if (distance <= radius && (!onWall || distance < onWall.d)) onWall = { id: wall.id, at, d: distance }
  }
  if (onWall) {
    const [a, b] = index.axis(index.walls.get(onWall.id)!)
    const d = sub(b, a)
    let at = onWall.at
    let guide: Point | null = null
    // Schnitt der Wandachse mit der Ausrichtung, wenn er nahe liegt
    for (const [axis, anchor] of [['x', ax], ['y', ay]] as const) {
      if (!anchor || Math.abs(d[axis]) < 1e-6) continue
      const t = (anchor[axis] - a[axis]) / d[axis]
      const q = add(a, d, t)
      if (t > 0 && t < 1 && dist(q, p) <= radius * 1.5) [at, guide] = [q, anchor]
    }
    if (!guide && grid) {
      const length = Math.sqrt(dot(d, d))
      at = add(a, d, Math.min(1, (Math.round(dist(a, at) / grid) * grid) / length))
    }
    return { point: round(at), kind: 'wall', wallId: onWall.id, guides: guide ? [guide] : [] }
  }
  const raster = (v: number) => (grid ? Math.round(v / grid) * grid : v)
  const point = round({ x: ax ? ax.x : raster(p.x), y: ay ? ay.y : raster(p.y) })
  const guides = [ax, ay].filter((a): a is Point => a !== null)
  return { point, kind: guides.length ? 'axis' : grid ? 'grid' : 'free', guides }
}

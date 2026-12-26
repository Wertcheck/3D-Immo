import { add, dist, dot, Index, inside, insets, project, sub, unit } from '../model/geometry'
import { spaceAt } from '../model/rooms'
import type { Item, Point, Wall } from '../model/types'

export const wallAt = (index: Index, p: Point, radius: number): Wall | undefined => {
  let best: { wall: Wall; d: number } | undefined
  for (const wall of index.level.walls) {
    const d = project(p, ...index.axis(wall)).distance - Math.max(...insets(wall))
    if (d <= radius && (!best || d < best.d)) best = { wall, d }
  }
  return best?.wall
}

export type Pickable = 'node' | 'opening' | 'wall' | 'solid' | 'space'
/** Kleine Elemente zuerst, Räume zuletzt. */
export function pick(index: Index, p: Point, radius: number, kinds: Pickable[] = ['node', 'opening', 'wall', 'solid', 'space']): Item | undefined {
  const { level } = index
  if (kinds.includes('node')) {
    const [near] = level.nodes.map((n) => ({ n, d: dist(n.position.value, p) })).filter((x) => x.d <= radius).sort((a, b) => a.d - b.d)
    if (near) return near.n
  }
  if (kinds.includes('opening')) {
    for (const o of level.openings) {
      const [ends, wall] = [index.ends(o), index.walls.get(o.hostWall)]
      if (!ends || !wall) continue
      const along = dot(sub(p, ends[0]), unit(sub(ends[1], ends[0])))
      if (along >= 0 && along <= o.width.value && project(p, ...ends).distance <= Math.max(...insets(wall)) + radius / 2) return o
    }
  }
  if (kinds.includes('solid')) {
    const solid = [...level.fixedElements, ...level.stairs].find((f) => inside(p, f.outline.value))
    if (solid) return solid
  }
  if (kinds.includes('wall')) {
    const wall = wallAt(index, p, radius / 2)
    if (wall) return wall
  }
  return kinds.includes('space') ? spaceAt(index, p) : undefined
}

/** Seite der Wand, auf der p liegt, und Lage längs der Achse. */
export function onWall(index: Index, wall: Wall, p: Point) {
  const [a, b] = index.axis(wall)
  const d = unit(sub(b, a))
  const v = sub(p, a)
  return { along: dot(v, d), side: d.x * v.y - d.y * v.x >= 0 ? ('left' as const) : ('right' as const), at: (u: number) => add(a, d, u) }
}

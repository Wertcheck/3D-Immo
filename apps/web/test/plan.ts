/** Hilfen für Tests: leere Etage und Referenzwohnung (rund 100 m²). */
import { Draft, newLevel, type WallStyle } from '../src/model/draft'
import { project } from '../src/model/geometry'
import { spaceAt } from '../src/model/rooms'
import type { Building, Level, Point } from '../src/model/types'

export const OUT: WallStyle = { thickness: 300, height: 2600, kind: 'exterior' }
export const IN: WallStyle = { thickness: 120, height: 2600, kind: 'interior' }
export const p = (x: number, y: number): Point => ({ x, y })
export const empty = (calibrated = true) => new Draft(newLevel(0, 0, 2600, calibrated))
export const building = (...levels: Level[]): Building => ({ schemaVersion: '1.0', id: 'b', name: 'Haus', levels })

export function draw(d: Draft, style: WallStyle, ...points: Point[]) {
  for (let i = 1; i < points.length; i++) {
    const made = new Set(d.wall(points[i - 1]!, points[i]!, style))
    d.rooms((f) => f.rings.flat().some((s) => made.has(s.wallId)))
  }
  return d
}

export const rectangle = (w = 5000, h = 4000) => draw(empty(), OUT, p(0, 0), p(w, 0), p(w, h), p(0, h), p(0, 0))

export function apartment() {
  const d = draw(empty(), OUT, p(0, 0), p(11_400, 0), p(11_400, 9000), p(0, 9000), p(0, 0))
  draw(d, IN, p(0, 5200), p(11_400, 5200))
  draw(d, IN, p(6600, 0), p(6600, 5200))
  draw(d, IN, p(4000, 5200), p(4000, 9000))
  draw(d, IN, p(7600, 5200), p(7600, 9000))
  return d
}

/** Operationen für die Referenzwohnung mit benannten Räumen, Türen und Fenstern (E2E und Messung). */
export function reference() {
  const d = apartment()
  const usage: [string, string, Point][] = [
    ['Wohnzimmer', 'living', p(3300, 2600)], ['Küche', 'kitchen', p(9000, 2600)], ['Schlafzimmer', 'sleeping', p(2000, 7000)],
    ['Bad', 'bath', p(5800, 7000)], ['Arbeitszimmer', 'working', p(9500, 7000)],
  ]
  for (const [name, use, at] of usage) {
    const s = spaceAt(d.index, at)!
    d.set(s.id, 'name', name)
    d.set(s.id, 'usage', use)
  }
  const wall = (a: Point) => d.level.walls.map((w) => ({ w, hit: project(a, ...d.index.axis(w)) })).sort((x, y) => x.hit.distance - y.hit.distance)[0]!
  const open = (kind: 'door' | 'window', at: Point, hinge: 'start_left' | 'start_right' | null = null) => {
    const { w, hit } = wall(at)
    d.opening(w.id, kind, Math.hypot(hit.at.x - d.index.axis(w)[0].x, hit.at.y - d.index.axis(w)[0].y), hinge)
  }
  for (const at of [p(1800, 0), p(4600, 0), p(9000, 0), p(2000, 9000), p(5800, 9000), p(9500, 9000)]) open('window', at)
  open('door', p(0, 4300), 'start_left')
  for (const at of [p(6600, 4300), p(3300, 5200), p(5000, 5200), p(8300, 5200)]) open('door', at, 'start_left')
  const blank = { ...d.level, nodes: [], walls: [], openings: [], spaces: [], stairs: [], fixedElements: [], measurements: [] }
  return {
    levelId: d.level.id, spaces: d.level.spaces.map((s) => ({ id: s.id, name: s.name.value })),
    operations: [{ op: 'AddElement', levelId: null, element: blank }, ...d.ops],
  }
}

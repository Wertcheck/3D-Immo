import { memo } from 'react'
import { add, clippedOpenings, cross, dist, footprints, Index, type Cut, insets, labelPoint, lerp, spaceArea, sub, unit } from '../model/geometry'
import { metres, squareMetres, USAGE } from '../model/labels'
import type { Level, Meta, Opening, Point, Wall } from '../model/types'
import type { Screen } from './Canvas'

const path = (points: Point[]) => (points.length ? `M${points.map((p) => `${p.x} ${p.y}`).join('L')}Z` : '')

/** Ungeprüftes ist schraffiert und gestrichelt, nicht nur andersfarbig. */
const open = (...metas: Meta[]) => (metas.some((m) => m.verification === 'unverified') ? ' unverified' : '')
const mark = (id: string, selected: string | null | undefined) => (id === selected ? ' selected' : '')

function OpeningSymbol({ o, u0, u1, wall, index, selected }: Pick<Cut, 'u0' | 'u1'> & { o: Opening; wall: Wall; index: Index; selected: boolean }) {
  const [a, b] = index.axis(wall)
  const [p, q] = [add(a, unit(sub(b, a)), u0), add(a, unit(sub(b, a)), u1)]
  const leaf = u1 - u0
  const d = unit(sub(q, p))
  const n = { x: -d.y, y: d.x }
  const [l, r] = insets(wall)
  const quad = [add(p, n, l), add(q, n, l), add(q, n, -r), add(p, n, -r)]
  const kind = o.kind.value
  const lines: string[] = []
  if (kind === 'window') for (const v of [(l - r) / 2 - 25, (l - r) / 2 + 25]) lines.push(`M${add(p, n, v).x} ${add(p, n, v).y}L${add(q, n, v).x} ${add(q, n, v).y}`)
  if (kind === 'passage') lines.push(`M${quad[0]!.x} ${quad[0]!.y}L${quad[1]!.x} ${quad[1]!.y}M${quad[2]!.x} ${quad[2]!.y}L${quad[3]!.x} ${quad[3]!.y}`)
  if (kind === 'door') {
    if (o.hinge) {
      const [end, side] = o.hinge.value.split('_')
      const [k, v] = side === 'left' ? [1, l] : [-1, -r]
      const [pivot, far] = end === 'start' ? [add(p, n, v), add(q, n, v)] : [add(q, n, v), add(p, n, v)]
      const tip = add(pivot, n, k * leaf)
      const sweep = cross(sub(tip, pivot), sub(far, pivot)) > 0 ? 1 : 0
      lines.push(`M${pivot.x} ${pivot.y}L${tip.x} ${tip.y}A${leaf} ${leaf} 0 0 ${sweep} ${far.x} ${far.y}`)
      // Anschlag unbekannt: gekreuzt, damit es sich vom Durchgang unterscheidet
    } else lines.push(`M${quad[0]!.x} ${quad[0]!.y}L${quad[2]!.x} ${quad[2]!.y}M${quad[1]!.x} ${quad[1]!.y}L${quad[3]!.x} ${quad[3]!.y}`)
  }
  return (
    <g className={`opening ${kind}${selected ? ' selected' : ''}${open(o.existence, o.offset, o.width)}`}>
      <path d={path(quad)} className="gap" />
      <path d={lines.join('')} className="line" />
    </g>
  )
}

/** Grundriss in mm; als eigene Ebene gemerkt, damit Zoomen nichts neu berechnet. */
export const LevelPlan = memo(function LevelPlan({ level, selected }: { level: Level; selected?: string | null }) {
  const index = new Index(level)
  const foot = footprints(index)
  return (
    <g className="level-plan">
      {level.spaces.map((s) => <path key={s.id} className={`space usage-${s.usage.value in USAGE ? s.usage.value : 'other'}${mark(s.id, selected)}`} fillRule="evenodd" d={index.rings(s).map(path).join('')} />)}
      {level.stairs.map((s) => {
        const [a, b, c, d] = s.outline.value
        const steps = a && b && c && d ? Array.from({ length: 9 }, (_, i) => {
          const [p, q, r, t] = dist(a, b) >= dist(b, c) ? [a, b, d, c] : [b, c, a, d]
          const [x, y] = [lerp(p, q, (i + 1) / 10), lerp(r, t, (i + 1) / 10)]
          return `M${x.x} ${x.y}L${y.x} ${y.y}`
        }).join('') : ''
        return <g key={s.id} className={`fixed stair${mark(s.id, selected)}`}><path d={path(s.outline.value)} /><path d={steps} className="line" /></g>
      })}
      {level.fixedElements.map((f) => <path key={f.id} className={`fixed ${f.kind.value}${mark(f.id, selected)}${open(f.existence)}`} d={path(f.outline.value)} />)}
      {[...level.walls].sort((a, b) => a.thickness.value - b.thickness.value).map((w) => <path key={w.id} className={`wall ${w.kind.value}${mark(w.id, selected)}${open(w.existence, w.thickness)}`} d={path(foot.get(w.id)!.outline)} />)}
      {level.walls.flatMap((wall) => foot.get(wall.id)!.cuts.map(({ opening: o, u0, u1 }) =>
        <OpeningSymbol key={o.id} o={o} u0={u0} u1={u1} wall={wall} index={index} selected={o.id === selected} />))}
    </g>
  )
})

/** Raumnamen und Flächen in fester Schriftgrösse; mit `plate` auf einem Schild, lesbar auch über dunklen Möbeln. */
export function RoomLabels({ level, screen, plate }: { level: Level; screen: Screen; plate?: boolean }) {
  const index = new Index(level)
  const calibrated = level.scaleStatus.value === 'calibrated'
  return (
    <g className="labels" aria-hidden="true">
      {level.spaces.map((s) => {
        const rings = index.rings(s)
        const xs = rings[0]!.map((p) => p.x)
        const width = (Math.max(...xs) - Math.min(...xs)) * screen.view.s
        if (width < 46) return null
        const p = screen.at(labelPoint(rings))
        const fits = Math.floor((width - 6) / 8)
        const name = s.name.value.length > fits ? `${s.name.value.slice(0, Math.max(1, fits - 1))}…` : s.name.value
        const area = calibrated && width > 62 ? spaceArea(index, s) ? squareMetres(spaceArea(index, s)) : width > 100 ? 'Fläche unklar' : '? m²' : ''
        const wide = Math.max(name.length * 8, area.length * 7) + 12
        return (
          <g key={s.id}>
            {plate && <rect className="label-plate" x={p.x - wide / 2} y={p.y - 15} width={wide} height={area ? 38 : 21} rx="4" />}
            <text x={p.x} y={p.y}>
              <tspan x={p.x} className="room-name">{name}</tspan>
              {area && <tspan x={p.x} dy="1.25em">{area}</tspan>}
            </text>
          </g>
        )
      })}
    </g>
  )
}

/** Stern an Öffnungen, die eine Wandecke kürzt oder verdeckt, wie im exportierten Plan. */
export function ClippedMarks({ level, screen }: { level: Level; screen: Screen }) {
  const index = new Index(level)
  const short = clippedOpenings(index)
  return <g aria-hidden="true">{level.openings.filter((o) => short.has(o.id)).map((o) => {
    const p = screen.at(lerp(...index.ends(o)!, 0.5))
    return <text key={o.id} className="clipped" x={p.x} y={p.y + 8}>*</text>
  })}</g>
}

/** Mass neben einer Strecke; dreht so, dass es lesbar bleibt. */
export function Dimension({ a, b, text, screen, offset = 14, strong, away }: { a: Point; b: Point; text: string; screen: Screen; offset?: number; strong?: boolean; away?: Point }) {
  const [p, q] = [screen.at(a), screen.at(b)]
  if (dist(p, q) < text.length * 6 + 6) return null
  let angle = (Math.atan2(q.y - p.y, q.x - p.x) * 180) / Math.PI
  if (angle > 90 || angle <= -90) angle += 180
  const m = lerp(p, q, 0.5)
  const turn = (angle * Math.PI) / 180
  const below = away && Math.sin(turn) * away.x + Math.cos(turn) * away.y < 0
  return <text className={`dimension${strong ? ' strong' : ''}`} transform={`translate(${m.x} ${m.y}) rotate(${angle}) translate(0 ${below ? offset + 9 : -offset})`}>{text}</text>
}

export function WallLengths({ level, screen, only }: { level: Level; screen: Screen; only?: string | null }) {
  if (level.scaleStatus.value !== 'calibrated') return null
  const index = new Index(level)
  const inside = new Set(level.spaces.flatMap((s) => s.boundary.value.flat().map((x) => `${x.wallId}:${x.side}`)))
  return <g aria-hidden="true">{level.walls.filter((w) => !only || w.id === only).map((w) => {
    const [left, right] = [inside.has(`${w.id}:left`), inside.has(`${w.id}:right`)]
    // aussen ist Platz; zwischen zwei Räumen erst, wenn weit genug hineingezoomt ist
    if (left && right && !only && screen.view.s < 0.045) return null
    const [a, b] = index.axis(w)
    const n = { x: a.y - b.y, y: b.x - a.x }
    return <Dimension key={w.id} a={a} b={b} screen={screen} {...(left !== right ? { away: left ? { x: -n.x, y: -n.y } : n } : {})} text={metres(index.length(w))} offset={Math.max(...insets(w)) * screen.view.s + 5} strong={w.id === only} />
  })}</g>
}

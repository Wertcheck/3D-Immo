import { memo, useMemo, useState } from 'react'
import { Canvas } from '../editor/Canvas'
import { LevelPlan, RoomLabels } from '../editor/LevelPlan'
import { bounds, Index } from '../model/geometry'
import { spaceAt } from '../model/rooms'
import { planSymbol } from '../model/symbols'
import type { Level, Point } from '../model/types'
import type { ObjectBox } from '../api/interior'
import type { Placed } from '../scene/parts'
import { corners, thingAt } from './design'

const Piece = memo(function Piece({ o, className }: { o: ObjectBox; className: string }) {
  return (
    <g className={`piece ${className}`} transform={`translate(${o.x} ${o.y}) rotate(${o.rotation_deg})`}>
      <rect x={-o.width / 2} y={-o.depth / 2} width={o.width} height={o.depth} rx={Math.min(40, o.depth / 6)}
        fill={o.shape === 'tv' || o.shape === 'mirror' ? 'var(--ink)' : `rgb(${o.color.join()})`} />
      <path d={planSymbol(o.shape, o.width, o.depth)} />
    </g>
  )
})

const SEATS = new Set(['chair', 'stool'])
const Hidden = ({ o }: { o: ObjectBox }) => <polygon className="hidden-edge" points={corners(o).map((p) => `${p.x},${p.y}`).join(' ')} />

interface Props {
  level: Level; placed: Placed[]; ghosts: Placed[]; selected: string | null; room: string | null; warned: Set<string>; readOnly: boolean
  name: (itemId: string) => string
  onSelect: (id: string | null) => void; onRoom: (id: string) => void
  onMove: (id: string, to: Point) => void; onNudge: (id: string, by: Point) => void; adjust: (id: string, to: Point) => Point
}

export function FurnishPlan({ level, placed, ghosts, selected, room, warned, readOnly, name, onSelect, onRoom, onMove, onNudge, adjust }: Props) {
  const [drag, setDrag] = useState<{ id: string; at: Point } | null>(null)
  const index = useMemo(() => new Index(level), [level])
  const box = useMemo(() => bounds(level) ?? { x0: 0, y0: 0, x1: 10_000, y1: 8000 }, [level])
  const shown = placed.map((p) => (drag?.id === p.instance.id ? { ...p, object: { ...p.object, ...drag.at } } : p))
  // Teppiche zuerst, dann Stühle: Tische liegen darüber, verdeckte Kanten erscheinen gestrichelt
  const layer = ({ shape }: ObjectBox) => (shape === 'rug' ? 0 : SEATS.has(shape) ? 1 : 2)
  const sorted = (all: Placed[]) => [...all].sort((a, b) => layer(a.object) - layer(b.object) || a.object.z - b.object.z)
  const [order, proposals] = [sorted(shown), sorted(ghosts)]
  const active = shown.find((p) => p.instance.id === selected)
  return (
    <Canvas label="Einrichtungsplan" box={box} step={100} className="tool-select"
      describe={(p) => { const t = thingAt(placed, p); const s = spaceAt(index, p); return [t && name(t.instance.itemId), s?.name.value].filter(Boolean).join(' in ') || 'Leere Stelle' }}
      onTap={(p) => {
        const hit = thingAt(shown, p)
        onSelect(hit?.instance.id ?? null)
        const space = spaceAt(index, p)
        if (!hit && space) onRoom(space.id)
      }}
      onArrow={(delta) => {
        if (!active || readOnly) return false
        onNudge(active.instance.id, delta)
        return true
      }}
      onGrab={(p, _, mouse) => {
        const hit = active && thingAt([active], p) ? active : thingAt(shown, p)
        if (!hit || readOnly || (!mouse && hit.instance.id !== selected)) return null
        const id = hit.instance.id
        const at = (q: Point) => adjust(id, { x: hit.object.x + q.x - p.x, y: hit.object.y + q.y - p.y })
        let last: Point | null = null
        onSelect(id)
        return {
          move: (q) => setDrag({ id, at: (last = at(q)) }),
          end: () => { setDrag(null); if (last) onMove(id, last) },
          cancel: () => setDrag(null),
        }
      }}
      overlay={(screen) => (
        <>
          <RoomLabels level={level} screen={screen} plate />
          {shown.filter((p) => !p.instance.valid || warned.has(p.instance.id)).map((p) => {
            const q = screen.at(p.object)
            return <g key={p.instance.id} className={`flag${p.instance.valid ? '' : ' bad'}`} transform={`translate(${q.x} ${q.y})`}><circle r="9" /><path d="M0 -4.500v5M0 3.500v.01" /></g>
          })}
        </>
      )}>
      <LevelPlan level={level} selected={room} />
      {order.map((p) => <Piece key={p.instance.id} o={p.object} className={`${p.instance.id === selected ? 'selected' : ''} ${p.instance.valid ? '' : 'invalid'}`} />)}
      {proposals.map((g) => <Piece key={g.instance.id} o={g.object} className="proposed" />)}
      {[...order, ...proposals].filter((p) => SEATS.has(p.object.shape)).map((p) => <Hidden key={p.instance.id} o={p.object} />)}
    </Canvas>
  )
}

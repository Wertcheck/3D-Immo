import { Canvas, useThree } from '@react-three/fiber'
import { Component, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Plane, Raycaster, Vector2, Vector3, type DirectionalLight } from 'three'
import type { Resolved } from '../api/interior'
import { pairs, type Lookup } from '../furnish/design'
import { bounds, Index } from '../model/geometry'
import { barriers } from '../model/mesh'
import { faces, middle } from '../model/rooms'
import type { Building, Level, Point } from '../model/types'
import { Empty } from '../ui/kit'
import { Orbit, stillInput, Walk, type Frame } from './controls'
import { Furniture, Lamps, LevelModel, type Placed } from './parts'

export interface SceneProps {
  building: Building
  level: Level
  /** Auch darunterliegende Etagen zeigen. */
  stacked?: boolean
  walk: boolean
  /** Schnitthöhe der Wände in mm, nur im Blick von aussen. */
  cut?: number | undefined
  evening?: boolean
  design?: Resolved | null
  /** Katalog für die genauen Tisch- und Sitzmaße. */
  look?: Lookup
  ghosts?: Placed[]
  selected?: string | null
  onSelect?: (id: string | null) => void
  onMove?: (id: string, to: Point) => void
  /** Hält Möbel beim Ziehen im Raum. */
  adjust?: (id: string, to: Point) => Point
  startRoom?: string | null
  label: string
}

export function frameOf(levels: Level[]): Frame {
  const all = levels.flatMap((l) => bounds(l) ?? [])
  if (!all.length) return { center: [0, 0, 0], radius: 5 }
  const [x0, x1] = [Math.min(...all.map((b) => b.x0)), Math.max(...all.map((b) => b.x1))]
  const [y0, y1] = [Math.min(...all.map((b) => b.y0)), Math.max(...all.map((b) => b.y1))]
  const z = levels.reduce((s, l) => Math.max(s, l.elevation.value + 800), -Infinity)
  return { center: [(x0 + x1) / 2000, z / 1000, -(y0 + y1) / 2000], radius: Math.max(2, Math.hypot(x1 - x0, y1 - y0) / 2000) }
}

export default function Scene(props: SceneProps) {
  const { building, level, stacked, walk, cut, evening, design, look, ghosts, selected, onSelect, startRoom, label } = props
  const levels = useMemo(() => (stacked ? building.levels.filter((l) => l.elevation.value <= level.elevation.value) : [level]), [building, level, stacked])
  const ids = useMemo(() => new Set(levels.map((l) => l.id)), [levels])
  const placed = useMemo(() => pairs(design, look).filter((p) => ids.has(p.instance.levelId)), [design, look, ids])
  const b = bounds(level)
  // Kamera nur neu ausrichten, wenn sich die Ausdehnung ändert
  const key = JSON.stringify([b, levels.map((l) => l.id), level.elevation.value])
  const frame = useMemo(() => frameOf(levels), [key])
  const [drag, setDrag] = useState<{ id: string; at: Point } | null>(null)
  const pad = useRef(stillInput())
  const knob = useRef<HTMLDivElement>(null)
  const start = useMemo(() => startPoint(level, startRoom), [key, startRoom])
  const walls = useMemo(() => barriers(level), [level])
  const eveningLights = design?.lights.filter((l) => l.z >= level.elevation.value && l.z <= level.elevation.value + level.defaultHeight.value) ?? []
  return (
    <div className={`scene${evening ? ' evening' : ''}`}>
      <NoWebGl>
        <Canvas shadows="percentage" dpr={[1, 1.75]} frameloop="demand" onPointerMissed={() => onSelect?.(null)}
          onCreated={({ gl }) => { gl.shadowMap.autoUpdate = false; gl.shadowMap.needsUpdate = true; gl.domElement.setAttribute('aria-hidden', 'true') }}>
          <hemisphereLight args={['#ffffff', '#ddd6c9', evening ? (eveningLights.length ? 0.35 : 0.8) : walk ? 2.3 : 1.7]} />
          <Sun frame={frame} on={!evening} />
          {evening && <Lamps lights={eveningLights} near={{ x: frame.center[0] * 1000, y: -frame.center[2] * 1000 }} />}
          {levels.map((l) => <LevelModel key={l.id} building={building} level={l} cut={!walk && l === level ? cut : undefined} ceiling={walk} {...(design ? { surfaces: design.surfaces } : {})} />)}
          {placed.filter((p) => walk || !cut || p.object.z - level.elevation.value < cut).map((p) => (
            <Furniture key={p.instance.id} item={p} selected={p.instance.id === selected} offset={drag?.id === p.instance.id ? { x: drag.at.x - p.object.x, y: drag.at.y - p.object.y } : null}
              {...(onSelect && !walk ? { onPick: () => onSelect(p.instance.id) } : {})}
              // erst auswählen, dann ziehen: sonst verstellt jedes Drehen der Ansicht ein Möbel
              {...(props.onMove && !walk && p.instance.id === selected ? { onDown: () => setDrag({ id: p.instance.id, at: { x: p.object.x, y: p.object.y } }) } : {})} />
          ))}
          {ghosts?.map((g) => <Furniture key={g.instance.id} item={g} ghost />)}
          {drag && <Dragging item={placed.find((p) => p.instance.id === drag.id)!} adjust={props.adjust} move={(at) => setDrag({ id: drag.id, at })} end={(at) => {
            setDrag(null)
            if (at) props.onMove?.(drag.id, at)
          }} />}
          {walk ? <Walk key={level.id} start={start} floor={level.elevation.value} walls={walls} pad={pad} /> : <Orbit frame={frame} enabled={!drag} />}
        </Canvas>
      </NoWebGl>
      <p className="sr-only">{label}</p>
      {walk && <Joystick knob={knob} set={(forward, strafe) => { pad.current.forward = forward; pad.current.strafe = strafe }} />}
    </div>
  )
}

function startPoint(level: Level, room?: string | null): Point & { yaw?: number } {
  const index = new Index(level)
  const area = (r: Point[]) => (Math.max(...r.map((p) => p.x)) - Math.min(...r.map((p) => p.x))) * (Math.max(...r.map((p) => p.y)) - Math.min(...r.map((p) => p.y)))
  const spaces = level.spaces.map((s) => ({ id: s.id, points: index.rings(s), rings: s.boundary.value })).sort((a, b) => area(b.points[0]!) - area(a.points[0]!))
  const chosen = spaces.find((s) => s.id === room) ?? spaces[0] ?? faces(level)[0]
  if (!chosen) {
    const b = bounds(level)
    return b ? { x: (b.x0 + b.x1) / 2, y: b.y0 - 2500, yaw: Math.PI / 2 } : { x: 0, y: 0 }
  }
  const p = middle(chosen)
  // in Richtung der entferntesten Ecke schauen
  const far = chosen.points[0]!.reduce((a, q) => (Math.hypot(q.x - p.x, q.y - p.y) > Math.hypot(a.x - p.x, a.y - p.y) ? q : a), p)
  return { ...p, yaw: Math.atan2(far.y - p.y, far.x - p.x) }
}

function Sun({ frame: { center: [x, y, z], radius }, on }: { frame: Frame; on: boolean }) {
  const { gl, invalidate } = useThree()
  const light = useRef<DirectionalLight>(null)
  useEffect(() => {
    const l = light.current
    if (l) {
      l.target.position.set(x, y - 0.8, z)
      l.target.updateMatrixWorld()
      const c = l.shadow.camera
      c.left = c.bottom = -radius * 1.15
      c.right = c.top = radius * 1.15
      c.far = radius * 6 + 20
      c.updateProjectionMatrix()
    }
    gl.shadowMap.needsUpdate = true
    invalidate()
  }, [x, y, z, radius, on, gl, invalidate])
  return on && <directionalLight ref={light} castShadow intensity={1.9} color="#fff6e6" position={[x - radius * 0.9, y + radius * 2 + 4, z + radius * 0.7]}
    shadow-mapSize={[2048, 2048]} shadow-bias={-0.0004} shadow-normalBias={0.03} />
}

/** Ziehen eines Möbels auf seiner Höhe über dem Boden. */
function Dragging({ item, adjust, move, end }: { item: Placed; adjust?: ((id: string, to: Point) => Point) | undefined; move: (at: Point) => void; end: (at: Point | null) => void }) {
  const { camera, gl } = useThree()
  const calls = useRef({ move, end, adjust })
  calls.current = { move, end, adjust }
  useEffect(() => {
    const ray = new Raycaster()
    const plane = new Plane(new Vector3(0, 1, 0), -item.object.z / 1000)
    const hit = (e: PointerEvent): Point | null => {
      const r = gl.domElement.getBoundingClientRect()
      ray.setFromCamera(new Vector2(((e.clientX - r.left) / r.width) * 2 - 1, 1 - ((e.clientY - r.top) / r.height) * 2), camera)
      const p = ray.ray.intersectPlane(plane, new Vector3())
      return p && { x: p.x * 1000, y: -p.z * 1000 }
    }
    let from: Point | null = null
    let at: Point | null = null
    let first: { x: number; y: number } | null = null
    const onMove = (e: PointerEvent) => {
      first ??= { x: e.clientX, y: e.clientY }
      const p = hit(e)
      if (!p) return
      from ??= p
      if (!at && Math.hypot(e.clientX - first.x, e.clientY - first.y) < 4) return
      const wish = { x: item.object.x + p.x - from.x, y: item.object.y + p.y - from.y }
      at = calls.current.adjust?.(item.instance.id, wish) ?? wish
      calls.current.move(at)
    }
    const onUp = () => calls.current.end(at)
    const onCancel = () => calls.current.end(null)
    addEventListener('pointermove', onMove)
    addEventListener('pointerup', onUp)
    addEventListener('pointercancel', onCancel)
    return () => {
      removeEventListener('pointermove', onMove)
      removeEventListener('pointerup', onUp)
      removeEventListener('pointercancel', onCancel)
    }
    // Ausgangslage gilt für den ganzen Zug
  }, [camera, gl])
  return null
}

function Joystick({ set, knob }: { set: (forward: number, strafe: number) => void; knob: React.RefObject<HTMLDivElement | null> }) {
  const pad = useRef<HTMLDivElement>(null)
  const move = (e: React.PointerEvent) => {
    if (e.type === 'pointermove' && !e.currentTarget.hasPointerCapture(e.pointerId)) return
    const r = pad.current!.getBoundingClientRect()
    const [x, y] = [(e.clientX - r.left - r.width / 2) / (r.width / 2), (e.clientY - r.top - r.height / 2) / (r.height / 2)]
    const k = Math.max(1, Math.hypot(x, y))
    knob.current!.style.transform = `translate(${(x / k) * 34}px, ${(y / k) * 34}px)`
    set(-y / k, x / k)
    // stösst die bedarfsgesteuerte Darstellung an
    dispatchEvent(new Event('immo-walk'))
  }
  const stop = () => {
    knob.current!.style.transform = ''
    set(0, 0)
  }
  return (
    <div ref={pad} className="joystick" aria-hidden="true"
      onPointerDown={(e) => (e.currentTarget.setPointerCapture(e.pointerId), move(e))} onPointerMove={move} onPointerUp={stop} onPointerCancel={stop}>
      <div ref={knob} />
    </div>
  )
}

class NoWebGl extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false }
  static getDerivedStateFromError = () => ({ failed: true })
  override render() {
    return this.state.failed ? <Empty icon="warn" title="3D ist auf diesem Gerät nicht verfügbar">Ihr Browser stellt kein WebGL bereit. Der Grundriss und die Einrichtung im Plan funktionieren trotzdem.</Empty> : this.props.children
  }
}
